"""FakeMeko's agreement with live Meko: retrieval hit@3 and decision agreement (step 6 of "How
many worlds run live"; gap G7 and item R4 of ``docs/tuning-freeze.md``; ``docs/agreement.md``).

The comparison reads two existing runs of the same arm on the same world, one on FakeMeko and one
on live Meko, and makes no Meko or model call: it constructs no gateway, client or agent and
replays nothing. Both numbers are descriptive, never a test.

**Retrieval hit@3.** A case update's memory read is its pattern search: one search of the
patterns datapack with the update's behaviour query and a limit of three (``RECALL_LIMIT``). The
query and the limit come from the case window's signal names and steps, which are computed from
the world's events alone, and pattern ids are given in the order the analyst feed confirms
campaigns, in process. So a case update on the same event in both runs makes the same read, and a
pattern id names the same confirmed pattern in both. The relevant items of an update are the
confirmed patterns that code verification **accepted on live Meko** (``memories_used`` entries of
the patterns datapack with ``verified`` true): the protocol counts a recalled pattern only when
code verifies it, never by its search score, and live Meko is what FakeMeko stands in for. An
update is a **hit** when every one of them is among the pattern ids of FakeMeko's top 3 for the
same event (its first three patterns-datapack entries, in Meko's order). hit@3 is the share of
hits among the live updates with at least one accepted pattern; it is undefined (``None``) when
there are none. A live update with no FakeMeko update on its event counts as a miss: FakeMeko
made no read there. Case updates that only FakeMeko has, and FakeMeko's acceptances that live
did not make, have no relevant item and are only counted.

**Decision agreement.** The share of world events whose action is the same in both runs, each
run's action at its own backend's τ for the arm (the ``cutoff`` its summary records), with the
counts of every pair of actions. Both runs decide exactly one action per world event, so no event
is unmatched.

**Refusals.** The comparison is refused, naming every problem, when the runs are not the same
arm's runs of the same world at the given cutoffs: a missing or unreadable output, a run id,
seed, agents, memory or poisoning that is not the arm's, a generator version that is not the
code's, a cutoff that is not the backend's τ, a ``decisions.jsonl`` that is not the one its summary
names (``decisions_sha256``), decisions that are not one per world event with the policy's action
at τ, a trace line of another run or two trace lines of one event, model runs under different
pins, an arm with no memory (it makes no Meko call, so one run serves both backends), or the same
directory given twice. The live run must be a completed live-path run (``live.json`` with a live
or record backend and status ``completed``, of the same run id and seed), and the FakeMeko run a
plain FakeMeko run (``run_world``'s or ``run_world_model``'s outputs, its run id exactly the
arm's, no ``live.json``). ``stand_in`` lets a FakeMeko run stand in for the live one, for
development and tests; the report then says so.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rta.detect.memory import RECALL_LIMIT
from rta.eval.arms import Arm
from rta.world.generator import GENERATOR_VERSION

TOP_K = RECALL_LIMIT  # the pattern search's limit, so FakeMeko's top 3 is all it returned
PATTERNS_PACK = "patterns"
LIVE_BACKENDS = frozenset({"live", "record"})  # live.json's backend of a run on live Meko
ACTIONS = ("allow", "step_up", "hold", "block")
# The model pin's values both runs must share (``ModelClient.record``'s ``pin``).
PIN_KEYS = ("model", "cli_version", "effort", "config_sha256", "system_prompt_sha256", "schema_sha256")


class AgreementError(ValueError):
    """The two runs cannot be compared: an output is missing, or they do not match."""


@dataclass
class Run:
    """One run's outputs, as read from its directory."""

    label: str  # "FakeMeko" or "live"
    directory: Path
    summary: dict[str, Any]
    decisions: list[dict[str, Any]]
    decisions_sha256: str
    traces: list[dict[str, Any]]
    live: dict[str, Any] | None  # live.json, for a live-path run


