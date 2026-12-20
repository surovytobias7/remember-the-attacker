"""Step 1 of the v2 plan (docs/v2-protocol.md): model runs of arms A and C on the v2 calibration
worlds ``v2/cal/01``-``08``, the fit of each arm's cutoff on them and the budget check of the
combined action. See docs/v2-calibration.md.

- **Worlds.** Calibration worlds only, built in memory by ``rta.world.v2.generator.generate``,
  which refuses every test world before building it (``rta.world.v2.gate``). Each world is checked
  here too, before any call.
- **Runs.** Arm A (memory off) and arm C (patterns memory on a new FakeMeko per run), model agents
  through a strict client: a call whose retries ran out fails the run, and a run whose record shows
  a fallback is refused. Each run writes ``decisions.jsonl``, ``trace.jsonl`` and ``summary.json``
  under ``<out>/<run id>``; the summary holds the run's identity and model record, no score. A
  stopped run resumes from the answer cache when started again (``--model-cache run``). Runs never
  share answers (``--model-cache shared`` is refused): each run is its own sample.
- **Fit.** Reads the saved runs only (no call): every one of the 16 must exist and match its
  identity, and its model record must show a strict client, no shared cache and the pin of
  ``rta/detect/model_pin.json``. Each arm's cutoff is the smallest from 1 to 100 that flags at most
  5% of the pooled benign cohort of the eight worlds (``rta.eval.harness.fit_cutoff``); 101, which
  never flags, when none does, and the fit then reports that arm as ``infeasible``. The combined actions are
  then derived from the same decisions at those cutoffs: ``hybrid`` (``rta.detect.hybrid``) and
  the plan's primary candidate ``profiled`` (``rta.eval.hybrid``). If ``profiled`` flags more than
  5% of the pooled cohort, the plan stops before any test world: ``passed`` is false.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rta.detect.pipeline import action_for, write_jsonl
from rta.freeze import TUNING_FP_BUDGET

CALIBRATION = tuple(f"v2/cal/{n:02d}" for n in range(1, 9))
ARMS = {"A": "off", "C": "patterns"}
RUN_CUTOFF = 72  # the actions written with the runs; the fit re-derives them at each arm's own cutoff
SCHEMA = "rta-v2-calibration-run-v1"
NEVER_FLAGS = 101  # fit_cutoff's answer when no cutoff from 1 to 100 meets the budget
PIN_KEYS = ("model", "cli_version", "effort", "config_sha256", "system_prompt_sha256", "schema_sha256")
WAVES = frozenset({1, 2, 3})  # calibration worlds are scored on every wave (docs/v2-novel-detection.md)


def check_scenario(scenario: str) -> None:
    if scenario not in CALIBRATION:
        raise ValueError(f"v2 calibration runs take only v2/cal/01-08, not {scenario!r}")


def run_id_for(scenario: str, arm: str) -> str:
    check_scenario(scenario)
    if arm not in ARMS:
        raise ValueError(f"v2 calibration runs arms A and C only, not {arm!r}")
    return f"v2-cal-{scenario.rsplit('/', 1)[1]}-arm-{arm}-model"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def replay(scenario: str, arm: str, runner: Any, settings: Any = None) -> tuple[Any, Any, str]:
    """One calibration world, one arm, in memory: (world, result, run id). ``runner`` is a model
    client (or, in planning and the tests, a bare runner). Nothing is written."""
    from rta.detect.agents import make_agents
    from rta.detect.feed import feed_from_campaigns
    from rta.detect.memory import MemoryMode, SharedMemory
    from rta.detect.pipeline import Pipeline
    from rta.world.v2.generator import generate

    run_id = run_id_for(scenario, arm)
    mode = MemoryMode(ARMS[arm])
    world = generate(scenario)  # refuses every test world before building (rta.world.v2.gate)
    accounts = json.loads(json.dumps(world.accounts))
    events = json.loads(json.dumps(world.events))
    gateways: dict[str, Any] = {}
    if mode is not MemoryMode.OFF:
        from rta.config import MekoMode, Settings
        from rta.detect.run import AGENT_NAMES
        from rta.memory import FakeMeko, open_gateway

        settings = settings or Settings()
        if settings.meko_mode is not MekoMode.FAKE:
            raise ValueError("v2 calibration runs use FakeMeko only: set RTA_MEKO_MODE=fake (the default)")
        fake = FakeMeko()
        for name in AGENT_NAMES:
            gateways[name] = open_gateway(settings, agent_id=f"rta-{name}", run_id=run_id, fake=fake)
    try:
        agents = make_agents("model", runner, run_id=run_id)
        pipeline = Pipeline(
            accounts, agents, SharedMemory(mode, gateways), feed_from_campaigns(world.campaigns),
            run_id=run_id, cutoff=RUN_CUTOFF,
        )  # fmt: skip
        result = await pipeline.run(events)
    finally:
        for gateway in gateways.values():
            await gateway.aclose()
    from rta.detect.agents import model_stats

    result.stats["model"] = model_stats(agents)
    return world, result, run_id


async def run(scenario: str, arm: str, client: Any, out: Path, settings: Any = None) -> dict[str, Any]:
    """One model run, prefetched in parallel, then written. Refuses a client that is not strict and
    a run whose record shows a fallback, before writing anything."""
    run_id_for(scenario, arm)
    if not getattr(client, "strict", False):
        raise ValueError("v2 calibration runs allow no rules-only fallback: the model client must be strict")
    if getattr(client, "cache_mode", None) == "shared":
        raise ValueError("v2 calibration runs share no answers: use --model-cache run or off, not shared")
    start = time.perf_counter()
    await client.prefetch(lambda: replay(scenario, arm, client, settings))
    world, result, run_id = await replay(scenario, arm, client, settings)
    seconds = time.perf_counter() - start
    record = result.stats["model"] or {}
    if record.get("fallbacks", 0):
        raise ValueError(f"{run_id}: {record['fallbacks']} model calls fell back to the rules; not written")
    directory = out / run_id
    write_jsonl(directory / "decisions.jsonl", json.loads(json.dumps(result.decisions)))
    write_jsonl(directory / "trace.jsonl", json.loads(json.dumps(result.traces)))
    summary = {
        "schema": SCHEMA,
        "run_id": run_id,
        "scenario": scenario,
        "arm": arm,
        "memory": ARMS[arm],
        "agents": "model",
        "meko": "fake",
        "cutoff": RUN_CUTOFF,
        "generator_version": world.manifest["generator_version"],
        "config_sha256": world.manifest["config_sha256"],
        "seconds": round(seconds, 2),
        "decisions_sha256": _sha(directory / "decisions.jsonl"),
        "trace_sha256": _sha(directory / "trace.jsonl"),
        "model": record,
    }
    from rta.world.generator import dumps_json

    (directory / "summary.json").write_bytes(dumps_json(summary))
    return {**summary, "directory": str(directory)}


async def plan(scenarios: Sequence[str], arms: Sequence[str]) -> list[dict[str, Any]]:
    """What the runs would ask, with no call: case views and distinct inputs per run."""
    from rta.detect.model_client import ModelClient
    from rta.detect.model_pin import load

    pin = load()
    rows = []
    for scenario in scenarios:
        for arm in arms:
            planner = ModelClient(None, cache_mode="off", pin=pin)
            await planner.prefetch(lambda s=scenario, a=arm, p=planner: replay(s, a, p))
            rows.append({
                "run_id": run_id_for(scenario, arm), "views": planner.collected_asks,
                "distinct_inputs": len(planner.take_collected()),
            })  # fmt: skip
    return rows


def status(out: Path) -> list[dict[str, Any]]:
    rows = []
    for scenario in CALIBRATION:
        for arm in ARMS:
            run_id = run_id_for(scenario, arm)
            path = out / run_id / "summary.json"
            done = path.is_file()
            row: dict[str, Any] = {"run_id": run_id, "done": done}
            if done:
                model = json.loads(path.read_text(encoding="utf-8")).get("model") or {}
                row["cli_calls"] = model.get("cli_calls")
            rows.append(row)
    return rows


@dataclass
class Loaded:
    scenario: str
    arm: str
    world: Any
    decisions: list[dict[str, Any]]
    traces: list[dict[str, Any]]
    summary: dict[str, Any]


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def model_problems(model: Any, pin: Mapping[str, Any]) -> list[str]:
    """What makes a saved run's model record unusable for the fit: a fallback, no model call, a
    client that was not strict, a shared answer cache, or another pin than ``pin``."""
    if not isinstance(model, dict):
        return ["no model record"]
    problems = []
    if model.get("fallbacks") != 0 or not model.get("views_asked"):
        problems.append("its model record shows a fallback or no model call")
    if model.get("strict") is not True:
        problems.append("its model client was not strict")
    if model.get("cache") not in ("run", "off"):
        problems.append(f"its answer cache was {model.get('cache')!r}, not run or off")
    recorded = model.get("pin") if isinstance(model.get("pin"), dict) else {}
    problems += [
        f"model pin {key} is {recorded.get(key)!r}, pinned {pin[key]!r}"
        for key in PIN_KEYS
        if recorded.get(key) != pin[key]
    ]
    return problems


def load(out: Path, scenario: str, arm: str, world: Any, pin: Mapping[str, Any] | None = None) -> Loaded:
    """A saved run, checked against its identity, the model pin (``rta/detect/model_pin.json`` by
    default) and the world built again; raises ValueError."""
    if pin is None:
        from rta.detect.model_pin import load as load_pin

        pin = load_pin()
    run_id = run_id_for(scenario, arm)
    directory = out / run_id
    if not (directory / "summary.json").is_file():
        raise ValueError(f"{run_id}: missing; run it first (rta v2cal run)")
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    expected = {
        "schema": SCHEMA, "run_id": run_id, "scenario": scenario, "arm": arm, "memory": ARMS[arm],
        "agents": "model", "meko": "fake", "cutoff": RUN_CUTOFF,
        "generator_version": world.manifest["generator_version"],
        "config_sha256": world.manifest["config_sha256"],
        "decisions_sha256": _sha(directory / "decisions.jsonl"),
        "trace_sha256": _sha(directory / "trace.jsonl"),
    }  # fmt: skip
    wrong = sorted(k for k, v in expected.items() if summary.get(k) != v)
    if wrong:
        raise ValueError(f"{run_id}: does not match its identity ({', '.join(wrong)})")
    problems = model_problems(summary.get("model"), pin)
    if problems:
        raise ValueError(f"{run_id}: {'; '.join(problems)}")
    decisions = _jsonl(directory / "decisions.jsonl")
    if [d["event_id"] for d in decisions] != [e["event_id"] for e in world.events]:
        raise ValueError(f"{run_id}: its decisions are not one per world event, in order")
    return Loaded(scenario, arm, world, decisions, _jsonl(directory / "trace.jsonl"), summary)


def actions_at(
    decisions: Sequence[Mapping[str, Any]], traces: Sequence[Mapping[str, Any]], cutoff: int
) -> list[str]:
    """Each decision's action at ``cutoff``, as the pipeline would have written it: a case update's
    block guard comes from its trace line, and a standing decision keeps its case's last guard."""
    guards = {t["event_id"]: bool(t["guard"]["allows_block"]) for t in traces}
    case_guard: dict[str, bool] = {}
    actions = []
    for d in decisions:
        case = d["case_id"]
        if d["agent_called"]:
            case_guard[case] = guards[d["event_id"]]
        guard = case_guard.get(case, False) if case is not None else False
        actions.append(action_for(d["score"], cutoff, guard_ok=guard, in_case=case is not None))
    return actions


