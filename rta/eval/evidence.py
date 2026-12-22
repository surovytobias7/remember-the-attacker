"""What memory evidence arm C's early wave-2 catches had: the pilot's split, on the evaluated runs.

``rta recall`` (``rta.detect.recall_report``) splits memory's extra catches on the development worlds
by the memory evidence in force at the arm's first flag. This module makes the same split for the runs
that ``rta eval`` compares, with that module's own functions (``evidence_at``, ``classify``), so there
is no second copy of the definition. Per campaign, the strongest evidence in the case at the first
flagged event before completion:

- ``indicator``: an exact identifier of a confirmed campaign (a device, payee, caller number or
  hosting IP). The code matches it in process; it is never stored in Meko or recalled from it;
- ``behaviour``: a confirmed pattern that a Meko search returned and the code verified by its ordered
  steps, with no exact identifier;
- ``corroboration``: another account's recent case with the same steps, found through a recalled
  signal memory and verified by the code, and neither of the above;
- ``none``: no memory evidence at that flag.

**Two groups.** The campaigns that only arm C caught early (``only_treatment``, the primary test's
cell of that name; the pilot's extra catches), and all that arm C caught early (``all_caught``). In the
second, arm A caught many without any memory, so there the class says what the case had, not what the
catch needed.

**What the pilot's definition leaves open for model agents.** With rules agents, the arms score a case
alike apart from the memory evidence, so an extra catch with evidence is a catch by that evidence. A
model run asks the model afresh, so arm C can also flag a campaign because its answer differed. The
definition is kept, and two counts are added:

- ``missed_without_memory``: of each class, the catches that would be lost without the points that the
  code adds to the score for memory (memory's weight): with the same recorded channel risks and without
  them (``score_case``), no event before completion reaches arm C's cutoff. A catch that would only come
  later is not counted here; ``rta.eval.weight`` counts those. This compares arm C with itself, so no
  second model answer is in it. The channel risks are the model's, and it saw the confirmed patterns of
  the case, so memory may have raised them too. An exact identifier can also open a case or update one,
  so that the agents are asked where arm A does not ask them, and the count keeps their risks. It can
  therefore understate memory's part. ``asked_only_by_treatment`` says on how many events arm C asked
  its agents and arm A did not; the events of a withheld wave are left out
  (``rta.detect.score.shown_world``).
- ``indicator_and_recall``: of the ``indicator`` class, the cases in which a recalled memory had also
  been verified by then (a pattern by its steps, or a corroboration), and ``indicator_and_pattern``,
  those of them with a pattern. The pilot's classes name only the strongest evidence.

It is a description: no test, no p-value. A run's traces are checked against its decisions before
they are read (``read``).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from rta.detect.score import shown_world

TREATMENT, BASELINE, WAVE = "C", "A", 2
CLASSES = ("indicator", "behaviour", "corroboration", "none")
LABELS = {
    "indicator": "Exact identifier of a confirmed attack (matched in process, never in Meko)",
    "behaviour": "Recalled pattern, verified by its steps; no exact identifier",
    "corroboration": "Shared signal of another account's case only (recalled, verified)",
    "none": "No memory evidence",
}


class TraceError(ValueError):
    """A run's traces do not belong to its decisions."""


@dataclass(frozen=True)
class Evidence:
    """The memory evidence behind one decision's score."""

    kind: str  # one of ``CLASSES``
    recalled: bool  # a recalled memory was verified in this case, here or at an earlier update
    pattern: bool  # a recalled pattern was (``recalled`` also holds for a corroboration)
    without_memory: int  # the score of the same channel risks without the points for memory
    identifier_only: int  # and with the points for an exact identifier alone, not a recalled memory's


@dataclass(frozen=True)
class _Catch:
    """One campaign that arm C caught early."""

    seed: int
    kind: str  # the evidence at its first flag
    recalled: bool
    pattern: bool
    missed_without_memory: bool


