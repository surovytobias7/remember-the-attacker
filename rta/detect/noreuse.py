"""Returning attackers who reuse no exact identifier, campaign by campaign (``rta noreuse``;
docs/no-reuse.md holds the rule, committed before the first count).

The worlds are the stress study's variant ``reuse-0-shown-ring-0`` (``rta.world.stress``), development seeds
only, rules agents, and the cutoff that study fitted. Each is replayed without memory and with arm C's
memory (signals and patterns, no extra), and :func:`compare` sets the runs side by side: which campaigns each
caught before completion, and which memory evidence was in force at the first flag.
``rta.detect.noreuse_live`` does the same with live Meko's answers. It is exploratory: no arm, cutoff, text or
rule depends on it.

**The replay stops at the first second of wave 3** (:func:`read_world`), which is held out on development
worlds. The pipeline only looks back, so the decisions before that are the ones of the whole month. The
customers who are victims only in wave 3 stay in the replay, as ordinary customers, and are left out of the
count of genuine customers, as the stress study leaves them out.

**Two shapes check the claim itself.** :class:`InProcess` stands in for the gateways with no memory service
behind it: its searches come back empty (``no_answers``), or with everything written so far (``no_search``),
and the pipeline's own checks do the rest. The first says what arm C catches without a search, the second
what a loop over the process's own records would catch.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from rta.detect.agents import make_agents
from rta.detect.feed import feed_from_campaigns
from rta.detect.library import wave_3_starts
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pipeline import Pipeline, RunResult
from rta.detect.recall_report import CLASSES, EXACT_KINDS, classify, evidence_at
from rta.detect.run import AGENT_NAMES, DEVELOPMENT_SEEDS
from rta.detect.score import PRE_FREEZE_WAVES, shown_world
from rta.detect.stress import ring_link_variants
from rta.eval.harness import WorldRun
from rta.memory import FakeMeko, MemoryGateway, MemoryHit, Recall
from rta.memory.factory import FAKE_DATAPACKS
from rta.world import WorldData
from rta.world.stress import generate_stress

VARIANT = next(v for v in ring_link_variants() if v.name == "reuse-0-shown-ring-0")
SEEDS = tuple(sorted(DEVELOPMENT_SEEDS))  # the order in which the worlds run live
CUTOFF = 72  # the stress study's, for this variant and both shapes (docs/stress-worlds.md)
OFF, FAKE, NO_ANSWERS, NO_SEARCH = "off", "fakemeko", "no_answers", "no_search"
SHAPES = (OFF, FAKE, NO_ANSWERS, NO_SEARCH)


class NoReuseError(RuntimeError):
    """The world is not what the rule says it is."""


@dataclass(frozen=True)
class World:
    """One world up to wave 3: what a replay gets, and what its decisions are scored on."""

    seed: int
    accounts: list[dict[str, Any]]
    events: list[dict[str, Any]]
    truth: WorldData  # waves 1 and 2, without the customers who are victims only in wave 3


def read_world(seed: int) -> World:
    if seed not in SEEDS:
        raise ValueError("a development world only: a seed from 100 to 119")
    world = up_to_wave_3(generate_stress(seed, VARIANT))
    if any(
        c["wave"] == 2 and any(c["reused_indicators"][k] for k in EXACT_KINDS) for c in world.truth.campaigns
    ):
        raise NoReuseError(f"seed {seed}: a wave-2 campaign reuses an exact identifier of wave 1")
    return world


def up_to_wave_3(world: WorldData) -> World:
    """The world without anything from the first second of wave 3 on."""
    seed, end = world.seed, wave_3_starts(world)
    events = [e for e in world.events if e["ts"] < end]
    truth = shown_world(world, PRE_FREEZE_WAVES)
    pairs = [(e, r) for e, r in zip(truth.events, truth.labels, strict=True) if e["ts"] < end]
    ids = {e["event_id"] for e, _ in pairs}
    if any(set(c["event_ids"]) - ids for c in truth.campaigns):
        raise NoReuseError(f"seed {seed}: a campaign of waves 1 and 2 is not over when wave 3 begins")
    truth = WorldData(
        seed, truth.accounts, [e for e, _ in pairs], [r for _, r in pairs], truth.campaigns,
        truth.manifest, truth.config,
    )  # fmt: skip
    return World(seed, world.accounts, events, truth)


class InProcess:
    """Every agent's gateway without a memory service: what is written stays in a list, and a search
    returns all of it (``answers``) or nothing."""

    def __init__(self, answers: bool) -> None:
        self.answers = answers
        self.signals: list[MemoryHit] = []
        self.patterns: list[MemoryHit] = []

    async def write_signal(self, key: str, text: str, metadata: Mapping[str, Any]) -> str:
        self.signals.append(MemoryHit(key, text, None, metadata, "memory"))
        return key

    async def write_pattern(self, key: str, text: str, metadata: Mapping[str, Any]) -> str:
        self.patterns.append(MemoryHit(key, text, None, metadata, "memory"))
        return key

    async def recall_behavior(self, query: str, limit: int) -> Recall:
        return Recall(tuple(self.signals) if self.answers else ())

    async def recall_pattern_candidates(self, query: str, limit: int) -> Recall:
        return Recall(tuple(self.patterns) if self.answers else ())

    async def log_turn(self, *_: Any, **__: Any) -> None:
        return None


async def replay(world: World, gateways: Mapping[str, Any], run_id: str) -> RunResult:
    """One rules-agent replay in arm C's shape on ``gateways``, or without memory if there are none. The
    detector gets the accounts, the events and the analyst feed. The gateways stay open."""
    memory = SharedMemory(MemoryMode.PATTERNS if gateways else MemoryMode.OFF, gateways)
    feed = feed_from_campaigns(world.truth.campaigns)  # confirmed wave-1 campaigns only
    accounts, events = json.loads(json.dumps([world.accounts, world.events]))
    pipeline = Pipeline(accounts, make_agents("rules"), memory, feed, run_id=run_id, cutoff=CUTOFF)
    return await pipeline.run(events)


async def replay_offline(world: World, shape: str) -> RunResult:
    """One of :data:`SHAPES`, with nothing leaving the machine."""
    run_id = f"noreuse-{world.seed}-{shape}"
    gateways: Mapping[str, Any] = {}
    if shape == FAKE:
        fake = FakeMeko()
        gateways = {
            name: MemoryGateway(fake, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
            for name in AGENT_NAMES
        }
    elif shape != OFF:
        gateways = {"decider": InProcess(answers=shape == NO_SEARCH)}
    try:
        return await replay(world, gateways, run_id)
    finally:
        for gateway in gateways.values():
            if isinstance(gateway, MemoryGateway):
                await gateway.aclose()


# ----- the comparison -----------------------------------------------------------------------------


def compare(world: World, runs: Mapping[str, RunResult]) -> dict[str, Any]:
    """The shapes' runs of one world side by side. ``runs`` has one without memory (``off``)."""
    scored = {name: _scored(world, result) for name, result in runs.items()}
    rows = []
    for campaign in world.truth.campaigns:
        row = {
            "campaign_id": campaign["campaign_id"],
            "wave": campaign["wave"],
            "playbook": campaign["playbook"],
            "crew": campaign["crew"],
        }
        rows.append(row | {name: _outcome(campaign, *scored[name]) for name in runs})
    return {
        "seed": world.seed,
        "campaigns": rows,
        "genuine_customers": scored[OFF][0].cohort,
        "genuine_flagged": {name: run.fp_customers(CUTOFF) for name, (run, _) in scored.items()},
        "updates_of_attack_cases": {
            str(wave): {name: _identifiers(world, wave, runs[name]) for name in runs if name != OFF}
            for wave in sorted(PRE_FREEZE_WAVES)
        },
        "case_updates": {name: len(result.traces) for name, result in runs.items()},
    }  # fmt: skip


