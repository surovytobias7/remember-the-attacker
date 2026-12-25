"""Two banks, each with a detector and an analyst of its own, on one development world
(docs/exchange-record.md, "The rule of the count", committed before this module).

Both detectors run on the world's clock, in lockstep (:func:`lockstep`): before every event of either bank,
both analysts say what is due, and then the detector whose customer it is handles the event. So the result
does not depend on how the detectors are scheduled, and it is the same in one process (:class:`Local`) and in
two (``rta.detect.exchange_process``).

**Who reads what in Meko** (:data:`PACKS`). Each bank has a datapack of its own, for its signals, decision
turns, case files and its person's decisions. Both share one more, for the signed patterns and withdrawals.
No gateway of a bank holds the id of the other's own.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from rta.detect.agents import make_agents
from rta.detect.behaviour import verified
from rta.detect.exchange_detector import ExchangeMemory, ExchangePipeline, Withdrawal, exchange_memory
from rta.detect.exchange_record import open_whole
from rta.detect.features import epoch
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.noreuse import CUTOFF, World
from rta.detect.pipeline import RunResult
from rta.detect.run import AGENT_NAMES
from rta.memory import Datapacks, FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.transport import Transport

A, B, BOTH = "bank-a", "bank-b", "one-detector"
RUNS = {A: "a-1", B: "b-1", BOTH: "one-1"}  # their run ids
PATTERNS = str(FAKE_DATAPACKS.patterns)  # the shared one
PACKS = {
    A: Datapacks(UUID("00000000-0000-4000-8000-00000000a05a"), FAKE_DATAPACKS.patterns),
    B: Datapacks(UUID("00000000-0000-4000-8000-00000000b05a"), FAKE_DATAPACKS.patterns),
    BOTH: FAKE_DATAPACKS,
}
SOMEBODY = FAKE_DATAPACKS  # of somebody who reaches the shared one only: no bank uses these signals
# Both banks in the same two datapacks, as it was until 25 December 2026: only for what was recorded then.
ONE_PAIR = dict.fromkeys(PACKS, FAKE_DATAPACKS)
STANDS_HOURS = 72  # how long the wrong confirmation stands


def bank(account_id: str) -> str:
    """Whose customer it is: an odd number is bank A's, an even one bank B's."""
    return A if int(account_id.removeprefix("C")) % 2 else B


@dataclass(frozen=True)
class Wrong:
    """A genuine customer whom their bank's analyst takes for a victim, and when that is taken back."""

    account_id: str
    event_ids: tuple[str, ...]
    confirmed_at: int
    withdrawn_at: int


@dataclass(frozen=True)
class Plan:
    """What one detector is and what its analyst will say. No key is in it: every detector makes its own."""

    name: str
    accounts: list[dict[str, Any]]
    feed: tuple[FeedItem, ...]
    if_flagged: frozenset[str]  # the confirmations that are given only if the detector flagged an event
    withdrawals: tuple[Withdrawal, ...] = ()
    wrong: str | None = None  # the number of the wrong confirmation
    whole: bool = False  # opt-in: complete decision turns and case files (rta.detect.exchange_record)


def delay(world: World) -> int:
    return int(world.truth.config.attacks.confirmation_delay_hours) * 3600


