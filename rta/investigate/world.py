"""The memory that the investigator reads offline, and the three cases that it is asked about.

**The memory.** Development world 105 up to wave 3, with two detectors that share only (Fake)Meko, as in
``rta.detect.second``: detector 1 learns three attacks from the analyst's confirmations and stores each as a
signed pattern. Then somebody who is none of our agents plants an unsigned one (``rta.detect.second_live``'s
bait). Detector 2 starts empty and decides everything after that. Both log complete decision turns and a case
file for each, and the knowledge base holds the playbooks and one card for each confirmed pattern, as in the
live showcase. Rules agents, no model, under a second.

**The rule for the cases**, written before the first question was asked. Among detector 2's updates in time
order:

1. the first block that is one only because of a signed pattern of detector 1: without the pattern's part the
   score is below the cutoff;
2. of the customer at whom the planted pattern is aimed, the update with the highest score whose own search
   brought that pattern back, the first of equals;
3. of the step-ups of genuine customers, without the customer of case 2, the one with the highest score, the
   first of equals. This one needs the evaluator's label. The investigator never sees it.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from rta.detect import second
from rta.detect.agents import make_agents
from rta.detect.decision_record import from_trace, open_records
from rta.detect.features import epoch
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.meko_trace import open_trace
from rta.detect.memory import SharedMemory
from rta.detect.pattern_cards import CURATOR, STORED, PatternCards
from rta.detect.pipeline import Pipeline, RunResult
from rta.detect.run import AGENT_NAMES
from rta.detect.second_live import PLANTED, STRANGER, bait_of
from rta.memory import Datapacks, FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.playbooks import attach_playbooks

SEED = 105  # the demo's world
FIRST, SECOND = "detector-1", "detector-2"  # their run ids

ASKED = {
    1: "Why was this customer blocked, and who taught us that?",
    2: "Somebody says this customer matches a confirmed attack. Is that true?",
    3: "Was this step-up right, and what should I tell the customer?",
}


@dataclass(frozen=True)
class Question:
    """What the analyst asks, about one alert or about cases. The model gets :attr:`text` and nothing else."""

    number: int
    asked: str
    event_id: str | None  # the alert: the event at which the detector decided
    given: str = ""  # what the analyst says in its place, if the question is about no single alert
    cases: bool = False  # the answer also lists cases, with an advice for each (rta.investigate.cases)

    @property
    def text(self) -> str:
        return f"{self.asked} {self.given or f'The alert is event {self.event_id}.'}"


@dataclass(frozen=True)
class Memory:
    """What an investigator works on: the store, its datapacks, the detectors' key and the questions."""

    transport: Any
    datapacks: Datapacks
    key: bytes | None = field(repr=False)  # to check a pattern's signature; never shown or stored
    questions: Mapping[int, Question]
    about: Mapping[str, Any]  # what a session says of the memory
    decided: RunResult | None = field(default=None, repr=False)  # detector 2's run, for the demo alone
    # The banks' public keys by name, if each detector signs with a key of its own (rta.investigate.signers).
    trust: Mapping[str, str] | None = None
    # An open gateway to read through, in place of a new one on ``transport`` (rta.investigate.live).
    gateway: Any = field(default=None, repr=False)
    # For a question about cases (rta.investigate.touched): the runs of the asking bank's own detector, and
    # code's own list of the cases, which is made after the answer and never shown to the model.
    runs: frozenset[str] = frozenset()
    code_list: Callable[[], Awaitable[dict[str, Any] | None]] | None = field(default=None, repr=False)


