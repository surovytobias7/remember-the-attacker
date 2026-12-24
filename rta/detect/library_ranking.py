"""Does live Meko's lowered score explain what it answered from the pattern library? (``rta
libraryranking``; docs/library-ranking.md holds the rule, committed before this module and the first count.)

The live answers are a committed file: what ``rta library`` wrote down on live Meko on 24 December 2026, one
line per search, with the names of the patterns that came back. The patterns, the questions and the updates
are read again from the development worlds (``rta.detect.library``), and everything is counted offline.

- :func:`full_patterns` uses no similarity: do the live answers hold patterns with every word of the question?
- :func:`agreement` compares the live answers with other searches of the same library;
- :func:`extra_word` counts what one more word in the question gives back on FakeMeko.

It is exploratory: no arm, limit, text or rule depends on it.
"""

from __future__ import annotations

import json
import math
import random
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import permutations
from pathlib import Path
from typing import Any

from rta.detect.extra_word import WORD
from rta.detect.features import PHRASES
from rta.detect.library import (
    AGENT,
    FakeSearch,
    LibraryPattern,
    Update,
    WorldLibrary,
    accepts,
    random_pick,
    write_library,
)
from rta.detect.library_live import REPEATS, Plan, plan_of
from rta.detect.memory import RECALL_LIMIT
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.fake import _vector
from rta.memory.fake_ranking import Ranking, measured, published, published_words

ANSWERS = Path(__file__).parents[2] / "docs" / "results" / "library-live-answers.jsonl"
SHUFFLES = 100_000

# The two readings of "every word", each with the score it goes with.
PLAIN, MEM0 = "plain_words", "mem0_words"
READINGS: dict[str, tuple[Callable[[Counter[str]], Counter[str]], Ranking]] = {
    PLAIN: (lambda words: words, measured),
    MEM0: (published_words, published),
}
AS_IS, SHORTEST, RANDOM = "fakemeko_as_it_is", "shortest_first", "three_at_random"
ORDERS = 30  # of writing: random ones, as in ``library.shuffled``

# The rule's limits.
AVOIDS_AT_MOST, P_AT_MOST = 0.05, 0.05
SHARED_AT_LEAST = 2.0
SERVED_WITHIN = 0.1  # of the updates

Answers = Mapping[str, tuple[str, ...]]  # question -> pattern ids, in the search's order


class AnswersError(ValueError):
    """The file of live answers is not what this library was asked."""


@dataclass(frozen=True)
class Library:
    """The 60 patterns, the questions in the order they were asked, and the updates behind them."""

    plan: Plan
    updates: tuple[Update, ...]
    accepted: tuple[frozenset[str], ...]  # for each update: every pattern that code accepts

    @classmethod
    def of(cls, worlds: Sequence[WorldLibrary]) -> Library:
        plan = plan_of(worlds)
        updates = tuple(u for w in worlds for u in w.updates if u.accepted_in_replay)
        accepted = tuple(
            frozenset(p.pattern_id for p in plan.patterns if accepts(p, u.steps)) for u in updates
        )
        return cls(plan, updates, accepted)

    @property
    def text(self) -> dict[str, str]:
        return {p.pattern_id: p.text for p in self.plan.patterns}


def read_answers(lines: Sequence[str], plan: Plan) -> tuple[Answers, list[tuple[str, ...]]]:
    """The first answer to every question, and the answers to those that were asked again. Refuses anything
    but the plan's own questions and patterns: so the file holds nothing that is not simulated."""
    rows = [json.loads(line) for line in lines]
    known, phrases = {p.pattern_id for p in plan.patterns}, set(PHRASES.values())
    if [row.get("query") for row in rows] != [*plan.queries, *plan.queries[:REPEATS]]:
        raise AnswersError("not the questions of this library, in the order they are asked")
    for row in rows:
        if row.keys() != {"query", "answer"} or not set(row["query"].split("; ")) <= phrases:
            raise AnswersError("a line holds more than a question of ours and its answer")
        if (
            not len(row["answer"]) == len(set(row["answer"])) == RECALL_LIMIT
            or not set(row["answer"]) <= known
        ):
            raise AnswersError("an answer is not three patterns of this library")
    answers = [tuple(row["answer"]) for row in rows]
    count = len(plan.queries)
    return dict(zip(plan.queries, answers[:count], strict=True)), answers[count:]


# ----- part 1: no similarity ----------------------------------------------------------------------


