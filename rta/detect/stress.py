"""The arms pilot on stress worlds: does shared memory still help when the world is harder?

A descriptive sensitivity analysis (docs/stress-worlds.md), run like ``rta pilot`` but on the
stress variants of ``rta.world.stress``. For each variant, each arm's cutoff τ is fitted on that
variant's tuning worlds 0-1 (pooled benign cohort, 5%), then both arms replay the variant's
development worlds 100-119 at their own τ, and the comparison has the shape of the protocol's
primary endpoint (``rta.detect.pilot.compare``). The oracle of the world check (rules plus exact
knowledge of confirmed wave-1 infrastructure) is run on the same shown worlds as a reference.

Rules agents and FakeMeko only, built here without settings, so no run spends Meko quota or calls
a model. Wave 3 is withheld, as in the evaluation harness (PR #29): every world is scored on a
copy without its wave-3 campaigns and their victims (``shown_world``), so no wave-3 count is
computed, printed or written. The replays still read the whole world, as every replay does.

These are development worlds of a variant that is not the main world. Nothing is set on them: no
prompt, rule, prefilter, weight or cutoff changes because of these numbers.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Iterable, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any

from rta.detect.agents import make_agents
from rta.detect.feed import FeedItem, read_feed
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pilot import compare, sign_flip_p
from rta.detect.pipeline import Pipeline
from rta.detect.run import DEVELOPMENT_SEEDS
from rta.detect.score import pooled_cutoff, score_run
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.world import TUNING_SEEDS, WorldData
from rta.world.generator import dumps_json
from rta.world.oracle import check_seed as oracle_check
from rta.world.stress import MAIN, STRESS_V1, StressVariant, generate_stress

SHOWN_WAVES = frozenset({1, 2})
BASELINE, TREATMENT = "off", "patterns"  # the shapes of arms A (= B0 with rules agents) and C
BUDGET = 0.05
AGENTS = ("decider", "login", "device", "transaction", "support")


def sweep_variants() -> list[StressVariant]:
    """The sweep, fixed before any stress world was generated: reuse 0.5, 0.25, 0.1 and 0, each
    with every call shown, with STRESS_V1's hidden callers, and with every attack call hidden. Its
    reuse-0.5 cell with every call shown is the main world (MAIN), and its reuse-0.25 cell with
    STRESS_V1's callers is STRESS_V1."""
    callers = {
        "shown": (0.0, 0.0, 0.0),
        "hidden": (
            STRESS_V1.attack_withheld_share,
            STRESS_V1.attack_victim_number_share,
            STRESS_V1.benign_withheld_share,
        ),
        "all-hidden": (0.9, 0.1, STRESS_V1.benign_withheld_share),
    }
    variants = []
    for reuse in (0.5, 0.25, 0.1, 0.0):
        for label, (withheld, spoofed, benign) in callers.items():
            variant = StressVariant(
                name=f"reuse-{reuse:g}-{label}",
                reuse_prob=reuse,
                attack_withheld_share=withheld,
                attack_victim_number_share=spoofed,
                benign_withheld_share=benign,
            )
            for anchor in (MAIN, STRESS_V1):
                if variant.model_dump(exclude={"name"}) == anchor.model_dump(exclude={"name"}):
                    variant = anchor
            variants.append(variant)
    return variants


def shown_world(world: WorldData, waves: frozenset[int] = SHOWN_WAVES) -> WorldData:
    """A copy of ``world`` without the campaigns of the other waves and without their attack
    events, so that scoring it computes no withheld outcome. A customer who is a victim only in a
    dropped campaign is dropped too, with all their events, so the benign cohort and every benign
    customer's events stay the same as in the whole world. The same rule as the evaluation
    harness's ``shown_world`` (PR #29)."""
    kept = [c for c in world.campaigns if c["wave"] in waves]
    dropped = {c["victim_account_id"] for c in world.campaigns} - {c["victim_account_id"] for c in kept}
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


