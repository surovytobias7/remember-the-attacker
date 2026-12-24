"""What the live search order costs the detector, and the way around it, counted on FakeMeko (``rta
liveranking``; docs/live-ranking.md holds the rule, committed before this module and the first count).

One detector that ran all the time, and the second detector that takes the signed patterns from Meko
(``rta.detect.second``, whose worlds, handover, cutoff and scoring these are), each with four searches:

- ``as_now``: FakeMeko as in the study;
- ``measured``: a memory with every word of the question gets the score that live Meko gave it
  (``rta.memory.fake_ranking``);
- ``measured_and_extra_word``: the same, and the detector adds one word to each question
  (``rta.detect.extra_word``);
- ``published``: ``measured`` with words and numbers as in mem0's public code, as a check.

:class:`Watched` is FakeMeko with a note of each search: which of the stored memories held every word of the
question, and which came back. It changes no answer.

Development worlds up to wave 3 and rules agents. It is exploratory: no arm, cutoff, text or rule depends on
it, and both opt-in parts are off everywhere else.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from itertools import batched
from multiprocessing import get_context
from typing import Any

from rta.detect.behaviour import CORROBORATION_LIMIT
from rta.detect.extra_word import WORD, attach_extra_word
from rta.detect.feed import feed_from_campaigns
from rta.detect.noreuse import CUTOFF, SEEDS, World
from rta.detect.pipeline import RunResult
from rta.detect.recall_report import CLASSES
from rta.detect.run import AGENT_NAMES
from rta.detect.second import (
    KINDS,
    after,
    compare,
    new_detector,
    read,
    replay,
    replay_first,
    replay_second,
)
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.fake import _vector
from rta.memory.fake_ranking import Ranking, measured, published, published_words

AS_NOW, MEASURED, EXTRA, PUBLISHED = "as_now", "measured", "measured_and_extra_word", "published"
SEARCHES: dict[str, Ranking | None] = {
    AS_NOW: None, MEASURED: measured, EXTRA: measured, PUBLISHED: published,
}  # fmt: skip
ONE, SECOND = "one_detector", "second_detector"
DETECTORS = (ONE, SECOND)
SIGNALS, PATTERNS = "signals", "patterns"
PACKS = {str(FAKE_DATAPACKS.signals): SIGNALS, str(FAKE_DATAPACKS.patterns): PATTERNS}
PROBED = range(12, 15)  # how many words that count the live probe's questions had
SHOWS_AT_MOST, BRINGS_BACK_AT_LEAST = 0.10, 0.90  # the rule's


@dataclass(frozen=True)
class Search:
    """One search of a case update, and the stored memories that held every word of its question."""

    pack: str
    question: str  # as the detector meant it
    limit: int
    length: int  # the question's words that count, as mem0 counts them
    full: Mapping[str, Any]  # memory id -> the number of the case it was written for (a pattern has none)
    returned: frozenset[str]


@dataclass
class Watched(FakeMeko):
    asked: dict[str, tuple[str, list[Search]]] = field(default_factory=dict)  # event id -> case, searches
    _open: list[Search] = field(default_factory=list)  # searches of the update whose turn is still to come

    def _ranked(self, args: Mapping[str, Any], floor: float) -> list[dict[str, Any]]:
        rows = super()._ranked(args, floor)
        question = args["query"].removesuffix(f"; {WORD}")
        meant = _vector(question)
        full = {
            m.id: m.metadata.get("case_id")
            for m in self.memories.get(args["datapack_id"], {}).values()
            if meant.keys() <= m.vector.keys()
        }
        length = published_words(meant).total()
        ids = frozenset(row["id"] for row in rows)
        self._open.append(Search(PACKS[args["datapack_id"]], question, args["limit"], length, full, ids))
        return rows

    def _conversation_add_message(self, args: dict[str, Any]) -> dict[str, Any]:
        turn = json.loads(args["input"])  # every case update logs one turn, after its searches
        self.asked[turn["event_id"]] = (turn["case_id"], self._open)
        self._open = []
        return super()._conversation_add_message(args)


async def replay_with(world: World, detector: str, search: str) -> tuple[RunResult, Watched]:
    """One detector on one world with one of :data:`SEARCHES`, with nothing leaving the machine."""
    store = Watched(every_word=SEARCHES[search])
    opened: list[MemoryGateway] = []

    def memory(run_id: str, key: bytes | None = None) -> Any:
        gateways = {
            name: MemoryGateway(store, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
            for name in AGENT_NAMES
        }
        opened.extend(gateways.values())
        made = new_detector(gateways, key)
        if search == EXTRA:
            attach_extra_word(made)
        return made

    try:
        if detector == ONE:
            feed = feed_from_campaigns(world.truth.campaigns)
            return await replay(world, memory(ONE), ONE, world.events, feed), store
        key = secrets.token_bytes(32)  # nothing depends on its value
        await replay_first(world, memory("detector-1", key), "detector-1")
        return await replay_second(world, memory("detector-2", key), "detector-2"), store
    finally:
        for gateway in opened:
            await gateway.aclose()


# ----- the count ----------------------------------------------------------------------------------


def came_back(store: Watched, events: set[str]) -> dict[str, dict[str, int]]:
    """Count 1 of the rule, for the updates of ``events``: the searches; those for which a memory of another
    case held every word; and those of them whose answer had at least one. Not in the rule: those of them with
    a question as long as the live probe's."""
    count = {
        pack: Counter(searches=0, one_stored=0, came_back=0, as_long_as_the_probe=0)
        for pack in (SIGNALS, PATTERNS)
    }
    for event_id, (case_id, searches) in store.asked.items():
        if event_id not in events:
            continue
        for search in searches:
            others = {memory for memory, case in search.full.items() if case != case_id}
            count[search.pack].update(
                searches=1, one_stored=bool(others), came_back=bool(others & search.returned),
                as_long_as_the_probe=bool(others) and search.length in PROBED,
            )  # fmt: skip
    return {pack: dict(found) for pack, found in count.items()}


