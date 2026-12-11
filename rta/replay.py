"""Replay a world's events in time order onto an in-process bus.

The detection pipeline never reads the wall clock. Each :class:`Delivery` carries the world
time of its event (``ts``) and its place in the replay (``seq``); a component that needs "now"
uses the delivery it is handling. A run is then the same at any replay speed: as fast as
possible for evaluation, or slowed down for the demo. :class:`WorldClock` only reports how far
the replay has got, which consumers with queued deliveries have not reached yet.

Order is deterministic: events are delivered by timestamp, ties broken by event id compared as
text, as the event store orders them (the generator must assign zero-padded ids in time order,
so that ``ev-00002`` sorts before ``ev-00010``), and every subscriber sees the same sequence.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

# Yield to other tasks at least this often at full speed, so consumers keep up.
YIELD_EVERY = 64


class ReplayError(ValueError):
    pass


class BusClosed(ReplayError):
    """The bus was closed or aborted while a delivery was being published."""


@dataclass(frozen=True, slots=True)
class Delivery:
    """One event as delivered: its position in the replay, its world time and the event.

    ``ts`` is the consumer's "now" while it handles this delivery: a feature window ends at
    ``ts``, and ``seq`` orders events within the same second."""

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
    """Replay progress: the world time of the latest event the replayer has started to publish.

    It never moves backwards. Consumers can be behind it by the deliveries in their queues, so
    it is not a consumer's "now": that is the ``ts`` of the delivery being handled. A delivery
    counts as started once its fan-out begins: if someone else closes or aborts the bus while it
    waits for room, the replay stops without handing it to anyone, and the clock (and the
    replayer's position at full speed) still reports its time; ``Replayer.published`` counts
    only deliveries handed to every interested subscriber."""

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
    """Events in delivery order: by timestamp, then event id as text (as the store's ``ORDER BY
    ts, event_id``), so ids must be zero-padded to sort in time order. Ids must be unique."""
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


class Timer(Protocol):
    """Real time for pacing: ``now`` in seconds, and a wait that ends early when ``wake`` is set."""

    def now(self) -> float: ...

    async def wait(self, wake: asyncio.Event, delay: float) -> None: ...


class MonotonicTimer:
    """The default timer: the monotonic clock that asyncio's own scheduling uses."""

    def now(self) -> float:
        return time.monotonic()

    async def wait(self, wake: asyncio.Event, delay: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(wake.wait(), delay)


class Subscription:
    """One subscriber's bounded stream: deliveries in publish order, then :data:`END` for good.

    The end is a state, not a queued item, so ending never waits for room and is never lost or
    repeated. After the bus closes, the deliveries already queued come first; after an abort
    they are dropped. A publisher waiting for room when the bus ends is refused, so nothing can
    follow :data:`END`."""

    def __init__(self, name: str, channels: frozenset[str] | None, maxsize: int) -> None:
        self.name = name
        self.channels = channels
        self._maxsize = maxsize
        self._items: deque[Delivery] = deque()
        self._ended = False
        self._wake = asyncio.Event()

    def _notify(self) -> None:
        # Wakes every task waiting now; later waiters wait on a fresh event.
        self._wake.set()
        self._wake = asyncio.Event()

    def qsize(self) -> int:
        return len(self._items)

    def wants(self, delivery: Delivery) -> bool:
        return self.channels is None or delivery.channel in self.channels

    async def get(self) -> Delivery | _End:
        while not self._items and not self._ended:
            await self._wake.wait()
        if not self._items:
            return END
        item = self._items.popleft()
        self._notify()
        return item

    def __aiter__(self) -> Subscription:
        return self

    async def __anext__(self) -> Delivery:
        item = await self.get()
        if isinstance(item, _End):
            raise StopAsyncIteration
        return item

    async def _wait_for_room(self) -> None:
        while not self._ended and len(self._items) >= self._maxsize:
            await self._wake.wait()

    def _append(self, delivery: Delivery) -> None:
        self._items.append(delivery)
        self._notify()

    def _end(self, *, drop: bool) -> None:
        if drop:
            self._items.clear()
        self._ended = True
        self._notify()


class Bus:
    """Fan-out of deliveries to named subscribers, each with its own bounded stream.

    A full stream makes the publisher wait, so a slow consumer slows the replay down instead of
    letting memory grow. Publishing is serialized: one delivery's fan-out finishes before the
    next one starts, so every subscriber receives deliveries in the same order, even when several
    tasks publish. A delivery is handed to every interested subscriber at once, after all of them
    have room: a publish that is cancelled or refused while it waits has given it to none, so
    every subscriber always holds the same prefix of the sequence."""

    def __init__(self, maxsize: int = 1000) -> None:
        if maxsize < 1:
            raise ReplayError("A subscriber stream must hold at least one delivery.")
        self.maxsize = maxsize
        self._subscribers: list[Subscription] = []
        self._closed = False
        self._fanout = asyncio.Lock()
        self._end_listeners: list[Callable[[], None]] = []

    @property
    def closed(self) -> bool:
        return self._closed

    def subscribe(self, name: str, *, channels: Collection[str] | None = None) -> Subscription:
        """A stream of the deliveries of ``channels`` (all if None), then :data:`END`."""
        if self._closed:
            raise ReplayError("The bus is closed.")
        if any(s.name == name for s in self._subscribers):
            raise ReplayError(f"A subscriber named {name!r} already exists.")
        subscription = Subscription(name, frozenset(channels) if channels is not None else None, self.maxsize)
        self._subscribers.append(subscription)
        return subscription

    async def publish(self, delivery: Delivery, *, start: Callable[[], bool] | None = None) -> bool:
        """Hand ``delivery`` to every interested subscriber, waiting until all have room.

        ``start``, if given, runs once this publish has the fan-out to itself and before anything
        is queued; if it returns False nothing is published and this returns False. Returns True
        once the delivery is queued everywhere. Raises :class:`BusClosed` if the bus is closed,
        before or while this runs; nothing is queued then."""
        async with self._fanout:
            if self._closed:
                raise BusClosed("The bus is closed.")
            if start is not None and not start():
                return False
            interested = [s for s in self._subscribers if s.wants(delivery)]
            # Only this task adds to the streams while it holds the lock, so room, once there,
            # stays: after one pass every stream has room (or the bus has ended).
            for subscriber in interested:
                await subscriber._wait_for_room()
            if self._closed:
                raise BusClosed("The bus was closed while a delivery waited for room.")
            for subscriber in interested:  # no await: all or none
                subscriber._append(delivery)
            return True

    def on_end(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` when the bus is closed or aborted (at once if it already is). Every
        callback runs even if an earlier one raises; the first error is raised afterwards."""
        if self._closed:
            callback()
        else:
            self._end_listeners.append(callback)

    def close(self) -> None:
        """End every stream after the deliveries already queued. Never waits; idempotent."""
        self._end(drop=False)

    def abort(self) -> None:
        """End every stream at once, dropping queued deliveries; a publisher waiting for room is
        refused. Used when a replay fails or is cancelled. Idempotent."""
        self._end(drop=True)

    def _end(self, *, drop: bool) -> None:
        self._closed = True
        for subscriber in self._subscribers:
            if not subscriber._ended or drop:
                subscriber._end(drop=drop)
        listeners, self._end_listeners = self._end_listeners, []
        error: BaseException | None = None
        for callback in listeners:
            try:
                callback()
            except BaseException as exc:  # raised below, after the others ran
                error = error or exc
        if error is not None:
            raise error


class Replayer:
    """Publishes deliveries to a bus in order, at a chosen speed.

    ``speed`` is world seconds per real second (3600: one world hour per second). ``None``
    replays as fast as the consumers allow. The replay keeps a position in world time that moves
    at ``speed``; an event is published when the position reaches it. Changing the speed keeps
    the position reached, a pause freezes it and resume continues from it; it never runs past the
    last event. A pause stops the next delivery from starting, even one already waiting for
    another publisher to finish; one whose fan-out has started completes, so every subscriber
    still sees the same sequence. If someone else closes or aborts the bus, the replay
    stops there, without changing how the bus was ended, and returns the number published."""

    def __init__(
        self,
        events: Iterable[Mapping[str, Any]],
        *,
        clock: WorldClock | None = None,
        speed: float | None = None,
        timer: Timer | None = None,
    ) -> None:
        self.deliveries = order(events)
        self._last = self.deliveries[-1].ts if self.deliveries else None
        self.clock = clock or WorldClock()
        self._timer = timer or MonotonicTimer()
        self._speed = self._checked(speed)
        self._paused = False
        self._frozen: datetime | None = None  # the position while paused
        self._reached: datetime | None = None  # the position kept while not paced
        self._anchor: tuple[float, datetime] | None = None  # (real time, position) when paced
        self._wake = asyncio.Event()
        self.published = 0

    @staticmethod
    def _checked(speed: float | None) -> float | None:
        if speed is None:
            return None
        if (
            isinstance(speed, bool)
            or not isinstance(speed, int | float)
            or not math.isfinite(speed)
            or speed <= 0
        ):
            raise ReplayError("Speed must be a finite positive number, or None for full speed.")
        return float(speed)

    def _notify(self) -> None:
        self._wake.set()
        self._wake = asyncio.Event()

    def position(self) -> datetime | None:
        """How far the replay has got in world time; None before the first event."""
        if self._paused:
            return self._frozen
        if self._anchor is not None and self._speed is not None:
            real, world = self._anchor
            elapsed = (self._timer.now() - real) * self._speed
            if self._last is not None:  # bounded, so a high speed cannot overflow a timedelta
                elapsed = min(elapsed, max(0.0, (self._last - world).total_seconds()))
            return world + timedelta(seconds=elapsed)
        # Not paced: the position reached before (kept across full speed) or the last delivery.
        known = [t for t in (self._reached, self.clock.now() if self.clock.started else None) if t]
        return max(known) if known else None

    def _anchor_at(self, position: datetime | None) -> None:
        if position is not None:
            self._reached = position if self._reached is None else max(self._reached, position)
        self._anchor = (
            (self._timer.now(), position) if position is not None and self._speed is not None else None
        )

    @property
    def speed(self) -> float | None:
        return self._speed

    @speed.setter
    def speed(self, value: float | None) -> None:
        checked = self._checked(value)
        position = self.position()  # reached under the old speed
        self._speed = checked
        if not self._paused:
            self._anchor_at(position)
        self._notify()

    @property
    def paused(self) -> bool:
        return self._paused

    def pause(self) -> None:
        if self._paused:
            return
        self._frozen = self.position()
        self._paused = True
        self._anchor = None
        self._notify()

    def resume(self) -> None:
        if not self._paused:
            return
        position, self._frozen = self._frozen, None
        self._paused = False
        self._anchor_at(position)
        self._notify()

    def _delay(self, ts: datetime) -> float:
        if self._speed is None or self._anchor is None:
            return 0.0
        real, world = self._anchor
        return real + (ts - world).total_seconds() / self._speed - self._timer.now()

    async def _wait_until_due(self, ts: datetime, bus: Bus) -> None:
        # The state is read and the wake event taken without an await in between, so a change
        # (pause, resume, speed, the bus ending) is never missed; every wake-up checks again.
        while True:
            wake = self._wake
            if bus.closed:
                return
            if self._paused:
                await wake.wait()
                continue
            delay = self._delay(ts)
            if delay <= 0:
                return
            await self._timer.wait(wake, delay)

    def _start(self, delivery: Delivery) -> bool:
        # Runs with the fan-out to itself, so the state checked is the state the delivery
        # starts in: a pause while waiting for another publisher is seen here. The delay can
        # only have become positive in one way: a switch from full speed to a finite speed,
        # which anchors pacing at the last started event, behind this one. A slow-down or a
        # resume re-anchors at a position that had already reached this delivery.
        if self._paused or self._delay(delivery.ts) > 0:
            return False
        self.clock.advance(delivery.ts)
        if self._anchor is None and self._speed is not None:
            self._anchor_at(delivery.ts)
        return True

    async def run(self, bus: Bus) -> int:
        """Publish every delivery, then close the bus. Returns the number published.
        If the replay fails or is cancelled, the bus is aborted so consumers still see END,
        unless someone else has already ended it: their close or abort stands."""
        bus.on_end(self._notify)  # an ending bus wakes a paused or waiting replay
        try:
            for delivery in self.deliveries:
                while True:
                    await self._wait_until_due(delivery.ts, bus)
                    if bus.closed:
                        return self.published  # ended by someone else: leave it as they ended it
                    if await bus.publish(delivery, start=lambda d=delivery: self._start(d)):
                        break
                self.published += 1
                if self._speed is None and self.published % YIELD_EVERY == 0:
                    await asyncio.sleep(0)
        except BusClosed:
            return self.published  # closed or aborted by someone else while publishing
        except BaseException:
            if not bus.closed:
                # Every listener still runs (Bus._end), but a listener's error, whatever its type
                # (a cancellation too), must not replace the replay's own failure or
                # cancellation, which is what the caller has to see.
                with contextlib.suppress(BaseException):
                    bus.abort()
            raise
        bus.close()
        return self.published
