"""How much earlier the points for memory make arm C's flags, and what they do at stricter cutoffs.

When the code has verified a memory match in a case, it adds points to the case's score
(``rta.detect.pipeline.score_case``): most for an exact identifier of a confirmed campaign, fewer for a
confirmed pattern's steps, fewest for another account's case. ``rta.eval.evidence`` counts the early
catches that would be lost without these points. That says nothing about *when* a campaign is flagged, and
nothing about any cutoff but arm C's own. This module answers both, for wave 2, from arm C's saved scores:

- **The rescored run.** Every decision of arm C gets the score that the same recorded channel risks give
  without the points (``Evidence.without_memory``). An event that is no case update carries its case's
  standing score, so it gets that of the case's last update; an event outside a case keeps its score. No
  arm is run and no model is asked.
- **The first flag** (at arm C's own cutoff). Of the campaigns that arm C caught early: at how many the
  first flagged event before completion is the same without the points, at how many a later one, and at how
  many there is none left. ``delay`` says how much later, over the later ones only, in steps (events of the
  campaign) and minutes; ``later_by_evidence`` names the strongest memory evidence at their first flag
  (the classes of ``rta.eval.evidence``). A case can have the points for a recalled signal on top of those
  for an exact identifier, so ``later_identifier_enough`` counts the ones whose flag the identifier's
  points alone put where arm C had it (``Evidence.identifier_only``): there no recalled memory's points
  were needed.
- **Time early**, by the harness's own measure (``_time_early``): the mean minutes and steps from the first
  flag to completion over every campaign, where a miss counts as zero, as recorded and without the points.
- **The sweep** of the rescored run: at every cutoff, the campaigns caught early and the share of genuine
  customers flagged, by the harness's own ``caught`` and ``fp_customers``.
- **Genuine customers with an exact match**: how many of them (the benign cohort) had an exact identifier of
  a confirmed campaign in a case. The world gives them none by design (docs/world.md), so an exact match
  raises no false alarm there; the count checks that for the runs.

**What it does not say.** The channel risks are the model's, and it had been told the confirmed patterns
that the code had verified in the case. So the score without the points is not arm C without memory, and
what is left of arm C's lead over arm A is not split into memory's effect on the answers and the difference
between two runs of a model. It is a description: no test, no p-value.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from fractions import Fraction
from statistics import fmean, median
from typing import TYPE_CHECKING, Any

from rta.eval.evidence import CLASSES

if TYPE_CHECKING:
    from rta.eval.harness import WorldRun

ARM, WAVE = "C", 2


def describe(by_arm: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    """Arm C's wave-2 flags with and without the points; None without the arm or without its traces."""
    from rta.eval import harness  # the harness imports this module

    worlds = by_arm[ARM]["worlds"] if ARM in by_arm else []
    if not worlds or any(run.evidence is None for run in worlds):
        return None
    cutoff = by_arm[ARM]["cutoff"]
    rescored = [_without_points(run) for run in worlds]
    flags: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    delays: list[tuple[int, float]] = []
    enough = 0
    for run, bare in zip(worlds, rescored, strict=True):
        for campaign in run.world.campaigns:
            if run.campaign_wave.get(campaign["campaign_id"]) != WAVE:
                continue
            first = run.first_flag(campaign, cutoff)
            if first is None:
                continue  # not one of arm C's catches
            then = bare.first_flag(campaign, cutoff)
            flags["none" if then is None else "later" if then > first else "same"] += 1
            if then is not None and then > first:
                start, end = (run.event(campaign["event_ids"][i])["ts"] for i in (first, then))
                delays.append((then - first, harness._minutes(start, end)))
                found = (run.evidence or {}).get(campaign["event_ids"][first])
                kinds[found.kind if found else "none"] += 1
                enough += found is not None and found.identifier_only >= cutoff
    cohort = sum(run.cohort for run in worlds)
    return {
        "arm": ARM,
        "wave": WAVE,
        "cutoff": cutoff,
        "first_flag": {kind: flags[kind] for kind in ("same", "later", "none")},
        "later_by_evidence": {kind: kinds[kind] for kind in CLASSES},
        "later_identifier_enough": enough,
        "delay": _delay(delays),
        "time_early": {
            name: harness._time_early(runs, cutoff, frozenset({WAVE}))[str(WAVE)]
            for name, runs in (("recorded", worlds), ("without_points", rescored))
        },
        "sweep_without_points": [
            {
                "cutoff": tau,
                "wave2_caught_before": sum(run.caught(tau, WAVE) for run in rescored),
                "benign_fp_rate": float(Fraction(sum(run.fp_customers(tau) for run in rescored), cohort)),
            }
            for tau in harness.GRID
        ],
        "genuine_customers_with_exact_match": sum(_exact_matches(run) for run in worlds),
    }


