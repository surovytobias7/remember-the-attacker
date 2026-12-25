"""Whole detectors in the exchange (``rta.detect.exchange_detector``), one after the other on one FakeMeko."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

import pytest

from rta.detect.agents import CaseView, Observation, RulesAgent, make_agents
from rta.detect.ask_first import AskFirst
from rta.detect.behaviour import verified
from rta.detect.exchange import Exchange, new_key
from rta.detect.exchange_detector import ExchangeMemory, ExchangePipeline, Withdrawal, exchange_memory
from rta.detect.features import CHANNELS, behaviour, epoch
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.noreuse import CUTOFF, World, read_world
from rta.detect.pipeline import Pipeline, RunResult
from rta.detect.run import AGENT_NAMES
from rta.detect.second import new_detector
from rta.memory import FakeMeko, MekoError, MemoryGateway, MemoryHit, Recall
from rta.memory.errors import TransportFailed
from rta.memory.factory import FAKE_DATAPACKS

SEED = 100
PATTERNS = str(FAKE_DATAPACKS.patterns)
KEYS = {name: new_key() for name in ("bank-a", "bank-b")}
TRUST = {name: public for name, (_, public) in KEYS.items()}


@pytest.fixture(scope="module")
def world() -> World:
    return read_world(SEED)


def gateways(fake: FakeMeko, run_id: str) -> dict[str, MemoryGateway]:
    return {n: MemoryGateway(fake, FAKE_DATAPACKS, agent_id=f"rta-{n}", run_id=run_id) for n in AGENT_NAMES}


def detector(fake: FakeMeko, name: str, run_id: str | None = None) -> ExchangeMemory:
    return exchange_memory(gateways(fake, run_id or name), KEYS[name][0], TRUST)


def pipeline(
    world: World, memory: SharedMemory, feed: Sequence[FeedItem] = (), withdrawals: Sequence[Withdrawal] = ()
) -> Pipeline:
    accounts = json.loads(json.dumps(world.accounts))
    more: dict[str, Any] = {"run_id": memory.gateways["decider"].run_id, "cutoff": CUTOFF}
    if isinstance(memory, ExchangeMemory):
        return ExchangePipeline(
            accounts, make_agents("rules"), memory, [*feed], withdrawals=withdrawals, **more
        )
    return Pipeline(accounts, make_agents("rules"), memory, [*feed], **more)


def replay(world: World, memory: SharedMemory, events: Sequence[Mapping[str, Any]], *more: Any) -> RunResult:
    return asyncio.run(pipeline(world, memory, *more).run(json.loads(json.dumps(events))))


def split(world: World) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The events up to the last confirmation of wave 1, and the ones after it."""
    at = max(item.confirmed_at for item in feed(world))
    return (
        [e for e in world.events if epoch(e["ts"]) <= at],
        [e for e in world.events if epoch(e["ts"]) > at],
    )


def feed(world: World) -> list[FeedItem]:
    return feed_from_campaigns(world.truth.campaigns)


def first(world: World, fake: FakeMeko) -> ExchangeMemory:
    memory = detector(fake, "bank-a")
    replay(world, memory, split(world)[0], feed(world))
    return memory


def counted(result: RunResult) -> set[str]:
    return {p["pattern_id"] for line in result.traces for p in line["guard"]["pattern_matches"]}


def recalled(result: RunResult) -> list[dict[str, Any]]:
    return [m for line in result.traces for m in line["memories_used"] if m["pack"] == "patterns"]


def flagged(result: RunResult) -> set[str]:
    return {d["account_id"] for d in result.decisions if d["score"] >= CUTOFF}


def numbers(result: RunResult) -> list[tuple[int, str]]:
    return [(d["score"], d["action"]) for d in result.decisions]


# ----- the mode decides like the shared patterns until somebody withdraws ---------------------------