def long_cases(store: Watched, result: RunResult, events: set[str]) -> dict[str, int]:
    """Added after the count, to say why nothing changes: the questions of count 1 whose case had enough steps
    for code to accept a signal at all (then a search asks for ten signals and not for three), how many of
    them got a signal with every word back, and how many got any signal that code accepted."""
    count = Counter(questions=0, came_back=0, accepted=0)
    accepted = {
        line["event_id"] for line in result.traces
        if any(m["pack"] == SIGNALS and m["verified"] for m in line["memories_used"])
    }  # fmt: skip
    for event_id, (case_id, searches) in store.asked.items():
        for search in searches:
            others = {memory for memory, case in search.full.items() if case != case_id}
            if (
                event_id in events
                and others
                and (search.pack, search.limit) == (SIGNALS, CORROBORATION_LIMIT)
            ):
                count.update(
                    questions=1, came_back=bool(others & search.returned), accepted=event_id in accepted
                )
    return dict(count)


def questions_that_got_one(store: Watched, events: set[str]) -> dict[str, int]:
    """The signal searches whose answer held a signal of another case with every word, by their question.
    Added after the first count, to say which ones the lower score leaves in the answer."""
    found = Counter(
        search.question
        for event_id, (case_id, searches) in store.asked.items()
        for search in searches
        if event_id in events and search.pack == SIGNALS
        and any(case != case_id and memory in search.returned for memory, case in search.full.items())
    )  # fmt: skip
    return dict(sorted(found.items()))


