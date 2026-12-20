"""Opt-in novel-attack policies on saved decisions (v2; docs/v2-novel-detection.md).

Each policy keeps a floor's action on every event and may only raise an allow or a step-up to a
hold, from the local anomaly scorer (``direct``), from step-up reassessment (``reassess``) or both.
A floor's hold or block is never lowered, so no derived policy downgrades the floor; with A or a
hybrid built on A as the floor, no policy downgrades A (``downgrades`` checks this on every run).

``compare`` is the single retrospective diagnostic on saved reported runs: it reads the A and C runs
the frozen evaluator selects, starts no replay, fits nothing and writes nothing.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from rta.detect.anomaly import FROZEN, AnomalyParams, AnomalyScorer
from rta.detect.hybrid import hybrid_action
from rta.detect.reassess import Reassessor

SEVERITY = {"allow": 0, "step_up": 1, "hold": 2, "block": 3}
EXTRAS = ("anomaly", "reassess", "combined")


def raise_action(action: str, *, hold: bool) -> str:
    """Raise an allow or a step-up to a hold; keep every other action."""
    if action not in SEVERITY:
        raise ValueError(f"unknown action {action!r}")
    return "hold" if hold and SEVERITY[action] < SEVERITY["hold"] else action


def extra_holds(
    accounts: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    baseline: Sequence[Mapping[str, Any]],
    *,
    params: AnomalyParams = FROZEN,
) -> dict[str, set[str]]:
    """Event ids the scorer (``anomaly``) and the step-up reassessment of ``baseline``'s cases
    (``reassess``) would hold. ``baseline`` has one decision per event, in the order of ``events``.
    Reads no label; the extra holds never feed back into the baseline's decisions."""
    if len(baseline) != len(events):
        raise ValueError("one baseline decision per event is required")
    scorer = AnomalyScorer(accounts, params=params)
    reassessor = Reassessor(params=params)
    holds: dict[str, set[str]] = {"anomaly": set(), "reassess": set()}
    for event, decision in zip(events, baseline, strict=True):
        if decision["event_id"] != event["event_id"]:
            raise ValueError(f"baseline decision {decision['event_id']} is out of event order")
        assessment = scorer.observe(event)
        if assessment.direct_hold:
            holds["anomaly"].add(event["event_id"])
        if reassessor.observe(event, decision, assessment):
            holds["reassess"].add(event["event_id"])
    return holds


def apply(
    floor: Sequence[Mapping[str, Any]], holds: Mapping[str, set[str]]
) -> dict[str, list[dict[str, Any]]]:
    """The floor raised by each extra: ``anomaly``, ``reassess`` and ``combined`` (both)."""
    chosen = {
        "anomaly": holds["anomaly"],
        "reassess": holds["reassess"],
        "combined": holds["anomaly"] | holds["reassess"],
    }
    return {
        name: [{**d, "action": raise_action(d["action"], hold=d["event_id"] in ids)} for d in floor]
        for name, ids in chosen.items()
    }


def downgrades(baseline: Sequence[Mapping[str, Any]], candidate: Sequence[Mapping[str, Any]]) -> int:
    """Events where ``candidate``'s action is less severe than ``baseline``'s."""
    if [d["event_id"] for d in baseline] != [d["event_id"] for d in candidate]:
        raise ValueError("decisions must cover the same events in the same order")
    return sum(
        SEVERITY[c["action"]] < SEVERITY[b["action"]] for b, c in zip(baseline, candidate, strict=True)
    )


