"""``rta exchange --review --decide``: the review list of the story's mistake, and a person who decides one of
its cases (``rta.detect.exchange_decision``, docs/exchange.md, "A person decides"). The demo's tab "Two banks"
shows the same.

Rules agents, FakeMeko and development worlds only. Both detectors run in this process here, because the
person's bank signs with its key, and a detector in a process of its own keeps that to itself.

**Which case.** The first on the lists of a genuine customer for whom the rule advises a change. That is the
evaluator's view and chosen for the story: a person at a bank does not have it.

**When.** The replay has no clock of a person. The decision has the time of the withdrawal, or of the last
decision or confirmation that the advice rests on if that is later.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from rta.detect import exchange_decision as D
from rta.detect import second as S
from rta.detect.exchange import Known, _iso
from rta.detect.exchange_count import EXCHANGE, WITHDRAWN, Run, replay
from rta.detect.exchange_review import LOWER, PROOF, Row, case_list, confirmations, read_meko, review
from rta.detect.exchange_review import RELEASE as RELEASED
from rta.detect.exchange_review_run import Reviewed, of
from rta.detect.exchange_review_run import lines as review_lines
from rta.detect.exchange_story import BANKS, KIND, SEED, when
from rta.detect.exchange_world import PACKS, RUNS, wrong_confirmation
from rta.detect.features import epoch
from rta.investigate.lookups import LISTING, READS, ReadOnly
from rta.memory import MemoryGateway

AGENT = "rta-analyst"  # under this name the person's turn is in Meko, beside the detector's agents
WORLDS = (SEED, 113, 114)  # the story's, and two in which the rule itself advises to release somebody
ADVICE, RELEASE, KEEP = "advice", "release", "keep"
# Why the lesson was wrong. It is about the customer whom it was learned from, not the one whom it blocked.
WRONG = {
    "genuine_customer": "it was learned from a genuine customer",
    "wrong_events": "it was learned from the wrong events",
}
DID = {"allow": "let {} through", "step_up": "asked {} for proof", "hold": "held {}", "block": "blocked {}"}
CHOICES = (ADVICE, RELEASE, KEEP)  # what one press or one word on the command line can say


@dataclass(frozen=True)
class Link:
    """One step in the life of a case: who did what, when, and the ids to look it up by."""

    who: str
    did: str
    when: str
    ids: tuple[str, ...]


@dataclass(frozen=True)
class Finished:
    """One case that a person decided, as it reads back from Meko."""

    bank: str
    customer: str
    decided: D.Decided
    refused: tuple[tuple[str, str], ...]  # turns that say they are a decision and do not count
    chain: tuple[Link, ...]


def chosen(found: Reviewed) -> tuple[str, Row]:
    """The bank and the case for the story, by the rule above."""
    for name, one in found.banks.items():
        for row in one.rows:
            if row.customer in found.genuine and row.advice in (RELEASED, PROOF, LOWER):
                return name, row
    raise RuntimeError("no list has a genuine customer for whom something changes")


async def finish(done: Run, name: str, row: Row, choice: str) -> Finished:
    """The person at the bank called ``name`` decides about ``row``: written to a copy of the replay's
    FakeMeko, which stays as it is, and read back from there."""
    store, side = copy.deepcopy(done.store), done.sides[name]
    exchange = side.memory.exchange
    [(pattern, why)] = exchange.withdrawn.items()  # the story has one mistake
    decision = D.ADVICE[row.advice] if choice == ADVICE else {RELEASE: D.RELEASE, KEEP: D.KEEP}[choice]
    seen = [why["at"], row.shown.ts, *([row.other.ts] if row.other else [])]
    at = max(*map(epoch, seen), row.confirmed_at or 0)
    said = D.sign(exchange, row, pattern, decision, at)
    person = MemoryGateway(store, PACKS[name], agent_id=AGENT, run_id=f"{RUNS[name]}-decisions")
    if await D.log(person, *said) is None:
        raise RuntimeError("Meko took no turn, so the decision is not kept")
    reader = MemoryGateway(
        ReadOnly(store, reads=READS | LISTING), PACKS[name], agent_id=AGENT, run_id=f"{RUNS[name]}-reads"
    )
    held = await read_meko(reader, done.public)
    if held is None:
        raise RuntimeError("Meko lists no withdrawals or no turns now, so nothing can be read back")
    own, runs, mine = case_list(side.pipeline.decisions), {RUNS[name]}, side.result().stats["feed"]
    [again] = [r for r in review(name, held, own, runs, confirmations(mine)).rows if r.case_id == row.case_id]
    found = D.read(held.turns, exchange, held.withdrawn, own, runs)
    [decided] = [one for one in found.counted if one.case_id == row.case_id]
    chain = _chain(name, again, decided, held.withdrawn[pattern], exchange.known.get(pattern))
    return Finished(name, row.customer, decided, found.refused, chain)


def _chain(
    name: str, row: Row, one: D.Decided, why: Mapping[str, Any], lesson: Known | None
) -> tuple[Link, ...]:
    """Who taught the detector, whom it blocked, who took the lesson back, and who decided what now.
    ``lesson`` is the pattern as the bank's detector read it, with its signature checked."""
    then, teacher = row.shown.then, BANKS[why["by"]]
    what = (
        "decided about {}, as no turn says" if then is None else f"{DID[then.action]} at score {then.score}"
    )
    advised = D.DECISIONS.get(one.advice, "look again")
    beside = "as the list advised" if one.reason == D.ADVISED else f"the list advised: {advised}"
    lesson_at = when(_iso(lesson.at)) if lesson else "time not known"
    feed = (lesson.feed_id,) if lesson else ()
    digest = f"hash {one.pattern.sha256[:12]}"
    return (
        Link(f"{teacher}'s analyst", "taught the detectors a wrong lesson", lesson_at,
             (*feed, one.pattern.pattern_id, digest)),
        Link(f"{BANKS[name]}'s detector", what.format(row.customer), when(row.shown.ts),
             (row.shown.event_id, row.case_id, f"run {one.run}")),
        Link(teacher, f"withdrew the lesson: {WRONG[why['reason']]}", when(why["at"]),
             (one.pattern.pattern_id, digest)),
        Link(f"{BANKS[name]}'s analyst", f"decided to {D.DECISIONS[one.decision]} ({beside})", when(one.at),
             (f"turn {one.turn[:12]}", "signature checked")),
    )  # fmt: skip