def _feed(world: WorldData) -> list[FeedItem]:
    """The analyst feed, read by ``rta.detect.feed.read_feed`` from the world's ``campaigns.json``,
    as ``rta run`` reads it."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "campaigns.json"
        path.write_bytes(dumps_json(world.campaigns))
        return read_feed(path)


async def replay(world: WorldData, memory: str, run_id: str) -> list[dict[str, Any]]:
    """One rules-agent replay of the whole world on FakeMeko; returns the decisions. The detector
    gets copies of the accounts and events (as read back from their files) and the analyst feed,
    nothing else."""
    mode = MemoryMode(memory)
    accounts = json.loads(json.dumps(world.accounts))
    events = json.loads(json.dumps(world.events))
    gateways: dict[str, MemoryGateway] = {}
    if mode is not MemoryMode.OFF:
        fake = FakeMeko()  # one store shared by every agent of the run
        gateways = {
            name: MemoryGateway(fake, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
            for name in AGENTS
        }
    pipeline = Pipeline(
        accounts, make_agents("rules"), SharedMemory(mode, gateways), _feed(world), run_id=run_id
    )
    try:
        result = await pipeline.run(events)
    finally:
        for gateway in gateways.values():
            await gateway.aclose()
    return result.decisions


async def run_variant(
    variant: StressVariant, seeds: Sequence[int] = DEVELOPMENT_SEEDS, budget: float = BUDGET
) -> dict[str, Any]:
    """Fit both arms on the variant's tuning worlds and compare them on its development worlds,
    waves 1 and 2 only."""
    if not seeds or any(type(seed) is not int or seed not in DEVELOPMENT_SEEDS for seed in seeds):
        raise ValueError("the stress pilot runs the development seeds 100-119 only")
    tuning = {seed: generate_stress(seed, variant) for seed in TUNING_SEEDS}
    worlds = {seed: generate_stress(seed, variant) for seed in seeds}
    arms: dict[str, dict[str, Any]] = {}
    for memory in (BASELINE, TREATMENT):
        runs = []
        for seed, world in tuning.items():
            decisions = await replay(world, memory, f"stress-{variant.name}-seed-{seed}-{memory}")
            runs.append((shown_world(world), decisions))
        fit = pooled_cutoff(runs, budget)
        scored = []
        for seed, world in worlds.items():
            decisions = await replay(world, memory, f"stress-{variant.name}-seed-{seed}-{memory}")
            scored.append({"seed": seed, **score_run(shown_world(world), decisions, fit["cutoff"])})
        arms[memory] = {
            "cutoff": fit["cutoff"],
            "tuning_benign_fp_customers": fit["benign_fp_customers"],
            "tuning_benign_cohort": fit["benign_cohort"],
            "worlds": scored,
        }
    report = compare(arms[BASELINE], arms[TREATMENT], baseline=BASELINE, treatment=TREATMENT, budget=budget)
    wave1 = [
        (wa["caught_before_by_wave"].get("1", 0), wc["caught_before_by_wave"].get("1", 0))
        for wa, wc in zip(arms[BASELINE]["worlds"], arms[TREATMENT]["worlds"], strict=True)
    ]
    # On the shown world, so no wave-3 outcome is computed. Its threshold is calibrated on the days
    # before wave 2 without the customers who are victims only in wave 3, so its calibration cohort
    # is smaller than in `rta world oracle` (docs/stress-worlds.md, "How it is measured").
    oracle = [oracle_check(shown_world(world), budget) for world in worlds.values()]
    report.update(
        variant=variant.model_dump(),
        wave1={
            "campaigns": sum(w["campaigns_by_wave"].get("1", 0) for w in arms[BASELINE]["worlds"]),
            "caught": {BASELINE: sum(a for a, _ in wave1), TREATMENT: sum(c for _, c in wave1)},
            "sign_flip_p": float(sign_flip_p([c - a for a, c in wave1])),
        },
        oracle={
            "rules_caught_before": sum(r.rules.caught_before(r.world, 2) for r in oracle),
            "oracle_caught_before": sum(r.oracle.caught_before(r.world, 2) for r in oracle),
            "oracle_fp_rate": float(
                Fraction(sum(r.oracle.fp_customers for r in oracle), sum(r.oracle.cohort for r in oracle))
            ),
        },
        reused_wave2=_reuse_counts(worlds.values()),
        wave2_by_group=_by_group(worlds, arms[BASELINE]["worlds"], arms[TREATMENT]["worlds"]),
    )
    return report


EXACT_KINDS = ("payee_ids", "device_fps", "ips", "caller_numbers")


def _group(campaign: dict[str, Any]) -> str:
    """``ring``: linked to wave 1 by construction, whatever the reuse rate; ``crew_reusing``: a crew
    campaign that reuses at least one exact indicator of wave 1; ``crew_fresh``: one that reuses none."""
    if campaign["ring_id"]:
        return "ring"
    reused = any(campaign["reused_indicators"][kind] for kind in EXACT_KINDS)
    return "crew_reusing" if reused else "crew_fresh"


def _by_group(
    worlds: dict[int, WorldData], baseline: list[dict[str, Any]], treatment: list[dict[str, Any]]
) -> dict[str, dict[str, int]]:
    """Wave-2 campaigns and each arm's catches before completion, by how the campaign links to wave 1."""
    groups = {g: {"campaigns": 0, BASELINE: 0, TREATMENT: 0} for g in ("ring", "crew_reusing", "crew_fresh")}
    for wa, wc in zip(baseline, treatment, strict=True):
        for campaign in worlds[wa["seed"]].campaigns:
            if campaign["wave"] != 2:
                continue
            row = groups[_group(campaign)]
            row["campaigns"] += 1
            row[BASELINE] += wa["outcomes"][campaign["campaign_id"]] == "before"
            row[TREATMENT] += wc["outcomes"][campaign["campaign_id"]] == "before"
    return groups


def _reuse_counts(worlds: Iterable[WorldData]) -> dict[str, int]:
    """How many wave-2 campaigns reuse at least one exact indicator of wave 1, by kind, and how many
    wave-2 attack calls showed no number: what the variant left for memory to find."""
    counts = {"campaigns": 0, "any": 0, "payee_ids": 0, "device_fps": 0, "ips": 0, "caller_numbers": 0}
    calls = withheld = 0
    for world in worlds:
        events = {e["event_id"]: e for e in world.events}
        for c in world.campaigns:
            if c["wave"] != 2:
                continue
            counts["campaigns"] += 1
            reused = {k: v for k, v in c["reused_indicators"].items() if k in counts and v}
            counts["any"] += bool(reused)
            for kind in reused:
                counts[kind] += 1
            for i in c["event_ids"]:
                payload = events[i]["payload"]
                if events[i]["event_type"] == "support_contact" and payload["medium"] == "phone":
                    calls += 1
                    withheld += payload["caller_number_hash"] is None
    return {**counts, "attack_calls": calls, "attack_calls_withheld": withheld}


async def run_stress(variants: Sequence[StressVariant] = (STRESS_V1,)) -> dict[str, Any]:
    return {"variants": [await run_variant(v) for v in variants]}


__all__ = ["MAIN", "STRESS_V1", "run_stress", "run_variant", "shown_world", "sweep_variants"]
