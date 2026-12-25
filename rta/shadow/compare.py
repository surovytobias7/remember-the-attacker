"""The two replays of a shadow run, the rules alone and with memory, side by side.

Both are the detector as it is: the rules agents, the pipeline and, for memory, arm C's shape on a FakeMeko
of this process. What memory did is read from the decisions event by event, so it does not depend on how the
two runs number their cases.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, tzinfo
from typing import Any

from rta.detect.agents import make_agents
from rta.detect.features import WINDOW_SECONDS, InProcessReuse, entities, epoch
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pipeline import Pipeline, RunResult
from rta.detect.run import AGENT_NAMES
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.shadow.bank import Attack, Bank

RUN_ID = "shadow"
RANK = {"allow": 0, "step_up": 1, "hold": 2, "block": 3}
ALERTS = ("step_up", "hold", "block")
STOPS = ("hold", "block")
KINDS = {"device": "device", "payee": "payee", "caller": "phone number", "ip": "server address"}


@dataclass
class Side:
    """One replay, and what it would have meant for the customers."""

    pipeline: Pipeline
    result: RunResult
    days: dict[date, Counter[str]]  # day -> strongest action -> customers
    customers: dict[str, str]  # customer -> their strongest action, without those who were left alone
    caught: set[int] = field(default_factory=set)  # attacks held or blocked before the harm, by position

    def alerts(self, action: str) -> int:
        return sum(day[action] for day in self.days.values())


@dataclass(frozen=True)
class Follow:
    """A confirmed attack that a case follows, and how the code knows."""

    confirmation: int
    same: tuple[str, ...]  # the identifiers that came back, in words; empty: the steps did
    steps: int


@dataclass(frozen=True)
class Case:
    """A case that memory changed, at the moment it was first held, blocked or stepped up."""

    customer: str
    at: datetime
    line: int
    action: str  # at that moment
    later: str  # the strongest of the case
    alone: str  # what the rules alone did about the same events
    score: int
    score_alone: int
    steps: tuple[tuple[datetime, str, tuple[str, ...]], ...]  # time, channel, signal names
    follows: tuple[Follow, ...]
    like: str | None  # another customer's unconfirmed case with the same steps
    truth: str  # attack, late, genuine, outside, unlisted or unknown


@dataclass
class Shadow:
    bank: Bank
    zone: tzinfo
    cutoff: int
    alone: Side
    memory: Side
    first: date
    last: date
    added: list[Case]  # held or blocked with memory only
    asked: list[Case]  # stepped up with memory only
    earlier: list[tuple[Case, int]]  # both stop it, memory first: and by how many seconds
    weaker: int  # events on which memory made the action weaker
    judged: list[int]  # the attacks that have an event before their harm, by position
    by_customer: dict[str, list[str]]  # customer -> their event ids, in order

    @property
    def span(self) -> int:
        return (self.last - self.first).days + 1

    @property
    def genuine(self) -> int:
        return len(set(self.bank.customers) - self.bank.victims)

    def disturbed(self, side: Side, actions: tuple[str, ...]) -> int:
        """Genuine customers whose strongest action is one of these."""
        return sum(1 for c, a in side.customers.items() if a in actions and c not in self.bank.victims)

    def asked_in(self, attack: Attack) -> bool:
        """Whether memory's run asked for more proof during an attack, before its harm."""
        return any(
            d["action"] == "step_up"
            and d["account_id"] == attack.customer
            and attack.began <= epoch(d["ts"]) < attack.harm
            for d in self.memory.result.decisions
        )


def run(bank: Bank, *, cutoff: int, zone: tzinfo = UTC) -> Shadow:
    alone, memory = (_side(bank, on, cutoff, zone) for on in (False, True))
    days = [at.astimezone(zone).date() for at in bank.moments.values()]
    judged = [i for i, attack in enumerate(bank.attacks or ()) if attack.seen]
    by_customer: dict[str, list[str]] = {}
    for event in bank.events:
        by_customer.setdefault(event["account_id"], []).append(event["event_id"])
    shadow = Shadow(
        bank, zone, cutoff, alone, memory, min(days), max(days), [], [], [],
        sum(1 for a, m in zip(alone.result.decisions, memory.result.decisions, strict=True)
            if RANK[m["action"]] < RANK[a["action"]]),
        judged, by_customer,
    )  # fmt: skip
    _cases(shadow)
    return shadow


def _side(bank: Bank, memory_on: bool, cutoff: int, zone: tzinfo) -> Side:
    pipeline, result = asyncio.run(_replay(bank, memory_on, cutoff))
    strongest: dict[date, dict[str, str]] = {}
    customers: dict[str, str] = {}
    for d in result.decisions:
        action, customer = d["action"], d["account_id"]
        if action == "allow":
            continue
        day = strongest.setdefault(bank.moments[d["event_id"]].astimezone(zone).date(), {})
        for kept in (day, customers):
            kept[customer] = max(kept.get(customer, "allow"), action, key=RANK.__getitem__)
    side = Side(
        pipeline, result, {day: Counter(found.values()) for day, found in strongest.items()}, customers
    )
    stopped: dict[str, list[int]] = {}
    for d in result.decisions:
        if d["action"] in STOPS:
            stopped.setdefault(d["account_id"], []).append(epoch(d["ts"]))
    side.caught = {
        i
        for i, a in enumerate(bank.attacks or ())
        if a.seen and any(a.began <= t < a.harm for t in stopped.get(a.customer, ()))
    }
    return side


