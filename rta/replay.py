"""Replay a world's events in time order onto an in-process bus.

The detection pipeline never reads the wall clock. A :class:`WorldClock` holds the world time
of the event being delivered, and every component asks it instead. A run is then the same at
any replay speed: as fast as possible for evaluation, or slowed down for the demo.

Order is deterministic: events are delivered by timestamp, ties broken by event id (the
generator assigns ids in time order), and every subscriber sees the same sequence.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Yield to other tasks at least this often at full speed, so consumers keep up.
YIELD_EVERY = 64


class ReplayError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Delivery:
    """One event as delivered: its position in the replay, its world time and the event."""

    seq: int
    ts: datetime
    event: Mapping[str, Any]

    @property
    def channel(self) -> str:
        return str(self.event["channel"])


class _End:
    """Marks the end of a replay on every subscriber queue."""

    def __repr__(self) -> str:
        return "END"


END = _End()


class WorldClock:
    """World time as of the last delivered event. Never moves backwards."""

    def __init__(self) -> None:
        self._now: datetime | None = None

    def now(self) -> datetime:
        if self._now is None:
            raise ReplayError("The world clock has not started: no event has been delivered yet.")
        return self._now

    @property
    def started(self) -> bool:
        return self._now is not None

    def advance(self, ts: datetime) -> None:
        if self._now is not None and ts < self._now:
            raise ReplayError("World time cannot move backwards.")
        self._now = ts


def parse_ts(value: str) -> datetime:
    """``2026-11-02T00:08:03Z`` (the published format) as an aware UTC datetime."""
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (TypeError, ValueError):
        raise ReplayError(f"Not a UTC timestamp like 2026-11-02T00:08:03Z: {value!r}") from None


def order(events: Iterable[Mapping[str, Any]]) -> list[Delivery]:
    """Events in delivery order: by timestamp, then event id. Ids must be unique."""
    keyed = []
    seen: set[str] = set()
    for event in events:
        event_id = event.get("event_id")
        if not isinstance(event_id, str) or not event_id:
            raise ReplayError("Every event needs an event_id.")
        if event_id in seen:
            raise ReplayError(f"Event id {event_id} appears twice.")
        seen.add(event_id)
        if not isinstance(event.get("channel"), str):
            raise ReplayError(f"Event {event_id} has no channel.")
        keyed.append((parse_ts(event.get("ts")), event_id, event))  # type: ignore[arg-type]
    keyed.sort(key=lambda item: (item[0], item[1]))
    return [Delivery(seq, ts, event) for seq, (ts, _, event) in enumerate(keyed, start=1)]


def read_events(path: Path) -> list[dict[str, Any]]:
    """Read an ``events.jsonl`` file (one JSON object per line)."""
    text = Path(path).read_text(encoding="utf-8")
    # Split on newlines only: str.splitlines() would also split inside a string holding U+2028.
    return [json.loads(line) for line in text.split("\n") if line.strip()]


@dataclass
class _Subscriber:
    name: str
    channels: frozenset[str] | None
    queue: asyncio.Queue[Delivery | _End]


@dataclass
class Bus:
    """Fan-out of deliveries to named subscribers, each with its own bounded queue.

    A full queue makes the publisher wait, so a slow consumer slows the replay down instead of
    letting memory grow. Subscribers receive deliveries in publish order."""

    maxsize: int = 1000
    _subscribers: list[_Subscriber] = field(default_factory=list)
    _closed: bool = False

    def subscribe(
        self, name: str, *, channels: Collection[str] | None = None
    ) -> asyncio.Queue[Delivery | _End]:
        """A queue that receives the deliveries of ``channels`` (all if None), then :data:`END`."""
        if self._closed:
            raise ReplayError("The bus is closed.")
        if any(s.name == name for s in self._subscribers):
            raise ReplayError(f"A subscriber named {name!r} already exists.")
        queue: asyncio.Queue[Delivery | _End] = asyncio.Queue(self.maxsize)
        self._subscribers.append(
            _Subscriber(name, frozenset(channels) if channels is not None else None, queue)
        )
        return queue

    async def publish(self, delivery: Delivery) -> None:
        if self._closed:
            raise ReplayError("The bus is closed.")
        for subscriber in self._subscribers:
            if subscriber.channels is None or delivery.channel in subscriber.channels:
                await subscriber.queue.put(delivery)

    async def close(self) -> None:
        """Send :data:`END` to every subscriber. Publishing afterwards is an error."""
        if self._closed:
            return
        self._closed = True
        for subscriber in self._subscribers:
            await subscriber.queue.put(END)

    def abort(self) -> None:
        """Close at once, without waiting for slow consumers: queues that are full lose their
        pending deliveries so that :data:`END` fits. Used when a replay fails or is cancelled."""
        if self._closed:
            return
        self._closed = True
        for subscriber in self._subscribers:
            if subscriber.queue.full():
                while not subscriber.queue.empty():
                    subscriber.queue.get_nowait()
            subscriber.queue.put_nowait(END)


class Replayer:
    """Publishes deliveries to a bus in order, at a chosen speed.

    ``speed`` is world seconds per real second (3600: one world hour per second). ``None``
    replays as fast as the consumers allow. Speed can change, and the replay can pause and
    resume, while it runs; the next event is then rescheduled from the current position."""

    def __init__(
        self,
        events: Iterable[Mapping[str, Any]],
        *,
        clock: WorldClock | None = None,
        speed: float | None = None,
    ) -> None:
        self.deliveries = order(events)
        self.clock = clock or WorldClock()
        self._speed = self._checked(speed)
        self._running = asyncio.Event()
        self._running.set()
        self._changed = asyncio.Event()
        self._anchor: tuple[float, datetime] | None = None  # (loop time, world time)
        self.published = 0

    @staticmethod
    def _checked(speed: float | None) -> float | None:
        if speed is not None and not speed > 0:
            raise ReplayError("Speed must be positive, or None for full speed.")
        return speed

    @property
    def speed(self) -> float | None:
        return self._speed

    @speed.setter
    def speed(self, value: float | None) -> None:
        self._speed = self._checked(value)
        self._reanchor()

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def pause(self) -> None:
        self._running.clear()
        self._changed.set()

    def resume(self) -> None:
        self._reanchor()
        self._running.set()

    def _reanchor(self) -> None:
        try:
            now = asyncio.get_running_loop().time()
        except RuntimeError:  # changed outside a running replay: the next run anchors itself
            self._anchor = None
        else:
            self._anchor = (now, self.clock.now()) if self.clock.started else None
        self._changed.set()

    async def _wait_until_due(self, ts: datetime) -> None:
        loop = asyncio.get_running_loop()
        while True:
            await self._running.wait()
            if self._speed is None or self._anchor is None:
                return
            real, world = self._anchor
            delay = real + (ts - world).total_seconds() / self._speed - loop.time()
            if delay <= 0:
                return
            self._changed.clear()
            # On timeout the event is due; the loop checks once more in case of a pause.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), delay)

    async def run(self, bus: Bus) -> int:
        """Publish every delivery, then close the bus. Returns the number published.
        If the replay fails or is cancelled, the bus is aborted so consumers still see END."""
        try:
            for delivery in self.deliveries:
                await self._wait_until_due(delivery.ts)
                self.clock.advance(delivery.ts)
                if self._anchor is None:
                    self._anchor = (asyncio.get_running_loop().time(), delivery.ts)
                await bus.publish(delivery)
                self.published += 1
                if self._speed is None and self.published % YIELD_EVERY == 0:
                    await asyncio.sleep(0)
        except BaseException:
            bus.abort()
            raise
        await bus.close()
        return self.published
