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
pattern id names the same confirmed pattern in both. (An update whose window has no signal name,
an exact indicator match alone, searches nothing; it has no accepted pattern in either run.) The
relevant items of an update are the confirmed patterns that code verification **accepted on live
Meko** (``memories_used`` entries of the patterns datapack with ``verified`` true): the protocol
counts a recalled pattern only when code verifies it, never by its search score, and live Meko is
what FakeMeko stands in for. An update is a **hit** when every one of them is among the pattern
ids of FakeMeko's top 3 for the same event (its first three patterns-datapack entries, in Meko's
order). Verification depends only on the pattern's and the case's steps, kept in process, so a
pattern accepted on live and present in FakeMeko's top 3 for the same event passes the same
verification there: a hit means FakeMeko's run accepted every pattern live Meko's did on that
update. hit@3 is the share of hits among the live updates with at least one accepted pattern; it
is undefined (``None``) when there are none. A live update with no FakeMeko update on its event
counts as a miss: FakeMeko made no read there. Case updates that only FakeMeko has, and FakeMeko's
acceptances that live did not make, have no relevant item and are only counted.

In these worlds hit@3 cannot fail: at most three patterns are stored, and FakeMeko returns all of them
on every search. The report therefore adds measures of live Meko's own search that can
(``rta.eval.live_retrieval``).

**Decision agreement.** The share of world events whose action is the same in both runs, each
run's action at its own backend's τ for the arm (the ``cutoff`` its summary records), with the
counts of every pair of actions. Both runs decide exactly one action per world event, so no event
is unmatched.

**Refusals.** The comparison is refused, naming the problems found, when the runs are not the same
arm's runs of the same world at the given cutoffs: a missing or unreadable output, a run id,
seed, agents, memory or poisoning that is not the arm's, a generator version that is not the
code's, a cutoff that is not the backend's τ, a ``decisions.jsonl`` that is not the one its summary
names (``decisions_sha256``), decisions that are not one per world event with the policy's action
at τ or whose fields do not have their types, a trace that is not the decisions' own (a line of
another run, two lines of one event, a memory used that names no datapack, a line without its
guard, a pattern candidate without a verdict or an accepted one without its
pattern id, or not exactly one line per decision that called the agents, in order,
with its case, score and action), an action at or above τ that is not ``block`` exactly when its
case's guard allows one, a model run that did not run under the code's pin, strict, with no
fallback and no cached answer (the checks of ``rta eval --frozen``), a rules run with a model
record, an arm with no memory (it makes no Meko call, so one run serves both backends), a
poisoning arm (the live path refuses them), or the same directory given twice. The live run must
be a completed live-path run (its run id the arm's id plus the live path's UTC stamp and random
suffix, and a ``live.json`` with a live or record backend and status ``completed``, of the same run
id, seed, agents and memory), and the FakeMeko run a plain FakeMeko run (``run_world``'s or
``run_world_model``'s outputs, its run id exactly the arm's, or ``rta reported``'s, its run id the
arm's plus a UTC stamp and random suffix, named by its ``run.json``, and then neither a
``failure.json`` nor a write in doubt; no ``live.json``). ``stand_in`` lets a
FakeMeko run stand in for the live one, for development and tests: a plain FakeMeko run (no
``live.json``, the arm's exact run id) or a live-path dry run (backend ``fake-dry-run``, a stamped
run id), never a live Meko run; the report then says so.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rta.detect.memory import RECALL_LIMIT
from rta.eval.arms import Arm
from rta.eval.live_retrieval import live_retrieval, render_live_retrieval
from rta.world.generator import GENERATOR_VERSION