async def _replay(bank: Bank, memory_on: bool, cutoff: int) -> tuple[Pipeline, RunResult]:
    """One replay. No setting is read, so no key and no Meko mode can reach it."""
    gateways: Mapping[str, MemoryGateway] = {}
    if memory_on:
        fake = FakeMeko()
        gateways = {
            name: MemoryGateway(fake, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=RUN_ID)
            for name in AGENT_NAMES
        }
    memory = SharedMemory(MemoryMode.PATTERNS if memory_on else MemoryMode.OFF, gateways)
    pipeline = Pipeline(
        bank.accounts, make_agents("rules"), memory, bank.feed, run_id=RUN_ID, cutoff=cutoff,
        reuse=InProcessReuse(bank.registered),
    )  # fmt: skip
    return pipeline, await pipeline.run(bank.events)


# ----- what memory changed ------------------------------------------------------------------------


def _cases(shadow: Shadow) -> None:
    grouped: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    for alone, memory in zip(shadow.alone.result.decisions, shadow.memory.result.decisions, strict=True):
        if memory["case_id"] is not None:
            grouped.setdefault(memory["case_id"], []).append((alone, memory))
    traces = {t["event_id"]: t for t in shadow.memory.result.traces}
    for pairs in grouped.values():
        first = _first([m for _, m in pairs], STOPS)
        first_alone = _first([a for a, _ in pairs], STOPS)
        if first is not None and first_alone is None:
            shadow.added.append(_case(shadow, pairs, first, traces))
        elif first is not None and first_alone is not None and first < first_alone:
            seconds = epoch(pairs[first_alone][1]["ts"]) - epoch(pairs[first][1]["ts"])
            shadow.earlier.append((_case(shadow, pairs, first, traces), seconds))
        elif first is None and first_alone is None:
            asked = _first([m for _, m in pairs], ("step_up",))
            if asked is not None and _first([a for a, _ in pairs], ("step_up",)) is None:
                shadow.asked.append(_case(shadow, pairs, asked, traces))


def _first(decisions: list[dict[str, Any]], actions: tuple[str, ...]) -> int | None:
    return next((i for i, d in enumerate(decisions) if d["action"] in actions), None)


def _case(shadow: Shadow, pairs: list[Any], index: int, traces: Mapping[str, Any]) -> Case:
    """The case as it stood when it was first stopped (or asked for more proof). A score changes with a case
    update only, so that event has a trace of its own."""
    bank = shadow.bank
    alone, decision = pairs[index]
    event_id, customer, t = decision["event_id"], decision["account_id"], epoch(decision["ts"])
    trace = traces[event_id]
    matches = trace["guard"]["pattern_matches"]
    corroboration = trace["corroboration"]
    others = [
        shadow.memory.pipeline.events[i]["account_id"] for i in (corroboration or {}).get("evidence_ids", ())
    ]
    return Case(
        customer=customer,
        at=bank.moments[event_id],
        line=bank.lines[event_id],
        action=decision["action"],
        later=max((m["action"] for _, m in pairs), key=RANK.__getitem__),
        alone=max((a["action"] for a, _ in pairs), key=RANK.__getitem__),
        score=decision["score"],
        score_alone=alone["score"],
        steps=_steps(shadow, event_id, customer, t, {i for m in matches for i in m["evidence_ids"]}),
        follows=tuple(_follow(shadow, m) for m in matches),
        like=next((c for c in others if c != customer), None),
        truth=_truth(bank, customer, t),
    )


def _steps(shadow: Shadow, last: str, customer: str, t: int, matched: set[str]) -> tuple[Any, ...]:
    """The customer's events that count for a case at the event ``last``: those of its 48 hours that raised a
    signal, and those with an identifier of a confirmed attack."""
    pipeline, found = shadow.memory.pipeline, []
    for event_id in shadow.by_customer[customer]:
        event = pipeline.events[event_id]
        names = tuple(s.name for s in pipeline.features.by_event[event_id])
        if (names and t - epoch(event["ts"]) <= WINDOW_SECONDS) or event_id in matched:
            found.append((shadow.bank.moments[event_id], event["channel"], names))
        if event_id == last:
            break
    return tuple(found)


def _follow(shadow: Shadow, match: Mapping[str, Any]) -> Follow:
    pipeline = shadow.memory.pipeline
    feed_id = next(f["feed_id"] for f in pipeline.feed_log if f["pattern_id"] == match["pattern_id"])
    same: list[str] = []
    if match["how"] == "indicator":
        known = pipeline.memory.patterns[match["pattern_id"]].indicators
        for event_id in match["evidence_ids"]:
            event = pipeline.events[event_id]
            used = entities(event, pipeline.features.day0_devices[event["account_id"]])
            same += [KINDS[kind] for kind, value in used.items() if (kind, value) in known]
    return Follow(
        int(feed_id.removeprefix("confirmed-")), tuple(dict.fromkeys(same)), len(match["evidence_ids"])
    )


def _truth(bank: Bank, customer: str, t: int) -> str:
    """What the fraud list says about a case at the time ``t``."""
    if bank.attacks is None:
        return "unknown"
    if customer not in bank.victims:
        return "genuine"
    if customer not in bank.listed:
        return "unlisted"
    mine: list[Attack] = [a for a in bank.attacks if a.customer == customer and a.began <= t]
    if any(t < a.harm for a in mine):
        return "attack"
    return "late" if mine else "outside"
