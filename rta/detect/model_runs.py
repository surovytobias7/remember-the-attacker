"""Model runs: prefetched runs and fits, planning, and a smoke test.

- ``run_world_model`` and ``fit_model`` run one world and fit the cutoff with model agents, each
  world after the client's parallel prefetch (``ModelClient.prefetch``). They score the shown waves
  only (1 and 2): the fit reads benign scores only, as the harness's, and no withheld campaign is
  scored or written. ``fit_model`` with ``poisoning`` fits arm D's or D-naive's own cutoff from the
  same tuning runs that record its model usage.
- **No rules-only fallback in a tuning run.** A run on a tuning world (``fit_model`` always) needs
  a strict client (``ModelClient(strict=True)``, which fails the run on a call whose retries ran
  out) and is refused before any call otherwise; after the run its record must show no fallback.
  The record says so: ``"no_fallback": true`` and ``"fallbacks": 0``.
- ``plan_runs`` counts what a model run would ask, with no call: it replays each world once in
  planning mode (every agent records its case input and returns its rules observation) and counts
  the case views, the distinct inputs (one call each, before retries) and those the answer cache
  already holds, also for the poisoning arms D and D-naive. It scores nothing and prints no
  per-wave figure.
- ``smoke`` makes a handful of real calls to prove the pinned configuration, the retry schedule
  and the cache: it takes the first case inputs of tuning world 0 (arm C's shape), asks them in
  parallel through a fresh client whose very first attempt is made to fail (so it is retried
  under the real schedule, without spending a call), then asks them again through a second
  client, as a restarted run would, which must answer all of them from the cache with no call.
  It reports call counts and timings only: no risk, score, case or campaign.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from rta.detect import model_pin
from rta.detect.answer_cache import AnswerCache
from rta.detect.claude_cli import CliReply, ModelRunFailed
from rta.detect.model_client import ModelClient
from rta.detect.pipeline import DEFAULT_CUTOFF, write_jsonl
from rta.detect.poisoning import Poisoning
from rta.detect.run import replay_world, run_id_for
from rta.eval.harness import PRE_FREEZE_WAVES, WorldRun, fit_cutoff
from rta.world import TUNING_SEEDS, WorldData
from rta.world.generator import dumps_json

SMOKE_SCOPE = "smoke"


def require_strict(client: ModelClient, seed: int) -> None:
    """Refuse, before any call, a tuning run whose client could fall back to the rules."""
    if seed in TUNING_SEEDS and not client.strict:
        raise ValueError(
            f"tuning world {seed} runs with no rules-only fallback: the model client must be strict"
        )


def checked_record(seed: int, record: dict[str, Any] | None) -> dict[str, Any] | None:
    """A tuning run's model record, after checking that no call fell back to the rules (a strict
    client fails the run first, so this only guards it) and marking that it could not."""
    if record is None or seed not in TUNING_SEEDS:
        return record
    if record.get("fallbacks", 0):
        raise ModelRunFailed(
            f"tuning world {seed}: {record['fallbacks']} model calls fell back to the rules;"
            " a tuning run never falls back (an infrastructure failure: run it again)"
        )
    return {**record, "no_fallback": True}


async def replay_model(
    seed: int,
    client: ModelClient,
    *,
    memory: str = "patterns",
    cutoff: int | None = None,
    settings: Any = None,
    poisoning: str = "none",
) -> tuple[WorldData, Any]:
    """``replay_world`` with model agents, after the client's parallel prefetch. In memory. A
    tuning world needs a strict client and its record must show no fallback (``checked_record``)."""
    require_strict(client, seed)

    def replay() -> Any:
        return replay_world(seed, memory=memory, agents="model", cutoff=cutoff, settings=settings,
                            runner=client, poisoning=poisoning)  # fmt: skip

    await client.prefetch(replay)
    world, result = await replay()
    if "model" in result.stats:
        result.stats["model"] = checked_record(seed, result.stats["model"])
    return world, result


def shown_score(seed: int, world: WorldData, decisions: list[dict[str, Any]], cutoff: int) -> dict[str, Any]:
    """The run's results at ``cutoff`` for the shown waves only: a withheld campaign is never
    scored (``WorldRun`` drops it before counting)."""
    run = WorldRun(seed, world, decisions, PRE_FREEZE_WAVES)
    waves = sorted(PRE_FREEZE_WAVES)
    victims = {c["victim_account_id"] for c in world.campaigns}
    stepped = {d["account_id"] for d in decisions if d["action"] == "step_up"} - victims
    return {
        "waves_shown": waves,
        "cutoff": cutoff,
        "campaigns_by_wave": {str(w): run.campaigns(w) for w in waves},
        "caught_before_by_wave": {str(w): run.caught(cutoff, w) for w in waves},
        "benign_cohort": run.cohort,
        "benign_fp_customers": run.fp_customers(cutoff),
        "benign_fp_rate": round(run.fp_customers(cutoff) / run.cohort, 4),
        "benign_customers_stepped_up": len(stepped),
    }


async def run_world_model(
    seed: int,
    out: Path,
    client: ModelClient,
    *,
    memory: str = "patterns",
    cutoff: int | None = None,
    settings: Any = None,
    poisoning: str = "none",
) -> dict[str, Any]:
    """One world with model agents: the decisions, the traces and a summary with the shown waves'
    results only (``shown_score``) and the run's model record. Unlike ``run_world`` it writes no
    copy of the world (``rta world generate`` makes it again) and scores no withheld campaign."""
    world, result = await replay_model(seed, client, memory=memory, cutoff=cutoff, settings=settings,
                                       poisoning=poisoning)  # fmt: skip
    cut = DEFAULT_CUTOFF if cutoff is None else cutoff
    run_id = run_id_for(seed, memory, "model", poisoning)
    directory = out / run_id
    decisions = json.loads(json.dumps(result.decisions))
    write_jsonl(directory / "decisions.jsonl", decisions)
    write_jsonl(directory / "trace.jsonl", result.traces)
    if Poisoning(poisoning) is not Poisoning.NONE:
        write_jsonl(directory / "injected_decisions.jsonl", result.injected_decisions)
    within = fit_cutoff([WorldRun(seed, world, decisions, frozenset())], 0.05)["cutoff"]
    summary = {
        "run_id": run_id,
        "seed": seed,
        "agents": "model",
        "stats": result.stats,
        "score": shown_score(seed, world, decisions, cut),
        "at_smallest_cutoff_within_5pct": shown_score(seed, world, decisions, within),
    }
    (directory / "summary.json").write_bytes(dumps_json(summary))
    return {**summary, "directory": str(directory)}


async def fit_model(
    out: Path,
    client: ModelClient,
    *,
    memory: str,
    settings: Any = None,
    budget: float = 0.05,
    poisoning: str = "none",
) -> dict[str, Any]:
    """The protocol's operating point for model agents: both tuning worlds replayed in turn (each
    prefetched, each restoring the isolated configuration once), then the smallest cutoff at which
    at most ``budget`` of the pooled benign cohort is flagged (``rta.eval.harness.fit_cutoff``, which
    reads benign scores only). The tuning worlds' waves 1 and 2 are then counted at that cutoff;
    no withheld campaign is scored. Writes ``fit-memory-<mode>-model.json`` under ``out``: the fit,
    those counts and each run's model record; no decision, trace or world.

    ``poisoning`` (``governed`` or ``naive``, on ``patterns`` memory) fits arm D's or D-naive's own
    cutoff. Those runs are the arm's tuning runs, which record its model usage in any case, so the
    fit costs no extra call. Their injected contacts' decisions are kept apart (``replay_world``),
    so the fit reads the world's benign cohort only, as for every other arm. The file is then
    ``fit-memory-patterns-model-poisoning-<governed|naive>.json``."""
    if not client.strict:
        raise ValueError("a fit is a tuning run: no rules-only fallback, so the model client must be strict")
    runs, records = [], {}
    for seed in TUNING_SEEDS:
        world, result = await replay_model(
            seed, client, memory=memory, settings=settings, poisoning=poisoning
        )
        runs.append(WorldRun(seed, world, json.loads(json.dumps(result.decisions)), frozenset()))
        records[run_id_for(seed, memory, "model", poisoning)] = result.stats.get("model")
    fit = fit_cutoff(runs, budget)
    kept = ("campaigns_by_wave", "caught_before_by_wave", "benign_fp_customers", "benign_cohort")
    worlds = []
    for run in runs:
        shown = shown_score(run.seed, run.world, run.decisions, fit["cutoff"])
        worlds.append({"seed": run.seed, **{k: shown[k] for k in kept}})
    report = {
        **fit,
        "memory": memory,
        "poisoning": Poisoning(poisoning).value,
        "agents": "model",
        "budget": budget,
        "waves_shown": sorted(PRE_FREEZE_WAVES),
        "worlds": worlds,
        "model": records,
    }
    out.mkdir(parents=True, exist_ok=True)
    arm = Poisoning(poisoning)
    suffix = "" if arm is Poisoning.NONE else f"-poisoning-{arm.value}"
    path = out / f"fit-memory-{memory}-model{suffix}.json"
    path.write_bytes(dumps_json(report))
    return {**report, "file": str(path)}


def planned_shapes(memories: Sequence[str], poisonings: Sequence[str]) -> list[tuple[str, str]]:
    """The (memory, poisoning) shapes a plan counts: every memory mode without poisoning, and each
    poisoning arm on ``patterns`` memory, the only memory it runs on."""
    shapes = [(m, "none") for m in memories] if "none" in poisonings else []
    return shapes + [("patterns", p) for p in poisonings if p != "none"]


async def plan_runs(
    seeds: Sequence[int],
    memories: Sequence[str],
    *,
    cache: AnswerCache | None = None,
    poisonings: Sequence[str] = ("none",),
) -> list[dict[str, Any]]:
    pin = model_pin.load()
    rows = []
    for memory, poisoning in planned_shapes(memories, poisonings):
        for seed in seeds:
            planner = ModelClient(None, cache_mode="off", pin=pin)
            await planner.prefetch(
                lambda s=seed, m=memory, p=planner, x=poisoning: replay_world(
                    s, memory=m, agents="model", runner=p, poisoning=x
                )
            )
            views = planner.collected_asks
            requests = planner.take_collected()
            cached = 0
            if cache is not None:
                for request in requests:
                    reply = cache.get(request.determinants)
                    cached += reply is not None and request.validate(reply) is not None
            rows.append({
                "run_id": run_id_for(seed, memory, "model", poisoning), "seed": seed, "memory": memory,
                "poisoning": poisoning,
                "views": views, "distinct_inputs": len(requests), "cached": cached,
            })  # fmt: skip
    return rows


class _FailFirst:
    """The CLI, except that the very first attempt fails as a transient error without a call."""

    def __init__(self, cli: Any) -> None:
        self.cli = cli
        self.injected = 0

    @property
    def login(self) -> str:
        return self.cli.login

    def restore(self) -> Any:
        return self.cli.restore()

    def version(self) -> str:
        return self.cli.version()

    def login_wait(self, now: float) -> float:
        return self.cli.login_wait(now)

    def after_call(self) -> None:
        self.cli.after_call()

    def call(self, system: str, prompt: str, schema: Mapping[str, Any]) -> CliReply:
        if not self.injected:
            self.injected = 1
            return CliReply("transient", detail="injected_failure")
        return self.cli.call(system, prompt, schema)


async def smoke(*, calls: int, parallel: int, cache_dir: Path) -> dict[str, Any]:
    planner = ModelClient(None, cache_mode="off")
    await planner.prefetch(lambda: replay_world(0, memory="patterns", agents="model", runner=planner))
    requests = planner.take_collected()[:calls]

    async def ask_all(client: ModelClient) -> tuple[list[Any], float]:
        semaphore = asyncio.Semaphore(parallel)

        async def one(request: Any) -> Any:
            async with semaphore:
                return await client.ask(SMOKE_SCOPE, request.channel, request.system, request.prompt,
                                        request.schema, request.validate)  # fmt: skip

        start = time.monotonic()
        answers = await asyncio.gather(*(one(r) for r in requests))
        return answers, time.monotonic() - start

    first = ModelClient.from_settings(parallel=parallel, cache_dir=cache_dir)
    flaky = _FailFirst(first.cli)
    first.cli = flaky
    first.begin_run(SMOKE_SCOPE)
    answers, seconds = await ask_all(first)
    one = first.record(SMOKE_SCOPE)
    real_calls = one["cli_calls"] - flaky.injected

    second = ModelClient.from_settings(parallel=parallel, cache_dir=cache_dir)
    second.begin_run(SMOKE_SCOPE)
    again, seconds_again = await ask_all(second)
    two = second.record(SMOKE_SCOPE)

    changed = dict(requests[0].determinants, scope=SMOKE_SCOPE, prompt=requests[0].prompt + " ")
    return {
        "pin": one["pin"],
        "init_seen": one["init_seen"],
        "login": one["login"],
        "inputs": len(requests),
        "first": {
            "answers": sum(a.status == "model" for a in answers),
            "fallbacks": one["fallbacks"],
            "fallback_reasons": one["fallback_reasons"],
            "injected_failures": flaky.injected,
            "retries": one["retries"],
            "retry_reasons": one["retry_reasons"],
            "real_cli_calls": real_calls,
            "pauses": one["pauses"],
            "wall_seconds": round(seconds, 1),
            "mean_call_seconds": round(one["call_seconds"] / real_calls, 2) if real_calls else None,
            "calls_per_minute": round(real_calls / seconds * 60, 2) if seconds else None,
            "tokens": one["tokens"],
        },
        "second": {
            "from_cache": two["answers"]["from_cache"],
            "cli_calls": two["cli_calls"],
            "wall_seconds": round(seconds_again, 2),
            "answers": sum(a.status == "cached" for a in again),
        },
        "changed_input_served": second.cache.get(changed) is not None if second.cache else None,
    }
