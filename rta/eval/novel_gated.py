"""Gated step-up reassessment: the opt-in policy, its calibration and its diagnosis (v2).

See docs/v2-novel-detection.md, "Gated reassessment on fresh calibration data". Everything here is
offline and rules-only:

- The seed sets are the v2 calibration worlds ``v2/cal/01``-``08``, scored on waves 1-3 (their wave 3
  holds only calibration families), and the development worlds 100-119, scored on waves 1-2 only
  (``rta.detect.score.shown_waves``). Every other world is refused before anything is built or
  replayed: no v2 test world, no tuning, burned or reported v1 seed.
- The floor is a rules-only B0 replay (memory off, the frozen cutoff 72), in memory, writing nothing.
  ``S0`` reassesses B0's own step-ups; ``S40`` also treats every allowed in-case event scoring 40 or
  more as a step-up, a pessimistic stand-in for A, which steps up far more than B0.

Selection rule, fixed in the docs before the grid ran (commit ``eb4687b``):

1. Eligible: in every evaluation (seed set x stand-in) and every scored wave, early catches at least
   the frozen reassessment's; in every evaluation, added benign customers at most its; pooled over
   the four evaluations, strictly fewer added benign customers than it.
2. Choice: fewest pooled added benign customers under ``S40``; then fewest under ``S0``; then most
   added early catches over all four evaluations; then fewer gates on; then ``reassess_at`` closer
   to 14 (the higher on equal distance); then the shorter window.
3. Nothing eligible: nothing is selected and the gated policy stays disabled. No secondary rule.
4. Reported only: whether floor plus policy stays within 5% of the benign cohort per evaluation.
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
import json
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from rta.detect.anomaly import FROZEN
from rta.detect.reassess_gates import ALL_KINDS, NO_TRANSFER_NEW, GatedParams, gated_holds
from rta.eval.novel import apply, downgrades, extra_holds, raise_action

CALIBRATION = tuple(f"v2/cal/{n:02d}" for n in range(1, 9))
DEVELOPMENT = tuple(range(100, 120))
B0_CUTOFF = 72  # the frozen B0 cutoff (rta/tuning-freeze.json); a test checks it
WIDEN_AT = 40  # S40: allowed in-case events at or above this score count as step-ups
STAND_INS: dict[str, int | None] = {"S0": None, "S40": WIDEN_AT}
BUDGET = 0.05
TRIGGERS = {"all": ALL_KINDS, "no_transfer_new": NO_TRANSFER_NEW}

GRID = {
    "session_gate": ("off", "same_agent"),
    "triggers": ("all", "no_transfer_new"),
    "cross_channel": (False, True),
    "reassess_at": (13, 14, 15, 16),
    "window_seconds": (6 * 3600, 24 * 3600),
}

# The selection rule's choice on the grid, set after the grid ran on commit ``1fb8548``
# (``rta novelgated --calibrate`` checks it). ``None`` would mean the rule selected nothing.
GATED_V1: GatedParams | None = GatedParams(base=FROZEN, triggers=NO_TRANSFER_NEW)

Run = tuple[Any, Any, list[dict[str, Any]]]  # (world key, world, B0 decisions)


def params_for(point: Mapping[str, Any]) -> GatedParams:
    base = dataclasses.replace(
        FROZEN, reassess_at=point["reassess_at"], window_seconds=point["window_seconds"]
    )
    return GatedParams(
        base=base,
        session_gate=point["session_gate"],
        triggers=TRIGGERS[point["triggers"]],
        cross_channel=point["cross_channel"],
    )


def gated_policy(
    accounts: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    floor: Sequence[Mapping[str, Any]],
    *,
    params: GatedParams,
) -> list[dict[str, Any]]:
    """``floor`` (A, or a hybrid on A) raised to a hold on the events the gated reassessment of its
    own cases holds. Only an allow or a step-up is ever raised, so it never downgrades the floor."""
    holds = gated_holds(accounts, events, floor, params=params)
    chosen = [{**d, "action": raise_action(d["action"], hold=d["event_id"] in holds)} for d in floor]
    if downgrades(floor, chosen):
        raise AssertionError("the gated policy lowered a floor action")  # pragma: no cover
    return chosen


# ----- worlds -----------------------------------------------------------------------------------


def check_world(key: Any) -> None:
    """Refuse every world outside the two seed sets, before anything is built."""
    if isinstance(key, str):
        if key not in CALIBRATION:
            raise ValueError(f"the gated calibration uses only v2/cal/01-08 and worlds 100-119, not {key}")
    elif isinstance(key, bool) or not isinstance(key, int) or key not in DEVELOPMENT:
        raise ValueError(f"the gated calibration uses only v2/cal/01-08 and worlds 100-119, not {key}")


async def _replay(key: Any) -> Run:
    check_world(key)
    if isinstance(key, str):
        from rta.detect.agents import make_agents
        from rta.detect.feed import feed_from_campaigns
        from rta.detect.memory import MemoryMode, SharedMemory
        from rta.detect.pipeline import Pipeline
        from rta.world.v2.generator import generate

        world = generate(key)  # refuses every test world before building (rta.world.v2.gate)
        accounts = json.loads(json.dumps(world.accounts))
        events = json.loads(json.dumps(world.events))
        pipeline = Pipeline(
            accounts, make_agents("rules"), SharedMemory(MemoryMode.OFF, {}),
            feed_from_campaigns(world.campaigns), run_id=f"b0-{key}", cutoff=B0_CUTOFF,
        )  # fmt: skip
        result = await pipeline.run(events)
        return key, world, result.decisions
    from rta.detect.run import replay_world

    world, result = await replay_world(
        key, memory="off", agents="rules", cutoff=B0_CUTOFF, poisoning="none", store="memory"
    )
    return key, world, result.decisions


def replays(keys: Sequence[Any]) -> list[Run]:
    for key in keys:
        check_world(key)  # all refused before any replay

    async def run_all() -> list[Run]:
        return [await _replay(key) for key in keys]

    return asyncio.run(run_all())


def waves_for(key: Any) -> frozenset[int]:
    from rta.detect.score import ALL_WAVES, shown_waves

    check_world(key)
    return ALL_WAVES if isinstance(key, str) else shown_waves([key])


def stand_in(decisions: Sequence[Mapping[str, Any]], widen_at: int | None) -> list[dict[str, Any]]:
    """B0's decisions, with every allowed in-case event scoring ``widen_at`` or more a step-up."""
    if widen_at is None:
        return [dict(d) for d in decisions]
    return [
        {**d, "action": "step_up"}
        if d["action"] == "allow" and d.get("case_id") is not None and d["score"] >= widen_at
        else dict(d)
        for d in decisions
    ]