def full(question: str, patterns: Sequence[LibraryPattern], reading: str) -> frozenset[str]:
    """The texts that hold every word of ``question``."""
    words, _ = READINGS[reading]
    asked = words(_vector(question)).keys()
    return frozenset(p.text for p in patterns if asked <= words(_vector(p.text)).keys())


def full_patterns(library: Library, live: Answers, reading: str, shuffles: int = SHUFFLES) -> dict[str, Any]:
    patterns, text = library.plan.patterns, library.text
    copies = Counter(p.text for p in patterns)
    sets = {q: full(q, patterns, reading) for q in library.plan.queries}
    came = {q: [text[i] for i in live[q]] for q in library.plan.queries}
    there = [q for q in library.plan.queries if sets[q]]
    held = sum(t in sets[q] for q in there for t in came[q])
    chance = sum(RECALL_LIMIT * sum(copies[t] for t in sets[q]) / len(patterns) for q in there)
    places = RECALL_LIMIT * len(there)

    names = sorted(copies)
    at_most = other_names(names, came, sets, held, shuffles)
    groups = sorted({sets[q] for q in library.plan.queries}, key=sorted)
    fewer, ways = other_questions(groups, came, sets, held)

    p = (at_most + 1) / (shuffles + 1)
    share = held / places
    if share <= AVOIDS_AT_MOST and p <= P_AT_MOST:
        says = "avoids"
    elif held >= chance / 2:
        says = "does not avoid"
    else:
        says = "in part"

    # Decides nothing: the updates that no other pattern can serve, and the texts that are full for some
    # questions, in the answers to the questions for which they are not.
    only_full = [
        _serves(live[u.query], ok) for u, ok in zip(library.updates, library.accepted, strict=True)
        if {text[i] for i in ok} <= sets[u.query]
    ]  # fmt: skip
    ever = frozenset().union(*sets.values())
    elsewhere = [(q, t) for q in library.plan.queries for t in ever - sets[q]]
    return {
        "questions_with_one": len(there),
        "different_sets": len(groups),
        "places": places,
        "full_in_the_answers": held,
        "by_chance": round(chance, 1),
        "other_names": {"shuffles": shuffles, "as_few": at_most, "p": round(p, 5)},
        "other_questions": {"ways": ways, "as_few": fewer, "p": round(fewer / ways, 5)},
        "says": says,
        "updates_only_full_patterns_can_serve": {
            "updates": len(only_full),
            "served_live": sum(only_full),
        },
        "the_same_texts_where_not_full": {
            "held": sum(t in ever - sets[q] for q in library.plan.queries for t in came[q]),
            "by_chance": round(sum(RECALL_LIMIT * copies[t] / len(patterns) for _, t in elsewhere), 1),
        },
    }


def other_names(
    names: Sequence[str],
    came: Mapping[str, Sequence[str]],
    sets: Mapping[str, frozenset[str]],
    held: int,
    shuffles: int,
) -> int:
    """In how many of ``shuffles`` random swaps of the texts' names, one swap for all answers at once, the
    answers hold at most ``held`` full patterns."""
    place = {name: n for n, name in enumerate(names)}
    # How often text a came back for a question for which text b is full.
    together = [[0] * len(names) for _ in names]
    for question, texts in came.items():
        for a in texts:
            for b in sets[question]:
                together[place[a]][place[b]] += 1
    rng, swapped, found = random.Random(1), list(range(len(names))), 0  # noqa: S311 - a shuffle, no secret
    for _ in range(shuffles):
        rng.shuffle(swapped)
        found += sum(row[b] for row, b in zip(together, swapped, strict=True)) <= held
    return found


def other_questions(
    groups: Sequence[frozenset[str]],
    came: Mapping[str, Sequence[str]],
    sets: Mapping[str, frozenset[str]],
    held: int,
) -> tuple[int, int]:
    """The questions with the same full texts are one group, and the groups swap their sets: in how many of
    all ways the answers hold at most ``held`` full patterns, and how many ways there are."""
    together = [
        [sum(t in other for q, texts in came.items() if sets[q] == own for t in texts) for other in groups]
        for own in groups
    ]
    ways = [sum(together[a][b] for a, b in enumerate(way)) for way in permutations(range(len(groups)))]
    return sum(n <= held for n in ways), len(ways)


# ----- part 2: the whole answer --------------------------------------------------------------------