def test_a_second_detector_decides_as_with_the_shared_patterns(world: World) -> None:
    ours, theirs = FakeMeko(), FakeMeko()
    before, after = split(world)
    first(world, ours)
    replay(world, new_detector(gateways(theirs, "one"), b"k" * 32), before, feed(world))
    second = replay(world, detector(ours, "bank-b"), after)
    shared = replay(world, new_detector(gateways(theirs, "two"), b"k" * 32), after)
    assert counted(second)
    assert second.decisions == shared.decisions
    assert all(p.startswith("bank-a/bank-a/pattern-") for p in counted(second))
    accepted = [m for m in recalled(second) if m["verified"]]
    assert {m["signed_by"] for m in accepted} == {"bank-a"}
    assert second.stats["exchange"]["listings_unread"] == 0
    assert second.stats["exchange"]["revisions"] == []


@pytest.mark.parametrize("seed", [100, 105])
def test_one_detector_alone_decides_the_same_with_the_mode_on(seed: int) -> None:
    world = read_world(seed)
    off = replay(
        world, SharedMemory(MemoryMode.PATTERNS, gateways(FakeMeko(), "one")), world.events, feed(world)
    )
    on = replay(world, detector(FakeMeko(), "bank-a", "one"), world.events, feed(world))
    assert counted(off)
    assert off.decisions == on.decisions
    assert {k: v for k, v in on.stats.items() if k != "exchange"} == off.stats


def test_no_key_reaches_meko_or_a_trace_and_no_identifier_reaches_meko(world: World) -> None:
    fake = FakeMeko()
    memory = first(world, fake)
    asyncio.run(memory.withdraw(Withdrawal("confirmed-1", 1_800_000_000)))
    result = replay(world, detector(fake, "bank-b"), split(world)[1])
    everything = json.dumps([fake.calls, result.traces, result.stats]) + repr(memory.shared)
    assert not [key for key, _ in KEYS.values() if key.hex() in everything or repr(key) in everything]
    identifiers = {value for p in memory.patterns.values() for _, value in p.indicators}
    assert identifiers
    assert not [value for value in identifiers if value in json.dumps(fake.calls)]


# ----- one teaches the other ------------------------------------------------------------------------


def later_confirmation(world: World, result: RunResult) -> FeedItem:
    """An analyst of the second detector confirms the first attack that it flagged with a pattern of the
    first one, a day after its last event."""
    used = {i for t in result.traces if t["guard"]["pattern_matches"] for i in (t["event_id"],)}
    ts = {e["event_id"]: epoch(e["ts"]) for e in world.events}
    for campaign in world.truth.campaigns:
        if campaign["wave"] == 2 and used & set(campaign["event_ids"]):
            ids = tuple(campaign["event_ids"])
            return FeedItem("confirmed-1", max(ts[i] for i in ids) + 86400, ids)
    raise AssertionError("no such attack")


def test_a_pattern_learned_with_a_pattern_of_another_names_it_as_its_parent(world: World) -> None:
    fake = FakeMeko()
    first(world, fake)
    look = replay(world, detector(fake, "bank-b", "look"), split(world)[1])
    item = later_confirmation(world, look)
    b = detector(fake, "bank-b")
    result = replay(world, b, split(world)[1], [item])
    mine = b.exchange.explain("pattern-1")
    assert mine["signed_by"] == "bank-b"
    assert mine["derived_from"]
    assert all(p["signed_by"] == "bank-a" and p["status"] == "valid" for p in mine["derived_from"])
    assert {p["pattern_id"] for p in mine["derived_from"]} <= counted(result)
    # The first bank reads it, with its own pattern as the parent.
    row = list(fake.memories[PATTERNS].values())[-1]
    hit = MemoryHit(row.id, row.text, None, row.metadata, "memory")
    pattern, note = detector(fake, "bank-a", "later").exchange.rebuild(hit, {})
    assert pattern is not None
    assert note["signed_by"] == "bank-b"
    assert {p["signed_by"] for p in note["derived_from"]} == {"bank-a"}
    # The decision turn on Meko holds the chain too.
    turns = [
        json.loads(a["metadata"])
        for t, a in fake.calls
        if t == "conversation_add_message" and "metadata" in a
    ]
    assert any(p["signed_by"] == "bank-a" for turn in turns for p in turn["lineage"])
    for line in result.traces:
        assert [p["pattern_id"] for p in line["lineage"]] == [
            p["pattern_id"] for p in line["guard"]["pattern_matches"]
        ]