# ----- scoring ----------------------------------------------------------------------------------

HoldsFn = Callable[[Any, list[dict[str, Any]]], set[str]]


def _reference(world: Any, floor: list[dict[str, Any]]) -> set[str]:
    return extra_holds(world.accounts, world.events, floor, params=FROZEN)["reassess"]


def _gated(point: Mapping[str, Any]) -> HoldsFn:
    params = params_for(point)
    return lambda world, floor: gated_holds(world.accounts, world.events, floor, params=params)


def _score(key: Any, world: Any, decisions: list[dict[str, Any]]) -> dict[str, Any]:
    from rta.detect.score import score_run

    result = score_run(world, decisions, waves=waves_for(key))
    return {
        **{f"wave_{w}": n for w, n in result["caught_before_by_wave"].items()},
        "benign_flagged": result["benign_fp_customers"],
        "benign_cohort": result["benign_cohort"],
    }


class Evaluation:
    """One seed set under one stand-in: the floor scored once, then any number of hold sets."""

    def __init__(self, runs: Sequence[Run], widen_at: int | None) -> None:
        self.worlds = [(key, world, stand_in(decisions, widen_at)) for key, world, decisions in runs]
        self.floor = [_score(key, world, floor) for key, world, floor in self.worlds]

    def per_world(self, holds: HoldsFn) -> list[dict[str, Any]]:
        rows = []
        for (key, world, floor), base in zip(self.worlds, self.floor, strict=True):
            ids = holds(world, floor)
            raised = apply(floor, {"anomaly": set(), "reassess": ids})["reassess"]
            got = _score(key, world, raised)
            rows.append({"world": key, "floor": base, "policy": got, "holds": len(ids)})
        return rows

    def totals(self, holds: HoldsFn) -> dict[str, Any]:
        floor, policy = Counter(), Counter()
        for row in self.per_world(holds):
            floor.update(row["floor"])
            policy.update(row["policy"])
        waves = sorted(k for k in floor if k.startswith("wave_"))
        return {
            "floor": dict(floor),
            "policy": dict(policy),
            "added_benign": policy["benign_flagged"] - floor["benign_flagged"],
            "added_caught": {w: policy[w] - floor[w] for w in waves},
            "within_5_percent": policy["benign_flagged"] <= BUDGET * policy["benign_cohort"],
        }


