"""A pattern library larger than the search limit: how often the top 3 still holds a pattern that code
accepts (``rta library``; docs/pattern-library.md holds the rule, committed before the first count).

Every world of the study confirms three patterns and every pattern search asks for three, so there the
search never has to choose. This module puts the patterns of the 20 development worlds into one patterns
datapack and asks it, with their own query and limit, for the case updates that accepted a pattern in
their own world's replay. It is exploratory: no arm, limit, text or rule depends on it.

What it reads, and from where:

- **the patterns** are read back from the FakeMeko of a normal replay (:func:`read_world`): the text and
  the metadata are the ones the pipeline wrote. The stored steps are what code verifies with, because a
  match only compares delays from the first step;
- **the updates** and their verdicts come from the same replay's trace. Their queries and steps are
  computed again from the events (``rta.detect.features``), since a trace does not hold them, and both are
  checked against what the replay asked and accepted (:class:`LibraryError` if they differ);
- **the ground truth** (campaign, crew, playbook) is only used after a search, for the counts that the page
  calls stricter, to split attack cases from genuine customers', and to leave out the library's own cases.

Nothing from the first day of wave 3 on is counted or shown: that wave is held out on development worlds.
The replay itself goes through the whole month, and so does the check of its queries and verdicts.

``rta.detect.library_live`` asks the same questions on live Meko.
"""

from __future__ import annotations

import json
import math
import random
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from rta.config import Settings
from rta.detect.behaviour import Step, match, steps, verified
from rta.detect.features import Features, behaviour, epoch
from rta.detect.feed import feed_from_campaigns
from rta.detect.memory import RECALL_LIMIT
from rta.detect.run import AGENT_NAMES, DEVELOPMENT_SEEDS, replay_world
from rta.detect.score import PRE_FREEZE_WAVES
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS

SEEDS = tuple(sorted(DEVELOPMENT_SEEDS))
SIZES = (3, 6, 15, 30, 60)
AGENT = "rta-library"
PER_WORLD = 3  # the patterns the analyst confirms in every world


# The measures that can change with the order of writing, since equal scores come back newest first.
ORDERED = ("hit_at_3", "rank", "own_crew", "right_playbook")


class LibraryError(RuntimeError):
    """What was computed again from the events is not what the replay asked or accepted."""


@dataclass(frozen=True)
class LibraryPattern:
    pattern_id: str  # "seed-100:pattern-1"
    seed: int
    text: str  # as the pipeline wrote it
    metadata: Mapping[str, Any]  # as well, but for the pattern id
    steps: tuple[Step, ...]  # from the metadata: times are delays from the first step
    campaign: str  # the confirmed campaign's id: ground truth, as the next two, never seen by a search
    crew: str
    playbook: str


@dataclass(frozen=True)
class Update:
    """One case update that searched the patterns before wave 3."""

    seed: int
    case_id: str
    event_id: str
    query: str
    steps: tuple[Step, ...]
    accepted_in_replay: frozenset[str]  # library ids of the patterns its own search brought back accepted
    attack: bool  # ground truth: its case holds an event of an attack
    crew: str | None  # ground truth: of that attack's campaign
    playbook: str | None

    @property
    def case(self) -> tuple[int, str]:
        return self.seed, self.case_id


@dataclass(frozen=True)
class WorldLibrary:
    seed: int
    patterns: tuple[LibraryPattern, ...]
    updates: tuple[Update, ...]  # every one that searched, without those of the library's own cases
    left_out: int  # updates that accepted a pattern, of cases that hold an event of a library campaign