def _scored(world: World, result: RunResult) -> tuple[WorldRun, RunResult]:
    return WorldRun(world.seed, world.truth, result.decisions, PRE_FREEZE_WAVES), result


def _outcome(campaign: Mapping[str, Any], run: WorldRun, result: RunResult) -> dict[str, Any] | None:
    """None for a campaign that was not caught before its completion; else its first flag, the memory
    evidence in force there, and where that evidence came from."""
    position = run.first_flag(campaign, CUTOFF)
    if position is None:
        return None
    event_id = campaign["event_ids"][position]
    line = evidence_at(result.traces, result.decisions)[event_id]
    evidence = classify(line)
    return {"event_id": event_id, "evidence": evidence, "brought_by": _brought(line, evidence, result)}


def _brought(line: Mapping[str, Any] | None, evidence: str, result: RunResult) -> list[dict[str, Any]]:
    """The recalled memories that brought the evidence of ``line``: those that code accepted in the first
    update of its case that had this evidence. A case keeps an accepted pattern or a corroboration, so
    that update can be an earlier one."""
    if line is None or evidence not in ("behaviour", "corroboration"):
        return []
    pack = "patterns" if evidence == "behaviour" else "signals"
    for turn, earlier in enumerate(result.traces, 1):
        if earlier["case_id"] != line["case_id"] or classify(earlier) != evidence:
            continue
        accepted = [m for m in earlier["memories_used"] if m["pack"] == pack and m["verified"]]
        return [
            {"memory_id": m["memory_id"], "pattern_id": m.get("pattern_id"), "turn": turn,
             "event_id": earlier["event_id"]}
            for m in accepted
        ]  # fmt: skip
    raise NoReuseError("evidence without an update that brought it")  # pragma: no cover