def measure(world: World, detector: str) -> dict[str, Any]:
    """Every search of one detector on one world."""
    events = {e["event_id"] for e in after(world, world.events)}
    runs, stores = {}, {}
    for search in SEARCHES:
        runs[search], stores[search] = asyncio.run(replay_with(world, detector, search))
    actions = {
        search: {d["event_id"]: d["action"] for d in run.decisions if d["event_id"] in events}
        for search, run in runs.items()
    }
    held = sum(WORD in m.vector for pack in stores[EXTRA].memories.values() for m in pack.values())
    if held:  # pragma: no cover - the word is in none of our texts
        raise RuntimeError("a stored memory holds the extra word")
    compared = compare(world, runs)
    return {
        "campaigns": compared["campaigns"],
        "genuine_customers": compared["genuine_customers"],
        "genuine_flagged": compared["genuine_flagged"],
        "events": len(events),
        "every_word": {search: came_back(store, events) for search, store in stores.items()},
        "long_cases": {search: long_cases(stores[search], run, events) for search, run in runs.items()},
        "came_back_for": questions_that_got_one(stores[MEASURED], events),
        "updates_with_an_accepted_signal": {
            search: sum(
                line["event_id"] in events
                and any(m["pack"] == SIGNALS and m["verified"] for m in line["memories_used"])
                for line in run.traces
            )
            for search, run in runs.items()
        },
        "other_actions": {
            search: sum(actions[AS_NOW][event] != action for event, action in found.items())
            for search, found in actions.items()
        },
    }


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One detector's rows of several worlds of one kind, added up."""
    campaigns = [c for row in rows for c in row["campaigns"]]

    def only(there: str, not_there: str) -> int:
        return sum(c[there] is not None and c[not_there] is None for c in campaigns)

    return {
        "worlds": len(rows),
        "campaigns": len(campaigns),
        "caught": {search: sum(c[search] is not None for c in campaigns) for search in SEARCHES},
        "evidence": {
            search: {kind: sum(c[search] == kind for c in campaigns) for kind in CLASSES}
            for search in SEARCHES
        },
        "lost_against_as_now": {search: only(AS_NOW, search) for search in SEARCHES},
        "gained_against_as_now": {search: only(search, AS_NOW) for search in SEARCHES},
        "extra_word_against_measured": {"gained": only(EXTRA, MEASURED), "lost": only(MEASURED, EXTRA)},
        **{key: sum(row[key] for row in rows) for key in ("genuine_customers", "events")},
        **{
            key: {search: sum(row[key][search] for row in rows) for search in SEARCHES}
            for key in ("genuine_flagged", "updates_with_an_accepted_signal", "other_actions")
        },
        "every_word": {
            search: {
                pack: {
                    name: sum(row["every_word"][search][pack][name] for row in rows)
                    for name in rows[0]["every_word"][search][pack]
                }
                for pack in (SIGNALS, PATTERNS)
            }
            for search in SEARCHES
        },
        "long_cases": {
            search: {
                name: sum(row["long_cases"][search][name] for row in rows)
                for name in ("questions", "came_back", "accepted")
            }
            for search in SEARCHES
        },
        "came_back_for": dict(
            sorted(sum((Counter(row["came_back_for"]) for row in rows), Counter[str]()).items())
        ),
    }


def reading(groups: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The rule's words for the totals of the four groups."""

    def shares(search: str) -> list[float]:
        found = [group["every_word"][search][SIGNALS] for group in groups]
        return [f["came_back"] / f["one_stored"] for f in found]

    changes = [group["extra_word_against_measured"] for group in groups]
    more = [c["gained"] > c["lost"] for c in changes]
    fewer = [c["gained"] < c["lost"] for c in changes]
    if not any(c["gained"] or c["lost"] for c in changes):
        helps = "no effect on catches"
    elif any(more) and any(fewer):
        helps = "mixed"
    elif any(more):
        helps = "helps"
    else:
        helps = "does not help"
    return {
        "the_loss_shows": max(shares(MEASURED)) <= SHOWS_AT_MOST,
        "the_extra_word_brings_them_back": min(shares(EXTRA)) >= BRINGS_BACK_AT_LEAST,
        "the_loss_costs_catches": any(group["lost_against_as_now"][MEASURED] for group in groups),
        "the_extra_word": helps,
        "the_extra_word_flags_more_genuine_customers": [
            group["genuine_flagged"][EXTRA] - group["genuine_flagged"][MEASURED] for group in groups
        ],
    }


def count(world_of: tuple[str, int]) -> dict[str, Any]:
    """Both detectors on one world, given as its kind and seed."""
    world = read(*world_of)
    return {"seed": world.seed} | {detector: measure(world, detector) for detector in DETECTORS}


def study(seeds: Sequence[int] = SEEDS, processes: int = 1) -> dict[str, Any]:
    """Every search of both detectors on every world of both kinds. The worlds do not depend on each other,
    so several ``processes`` can share them."""
    worlds = [(kind, seed) for kind in KINDS for seed in seeds]
    if processes == 1:
        rows = [count(world) for world in worlds]
    else:
        with ProcessPoolExecutor(processes, get_context("spawn")) as pool:
            rows = list(pool.map(count, worlds))
    kinds = {
        kind: {
            "variant": variant.record(),
            "total": {detector: total([row[detector] for row in mine]) for detector in DETECTORS},
            "worlds": list(mine),
        }
        for (kind, variant), mine in zip(KINDS.items(), batched(rows, len(seeds), strict=True), strict=True)
    }
    groups = [kinds[kind]["total"][detector] for detector in DETECTORS for kind in kinds]
    return {"cutoff": CUTOFF, "extra_word": WORD, "kinds": kinds, "reading": reading(groups)}