async def read_world(seed: int) -> WorldLibrary:
    """One development world's patterns and case updates, from a normal rules-agent replay."""
    if seed not in SEEDS:
        raise ValueError("the library is made of development worlds only (seeds 100-119)")
    fake = FakeMeko()
    gateways = {
        name: MemoryGateway(fake, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=f"library-{seed}")
        for name in AGENT_NAMES
    }
    world, result = await replay_world(seed, settings=Settings(), gateways=gateways)
    patterns = _patterns(seed, fake, world)
    end = wave_3_starts(world)
    traces = {t["event_id"]: t for t in result.traces}
    asked = iter([args["query"] for tool, args in fake.calls if tool == "context_search"])
    features = Features(json.loads(json.dumps(world.accounts)))
    held: dict[str, set[str]] = {}  # the events of each case, before wave 3
    for decision in result.decisions:
        if decision["case_id"] and decision["ts"] < end:
            held.setdefault(decision["case_id"], set()).add(decision["event_id"])
    found: list[tuple[str, str, str, tuple[Step, ...], frozenset[str]]] = []
    for event in sorted(world.events, key=lambda e: (e["ts"], e["event_id"])):
        features.observe(event)
        trace = traces.get(event["event_id"])
        if trace is None:
            continue
        window = features.window(event["account_id"], epoch(event["ts"]))
        names, case_steps = {s.name for s in window}, steps(window)
        if not names:
            continue  # an exact identifier alone: the update searched nothing
        query = behaviour(names)
        if query != next(asked, None):
            raise LibraryError(f"seed {seed}, {event['event_id']}: not the query the replay asked")
        accepted = _accepted_in_replay(seed, trace, patterns, case_steps)
        if event["ts"] < end:
            # The signals that opened the case can be older than its first decision.
            held[trace["case_id"]].update(s.event_id for s in window)
            found.append((trace["case_id"], event["event_id"], query, case_steps, accepted))
    if next(asked, None) is not None:
        raise LibraryError(f"seed {seed}: the replay asked more than the updates explain")
    campaigns = _campaigns(world, held)
    updates, left_out = [], 0
    for case_id, event_id, query, case_steps, accepted in found:
        campaign = campaigns[case_id]
        if campaign is not None and campaign["campaign_id"] in {p.campaign for p in patterns}:
            left_out += bool(accepted)
            continue
        truth = (True, campaign["crew"], campaign["playbook"]) if campaign else (False, None, None)
        updates.append(Update(seed, case_id, event_id, query, case_steps, accepted, *truth))
    return WorldLibrary(seed, patterns, tuple(updates), left_out)


def _campaigns(world: Any, held: Mapping[str, set[str]]) -> dict[str, dict[str, Any] | None]:
    """The campaign that each case holds an event of, or None for a genuine customer's case. The failed
    sign-ins of a stuffing run belong to its campaign too, on other customers' accounts."""
    campaign_of = {r["event_id"]: r["campaign_id"].removesuffix("-stuffing") for r in world.labels
                   if r["is_attack"]}  # fmt: skip
    campaigns = {c["campaign_id"]: c for c in world.campaigns}
    found: dict[str, dict[str, Any] | None] = {}
    for case_id, events in held.items():
        ids = {campaign_of[i] for i in events if i in campaign_of}
        if len(ids) > 1:
            raise LibraryError(f"{case_id} holds events of {len(ids)} campaigns")
        found[case_id] = campaigns[ids.pop()] if ids else None
    return found


def wave_3_starts(world: Any) -> str:
    """The first second of the held-out wave, as the events write their times."""
    day = min(w.days[0] for w in world.config.attacks.waves if w.wave not in PRE_FREEZE_WAVES)
    return f"{world.config.world.start + timedelta(days=day):%Y-%m-%dT%H:%M:%SZ}"


def _patterns(seed: int, fake: FakeMeko, world: Any) -> tuple[LibraryPattern, ...]:
    """The patterns the replay stored, in the order it learned them."""
    stored = list(fake.memories.get(str(FAKE_DATAPACKS.patterns), {}).values())
    feed = feed_from_campaigns(world.campaigns)
    campaigns = {tuple(c["event_ids"]): c for c in world.campaigns}
    if not len(stored) == len(feed) == PER_WORLD:
        raise LibraryError(f"seed {seed} does not store {PER_WORLD} patterns")
    found = []
    for memory, item in zip(stored, feed, strict=True):
        campaign = campaigns[item.event_ids]
        library_id = f"seed-{seed}:{memory.metadata['pattern_id']}"
        stored_steps = tuple(
            Step(channel, frozenset(names), delay, f"{library_id}:{n}")
            for n, (channel, names, delay) in enumerate(memory.metadata["steps"])
        )
        # The gateway writes a key of its own into each memory's metadata, and does so again here.
        metadata = {k: v for k, v in memory.metadata.items() if k != "rta_key"} | {"pattern_id": library_id}
        found.append(
            LibraryPattern(
                library_id, seed, memory.text, metadata, stored_steps,
                campaign["campaign_id"], campaign["crew"], campaign["playbook"],
            )
        )  # fmt: skip
    return tuple(found)


