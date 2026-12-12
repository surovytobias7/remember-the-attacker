"""The protocol's primary comparison, run on development worlds before the tuning freeze.

Each arm's cutoff τ is fitted on the two tuning worlds (pooled benign cohort, 5%), then both arms
run every development world at their own τ. The result has the shape of the protocol's primary
endpoint ("Primary endpoint", "The test: worlds, not campaigns, are the unit"): per world, the
wave-2 campaigns each arm catches before completion, d_s = k_s(C) - k_s(A), the exact two-sided
sign-flip p-value over worlds, the four campaign cells and the false-alarm guard.

These are development worlds, never the reported seeds 2-21, so a pilot is not a result. The
protocol sets nothing on development worlds ("Worlds"): a pilot's numbers never change a prompt,
rule, prefilter, weight or cutoff, and each pilot run is listed under its "Changes".
"""

from __future__ import annotations

import json
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

from rta.config import Settings
from rta.detect.agents import Runner
from rta.detect.run import DEVELOPMENT_SEEDS, fit_world_pair, run_world
from rta.detect.score import score_run
from rta.world import generate

PRIMARY_WAVE = 2
GUARD_MARGIN = Fraction(1, 100)  # arm C's pooled benign rate at most 1 percentage point above A's


def sign_flip_p(diffs: list[int]) -> Fraction:
    """Exact two-sided sign-flip p-value: the share of the 2^N sign assignments of ``diffs`` whose
    sum is at least as far from zero as the observed sum. Counted by convolution, not enumeration;
    a zero difference doubles every count and so leaves the share unchanged."""
    counts: Counter[int] = Counter({0: 1})
    for d in diffs:
        step: Counter[int] = Counter()
        for total, n in counts.items():
            step[total + d] += n
            step[total - d] += n
        counts = step
    observed = abs(sum(diffs))
    extreme = sum(n for total, n in counts.items() if abs(total) >= observed)
    return Fraction(extreme, 2 ** len(diffs))


async def run_pilot(
    out: Path,
    *,
    baseline: str = "off",
    treatment: str = "patterns",
    agents: Literal["rules", "model"] = "rules",
    seeds: tuple[int, ...] = DEVELOPMENT_SEEDS,
    settings: Settings | None = None,
    runner: Runner | None = None,
    budget: float = 0.05,
) -> dict[str, Any]:
    """Fit both arms on the tuning worlds, run them on ``seeds`` and compare them as the protocol's
    primary test does. ``seeds`` must be development seeds (run_world refuses any other)."""
    if baseline == treatment:
        raise ValueError("the baseline and treatment arms must differ")
    arms: dict[str, dict[str, Any]] = {}
    for memory in (baseline, treatment):
        fit = await fit_world_pair(
            out / "fit", memory=memory, agents=agents, settings=settings, runner=runner, budget=budget
        )
        worlds = []
        for seed in seeds:
            result = await run_world(
                seed,
                out,
                memory=memory,
                agents=agents,
                cutoff=fit["cutoff"],
                settings=settings,
                runner=runner,
            )
            lines = (Path(result["directory"]) / "decisions.jsonl").read_text("utf-8").splitlines()
            score = score_run(generate(seed), [json.loads(line) for line in lines if line], fit["cutoff"])
            worlds.append({"seed": seed, **score})
        arms[memory] = {
            "cutoff": fit["cutoff"],
            "tuning_benign_fp_customers": fit["benign_fp_customers"],
            "tuning_benign_cohort": fit["benign_cohort"],
            "worlds": worlds,
        }
    return compare(arms[baseline], arms[treatment], baseline=baseline, treatment=treatment, budget=budget)


def compare(
    a: dict[str, Any], c: dict[str, Any], *, baseline: str, treatment: str, budget: float = 0.05
) -> dict[str, Any]:
    """The primary endpoint's numbers for two arms' runs of the same worlds. ``budget`` is the
    false-positive budget the cutoffs were fitted at; worlds over it are counted per arm."""
    wave = str(PRIMARY_WAVE)
    rows = []
    cells = dict.fromkeys(("both", "only_treatment", "only_baseline", "neither"), 0)
    for wa, wc in zip(a["worlds"], c["worlds"], strict=True):
        if wa["seed"] != wc["seed"]:
            raise ValueError("the arms ran different worlds")
        ka, kc = wa["caught_before_by_wave"].get(wave, 0), wc["caught_before_by_wave"].get(wave, 0)
        rows.append(
            {
                "seed": wa["seed"],
                "campaigns": wa["campaigns_by_wave"].get(wave, 0),
                baseline: ka,
                treatment: kc,
                "d": kc - ka,
                f"{baseline}_benign_fp": wa["benign_fp_customers"],
                f"{treatment}_benign_fp": wc["benign_fp_customers"],
                "benign_cohort": wa["benign_cohort"],
            }
        )
        for campaign, outcome in wa["outcomes"].items():
            if not campaign.startswith(f"W{wave}-"):
                continue
            caught = (outcome == "before", wc["outcomes"][campaign] == "before")
            cells[
                {(True, True): "both", (False, True): "only_treatment", (True, False): "only_baseline"}.get(
                    caught, "neither"
                )
            ] += 1
    diffs = [r["d"] for r in rows]
    campaigns = sum(r["campaigns"] for r in rows)
    cohort = sum(r["benign_cohort"] for r in rows)
    rate_a = Fraction(sum(r[f"{baseline}_benign_fp"] for r in rows), cohort)
    rate_c = Fraction(sum(r[f"{treatment}_benign_fp"] for r in rows), cohort)
    p = sign_flip_p(diffs)
    return {
        "baseline": baseline,
        "treatment": treatment,
        "cutoffs": {baseline: a["cutoff"], treatment: c["cutoff"]},
        "tuning_benign_fp": {
            baseline: [a["tuning_benign_fp_customers"], a["tuning_benign_cohort"]],
            treatment: [c["tuning_benign_fp_customers"], c["tuning_benign_cohort"]],
        },
        "worlds": rows,
        "caught": {baseline: sum(r[baseline] for r in rows), treatment: sum(r[treatment] for r in rows)},
        "campaigns": campaigns,
        "lift_pp": float(Fraction(sum(diffs) * 100, campaigns)) if campaigns else 0.0,
        "sign_flip_p": float(p),
        "cells": cells,
        "benign_fp_rate": {baseline: float(rate_a), treatment: float(rate_c)},
        "guard_passes": rate_c - rate_a <= GUARD_MARGIN,
        # The protocol lists the worlds where C's rate exceeds A's by more than the margin, so a
        # pooled pass cannot hide a bad world.
        "worlds_over_guard_margin": [
            r["seed"]
            for r in rows
            if Fraction(r[f"{treatment}_benign_fp"] - r[f"{baseline}_benign_fp"], r["benign_cohort"])
            > GUARD_MARGIN
        ],
        "budget": budget,
        "worlds_over_budget": {
            baseline: sum(r[f"{baseline}_benign_fp"] > budget * r["benign_cohort"] for r in rows),
            treatment: sum(r[f"{treatment}_benign_fp"] > budget * r["benign_cohort"] for r in rows),
        },
    }