TOP_K = RECALL_LIMIT  # the pattern search's limit, so FakeMeko's top 3 is all it returned
PATTERNS_PACK = "patterns"
PACKS = frozenset({"signals", PATTERNS_PACK})  # the datapacks a trace's memories_used names
LIVE_BACKENDS = frozenset({"live", "record"})  # live.json's backend of a run on live Meko
DRY_RUN_BACKEND = "fake-dry-run"  # live.json's backend of the live path's dry run on FakeMeko
# The live path's run id after the arm's id: the UTC start and a random suffix (``new_run_id``).
PATTERN_ID = re.compile(r"pattern-\d+")  # ``SharedMemory.learn``'s pattern ids
LIVE_SUFFIX = re.compile(r"-\d{8}T\d{6}Z-[0-9a-f]{6}")
ACTIONS = ("allow", "step_up", "hold", "block")
# The model pin's values a model run's record must show (``ModelClient.record``'s ``pin``).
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
        has_live = live_path.exists()
        live = json.loads(live_path.read_text("utf-8")) if has_live else None
    except (OSError, ValueError, RecursionError) as exc:  # RecursionError: JSON nested too deep
        raise AgreementError(
            f"{label} run {directory}: its outputs are incomplete ({exc.__class__.__name__}: {exc})"
        ) from None
    if not isinstance(summary, dict) or (has_live and not isinstance(live, dict)):
        raise AgreementError(f"{label} run {directory}: its summary or live.json is not an object")
    if not all(isinstance(d, dict) for d in decisions) or not all(isinstance(t, dict) for t in traces):
        raise AgreementError(f"{label} run {directory}: a decision or trace line is not an object")
    return Run(label, directory, summary, decisions, hashlib.sha256(raw).hexdigest(), traces, live)


def _run_id_ok(got: Any, run_id: str, kind: str, directory: Path) -> bool:
    """``fake``: the arm's id, exactly (``run_world``) or with ``rta reported``'s stamp and suffix
    when the run's own ``run.json`` (which only ``rta reported`` writes) names that id;
    ``stand-in`` (a FakeMeko run standing in for the live one, without ``live.json``): exactly the
    arm's id; ``live``: the arm's id plus the live path's stamp and suffix."""
    if not isinstance(got, str):
        return False
    if kind == "stand-in":
        return got == run_id
    stamped = got.startswith(run_id) and LIVE_SUFFIX.fullmatch(got[len(run_id) :]) is not None
    if kind != "fake":
        return stamped
    return got == run_id or (stamped and _reported_run_id(directory) == got)