def _accepted_in_replay(
    seed: int, trace: Mapping[str, Any], patterns: Sequence[LibraryPattern], case_steps: tuple[Step, ...]
) -> frozenset[str]:
    """The patterns this update's own search brought back and code accepted, after checking that the
    stored steps give the replay's verdict on every pattern that came back."""
    known = {p.pattern_id: p for p in patterns}
    accepted = set()
    for memory in trace["memories_used"]:
        if memory["pack"] != "patterns":
            continue
        pattern = known[f"seed-{seed}:{memory['pattern_id']}"]
        if accepts(pattern, case_steps) is not memory["verified"]:
            raise LibraryError(f"seed {seed}, {trace['event_id']}: not the verdict of the replay")
        if memory["verified"]:
            accepted.add(pattern.pattern_id)
    return frozenset(accepted)


def accepts(pattern: LibraryPattern, case_steps: Sequence[Step]) -> bool:
    """The pipeline's own check of a recalled pattern (``SharedMemory.recall``)."""
    return verified(match(pattern.steps, case_steps))


# ----- the search ---------------------------------------------------------------------------------


def members(seed: int, size: int, seeds: Sequence[int] = SEEDS) -> tuple[int, ...]:
    """The worlds of the library that an update of ``seed`` asks: its own and the next ones, in the order
    their patterns are written (by seed)."""
    count = size // PER_WORLD
    if size % PER_WORLD or not 1 <= count <= len(seeds):
        raise ValueError(f"a library holds {PER_WORLD} patterns of each of 1 to {len(seeds)} worlds")
    start = seeds.index(seed)
    return tuple(sorted(seeds[(start + n) % len(seeds)] for n in range(count)))


async def write_library(gateway: Any, patterns: Iterable[LibraryPattern]) -> int:
    """Store the patterns in ``gateway``'s patterns datapack in this order; how many Meko took."""
    stored = 0
    for p in patterns:
        stored += await gateway.write_pattern(p.pattern_id, p.text, p.metadata) is not None
    return stored


class FakeSearch:
    """A library on a FakeMeko of its own. The answer depends on the query's text only, so each text is
    asked once per limit."""

    def __init__(self, gateway: MemoryGateway) -> None:
        self.gateway = gateway
        self._answers: dict[tuple[str, int], tuple[str, ...]] = {}

    @classmethod
    async def of(cls, patterns: Iterable[LibraryPattern]) -> FakeSearch:
        search = cls(MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id=AGENT, run_id="library"))
        await write_library(search.gateway, patterns)
        return search

    async def ask(self, query: str, limit: int = RECALL_LIMIT) -> tuple[str, ...]:
        if (query, limit) not in self._answers:
            recall = await self.gateway.recall_pattern_candidates(query, limit)
            self._answers[query, limit] = tuple(str(h.metadata["pattern_id"]) for h in recall.hits)
        return self._answers[query, limit]


def random_pick(accepted: int, size: int, limit: int = RECALL_LIMIT) -> float:
    """The chance that ``limit`` patterns drawn at random from ``size`` hold one of ``accepted``."""
    return 1 - math.comb(size - accepted, limit) / math.comb(size, limit)


# ----- the counts ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Asked:
    """One update's search of one library."""

    update: Update
    top: tuple[str, ...]  # the first RECALL_LIMIT pattern ids, in the search's order
    accepted: frozenset[str]  # every pattern of the library that code accepts for it
    ranking: tuple[str, ...] = ()  # the whole library in the search's order, where it was asked for

    @property
    def rank(self) -> int | None:
        """Where the first accepted pattern stands in the top 3."""
        return next((n for n, p in enumerate(self.top, 1) if p in self.accepted), None)


