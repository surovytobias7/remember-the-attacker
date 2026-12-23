"""Why does live Meko leave out the memory that holds every word of a question? The texts, the questions and
the rule that reads the answers (``rta searchprobe``; docs/search-probe.md explains each of them).

Three made-up topics that have nothing to do with fraud. Each has a question of three phrases, written as
the detector writes its own, and four memories:

- ``full`` holds every word of the question;
- ``near-1`` to ``near-3`` are the same text with one word of the question replaced, each another one.

So ``full`` should fit best, and a search for three has three others to return in its place. Each question
is asked in the ways of :data:`ASKS`. Each possible cause (:data:`CAUSES`) has a signature: a function of
one topic's answers that says True (the answers look as this cause makes them look), False (they do not) or
None (these answers cannot tell). :func:`read` puts the topics together.

Nothing here calls Meko: ``rta.detect.searchprobe_live`` asks the questions.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

SHORT, WIDE = 3, 30  # the detector's own limit, and one that holds all twelve memories and more
EXTRA = "ocarina"  # a word that no memory of the probe holds
HALVED = 0.6  # a score at most this share of another one counts as lowered
KEPT = 0.8  # and at least this share as not lowered
TIE = 0.005  # scores this close decide nothing (the same question and text: within 0.0006 on live Meko)
FULL = "full"
NEAR = ("near-1", "near-2", "near-3")
KINDS = (FULL, *NEAR)


@dataclass(frozen=True)
class Topic:
    name: str
    phrases: tuple[str, str, str]
    replaced: tuple[tuple[str, str], ...]  # the word that near-1, -2 and -3 lack, and its stand-in
    plain: str  # the question's words in another order, as one phrase without semicolons
    opening: str
    ending: str
    asked_before: bool = False  # the question is also asked once before any memory is stored

    @property
    def question(self) -> str:
        return "; ".join(self.phrases)

    @property
    def extra(self) -> str:
        """The question and one word more that no memory holds, so that none holds every word."""
        return f"{self.question}; {EXTRA}"

    @property
    def memories(self) -> dict[str, str]:
        full = f"{self.opening}: {self.question}; {self.ending}"
        return {FULL: full} | {
            kind: full.replace(word, other) for kind, (word, other) in zip(NEAR, self.replaced, strict=True)
        }


TOPICS = (
    Topic(
        "lighthouse",
        ("fresh salt crust on the lamp glass", "weak battery in the fog horn", "loose bolt at the rail"),
        (("salt", "frost"), ("battery", "fuse"), ("bolt", "hinge")),
        "loose rail bolt at the weak fog horn battery in the fresh salt crust on the lamp glass",
        "keeper note",
        "empty oil can by the door",
    ),
    Topic(
        "bakery",
        ("flat sour dough in the cold cellar", "grey mold on the rye sack", "short wick in the oven lantern"),
        (("dough", "batter"), ("mold", "dust"), ("wick", "chain")),
        "short oven lantern wick in the grey rye sack mold on the flat sour dough in the cold cellar",
        "baker note",
        "late flour cart at the gate",
    ),
    Topic(
        "orchard",
        ("brown spot on the pear leaf", "dry soil near the stone wall", "thin bark on the young plum tree"),
        (("pear", "quince"), ("soil", "moss"), ("plum", "cherry")),
        "thin young plum tree bark near the dry stone wall soil on the brown pear leaf spot",
        "gardener note",
        "low ladder beside the shed",
        asked_before=True,
    ),
)  # fmt: skip


@dataclass(frozen=True)
class Ask:
    """One way to ask a topic's question."""

    name: str
    tool: str  # memory_search or context_search, both in the datapack that holds the memories
    limit: int
    text: str = "question"  # the topic's attribute
    by: str = "reader"  # the agent that asks; the other one, "writer", stored the memories


BEFORE = Ask("before", "memory_search", WIDE)  # for a topic with asked_before, before the first write
QUESTION = Ask("question", "memory_search", WIDE)
SEARCH_EXTRA = Ask("extra", "memory_search", WIDE, "extra")
SEARCH_SHORT = Ask("short", "memory_search", SHORT)
PLAIN = Ask("plain", "memory_search", WIDE, "plain")
WRITER = Ask("writer", "memory_search", WIDE, by="writer")
CONTEXT = Ask("context", "context_search", WIDE)
CONTEXT_EXTRA = Ask("context_extra", "context_search", WIDE, "extra")
ASKS = (QUESTION, SEARCH_EXTRA, SEARCH_SHORT, PLAIN, WRITER, CONTEXT, CONTEXT_EXTRA)


