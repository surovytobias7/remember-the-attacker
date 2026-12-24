"""What shared memory does to genuine customers who meet a remembered attacker identifier (``rta collisions``;
docs/shared-identifier-stress.md holds the rule, committed before the first count).

The development worlds with collisions (``rta.world.collisions``) are replayed as the stress study replays
its worlds (``rta.detect.stress.replay``): rules agents, FakeMeko, only waves 1 and 2 scored, genuine
customers counted over the whole month. Three detectors: the rules without memory, the rules with arm C's
memory, and the rules beside a plain blocklist of the confirmed identifiers, the oracle check's
(``rta.world.oracle.oracle_hits``).

It is exploratory: no arm, cutoff, text or rule depends on it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from rta.detect.agents import Observation
from rta.detect.pipeline import DEFAULT_CUTOFF, STEP_UP_AT, RunResult, score_case
from rta.detect.recall_report import CLASSES, classify, evidence_at
from rta.detect.score import PRE_FREEZE_WAVES, shown_world
from rta.detect.stress import BASELINE, TREATMENT, replay
from rta.eval.harness import GRID, GUARD_MARGIN, NEVER_FLAGS, WorldRun
from rta.world import WorldData
from rta.world.collisions import KINDS, Collision, collide
from rta.world.oracle import oracle_hits
from rta.world.stress import DEVELOPMENT_SEEDS, MAIN, generate_stress

CUTOFF = DEFAULT_CUTOFF  # 72, the frozen cutoff of the rules and the stress study's with memory
OFF, MEMORY, BLOCKLIST = "off", "memory", "blocklist"
DETECTORS = (OFF, MEMORY, BLOCKLIST)
BUDGETS = (0.01, 0.02, 0.05)
LISTED = 100  # the score of an event that a blocklist blocks


@dataclass(frozen=True)
class Setting:
    name: str
    share: float
    kinds: tuple[str, ...] = KINDS


SETTINGS = (
    Setting("none", 0.0),
    Setting("1%", 0.01),
    Setting("5%", 0.05),
    *(Setting(f"5% {kind}", 0.05, (kind,)) for kind in KINDS),
)


@dataclass
class Replayed:
    """One world of one setting, replayed by the three detectors."""

    seed: int
    collisions: list[Collision]
    runs: dict[str, WorldRun]
    memory: RunResult


async def replay_world(seed: int, setting: Setting) -> Replayed:
    if type(seed) is not int or seed not in DEVELOPMENT_SEEDS:
        raise ValueError("a development world only: a seed from 100 to 119")
    world = generate_stress(seed, MAIN)
    world, collisions = collide(world, setting.share, setting.kinds)
    results = {
        name: await replay(world, memory, f"collisions-{seed}-{memory}")
        for name, memory in ((OFF, BASELINE), (MEMORY, TREATMENT))
    }
    decisions = {name: result.decisions for name, result in results.items()}
    decisions[BLOCKLIST] = _with_blocklist(world, decisions[OFF])
    truth = shown_world(world, PRE_FREEZE_WAVES)
    runs = {name: WorldRun(seed, truth, decisions[name], PRE_FREEZE_WAVES) for name in DETECTORS}
    return Replayed(seed, collisions, runs, results[MEMORY])


def _with_blocklist(world: WorldData, decisions: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The decisions of the rules alone, and every event with a confirmed identifier blocked at any cutoff."""
    hit = {e["event_id"] for e, on_list in zip(world.events, oracle_hits(world), strict=True) if on_list}
    return [{**d, "score": LISTED, "action": "block"} if d["event_id"] in hit else dict(d) for d in decisions]


# ----- the counts ---------------------------------------------------------------------------------