def measure(asked: Sequence[Asked], library: Mapping[str, LibraryPattern], size: int) -> dict[str, Any]:
    """The counts of the page's rule for the updates that accepted a pattern in their replay. ``size`` is
    how many patterns each of them was asked of; ``library`` may hold more (every world's)."""
    best: dict[tuple[int, str], int | None] = {}  # each case's best rank
    missed: dict[tuple[int, str], float] = {}  # and how likely a random pick finds nothing for it
    picked = 0.0
    for a in asked:
        ranks = [r for r in (best.get(a.update.case), a.rank) if r is not None]
        best[a.update.case] = min(ranks, default=None)
        chance = random_pick(len(a.accepted), size)
        picked += chance
        missed[a.update.case] = missed.get(a.update.case, 1.0) * (1 - chance)
    lost = [a for a in asked if a.rank is None]
    beyond = [next(n for n, p in enumerate(a.ranking, 1) if p in a.accepted) for a in lost if a.ranking]

    def of_own_crew(a: Asked) -> set[str]:
        return {p for p in a.update.accepted_in_replay if library[p].crew == a.update.crew}

    def same_playbook(a: Asked) -> bool:
        return a.rank is not None and library[a.top[a.rank - 1]].playbook == a.update.playbook

    attacks = [a for a in asked if a.update.attack]
    return {
        "hit_at_3": _both(asked, lambda a: a.rank is not None),
        "rank": {"updates": _ranks(a.rank for a in asked), "cases": _ranks(best.values())},
        # The ranks are None where the whole list was not asked for, as on live Meko.
        "missed": {
            "updates": len(lost),
            "ranks_in_the_whole_list": sorted(beyond) if len(beyond) == len(lost) else None,
        },
        "random_pick": {"updates": round(picked, 1), "cases": round(sum(1 - m for m in missed.values()), 1)},
        "accepted_patterns_mean": round(sum(len(a.accepted) for a in asked) / len(asked), 1),
        "own_crew": _both([a for a in attacks if of_own_crew(a)], lambda a: bool(of_own_crew(a) & {*a.top})),
        "right_playbook": _both([a for a in attacks if a.rank is not None], same_playbook),
    }


def _both(asked: Sequence[Asked], found: Callable[[Asked], bool]) -> dict[str, dict[str, int]]:
    """How many updates are ``found``, and how many cases: one of a case's updates is enough."""
    hits = [a for a in asked if found(a)]
    return {
        "updates": {"found": len(hits), "of": len(asked)},
        "cases": {"found": len({a.update.case for a in hits}), "of": len({a.update.case for a in asked})},
    }


def _ranks(ranks: Iterable[int | None]) -> dict[str, int]:
    count = Counter(ranks)
    return {str(n): count[n] for n in range(1, RECALL_LIMIT + 1)}


def everyone(asked: Sequence[Asked]) -> dict[str, dict[str, int]]:
    """How many cases get an accepted pattern from the top 3, and from checking the whole library: the
    attacks' cases and the genuine customers'."""
    counts: dict[str, dict[str, int]] = {}
    for name, attack in (("attack", True), ("genuine", False)):
        own = [a for a in asked if a.update.attack is attack]
        counts[name] = {
            "cases": len({a.update.case for a in own}),
            "search": len({a.update.case for a in own if a.rank is not None}),
            "check_all": len({a.update.case for a in own if a.accepted}),
        }
    return counts