def order(topic_number: int) -> tuple[Ask, ...]:
    """The second topic asks with the extra word first: the order of the two is not always the same."""
    return (SEARCH_EXTRA, QUESTION, *ASKS[2:]) if topic_number == 1 else ASKS


@dataclass(frozen=True)
class Row:
    """One memory of an answer. ``topic`` and ``kind`` are empty for a memory that is not the probe's."""

    label: str
    topic: str
    kind: str
    score: float | None
    raw: float | None = None  # Meko's cosine similarity alone, where the reply says it


Answer = tuple[Row, ...]


@dataclass(frozen=True)
class Seen:
    """What came back for one topic. An ask without an answer is missing from ``answers``."""

    topic: Topic
    answers: Mapping[str, Answer]
    stored: Mapping[str, bool] | None  # by kind: listed with the very text sent. None: no listing
    listed: Mapping[str, bool] | None = None  # by kind: listed at all

    def row(self, ask: Ask, kind: str) -> Row | None:
        return next(
            (r for r in self.answers.get(ask.name, ()) if (r.topic, r.kind) == (self.topic.name, kind)), None
        )

    def score(self, ask: Ask, kind: str) -> float | None:
        row = self.row(ask, kind)
        return None if row is None else row.score

    def has(self, ask: Ask) -> bool:
        return ask.name in self.answers

    @property
    def fresh(self) -> bool:
        """The answer to the question holds all three near memories, so it was made after the writes."""
        return all(self.row(QUESTION, kind) for kind in NEAR)

    @property
    def whole(self) -> bool:
        return self.stored is not None and all(self.stored.values())

    def lost(self, ask: Ask) -> bool | None:
        """``full`` is not in the answer, or ranks below every near memory that is."""
        if not self.has(ask):
            return None
        full, near = self.score(ask, FULL), [s for k in NEAR if (s := self.score(ask, k)) is not None]
        return full is None or (bool(near) and full < min(near) - TIE)


# ----- the signatures -------------------------------------------------------------------------------


def _keyword(seen: Seen, _: Sequence[Seen]) -> bool | None:
    """With one more word that no memory holds, ``full`` scores much higher and the near ones do not."""
    for question, extra in ((QUESTION, SEARCH_EXTRA), (CONTEXT, CONTEXT_EXTRA)):
        with_all, without = seen.row(question, FULL), seen.score(extra, FULL)
        if with_all is None or with_all.score is None or not without:
            continue  # not in both answers of this tool: ask the other one
        near = [
            now / then
            for kind in NEAR
            if (now := seen.score(question, kind)) is not None and (then := seen.score(extra, kind))
        ]
        if not near:
            continue
        lowered = with_all.score <= HALVED * without and min(near) >= KEPT
        if with_all.raw:  # Meko's own cosine must say the same
            lowered = lowered and with_all.score <= HALVED * with_all.raw
        return lowered
    return None


def _similarity(seen: Seen, _: Sequence[Seen]) -> bool | None:
    """Meko's cosine of ``full`` is below that of every near memory. Where a reply does not say the cosine,
    the score has to be lowest with the extra word too, when no memory holds every word."""
    for question, extra in ((QUESTION, SEARCH_EXTRA), (CONTEXT, CONTEXT_EXTRA)):
        full, near = seen.row(question, FULL), [seen.row(question, kind) for kind in NEAR]
        rows = [r for r in near if r is not None]
        if full is None or not rows:
            continue
        if full.raw is not None and all(r.raw is not None for r in rows):
            return full.raw < min(r.raw for r in rows if r.raw is not None) - TIE
        if seen.row(extra, FULL) is not None:
            return bool(seen.lost(question) and seen.lost(extra))
    return None


def _floor(seen: Seen, _: Sequence[Seen]) -> bool | None:
    """``memory_search`` leaves ``full`` out, ``context_search`` (documented without a floor) returns it."""
    if not (seen.whole and seen.fresh):
        return None
    if seen.row(QUESTION, FULL):
        return False
    return bool(seen.row(CONTEXT, FULL)) if seen.has(CONTEXT) else None


def _near_copy(seen: Seen, _: Sequence[Seen]) -> bool | None:
    """``full`` is stored, and no form of the question that holds the same words returns it, with either
    tool, although worse memories came back."""
    if not (seen.whole and seen.fresh):
        return None
    if seen.row(QUESTION, FULL):
        return False
    if not (seen.has(CONTEXT) and seen.has(PLAIN)):
        return None
    if seen.row(CONTEXT, FULL) or seen.row(PLAIN, FULL):
        return False
    answer = seen.answers[QUESTION.name]
    room = len(answer) < WIDE or any(r.topic != seen.topic.name for r in answer)
    return True if room else None