def count(worlds: Sequence[Replayed], without: Sequence[Replayed]) -> dict[str, Any]:
    """One setting over all worlds; ``without`` are the same worlds without collisions."""
    if [w.seed for w in worlds] != [w.seed for w in without]:
        raise ValueError("the two settings must hold the same worlds in the same order")
    cohort = sum(w.runs[OFF].cohort for w in worlds)
    flagged = {name: sum(w.runs[name].fp_customers(CUTOFF) for w in worlds) for name in DETECTORS}
    return {
        "genuine_customers": cohort,
        "colliding": _by_kind(worlds),
        "wave2_campaigns": sum(w.runs[OFF].campaigns(2) for w in worlds),
        "wave1_campaigns": sum(w.runs[OFF].campaigns(1) for w in worlds),
        "detectors": {
            name: {
                "wave2_caught": sum(w.runs[name].caught(CUTOFF, 2) for w in worlds),
                "wave1_caught": sum(w.runs[name].caught(CUTOFF, 1) for w in worlds),
                "genuine_flagged": flagged[name],
                "colliding": _colliding(name, worlds, without),
                "others": _others(name, worlds, without),
                "stricter": {f"{budget:.0%}": _within(name, worlds, budget) for budget in BUDGETS},
            }
            for name in DETECTORS
        },
        "margin": {
            "extra_customers": flagged[MEMORY] - flagged[OFF],
            "kept": Fraction(flagged[MEMORY] - flagged[OFF], cohort) <= GUARD_MARGIN,
        },
        "reasons": _reasons(worlds, without),
        "worlds": [
            {
                "seed": w.seed,
                "colliding": len(w.collisions),
                "wave2_caught": {name: w.runs[name].caught(CUTOFF, 2) for name in DETECTORS},
                "genuine_flagged": {name: w.runs[name].fp_customers(CUTOFF) for name in DETECTORS},
            }
            for w in worlds
        ],
    }


def _by_kind(worlds: Sequence[Replayed]) -> dict[str, int]:
    kinds = Counter(c.kind for w in worlds for c in w.collisions)
    return {"customers": sum(kinds.values())} | {kind: kinds[kind] for kind in KINDS}


def _colliding(name: str, worlds: Sequence[Replayed], without: Sequence[Replayed]) -> dict[str, Any]:
    """The colliding customers of one detector by the highest score of their month. ``flagged_anyway``
    are those that the detector flags in the world without collisions too."""
    tops: Counter[int] = Counter()
    by_kind: Counter[str] = Counter()
    blocked = anyway = 0
    for world, plain in zip(worlds, without, strict=True):
        run = world.runs[name]
        actions: dict[str, set[str]] = {}
        for d in _on_genuine_events(run):
            actions.setdefault(d["account_id"], set()).add(d["action"])
        for collision in world.collisions:
            top = run.customer_max[collision.account_id]
            tops[top] += 1
            if top < CUTOFF:
                continue
            by_kind[collision.kind] += 1
            blocked += "block" in actions[collision.account_id]
            anyway += plain.runs[name].customer_max.get(collision.account_id, 0) >= CUTOFF
    flagged = sum(by_kind.values())
    return {
        "flagged": flagged,
        "flagged_by_kind": {kind: by_kind[kind] for kind in KINDS},
        "blocked": blocked,
        "held_only": flagged - blocked,
        "flagged_anyway": anyway,
        "stepped_up_only": sum(n for top, n in tops.items() if STEP_UP_AT <= top < CUTOFF),
        "highest_scores": {str(top): tops[top] for top in sorted(tops)},
    }


def _on_genuine_events(run: WorldRun) -> list[dict[str, Any]]:
    """The decisions that can be a false alarm. A bot's failed login on a genuine customer's account is an
    attack event, and a flag on it is none."""
    genuine = {r["event_id"] for r in run.world.labels if not r["is_attack"]}
    return [d for d in run.decisions if d["event_id"] in genuine]