async def study(
    worlds: Sequence[WorldLibrary],
    sizes: Sequence[int] = SIZES,
    *,
    progress: Callable[[str], None] = lambda _: None,
) -> dict[str, Any]:
    """Every count of the page, for libraries of ``sizes`` patterns of ``worlds``."""
    seeds = tuple(w.seed for w in worlds)
    library = {p.pattern_id: p for w in worlds for p in w.patterns}
    by_size: dict[str, Any] = {}
    for size in sizes:
        rows: list[Asked] = []
        turned_rows: list[Asked] = []
        searches: dict[tuple[int, ...], tuple[FakeSearch, FakeSearch]] = {}
        for world in worlds:
            inside = members(world.seed, size, seeds)
            patterns = [p for w in worlds if w.seed in inside for p in w.patterns]
            if inside not in searches:
                searches[inside] = await FakeSearch.of(patterns), await FakeSearch.of(reversed(patterns))
            search, turned = searches[inside]
            for update in world.updates:
                accepted = frozenset(p.pattern_id for p in patterns if accepts(p, update.steps))
                top, ranking = await search.ask(update.query), await search.ask(update.query, size)
                rows.append(Asked(update, top, accepted, ranking))
                if update.accepted_in_replay:
                    turned_rows.append(Asked(update, await turned.ask(update.query), accepted))
        asked = [a for a in rows if a.update.accepted_in_replay]
        opposite = measure(turned_rows, library, size)
        by_size[str(size)] = {
            **measure(asked, library, size),
            "opposite_order": {name: opposite[name] for name in ORDERED},
            "everyone": everyone(rows),
        }
        progress(f"{size} patterns: {by_size[str(size)]['hit_at_3']['updates']['found']} of {len(asked)}")
    updates = [u for w in worlds for u in w.updates]
    accepting = [u for u in updates if u.accepted_in_replay]
    return {
        "seeds": list(seeds),
        "limit": RECALL_LIMIT,
        "patterns": len(library),
        "different_texts": len({p.text for p in library.values()}),
        "updates_that_searched": len(updates),
        "updates_asked": len(accepting),
        "attack_updates_asked": sum(u.attack for u in accepting),
        "different_queries_asked": len({u.query for u in accepting}),
        "left_out_own_case": sum(w.left_out for w in worlds),
        "worlds": {
            str(w.seed): {
                "searched": len(w.updates),
                "asked": sum(bool(u.accepted_in_replay) for u in w.updates),
                "left_out": w.left_out,
            }
            for w in worlds
        },
        "sizes": by_size,
        "shuffled_orders": await shuffled(worlds),
    }


async def shuffled(worlds: Sequence[WorldLibrary], orders: int = 30) -> dict[str, Any]:
    """The whole library written in random orders: the least and the most that each count gets. Not in the
    rule. It was added after the count, because two orders of writing do not show how far a count moves."""
    library = {p.pattern_id: p for w in worlds for p in w.patterns}
    updates = [u for w in worlds for u in w.updates if u.accepted_in_replay]
    accepted = [frozenset(i for i, p in library.items() if accepts(p, u.steps)) for u in updates]
    rng, counts = random.Random(1), []  # noqa: S311 - an order, no secret
    for _ in range(orders):
        patterns = list(library.values())
        rng.shuffle(patterns)
        search = await FakeSearch.of(patterns)
        rows = [Asked(u, await search.ask(u.query), ok) for u, ok in zip(updates, accepted, strict=True)]
        counts.append(measure(rows, library, len(library)))

    def span(values: Iterable[int]) -> list[int]:
        ordered = sorted(values)
        return [ordered[0], ordered[-1]]

    return {
        "orders": orders,
        "patterns": len(library),
        "hit_at_3": span(c["hit_at_3"]["updates"]["found"] for c in counts),
        "hit_at_3_cases": span(c["hit_at_3"]["cases"]["found"] for c in counts),
        "rank_1": span(c["rank"]["updates"]["1"] for c in counts),
        "own_crew": span(c["own_crew"]["updates"]["found"] for c in counts),
    }


def seconds_per_check(worlds: Sequence[WorldLibrary]) -> float:
    """How long this machine takes to check one pattern against one asked update's case."""
    patterns = [p for w in worlds for p in w.patterns]
    updates = [u for w in worlds for u in w.updates if u.accepted_in_replay]
    began = time.perf_counter()
    for update in updates:
        for pattern in patterns:
            accepts(pattern, update.steps)
    return (time.perf_counter() - began) / (len(updates) * len(patterns))
