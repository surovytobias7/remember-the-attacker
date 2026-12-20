"""Calibration of the novel-attack policies on development and tuning worlds only (v2, opt-in).

There are no model decisions for these worlds, and none are created here: the floor and the
step-ups to reassess are rules-only B0 replays (memory off, the frozen B0 cutoff), replayed in
memory with nothing written. The protocol scores waves 1 and 2 only on these worlds
(``rta.detect.score.shown_waves``), so wave 3 never enters the choice.

Selection rule, fixed before the grid was run (docs/v2-novel-detection.md, "Calibration"):

1. On the development worlds 100-119, pooled, keep the configurations that add at most
   ``MAX_ADDED_BENIGN`` of the benign cohort in benign customers flagged over B0.
2. Among them take the most early catches added in waves 1 and 2 together; on a tie, fewer added
   benign customers, then the stricter (higher) thresholds, then the shorter window.
3. Check the choice on the tuning worlds 0-1: B0 plus the policy must stay within the pooled 5%
   benign budget. If it does not, the policies stay disabled.

The first run of this rule selected nothing: no configuration that adds an early catch stayed
within ``MAX_ADDED_BENIGN``. Before any reported decision was read, a secondary rule was added and
disclosed: the same steps with ``RELAXED_ADDED_BENIGN``. Its choice is the frozen exploratory
candidate (``rta.detect.anomaly.FROZEN``); the primary rule's outcome, disabled, is reported too.
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
from collections import Counter
from collections.abc import Sequence
from typing import Any

from rta.detect.anomaly import FROZEN, AnomalyParams
from rta.eval.novel import apply, extra_holds

DEVELOPMENT = tuple(range(100, 120))
TUNING = (0, 1)
B0_CUTOFF = 72  # the frozen B0 cutoff (rta/tuning-freeze.json); a test checks it
MAX_ADDED_BENIGN = 0.003  # of the pooled benign cohort, over the floor (8 of 2,680)
RELAXED_ADDED_BENIGN = 0.005  # secondary rule, added after the primary selected nothing
BUDGET = 0.05
OFF = 99  # a threshold no score reaches

GRID = {
    "hold_at": (12, 14, 15, 16, OFF),
    "reassess_at": (12, 14, 15, 16, OFF),
    "window_seconds": (6 * 3600, 24 * 3600, 48 * 3600, 7 * 86400),
    "min_pairs": (1, 2, 3),
}


def _check(seeds: Sequence[int]) -> None:
    allowed = set(DEVELOPMENT) | set(TUNING)
    if bad := [s for s in seeds if s not in allowed]:
        raise ValueError(f"calibration uses only worlds 100-119 and 0-1, not {bad}")


async def _replays(seeds: Sequence[int]) -> list[tuple[Any, list[dict[str, Any]]]]:
    _check(seeds)
    from rta.detect.run import replay_world

    out = []
    for seed in seeds:
        world, result = await replay_world(
            seed, memory="off", agents="rules", cutoff=B0_CUTOFF, poisoning="none", store="memory"
        )
        out.append((world, result.decisions))
    return out


def evaluate(runs: Sequence[tuple[Any, list[dict[str, Any]]]], params: AnomalyParams) -> dict[str, Any]:
    """Pooled shown-wave catches and benign customers for B0 and each extra on top of B0."""
    from rta.detect.score import score_run, shown_waves

    totals: dict[str, Counter] = {}
    for world, decisions in runs:
        _check([world.seed])
        waves = shown_waves([world.seed])
        holds = extra_holds(world.accounts, world.events, decisions, params=params)
        for name, chosen in {"B0": decisions, **apply(decisions, holds)}.items():
            result = score_run(world, chosen, waves=waves)
            counts = totals.setdefault(name, Counter())
            counts.update({f"wave_{w}": n for w, n in result["caught_before_by_wave"].items()})
            counts["benign_flagged"] += result["benign_fp_customers"]
            counts["benign_cohort"] += result["benign_cohort"]
    return {name: dict(counts) for name, counts in totals.items()}


def _gain(result: dict[str, Any], name: str) -> tuple[int, int]:
    base, got = result["B0"], result[name]
    caught = sum(got[k] - base[k] for k in got if k.startswith("wave_"))
    return caught, got["benign_flagged"] - base["benign_flagged"]


def select(
    development: list[tuple[dict[str, Any], dict[str, Any]]], budget: float = MAX_ADDED_BENIGN
) -> dict[str, Any] | None:
    """The selection rule's steps 1-2 on (grid point, evaluation) pairs of ``combined``."""
    eligible = []
    for point, result in development:
        caught, added = _gain(result, "combined")
        cohort = result["B0"]["benign_cohort"]
        if added <= budget * cohort and caught > 0:
            key = (-caught, added, -point["hold_at"], -point["reassess_at"], point["window_seconds"])
            eligible.append((key, point))
    return min(eligible, key=lambda x: x[0])[1] if eligible else None


def calibrate() -> dict[str, Any]:
    """Run the grid on the development worlds, select, then check on the tuning worlds."""
    dev = asyncio.run(_replays(DEVELOPMENT))
    rows = []
    for values in itertools.product(*GRID.values()):
        point = dict(zip(GRID, values, strict=True))
        if point["hold_at"] == OFF and point["min_pairs"] != 1:
            continue  # min_pairs only acts on direct holds
        result = evaluate(dev, dataclasses.replace(FROZEN, **point))
        rows.append((point, result))
    report: dict[str, Any] = {
        "development_worlds": list(DEVELOPMENT),
        "tuning_worlds": list(TUNING),
        "grid": {k: list(v) for k, v in GRID.items()},
        "development": [
            {**p, "added_caught": _gain(r, "combined")[0], "added_benign": _gain(r, "combined")[1]}
            for p, r in rows
        ],
    }
    tuning_runs = None
    for rule, budget in (("primary", MAX_ADDED_BENIGN), ("relaxed", RELAXED_ADDED_BENIGN)):
        chosen = select(rows, budget)
        entry: dict[str, Any] = {"max_added_benign": budget, "chosen": chosen}
        if chosen is not None:
            entry["development"] = next(r for p, r in rows if p == chosen)
            tuning_runs = tuning_runs or asyncio.run(_replays(TUNING))
            tuning = evaluate(tuning_runs, dataclasses.replace(FROZEN, **chosen))
            combined = tuning["combined"]
            entry["tuning"] = tuning
            entry["tuning_within_budget"] = combined["benign_flagged"] <= BUDGET * combined["benign_cohort"]
        report[rule] = entry
    frozen = {k: getattr(FROZEN, k) for k in GRID}
    report["frozen"] = frozen
    relaxed = report["relaxed"]
    report["frozen_matches_relaxed_choice"] = relaxed.get("tuning_within_budget") is True and {
        k: relaxed["chosen"][k] for k in GRID if k != "min_pairs"
    } == {k: frozen[k] for k in GRID if k != "min_pairs"}
    return report
