"""A second detector that shares nothing with the first one but Meko's datapacks (``rta second``;
docs/second-detector.md holds the rule, committed before this module and before the first count).

Detector 1 replays a world up to its last analyst confirmation, the **handover**. Detector 2 is a new process
state (:func:`new_detector`): the accounts of day 0, no event, case, pattern or identifier from before. It
replays the events after the handover, in one of the :data:`SECOND` rows, which differ in what it can reach of
what detector 1 learned. :data:`ONE` is one detector that ran all the time. Every row is scored on the events
after the handover only (:func:`compare`).

Development worlds up to wave 3, rules agents and FakeMeko. It is exploratory: no arm, cutoff, text or rule
depends on it, and the opt-in mode it counts (``rta.detect.shared_patterns``) is off in every arm.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from itertools import batched
from multiprocessing import get_context
from typing import TYPE_CHECKING, Any

from rta.detect.agents import make_agents
from rta.detect.features import epoch
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.noreuse import CUTOFF, SEEDS, VARIANT, InProcess, World, read_world, up_to_wave_3
from rta.detect.pipeline import Pipeline, RunResult
from rta.detect.recall_report import CLASSES, classify, evidence_at
from rta.detect.run import AGENT_NAMES
from rta.detect.shared_patterns import attach_shared
from rta.eval.harness import WorldRun
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.world import WorldData
from rta.world.stress import MAIN, generate_stress

if TYPE_CHECKING:
    from rta.detect.decision_record import DecisionRecords

NORMAL, NO_REUSE = "normal", "no_reuse"
KINDS = {NORMAL: MAIN, NO_REUSE: VARIANT}
RETURNING = frozenset({2})  # the wave whose campaigns are counted

ONE = "one_detector"
WITHOUT = "without_meko"  # (a)
REBUILD = "rebuild"  # (b)
TODAY = "no_rebuild"  # (c)
IDENTIFIERS = "rebuild_and_identifiers"  # (d)
PLAIN_LIST = "plain_list"  # (e)
SECOND = (WITHOUT, TODAY, REBUILD, IDENTIFIERS, PLAIN_LIST)
ROWS = (ONE, *SECOND)


def read(kind: str, seed: int) -> World:
    if kind == NO_REUSE:
        return read_world(seed)
    if seed not in SEEDS:
        raise ValueError("a development world only: a seed from 100 to 119")
    return up_to_wave_3(generate_stress(seed, KINDS[kind]))


def handover(world: World) -> int:
    """The time of the world's last analyst confirmation."""
    return max(item.confirmed_at for item in feed_from_campaigns(world.truth.campaigns))


class SharedList(InProcess):
    """A list that both detectors read in place of Meko: no search, everything comes back."""

    agent_id, datapacks = "rta-decider", FAKE_DATAPACKS

    def __init__(self, run_id: str, first: SharedList | None = None) -> None:
        super().__init__(answers=True)
        self.run_id = run_id
        if first is not None:
            self.signals, self.patterns = first.signals, first.patterns


def new_detector(gateways: Mapping[str, Any], key: bytes | None = None) -> SharedMemory:
    """An empty memory in arm C's shape on ``gateways``, or none without them. With ``key`` it signs its
    patterns and takes signed ones from what it recalls."""
    memory = SharedMemory(MemoryMode.PATTERNS if gateways else MemoryMode.OFF, gateways)
    if key is not None:
        attach_shared(memory, key)
    return memory


async def replay(
    world: World,
    memory: SharedMemory,
    run_id: str,
    events: Sequence[Mapping[str, Any]],
    feed: list[FeedItem],
    records: DecisionRecords | None = None,
) -> RunResult:
    """One detector with rules agents on some of the world's events. The gateways stay open. ``records``: the
    opt-in complete decision turns, for the live run only (``rta.detect.second_live``)."""
    accounts, events = json.loads(json.dumps([world.accounts, events]))
    pipeline = Pipeline(accounts, make_agents("rules"), memory, feed, run_id=run_id, cutoff=CUTOFF,
                        records=records)  # fmt: skip
    return await pipeline.run(events)