def _others(name: str, worlds: Sequence[Replayed], without: Sequence[Replayed]) -> dict[str, int]:
    """The genuine customers who do not collide: how many are flagged here, and in the worlds without
    collisions. A difference would come through what the detector keeps of the colliding customers."""
    here = before = 0
    for world, plain in zip(worlds, without, strict=True):
        colliding = {c.account_id for c in world.collisions}
        for run, is_here in ((world.runs[name], True), (plain.runs[name], False)):
            n = sum(top >= CUTOFF for account, top in run.customer_max.items() if account not in colliding)
            here, before = (here + n, before) if is_here else (here, before + n)
    return {"flagged": here, "flagged_without_collisions": before}


def _within(name: str, worlds: Sequence[Replayed], budget: float) -> dict[str, Any]:
    """The lowest cutoff at which at most ``budget`` of the genuine customers are flagged, and what is caught
    there. Cutoff 101 flags nobody."""
    runs = [w.runs[name] for w in worlds]
    cohort = sum(run.cohort for run in runs)
    limit = Fraction(str(budget)) * cohort
    cutoff = next(tau for tau in GRID if sum(run.fp_customers(tau) for run in runs) <= limit)
    return {
        "cutoff": cutoff,
        "possible": cutoff != NEVER_FLAGS,
        "genuine_flagged": sum(run.fp_customers(cutoff) for run in runs),
        "colliding_flagged": sum(
            w.runs[name].customer_max[c.account_id] >= cutoff for w in worlds for c in w.collisions
        ),
        "wave2_caught": sum(run.caught(cutoff, 2) for run in runs),
    }


def _reasons(worlds: Sequence[Replayed], without: Sequence[Replayed]) -> dict[str, Any]:
    """Why memory flags the colliding customers whom it does not flag without their collision: from the trace
    behind each one's first flag, its strongest memory evidence, whether the channels' risks alone would reach
    the cutoff, and the signals in the case."""
    evidence: Counter[str] = Counter()
    signals: Counter[str] = Counter()
    customers = without_points = at_collision = 0
    for world, plain in zip(worlds, without, strict=True):
        behind = evidence_at(world.memory.traces, world.memory.decisions)
        decisions = _on_genuine_events(world.runs[MEMORY])
        for collision in world.collisions:
            if plain.runs[MEMORY].customer_max.get(collision.account_id, 0) >= CUTOFF:
                continue
            own = (d for d in decisions if d["account_id"] == collision.account_id)
            first = next((d for d in own if d["score"] >= CUTOFF), None)
            if first is None:
                continue
            trace = behind[first["event_id"]]
            customers += 1
            evidence[classify(trace)] += 1
            at_collision += first["event_id"] in collision.event_ids
            observations = [Observation.model_validate(o) for o in trace["observations"]]
            without_points += score_case(observations, [], None)[0] >= CUTOFF
            names = sorted({name for o in observations for name in o.signals})
            signals[" + ".join(names)] += 1
    return {
        "customers": customers,
        "evidence": {name: evidence[name] for name in CLASSES},
        "first_flag_on_a_colliding_event": at_collision,
        "reaches_the_cutoff_without_memory_points": without_points,
        "signals": dict(sorted(signals.items(), key=lambda item: (-item[1], item[0]))),
    }


async def study(seeds: Sequence[int] = DEVELOPMENT_SEEDS) -> dict[str, Any]:
    """Every setting on every world."""
    report: dict[str, Any] = {"seeds": list(seeds), "cutoff": CUTOFF, "settings": []}
    without: list[Replayed] = []
    for setting in SETTINGS:
        worlds = [await replay_world(seed, setting) for seed in seeds]
        without = without or worlds
        report["settings"].append(
            {
                "name": setting.name,
                "share": setting.share,
                "kinds": list(setting.kinds) if setting.share else [],
                **count(worlds, without),
            }
        )
    return report


def setting_of(report: Mapping[str, Any], name: str) -> dict[str, Any]:
    return next(row for row in report["settings"] if row["name"] == name)


__all__ = ["BLOCKLIST", "CUTOFF", "DETECTORS", "MEMORY", "OFF", "SETTINGS", "collide", "count", "study"]