def _jsonl(path: Path) -> tuple[list[Any], bytes]:
    raw = path.read_bytes()
    return [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()], raw


def read_run(directory: Path, label: str) -> Run:
    """A run's summary, decisions, trace and ``live.json`` (if any); refuses a missing or
    unreadable output."""
    if not directory.is_dir():
        raise AgreementError(f"{label} run {directory}: no such run directory")
    try:
        summary = json.loads((directory / "summary.json").read_text("utf-8"))
        decisions, raw = _jsonl(directory / "decisions.jsonl")
        traces, _ = _jsonl(directory / "trace.jsonl")
        live_path = directory / "live.json"
        live = json.loads(live_path.read_text("utf-8")) if live_path.exists() else None
    except (OSError, ValueError) as exc:
        raise AgreementError(
            f"{label} run {directory}: its outputs are incomplete ({exc.__class__.__name__}: {exc})"
        ) from None
    if not isinstance(summary, dict) or not (live is None or isinstance(live, dict)):
        raise AgreementError(f"{label} run {directory}: its summary or live.json is not an object")
    if not all(isinstance(d, dict) for d in decisions) or not all(isinstance(t, dict) for t in traces):
        raise AgreementError(f"{label} run {directory}: a decision or trace line is not an object")
    return Run(label, directory, summary, decisions, hashlib.sha256(raw).hexdigest(), traces, live)


def _identity_problems(run: Run, arm: Arm, seed: int, tau: int, *, exact_id: bool) -> list[str]:
    from rta.detect.run import run_id_for

    s, out = run.summary, []
    run_id = run_id_for(seed, arm.memory, arm.agents, arm.poisoning)
    got = s.get("run_id")
    if not isinstance(got, str) or not (got == run_id or (not exact_id and got.startswith(run_id + "-"))):
        expected = repr(run_id) if exact_id else f"{run_id!r} or a live run id that starts with it"
        out.append(f"run_id is {got!r}, expected {expected}")
    expected_fields = {
        "seed": seed,
        "agents": arm.agents,
        "memory": arm.memory,
        "poisoning": arm.poisoning,
        "generator_version": GENERATOR_VERSION,
        "cutoff": tau,
    }
    out += [
        f"{key} is {s.get(key)!r}, expected {value!r}"
        for key, value in expected_fields.items()
        if s.get(key) != value
    ]
    if s.get("decisions_sha256") != run.decisions_sha256:
        out.append("its decisions.jsonl is not the one its summary records (decisions_sha256)")
    return out


def _trace_problems(run: Run) -> list[str]:
    run_id = run.summary.get("run_id")
    events = [t.get("event_id") for t in run.traces]
    if not all(isinstance(e, str) for e in events):
        return ["a trace line has no event id"]
    if len(set(events)) != len(events):
        return ["two trace lines are of the same event (one case update per event)"]
    if any(t.get("run_id") != run_id for t in run.traces):
        return [f"a trace line is not of run {run_id!r}"]
    if not all(isinstance(t.get("memories_used"), list) for t in run.traces):
        return ["a trace line has no list of memories used"]
    if not all(isinstance(m, dict) for t in run.traces for m in t["memories_used"]):
        return ["a memory used in a trace line is not an object"]
    return []


def _backend_problems(fake: Run, live: Run, stand_in: bool) -> list[str]:
    out = []
    if fake.live is not None:
        out.append("the FakeMeko run has a live.json: it is a live-path run, not a FakeMeko run")
    record = live.live
    if record is None:
        if not stand_in:
            out.append("the live run has no live.json (a FakeMeko run stands in only with stand_in)")
        return out
    if not stand_in and record.get("backend") not in LIVE_BACKENDS:
        out.append(f"the live run's backend is {record.get('backend')!r}, not live Meko")
    if record.get("status") != "completed":
        out.append(f"the live run's status is {record.get('status')!r}, not 'completed'")
    for key in ("run_id", "seed", "agents", "memory"):
        if record.get(key) != live.summary.get(key):
            got, own = record.get(key), live.summary.get(key)
            out.append(f"the live run's live.json has {key} {got!r}, its summary {own!r}")
    return out