def fit(out: Path) -> dict[str, Any]:
    """The cutoffs of A and C on the eight calibration worlds and the combined actions' budget
    check. Reads the saved runs only; refuses before fitting if any run is missing or wrong."""
    from rta.detect.hybrid import hybrid_action
    from rta.detect.model_pin import load as load_pin
    from rta.detect.profiles import Profiles
    from rta.detect.score import score_run
    from rta.eval.harness import WorldRun, fit_cutoff
    from rta.eval.hybrid import matched_updates
    from rta.world.v2.generator import generate

    pin = load_pin()
    loaded: dict[str, list[Loaded]] = {arm: [] for arm in ARMS}
    problems = []
    for scenario in CALIBRATION:
        world = generate(scenario)
        for arm in ARMS:
            try:
                loaded[arm].append(load(out, scenario, arm, world, pin))
            except (OSError, ValueError, KeyError) as exc:
                problems.append(str(exc))
    if problems:
        raise ValueError("cannot fit: " + "; ".join(problems))
    cutoffs = {}
    for arm, runs in loaded.items():
        world_runs = [WorldRun(0, r.world, r.decisions, WAVES) for r in runs]
        cutoffs[arm] = fit_cutoff(world_runs, float(TUNING_FP_BUDGET))
    totals: dict[str, dict[str, Any]] = {}
    per_world = []
    cohort = 0
    campaigns: dict[str, int] = {}
    for a, c in zip(loaded["A"], loaded["C"], strict=True):
        world = a.world
        base = actions_at(a.decisions, a.traces, cutoffs["A"]["cutoff"])
        memory = actions_at(c.decisions, c.traces, cutoffs["C"]["cutoff"])
        # The trace lines carry the actions written with the run, so the cross-check reads those.
        matched = matched_updates(out / c.summary["run_id"] / "trace.jsonl", c.summary["run_id"], c.decisions)
        gate = Profiles(world.accounts)
        variants: dict[str, list[dict[str, Any]]] = {k: [] for k in ("A", "C", "hybrid", "profiled")}
        for event, d_a, act_a, act_c in zip(world.events, a.decisions, base, memory, strict=True):
            eid = event["event_id"]
            row = {"event_id": eid, "account_id": event["account_id"], "score": d_a["score"]}
            combined = hybrid_action(act_a, act_c, matched_pattern=eid in matched)
            variants["A"].append({**row, "action": act_a})
            variants["C"].append({**row, "action": act_c})
            variants["hybrid"].append({**row, "action": combined})
            variants["profiled"].append({**row, "action": combined if gate.observe(event) else act_a})
        world_row: dict[str, Any] = {"scenario": a.scenario}
        for name, decisions in variants.items():
            result = score_run(world, decisions, waves=WAVES)
            t = totals.setdefault(name, {"caught_before_by_wave": {}, "false_positive_customers": 0,
                                         "downgrades_versus_A": 0})  # fmt: skip
            for wave, n in result["caught_before_by_wave"].items():
                t["caught_before_by_wave"][wave] = t["caught_before_by_wave"].get(wave, 0) + n
            t["false_positive_customers"] += result["benign_fp_customers"]
            world_row[name] = result["benign_fp_customers"]
            if name == "A":
                cohort += result["benign_cohort"]
                for wave, n in result["campaigns_by_wave"].items():
                    campaigns[wave] = campaigns.get(wave, 0) + n
        rank = {"allow": 0, "step_up": 1, "hold": 2, "block": 3}
        for name in ("C", "hybrid", "profiled"):
            totals[name]["downgrades_versus_A"] += sum(
                rank[v["action"]] < rank[b] for v, b in zip(variants[name], base, strict=True)
            )
        per_world.append(world_row)
    limit = float(TUNING_FP_BUDGET) * cohort
    for t in totals.values():
        t["within_pooled_5_percent"] = t["false_positive_customers"] <= limit
    return {
        "study": "v2 calibration (step 1 of docs/v2-protocol.md)",
        "worlds": list(CALIBRATION),
        "cutoffs": {arm: f["cutoff"] for arm, f in cutoffs.items()},
        # 101 never flags: no cutoff from 1 to 100 kept this arm within the budget.
        "infeasible": sorted(arm for arm, f in cutoffs.items() if f["cutoff"] == NEVER_FLAGS),
        "fits": cutoffs,
        "benign_cohort": cohort,
        "budget_customers": limit,
        "campaigns_by_wave": campaigns,
        "results": totals,
        "per_world_false_positives": per_world,
        "model_calls": {
            r.summary["run_id"]: (r.summary["model"] or {}).get("cli_calls")
            for runs in loaded.values()
            for r in runs
        },
        "passed": totals["profiled"]["within_pooled_5_percent"],
    }