def _exact_matches(run: WorldRun) -> int:
    """The customers of the benign cohort with an exact identifier of a confirmed campaign in a case."""
    victims = {c["victim_account_id"] for c in run.world.campaigns}
    exact = {event for event, found in (run.evidence or {}).items() if found.kind == "indicator"}
    return len({e["account_id"] for e in run.world.events if e["event_id"] in exact} - victims)


def _without_points(run: WorldRun) -> WorldRun:
    """The same replay with every score as the recorded channel risks alone give it."""
    found = run.evidence or {}
    decisions = [
        {**d, "score": found[d["event_id"]].without_memory} if d["event_id"] in found else d
        for d in run.decisions
    ]
    return replace(run, decisions=decisions, evidence=None, searches=None)


def _delay(delays: Sequence[tuple[int, float]]) -> dict[str, Any] | None:
    """How much later the first flag comes, over the campaigns at which it does."""
    if not delays:
        return None
    steps, minutes = [s for s, _ in delays], [m for _, m in delays]
    return {
        "mean_steps": round(fmean(steps), 2),
        "median_steps": median(steps),
        "mean_minutes": round(fmean(minutes), 1),
        "median_minutes": round(median(minutes), 1),
        "by_steps": [{"steps": s, "count": n} for s, n in sorted(Counter(steps).items())],
    }


def render(report: Mapping[str, Any], stamp: str) -> list[str]:
    """The section of ``eval.md``, with the version ``stamp`` under its table."""
    d = report["descriptive"].get("memory_weight")
    if d is None:
        return []
    flags, delay, tau = d["first_flag"], d["delay"], d["cutoff"]
    wave = str(WAVE)
    as_run = report["descriptive"]["sweep"][ARM][tau - 1]
    bare = d["sweep_without_points"][tau - 1]
    early = [d["time_early"][name] for name in ("recorded", "without_points")]
    caught = (as_run["caught_before_by_wave"][wave], bare["wave2_caught_before"])
    return [
        "",
        f"## Arm {ARM}'s wave-{WAVE} flags without the points for memory (no test)",
        "",
        "The same recorded channel risks, scored without the points that the code adds for a verified memory"
        f" match, at arm {ARM}'s own cutoff ({tau}). The model had been told the verified patterns when it"
        " gave the risks, so this is not the arm without memory.",
        "",
        f"| | Arm {ARM} | Without the points |",
        "|---|---|---|",
        f"| Caught early (of {early[0]['campaigns']}) | {caught[0]} | {caught[1]} |",
        "| Mean time early (a miss counts as 0) | "
        + " | ".join(f"{e['mean_minutes']} min, {e['mean_steps']} steps" for e in early)
        + " |",
        f"| Genuine customers flagged | {as_run['benign_fp_rate']:.1%} | {bare['benign_fp_rate']:.1%} |",
        "",
        stamp,
        "",
        f"Without the points the first flag of the {sum(flags.values())} catches is the same event at"
        f" {flags['same']}, a later one at {flags['later']}, and gone at {flags['none']}."
        + (
            f" Where it is later, it is by {delay['mean_steps']} steps and {delay['mean_minutes']} minutes on"
            f" average (median {delay['median_steps']:g} and {delay['median_minutes']:g});"
            f" {d['later_by_evidence']['indicator']} of them had an exact identifier in the case, and at"
            f" {d['later_identifier_enough']} its points alone put the flag where arm {ARM} had it."
            if delay
            else ""
        )
        + f" Genuine customers with an exact match: {d['genuine_customers_with_exact_match']}.",
    ]