def of_run(
    traces: Sequence[Mapping[str, Any]], decisions: Sequence[Mapping[str, Any]]
) -> dict[str, Evidence]:
    """Event id -> the evidence of its decision; an event whose score no case update set is left out
    (it has no memory evidence)."""
    from rta.detect.recall_report import classify, evidence_at  # it imports the harness

    found: dict[str, Evidence] = {}
    patterns: set[str] = set()  # the cases with a verified recalled pattern so far
    others: set[str] = set()  # and with a corroboration
    for trace in traces:
        case = trace["case_id"]
        if any(m["pack"] == "patterns" and m["verified"] for m in trace["memories_used"]):
            patterns.add(case)
        if trace.get("corroboration"):
            others.add(case)
        pattern = case in patterns
        found[trace["event_id"]] = Evidence(
            classify(trace),
            pattern or case in others,
            pattern,
            without_memory=_score(trace, points="none")[0],
            identifier_only=_score(trace, points="identifier")[0],
        )
    at = evidence_at(traces, decisions)
    return {event: found[trace["event_id"]] for event, trace in at.items() if trace is not None}


def read[T](
    directory: Path,
    decisions: Sequence[Mapping[str, Any]],
    run_id: str,
    describe: Callable[[list[dict[str, Any]]], T],
) -> T | None:
    """What ``describe`` makes of the traces of the saved run ``run_id`` (its ``trace.jsonl``), or None
    when it has none. Raises ``TraceError`` when the file cannot be read or its traces are not those of
    ``decisions``: one per decision with an agent call, with the run's id, its case, action and score, and
    a score that its own risks and evidence give."""
    try:
        text = (directory / "trace.jsonl").read_text("utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise TraceError(f"its traces cannot be read ({exc.__class__.__name__})") from None
    try:
        traces = [json.loads(line) for line in text.splitlines() if line.strip()]
        called = [d for d in decisions if d["agent_called"]]
        same = [t["event_id"] for t in traces] == [d["event_id"] for d in called]
        if not same:
            raise TraceError("its traces are not one per decision with an agent call, in order")
        for trace, decision in zip(traces, called, strict=True):
            if trace["run_id"] != run_id:
                raise TraceError(f"the trace of {trace['event_id']} is of run {trace['run_id']!r}")
            if any(trace[key] != decision[key] for key in ("case_id", "action", "score")):
                raise TraceError(f"the trace of {trace['event_id']} is not its decision's")
            if _score(trace) != (trace["score"], trace["guard"]["allows_block"]):
                raise TraceError(f"the trace of {trace['event_id']} does not give its score")
        return describe(traces)
    except TraceError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise TraceError(f"its traces cannot be read ({exc.__class__.__name__}: {exc})") from None


def _score(
    trace: Mapping[str, Any], *, points: Literal["all", "identifier", "none"] = "all"
) -> tuple[int, bool]:
    """The pipeline's score and guard for a trace's observations, with all of its memory evidence, with
    its exact identifiers alone or with none."""
    from rta.detect.agents import Observation, PatternMatch
    from rta.detect.behaviour import Corroboration
    from rta.detect.pipeline import score_case

    observations = [Observation.model_validate(o) for o in trace["observations"]]
    matches = [
        PatternMatch(p["pattern_id"], p["how"], tuple(p["evidence_ids"]))
        for p in trace["guard"]["pattern_matches"]
        if points == "all" or (points == "identifier" and p["how"] == "indicator")
    ]
    other = trace.get("corroboration") if points == "all" else None
    case = Corroboration(tuple(other["evidence_ids"]), other["matched_steps"]) if other else None
    return score_case(observations, matches, case)


def describe(by_arm: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    """The split of arm C's early wave-2 catches; None without both arms or without arm C's traces."""
    if TREATMENT not in by_arm or BASELINE not in by_arm:
        return None
    c, a = by_arm[TREATMENT], by_arm[BASELINE]
    if any(run.evidence is None for run in c["worlds"]):
        return None
    groups: dict[str, list[_Catch]] = {"only_treatment": [], "all_caught": []}
    asked = 0
    for wc, wa in zip(c["worlds"], a["worlds"], strict=True):
        shown = {e["event_id"] for e in shown_world(wc.world, wc.waves).events}
        asked += len((_asked(wc) - _asked(wa)) & shown)
        for campaign in wc.world.campaigns:
            cid = campaign["campaign_id"]
            if wc.campaign_wave.get(cid) != WAVE or wc.campaign_before_max[cid] < c["cutoff"]:
                continue
            catch = _catch(wc, campaign, c["cutoff"])
            groups["all_caught"].append(catch)
            if wa.campaign_before_max[cid] < a["cutoff"]:
                groups["only_treatment"].append(catch)
    return {
        "wave": WAVE,
        "treatment": TREATMENT,
        "baseline": BASELINE,
        "cutoff": c["cutoff"],
        "asked_only_by_treatment": asked,
        **{name: _group(rows, c) for name, rows in groups.items()},
    }


def _asked(run: Any) -> set[str]:
    """The events on which a run asked its agents."""
    return {d["event_id"] for d in run.decisions if d["agent_called"]}


def _catch(run: Any, campaign: Mapping[str, Any], cutoff: int) -> _Catch:
    """The evidence at the first flag of a campaign that ``run`` caught early."""
    ids = campaign["event_ids"]
    before = ids[: ids.index(campaign["completion"]["event_id"])]

    def at(event: str) -> Evidence:  # outside a case update's score there is no memory evidence
        score = run.scores[run._index[event]]
        return run.evidence.get(event) or Evidence("none", False, False, score, score)

    first = at(ids[run.first_flag(campaign, cutoff)])
    missed = max(at(event).without_memory for event in before) < cutoff
    return _Catch(run.seed, first.kind, first.recalled, first.pattern, missed)


def _group(catches: Sequence[_Catch], run: Mapping[str, Any]) -> dict[str, Any]:
    def count(found: Sequence[_Catch]) -> dict[str, int]:
        counts = Counter(c.kind for c in found)
        return {kind: counts[kind] for kind in CLASSES}

    exact = [c for c in catches if c.kind == "indicator"]
    return {
        "campaigns": len(catches),
        "by_evidence": count(catches),
        "indicator_and_recall": sum(c.recalled for c in exact),
        "indicator_and_pattern": sum(c.pattern for c in exact),
        "missed_without_memory": count([c for c in catches if c.missed_without_memory]),
        "worlds": [
            {"seed": w.seed, "by_evidence": count([c for c in catches if c.seed == w.seed])}
            for w in run["worlds"]
        ],
    }


def render(report: Mapping[str, Any], stamp: str) -> list[str]:
    """The section of ``eval.md``, with the version ``stamp`` under its table."""
    d = report["descriptive"].get("memory_evidence")
    if d is None:
        return []
    only, every = d["only_treatment"], d["all_caught"]

    def row(label: str, value: Any) -> str:
        return f"| {label} | {value(only)} | {value(every)} |"

    return [
        "",
        f"## Memory evidence at arm {TREATMENT}'s first flag, wave {WAVE} (no test)",
        "",
        "The strongest memory evidence in the case at the first flagged event before completion (the split of"
        " `rta recall`). In brackets: catches that would be lost without the points that the code adds for"
        " memory, because with the same channel risks and without them no event before completion reaches the"
        " cutoff (one that would only come later is not counted); in the last row, those with a pattern.",
        "",
        f"| Evidence | Only {TREATMENT} caught early ({only['campaigns']})"
        f" | All that {TREATMENT} caught early ({every['campaigns']}) |",
        "|---|---|---|",
        *(
            row(
                LABELS[kind],
                lambda g, kind=kind: f"{g['by_evidence'][kind]} ({g['missed_without_memory'][kind]})",
            )
            for kind in CLASSES
        ),
        row(
            "Of the exact identifiers: a recalled memory was verified too (a pattern)",
            lambda g: f"{g['indicator_and_recall']} ({g['indicator_and_pattern']})",
        ),
        "",
        stamp,
        "",
        f"Events on which arm {TREATMENT} asked its agents and arm {BASELINE} did not:"
        f" {d['asked_only_by_treatment']}"
        + ("." if 3 in report["waves_shown"] else " (without the events of wave 3, which is withheld)."),
    ]