async def answers_of(plan: Plan, every_word: Ranking | None = None, word: str | None = None) -> Answers:
    """FakeMeko's answers, with ``every_word`` as its score and ``word`` added to each question."""
    fake = FakeMeko(every_word=every_word)
    search = FakeSearch(MemoryGateway(fake, FAKE_DATAPACKS, agent_id=AGENT, run_id="library"))
    await write_library(search.gateway, plan.patterns)
    return {q: await search.ask(f"{q}; {word}" if word else q) for q in plan.queries}


def shortest(plan: Plan) -> Answers:
    """The shortest texts first; the newest first among equals, as FakeMeko has it."""
    first = sorted(reversed(plan.patterns), key=lambda p: len(p.text))[:RECALL_LIMIT]
    return dict.fromkeys(plan.queries, tuple(p.pattern_id for p in first))


def _serves(answer: Sequence[str], accepted: frozenset[str]) -> bool:
    return not accepted.isdisjoint(answer)


def served(library: Library, answers: Answers) -> list[bool]:
    """For each update, whether its answer holds a pattern that code accepts."""
    return [_serves(answers[u.query], ok) for u, ok in zip(library.updates, library.accepted, strict=True)]


def agreement(library: Library, live: Answers, answers: Answers) -> dict[str, Any]:
    text, questions = library.text, library.plan.queries
    ours = {q: [text[i] for i in answers[q]] for q in questions}
    theirs = {q: [text[i] for i in live[q]] for q in questions}
    by_text = [(Counter(ours[q]) & Counter(theirs[q])).total() for q in questions]
    by_pattern = [len({*answers[q]} & {*live[q]}) for q in questions]
    mine, meko = served(library, answers), served(library, live)
    return {
        "by_text": _shared(by_text),
        "by_pattern": _shared(by_pattern),
        "first_text_the_same": sum(ours[q][0] == theirs[q][0] for q in questions),
        "all_texts_in_order": sum(ours[q] == theirs[q] for q in questions),
        "updates_served": sum(mine),
        "updates_that_agree": sum(a == b for a, b in zip(mine, meko, strict=True)),
    }


def _shared(counts: Sequence[int]) -> dict[str, Any]:
    return {
        "mean": round(sum(counts) / len(counts), 2),
        "questions": {str(n): counts.count(n) for n in range(RECALL_LIMIT + 1)},
    }


def at_random(
    library: Library, live: Answers, but: Mapping[str, frozenset[str]] | None = None
) -> dict[str, Any]:
    """The same for three patterns drawn at random: expected values, calculated. ``but``: the texts that are
    not drawn from, for each question."""
    text, left_out = library.text, but or dict.fromkeys(library.plan.queries, frozenset())
    pools = {q: [i for i in text if text[i] not in left_out[q]] for q in library.plan.queries}

    def drawn(of: int, count: int, size: int) -> float:  # the chance that the three hold ``count`` of ``of``
        return (
            math.comb(of, count) * math.comb(size - of, RECALL_LIMIT - count) / math.comb(size, RECALL_LIMIT)
        )

    by_text, by_pattern, first, order = 0.0, 0.0, 0.0, 0.0
    for q in library.plan.queries:
        size, copies = len(pools[q]), Counter(text[i] for i in pools[q])
        by_pattern += RECALL_LIMIT * len({*live[q]} & {*pools[q]}) / size
        theirs = [text[i] for i in live[q]]
        for t, held in Counter(theirs).items():
            by_text += sum(min(n, held) * drawn(copies[t], n, size) for n in range(1, RECALL_LIMIT + 1))
        first += copies[theirs[0]] / size
        left, chance = dict(copies), 1.0
        for n, t in enumerate(theirs):
            chance *= left[t] / (size - n)
            left[t] -= 1
        order += chance
    count = len(library.plan.queries)
    served_, agree = 0.0, 0.0
    for u, ok, yes in zip(library.updates, library.accepted, served(library, live), strict=True):
        pool = pools[u.query]
        chance = random_pick(len(ok & {*pool}), len(pool))
        served_ += chance
        agree += chance if yes else 1 - chance
    return {
        "by_text": {"mean": round(by_text / count, 2)},
        "by_pattern": {"mean": round(by_pattern / count, 2)},
        "first_text_the_same": round(first, 1),
        "all_texts_in_order": round(order, 1),
        "updates_served": round(served_, 1),
        "updates_that_agree": round(agree, 1),
    }


# ----- added after the count, to judge its result ----------------------------------------------------


