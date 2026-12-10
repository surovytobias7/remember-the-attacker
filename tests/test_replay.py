from __future__ import annotations

import asyncio
import json
import random
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rta.replay import END, Bus, Delivery, Replayer, ReplayError, WorldClock, order, read_events

START = datetime(2026, 11, 2, tzinfo=UTC)
CHANNELS = ("login", "device", "transaction", "support")


def make_events(n: int, *, seed: int = 0, step_s: int = 600) -> list[dict]:
    """``n`` events on a coarse grid (many share a second), shuffled so order() has work to do."""
    rng = random.Random(seed)  # noqa: S311  # test data, not secrets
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


async def drain(queue: asyncio.Queue) -> list[Delivery]:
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


def test_the_clock_follows_the_delivered_event() -> None:
    events = make_events(200)
    clock = WorldClock()
    seen: list[tuple[datetime, datetime]] = []

    async def main() -> None:
        bus = Bus()
        queue = bus.subscribe("watcher")
        replayer = Replayer(events, clock=clock)

        async def watch() -> None:
            while (item := await queue.get()) is not END:
                seen.append((item.ts, clock.now()))

        await asyncio.gather(replayer.run(bus), watch())

    with pytest.raises(ReplayError, match="not started"):
        clock.now()
    asyncio.run(main())
    # With the default queue size the clock may run ahead of a consumer, never behind it.
    assert all(now >= ts for ts, now in seen)
    assert clock.now() == max(ts for ts, _ in seen)


def test_world_time_never_moves_backwards() -> None:
    clock = WorldClock()
    clock.advance(START + timedelta(hours=1))
    with pytest.raises(ReplayError, match="backwards"):
        clock.advance(START)


def test_speed_spaces_events_by_world_time() -> None:
    events = [
        {"event_id": "a", "ts": "2026-11-02T00:00:00Z", "channel": "login"},
        {"event_id": "b", "ts": "2026-11-02T00:00:30Z", "channel": "login"},
        {"event_id": "c", "ts": "2026-11-02T00:01:00Z", "channel": "login"},
    ]
    # 60 world seconds at 200 world seconds per real second: about 0.3 s.
    got, _, elapsed = asyncio.run(replay_with_subscribers(events, speed=200))
    assert [d.event["event_id"] for d in got] == ["a", "b", "c"]
    assert 0.25 <= elapsed < 1.0


def test_speed_can_change_and_the_replay_can_pause() -> None:
    events = [
        {
            "event_id": f"e{i}",
            "ts": (START + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "channel": "login",
        }
        for i in range(4)
    ]

    async def main() -> tuple[float, list[str]]:
        bus = Bus()
        queue = bus.subscribe("all")
        # One world minute per 10 real seconds: far too slow unless the speed changes.
        replayer = Replayer(events, speed=6)
        received: list[str] = []

        async def consume() -> None:
            while (item := await queue.get()) is not END:
                received.append(item.event["event_id"])
                if item.event["event_id"] == "e0":
                    replayer.pause()
                    await asyncio.sleep(0.2)
                    assert received == ["e0"]  # nothing is delivered while paused
                    replayer.speed = None
                    replayer.resume()

        started = time.perf_counter()
        await asyncio.gather(replayer.run(bus), consume())
        return time.perf_counter() - started, received

    elapsed, received = asyncio.run(main())
    assert received == ["e0", "e1", "e2", "e3"]
    assert elapsed < 2.0


def test_a_slow_consumer_holds_the_replay_back() -> None:
    events = make_events(50)

    async def main() -> int:
        bus = Bus(maxsize=2)
        queue = bus.subscribe("slow")
        replayer = Replayer(events)
        task = asyncio.create_task(replayer.run(bus))
        await asyncio.sleep(0.05)
        published = replayer.published  # the queue holds 2; the publisher waits on the third
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await queue.get() is END  # aborting still ends the stream for consumers
        return published

    assert asyncio.run(main()) <= 3


def test_bad_input_is_refused() -> None:
    with pytest.raises(ReplayError, match="twice"):
        order([{"event_id": "a", "ts": "2026-11-02T00:00:00Z", "channel": "login"}] * 2)
    with pytest.raises(ReplayError, match="UTC timestamp"):
        order([{"event_id": "a", "ts": "yesterday", "channel": "login"}])
    with pytest.raises(ReplayError, match="event_id"):
        order([{"ts": "2026-11-02T00:00:00Z", "channel": "login"}])
    with pytest.raises(ReplayError, match="channel"):
        order([{"event_id": "a", "ts": "2026-11-02T00:00:00Z"}])
    with pytest.raises(ReplayError, match="positive"):
        Replayer([], speed=0)


def test_bus_rules() -> None:
    async def main() -> None:
        bus = Bus()
        bus.subscribe("a")
        with pytest.raises(ReplayError, match="already exists"):
            bus.subscribe("a")
        await bus.close()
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