# ----- a wrong confirmation, and its withdrawal -----------------------------------------------------


def genuine_case(world: World) -> tuple[str, list[str], list[list[Any]]]:
    """The genuine customer after the handover with the highest score below the cutoff whose case is long
    enough to be a pattern: their events and steps."""
    memory = SharedMemory(MemoryMode.PATTERNS, gateways(FakeMeko(), "look"))
    result = replay(world, memory, split(world)[1])
    victims = {c["victim_account_id"] for c in world.truth.campaigns}
    genuine = {a["account_id"] for a in world.truth.accounts} - victims
    top: dict[str, int] = {}
    for d in result.decisions:
        top[d["account_id"]] = max(top.get(d["account_id"], 0), d["score"])
    cases = {d["case_id"]: d["account_id"] for d in result.decisions if d["case_id"]}
    _, case_id = max(
        (top[account], case_id)
        for case_id, account in cases.items()
        if account in genuine and top[account] < CUTOFF and verified(memory.ledger.steps_of(case_id))
    )
    steps = memory.ledger.steps_of(case_id)
    return (
        cases[case_id],
        [s.event_id for s in steps],
        [[s.channel, sorted(s.signals), s.t - steps[0].t] for s in steps],
    )


def refuse(_args: dict[str, Any]) -> dict[str, Any]:
    raise MekoError("memory_get_all", "internal error")


async def plant(fake: FakeMeko, text: str, metadata: Mapping[str, Any]) -> None:
    gateway = MemoryGateway(fake, FAKE_DATAPACKS, agent_id="somebody", run_id="planted")
    await gateway.write_pattern(f"plant:{len(fake.calls)}", text, metadata)


def genuine_steps_signed_by_a(world: World) -> tuple[str, ExchangeMemory, str, dict[str, Any]]:
    customer, _, steps = genuine_case(world)
    a = detector(FakeMeko(), "bank-a")
    a.exchange.confirming = (0, ())
    names = sorted({n for _, s, _ in steps for n in s})
    text = "confirmed account takeover pattern: " + behaviour(names)
    content = {"pattern_id": "pattern-9", "signals": names, "steps": steps}
    return customer, a, text, a.exchange.sign("confirmed-9", text, content)


@pytest.mark.parametrize("case", ["believed", "not_trusted", "withdrawn", "withdrawn_and_planted_again"])
def test_a_genuine_customers_steps_count_only_while_a_trusted_signer_stands_by_them(
    world: World, case: str
) -> None:
    """The control first: signed by a trusted detector, the pattern gets a genuine customer flagged."""
    customer, a, text, metadata = genuine_steps_signed_by_a(world)
    fake = FakeMeko()
    asyncio.run(plant(fake, text, metadata))
    b = detector(fake, "bank-b")
    if case == "not_trusted":
        b.exchange.distrust("bank-a")
    if case.startswith("withdrawn"):
        a.exchange.withdraw("confirmed-9", 1, "genuine_customer")
        a.gateways = gateways(fake, "bank-a")
        assert asyncio.run(a.withdraw(Withdrawal("confirmed-9", 1)))
    if case.endswith("again"):
        asyncio.run(plant(fake, text, metadata))
    result = replay(world, b, split(world)[1])
    if case == "believed":
        assert customer in flagged(result)
        assert counted(result) == {"bank-a/bank-a/pattern-9"}
        return
    assert customer not in flagged(result)
    assert not counted(result)
    rejected = {m["rejected"] for m in recalled(result) if m["rejected"] != "not_a_pattern"}
    assert rejected == {"unknown_signer" if case == "not_trusted" else "withdrawn"}
    assert numbers(result) == numbers(replay(world, detector(FakeMeko(), "bank-b"), split(world)[1]))


