"""Question 4: the same words as question 1, asked where two banks teach each other (docs/exchange.md).

**The memory.** Development world 101 without reused identifiers, up to wave 3: the story of ``rta exchange``.
Each bank has a detector with a key of its own. Bank B's analyst confirms a genuine customer by mistake and
takes it back three days later, and somebody plants a kept copy of that pattern again. Both detectors keep
their whole decisions (``rta.detect.exchange_record``). Rules agents, FakeMeko, no model. There is no
knowledge base in it, as in the story. The two detectors run in one process here; a test of the exchange shows
that they decide the same in two.

**The rule for the case,** written before the question was asked: the block that the story is about. It is
the first event of the attack :data:`~rta.detect.exchange_story.CAMPAIGN` at which its bank's detector flags
it. The attack was chosen earlier, by the rule in docs/exchange-record.md, before there was an
investigator for it.

The investigator reads as somebody of that bank: it holds the two public keys and nothing private.

**What it reads:** that bank's own datapack and the one that both banks share (docs/exchange.md, "What each
bank can read"). When the recorded sessions of questions 4 and 5 were asked, both banks still used the same
two: ``rta.detect.exchange_world.ONE_PAIR`` builds that memory again.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from rta.detect.exchange import new_key
from rta.detect.exchange_count import EXCHANGE, replay
from rta.detect.exchange_story import CAMPAIGN, KIND, SEED, Caught, caught
from rta.detect.exchange_world import (
    PACKS,
    A,
    B,
    Planter,
    gateways,
    lockstep,
    open_local,
    plan,
    wrong_confirmation,
)
from rta.detect.pipeline import RunResult
from rta.detect.second import read
from rta.investigate.world import ASKED, Memory, Question
from rta.memory import Datapacks, FakeMeko

NUMBER = 4
SHARED = "shared"  # what a session calls the datapack of both banks


@dataclass(frozen=True)
class Replayed:
    """The memory of the module docstring, on a new FakeMeko, and the run that wrote it."""

    store: FakeMeko
    trust: Mapping[str, str]
    results: Mapping[str, RunResult]
    block: Caught
    packs: Mapping[str, Datapacks]  # each bank's

    @property
    def datapacks(self) -> Datapacks:
        """What somebody of the asking bank reads."""
        return self.packs[self.block.bank]

    @property
    def about(self) -> dict[str, Any]:
        """What a session says of the memory."""
        there = [n for n in self.results if self.packs[n].signals == self.datapacks.signals]
        about = {
            "meko": "fake", "world": SEED, "variant": KIND, "detectors": [A, B], "asked_at": self.block.bank,
            "agents": "rules", "decision_turns": sum(len(self.results[n].traces) for n in there),
        }  # fmt: skip
        return about if len(there) > 1 else {**about, "datapacks": [self.block.bank, SHARED]}


async def replayed(packs: Mapping[str, Datapacks] = PACKS) -> Replayed:
    world = read(KIND, SEED)
    wrong = wrong_confirmation(world, (await replay(world, EXCHANGE, packs=packs)).sides)
    if wrong is None:
        raise RuntimeError("the story's world has no wrong confirmation")  # pragma: no cover
    store, keys = FakeMeko(), {name: new_key() for name in (A, B)}
    trust = {name: public for name, (_, public) in keys.items()}
    sides = {}
    for name in (A, B):
        what = replace(plan(world, name, wrong, True), whole=True)
        sides[name] = await open_local(what, gateways(store, name, packs), keys[name][0], trust)
    await lockstep(world, sides, Planter(store, wrong))
    results = {name: side.result() for name, side in sides.items()}
    block = caught(world, results, next(c for c in world.truth.campaigns if c["campaign_id"] == CAMPAIGN))
    if block is None:
        raise RuntimeError("the story's attack is not caught")  # pragma: no cover
    return Replayed(store, trust, results, block, packs)


async def build(packs: Mapping[str, Datapacks] = PACKS) -> Memory:
    """The memory, and its one question."""
    done = await replayed(packs)
    question = Question(NUMBER, ASKED[1], done.block.decision["event_id"])
    return Memory(done.store, done.datapacks, None, {NUMBER: question}, done.about, trust=done.trust)