def _identifiers(world: World, wave: int, result: RunResult) -> dict[str, int]:
    """The updates of the cases that hold an event of a campaign of ``wave``, and how many of them had an
    exact identifier of a confirmed attack in force."""
    attack = {i for c in world.truth.campaigns if c["wave"] == wave for i in c["event_ids"]}
    cases = {d["case_id"] for d in result.decisions if d["event_id"] in attack} - {None}
    lines = [t for t in result.traces if t["case_id"] in cases]
    return {"updates": len(lines), "with_an_exact_identifier": sum(map(_has_identifier, lines))}


def _has_identifier(line: Mapping[str, Any]) -> bool:
    return any(p["how"] == "indicator" for p in line["guard"]["pattern_matches"])


def decided_otherwise(ours: RunResult, theirs: RunResult) -> int:
    """How many events got another score or action."""
    pairs = zip(ours.decisions, theirs.decisions, strict=True)
    return sum((a["score"], a["action"]) != (b["score"], b["action"]) for a, b in pairs)


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The rows of several worlds, added up."""
    shapes = list(rows[0]["genuine_flagged"])
    waves: dict[str, Any] = {}
    for wave in sorted(PRE_FREEZE_WAVES):
        campaigns = [c for row in rows for c in row["campaigns"] if c["wave"] == wave]
        waves[str(wave)] = {"campaigns": len(campaigns)} | {
            name: {
                "caught": sum(c[name] is not None for c in campaigns),
                "only_here": _classes(c[name] for c in campaigns if c[name] and c[OFF] is None),
                "only_without_memory": sum(c[name] is None and c[OFF] is not None for c in campaigns),
            }
            for name in shapes
        }
    returning = [c for row in rows for c in row["campaigns"] if c["wave"] == 2]
    return {
        "worlds": len(rows),
        "waves": waves,
        "wave_2_by_playbook": {
            playbook: {"campaigns": len(same)}
            | {name: sum(c[name] is not None for c in same) for name in shapes}
            for playbook in sorted({c["playbook"] for c in returning})
            if (same := [c for c in returning if c["playbook"] == playbook])
        },
        "genuine_customers": sum(row["genuine_customers"] for row in rows),
        "genuine_flagged": {name: sum(row["genuine_flagged"][name] for row in rows) for name in shapes},
        "updates_of_attack_cases": {
            wave: {
                name: {
                    key: sum(row["updates_of_attack_cases"][wave][name][key] for row in rows)
                    for key in ("updates", "with_an_exact_identifier")
                }
                for name in shapes
                if name != OFF
            }
            for wave in waves
        },
    }


def _classes(outcomes: Any) -> dict[str, int]:
    count = Counter(o if isinstance(o, str) else o["evidence"] for o in outcomes)
    return {name: count[name] for name in CLASSES}


async def study(seeds: Sequence[int] = SEEDS) -> dict[str, Any]:
    """Every shape on every world: the totals that check the claim, and each world's own rows. FakeMeko's
    memory ids name nothing outside a replay, so the rows leave them out."""
    rows = []
    for seed in seeds:
        world = read_world(seed)
        row = compare(world, {shape: await replay_offline(world, shape) for shape in SHAPES})
        for campaign in row["campaigns"]:
            for shape in SHAPES:
                if campaign[shape] is not None:
                    campaign[shape] = campaign[shape]["evidence"]
        rows.append(row)
    return {"variant": VARIANT.record(), "cutoff": CUTOFF, "total": total(rows), "worlds": rows}