def eligible(
    point_evals: Mapping[str, Mapping[str, Any]], reference: Mapping[str, Mapping[str, Any]]
) -> bool:
    """Step 1 of the selection rule."""
    for name, ev in point_evals.items():
        ref = reference[name]
        if any(ev["added_caught"][w] < ref["added_caught"][w] for w in ref["added_caught"]):
            return False
        if ev["added_benign"] > ref["added_benign"]:
            return False
    pooled = sum(ev["added_benign"] for ev in point_evals.values())
    return pooled < sum(ref["added_benign"] for ref in reference.values())


def selection_key(point: Mapping[str, Any], point_evals: Mapping[str, Mapping[str, Any]]) -> tuple:
    """Step 2 of the selection rule: the smallest key wins."""
    s40 = sum(ev["added_benign"] for name, ev in point_evals.items() if name.endswith("/S40"))
    s0 = sum(ev["added_benign"] for name, ev in point_evals.items() if name.endswith("/S0"))
    caught = sum(sum(ev["added_caught"].values()) for ev in point_evals.values())
    gates = params_for(point).gates_on
    return (
        s40,
        s0,
        -caught,
        gates,
        abs(point["reassess_at"] - 14),
        -point["reassess_at"],
        point["window_seconds"],
    )


def select(
    rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Mapping[str, Any]]]],
    reference: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Steps 1-3 of the selection rule on (grid point, evaluations) pairs."""
    keyed = [(selection_key(p, e), dict(p)) for p, e in rows if eligible(e, reference)]
    return min(keyed, key=lambda x: x[0])[1] if keyed else None


def grid_points() -> list[dict[str, Any]]:
    return [dict(zip(GRID, values, strict=True)) for values in itertools.product(*GRID.values())]


def _evaluations(cal: Sequence[Run], dev: Sequence[Run]) -> dict[str, Evaluation]:
    return {
        f"{name}/{stand}": Evaluation(runs, widen)
        for name, runs in (("calibration", cal), ("development", dev))
        for stand, widen in STAND_INS.items()
    }


def calibrate() -> dict[str, Any]:
    """Run the grid on both seed sets and both stand-ins, then apply the selection rule."""
    cal, dev = replays(CALIBRATION), replays(DEVELOPMENT)
    evals = _evaluations(cal, dev)
    reference = {name: ev.totals(_reference) for name, ev in evals.items()}
    rows = [(p, {name: ev.totals(_gated(p)) for name, ev in evals.items()}) for p in grid_points()]
    chosen = select(rows, reference)
    report: dict[str, Any] = {
        "version": "reassess-gated-v1",
        "calibration_worlds": list(CALIBRATION),
        "development_worlds": list(DEVELOPMENT),
        "stand_ins": {k: v for k, v in STAND_INS.items()},
        "grid": {k: list(v) for k, v in GRID.items()},
        "reference": reference,
        "rows": [
            {
                **p,
                "eligible": eligible(e, reference),
                **{f"{name}:added_benign": ev["added_benign"] for name, ev in e.items()},
                **{f"{name}:added_caught": ev["added_caught"] for name, ev in e.items()},
            }
            for p, e in rows
        ],
        "eligible": sum(eligible(e, reference) for _, e in rows),
        "chosen": chosen,
    }
    if chosen is not None:
        detail = next(e for p, e in rows if p == chosen)
        report["chosen_totals"] = detail
        report["chosen_per_world"] = {
            name: [
                {
                    "world": r["world"],
                    **{f"policy_{k}": v for k, v in r["policy"].items()},
                    "floor_benign": r["floor"]["benign_flagged"],
                    "holds": r["holds"],
                }
                for r in ev.per_world(_gated(chosen))
            ]
            for name, ev in evals.items()
        }
    report["gated_v1_matches_choice"] = (GATED_V1 is None and chosen is None) or (
        GATED_V1 is not None and chosen is not None and params_for(chosen) == GATED_V1
    )
    return report


# ----- diagnosis --------------------------------------------------------------------------------


def classify_holds(key: Any, world: Any, floor: Sequence[Mapping[str, Any]], holds: set[str]) -> Counter:
    """Count the holds by what they hit. Labels are read for scoring only. On a development world
    the victims of unscored waves are left out entirely, so no withheld label is used."""
    waves = waves_for(key)
    hidden = {c["victim_account_id"] for c in world.campaigns if c["wave"] not in waves}
    victims = {c["victim_account_id"] for c in world.campaigns} - hidden
    events = [e for e in world.events if e["account_id"] not in hidden]  # dropped before any label
    shown = {e["event_id"] for e in events}
    labels = {lab["event_id"]: lab for lab in world.labels if lab["event_id"] in shown}
    new_customers = {r["account_id"] for r in world.manifest.get("new_customers", [])}
    flagged = {d["account_id"] for d in floor if d["action"] in ("hold", "block")}
    types: dict[str, set[str]] = {}
    for e in events:
        kind = labels[e["event_id"]]["benign_lookalike_type"]
        if kind:
            types.setdefault(e["account_id"], set()).add(kind)
    counts: Counter = Counter()
    newly: set[str] = set()
    for e in events:
        if e["event_id"] not in holds:
            continue
        account, label = e["account_id"], labels[e["event_id"]]
        if label["is_attack"]:
            counts[f"attack:wave_{label['wave']}"] += 1
        elif account in victims:
            counts["victim:genuine_event"] += 1
        else:
            kind = (
                label["benign_lookalike_type"]
                or "+".join(sorted(types.get(account, ())))
                or ("new_customer" if account in new_customers else "routine")
            )
            counts[f"genuine:{kind}"] += 1
            if account in new_customers:
                counts["genuine:of_which_new_customer"] += 1
            if account not in flagged and account not in newly:
                newly.add(account)
                counts["genuine:customers_newly_flagged"] += 1
    return counts


def diagnose() -> dict[str, Any]:
    """The frozen reassessment's holds (and, if selected, the gated policy's) by what they hit."""
    cal, dev = replays(CALIBRATION), replays(DEVELOPMENT)
    evals = _evaluations(cal, dev)
    policies: dict[str, HoldsFn] = {"frozen": _reference}
    if GATED_V1 is not None:
        params = GATED_V1
        policies["gated_v1"] = lambda w, f: gated_holds(w.accounts, w.events, f, params=params)
    out: dict[str, Any] = {}
    for name, ev in evals.items():
        for policy, holds in policies.items():
            counts: Counter = Counter()
            for key, world, floor in ev.worlds:
                counts.update(classify_holds(key, world, floor, holds(world, floor)))
            out[f"{name}/{policy}"] = dict(sorted(counts.items()))
    return out