def _reported_run_id(directory: Path) -> Any:
    """The run id in ``rta reported``'s ``run.json`` (``rta.detect.reported``), or None."""
    try:
        started = json.loads((directory / "run.json").read_text("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return started.get("run_id") if isinstance(started, dict) else None


def _identity_problems(run: Run, arm: Arm, seed: int, tau: int, *, kind: str) -> list[str]:
    from rta.detect.run import run_id_for

    s, out = run.summary, []
    run_id = run_id_for(seed, arm.memory, arm.agents, arm.poisoning)
    got = s.get("run_id")
    if not _run_id_ok(got, run_id, kind, run.directory):
        expected = {
            "fake": repr(run_id),
            "stand-in": repr(run_id),
            "live": f"{run_id!r} plus the live path's stamp and suffix",
        }[kind]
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
    if not all(
        isinstance(m.get("pack"), str) and m["pack"] in PACKS for t in run.traces for m in t["memories_used"]
    ):
        return [f"a memory used in a trace line names no datapack of {sorted(PACKS)}"]
    patterns = [m for t in run.traces for m in t["memories_used"] if m["pack"] == PATTERNS_PACK]
    if not all(isinstance(m.get("verified"), bool) for m in patterns):
        return ["a pattern candidate in a trace line has no verdict (verified)"]
    if not all(
        isinstance(m.get("pattern_id"), str) and PATTERN_ID.fullmatch(m["pattern_id"])
        for m in patterns
        if m["verified"]
    ):
        return ["an accepted pattern in a trace line has no pattern id (pattern-<n>)"]
    guards = [t.get("guard") for t in run.traces]
    if not all(isinstance(g, dict) and isinstance(g.get("allows_block"), bool) for g in guards):
        return ["a trace line has no guard (allows_block)"]
    return []


def _decision_shape_problems(decisions: Sequence[Mapping[str, Any]]) -> list[str]:
    """Each decision's fields have the types the checks below compare (a string event id and
    action, an integer score, a string or null case id, a boolean ``agent_called``), so a
    malformed file is refused rather than crashing a check."""
    for d in decisions:
        if not (
            isinstance(d.get("event_id"), str)
            and isinstance(d.get("action"), str)
            and isinstance(d.get("score"), int)
            and not isinstance(d.get("score"), bool)
            and (d.get("case_id") is None or isinstance(d.get("case_id"), str))
            and isinstance(d.get("agent_called"), bool)
        ):
            return [f"decision {d.get('event_id')!r} does not have the fields of a decision with their types"]
    return []


def _alignment_problems(run: Run, tau: int) -> list[str]:
    """Whether the trace is the decisions' own, complete and in order: one trace line per decision
    that called the agents (a case update), in the same order, with its case, score and action;
    and every action at or above τ is ``block`` exactly when the guard of its case's latest update
    allows a block (``rta.detect.pipeline.action_for``). A decision that did not call the agents
    takes its case's standing score and guard, from that case's latest update; outside a case the
    guard never allows a block. Called once the decisions and the trace are each valid."""
    traces, at = run.traces, 0
    standing: dict[str, tuple[int, bool]] = {}  # case id -> (score, guard) of its latest update
    for d in run.decisions:
        name, case_id = f"decision {d['event_id']}", d["case_id"]
        if d.get("agent_called") is True:
            if case_id is None:
                return [f"{name} called the agents outside a case (a case update is always in a case)"]
            if at >= len(traces) or traces[at]["event_id"] != d["event_id"]:
                return [f"{name} is a case update with no trace line in its place (an incomplete trace)"]
            trace = traces[at]
            at += 1
            if (trace.get("case_id"), trace.get("score"), trace.get("action")) != (
                case_id,
                d["score"],
                d["action"],
            ):
                return [f"{name} does not have its trace line's case, score and action"]
            standing[case_id] = (d["score"], trace["guard"]["allows_block"])
            guard = trace["guard"]["allows_block"]
        elif d.get("agent_called") is False:
            if case_id is None:
                guard = False
            elif case_id not in standing or standing[case_id][0] != d["score"]:
                return [f"{name} does not have the standing score of its case's latest update"]
            else:
                guard = standing[case_id][1]
        else:
            return [f"{name} does not say whether it called the agents (agent_called)"]
        if d["score"] >= tau and d["action"] != ("block" if guard else "hold"):
            return [f"{name}: action {d['action']} does not follow its case's guard at τ = {tau}"]
    if at != len(traces):
        return [f"{len(traces) - at} trace lines are not of a case update among the decisions"]
    return []


def _backend_problems(fake: Run, live: Run, stand_in: bool) -> list[str]:
    out = []
    if fake.live is not None:
        out.append("the FakeMeko run has a live.json: it is a live-path run, not a FakeMeko run")
    # A reported run that failed (rta reported: failure.json, or writes in doubt) enters no analysis;
    # its repeat, under <runs>/repeat/<arm id>, replaces it.
    if (fake.directory / "failure.json").exists() or fake.summary.get("in_doubt"):
        out.append("the FakeMeko run failed (failure.json or writes in doubt): compare its repeat")
    record = live.live
    if record is None:
        if not stand_in:
            out.append("the live run has no live.json (a FakeMeko run stands in only with stand_in)")
        return out
    backend = record.get("backend")
    if stand_in and isinstance(backend, str) and backend in LIVE_BACKENDS:
        out.append("the live run is a live Meko run: compare it without stand_in")
    elif stand_in and backend != DRY_RUN_BACKEND:
        out.append(
            f"a stand-in with a live.json must be a live-path dry run ({DRY_RUN_BACKEND!r}), not {backend!r}"
        )
    if not stand_in and not (isinstance(backend, str) and backend in LIVE_BACKENDS):
        out.append(f"the live run's backend is {record.get('backend')!r}, not live Meko")
    if not isinstance(record.get("degradations"), list):
        out.append("the live run's live.json has no list of degradations")
    if record.get("status") != "completed":
        out.append(f"the live run's status is {record.get('status')!r}, not 'completed'")
    for key in ("run_id", "seed", "agents", "memory"):
        if record.get(key) != live.summary.get(key):
            got, own = record.get(key), live.summary.get(key)
            out.append(f"the live run's live.json has {key} {got!r}, its summary {own!r}")
    return out


def is_stored_replay(model: Any) -> bool:
    """Whether a run's model record says that every answer was one of the run's own stored answers: a
    replay on the same world with no fresh answer and no CLI call."""
    answers = model.get("answers") if isinstance(model, dict) else None
    return (
        isinstance(answers, dict)
        and model.get("cache") == "run"
        and answers.get("fresh") == 0
        and model.get("cli_calls") == 0
    )


def _model_record_problems(
    run: Run, arm: Arm, pinned: Mapping[str, Any], stored_answers: bool = False
) -> list[str]:
    """A model run must have run under the code's pin (``rta/detect/model_pin.json``), strict, with
    no rules-only fallback and no cached answer, as ``rta eval --frozen`` requires (another pin or a
    fallback is an infrastructure failure, "Runs and reruns"); a rules run has no model record.
    ``stored_answers`` accepts a replay from the run's own stored answers (``is_stored_replay``)."""
    from rta.eval.frozen import _model_problems

    stats = run.summary.get("stats")
    model = stats.get("model") if isinstance(stats, dict) else None
    if stored_answers and is_stored_replay(model):
        model = {**model, "answers": {**model["answers"], "from_cache": 0}}
    out = _model_problems(model, arm)
    if arm.agents == "model" and isinstance(model, dict) and isinstance(model.get("pin"), dict):
        out += [
            f"model pin {key} is {model['pin'].get(key)!r}, pinned {pinned.get(key)!r}"
            for key in PIN_KEYS
            if model["pin"].get(key) != pinned.get(key)
        ]
        fallbacks = model.get("fallbacks")
        if isinstance(fallbacks, int) and fallbacks > 0:
            out.append(f"{fallbacks} model calls fell back to the rules (an infrastructure failure)")
    return out


def check_pair(
    fake: Run,
    live: Run,
    *,
    arm: Arm,
    seed: int,
    tau_fake: int,
    tau_live: int,
    stand_in: bool = False,
    fake_from_stored_answers: bool = False,
) -> None:
    """Refuse two runs that are not ``arm``'s runs of ``seed`` at the backends' cutoffs (see the
    module docstring); raises ``AgreementError`` naming the problems found. An arm it does not
    compare, the same directory twice and a seed no run may use refuse at once; otherwise every
    identity problem of each run is named, and the first problem of each further check (some
    checks stop at the first malformed line, and a check that needs valid input runs only when it
    has it). ``fake_from_stored_answers`` accepts a FakeMeko run that was replayed from its own stored
    answers, for the tuning runs (``rta.eval.live_evidence``); ``rta agreement`` never does."""
    from rta.detect.run import check_runnable
    from rta.eval.frozen import _decision_problems
    from rta.world import generate

    if arm.memory == "off":
        raise AgreementError(f"arm {arm.name} makes no Meko call: one run serves both backends")
    if arm.poisoning != "none":
        raise AgreementError(
            f"arm {arm.name} runs on FakeMeko only: the live path refuses the poisoning arms"
        )
    if fake.directory.resolve() == live.directory.resolve():
        raise AgreementError("the FakeMeko and the live run are the same directory")
    check_runnable(seed)
    world = generate(seed)
    problems = []
    # A stand-in is a plain FakeMeko run (no live.json, the arm's exact run id) or a live-path dry
    # run (live.json, a stamped run id); a live run always has the stamped run id.
    live_kind = "stand-in" if stand_in and live.live is None else "live"
    for run, tau, kind in ((fake, tau_fake, "fake"), (live, tau_live, live_kind)):
        found = _identity_problems(run, arm, seed, tau, kind=kind)
        traced = _trace_problems(run)
        decided = _decision_shape_problems(run.decisions) or _decision_problems(run.decisions, world, tau)
        found += traced + decided
        if not traced and not decided:
            found += _alignment_problems(run, tau)
        problems += [f"{run.label} run {run.directory.name}: {p}" for p in found]
    problems += _backend_problems(fake, live, stand_in)
    from rta.detect.model_pin import PIN_FILE

    pinned = json.loads(PIN_FILE.read_text("utf-8"))
    for run, stored in ((fake, fake_from_stored_answers), (live, False)):
        problems += [
            f"{run.label} run {run.directory.name}: {p}"
            for p in _model_record_problems(run, arm, pinned, stored)
        ]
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
            "degradations": len(degradations) if isinstance(degradations, list) else 0,  # checked
        },
        "retrieval": hit_at_3(fake.traces, live.traces),
        "live_retrieval": live_retrieval(fake.traces, live.traces),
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
        *render_live_retrieval(report["live_retrieval"]),
        f"decision agreement: {_share(d['agreement'])} ({d['same']} of {d['events']} world events with "
        "the same action)",
        "action pairs (FakeMeko/live): " + (", ".join(f"{k} {v}" for k, v in d["pairs"].items()) or "none"),
    ]
    return "\n".join(lines)