def test_a_withdrawal_reaches_an_open_case_and_scores_it_again(world: World) -> None:
    """The pattern comes out of the case at the case's next event, and the case then has the score that it has
    without the pattern."""
    customer, a, text, metadata = genuine_steps_signed_by_a(world)
    fake = FakeMeko()
    asyncio.run(plant(fake, text, metadata))
    a.gateways = gateways(fake, "bank-a")
    memory = detector(fake, "bank-b")
    b = pipeline(world, memory)
    without = {
        d["event_id"]: d for d in replay(world, detector(FakeMeko(), "bank-b"), split(world)[1]).decisions
    }

    async def run() -> int:
        flagged_at = None
        for event in split(world)[1]:
            await b.handle(event)
            mine = event["account_id"] == customer
            if mine and flagged_at is None and b.decisions[-1]["score"] >= CUTOFF:
                flagged_at = len(b.decisions)
                await a.withdraw(Withdrawal("confirmed-9", epoch(event["ts"])))
        assert flagged_at is not None
        return flagged_at

    flagged_at = asyncio.run(run())
    after = [d for d in b.decisions[flagged_at:] if d["account_id"] == customer]
    assert after
    assert [d["score"] for d in after] == [without[d["event_id"]]["score"] for d in after]
    [revision] = b.revisions  # type: ignore[attr-defined]
    assert revision["event_id"] == after[0]["event_id"]
    assert revision["score_before"] >= CUTOFF > revision["score"]
    [lost] = revision["patterns"]
    assert (lost["rejected"], lost["withdrawn"]["by"]) == ("withdrawn", "bank-a")


class Impressed(RulesAgent):
    """As a model agent might: it rates the risk higher when it is told that a confirmed pattern counts."""

    async def observe(self, view: CaseView) -> Observation:
        seen = await super().observe(view)
        return seen.model_copy(update={"risk": 99}) if view.patterns and seen.risk else seen