def plan(world: World, name: str, wrong: Wrong | None = None, withdrawn: bool = False) -> Plan:
    """The detector called ``name`` with its own customers and analyst; :data:`BOTH` has everybody's."""

    def mine(account_id: str) -> bool:
        return name in (BOTH, bank(account_id))

    at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
    victim = {i: c["victim_account_id"] for c in world.truth.campaigns for i in c["event_ids"]}
    items = [  # (time, the events, whether only if flagged, whether it is the wrong one)
        (item.confirmed_at, item.event_ids, False, False)
        for item in feed_from_campaigns(world.truth.campaigns)
        if mine(victim[item.event_ids[0]])
    ]
    items += [
        (max(at[i] for i in c["event_ids"]) + delay(world), tuple(c["event_ids"]), True, False)
        for c in world.truth.campaigns
        if c["wave"] == 2 and mine(c["victim_account_id"])
    ]
    if wrong is not None and mine(wrong.account_id):
        items.append((wrong.confirmed_at, wrong.event_ids, False, True))
    numbered = [(f"confirmed-{n}", *item) for n, item in enumerate(sorted(items), 1)]
    taken = next((feed_id for feed_id, *_, is_wrong in numbered if is_wrong), None)
    return Plan(
        name,
        [a for a in world.accounts if mine(a["account_id"])],
        tuple(FeedItem(feed_id, t, ids) for feed_id, t, ids, _, _ in numbered),
        frozenset(feed_id for feed_id, _, _, conditional, _ in numbered if conditional),
        (Withdrawal(taken, wrong.withdrawn_at),) if withdrawn and taken and wrong else (),
        taken,
    )


class BankPipeline(ExchangePipeline):
    """A detector whose analyst confirms a later attack only if the detector had flagged it."""

    if_flagged: frozenset[str] = frozenset()

    async def _deliver_feed(self, before: int | None) -> None:
        due = [
            i
            for i in self.feed
            if i.feed_id in self.if_flagged and (before is None or i.confirmed_at < before)
        ]
        if due:
            flagged = {d["event_id"] for d in self.decisions if d["score"] >= self.cutoff}
            missed = {i.feed_id for i in due if not flagged & set(i.event_ids)}
            self.feed = [i for i in self.feed if i.feed_id not in missed]
        await super()._deliver_feed(before)


class Side(Protocol):
    """One detector, wherever it runs."""

    async def tick(self, before: int | None) -> None: ...

    async def handle(self, event: Mapping[str, Any]) -> None: ...


def gateways(
    transport: Transport, name: str, packs: Mapping[str, Datapacks] = PACKS
) -> dict[str, MemoryGateway]:
    return {
        agent: MemoryGateway(transport, packs[name], agent_id=f"rta-{agent}", run_id=RUNS[name])
        for agent in AGENT_NAMES
    }


class Local:
    """A detector in this process."""

    def __init__(self, what: Plan, memory: ExchangeMemory, **whole: Any) -> None:
        self.plan, self.memory = what, memory
        self.pipeline = BankPipeline(
            json.loads(json.dumps(what.accounts)), make_agents("rules"), memory, list(what.feed),
            run_id=memory.gateways["decider"].run_id, withdrawals=what.withdrawals, cutoff=CUTOFF, **whole,
        )  # fmt: skip
        self.pipeline.if_flagged = what.if_flagged

    async def tick(self, before: int | None) -> None:
        """What the analyst has said before this second."""
        await self.pipeline._deliver_feed(before)

    async def handle(self, event: Mapping[str, Any]) -> None:
        await self.pipeline.handle(event)

    def result(self) -> RunResult:
        exchange = self.memory.exchange
        taken_back = {item.feed_id: item.at for item in self.plan.withdrawals}
        stats = {
            "exchange": self.pipeline.summary(),
            "feed": [
                {
                    **done,
                    "event_ids": list(item.event_ids),
                    "confirmed_at": item.confirmed_at,
                    "withdrawn_at": taken_back.get(item.feed_id),
                }
                for done in self.pipeline.feed_log
                for item in self.plan.feed
                if item.feed_id == done["feed_id"]
            ],
            "patterns": [exchange.explain(name) for name in self.memory.patterns],
        }
        records, trace = self.pipeline.records, self.pipeline.trace
        if records is None or trace is None:
            return RunResult(self.pipeline.decisions, self.pipeline.traces, stats)
        stats["decision_records"] = records.summary()
        stats["case_files"] = {
            "made": len(trace.files), "stored": trace.stored, "failed": trace.failed,
        }  # fmt: skip
        return RunResult(self.pipeline.decisions, self.pipeline.traces, stats, case_files=trace.files)


