"""Time-to-searchable bookkeeping (rta.detect.searchable), on FakeMeko with a fake clock: no live
Meko call, no quota, no model, and no real waiting."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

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
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS

START = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


class Clock:
    """A clock that only moves when the code sleeps."""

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


def gateway(fake: FakeMeko) -> MemoryGateway:
    return MemoryGateway(fake, FAKE_DATAPACKS, agent_id="rta-decider", run_id="run-1", throttle=_NoWait())


def run(coro):
    return asyncio.run(coro)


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


def test_a_write_is_found_at_the_first_poll_on_fakemeko(tmp_path):
    clock, fake = Clock(), FakeMeko()
    gw = gateway(fake)
    log = SearchableLog(tmp_path / ts.SEARCHABLE_LOG)
    run(gw.write_signal("w-1", "login from new device in another country"))
    written = clock()
    text = "login from new device in another country"
    item = run(ts.measure_write(gw, log, "run-1", "signals", "w-1", text, written, top_k=10, clock=clock,
                                sleep=clock.sleep))  # fmt: skip
    assert item.status == "found"
    assert item.seconds == 5
    assert clock.slept == [5]
    assert log.longest() == 5
    assert log.wait_seconds() == 10


def test_a_write_never_found_is_polled_seven_times_and_fails_the_assumption(tmp_path):
    clock, fake = Clock(), FakeMeko()
    gw = gateway(fake)
    log = SearchableLog(tmp_path / ts.SEARCHABLE_LOG)
    item = run(ts.measure_write(gw, log, "run-1", "signals", "never-written", "nothing like it",
                                clock(), top_k=10, clock=clock, sleep=clock.sleep))  # fmt: skip
    assert item.status == "not_found"
    assert clock.slept == list(ts.WAITS)
    assert clock() == START + timedelta(seconds=600)
    assert log.report()["polls"] == 7
    assert log.assumption_failed()


def test_a_poll_in_the_named_month_is_not_sent(tmp_path):
    clock, fake = Clock(datetime(2026, 12, 31, 23, 49, 50, tzinfo=UTC)), FakeMeko()
    gw = gateway(fake)
    log = SearchableLog(tmp_path / ts.SEARCHABLE_LOG)
    item = run(ts.measure_write(gw, log, "run-1", "signals", "w-x", "text", clock(), top_k=10,
                                clock=clock, sleep=clock.sleep))  # fmt: skip
    assert item.status == "stopped"  # its write needs a wait like an unmeasured one
    assert log.report()["polls"] == 1  # the poll at 23:49:55; the next would fall at 23:50:05
    assert not log.assumption_failed()


def test_a_refused_poll_is_an_infrastructure_failure(tmp_path, monkeypatch):
    clock, fake = Clock(), FakeMeko()
    gw = gateway(fake)
    monkeypatch.setattr(gw, "recall_behavior", _degraded)
    with pytest.raises(PollRefused):
        run(ts.measure_write(gw, SearchableLog(tmp_path / "s.jsonl"), "run-1", "signals", "k", "t", clock(),
                             top_k=10, clock=clock, sleep=clock.sleep))  # fmt: skip


async def _degraded(*args, **kwargs):
    from rta.memory.gateway import Recall

    return Recall(degraded=True)


def test_a_turn_s_memories_are_listed_and_searched(tmp_path):
    clock, fake = Clock(), FakeMeko(verbatim_extraction=True)
    gw = gateway(fake)
    log = SearchableLog(tmp_path / ts.SEARCHABLE_LOG)
    before = run(ts.take_listing(gw, log, "run-1", "t-1", clock))
    assert before == frozenset()
    run(gw.log_turn("case 7: device fingerprint reused across accounts", "escalate", seed="t-1"))
    result = run(ts.measure_turn(gw, log, "run-1", "t-1", before, clock(), top_k=10, clock=clock,
                                 sleep=clock.sleep))  # fmt: skip
    assert result.measurement.status == "found"
    assert result.measurement.memories == 1
    assert result.measurement.seconds == 5
    assert len(result.listing) == 1
    assert clock.slept == list(ts.WAITS)  # listing continues to the seventh poll
    assert log.largest_turn() == 1


def test_a_turn_with_no_memory_is_non_extracting(tmp_path):
    clock, fake = Clock(), FakeMeko()  # FakeMeko extracts nothing without verbatim extraction
    gw = gateway(fake)
    log = SearchableLog(tmp_path / ts.SEARCHABLE_LOG)
    run(gw.log_turn("nothing durable", "ok", seed="t-1"))
    result = run(ts.measure_turn(gw, log, "run-1", "t-1", frozenset(), clock(), top_k=10, clock=clock,
                                 sleep=clock.sleep))  # fmt: skip
    assert result.measurement.status == "non_extracting"
    assert log.longest() is None  # not in the maximum
    assert not log.assumption_failed()
    assert log.assumption_failed(final=True)  # no live tuning run measured at all


def test_late_memories_are_logged_and_fail_the_assumption(tmp_path):
    log = SearchableLog(tmp_path / ts.SEARCHABLE_LOG)
    late = ts.late_memories(log, "run-1", frozenset({"a"}), frozenset({"a", "b", "w"}), written=["w"])
    assert late == ["b"]
    assert log.assumption_failed()


def test_the_waits_and_the_settle_time(tmp_path):
    clock = Clock()
    log = SearchableLog(tmp_path / ts.SEARCHABLE_LOG)
    waits = Waits(log, "run-1", clock=clock, sleep=clock.sleep)
    assert run(waits.before_read()) == 0  # nothing needs a wait yet
    waits.needs_wait(clock())  # an unmeasured write
    assert run(waits.before_read()) == 600  # 10 minutes before the first measurement
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 40.0, 0))
    waits.mark(Measurement("run-1", "write", "w2", "signals", "found", 40.0, 0), clock())  # found: no wait
    assert run(waits.before_read()) == 0
    waits.mark(Measurement("run-1", "write", "w3", "signals", "not_found", None, 0), clock())
    assert run(waits.before_read()) == 80  # twice the longest so far
    # The settle time is twice the longest, and at least the last wait (L11).
    assert log.settle_time() == 80
    log.measured(Measurement("run-2", "write", "w", "signals", "found", 30.0, 0))
    assert log.settle_time() == 80


def test_the_log_keeps_every_run_and_fails_closed(tmp_path):
    path = tmp_path / ts.SEARCHABLE_LOG
    log = SearchableLog(path)
    log.sample("run-1", "seed-0/memory-patterns/rules/live", 20, 10)
    log.measured(Measurement("run-1", "write", "w", "signals", "found", 15.0, 0))
    log.sample("run-2", "seed-0/memory-patterns/rules/live", 20, 10)  # a repeat: run-1 is kept
    log.measured(Measurement("run-2", "turn", "t", "signals", "found", 155.0, 3))
    report = log.report()
    assert report["measured"] == {"run-1": {"signals": 1}, "run-2": {"turns": 1}}
    assert report["longest_seconds"] == 155
    assert set(report["samples"]) == {"run-1", "run-2"}
    with path.open("a") as handle:
        handle.write(json.dumps({"event": "measured", "run": "run-3", "status": "maybe"}) + "\n")
    with pytest.raises(SearchableLogUnreadable):
        log.report()


def test_a_turn_lists_only_when_the_count_changed(tmp_path):
    clock, fake = Clock(), FakeMeko()
    gw = gateway(fake)
    log = SearchableLog(tmp_path / ts.SEARCHABLE_LOG)
    run(gw.log_turn("nothing durable", "ok", seed="t-1"))
    run(
        ts.measure_turn(
            gw, log, "run-1", "t-1", frozenset(), clock(), top_k=10, clock=clock, sleep=clock.sleep
        )
    )
    lines = [json.loads(line) for line in log.path.read_text("utf-8").splitlines()]
    tools = [line["tool"] for line in lines if line["event"] == "poll"]
    assert tools == ["datapack_describe"] * 7  # the count never changed from the listing before the turn