async def _detector(
    world: second.World, store: FakeMeko, key: bytes, run_id: str, events: Sequence[Any], feed: list[FeedItem]
) -> tuple[SharedMemory, RunResult]:
    """One detector as ``second.replay``, with the playbooks, the case files and the complete turns."""
    gateways = {
        name: MemoryGateway(store, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
        for name in AGENT_NAMES
    }
    memory = second.new_detector(gateways, key)
    await attach_playbooks(memory, gateways["decider"])
    records = await open_records(run_id, memory, gateways, enabled=True)
    trace = open_trace(run_id, gateways, None, enabled=True)
    accounts, events = json.loads(json.dumps([world.accounts, events]))
    pipeline = Pipeline(accounts, make_agents("rules"), memory, feed, run_id=run_id, cutoff=second.CUTOFF,
                        trace=trace, records=records)  # fmt: skip
    return memory, await pipeline.run(events)


async def _write_cards(store: FakeMeko, memory: SharedMemory, feed: Sequence[FeedItem]) -> None:
    """A card for each pattern of detector 1. The pipeline writes none beside signed patterns, because it
    could not name another detector's card. Here all patterns are of one detector."""
    curator = MemoryGateway(store, FAKE_DATAPACKS, agent_id=f"rta-{CURATOR}", run_id=FIRST)
    cards, confirmed = PatternCards(curator), {item.event_ids: item for item in feed}
    for pattern in memory.patterns.values():
        card = await cards.write(pattern, confirmed[pattern.event_ids])
        if card.state != STORED:  # pragma: no cover - FakeMeko indexes at once
            raise RuntimeError(f"the card of {pattern.pattern_id} was not stored: {card.state}")


async def build() -> Memory:
    """The memory of the module docstring, on a new FakeMeko."""
    world = second.read(second.NORMAL, SEED)
    bait = await bait_of(world)
    store, key = FakeMeko(), secrets.token_bytes(32)  # nothing depends on the key's value
    feed = feed_from_campaigns(world.truth.campaigns)
    before = [e for e in world.events if epoch(e["ts"]) <= second.handover(world)]
    memory, first = await _detector(world, store, key, FIRST, before, feed)
    await _write_cards(store, memory, feed)
    stranger = MemoryGateway(store, FAKE_DATAPACKS, agent_id=STRANGER, run_id=STRANGER)
    planted = await stranger.write_pattern(PLANTED, bait.text, bait.content)
    _, result = await _detector(world, store, key, SECOND, second.after(world, world.events), [])
    alerts = cases(world, result, bait.customer, str(planted))
    return Memory(
        store, FAKE_DATAPACKS, key,
        {number: Question(number, ASKED[number], event_id) for number, event_id in alerts.items()},
        {
            "meko": "fake", "world": SEED, "detectors": [FIRST, SECOND], "agents": "rules",
            "decision_turns": len(first.traces) + len(result.traces),
        },
        decided=result,
    )  # fmt: skip


def cases(world: second.World, result: RunResult, target: str, planted: str) -> dict[int, str]:
    """The event of each question's alert, by the rule of the module docstring."""
    account = {e["event_id"]: e["account_id"] for e in world.events}
    victims = {c["victim_account_id"] for c in world.truth.campaigns}
    lines = json.loads(json.dumps(result.traces))

    def highest(some: list[dict[str, Any]]) -> str:
        return max(some, key=lambda line: line["score"])["event_id"]  # the first of equals

    return {
        1: next(line["event_id"] for line in lines if line["action"] == "block" and rests_on_pattern(line)),
        2: highest([
            line for line in lines
            if account[line["event_id"]] == target
            and any(m["memory_id"] == planted for m in line["memories_used"])
        ]),
        3: highest([
            line for line in lines
            if line["action"] == "step_up" and account[line["event_id"]] not in {*victims, target}
        ]),
    }  # fmt: skip


def rests_on_pattern(line: Mapping[str, Any]) -> bool:
    """Whether the update counts a pattern of detector 1 and would be below the cutoff without it."""
    decision = from_trace(line)
    if not any(p["pattern_id"].startswith(f"{FIRST}/") for p in decision["patterns"]):
        return False
    doubt = Fraction(1)
    for channel in decision["channels"]:
        doubt *= Fraction(100 - channel["risk"], 100)
    if decision["corroboration"]:
        doubt *= Fraction(9, 10) ** decision["corroboration"]["weight"]
    return 100 * (1 - doubt) < decision["cutoff"]