def _pin(run: Run) -> dict[str, Any] | None:
    stats = run.summary.get("stats")
    model = stats.get("model") if isinstance(stats, dict) else None
    pin = model.get("pin") if isinstance(model, dict) else None
    return {key: pin.get(key) for key in PIN_KEYS} if isinstance(pin, dict) else None


def check_pair(
    fake: Run, live: Run, *, arm: Arm, seed: int, tau_fake: int, tau_live: int, stand_in: bool = False
) -> None:
    """Refuse two runs that are not ``arm``'s runs of ``seed`` at the backends' cutoffs (see the
    module docstring); raises ``AgreementError`` naming every problem."""
    from rta.detect.run import check_runnable
    from rta.eval.frozen import _decision_problems
    from rta.world import generate

    if arm.memory == "off":
        raise AgreementError(f"arm {arm.name} makes no Meko call: one run serves both backends")
    if fake.directory.resolve() == live.directory.resolve():
        raise AgreementError("the FakeMeko and the live run are the same directory")
    check_runnable(seed)
    world = generate(seed)
    problems = []
    for run, tau, exact in ((fake, tau_fake, True), (live, tau_live, False)):
        found = _identity_problems(run, arm, seed, tau, exact_id=exact)
        found += _trace_problems(run)
        found += _decision_problems(run.decisions, world, tau)
        problems += [f"{run.label} run {run.directory.name}: {p}" for p in found]
    problems += _backend_problems(fake, live, stand_in)
    if arm.agents == "model":
        pins = _pin(fake), _pin(live)
        if None in pins:
            problems.append("a model run has no model record with its pin")
        elif pins[0] != pins[1]:
            problems.append("the two runs ran under different model pins")
    if problems:
        raise AgreementError("; ".join(problems))


def _top(trace: Mapping[str, Any]) -> list[str | None]:
    """The pattern ids of the update's top 3 pattern candidates, in Meko's order (None for a
    candidate that names no pattern this run learned)."""
    found = [m for m in trace["memories_used"] if m.get("pack") == PATTERNS_PACK][:TOP_K]
    return [m.get("pattern_id") if isinstance(m.get("pattern_id"), str) else None for m in found]


def _accepted(trace: Mapping[str, Any]) -> set[str]:
    """The confirmed patterns code verification accepted in this update."""
    return {
        m["pattern_id"]
        for m in trace["memories_used"]
        if m.get("pack") == PATTERNS_PACK
        and m.get("verified") is True
        and isinstance(m.get("pattern_id"), str)
    }