def reported_variants(
    accounts: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    a: Sequence[Mapping[str, Any]],
    c: Sequence[Mapping[str, Any]],
    matched: Mapping[str, set[str]],
    *,
    params: AnomalyParams = FROZEN,
    holds: Mapping[str, set[str]] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """A, C, the PR #82 floors and every extra on top of A and of ``indicator_only``. The step-up
    reassessment always follows A's own cases and step-ups. ``holds`` (tests only) replaces the
    extra holds ``extra_holds`` would compute."""
    memory = {d["event_id"]: d["action"] for d in c}
    floors: dict[str, list[dict[str, Any]]] = {"A": [dict(d) for d in a], "hybrid": [], "indicator_only": []}
    for d in a:
        eid = d["event_id"]
        hybrid = hybrid_action(d["action"], memory[eid], matched_pattern=eid in matched)
        exact = hybrid_action(
            d["action"], memory[eid], matched_pattern="indicator" in matched.get(eid, set())
        )
        floors["hybrid"].append({**d, "action": hybrid})
        floors["indicator_only"].append({**d, "action": exact})
    if holds is None:
        holds = extra_holds(accounts, events, a, params=params)
    variants = {"A": floors["A"], "C": [dict(d) for d in c], "hybrid": floors["hybrid"]}
    variants["indicator_only"] = floors["indicator_only"]
    for floor in ("A", "indicator_only"):
        for name, decisions in apply(floors[floor], holds).items():
            variants[f"{floor}+{name}"] = decisions
    return variants


def compare(runs: Path) -> dict[str, Any]:
    """The retrospective diagnostic on saved reported runs (read only)."""
    from rta.detect.score import score_run
    from rta.eval.frozen import run_frozen_eval
    from rta.eval.harness import WorldRun
    from rta.eval.hybrid import matched_updates
    from rta.freeze import TUNING_FP_BUDGET

    kept: dict[str, list[WorldRun]] = {}
    frozen = run_frozen_eval(runs, arms=("A", "C"), keep=kept)
    sources = {u["seed"]: u for u in frozen["runs_used"] if "C" in u["arms"]}
    totals: dict[str, Counter] = {}
    campaigns: Counter = Counter()
    cohort = 0
    for a, c in zip(kept["A"], kept["C"], strict=True):
        if a.seed != c.seed:
            raise ValueError("unpaired A and C worlds")
        if [d["event_id"] for d in a.decisions] != [e["event_id"] for e in a.world.events]:
            raise ValueError(f"world {a.seed}: A decisions do not follow the events")
        if [d["event_id"] for d in c.decisions] != [e["event_id"] for e in a.world.events]:
            raise ValueError(f"world {a.seed}: C decisions do not follow the events")
        source = sources[c.seed]
        matched = matched_updates(runs / source["run"] / "trace.jsonl", source["run_id"], c.decisions)
        variants = reported_variants(a.world.accounts, a.world.events, a.decisions, c.decisions, matched)
        for name, decisions in variants.items():
            result = score_run(a.world, decisions, waves=a.waves)
            counts = totals.setdefault(name, Counter())
            counts.update(result["caught_before_by_wave"])
            counts["false_positives"] += result["benign_fp_customers"]
            counts["downgrades_vs_A"] += downgrades(a.decisions, decisions)
            counts["holds_added_vs_A"] += sum(
                SEVERITY[x["action"]] >= SEVERITY["hold"] > SEVERITY[y["action"]]
                for x, y in zip(decisions, a.decisions, strict=True)
            )
            if name == "A":
                campaigns.update(result["campaigns_by_wave"])
                cohort += result["benign_cohort"]
    for name, counts in totals.items():
        if name != "C" and counts["downgrades_vs_A"]:
            raise AssertionError(f"{name} downgraded {counts['downgrades_vs_A']} A actions")
    return {
        "study": "Exploratory v2 novel-attack policies on previously inspected FakeMeko runs",
        "params": "frozen (rta.detect.anomaly.FROZEN)",
        "header": frozen["header"],
        "degraded_worlds": frozen["degraded_worlds"],
        "worlds": len(kept["A"]),
        "campaigns_by_wave": campaigns,
        "benign_customers": cohort,
        "results": {
            name: {
                "caught_before_by_wave": {wave: counts[wave] for wave in campaigns},
                "false_positive_customers": counts["false_positives"],
                "within_pooled_5_percent": counts["false_positives"] <= cohort * TUNING_FP_BUDGET,
                "downgrades_vs_A": counts["downgrades_vs_A"],
                "holds_added_vs_A": counts["holds_added_vs_A"],
            }
            for name, counts in totals.items()
        },
    }
