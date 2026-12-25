"""Question 4: the same words as question 1, asked where two banks teach each other (docs/exchange.md).

**The memory.** Development world 101 without reused identifiers, up to wave 3: the story of ``rta exchange``.
Each bank has a detector with a key of its own. Bank B's analyst confirms a genuine customer by mistake and
takes it back three days later, and somebody plants a kept copy of that pattern again. Both detectors keep
their whole decisions (``rta.detect.exchange_record``). Rules agents, FakeMeko, no model. There is no
knowledge base in it, as in the story. The two detectors run in one process here; a test of the exchange shows
that they decide the same in two.

**The rule for the case,** written before the question was asked: the block that the story is about. It is
the first event of the attack :data:`~rta.detect.exchange_story.CAMPAIGN` at which its bank's detector flags
it. The attack was chosen earlier, by the rule in docs/exchange.md, before there was an investigator for it.

The investigator reads as somebody of that bank: it holds the two public keys and nothing private.
"""

from __future__ import annotations

from dataclasses import replace

from rta.detect.exchange import new_key
from rta.detect.exchange_count import EXCHANGE, replay
from rta.detect.exchange_story import CAMPAIGN, KIND, SEED, caught
from rta.detect.exchange_world import (
    A,
    B,
    Planter,
    gateways,
    lockstep,
    open_local,
    plan,
    wrong_confirmation,
)
from rta.detect.second import read
from rta.investigate.world import ASKED, Memory, Question
from rta.memory import FakeMeko
from rta.memory.factory import FAKE_DATAPACKS

NUMBER = 4


async def build() -> Memory:
    """The memory of the module docstring, on a new FakeMeko, and its one question."""
    world = read(KIND, SEED)
    wrong = wrong_confirmation(world, (await replay(world, EXCHANGE)).sides)
    if wrong is None:
        raise RuntimeError("the story's world has no wrong confirmation")  # pragma: no cover
    store, keys = FakeMeko(), {name: new_key() for name in (A, B)}
    trust = {name: public for name, (_, public) in keys.items()}
    sides = {}
    for name in (A, B):
        what = replace(plan(world, name, wrong, True), whole=True)
        sides[name] = await open_local(what, gateways(store, name), keys[name][0], trust)
    await lockstep(world, sides, Planter(store, wrong))
    results = {name: side.result() for name, side in sides.items()}
    block = caught(world, results, next(c for c in world.truth.campaigns if c["campaign_id"] == CAMPAIGN))
    if block is None:
        raise RuntimeError("the story's attack is not caught")  # pragma: no cover
    return Memory(
        store, FAKE_DATAPACKS, None, {NUMBER: Question(NUMBER, ASKED[1], block.decision["event_id"])},
        {
            "meko": "fake", "world": SEED, "variant": KIND, "detectors": [A, B], "asked_at": block.bank,
            "agents": "rules", "decision_turns": sum(len(r.traces) for r in results.values()),
        },
        trust=trust,
    )  # fmt: skip