@pytest.mark.parametrize("why", ["withdrawn", "withdrawals_unread"])
def test_a_quiet_event_does_not_leave_a_case_with_what_the_pattern_made_of_it(
    world: World, why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next event says nothing new, so no search and no update follows. The agents are asked again all the
    same, without the pattern."""
    customer, a, text, metadata = genuine_steps_signed_by_a(world)
    fake = FakeMeko()
    asyncio.run(plant(fake, text, metadata))
    a.gateways = gateways(fake, "bank-a")
    b = pipeline(world, detector(fake, "bank-b"))
    b.agents = {channel: Impressed(channel) for channel in CHANNELS}
    own = [e for e in world.events if e["account_id"] == customer]

    async def run() -> tuple[int, int]:
        for event in split(world)[1]:
            await b.handle(event)
            case = b.cases.get(customer)
            if event["account_id"] == customer and case is not None and case.patterns:
                break
        before, updates = b.decisions[-1]["score"], len(b.traces)
        if why == "withdrawn":
            await a.withdraw(Withdrawal("confirmed-9", epoch(event["ts"])))
        else:
            monkeypatch.setattr(fake, "_memory_get_all", refuse)
        ts = datetime.fromtimestamp(epoch(event["ts"]) + 60, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        candidates = ({**e, "event_id": "ev-quiet", "ts": ts} for e in own)
        await b.handle(next(e for e in candidates if not deepcopy(b.features).observe(e)))
        assert len(b.traces) == updates  # it was a quiet event
        return before, b.decisions[-1]["score"]

    before, after = asyncio.run(run())
    assert before >= CUTOFF > after
    assert b.revisions[0]["patterns"][0]["rejected"] == why  # type: ignore[attr-defined]


def test_a_withdrawn_confirmation_takes_its_exact_identifiers_with_it() -> None:
    world = read_world(105)
    fake = FakeMeko()
    a = first(world, fake)
    by = {name: {p for p, n in a._indicators.items() if n == name} for name in a.patterns}
    assert by["pattern-1"]
    assert asyncio.run(a.withdraw(Withdrawal("confirmed-1", 1_800_000_000)))
    assert "pattern-1" not in a._indicators.values()
    # An identifier that another confirmation holds too stays, under that one's name.
    again = {p for p in by["pattern-1"] if p in a._indicators}
    held = {p for name in ("pattern-2", "pattern-3") for p in a.patterns[name].indicators}
    assert again == by["pattern-1"] & held
    assert len(a.patterns) == 3  # so no later pattern gets an old number


def test_confirmations_and_withdrawals_are_delivered_in_the_order_of_time(world: World) -> None:
    fake = FakeMeko()
    items = feed(world)
    back = Withdrawal("confirmed-2", items[1].confirmed_at)  # in the same second: the confirmation first
    memory = detector(fake, "bank-a")
    result = replay(world, memory, world.events, items, [back])
    assert [w["pattern_id"] for w in result.stats["exchange"]["withdrawn"]] == ["pattern-2"]
    assert "pattern-2" not in counted(result)
    writes = [a for t, a in fake.calls if t == "memory_add" and a["datapack_id"] == PATTERNS]
    assert [a["text"].split(" ")[0] for a in writes] == ["confirmed"] * 2 + [
        "rta-withdrawn-pattern/v1",
        "confirmed",
    ]


# ----- an outage ----------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["error", "incomplete"])
def test_without_the_list_of_withdrawals_no_recalled_pattern_counts(
    world: World, how: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeMeko()
    first(world, fake)
    whole = fake._memory_get_all

    def broken(args: dict[str, Any]) -> dict[str, Any]:
        if how == "error":
            raise MekoError("memory_get_all", "internal error")
        page = whole(args)
        return {**page, "memories": page["memories"][1:]}

    monkeypatch.setattr(fake, "_memory_get_all", broken)
    result = replay(world, detector(fake, "bank-b"), split(world)[1])
    assert not counted(result)
    assert {m["rejected"] for m in recalled(result)} == {"withdrawals_unread"}
    assert result.stats["exchange"]["listings_unread"] == result.stats["exchange"]["listings"] > 0
    # ... and it decides as on the same Meko without taking patterns, like the detector of the study.
    today = FakeMeko()
    replay(world, SharedMemory(MemoryMode.PATTERNS, gateways(today, "one")), split(world)[0], feed(world))
    without = replay(world, SharedMemory(MemoryMode.PATTERNS, gateways(today, "two")), split(world)[1])
    assert numbers(result) == numbers(without)


def test_after_a_short_outage_the_patterns_count_again(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeMeko()
    first(world, fake)
    whole, calls = fake._memory_get_all, []

    def flaky(args: dict[str, Any]) -> dict[str, Any]:
        calls.append(args)
        if len(calls) % 2:
            raise MekoError("memory_get_all", "internal error")
        return whole(args)

    monkeypatch.setattr(fake, "_memory_get_all", flaky)
    result = replay(world, detector(fake, "bank-b"), split(world)[1])
    assert counted(result)
    revisions = result.stats["exchange"]["revisions"]
    assert {p["rejected"] for r in revisions for p in r["patterns"]} == {"withdrawals_unread"}


def test_a_memory_deleted_while_the_pages_are_read_hides_no_withdrawal() -> None:
    """The rows move up by one, so the second page leaves one out and still has the right number of rows."""
    fake = FakeMeko()
    a = detector(fake, "bank-a")
    a.exchange.confirming = (0, ())
    a.exchange.sign("confirmed-1", "t", {"pattern_id": "pattern-1", "signals": [], "steps": []})
    asyncio.run(plant(fake, "older", {}))
    assert asyncio.run(a.withdraw(Withdrawal("confirmed-1", 5)))
    for n in range(100):  # newest first, so the withdrawal is the first row of the second page
        asyncio.run(plant(fake, f"filler {n}", {}))
    whole, deleted = fake._memory_get_all, []

    def page(args: dict[str, Any]) -> dict[str, Any]:
        found = whole(args)
        if not deleted:
            deleted.append(fake.memories[PATTERNS].pop(found["memories"][0]["id"]))
        return found

    fake._memory_get_all = page  # type: ignore[method-assign]
    b = detector(fake, "bank-b")
    asyncio.run(b.refresh(1))
    assert (b.unread, b.exchange.unread, len(b.exchange.withdrawn)) == (1, True, 0)
    asyncio.run(b.refresh(1))
    assert (b.unread, b.exchange.unread, len(b.exchange.withdrawn)) == (1, False, 1)


@pytest.mark.parametrize("how", ["quota", "in_doubt"])
def test_a_withdrawal_that_did_not_reach_meko_is_said_and_sent_again(world: World, how: str) -> None:
    fake = FakeMeko(quota={"memory_add": 0} if how == "quota" else {})
    a = detector(fake, "bank-a")
    a.exchange.confirming = (0, ())
    a.exchange.sign("confirmed-1", "t", {"pattern_id": "pattern-1", "signals": [], "steps": []})
    b = ExchangePipeline(world.accounts, make_agents("rules"), a, [], run_id="bank-a")
    whole = fake._memory_add

    def lost(_args: dict[str, Any]) -> dict[str, Any]:
        raise TransportFailed("memory_add", "timeout")

    if how == "in_doubt":
        fake._memory_add = lost  # type: ignore[method-assign]
    assert not asyncio.run(a.withdraw(Withdrawal("confirmed-1", 5)))
    assert a.exchange.standing("pattern-1") == "withdrawn"  # here it counts no more all the same
    assert b.summary()["withdrawals_not_in_meko"] == ["pattern-1"]
    fake.quota, fake._memory_add = {}, whole  # type: ignore[method-assign]
    if how == "quota":  # a gateway that ran out of quota calls Meko no more: somebody has to open a new one
        a.gateways = gateways(fake, "bank-a")
    asyncio.run(a.refresh(10))
    assert b.summary()["withdrawals_not_in_meko"] == []
    assert len(fake.memories[PATTERNS]) == 1
    other = detector(fake, "bank-b")
    asyncio.run(other.refresh(10))
    assert len(other.exchange.withdrawn) == 1


# ----- a withdrawn pattern hides no other -----------------------------------------------------------


def test_withdrawn_patterns_their_copies_and_withdrawals_take_no_place_in_a_search(world: World) -> None:
    """Without looking past them, one withdrawn pattern, a copy and the statement could fill all three."""
    clean, fake = FakeMeko(), FakeMeko()
    first(world, clean)
    first(world, fake)
    customer, a, text, metadata = genuine_steps_signed_by_a(world)
    a.gateways = gateways(fake, "bank-a")
    for _ in range(4):
        asyncio.run(plant(fake, text, metadata))
    assert asyncio.run(a.withdraw(Withdrawal("confirmed-9", 1)))
    b = detector(fake, "bank-b")
    result = replay(world, b, split(world)[1])
    assert b.more >= 4  # every copy was looked past
    assert customer not in flagged(result)
    assert numbers(result) == numbers(replay(world, detector(clean, "bank-b"), split(world)[1]))
    assert "withdrawn" in {m.get("rejected") for m in recalled(result)}
    for line in result.traces:
        reasons = [m.get("rejected") for m in line["memories_used"] if m["pack"] == "patterns"]
        assert len([why for why in reasons if why not in ("withdrawn", "not_a_pattern")]) <= 3


def test_patterns_of_a_signer_who_is_not_trusted_hide_no_other(world: World) -> None:
    clean, fake = FakeMeko(), FakeMeko()
    first(world, clean)
    first(world, fake)
    _, _, text, metadata = genuine_steps_signed_by_a(world)
    key, public = new_key()
    stranger = Exchange(PATTERNS, "stranger", "rta-decider", key, {"stranger": public})
    stranger.confirming = (0, ())
    content = {
        k: v for k, v in json.loads(metadata["signed"]).items() if k in ("pattern_id", "signals", "steps")
    }
    for n in range(4):
        content["pattern_id"] = f"pattern-{n + 1}"
        asyncio.run(plant(fake, text, stranger.sign(f"confirmed-{n + 1}", text, content)))
    b = detector(fake, "bank-b")
    result = replay(world, b, split(world)[1])
    assert b.more == 4
    assert numbers(result) == numbers(replay(world, detector(clean, "bank-b"), split(world)[1]))
    assert "unknown_signer" in {m.get("rejected") for m in recalled(result)}


@pytest.mark.parametrize("missed", [0, 21])
def test_a_withdrawal_of_an_earlier_run_waits_and_its_pattern_never_counts(world: World, missed: int) -> None:
    """The analyst speaks before any search has returned the pattern. ``missed``: so many searches return
    nothing, so that the first one that returns it is on a case that the pattern matches."""
    fake = FakeMeko()
    first(world, fake)
    after = split(world)[1]
    start = epoch(after[0]["ts"])
    memory = detector(fake, "bank-a", "later")
    search, asked = memory.gateways["decider"].recall_pattern_candidates, []

    async def later(question: str, limit: int) -> Recall:
        asked.append(question)
        return await search(question, limit) if len(asked) > missed else Recall((), False)

    memory.gateways["decider"].recall_pattern_candidates = later  # type: ignore[method-assign]
    names = [f"confirmed-{n}" for n in (1, 2, 3, 99)]  # nobody ever signed for the last one
    b = ExchangePipeline(
        world.accounts, make_agents("rules"), memory, [], run_id="later", cutoff=CUTOFF,
        withdrawals=[Withdrawal(name, start, run="bank-a") for name in names],
    )  # fmt: skip
    result = asyncio.run(b.run(json.loads(json.dumps(after))))
    said = result.stats["exchange"]
    assert len(asked) > missed
    assert "confirmed-99" in said["withdrawals_waiting"]
    assert said["withdrawn"]
    assert len(said["withdrawn"]) + len(said["withdrawals_waiting"]) == 4
    assert not counted(result)
    # Without the withdrawals one of them does count.
    clean = FakeMeko()
    first(world, clean)
    assert counted(replay(world, detector(clean, "bank-a", "control"), after))


def test_a_withdrawal_for_nothing_that_this_run_signed_is_an_error(world: World) -> None:
    b = ExchangePipeline(
        world.accounts, make_agents("rules"), detector(FakeMeko(), "bank-a"), [], run_id="bank-a",
        withdrawals=[Withdrawal("confirmed-7", 1)],
    )  # fmt: skip
    with pytest.raises(ValueError, match="knows no pattern that it signed for that confirmation"):
        asyncio.run(b.run(json.loads(json.dumps(world.events[:1]))))


# ----- the switch ----------------------------------------------------------------------------------


def test_the_mode_refuses_what_does_not_know_a_withdrawal(world: World) -> None:
    from rta.detect.pattern_cards import attach_cards
    from rta.detect.retrieval_gaps import attach_gaps
    from rta.detect.shared_identifiers import attach_identifiers
    from rta.detect.shared_patterns import attach_shared

    memory = detector(FakeMeko(), "bank-a")
    curator = {"curator": MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id="rta-curator", run_id="one")}
    for attach in (
        lambda: attach_cards(memory, curator),
        lambda: attach_gaps(memory, curator),
        lambda: attach_shared(memory, b"k" * 32),
        lambda: attach_identifiers(memory, None, "world", b"k" * 32),  # type: ignore[arg-type]
    ):
        with pytest.raises(ValueError, match=r"do not go together|need memory 'patterns'"):
            attach()
    with pytest.raises(ValueError, match="does not go together with complete decision turns or asking first"):
        ExchangePipeline(world.accounts, make_agents("rules"), memory, [], run_id="r", ask=AskFirst())
    with pytest.raises(ValueError, match="needs a run id"):
        exchange_memory(
            {"decider": MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id="x")}, KEYS["bank-a"][0], TRUST
        )
    with pytest.raises(ValueError, match="RTA_EXCHANGE_KEY"):
        exchange_memory(gateways(FakeMeko(), "one"))
