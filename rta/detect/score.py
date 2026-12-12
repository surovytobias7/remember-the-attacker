"""Score a run against the labels. Evaluation only: the pipeline never imports this module.

Uses the oracle check's scoring (``rta.world.oracle.evaluate``), so "caught before completion",
the benign cohort and false positives mean the same as in docs/world.md and the evaluation
protocol: a flag is a hold or a block, and a step-up is not a flag.

**Only the shown waves are scored.** Before the tuning freeze the protocol holds wave 3 out of the
design, so every function here scores waves 1 and 2 only by default (``PRE_FREEZE_WAVES``): the
world is first cut down by ``shown_world``, which drops the other waves' campaigns, their attack
events and the customers who are victims only there. The benign cohort and every benign customer's
events stay the same, so a fitted cutoff does not change. The replay itself still reads the whole
event stream, as every replay does. A caller must pass ``waves`` explicitly to score more.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from rta.world import WorldData
from rta.world.oracle import evaluate

FLAGS = ("hold", "block")
PRE_FREEZE_WAVES = frozenset({1, 2})  # the waves that may be scored before the tuning freeze


def shown_world(world: WorldData, waves: frozenset[int]) -> WorldData:
    """A copy of ``world`` without the campaigns of the other waves and without their attack
    events, so that scoring it computes no withheld outcome. A customer who is a victim only in a
    dropped campaign is dropped too, with all their events, so the benign cohort and every benign
    customer's events stay the same as in the whole world."""
    kept = [c for c in world.campaigns if c["wave"] in waves]
    shown_victims = {c["victim_account_id"] for c in kept}
    dropped = {c["victim_account_id"] for c in world.campaigns} - shown_victims
    shown_events = {i for c in kept for i in c["event_ids"]}
    pairs = [
        (e, label)
        for e, label in zip(world.events, world.labels, strict=True)
        if (e["account_id"] not in dropped and not (label["is_attack"] and label["wave"] not in waves))
        or e["event_id"] in shown_events
    ]
    return WorldData(
        seed=world.seed,
        accounts=[a for a in world.accounts if a["account_id"] not in dropped],
        events=[e for e, _ in pairs],
        labels=[label for _, label in pairs],
        campaigns=kept,
        manifest=world.manifest,
        config=world.config,
    )


def score_run(
    world: WorldData,
    decisions: list[Mapping[str, Any]],
    cutoff: int | None = None,
    waves: frozenset[int] = PRE_FREEZE_WAVES,
) -> dict[str, Any]:
    """Results at the run's own actions, or at ``cutoff`` applied to the scores (a hold or block
    is then a score at or above it; one replay serves every cutoff). Only the campaigns of
    ``waves`` are scored (see the module docstring)."""
    return _score(shown_world(world, waves), decisions, cutoff)


def _score(world: WorldData, decisions: list[Mapping[str, Any]], cutoff: int | None) -> dict[str, Any]:
    """``score_run`` on a world already cut down to its shown waves."""
    shown = {e["event_id"] for e in world.events}
    decisions = [d for d in decisions if d["event_id"] in shown]  # a dropped customer's events too
    by_event = {d["event_id"]: d for d in decisions}
    flags = [
        (by_event[e["event_id"]]["score"] >= cutoff)
        if cutoff is not None
        else by_event[e["event_id"]]["action"] in FLAGS
        for e in world.events
    ]
    result = evaluate(world, flags)
    waves = sorted({c["wave"] for c in world.campaigns})
    step_ups = {d["account_id"] for d in decisions if d["action"] == "step_up"}
    victims = {c["victim_account_id"] for c in world.campaigns}
    return {
        "caught_before_by_wave": {str(w): result.caught_before(world, w) for w in waves},
        "campaigns_by_wave": {str(w): sum(1 for c in world.campaigns if c["wave"] == w) for w in waves},
        "outcomes": result.outcomes,
        "benign_cohort": result.cohort,
        "benign_fp_customers": result.fp_customers,
        "benign_fp_rate": round(result.fp_rate, 4),
        "benign_fp_events": result.fp_events,
        "victims_flagged_on_ordinary_activity": result.victim_flags,
        # From the run's own actions, so at the cutoff the run used, not at ``cutoff``.
        "benign_customers_stepped_up": len(step_ups - victims),
    }


def smallest_cutoff_within(
    world: WorldData,
    decisions: list[Mapping[str, Any]],
    budget: float = 0.05,
    waves: frozenset[int] = PRE_FREEZE_WAVES,
) -> dict[str, Any]:
    """The protocol's operating-point rule on one world, as a description only: the smallest cutoff
    from 1 to 100 whose benign false-positive rate is at most ``budget`` (101, which never flags,
    if none is). The protocol fits τ on both tuning worlds pooled; this is not that fit."""
    world = shown_world(world, waves)
    for cutoff in range(1, 102):
        result = _score(world, decisions, cutoff)
        if result["benign_fp_rate"] <= budget:
            return {"cutoff": cutoff, "budget": budget, **result}
    raise AssertionError("unreachable: cutoff 101 never flags")  # pragma: no cover


def pooled_cutoff(
    runs: list[tuple[WorldData, list[Mapping[str, Any]]]],
    budget: float = 0.05,
    waves: frozenset[int] = PRE_FREEZE_WAVES,
) -> dict[str, Any]:
    """The protocol's operating point ("Operating point"): the smallest cutoff from 1 to 100 at
    which the benign false-positive rate, pooled over the given worlds' benign cohorts, is at most
    ``budget`` (101, which never flags, if none is). Attack recall never enters the fit. Returns
    the cutoff with the pooled rate and each world's results at it."""
    shown = [(shown_world(world, waves), decisions) for world, decisions in runs]
    for cutoff in range(1, 102):
        results = [_score(world, decisions, cutoff) for world, decisions in shown]
        flagged = sum(r["benign_fp_customers"] for r in results)
        cohort = sum(r["benign_cohort"] for r in results)
        if cutoff == 101 or flagged <= budget * cohort:
            # Step-ups come from the runs' actions at their own cutoff, not the fitted one.
            for r in results:
                r.pop("benign_customers_stepped_up", None)
            return {
                "cutoff": cutoff,
                "budget": budget,
                "benign_fp_customers": flagged,
                "benign_cohort": cohort,
                "worlds": results,
            }
    raise AssertionError("unreachable: cutoff 101 never flags")  # pragma: no cover
