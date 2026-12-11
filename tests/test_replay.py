from __future__ import annotations

import asyncio
import json
import random
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rta.replay import (
    END,
    Bus,
    BusClosed,
    Delivery,
    Replayer,
    ReplayError,
    Subscription,
    WorldClock,
    order,
    read_events,
)

START = datetime(2026, 11, 2, tzinfo=UTC)
CHANNELS = ("login", "device", "transaction", "support")


def make_events(n: int, *, seed: int = 0, step_s: int = 600) -> list[dict]:
    """``n`` events on a coarse grid (many share a second), shuffled so order() has work to do."""
    rng = random.Random(seed)  # test data, not secrets
    events = []
    for index in range(1, n + 1):
        ts = START + timedelta(seconds=rng.randrange(0, 30 * 24 * 3600 // step_s) * step_s)
        events.append(
            {
                "event_id": f"ev-{index:05d}",
                "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "channel": rng.choice(CHANNELS),
                "payload": {},
            }
        )
    rng.shuffle(events)
    return events


class ManualTimer:
    """Real time that moves only when a test says so, for exact pacing tests."""

    def __init__(self) -> None:
        self.t = 0.0
        self._sleepers: list[tuple[float, asyncio.Event]] = []

    def now(self) -> float:
        return self.t

    async def wait(self, wake: asyncio.Event, delay: float) -> None:
        mine = (self.t + delay, asyncio.Event())
        self._sleepers.append(mine)
        waiters = {asyncio.ensure_future(wake.wait()), asyncio.ensure_future(mine[1].wait())}
        try:
            await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waiter in waiters:
                waiter.cancel()
            self._sleepers.remove(mine)

    async def advance(self, seconds: float) -> None:
        self.t += seconds
        for deadline, event in self._sleepers:
            if deadline <= self.t + 1e-9:
                event.set()
        await settle()


async def settle() -> None:
    """Let every runnable task run until all of them wait again."""
    for _ in range(50):
        await asyncio.sleep(0)


def minute_events(n: int, *, minutes: int = 1) -> list[dict]:
    return [
        {
            "event_id": f"e{i}",
            "ts": (START + timedelta(minutes=i * minutes)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "channel": "login",
        }
        for i in range(n)
    ]


async def drain(queue: Subscription) -> list[Delivery]:
    got = []
    while (item := await queue.get()) is not END:
        got.append(item)
    return got


async def replay_with_subscribers(
    events, **kwargs
) -> tuple[list[Delivery], dict[str, list[Delivery]], float]:
    bus = Bus(maxsize=kwargs.pop("maxsize", 1000))
    everything = bus.subscribe("all")
    per_channel = {c: bus.subscribe(c, channels=[c]) for c in CHANNELS}
    replayer = Replayer(events, **kwargs)
    started = time.perf_counter()
    results = await asyncio.gather(
        replayer.run(bus), drain(everything), *(drain(q) for q in per_channel.values())
    )
    elapsed = time.perf_counter() - started
    return results[1], dict(zip(CHANNELS, results[2:], strict=True)), elapsed


def test_gate_2000_events_at_full_speed_in_under_2_seconds() -> None:
    events = make_events(2000)
    everything, per_channel, elapsed = asyncio.run(replay_with_subscribers(events))
    assert len(everything) == 2000
    assert sum(len(v) for v in per_channel.values()) == 2000
    assert elapsed < 2.0, f"replay took {elapsed:.2f} s"


def test_order_is_by_time_then_id_and_the_same_every_run() -> None:
    events = make_events(2000, seed=3)
    first, per_channel, _ = asyncio.run(replay_with_subscribers(events))
    again, _, _ = asyncio.run(replay_with_subscribers(list(reversed(events))))
    keys = [(d.ts, d.event["event_id"]) for d in first]
    assert keys == sorted(keys)
    assert len({d.ts for d in first}) < len(first)  # ties exist and were broken by id
    assert [d.event["event_id"] for d in again] == [d.event["event_id"] for d in first]
    assert [d.seq for d in first] == list(range(1, 2001))
    for channel, deliveries in per_channel.items():
        assert all(d.channel == channel for d in deliveries)
        assert deliveries == [d for d in first if d.channel == channel]  # same relative order


def test_the_clock_reports_progress_and_consumers_use_the_delivery_time() -> None:
    events = make_events(200)

    async def features(speed: float | None) -> tuple[list[tuple[int, int]], list[bool]]:
        # A consumer that lags (it yields on every delivery) computes a 1-hour count from the
        # delivery's own time. At full speed the clock runs ahead of it; the counts never change.
        clock = WorldClock()
        bus = Bus()
        stream = bus.subscribe("feature")
        replayer = Replayer(events, clock=clock, speed=speed)
        seen: list[Delivery] = []
        counts: list[tuple[int, int]] = []
        ahead: list[bool] = []

        async def consume() -> None:
            async for d in stream:
                await asyncio.sleep(0)
                ahead.append(clock.now() > d.ts)
                counts.append((d.seq, sum(1 for e in seen if d.ts - timedelta(hours=1) <= e.ts < d.ts)))
                seen.append(d)

        await asyncio.gather(replayer.run(bus), consume())
        return counts, ahead

    full, ahead = asyncio.run(features(None))
    paced, _ = asyncio.run(features(10**9))
    assert full == paced
    assert any(ahead)  # the clock is replay progress, not the consumer's now
    clock = WorldClock()
    with pytest.raises(ReplayError, match="not started"):
        clock.now()


def test_world_time_never_moves_backwards() -> None:
    clock = WorldClock()
    clock.advance(START + timedelta(hours=1))
    with pytest.raises(ReplayError, match="backwards"):
        clock.advance(START)


def paced(events: list[dict], speed: float | None) -> tuple[Replayer, Bus, Subscription, ManualTimer]:
    timer = ManualTimer()
    bus = Bus()
    stream = bus.subscribe("all")
    return Replayer(events, speed=speed, timer=timer), bus, stream, timer


def test_speed_spaces_each_event_by_world_time() -> None:
    async def main() -> None:
        replayer, bus, _, timer = paced(minute_events(4), speed=2)  # one world minute: 30 s
        task = asyncio.create_task(replayer.run(bus))
        await settle()
        assert replayer.published == 1  # the first event starts the replay
        for expected in (2, 3, 4):
            await timer.advance(29.9)
            assert replayer.published == expected - 1  # not early
            await timer.advance(0.1)
            assert replayer.published == expected  # and on time
        assert await task == 4

    asyncio.run(main())


def test_real_time_pacing_keeps_its_order() -> None:
    # One real-time run with the default timer: 60 world seconds at 600 per second.
    got, _, elapsed = asyncio.run(replay_with_subscribers(minute_events(2), speed=600))
    assert [d.event["event_id"] for d in got] == ["e0", "e1"]
    assert elapsed >= 0.09


def test_a_speed_change_keeps_the_progress_made() -> None:
    async def main() -> None:
        replayer, bus, _, timer = paced(minute_events(2), speed=1)
        task = asyncio.create_task(replayer.run(bus))
        await settle()
        await timer.advance(50)
        for _ in range(5):
            replayer.speed = 1  # the same speed again restarts nothing
            await timer.advance(1)
        assert replayer.published == 1
        await timer.advance(5)
        assert replayer.published == 2
        await task

        replayer, bus, _, timer = paced(minute_events(2), speed=1)
        task = asyncio.create_task(replayer.run(bus))
        await settle()
        await timer.advance(50)
        replayer.speed = 10  # the remaining 10 world seconds take 1 s
        await timer.advance(0.9)
        assert replayer.published == 1
        await timer.advance(0.1)
        assert replayer.published == 2
        await task

    asyncio.run(main())


def test_a_pause_freezes_the_position() -> None:
    async def main() -> None:
        replayer, bus, stream, timer = paced(minute_events(3), speed=1)
        task = asyncio.create_task(replayer.run(bus))
        await settle()
        await timer.advance(50)
        replayer.pause()
        await timer.advance(1000)
        assert (replayer.published, stream.qsize()) == (1, 1)  # nothing is published while paused
        replayer.speed = 2  # changed while paused: applies from the frozen position
        await timer.advance(1000)
        assert replayer.published == 1
        replayer.resume()
        await timer.advance(4.9)
        assert replayer.published == 1
        await timer.advance(0.1)
        assert replayer.published == 2
        replayer.speed = None
        await settle()
        assert await task == 3

    asyncio.run(main())


def test_resume_then_pause_publishes_nothing() -> None:
    async def main() -> None:
        replayer, bus, _, _ = paced(minute_events(2), speed=None)
        replayer.pause()
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # parked in the pause
        replayer.resume()
        replayer.pause()
        await settle()
        assert replayer.published == 0
        replayer.resume()
        assert await task == 2

    asyncio.run(main())


def test_a_pause_lets_the_started_delivery_finish_and_starts_no_other() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        first, second = bus.subscribe("first"), bus.subscribe("second")
        replayer = Replayer(minute_events(3))
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # e0 in both streams; e1 waits for room in "first"
        assert (replayer.published, first.qsize(), second.qsize()) == (1, 1, 1)
        assert (await first.get()).event["event_id"] == "e0"
        await settle()  # "first" has room now; e1 waits for room in "second", queued in neither
        replayer.pause()
        assert (await second.get()).event["event_id"] == "e0"
        await settle()
        # e1's fan-out had started, so it completes for every subscriber; e2 does not start.
        assert replayer.published == 2
        assert (await first.get()).event["event_id"] == "e1"
        await settle()
        assert (replayer.published, first.qsize()) == (2, 0)
        replayer.resume()
        rest = asyncio.gather(drain(first), drain(second))
        assert await task == 3
        got_first, got_second = await rest
        assert [d.event["event_id"] for d in got_first] == ["e2"]
        assert [d.event["event_id"] for d in got_second] == ["e1", "e2"]

    asyncio.run(main())


def test_a_slow_consumer_holds_the_replay_back() -> None:
    async def main() -> None:
        bus = Bus(maxsize=2)
        queue = bus.subscribe("slow")
        replayer = Replayer(make_events(50))
        task = asyncio.create_task(replayer.run(bus))
        await settle()
        # The stream holds exactly two; the third publish has started and waits for room.
        assert (replayer.published, queue.qsize(), task.done()) == (2, 2, False)
        await queue.get()
        await settle()
        assert (replayer.published, queue.qsize()) == (3, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await queue.get() is END  # aborting still ends the stream for consumers
        assert await queue.get() is END  # and it stays ended

    asyncio.run(main())


@pytest.mark.parametrize("how", ["close", "abort"])
@pytest.mark.parametrize("state", ["paused", "waiting"])
def test_ending_the_bus_stops_a_paused_or_waiting_replay(how: str, state: str) -> None:
    async def main() -> None:
        replayer, bus, stream, timer = paced(minute_events(3), speed=1)
        task = asyncio.create_task(replayer.run(bus))
        await settle()
        assert replayer.published == 1
        if state == "paused":
            replayer.pause()
        await timer.advance(10)  # waiting: 50 world seconds still to go
        getattr(bus, how)()
        await settle()
        assert task.done()
        assert task.result() == 1
        assert replayer.clock.now() == START  # no later event was started
        expected = ["e0"] if how == "close" else []
        assert [d.event["event_id"] for d in await drain(stream)] == expected

    asyncio.run(main())


def test_closing_the_bus_under_a_blocked_publisher_keeps_what_is_queued() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        stream = bus.subscribe("a")
        replayer = Replayer(minute_events(3))
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # e0 queued, e1 waits for room
        bus.close()
        assert await task == 1  # the replay stops quietly and does not abort the bus
        assert [d.event["event_id"] for d in await drain(stream)] == ["e0"]

    asyncio.run(main())


def test_full_speed_in_between_keeps_the_progress_made() -> None:
    async def main() -> None:
        replayer, bus, _, timer = paced(minute_events(2), speed=1)
        task = asyncio.create_task(replayer.run(bus))
        await settle()
        await timer.advance(50)
        replayer.speed = None
        replayer.speed = 1  # before the publisher runs
        await timer.advance(9.9)
        assert replayer.published == 1
        await timer.advance(0.1)
        assert replayer.published == 2
        await task

    asyncio.run(main())


def test_concurrent_publishers_give_every_subscriber_one_order() -> None:
    async def main() -> tuple[list[int], list[int]]:
        bus = Bus(maxsize=1)
        first = bus.subscribe("first")
        logins = bus.subscribe("logins", channels=["login"])
        last = bus.subscribe("last")
        login, support = order(
            [
                {"event_id": "a", "ts": "2026-11-02T00:00:00Z", "channel": "login"},
                {"event_id": "b", "ts": "2026-11-02T00:00:01Z", "channel": "support"},
            ]
        )
        await bus.publish(order([{"event_id": "x", "ts": "2026-11-02T00:00:00Z", "channel": "login"}])[0])
        await first.get()  # "first" and "last" are empty again; "logins" still holds x
        await last.get()
        one = asyncio.create_task(bus.publish(login))  # stalls on "logins"
        await settle()
        two = asyncio.create_task(bus.publish(support))  # needs no room in "logins", but waits its turn
        await settle()
        assert first.qsize() == last.qsize() == 0  # nobody has seen half of a delivery
        await logins.get()
        await settle()
        got_first = [(await first.get()).seq]
        got_last = [(await last.get()).seq]
        await settle()
        got_first.append((await first.get()).seq)
        got_last.append((await last.get()).seq)
        await asyncio.gather(one, two)
        return got_first, got_last

    got_first, got_last = asyncio.run(main())
    assert got_first == got_last == [1, 2]


def _two_one_slot_streams_with_one_behind() -> tuple[Bus, Subscription, Subscription, list[Delivery]]:
    """Both streams got the first delivery; only ``a`` has handed it on, so ``b`` is full."""
    bus = Bus(maxsize=1)
    a, b = bus.subscribe("a"), bus.subscribe("b")
    return bus, a, b, order(minute_events(3))


@pytest.mark.parametrize("how", ["cancel", "close"])
def test_a_waiting_publish_gives_its_delivery_to_all_streams_or_none(how: str) -> None:
    async def main() -> tuple[list[str], list[str]]:
        bus, a, b, (e0, e1, e2) = _two_one_slot_streams_with_one_behind()
        await bus.publish(e0)
        seen_a = [(await a.get()).event["event_id"]]
        waiting = asyncio.create_task(bus.publish(e1))  # "a" has room, "b" does not
        await settle()
        assert a.qsize() == 0  # nothing handed to "a" while "b" is full
        if how == "cancel":
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting
            assert not bus.closed
            seen_b = [(await b.get()).event["event_id"]]
            await bus.publish(e2)
            bus.close()
        else:
            bus.close()
            with pytest.raises(BusClosed):
                await waiting
            seen_b = []
        return seen_a + [d.event["event_id"] for d in await drain(a)], seen_b + [
            d.event["event_id"] for d in await drain(b)
        ]

    seen_a, seen_b = asyncio.run(main())
    assert seen_a == seen_b == (["e0", "e2"] if how == "cancel" else ["e0"])


def test_a_pause_stops_a_delivery_waiting_for_another_publisher() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        other = bus.subscribe("other", channels=["support"])
        logins = bus.subscribe("logins", channels=["login"])
        unrelated = order(
            [
                {"event_id": "s1", "ts": "2026-11-02T00:00:00Z", "channel": "support"},
                {"event_id": "s2", "ts": "2026-11-02T00:00:01Z", "channel": "support"},
            ]
        )
        await bus.publish(unrelated[0])
        holder = asyncio.create_task(bus.publish(unrelated[1]))  # holds the fan-out: "other" is full
        replayer = Replayer(minute_events(1))
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # the replay's delivery is due and waits for the fan-out
        replayer.pause()
        await other.get()  # the holder finishes and lets go of the fan-out
        await settle()
        await holder
        assert replayer.published == 0
        assert logins.qsize() == 0
        assert not replayer.clock.started
        replayer.resume()
        await settle()
        assert await task == 1
        assert [d.event["event_id"] for d in await drain(logins)] == ["e0"]

    asyncio.run(main())


def test_cancelling_after_someone_closed_the_bus_keeps_their_close() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        stream = bus.subscribe("a")
        replayer = Replayer(minute_events(2))
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # e0 queued, e1 waits for room
        bus.close()
        task.cancel()  # before the replay runs again
        with pytest.raises(asyncio.CancelledError):
            await task
        assert [d.event["event_id"] for d in await drain(stream)] == ["e0"]  # not aborted

    asyncio.run(main())


def test_controls_work_at_a_high_finite_speed_under_backpressure() -> None:
    async def main() -> None:
        events = [{"event_id": f"e{i}", "ts": "2026-11-02T00:00:00Z", "channel": "login"} for i in range(2)]
        timer = ManualTimer()
        bus = Bus(maxsize=1)
        stream = bus.subscribe("all")
        replayer = Replayer(events, speed=1e12, timer=timer)
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # e0 queued, e1 waits for room
        await timer.advance(1)  # 10**12 world seconds, more than a timedelta holds
        assert replayer.position() == START  # never past the last event
        replayer.pause()
        replayer.speed = 1e12
        replayer.resume()
        assert replayer.position() == START
        assert [d.event["event_id"] for d in await drain(stream)] == ["e0", "e1"]
        assert await task == 2

    asyncio.run(main())


def test_a_failing_end_listener_does_not_keep_the_replay_asleep() -> None:
    async def main() -> None:
        replayer, bus, stream, _ = paced(minute_events(3), speed=1)

        def broken() -> None:
            raise RuntimeError("listener failed")

        bus.on_end(broken)  # registered before the replay's own listener
        task = asyncio.create_task(replayer.run(bus))
        await settle()
        replayer.pause()
        await settle()  # asleep until something wakes it
        with pytest.raises(RuntimeError, match="listener failed"):
            bus.close()
        await settle()
        assert task.done()
        assert task.result() == 1
        assert [d.event["event_id"] for d in await drain(stream)] == ["e0"]

    asyncio.run(main())


def test_cancelling_at_the_last_event_still_ends_every_stream() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        streams = [bus.subscribe("a"), bus.subscribe("b")]
        replayer = Replayer(minute_events(2))
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # e1 waits for room behind e0
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        for stream in streams:
            assert await stream.get() is END

    asyncio.run(main())


def test_closing_never_waits_for_slow_consumers() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        streams = [bus.subscribe("a"), bus.subscribe("b")]
        replayer = Replayer(minute_events(1))
        assert await asyncio.wait_for(replayer.run(bus), 1) == 1  # both streams are full
        for stream in streams:
            assert [d.event["event_id"] for d in await drain(stream)] == ["e0"]

    asyncio.run(main())


def test_nothing_follows_the_end_after_an_abort() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        stream = bus.subscribe("a")
        delivered = order(minute_events(2))
        await bus.publish(delivered[0])
        blocked = asyncio.create_task(bus.publish(delivered[1]))
        await settle()
        bus.abort()
        assert await stream.get() is END
        with pytest.raises(BusClosed):
            await blocked
        assert await stream.get() is END
        assert stream.qsize() == 0

    asyncio.run(main())


def test_bad_input_is_refused() -> None:
    with pytest.raises(ReplayError, match="twice"):
        order([{"event_id": "a", "ts": "2026-11-02T00:00:00Z", "channel": "login"}] * 2)
    with pytest.raises(ReplayError, match="UTC timestamp"):
        order([{"event_id": "a", "ts": "yesterday", "channel": "login"}])
    with pytest.raises(ReplayError, match="event_id"):
        order([{"ts": "2026-11-02T00:00:00Z", "channel": "login"}])
    with pytest.raises(ReplayError, match="channel"):
        order([{"event_id": "a", "ts": "2026-11-02T00:00:00Z"}])
    for bad in (0, -1, float("inf"), float("nan"), True, "fast"):
        with pytest.raises(ReplayError, match="finite positive"):
            Replayer([], speed=bad)  # type: ignore[arg-type]
        with pytest.raises(ReplayError, match="finite positive"):
            Replayer([]).speed = bad  # type: ignore[assignment]
    with pytest.raises(ReplayError, match="at least one"):
        Bus(maxsize=0)


def test_bus_rules() -> None:
    async def main() -> None:
        bus = Bus()
        bus.subscribe("a")
        with pytest.raises(ReplayError, match="already exists"):
            bus.subscribe("a")
        bus.close()
        with pytest.raises(ReplayError, match="closed"):
            bus.subscribe("b")
        with pytest.raises(ReplayError, match="closed"):
            await bus.publish(order(make_events(1))[0])

    asyncio.run(main())


def test_an_empty_world_just_ends() -> None:
    everything, per_channel, _ = asyncio.run(replay_with_subscribers([]))
    assert everything == []
    assert all(v == [] for v in per_channel.values())


def test_read_events_keeps_line_separators_inside_strings(tmp_path: Path) -> None:
    event = {"event_id": "a", "ts": "2026-11-02T00:00:00Z", "channel": "support", "note": "x\u2028y"}
    path = tmp_path / "events.jsonl"
    path.write_text(json.dumps(event, ensure_ascii=False) + "\n", encoding="utf-8")
    assert read_events(path) == [event]


# ----- deferred review follow-ups ----------------------------------------------------------------


def test_a_failing_end_listener_does_not_replace_a_cancellation() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        stream = bus.subscribe("a")
        ran: list[str] = []

        def broken() -> None:
            ran.append("broken")
            raise RuntimeError("listener failed")

        bus.on_end(broken)
        bus.on_end(lambda: ran.append("after"))
        replayer = Replayer(minute_events(2))
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # e0 queued, e1 waits for room
        task.cancel()
        with pytest.raises(asyncio.CancelledError):  # not the listener's RuntimeError
            await task
        assert ran == ["broken", "after"]  # every listener still ran
        assert await stream.get() is END  # and the bus was aborted

    asyncio.run(main())


def test_after_someone_ends_the_bus_the_clock_shows_the_refused_delivery() -> None:
    # Documented: the clock is the latest event *started*. e1's fan-out started and was refused
    # when the bus closed, so the clock shows e1 although nobody received it.
    async def main() -> None:
        bus = Bus(maxsize=1)
        stream = bus.subscribe("a")
        replayer = Replayer(minute_events(2))
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # e0 queued, e1 waits for room
        bus.close()
        assert await task == 1
        assert replayer.published == 1
        assert replayer.clock.now() == replayer.position() == START + timedelta(minutes=1)
        assert [d.event["event_id"] for d in await drain(stream)] == ["e0"]

    asyncio.run(main())


def test_switching_to_a_finite_speed_holds_back_a_delivery_waiting_for_another_publisher() -> None:
    async def main() -> None:
        bus = Bus(maxsize=1)
        logins = bus.subscribe("logins", channels=["login"])
        other = bus.subscribe("other", channels=["support"])
        unrelated = order(
            [
                {"event_id": "s1", "ts": "2026-11-02T00:00:00Z", "channel": "support"},
                {"event_id": "s2", "ts": "2026-11-02T00:00:01Z", "channel": "support"},
            ]
        )
        await bus.publish(unrelated[0])  # "other" is full
        timer = ManualTimer()
        replayer = Replayer(minute_events(3), timer=timer)  # full speed
        task = asyncio.create_task(replayer.run(bus))
        await settle()  # e0 queued, e1 started and waits for room in "logins"
        holder = asyncio.create_task(bus.publish(unrelated[1]))
        await settle()  # the holder waits for the fan-out
        assert (await logins.get()).event["event_id"] == "e0"
        await settle()  # e1 queued; the holder holds the fan-out; e2 is due and waits for it
        assert replayer.clock.now() == START + timedelta(minutes=1)
        replayer.speed = 1  # anchored at e1, so e2 is a world minute away
        await other.get()  # the holder finishes and lets go of the fan-out
        await holder
        await settle()
        assert replayer.published == 2  # e2 was due at full speed, but not any more
        assert replayer.clock.now() == START + timedelta(minutes=1)
        await timer.advance(60)
        assert (await logins.get()).event["event_id"] == "e1"
        assert [d.event["event_id"] for d in await drain(logins)] == ["e2"]
        assert await task == 3

    asyncio.run(main())


def test_ties_are_broken_by_event_id_as_text() -> None:
    # As the event store orders them (ORDER BY ts, event_id): ids must be zero-padded.
    same_second = [{"event_id": i, "ts": "2026-11-02T00:00:00Z", "channel": "login"} for i in ("e2", "e10")]
    assert [d.event["event_id"] for d in order(same_second)] == ["e10", "e2"]
    padded = [{"event_id": i, "ts": "2026-11-02T00:00:00Z", "channel": "login"} for i in ("e02", "e10")]
    assert [d.event["event_id"] for d in order(padded)] == ["e02", "e10"]


# ----- review 1 of the deferred follow-ups -------------------------------------------------------


def test_a_cancelling_end_listener_does_not_replace_the_replays_own_failure() -> None:
    failure = RuntimeError("the timer broke")

    class BrokenTimer(ManualTimer):
        async def wait(self, wake: asyncio.Event, delay: float) -> None:
            raise failure

    async def main() -> None:
        bus = Bus()
        stream = bus.subscribe("a")
        ran: list[str] = []

        def cancelling() -> None:
            ran.append("cancelling")
            raise asyncio.CancelledError

        bus.on_end(cancelling)
        bus.on_end(lambda: ran.append("after"))
        replayer = Replayer(minute_events(2), speed=1, timer=BrokenTimer())  # e1 is a minute away
        try:
            await replayer.run(bus)
        except BaseException as exc:  # which one arrives is the point
            caught: BaseException | None = exc
        else:
            caught = None
        assert caught is failure  # the replay's own exception object, not the listener's
        assert ran == ["cancelling", "after"]  # every listener still ran
        assert await stream.get() is END  # and the bus was aborted: e0 was dropped

    asyncio.run(main())