async def afterwards(library: Library, live: Answers, as_is: Answers) -> dict[str, Any]:
    """Not in the rule. Is the agreement cheap once the full patterns are gone, does it hang on the order in
    which the patterns were written, and what did live Meko do where no pattern is full? With mem0's words."""
    plan = library.plan
    sets = {q: full(q, plan.patterns, MEM0) for q in plan.queries}
    rng, counts = random.Random(1), []  # noqa: S311 - an order, no secret
    for _ in range(ORDERS):
        patterns = list(plan.patterns)
        rng.shuffle(patterns)
        counts.append(
            agreement(library, live, await answers_of(replace(plan, patterns=tuple(patterns)), published))
        )
    without = [n for n, u in enumerate(library.updates) if not sets[u.query]]
    meko, fake = served(library, live), served(library, as_is)
    return {
        "three_at_random_of_the_rest": at_random(library, live, sets),
        "orders_of_writing": {
            "orders": ORDERS,
            "by_text_mean": _span(c["by_text"]["mean"] for c in counts),
            "all_texts_in_order": _span(c["all_texts_in_order"] for c in counts),
            "updates_served": _span(c["updates_served"] for c in counts),
        },
        "questions_without_a_full_pattern": {
            "questions": sum(not s for s in sets.values()),
            "updates": len(without),
            "served_live": sum(meko[n] for n in without),
            "served_by_fakemeko_as_it_is": sum(fake[n] for n in without),
        },
    }


def _span(values: Iterable[float]) -> list[float]:
    ordered = sorted(values)
    return [ordered[0], ordered[-1]]


# ----- all of it ----------------------------------------------------------------------------------


def verdict(full: Mapping[str, Any], agrees: Mapping[str, Any], live: int, updates: int) -> str:
    """The rule's answer for one reading."""
    if full["says"] == "does not avoid":
        return "not explained"
    near = abs(agrees["updates_served"] - live) <= int(SERVED_WITHIN * updates)
    if full["says"] == "avoids" and agrees["by_text"]["mean"] >= SHARED_AT_LEAST and near:
        return "explained"
    return "partly explained"


async def study(
    worlds: Sequence[WorldLibrary], lines: Sequence[str], shuffles: int = SHUFFLES
) -> dict[str, Any]:
    """Every count of the page, from the worlds and the lines of the file of live answers."""
    library = Library.of(worlds)
    plan, text = library.plan, library.text
    live, again = read_answers(lines, plan)
    searches = {AS_IS: await answers_of(plan)}
    with_word = {AS_IS: await answers_of(plan, word=WORD)}
    for reading, (_, score) in READINGS.items():
        searches[reading] = await answers_of(plan, score)
        with_word[reading] = await answers_of(plan, score, WORD)
    searches[SHORTEST] = shortest(plan)
    first = {reading: full_patterns(library, live, reading, shuffles) for reading in READINGS}
    second = {name: agreement(library, live, answers) for name, answers in searches.items()}
    meko = sum(served(library, live))
    names = {t: f"text-{n}" for n, t in enumerate(sorted(set(text.values())), 1)}
    used = Counter(u.query for u in library.updates)

    def named(answers: Answers, question: str) -> list[str]:
        return [names[text[i]] for i in answers[question]]

    return {
        "questions": len(plan.queries),
        "patterns": len(plan.patterns),
        "different_texts": len(names),
        "updates": len(library.updates),
        "live": {
            "updates_served": meko,
            "asked_again": len(again),
            "the_same_answer": sum(a == live[q] for a, q in zip(again, plan.queries, strict=False)),
        },
        "full_patterns": first,
        "agreement": {**second, RANDOM: at_random(library, live)},
        "verdict": {r: verdict(first[r], second[r], meko, len(library.updates)) for r in READINGS},
        "extra_word": {
            name: {"without": second[name]["updates_served"], "with": sum(served(library, with_word[name]))}
            for name in (AS_IS, *READINGS)
        },
        "added_after_the_count": await afterwards(library, live, searches[AS_IS]),
        "texts": {name: {"text": t, "patterns": Counter(text.values())[t]} for t, name in names.items()},
        "by_question": [
            {
                "question": q,
                "updates": used[q],
                "full": {r: sorted((names[t] for t in full(q, plan.patterns, r)), key=_number)
                         for r in READINGS},
                "live": named(live, q),
                "searches": {name: named(answers, q) for name, answers in searches.items()},
            }
            for q in plan.queries
        ],
    }  # fmt: skip


def _number(name: str) -> int:
    return int(name.rpartition("-")[2])