def trusted(names: Iterable[str], public: Mapping[str, str]) -> dict[str, str]:
    return {name: public[name] for name in names}


async def lockstep(
    world: World,
    sides: Mapping[str, Side],
    between: Callable[[int], Awaitable[None]] | None = None,
    until: str | None = None,
) -> None:
    """Every event of the world in its order. ``between`` is called between the analysts and the event.
    ``until``: the last event; what the analysts would say after it stays unsaid."""
    for event in json.loads(json.dumps(world.events)):
        t = epoch(event["ts"])
        for side in sides.values():
            await side.tick(t)
        if between is not None:
            await between(t)
        await (sides.get(BOTH) or sides[bank(event["account_id"])]).handle(event)
        if event["event_id"] == until:
            return
    for side in sides.values():
        await side.tick(None)


class Planter:
    """Somebody who kept a copy of the wrong pattern's memory plants it again once it is withdrawn."""

    def __init__(self, store: FakeMeko, wrong: Wrong) -> None:
        self.store, self.at, self.kept = store, wrong.withdrawn_at, None
        self.confirmed_at = wrong.confirmed_at
        self.planted: str | None = None  # the new memory's id

    async def __call__(self, t: int) -> None:
        if self.kept is None and t > self.confirmed_at:
            for row in self.store.memories.get(PATTERNS, {}).values():
                signed = row.metadata.get("signed")
                if signed is not None and json.loads(signed)["at"] == self.confirmed_at:
                    self.kept = (row.text, dict(row.metadata))
        if self.kept is not None and self.planted is None and t > self.at:
            somebody = MemoryGateway(self.store, SOMEBODY, agent_id="somebody", run_id="planted")
            self.planted = await somebody.write_pattern("planted:1", *self.kept)


def genuine(world: World) -> set[str]:
    """The customers who are a victim in no wave."""
    victims = {c["victim_account_id"] for c in world.truth.campaigns}
    return {a["account_id"] for a in world.truth.accounts} - victims


def wrong_confirmation(world: World, sides: Mapping[str, Local]) -> Wrong | None:
    """The world's wrong confirmation, by the rule, from the exchange's run without it."""
    of = {d["event_id"]: (d, side) for side in sides.values() for d in side.pipeline.decisions}
    seen: set[str] = set()
    for event in world.events:
        decision, side = of[event["event_id"]]
        account_id = event["account_id"]
        if decision["score"] < CUTOFF or account_id in seen or account_id not in genuine(world):
            continue
        seen.add(account_id)
        steps = side.memory.ledger.steps_of(decision["case_id"])
        if verified(steps):
            at = steps[-1].t + delay(world)
            return Wrong(account_id, tuple(s.event_id for s in steps), at, at + STANDS_HOURS * 3600)
    return None


def in_order(world: World, results: Iterable[RunResult]) -> list[dict[str, Any]]:
    """The decisions of all detectors in the world's order."""
    of = {d["event_id"]: d for result in results for d in result.decisions}
    return [of[e["event_id"]] for e in world.events]


def local(
    what: Plan, transport: Transport | Mapping[str, Any], key: bytes, trust: Mapping[str, str]
) -> Local:
    """A detector in this process, on a transport of its own or on gateways that are already there."""
    opened = transport if isinstance(transport, Mapping) else gateways(transport, what.name)
    if what.whole:
        raise ValueError("a detector that keeps its whole decisions is opened with open_local")
    return Local(what, exchange_memory(opened, key, trust))


async def open_local(
    what: Plan, opened: Mapping[str, MemoryGateway], key: bytes, trust: Mapping[str, str]
) -> Local:
    """:func:`local`, and with ``what.whole`` the detector also keeps its whole decisions in Meko."""
    if not what.whole:
        return local(what, opened, key, trust)
    memory = exchange_memory(opened, key, trust)
    records, trace = await open_whole(memory)
    return Local(what, memory, records=records, trace=trace)


def ends(world: World) -> int:
    return epoch(world.events[-1]["ts"])