def hit_at_3(
    fake_traces: Sequence[Mapping[str, Any]], live_traces: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Retrieval hit@3 and the counts behind it (see the module docstring)."""
    fake = {t["event_id"]: t for t in fake_traces}
    live = {t["event_id"]: t for t in live_traces}
    relevant = hits = unmatched_relevant = fake_only_accepted = 0
    for event_id, trace in live.items():
        accepted = _accepted(trace)
        other = fake.get(event_id)
        if other is not None and _accepted(other) - accepted:
            fake_only_accepted += 1
        if not accepted:
            continue
        relevant += 1
        if other is None:
            unmatched_relevant += 1
        elif accepted <= set(_top(other)):
            hits += 1
    fake_only_accepted += sum(1 for e, t in fake.items() if e not in live and _accepted(t))
    return {
        "hit_at_3": hits / relevant if relevant else None,
        "hits": hits,
        "live_updates_with_accepted_pattern": relevant,
        "misses_without_fake_update": unmatched_relevant,
        "live_updates": len(live),
        "fake_updates": len(fake),
        "matched_updates": len(live.keys() & fake.keys()),
        "live_only_updates": len(live.keys() - fake.keys()),
        "fake_only_updates": len(fake.keys() - live.keys()),
        "fake_updates_accepting_a_pattern_live_did_not": fake_only_accepted,
    }


def decision_agreement(
    fake_decisions: Sequence[Mapping[str, Any]], live_decisions: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """The share of world events with the same action in both runs, and the count of every pair
    of actions (FakeMeko's first). Both runs are already checked to decide every world event once."""
    live = {d["event_id"]: d["action"] for d in live_decisions}
    pairs = Counter((d["action"], live[d["event_id"]]) for d in fake_decisions)
    same = sum(n for (a, b), n in pairs.items() if a == b)
    events = sum(pairs.values())
    return {
        "agreement": same / events if events else None,
        "same": same,
        "events": events,
        "pairs": {f"{a}/{b}": pairs[(a, b)] for a in ACTIONS for b in ACTIONS if pairs[(a, b)]},
    }


def compare(
    fake_dir: Path,
    live_dir: Path,
    *,
    arm: Arm,
    seed: int,
    tau_fake: int,
    tau_live: int,
    stand_in: bool = False,
) -> dict[str, Any]:
    """FakeMeko's agreement with live Meko on one arm's runs of one world: the report as a dict.
    Reads the two run directories only; no Meko or model call."""
    fake, live = read_run(fake_dir, "FakeMeko"), read_run(live_dir, "live")
    check_pair(fake, live, arm=arm, seed=seed, tau_fake=tau_fake, tau_live=tau_live, stand_in=stand_in)
    degradations = live.live.get("degradations") if live.live else None
    return {
        "arm": arm.name,
        "agents": arm.agents,
        "seed": seed,
        "generator_version": GENERATOR_VERSION,
        "stand_in": stand_in,
        "fake": {"run_id": fake.summary["run_id"], "directory": str(fake_dir), "tau": tau_fake},
        "live": {
            "run_id": live.summary["run_id"],
            "directory": str(live_dir),
            "tau": tau_live,
            "backend": live.live.get("backend") if live.live else "FakeMeko (stand-in)",
            "degradations": len(degradations) if isinstance(degradations, list) else 0,
        },
        "retrieval": hit_at_3(fake.traces, live.traces),
        "decisions": decision_agreement(fake.decisions, live.decisions),
    }


def _share(value: float | None) -> str:
    return "undefined" if value is None else f"{value:.3f}"


def render(report: Mapping[str, Any]) -> str:
    r, d = report["retrieval"], report["decisions"]
    live = report["live"]
    lines = [
        f"FakeMeko's agreement with live Meko: arm {report['arm']} ({report['agents']} agents), "
        f"world {report['seed']} (descriptive, not a test)",
    ]
    if report["stand_in"]:
        lines.append("STAND-IN: the 'live' run is not a live Meko run; nothing here is about live Meko")
    lines += [
        f"FakeMeko run {report['fake']['run_id']} at τ = {report['fake']['tau']}; "
        f"live run {live['run_id']} ({live['backend']}) at τ = {live['tau']}, "
        f"{live['degradations']} degradations",
        f"retrieval hit@3: {_share(r['hit_at_3'])} ({r['hits']} of "
        f"{r['live_updates_with_accepted_pattern']} live case updates with an accepted confirmed pattern; "
        f"{r['misses_without_fake_update']} of the misses had no FakeMeko update on the event)",
        f"case updates: {r['matched_updates']} on the same event, {r['live_only_updates']} live only, "
        f"{r['fake_only_updates']} FakeMeko only; FakeMeko accepted a pattern live did not in "
        f"{r['fake_updates_accepting_a_pattern_live_did_not']}",
        f"decision agreement: {_share(d['agreement'])} ({d['same']} of {d['events']} world events with "
        "the same action)",
        "action pairs (FakeMeko/live): " + (", ".join(f"{k} {v}" for k, v in d["pairs"].items()) or "none"),
    ]
    return "\n".join(lines)