def _cap(seen: Seen, _: Sequence[Seen]) -> bool | None:
    """The short answer is not the top of the long one: a better memory is missing from it."""
    if not (seen.fresh and seen.has(SEARCH_SHORT)):
        return None
    short, wide = seen.answers[SEARCH_SHORT.name], seen.answers[QUESTION.name]
    if len(short) < min(SHORT, len(wide)):
        return True
    there, lowest = {r.label for r in short}, min(r.score or 0.0 for r in short)
    return any(r.label not in there and (r.score or 0.0) > lowest + TIE for r in wide)


def _rewritten(seen: Seen, _: Sequence[Seen]) -> bool | None:
    """A memory is missing from the datapack's listing, or its text there is not the one sent."""
    return None if seen.stored is None else not seen.whole


def _writer(seen: Seen, _: Sequence[Seen]) -> bool | None:
    """The agent that stored the memories does not get one that the other agent gets."""
    if not (seen.fresh and seen.has(WRITER)):
        return None
    return any(seen.row(QUESTION, kind) and not seen.row(WRITER, kind) for kind in KINDS)


def _form(seen: Seen, _: Sequence[Seen]) -> bool | None:
    """The same words in another order and without semicolons do not lose ``full``."""
    lost = seen.lost(PLAIN)
    if not seen.fresh or lost is None:
        return None
    return bool(seen.lost(QUESTION)) and not lost


def _old(seen: Seen, others: Sequence[Seen]) -> bool | None:
    """Asked before the memories were stored, the question does not return some that are there now. The other
    topics, not asked before, get theirs."""
    if not seen.topic.asked_before or not (seen.has(BEFORE) and seen.has(QUESTION)) or seen.listed is None:
        return None
    missing = [kind for kind in KINDS if seen.listed[kind] and not seen.row(QUESTION, kind)]
    fresh = [other for other in others if other.has(QUESTION)]
    if not fresh:
        return None
    return any(all(other.row(QUESTION, kind) for other in fresh) for kind in missing)


@dataclass(frozen=True)
class Cause:
    name: str
    says: str  # for the printed table
    signature: Callable[[Seen, Sequence[Seen]], bool | None]


CAUSES = (
    Cause("every_word_lowers", "holding every word lowers the score", _keyword),
    Cause("low_similarity", "the similarity itself is low", _similarity),
    Cause("score_floor", "a score floor in memory_search", _floor),
    Cause("near_copy_filter", "a filter against repeats of the question", _near_copy),
    Cause("early_cap", "a cap before the ranking", _cap),
    Cause("text_changed", "the stored text is changed or merged", _rewritten),
    Cause("own_left_out", "the asker's own memories are left out", _writer),
    Cause("form_of_question", "the form of the search text", _form),
    Cause("old_answer", "an old answer to a question asked before", _old),
)
SHOWN, RULED_OUT, IN_PART, OPEN = "shown", "ruled out", "in part", "cannot tell"


def read(seen: Sequence[Seen]) -> dict[str, Any]:
    """The rule of docs/search-probe.md: whether the loss showed, and what the answers say of each cause."""
    verdicts = {}
    for cause in CAUSES:
        found = [cause.signature(one, [o for o in seen if o is not one]) for one in seen]
        told = [f for f in found if f is not None]
        yes = sum(told)
        state = OPEN if not told else SHOWN if yes == len(told) else IN_PART if yes else RULED_OUT
        verdicts[cause.name] = {"state": state, "topics": yes, "of": len(told)}
    answered = [one for one in seen if one.has(SEARCH_SHORT)]
    return {
        "loss": {
            "topics": sum(one.row(SEARCH_SHORT, FULL) is None for one in answered),
            "of": len(answered),
        },
        "causes": verdicts,
        "topics": [_shown(one) for one in seen],
    }


def _shown(seen: Seen) -> dict[str, Any]:
    """The scores behind the verdicts: of ``full`` and of the best near memory, per ask."""

    def numbers(row: Row | None) -> dict[str, float | None] | None:
        return None if row is None else {"score": _round(row.score), "similarity": _round(row.raw)}

    rows = {}
    for ask in (BEFORE, *ASKS):
        if seen.has(ask):
            near = [r for kind in NEAR if (r := seen.row(ask, kind)) is not None]
            rows[ask.name] = {
                "returned": len(seen.answers[ask.name]),
                FULL: numbers(seen.row(ask, FULL)),
                "best_near": numbers(max(near, key=lambda r: r.score or 0.0, default=None)),
            }
    return {"topic": seen.topic.name, "stored_as_sent": seen.stored, "answers": rows}


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)
