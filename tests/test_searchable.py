"""Time-to-searchable bookkeeping (rta.detect.searchable), on FakeMeko with a fake clock: no live
Meko call, no quota, no model, and no real waiting."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rta.detect import searchable as ts
from rta.detect.searchable import (
    Measurement,
    PollRefused,
    SearchableLog,
    SearchableLogUnreadable,
    Waits,
    WorldShape,
)
from rta.memory import FakeMeko, MemoryGateway, QuotaLedger
from rta.memory.errors import BudgetExceeded, ConnectFailed, MekoError, RateLimited, TransportFailed
from rta.memory.factory import FAKE_DATAPACKS

START = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
TEXT = "login from new device in another country"


class Clock:
    """A clock that only moves when the code sleeps (or a test moves it)."""

    def __init__(self, at: datetime = START) -> None:
        self.at = at
        self.slept: list[float] = []

    def __call__(self) -> datetime:
        return self.at

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.at += timedelta(seconds=seconds)


class _NoWait:
    async def acquire(self) -> None:
        return None


def gateway(tmp_path: Path, clock: Clock, fake: FakeMeko | None = None, **ledger_options) -> MemoryGateway:
    """A measurement gateway on FakeMeko that meters its calls (as live Meko's does), with a
    private ledger, and the fake clock for its send times and retry waits."""
    fake = fake or FakeMeko()
    fake.spends_quota = True
    return MemoryGateway(
        fake, FAKE_DATAPACKS, agent_id="rta-measure", run_id="run-1-measure", throttle=_NoWait(),
        ledger=QuotaLedger(tmp_path / "ledger.jsonl", clock=clock, **ledger_options), clock=clock,
        sleep=clock.sleep, retry_after=60,
    )  # fmt: skip


def new_log(tmp_path: Path) -> SearchableLog:
    return SearchableLog(tmp_path / ts.SEARCHABLE_LOG)


def lines(log: SearchableLog) -> list[dict]:
    if not log.path.exists():
        return []
    return [json.loads(line) for line in log.path.read_text("utf-8").splitlines()]


def polls(log: SearchableLog) -> list[dict]:
    return [line for line in lines(log) if line["event"] == "poll"]


def run(coro):
    return asyncio.run(coro)


def measure_write(gw, log, clock, key="w-1", text=TEXT):
    return run(ts.measure_write(gw, log, "run-1", "signals", key, text, clock(), top_k=10, clock=clock,
                                sleep=clock.sleep))  # fmt: skip


def measure_turn(gw, log, clock, before=frozenset(), key="t-1"):
    return run(ts.measure_turn(gw, log, "run-1", key, before, clock(), top_k=10, clock=clock,
                               sleep=clock.sleep))  # fmt: skip


def limited(*args):
    raise RateLimited("memory_search", "Meko error PAT_RATE_LIMITED", "PAT_RATE_LIMITED")


def bad_request(*args):
    raise MekoError("memory_search", "Meko error BAD_REQUEST", "BAD_REQUEST")


def test_the_schedule_and_its_waits():
    assert ts.SCHEDULE == (5, 15, 35, 75, 155, 315, 600)
    assert ts.WAITS == (5, 10, 20, 40, 80, 160, 285)


@pytest.mark.parametrize(
    ("at", "allowed"),
    [
        (datetime(2026, 12, 31, 23, 49, 59, tzinfo=UTC), True),
        (datetime(2026, 12, 31, 23, 50, tzinfo=UTC), False),  # the ledger counts it in January too
        (datetime(2027, 1, 15, tzinfo=UTC), False),
        (datetime(2027, 2, 1, 0, 9, tzinfo=UTC), False),  # still counted in January
        (datetime(2027, 2, 1, 0, 10, tzinfo=UTC), True),
    ],
)
def test_no_poll_in_the_named_month(at, allowed):
    assert ts.polls_allowed(at) is allowed


def test_the_worst_case_counts_every_call_five_times():
    world = WorldShape(writes={"signals": 150, "patterns": 30}, turns=40)
    s, m = 20, 10
    pages = -(-(150 + m * 40) // 100)  # 6 pages: every write and M memories per turn
    worst = ts.worst_case(world, s, m)
    searches = 7 * 20 + 20 * 7 * m  # writes, then every turn memory at every poll
    gets = (20 * 8 + 1) * pages  # listings before each turn, at each poll, and the final one
    describes = 20 * 7
    assert worst == {"memory_search": 5 * (searches + gets + describes), "context_search": 5 * 7 * 20}
    # A tool the isolated test showed Meko does not meter counts in no bucket.
    unmetered = ts.worst_case(world, s, m, unmetered={"memory_get_all", "datapack_describe"})
    assert unmetered["memory_search"] == 5 * searches
    with pytest.raises(ValueError, match="only the poll tools"):  # no other tool may be unmetered
        ts.worst_case(world, s, m, unmetered={"memory_search"})


def test_s_is_lowered_until_the_worst_case_fits():
    worlds = [WorldShape(writes={"signals": 150}, turns=40)] * 2
    own = {"memory_search": 500}
    assert ts.fit_sample_size(worlds, 10, {"memory_search": 10**6}, own) == 20
    roomy = ts.fit_sample_size(worlds, 10, {"memory_search": 20000}, own)
    assert 0 < roomy < 20
    assert ts.fits(worlds, roomy, 10, {"memory_search": 20000}, own)
    assert not ts.fits(worlds, roomy + 1, 10, {"memory_search": 20000}, own)
    assert ts.fit_sample_size(worlds, 10, {"memory_search": 400}, own) == 0  # no polls: waits only
    with pytest.raises(ValueError, match="M at least 10"):
        ts.worst_case(worlds[0], 5, 3)


def test_the_measurement_needs_a_metering_gateway(tmp_path):
    clock = Clock()
    plain = MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id="rta-measure", run_id="m")
    with pytest.raises(ValueError, match="meters its calls"):
        measure_write(plain, new_log(tmp_path), clock)


def test_a_write_is_found_at_the_first_poll_on_fakemeko(tmp_path):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    item = measure_write(gw, log, clock)
    assert item.status == "found"
    assert item.seconds == 5
    assert clock.slept == [5]
    assert log.longest() == 5
    assert log.wait_seconds() == 10
    searches = [p for p in polls(log) if p["tool"] == "memory_search"]
    assert [(p["attempt"], p["outcome"], p["metered"]) for p in searches] == [(1, "answered", True)]


def test_the_time_is_the_actual_send_after_a_retry(tmp_path, monkeypatch):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    original, seen = FakeMeko._memory_search, {"n": 0}

    def once(self, args):
        seen["n"] += 1
        return limited() if seen["n"] == 1 else original(self, args)

    monkeypatch.setattr(FakeMeko, "_memory_search", once)
    item = measure_write(gw, log, clock)
    assert item.status == "found"
    assert item.seconds == 65  # sent at 5 s, refused, sent again 60 s later and found then
    searches = [p for p in polls(log) if p["tool"] == "memory_search"]
    assert [(p["attempt"], p["outcome"]) for p in searches] == [(1, "rate_limited"), (2, "answered")]


def test_a_write_never_found_is_polled_seven_times_and_fails_the_assumption(tmp_path):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    item = measure_write(gw, log, clock, key="never-written", text="nothing like it")
    assert item.status == "not_found"
    assert clock.slept == list(ts.WAITS)
    assert clock() == START + timedelta(seconds=600)
    assert len([p for p in polls(log) if p["tool"] == "memory_search"]) == 7
    assert log.assumption_failed()


def test_no_attempt_is_sent_in_the_named_month(tmp_path):
    clock = Clock(datetime(2026, 12, 31, 23, 49, 50, tzinfo=UTC))
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    item = measure_write(gw, log, clock, key="w-x", text="text")
    assert item.status == "stopped"  # its write needs a wait like an unmeasured one
    sent = [p for p in polls(log) if p["sent_at"] is not None]
    assert sent
    assert all(p["sent_at"] < "2026-12-31T23:50" for p in sent)
    assert not log.assumption_failed()
    ledger = QuotaLedger(tmp_path / "ledger.jsonl", clock=clock)
    assert ledger.used("memory_search") == 1  # nothing reserved at 23:50


def test_a_retry_that_would_cross_into_the_named_month_is_not_sent(tmp_path, monkeypatch):
    clock = Clock(datetime(2026, 12, 31, 23, 49, 20, tzinfo=UTC))
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    monkeypatch.setattr(FakeMeko, "_memory_search", lambda self, args: limited())
    item = measure_write(gw, log, clock, key="w-x", text="text")  # sent at 23:49:25, retry at 23:50:25
    assert item.status == "stopped"
    searches = [p for p in polls(log) if p["tool"] == "memory_search"]
    assert [(p["outcome"], p["sent_at"] is None) for p in searches] == [
        ("rate_limited", False),
        ("ledger_refused", True),
    ]


@pytest.mark.parametrize("failure", ["degraded", "meko_error", "rate_limited_twice"])
def test_a_refused_poll_is_an_infrastructure_failure(tmp_path, monkeypatch, failure):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    if failure == "degraded":
        gw.degraded = "ledger: test"
    else:
        refusal = bad_request if failure == "meko_error" else limited
        monkeypatch.setattr(FakeMeko, "_memory_search", lambda self, args: refusal())
    with pytest.raises(PollRefused):
        measure_write(gw, log, clock, key="k", text="t")
    assert polls(log)  # the refusal is logged, attempt by attempt


def test_a_turn_s_memories_are_listed_and_searched(tmp_path):
    clock = Clock()
    gw, log = gateway(tmp_path, clock, FakeMeko(verbatim_extraction=True)), new_log(tmp_path)
    before = run(ts.take_listing(gw, log, "run-1", "t-1", clock))
    assert before == frozenset()
    run(gw.log_turn("case 7: device fingerprint reused across accounts", "escalate", seed="t-1"))
    result = measure_turn(gw, log, clock, before)
    assert result.measurement.status == "found"
    assert result.measurement.memories == 1
    assert result.measurement.seconds == 5
    assert len(result.listing) == 1
    assert clock.slept == list(ts.WAITS)  # listing continues to the seventh poll
    assert log.largest_turn() == 1


def test_a_turn_lists_only_when_the_count_changed(tmp_path):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.log_turn("nothing durable", "ok", seed="t-1"))
    measure_turn(gw, log, clock)
    tools = [p["tool"] for p in polls(log) if p["tool"] in ("datapack_describe", "memory_get_all")]
    assert tools == ["datapack_describe"] * 7  # the count never changed from the listing before the turn


def test_a_turn_with_no_memory_is_non_extracting(tmp_path):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)  # FakeMeko extracts nothing by default
    run(gw.log_turn("nothing durable", "ok", seed="t-1"))
    result = measure_turn(gw, log, clock)
    assert result.measurement.status == "non_extracting"
    assert log.longest() is None  # not in the maximum
    assert not log.assumption_failed()
    assert log.assumption_failed(final=True)  # no live tuning run measured at all
    assert log.report(final=True)["assumption_failed"]
    assert not log.report()["assumption_failed"]


def test_a_turn_memory_never_found_fails_the_assumption(tmp_path, monkeypatch):
    clock = Clock()
    gw, log = gateway(tmp_path, clock, FakeMeko(verbatim_extraction=True)), new_log(tmp_path)
    run(gw.log_turn("case 9: payee reused", "escalate", seed="t-1"))
    original = FakeMeko._memory_search
    monkeypatch.setattr(
        FakeMeko, "_memory_search", lambda self, args: {**original(self, args), "results": []}
    )
    result = measure_turn(gw, log, clock)
    assert result.measurement.status == "not_found"
    assert log.assumption_failed()


def test_a_failed_turn_keeps_its_memory_count(tmp_path, monkeypatch):
    clock = Clock()
    gw, log = gateway(tmp_path, clock, FakeMeko(verbatim_extraction=True)), new_log(tmp_path)
    for i in range(12):
        run(gw.log_turn(f"case {i}: a durable fact", "escalate", seed=f"t-{i}"))
    monkeypatch.setattr(FakeMeko, "_memory_search", lambda self, args: bad_request())
    with pytest.raises(PollRefused):
        measure_turn(gw, log, clock)
    assert log.largest_turn() == 12  # logged as soon as the listing found them


def test_a_turn_stops_at_the_named_month(tmp_path):
    clock = Clock(datetime(2026, 12, 31, 23, 49, 30, tzinfo=UTC))
    gw, log = gateway(tmp_path, clock, FakeMeko(verbatim_extraction=True)), new_log(tmp_path)
    run(gw.log_turn("case 9: payee reused", "escalate", seed="t-1"))
    result = measure_turn(gw, log, clock)
    assert result.measurement.status == "stopped"
    assert all(p["sent_at"] is None or p["sent_at"] < "2026-12-31T23:50" for p in polls(log))


def test_a_listing_logs_every_page(tmp_path):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    for i in range(150):
        run(gw.write_signal(f"w-{i}", f"signal number {i}"))
    listing = run(ts.take_listing(gw, log, "run-1", "t-1", clock))
    assert len(listing) == 150
    assert len([p for p in polls(log) if p["tool"] == "memory_get_all"]) == 2


def test_late_memories_are_logged_and_fail_the_assumption(tmp_path):
    log = new_log(tmp_path)
    late = ts.late_memories(log, "run-1", frozenset({"a"}), frozenset({"a", "b", "w"}), written=["w"])
    assert late == ["b"]
    assert log.assumption_failed()


def test_the_waits_and_the_settle_time(tmp_path):
    clock = Clock()
    log = new_log(tmp_path)
    waits = Waits(log, "run-1", clock=clock, sleep=clock.sleep)
    assert run(waits.before_read()) == 0  # nothing needs a wait yet
    waits.needs_wait(clock())  # an unmeasured write
    assert run(waits.before_read()) == 600  # 10 minutes before the first measurement
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 40.0, 0))
    waits.mark(Measurement("run-1", "write", "w2", "signals", "found", 40.0, 0), clock())  # found: no wait
    assert run(waits.before_read()) == 0
    # The last wait (600 s) is longer than twice the longest time (80 s): the settle time is 600 (L11).
    assert log.settle_time() == 600
    waits.mark(Measurement("run-1", "write", "w3", "signals", "not_found", None, 0), clock())
    assert run(waits.before_read()) == 80  # twice the longest so far
    assert log.settle_time() == 80


def test_a_wait_the_hold_used_up_is_logged(tmp_path):
    clock = Clock()
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 5.0, 0))
    waits = Waits(log, "run-1", clock=clock, sleep=clock.sleep)
    waits.needs_wait(clock())
    clock.at += timedelta(seconds=30)  # the replay was held for a later measurement
    assert run(waits.before_read()) == 0
    (wait,) = [line for line in lines(log) if line["event"] == "wait"]
    assert (wait["seconds"], wait["slept"]) == (10, 0)
    assert log.settle_time() == 10
    assert run(waits.before_read()) == 0
    assert len([line for line in lines(log) if line["event"] == "wait"]) == 1  # once per mark


def test_the_log_keeps_every_run_and_fails_closed(tmp_path):
    log = new_log(tmp_path)
    log.sample("run-1", "seed-0/memory-patterns/rules/live", 20, 10)
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 15.0, 0))
    log.sample("run-2", "seed-0/memory-patterns/rules/live", 20, 10)  # a repeat: run-1 is kept
    log.measured(Measurement("run-2", "turn", "t", "signals", "found", 155.0, 3))
    report = log.report()
    assert report["measured"] == {"run-1": {"signals": 1}, "run-2": {"turns": 1}}
    assert report["longest_seconds"] == 155
    assert set(report["samples"]) == {"run-1", "run-2"}
    with log.path.open("a") as handle:
        handle.write(json.dumps({"event": "measured", "run": "run-3", "status": "maybe"}) + "\n")
    with pytest.raises(SearchableLogUnreadable):
        log.report()


def test_the_ledger_refuses_an_attempt_that_would_count_in_a_refused_month(tmp_path):
    at = {"now": datetime(2026, 12, 31, 23, 49, 59, 999000, tzinfo=UTC)}
    ledger = QuotaLedger(
        tmp_path / "ledger.jsonl", clock=lambda: at["now"], refuse_months=frozenset({"2027-01"})
    )
    ledger.reserve("memory_search")  # 23:49:59.999 counts in December only
    at["now"] += timedelta(milliseconds=2)  # 23:50:00.001: it would count in January too
    with pytest.raises(BudgetExceeded, match="named-month"):
        ledger.reserve("memory_search")
    records = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text("utf-8").splitlines()]
    assert len(records) == 1
    assert "also" not in records[0]


def test_a_slow_reservation_after_the_guard_is_not_sent_in_the_named_month(tmp_path, monkeypatch):
    clock = Clock(datetime(2026, 12, 31, 23, 49, 54, 999000, tzinfo=UTC))
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    original = QuotaLedger._reserve

    def slow(self, tool, bucket):  # 2 ms pass between the throttle's check and the reservation
        clock.at += timedelta(milliseconds=2)
        return original(self, tool, bucket)

    monkeypatch.setattr(QuotaLedger, "_reserve", slow)
    item = measure_write(gw, log, clock, key="w-x", text="text")  # the guard passes at 23:49:59.999
    assert item.status == "stopped"
    path = tmp_path / "ledger.jsonl"
    records = [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []
    assert not any(record.get("also") == "2027-01" for record in records)
    assert all(p["sent_at"] is None or p["sent_at"] < "2026-12-31T23:50" for p in polls(log))
    # Later polls through that gateway stop too, instead of failing as refused.
    assert measure_write(gw, log, clock, key="w-y", text="text").status == "stopped"


def test_s_is_the_same_for_a_list_and_an_iterator_of_unmetered_tools():
    worlds = [WorldShape(writes={"signals": 0}, turns=20)]
    tools = ["memory_get_all", "datapack_describe"]
    balance = {"memory_search": 6650}
    assert ts.fit_sample_size(worlds, 10, balance, {}, unmetered=iter(tools)) == ts.fit_sample_size(
        worlds, 10, balance, {}, unmetered=tools
    )


CUTOFF = datetime(2026, 12, 31, 23, 50, tzinfo=UTC)


def ledger_records(tmp_path: Path) -> list[dict]:
    path = tmp_path / "ledger.jsonl"
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []


def test_a_refused_month_comes_before_every_cap(tmp_path):
    at = {"now": datetime(2026, 12, 31, 23, 49, 59, tzinfo=UTC)}
    ledger = QuotaLedger(
        tmp_path / "ledger.jsonl", clock=lambda: at["now"], monthly_caps={"memory_search": 1},
        refuse_months=frozenset({"2027-01"}),
    )  # fmt: skip
    ledger.reserve("memory_search")  # December's cap is now used up
    ledger.mark_exhausted("memory_search")  # and Meko said so
    at["now"] = CUTOFF + timedelta(seconds=5)
    for step in (ledger.check, ledger.reserve):
        with pytest.raises(BudgetExceeded) as refused:
            step("memory_search")
        assert refused.value.scope == "named-month"


def test_an_exhausted_cap_at_the_cutoff_ends_as_stopped(tmp_path):
    clock = Clock(datetime(2026, 12, 31, 23, 49, 50, tzinfo=UTC))
    gw, log = gateway(tmp_path, clock, monthly_caps={"memory_search": 1}), new_log(tmp_path)
    item = measure_write(gw, log, clock, key="w-x", text="text")  # polls at 23:49:55, then 23:50:05
    assert item.status == "stopped"  # not PollRefused, though December's cap is used up too


@pytest.mark.parametrize("tool", ["datapack_describe", "memory_get_all"])
def test_the_ledger_refuses_an_unmetered_tool_in_a_refused_month_without_recording_it(tmp_path, tool):
    at = {"now": CUTOFF - timedelta(milliseconds=1)}
    ledger = QuotaLedger(
        tmp_path / "ledger.jsonl", clock=lambda: at["now"], unmetered=frozenset({tool}),
        refuse_months=frozenset({"2027-01"}),
    )  # fmt: skip
    assert ledger.reserve(tool) is None
    ledger.check(tool)
    at["now"] = CUTOFF + timedelta(milliseconds=1)
    for step in (ledger.check, ledger.reserve):
        with pytest.raises(BudgetExceeded) as refused:
            step(tool)
        assert (refused.value.scope, refused.value.bucket) == ("named-month", "memory_search")
    assert ledger_records(tmp_path) == []  # no quota charged


def _jump_at_the_ledger(monkeypatch, clock: Clock, tool: str, nth: int) -> None:
    """The ``nth`` ledger reservation of ``tool`` (metered or not) passes at 23:49:59.999, and the
    call reaches the transport at 23:50:00.001: only the check at the send can stop it."""
    original, seen = QuotaLedger.reserve, {"n": 0}

    def reserve(self, name):
        if name == tool:
            seen["n"] += 1
            if seen["n"] == nth:
                clock.at = CUTOFF - timedelta(milliseconds=1)
                reservation = original(self, name)
                clock.at = CUTOFF + timedelta(milliseconds=1)
                return reservation
        return original(self, name)

    monkeypatch.setattr(QuotaLedger, "reserve", reserve)


def _close_first(monkeypatch, tool: str) -> None:
    """The first call of ``tool`` finds its session closed before it leaves (ConnectFailed raised
    before the transport's last check, as the live transport does): never sent."""
    original, seen = FakeMeko.call, {"n": 0}

    async def call(self, name, args, *, reservation=None):
        if name == tool:
            seen["n"] += 1
            if seen["n"] == 1:
                raise ConnectFailed("connect", "transport error (closed)")
        return await original(self, name, args, reservation=reservation)

    monkeypatch.setattr(FakeMeko, "call", call)


def _fail_first(monkeypatch, handler: str, failure: BaseException) -> None:
    original, seen = getattr(FakeMeko, handler), {"n": 0}

    def once(self, args):
        seen["n"] += 1
        if seen["n"] == 1:
            raise failure
        return original(self, args)

    monkeypatch.setattr(FakeMeko, handler, once)


# Every way the measurement can send an attempt. Each one passes the ledger at 23:49:59.999 and
# reaches the transport at 23:50:00.001; each must end as stopped, with nothing sent at or after
# 23:50, and an unmetered one with nothing charged.
SEND_PATHS = [
    "write_search_metered",
    "write_context_search_metered",
    "turn_describe_unmetered",
    "turn_describe_metered",
    "listing_unmetered",
    "listing_page_2_unmetered",
    "listing_metered",
    "rate_limit_retry",
    "connect_retry",
    "transport_retry",
    "conversation_create",
]


@pytest.mark.parametrize("path", SEND_PATHS)
def test_every_send_path_is_refused_at_the_send_in_the_named_month(tmp_path, monkeypatch, path):
    clock = Clock(datetime(2026, 12, 31, 23, 40, tzinfo=UTC))
    unmetered = frozenset({"datapack_describe", "memory_get_all"}) if "unmetered" in path else frozenset()
    fake = FakeMeko()
    gw, log = gateway(tmp_path, clock, fake, unmetered=unmetered), new_log(tmp_path)
    if path != "conversation_create":
        run(gw.write_signal("w-0", "an earlier signal"))  # opens the conversations
        run(gw.recall_pattern_candidates("warm up", limit=1))
    if path == "listing_page_2_unmetered":
        for i in range(1, 150):
            run(gw.write_signal(f"w-{i}", f"signal number {i}"))
    calls_before = len(fake.calls)
    pack, tool, nth = "signals", "memory_search", 1
    if path == "write_context_search_metered":
        pack, tool = "patterns", "context_search"
    elif path.startswith("turn_describe"):
        tool = "datapack_describe"
    elif path.startswith("listing"):
        tool, nth = "memory_get_all", 2 if "page_2" in path else 1
    elif path == "rate_limit_retry":
        _fail_first(
            monkeypatch, "_memory_search", RateLimited("memory_search", "Meko error", "PAT_RATE_LIMITED")
        )
        nth = 2
    elif path == "connect_retry":
        _close_first(monkeypatch, "memory_search")
        nth = 2
    elif path == "transport_retry":
        _fail_first(monkeypatch, "_memory_search", TransportFailed("memory_search", "transport error"))
        nth = 2
    elif path == "conversation_create":
        tool = "conversation_create"
    _jump_at_the_ledger(monkeypatch, clock, tool, nth)
    if path.startswith("listing"):
        assert run(ts.take_listing(gw, log, "run-1", "t-1", clock)) is None  # stopped
    elif path.startswith("turn"):
        assert measure_turn(gw, log, clock).measurement.status == "stopped"
    else:
        item = run(ts.measure_write(gw, log, "run-1", pack, "w-x", "text", clock(), top_k=10, clock=clock,
                                    sleep=clock.sleep))  # fmt: skip
        assert item.status == "stopped"
    lines_ = polls(log)
    assert lines_[-1]["sent_at"] is None  # the refused attempt was never sent
    assert lines_[-1]["outcome"] == "aborted"
    assert all(p["sent_at"] is None or p["sent_at"] < "2026-12-31T23:50" for p in lines_)
    # The transport handled no call at or after the cutoff: every call it made is one logged as sent.
    sent = [p for p in lines_ if p["sent_at"] is not None]
    assert len(fake.calls) - calls_before == len(sent)
    if "unmetered" in path:
        assert not [r for r in ledger_records(tmp_path) if r.get("tool") in unmetered]  # nothing charged
    # Every later poll through that gateway stops too.
    assert measure_write(gw, log, clock, key="w-y", text="text").status == "stopped"


class _SlowThrottle:
    """A throttle whose wait carries the attempt from 23:49:59.999 to 23:50:00.001."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock

    async def acquire(self) -> None:
        if self.clock.at == CUTOFF - timedelta(milliseconds=1):
            self.clock.at = CUTOFF + timedelta(milliseconds=1)


@pytest.mark.parametrize("metered", [True, False])
@pytest.mark.parametrize("start", ["throttle_wait", "after_the_cutoff"])
def test_a_turn_poll_at_the_cutoff_ends_as_stopped(tmp_path, metered, start):
    clock = Clock(datetime(2026, 12, 31, 23, 40, tzinfo=UTC))
    unmetered = frozenset() if metered else frozenset({"datapack_describe", "memory_get_all"})
    gw, log = gateway(tmp_path, clock, unmetered=unmetered), new_log(tmp_path)
    run(gw.write_signal("w-0", "an earlier signal"))
    gw.throttle = _SlowThrottle(clock)
    # The first describe passes the ledger's check at 23:49:59.999 and leaves the throttle at
    # 23:50:00.001, or the turn ended after the cutoff.
    ended = CUTOFF - timedelta(seconds=5, milliseconds=1)
    clock.at = ended if start == "throttle_wait" else CUTOFF + timedelta(seconds=1)
    result = run(ts.measure_turn(gw, log, "run-1", "t-1", frozenset(), clock(), top_k=10, clock=clock,
                                 sleep=clock.sleep))  # fmt: skip
    assert result.measurement.status == "stopped"
    assert all(p["sent_at"] is None for p in polls(log))
    if not metered:
        assert not [r for r in ledger_records(tmp_path) if r.get("tool") in unmetered]


def _measure(gw, log, clock, what: str):
    """Run one measurement of ``what`` and return its status ("stopped" for a listing of None)."""
    if what == "write":
        return measure_write(gw, log, clock, key="w-x", text="text").status
    if what == "turn":
        return measure_turn(gw, log, clock).measurement.status
    return "stopped" if run(ts.take_listing(gw, log, "run-1", "t-1", clock)) is None else "listed"


@pytest.mark.parametrize("what", ["write", "turn", "listing"])
def test_a_gateway_degraded_for_another_reason_stops_at_the_cutoff(tmp_path, what):
    clock = Clock(CUTOFF + timedelta(seconds=1))
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    gw.degraded = "ledger: monthly budget for memory_search is used up (2500)"
    assert _measure(gw, log, clock, what) == "stopped"  # not PollRefused: the clock decides
    assert all(p["sent_at"] is None for p in polls(log))


@pytest.mark.parametrize("what", ["write", "turn", "listing"])
def test_a_gateway_degraded_before_the_cutoff_is_still_a_refusal(tmp_path, what):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    gw.degraded = "ledger: monthly budget for memory_search is used up (2500)"
    with pytest.raises(PollRefused):
        _measure(gw, log, clock, what)


HANDLERS = {"write": "_memory_search", "turn": "_datapack_describe", "listing": "_memory_get_all"}


@pytest.mark.parametrize("what", ["write", "turn", "listing"])
@pytest.mark.parametrize("comes_back", ["answer", "meko_error", "degraded"])
def test_a_poll_that_comes_back_after_the_cutoff_ends_as_stopped(tmp_path, monkeypatch, what, comes_back):
    clock = Clock(datetime(2026, 12, 31, 23, 49, 54, tzinfo=UTC))
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-x", "text"))
    # The first poll leaves at 23:49:59 (23:49:54 for the listing) and comes back after the cutoff.
    if what == "listing":
        clock.at = CUTOFF - timedelta(seconds=1)
    handler = HANDLERS[what]
    original = getattr(FakeMeko, handler)

    def slow(self, args):
        clock.at = CUTOFF + timedelta(seconds=1)
        if comes_back == "meko_error":
            raise MekoError("memory_search", "Meko error BAD_REQUEST", "BAD_REQUEST")
        if comes_back == "degraded":
            gw.degraded = "meko: free_tier_limit_reached"
        return original(self, args)

    monkeypatch.setattr(FakeMeko, handler, slow)
    assert _measure(gw, log, clock, what) == "stopped"  # never found, never refused
    (first,) = polls(log)  # nothing else is attempted once it came back
    assert (first["sent_at"], first["month"]) == ("2026-12-31T23:49:59.000+00:00", "2026-12")  # it did leave
    assert [m.status for m in log.measurements()] == ([] if what == "listing" else ["stopped"])


def test_only_attempts_that_left_count_as_sent(tmp_path, monkeypatch):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    # The session closed after the reservation, before the call left (not sent), then the retry
    # was answered.
    _close_first(monkeypatch, "memory_search")
    item = measure_write(gw, log, clock)
    assert item.status == "found"
    searches = [p for p in polls(log) if p["tool"] == "memory_search"]
    assert [(p["outcome"], p["sent_at"] is None, p["month"]) for p in searches] == [
        ("not_sent", True, None),
        ("answered", False, "2026-12"),
    ]
    assert (log.report()["polls"], log.report()["polls_sent"]) == (2, 1)


def test_the_send_time_is_the_last_check_before_the_send(tmp_path, monkeypatch):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    original, seen = FakeMeko.call, {"n": 0}

    async def paused(self, name, args, *, reservation=None):
        if name == "memory_search":
            seen["n"] += 1
            if seen["n"] == 1:
                clock.at += timedelta(seconds=30)  # paused after the gateway stamped the attempt
        return await original(self, name, args, reservation=reservation)

    monkeypatch.setattr(FakeMeko, "call", paused)
    item = measure_write(gw, log, clock)
    assert item.status == "found"
    assert item.seconds == 35  # stamped at 5 s, checked and sent at 35 s
    (search,) = [p for p in polls(log) if p["tool"] == "memory_search"]
    assert search["sent_at"] == (START + timedelta(seconds=35)).isoformat(timespec="milliseconds")
    assert log.wait_seconds() == 70  # twice the actual time


def test_an_expired_reservation_is_not_sent(tmp_path, monkeypatch):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    original, seen = FakeMeko.call, {"n": 0}

    async def expired(self, name, args, *, reservation=None):
        if name == "memory_search":
            seen["n"] += 1
            if seen["n"] == 1:
                reservation.inner = replace(reservation.inner, months=("2026-11",))  # no longer covers
        return await original(self, name, args, reservation=reservation)

    monkeypatch.setattr(FakeMeko, "call", expired)
    item = measure_write(gw, log, clock)
    assert item.status == "found"
    searches = [p for p in polls(log) if p["tool"] == "memory_search"]
    assert [(p["outcome"], p["sent_at"] is None) for p in searches] == [
        ("not_sent", True),
        ("answered", False),
    ]
    assert len([c for c in gw.transport.inner.calls if c[0] == "memory_search"]) == 1


@pytest.mark.parametrize("retried", [False, True])
def test_a_listing_page_refused_before_its_attempt_is_logged(tmp_path, monkeypatch, retried):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    for i in range(101):  # two pages
        run(gw.write_signal(f"w-{i}", f"signal number {i}"))
    used = QuotaLedger(tmp_path / "ledger.jsonl", clock=clock).used("memory_search")
    # Room for the first page alone (with its retry): the gateway refuses the second at its budget
    # check, before it makes an attempt.
    room = used + (2 if retried else 1)
    gw.ledger = replace(gw.ledger, monthly_caps={**gw.ledger.monthly_caps, "memory_search": room})
    first = [("memory_get_all", 1, "answered", False)]
    if retried:
        _fail_first(
            monkeypatch, "_memory_get_all", RateLimited("memory_get_all", "Meko error", "PAT_RATE_LIMITED")
        )
        first = [("memory_get_all", 1, "rate_limited", False), ("memory_get_all", 2, "answered", False)]
    with pytest.raises(PollRefused):
        run(ts.take_listing(gw, log, "run-1", "t-1", clock))
    pages = [(p["tool"], p["attempt"], p["outcome"], p["sent_at"] is None) for p in polls(log)]
    assert pages == [*first, ("memory_get_all", 0, "skipped", True)]


@pytest.mark.parametrize("tail", ["whole_record", "torn_record"])
def test_an_unfinished_last_line_fails_closed_without_losing_it(tmp_path, tail):
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 5.0, 0))
    log.late("run-1", "m-late")  # a failed assumption
    assert log.assumption_failed(final=True)
    data = log.path.read_bytes()
    damaged = data[:-1] if tail == "whole_record" else data[:-10]
    log.path.write_bytes(damaged)
    with pytest.raises(SearchableLogUnreadable):  # read
        log.assumption_failed(final=True)
    with pytest.raises(SearchableLogUnreadable):  # append
        log.measured(Measurement("run-1", "write", "w2", "signals", "found", 5.0, 0))
    assert log.path.read_bytes() == damaged  # nothing cut off, nothing glued on


def test_a_log_that_is_not_utf8_fails_closed(tmp_path):
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 5.0, 0))
    log.path.write_bytes(log.path.read_bytes() + b'{"event": "late", "run": "run-1", "memory": "m\xff"}\n')
    with pytest.raises(SearchableLogUnreadable):
        log.report()


@pytest.mark.parametrize(
    "record",
    [
        {"event": "measured", "kind": "write", "key": "w", "pack": "signals", "status": "found",
         "seconds": float("nan"), "memories": 0},
        {"event": "measured", "kind": "write", "key": "w", "pack": "signals", "status": "found",
         "seconds": float("inf"), "memories": 0},
        {"event": "measured", "kind": "write", "key": "w", "pack": "signals", "status": "found",
         "seconds": True, "memories": 0},
        {"event": "measured", "kind": "write", "key": "w", "pack": "signals", "status": "not_found",
         "seconds": 5, "memories": 0},
        {"event": "measured", "kind": "turn", "key": "t", "pack": "signals", "status": "found",
         "seconds": 5, "memories": -1},
        {"event": "wait", "seconds": float("nan"), "slept": 0, "at": "2026-12-20T12:00:00+00:00"},
        {"event": "wait", "seconds": True, "slept": 0, "at": "2026-12-20T12:00:00+00:00"},
        {"event": "wait", "seconds": 10, "slept": -1, "at": "2026-12-20T12:00:00+00:00"},
        {"event": "poll", "kind": "write", "key": "w", "tool": "memory_search", "attempt": -1,
         "outcome": "answered", "metered": True, "sent_at": None, "month": None},
    ],
)  # fmt: skip
def test_a_record_with_an_invalid_number_fails_closed(tmp_path, record):
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", "write", "w0", "signals", "found", 5.0, 0))
    line = json.dumps({"ts": "2026-12-20T12:00:00Z", "run": "run-1", **record})  # NaN as json writes it
    log.path.write_text(log.path.read_text("utf-8") + line + "\n", "utf-8")
    with pytest.raises(SearchableLogUnreadable):
        log.report()


@pytest.mark.parametrize("seconds", [float("nan"), float("inf"), True, -1.0])
def test_an_invalid_number_is_never_written(tmp_path, seconds):
    log = new_log(tmp_path)
    with pytest.raises(ValueError, match="time in seconds"):
        log.measured(Measurement("run-1", "write", "w", "signals", "found", seconds, 0))
    with pytest.raises(ValueError, match="number of seconds"):
        log.wait("run-1", seconds, 0, START)
    with pytest.raises(ValueError, match="time in seconds"):
        log.measured(Measurement("run-1", "write", "w", "signals", "not_found", 5.0, 0))
    assert not log.path.exists()


VALID = {
    "sample": {"world": "seed-0/memory-patterns/rules/live", "s": 20, "m": 10},
    "poll": {"kind": "write", "key": "w", "tool": "memory_search", "attempt": 1, "outcome": "answered",
             "metered": True, "sent_at": "2026-12-20T12:00:05.000+00:00", "month": "2026-12"},
    "listed": {"key": "t", "memories": 3},
    "measured": {"kind": "turn", "key": "t", "pack": "signals", "status": "found", "seconds": 15.0,
                 "memories": 3},
    "late": {"memory": "m-1"},
    "wait": {"seconds": 600, "slept": 0, "at": "2026-12-20T12:00:00.000+00:00"},
}  # fmt: skip


def _with_line(log: SearchableLog, record: dict) -> None:
    entry = {"ts": "2026-12-20T12:00:00Z", "run": "run-1", **record}
    log.path.parent.mkdir(parents=True, exist_ok=True)
    with log.path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


@pytest.mark.parametrize("event", sorted(VALID))
def test_every_valid_record_is_read(tmp_path, event):
    log = new_log(tmp_path)
    _with_line(log, {"event": event, **VALID[event]})
    log.report()  # no error: the invalid variants below fail for their one fault alone


BROKEN = [
    ("poll", "drop", "tool"),  # the round-10 record: a poll without its tool, outcome, month...
    ("poll", "drop", "outcome"),
    ("poll", "drop", "month"),
    ("poll", "drop", "kind"),
    ("poll", "drop", "key"),
    ("poll", "set", ("tool", "no_such_tool")),
    ("poll", "set", ("outcome", "fine")),
    ("poll", "set", ("month", "2027-01")),  # not the month of its send
    ("poll", "set", ("month", None)),
    ("poll", "set", ("sent_at", "2026-12-20T12:00:05")),  # no offset
    ("poll", "set", ("attempt", -1)),
    ("poll", "set", ("metered", 1)),
    ("poll", "set", ("extra", 1)),
    ("sample", "set", ("s", -1)),
    ("sample", "set", ("s", True)),
    ("sample", "set", ("m", 9)),
    ("sample", "drop", "world"),
    ("listed", "set", ("memories", -1)),
    ("listed", "drop", "key"),
    ("measured", "set", ("kind", "case")),
    ("measured", "set", ("pack", "elsewhere")),
    ("measured", "set", ("pack", "patterns")),  # a turn's memories are in the signals datapack
    ("measured", "drop", "key"),
    ("measured", "set", ("memories", 0)),  # a found turn has memories
    ("poll", "set", ("outcome", "skipped")),  # with a send time
    ("poll", "set", ("outcome", "not_sent")),
    ("poll", "set", ("outcome", "ledger_refused")),
    ("poll", "set", ("attempt", 0)),  # attempt 0 is a skipped call only
    ("late", "set", ("memory", "")),
    ("wait", "set", ("at", "yesterday")),
    ("wait", "drop", "slept"),
    ("wait", "set", ("slept", 601)),  # more than the wait
]


def _broken(event: str, how: str, what) -> dict:
    record = {"event": event, **VALID[event]}
    if how == "drop":
        del record[what]
    else:
        record[what[0]] = what[1]
    return record


@pytest.mark.parametrize(("event", "how", "what"), BROKEN)
def test_an_incomplete_or_inconsistent_record_fails_closed(tmp_path, event, how, what):
    log = new_log(tmp_path)
    _with_line(log, _broken(event, how, what))
    with pytest.raises(SearchableLogUnreadable):
        log.report()


@pytest.mark.parametrize(
    "write",
    [
        lambda log: log.listed("run-1", "t", -1),
        lambda log: log.poll("run-1", "write", "w", "memory_search", -1, None, "answered", True),
        lambda log: log.poll("run-1", "write", "w", "no_such_tool", 1, None, "answered", True),
        lambda log: log.poll("run-1", "write", "w", "memory_search", 1, None, "fine", True),
        lambda log: log.poll("run-1", "case", "w", "memory_search", 1, None, "answered", True),
        lambda log: log.sample("run-1", "seed-0/memory-patterns/rules/live", -1, 10),
        lambda log: log.sample("run-1", "", 20, 10),
        lambda log: log.measured(Measurement("run-1", "case", "w", "signals", "found", 5.0, 0)),
        lambda log: log.measured(Measurement("run-1", "write", "w", "signals", "found", 5.0, 2)),
        lambda log: log.late("run-1", ""),
        lambda log: log.wait("", 10, 0, START),  # no run
    ],
)
def test_a_record_the_reader_would_refuse_is_never_written(tmp_path, write):
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", "write", "w0", "signals", "found", 5.0, 0))
    before = log.path.read_bytes()
    with pytest.raises(ValueError, match="nothing was written"):
        write(log)
    assert log.path.read_bytes() == before
    log.report()  # still readable


@pytest.mark.parametrize(
    ("kind", "status", "memories"),
    [
        ("turn", "found", 0),
        ("turn", "not_found", 0),
        ("turn", "non_extracting", 2),
        ("write", "non_extracting", 0),
        ("write", "not_found", 1),
    ],
)
def test_an_impossible_measurement_is_refused(tmp_path, kind, status, memories):
    log = new_log(tmp_path)
    seconds = 5.0 if status == "found" else None
    with pytest.raises(ValueError, match="nothing was written"):
        log.measured(Measurement("run-1", kind, "k", "signals", status, seconds, memories))
    _with_line(log, {**VALID["measured"], "event": "measured", "kind": kind, "status": status,
                     "seconds": seconds, "memories": memories})  # fmt: skip
    with pytest.raises(SearchableLogUnreadable):
        log.report(final=True)


@pytest.mark.parametrize(("kind", "status", "memories"), [("turn", "stopped", 0), ("turn", "stopped", 4)])
def test_a_stopped_turn_may_have_any_memories_so_far(tmp_path, kind, status, memories):
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", kind, "k", "signals", status, None, memories))
    assert log.largest_turn() == memories


def test_a_skipped_attempt_with_a_send_time_is_refused(tmp_path):
    log = new_log(tmp_path)
    with pytest.raises(ValueError, match="nothing was written"):
        log.poll("run-1", "write", "w", "memory_search", 0, START, "skipped", False)
    with pytest.raises(ValueError, match="nothing was written"):
        log.poll("run-1", "write", "w", "memory_search", 1, None, "answered", True)  # answered, never sent


def test_a_repeated_key_fails_closed(tmp_path):
    log = new_log(tmp_path)
    line = (
        '{"ts": "2026-12-20T12:00:00Z", "event": "measured", "run": "run-1", "kind": "write", "key": "w",'
        ' "pack": "signals", "status": "not_found", "seconds": 5.0, "memories": 0, "status": "found"}'
    )
    log.path.write_text(line + "\n", "utf-8")
    with pytest.raises(SearchableLogUnreadable):
        log.report(final=True)


@pytest.mark.parametrize(
    ("seconds", "wait"),
    [(10**400, 10**400), (1e308, 1e308), (1e14, 1e14), (ts.MAX_SECONDS + 1, ts.MAX_WAIT + 1)],
)
def test_a_time_too_large_fails_closed(tmp_path, seconds, wait):
    log = new_log(tmp_path)
    with pytest.raises(ValueError, match="time in seconds"):
        log.measured(Measurement("run-1", "write", "w", "signals", "found", seconds, 0))
    with pytest.raises(ValueError, match="number of seconds"):
        log.wait("run-1", wait, 0, START)
    assert not log.path.exists()
    for record in (
        {**VALID["measured"], "event": "measured", "seconds": seconds},
        {**VALID["wait"], "event": "wait", "seconds": wait},
    ):
        log.path.unlink(missing_ok=True)
        _with_line(log, record)
        with pytest.raises(SearchableLogUnreadable):
            log.report()


def test_the_longest_time_the_log_takes_keeps_the_waits_finite(tmp_path):
    clock = Clock()
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", "write", "w", "signals", "found", float(ts.MAX_SECONDS), 0))
    assert log.report(final=True)["settle_seconds"] == 2 * ts.MAX_SECONDS
    waits = Waits(log, "run-1", clock=clock, sleep=clock.sleep)
    waits.needs_wait(clock())
    assert run(waits.before_read()) == 2 * ts.MAX_SECONDS  # a timedelta, no overflow


def test_a_wait_never_sleeps_longer_than_itself(tmp_path):
    clock = Clock()
    log = new_log(tmp_path)
    waits = Waits(log, "run-1", clock=clock, sleep=clock.sleep)
    waits.needs_wait(clock() + timedelta(seconds=100))  # the clock went back past the mark
    assert run(waits.before_read()) == ts.FIRST_WAIT
    (wait,) = [line for line in lines(log) if line["event"] == "wait"]
    assert wait["slept"] == wait["seconds"] == ts.FIRST_WAIT


def test_a_wait_with_fractional_milliseconds_is_logged_as_is(tmp_path):
    clock = Clock()
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 5.0004, 0))
    waits = Waits(log, "run-1", clock=clock, sleep=clock.sleep)
    waits.needs_wait(clock())
    assert run(waits.before_read()) == 10.0008  # not rounded up past the wait itself
    (wait,) = [line for line in lines(log) if line["event"] == "wait"]
    assert wait["slept"] == wait["seconds"] == 10.0008


class _BackClock(Clock):
    """A clock that goes back ``back`` seconds during its first sleep."""

    def __init__(self, back: float) -> None:
        super().__init__()
        self.back = back

    async def sleep(self, seconds: float) -> None:
        await super().sleep(seconds)
        if self.back:
            self.at -= timedelta(seconds=self.back)
            self.back = 0


@pytest.mark.parametrize("back", [3, 8])
@pytest.mark.parametrize("what", ["write", "turn"])
def test_a_clock_that_goes_back_during_a_wait_stops_the_measurement(tmp_path, back, what):
    clock = _BackClock(back)
    gw, log = gateway(tmp_path, clock, FakeMeko(verbatim_extraction=True)), new_log(tmp_path)
    if what == "write":
        run(gw.write_signal("w-1", TEXT))
        item = measure_write(gw, log, clock)
    else:
        run(gw.log_turn("case 7: device fingerprint reused across accounts", "escalate", seed="t-1"))
        item = measure_turn(gw, log, clock).measurement
    assert item.status == "stopped"  # neither a short time nor a crash
    assert item.seconds is None
    assert log.longest() is None
    assert polls(log) == []  # stopped before its first poll was sent


def test_a_send_time_earlier_than_the_last_stops_the_measurement(tmp_path, monkeypatch):
    clock = Clock()
    gw, log = gateway(tmp_path, clock, FakeMeko(verbatim_extraction=True)), new_log(tmp_path)
    run(gw.log_turn("case 7: device fingerprint reused across accounts", "escalate", seed="t-1"))
    original = FakeMeko.call

    async def back(self, name, args, *, reservation=None):
        if name == "memory_search":
            clock.at -= timedelta(seconds=4)  # between the describe and the search
        return await original(self, name, args, reservation=reservation)

    monkeypatch.setattr(FakeMeko, "call", back)
    result = measure_turn(gw, log, clock)
    assert result.measurement.status == "stopped"
    assert [p["tool"] for p in polls(log)][-1] == "memory_search"  # logged, then refused as a time


def test_a_small_step_back_within_the_tolerance_is_kept(tmp_path):
    clock = _BackClock(0.05)
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    item = measure_write(gw, log, clock)
    assert item.status == "found"
    assert item.seconds == pytest.approx(4.95)


def test_a_blank_line_fails_closed(tmp_path):
    log = new_log(tmp_path)
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 5.0, 0))
    log.late("run-1", "m-late")
    assert log.assumption_failed(final=True)
    data = log.path.read_bytes().splitlines(keepends=True)
    log.path.write_bytes(data[0] + b"   \n")  # the late memory's record wiped
    with pytest.raises(SearchableLogUnreadable):
        log.assumption_failed(final=True)


def test_a_clock_that_goes_back_between_the_throttle_and_the_send_stops_the_measurement(
    tmp_path, monkeypatch
):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))

    class _Slow:
        async def acquire(self) -> None:
            clock.at += timedelta(seconds=30)  # the throttle waits until 35 s

    gw.throttle = _Slow()
    original = FakeMeko.call

    async def back(self, name, args, *, reservation=None):
        if name == "memory_search":
            clock.at -= timedelta(seconds=20)  # back to 15 s before the last check
        return await original(self, name, args, reservation=reservation)

    monkeypatch.setattr(FakeMeko, "call", back)
    item = measure_write(gw, log, clock)
    assert item.status == "stopped"  # not found at 15 s
    assert log.longest() is None


def test_a_clock_that_goes_back_after_the_gateway_stamped_the_attempt_stops_it(tmp_path, monkeypatch):
    clock = Clock()
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    original_reserve, original_call = QuotaLedger._reserve, FakeMeko.call

    def slow(self, tool, bucket):  # the reservation takes 30 s: the gateway stamps 35 s
        clock.at += timedelta(seconds=30)
        return original_reserve(self, tool, bucket)

    async def back(self, name, args, *, reservation=None):
        if name == "memory_search":
            clock.at -= timedelta(seconds=20)  # back to 15 s before the last check
        return await original_call(self, name, args, reservation=reservation)

    monkeypatch.setattr(QuotaLedger, "_reserve", slow)
    monkeypatch.setattr(FakeMeko, "call", back)
    item = measure_write(gw, log, clock)
    assert item.status == "stopped"  # not found at 15 s
    assert log.longest() is None


def test_the_tolerance_is_not_counted_twice(tmp_path, monkeypatch):
    clock = _BackClock(0.09)  # the first wait ends at 4.91 s
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    original = FakeMeko.call

    async def back(self, name, args, *, reservation=None):
        if name == "memory_search":
            clock.at -= timedelta(seconds=0.09)  # 4.82 s at the send: 0.18 s before the planned poll
        return await original(self, name, args, reservation=reservation)

    monkeypatch.setattr(FakeMeko, "call", back)
    assert measure_write(gw, log, clock).status == "stopped"


class _OffClock(Clock):
    """A clock whose first sleep lasts ``off`` seconds longer (or shorter) than asked."""

    def __init__(self, off: float) -> None:
        super().__init__()
        self.off = off

    async def sleep(self, seconds: float) -> None:
        await super().sleep(seconds + self.off)
        self.off = 0


@pytest.mark.parametrize("what", ["write", "turn"])
def test_a_late_wake_up_is_measured(tmp_path, what):
    clock = _OffClock(0.101)  # the first five-second wait lasts 5.101 s
    gw, log = gateway(tmp_path, clock, FakeMeko(verbatim_extraction=True)), new_log(tmp_path)
    if what == "write":
        run(gw.write_signal("w-1", TEXT))
        item = measure_write(gw, log, clock)
    else:
        run(gw.log_turn("case 7: device fingerprint reused across accounts", "escalate", seed="t-1"))
        item = measure_turn(gw, log, clock).measurement
    assert item.status == "found"
    assert item.seconds == pytest.approx(5.101)


class _EarlyClock(Clock):
    """A clock whose first sleep ends 1 s early, and which catches up right after that reading."""

    def __init__(self) -> None:
        super().__init__()
        self.woke = False
        self.early = True

    def __call__(self) -> datetime:
        now = self.at
        if self.woke:
            self.woke = False
            self.at += timedelta(seconds=1)  # caught up by the next reading
        return now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.at += timedelta(seconds=seconds - (1 if self.early else 0))
        self.woke, self.early = self.early, False


def test_an_early_wake_up_stops_the_measurement(tmp_path):
    clock = _EarlyClock()  # the first five-second wait ends at 4 s, the poll would leave at 5 s
    gw, log = gateway(tmp_path, clock), new_log(tmp_path)
    run(gw.write_signal("w-1", TEXT))
    assert measure_write(gw, log, clock).status == "stopped"
    assert polls(log) == []


@pytest.mark.parametrize("then", ["refused", "cut_off"])
def test_a_memory_missed_at_the_seventh_poll_is_kept(tmp_path, monkeypatch, then):
    clock = Clock()
    gw, log = gateway(tmp_path, clock, FakeMeko(verbatim_extraction=True)), new_log(tmp_path)
    run(gw.log_turn("case 7: device fingerprint reused", "escalate", seed="t-1"))
    run(gw.log_turn("case 8: payee reused across accounts", "escalate", seed="t-2"))
    original, seen = FakeMeko._memory_search, {"n": 0}

    def search(self, args):
        seen["n"] += 1
        if seen["n"] == 14:  # the second memory's seventh search
            if then == "refused":
                return bad_request()
            clock.at = CUTOFF + timedelta(seconds=1)
        return {**original(self, args), "results": []}  # never a hit

    monkeypatch.setattr(FakeMeko, "_memory_search", search)
    if then == "refused":
        with pytest.raises(PollRefused):  # the tuning run is an infrastructure failure...
            measure_turn(gw, log, clock)
    else:
        measure_turn(gw, log, clock)
    # ...and the miss is kept: the turn is recorded as not found.
    assert [(m.status, m.memories) for m in log.measurements()] == [("not_found", 2)]
    assert log.assumption_failed()
    assert seen["n"] == 14  # every memory is still searched at the seventh poll