async def replay_first(
    world: World, memory: SharedMemory, run_id: str, records: DecisionRecords | None = None
) -> RunResult:
    """Detector 1: every event up to the handover, and every confirmation."""
    events = [e for e in world.events if epoch(e["ts"]) <= handover(world)]
    return await replay(world, memory, run_id, events, feed_from_campaigns(world.truth.campaigns), records)


async def replay_second(
    world: World, memory: SharedMemory, run_id: str, records: DecisionRecords | None = None
) -> RunResult:
    """Detector 2: every event after the handover. No confirmation is left for it."""
    return await replay(world, memory, run_id, after(world, world.events), [], records)


def after(world: World, events: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [e for e in events if epoch(e["ts"]) > handover(world)]


def hand_over_identifiers(first: SharedMemory, second: SharedMemory, run_id: str) -> None:
    """Row (d): the exact identifiers of detector 1's confirmed attacks reach detector 2 outside Meko, under
    the names that the rebuilt patterns have there."""
    second._indicators.update({pair: f"{run_id}/{name}" for pair, name in first._indicators.items()})


async def replay_offline(world: World, row: str) -> RunResult:
    """One of :data:`ROWS` on FakeMeko, with nothing leaving the machine."""
    store = FakeMeko()  # its own for each row; the two detectors share it and nothing else
    opened: list[MemoryGateway] = []

    def gateways(run_id: str, before: SharedMemory | None = None) -> dict[str, Any]:
        if row == PLAIN_LIST:
            return {"decider": SharedList(run_id, before.gateways["decider"] if before else None)}  # type: ignore[arg-type]
        found = {
            name: MemoryGateway(store, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
            for name in AGENT_NAMES
        }
        opened.extend(found.values())
        return found

    # Nothing depends on the key's value, so none is written down here.
    key = secrets.token_bytes(32) if row in (REBUILD, IDENTIFIERS, PLAIN_LIST) else None
    try:
        if row == ONE:
            feed = feed_from_campaigns(world.truth.campaigns)
            return await replay(world, new_detector(gateways(ONE)), ONE, world.events, feed)
        if row == WITHOUT:
            return await replay_second(world, new_detector({}), "detector-2")
        first = new_detector(gateways("detector-1"), key)
        await replay_first(world, first, "detector-1")
        second = new_detector(gateways("detector-2", first), key)
        if row == IDENTIFIERS:
            hand_over_identifiers(first, second, "detector-1")
        return await replay_second(world, second, "detector-2")
    finally:
        for gateway in opened:
            await gateway.aclose()


# ----- the comparison -----------------------------------------------------------------------------


def compare(world: World, runs: Mapping[str, RunResult]) -> dict[str, Any]:
    """The rows' runs of one world side by side, on the events after the handover."""
    truth, start = world.truth, handover(world)
    kept = [(e, label) for e, label in zip(truth.events, truth.labels, strict=True) if epoch(e["ts"]) > start]
    later = WorldData(
        truth.seed, truth.accounts, [e for e, _ in kept], [label for _, label in kept], truth.campaigns,
        truth.manifest, truth.config,
    )  # fmt: skip
    # The victims of wave 1 are in the campaigns, so they are not counted as genuine customers.
    scored = {name: WorldRun(world.seed, later, result.decisions, RETURNING) for name, result in runs.items()}
    evidence = {name: evidence_at(result.traces, result.decisions) for name, result in runs.items()}
    campaigns = []
    for campaign in truth.campaigns:
        if campaign["wave"] not in RETURNING:
            continue
        row = {"campaign_id": campaign["campaign_id"], "playbook": campaign["playbook"]}
        for name, run in scored.items():
            position = run.first_flag(campaign, CUTOFF)
            first = None if position is None else campaign["event_ids"][position]
            row[name] = None if first is None else classify(evidence[name][first])
        campaigns.append(row)
    return {
        "seed": world.seed,
        "campaigns": campaigns,
        "genuine_customers": next(iter(scored.values())).cohort,
        "genuine_flagged": {name: run.fp_customers(CUTOFF) for name, run in scored.items()},
    }


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The rows of several worlds of one kind, added up."""
    names = list(rows[0]["genuine_flagged"])
    campaigns = [c for row in rows for c in row["campaigns"]]
    more = Counter(_sign(_caught(row, REBUILD) - _caught(row, TODAY)) for row in rows)
    gained = [c for c in campaigns if c[REBUILD] and not c[TODAY]]
    return {
        "worlds": len(rows),
        "campaigns": len(campaigns),
        "caught": {name: sum(c[name] is not None for c in campaigns) for name in names},
        "evidence": {
            name: {kind: sum(c[name] == kind for c in campaigns) for kind in CLASSES} for name in names
        },
        "genuine_customers": sum(row["genuine_customers"] for row in rows),
        "genuine_flagged": {name: sum(row["genuine_flagged"][name] for row in rows) for name in names},
        "by_playbook": {
            playbook: {"campaigns": len(same)}
            | {name: sum(c[name] is not None for c in same) for name in names}
            for playbook in sorted({c["playbook"] for c in campaigns})
            if (same := [c for c in campaigns if c["playbook"] == playbook])
        },
        # What the rule asks of the rebuild, against the same detector without it.
        "rebuild_against_no_rebuild": {
            "worlds_with_more": more[1],
            "worlds_with_as_many": more[0],
            "worlds_with_fewer": more[-1],
            "caught_only_with_it": len(gained),
            "caught_only_without_it": sum(1 for c in campaigns if c[TODAY] and not c[REBUILD]),
            "caught_only_with_it_by_playbook": dict(sorted(Counter(c["playbook"] for c in gained).items())),
        },
    }


def _caught(row: Mapping[str, Any], name: str) -> int:
    return sum(c[name] is not None for c in row["campaigns"])


def _sign(number: int) -> int:
    return (number > 0) - (number < 0)


def count(world_of: tuple[str, int]) -> dict[str, Any]:
    """Every row on one world, given as its kind and seed."""
    world = read(*world_of)
    return compare(world, {row: asyncio.run(replay_offline(world, row)) for row in ROWS})


def study(seeds: Sequence[int] = SEEDS, processes: int = 1) -> dict[str, Any]:
    """Every row on every world of both kinds: the totals and each world's own counts. The worlds do not
    depend on each other, so several ``processes`` can share them."""
    worlds = [(kind, seed) for kind in KINDS for seed in seeds]
    if processes == 1:
        rows = [count(world) for world in worlds]
    else:
        with ProcessPoolExecutor(processes, get_context("spawn")) as pool:
            rows = list(pool.map(count, worlds))
    kinds = {
        kind: {"variant": variant.record(), "total": total(mine), "worlds": list(mine)}
        for (kind, variant), mine in zip(KINDS.items(), batched(rows, len(seeds), strict=True), strict=True)
    }
    return {"cutoff": CUTOFF, "kinds": kinds, "example": example()}


def example() -> dict[str, Any]:
    """The first returning campaign of world 100 (no reuse) that detector 2 catches with the rebuild and not
    without: the first flagged update of its case that accepted a pattern, and that event's other scores."""
    world = read(NO_REUSE, SEEDS[0])
    runs = {row: asyncio.run(replay_offline(world, row)) for row in (WITHOUT, TODAY, REBUILD)}
    caught = {c["campaign_id"]: c for c in compare(world, runs)["campaigns"]}
    for campaign in world.truth.campaigns:
        row = caught.get(campaign["campaign_id"])
        if row is None or row[REBUILD] is None or row[TODAY] is not None:
            continue
        ids = campaign["event_ids"]
        done = campaign["completion"]["event_id"]
        before = set(ids[: ids.index(done)])
        for line in runs[REBUILD].traces:
            used = [m for m in line["memories_used"] if m["pack"] == "patterns" and m["verified"]]
            if line["event_id"] in before and line["score"] >= CUTOFF and used:
                at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
                return {
                    "seed": world.seed,
                    "campaign_id": campaign["campaign_id"],
                    "playbook": campaign["playbook"],
                    "event_id": line["event_id"],
                    "patterns": [
                        {"pattern_id": m["pattern_id"], "confirmed_by": m["confirmed_by"]} for m in used
                    ],
                    "action": line["action"],
                    "scores": {
                        row: next(d["score"] for d in run.decisions if d["event_id"] == line["event_id"])
                        for row, run in runs.items()
                    },
                    "minutes_before_the_harm": (at[done] - at[line["event_id"]]) // 60,
                }
    raise RuntimeError("no such campaign")  # pragma: no cover