async def story(seed: int) -> tuple[Run, Reviewed]:
    """The replay of a world with its mistake and the withdrawal, and both banks' lists."""
    world = S.read(KIND, seed)
    wrong = wrong_confirmation(world, (await replay(world, EXCHANGE)).sides)
    done = await replay(world, WITHDRAWN, wrong, whole=True)
    results = {name: side.result() for name, side in done.sides.items()}
    return done, await of(world, done.store, done.public, results)


def run(seed: int, choice: str) -> tuple[Reviewed, Finished]:
    async def go() -> tuple[Reviewed, Finished]:
        done, found = await story(seed)
        return found, await finish(done, *chosen(found), choice)

    return asyncio.run(go())


# ----- the words ----------------------------------------------------------------------------------


NOTE = (
    "The bank's key signs the decision, not the person's. It is read back from Meko with its signature"
    " checked.",
    "No detector reads it: no score and no later decision changes. The bank's own case system would have to"
    " carry it out, and none is built here.",
    "The case is chosen for the story: that the customer is genuine is the evaluator's view, which a person"
    " at the bank does not have.",
)


def lines(found: Reviewed, done: Finished) -> list[str]:
    """The lists, then the case's whole life, for the terminal."""
    told = [*review_lines(found), "", f"A person at {BANKS[done.bank]} decides about {done.customer}:"]
    for n, link in enumerate(done.chain, 1):
        told += [f"  {n}. {link.when:<14}{link.who} {link.did}", f"     {' '.join(_ids(link.ids))}"]
    told += [f"  does not count: turn {turn}: {D.WHY_NOT.get(why, why)}" for turn, why in done.refused]
    return [*told, "", *NOTE]


def _ids(ids: Sequence[str]) -> list[str]:
    return [f"[{one}]" for one in ids]
