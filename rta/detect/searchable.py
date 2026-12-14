"""Time-to-searchable bookkeeping for the live tuning runs (L4, L7, L10, L11 and L13 of
docs/tuning-freeze.md; the evaluation protocol's "Measuring time-to-searchable" and "Poll budget";
docs/time-to-searchable.md).

What is here:

- **The measurement** of one sampled explicit write (:func:`measure_write`) and of one sampled
  logged turn (:func:`measure_turn`): polls planned at 5, 15, 35, 75, 155, 315 and 600 seconds,
  each wait counted from the previous poll's actual send; the final listing and the late memories
  (:func:`late_memories`).
- **The poll budget** (:func:`worst_case`, :func:`fit_sample_size`): S and M are inputs; the worst
  case of a tuning world's polls per ledger bucket, every call counted five times, and the largest
  S (20 at most) whose worst case, plus the worlds' own expected cost, fits the month's balance.
- **No poll in the named month** (:func:`polls_allowed`): none in January 2027, and none from
  31 Dec 2026 23:50 UTC, when the ledger starts counting an attempt in both months.
- **The measurement log** (:class:`SearchableLog`): one append-only JSONL file next to the quota
  ledger (``meko-searchable.jsonl``) that keeps every poll, every measurement, every late memory
  and every wait of every live tuning run, superseded runs included (L10), and derives from them
  the longest time-to-searchable, whether the settle-time assumption failed, the wait before each
  model call or memory read (L7) and the settle time, at least the last wait (L11).

Wiring the measurement into the replay of a live tuning run (holding the replay while it runs) is
not done yet: live tuning runs stay refused (docs/live-runs.md).
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from rta.memory.gateway import MemoryGateway
from rta.memory.ledger import MONTH_END_MARGIN, POLL_BUCKETS, file_lock, heal_torn_tail

SEARCHABLE_LOG = "meko-searchable.jsonl"  # next to the ledger
# Planned poll times after a write (or the end of a turn), and the waits between them: each wait
# counts from the previous poll's actual send.
SCHEDULE: tuple[int, ...] = (5, 15, 35, 75, 155, 315, 600)
WAITS: tuple[int, ...] = tuple(b - a for a, b in zip((0, *SCHEDULE), SCHEDULE, strict=False))
FINAL_LISTING_AFTER = 600  # seconds after the last sampled turn's measurement ends
FIRST_WAIT = 600  # seconds: the wait before the first measurement (10 minutes)
MAX_S = 20
MIN_M = 10
RETRIES = 5  # every call counts with every retry the schedule allows
PAGE = 100  # memory_get_all returns at most 100 memories per page
NAMED_MONTH = "2027-01"  # the month named for the reported runs (the owner's decision of 13 Dec 2026)
# The search tool an explicit write of each datapack is polled with: the arm's own read.
SEARCH_TOOL: Mapping[str, str] = {"signals": "memory_search", "patterns": "context_search"}

Pack = Literal["signals", "patterns"]
Clock = Callable[[], datetime]
Sleep = Callable[[float], Awaitable[None]]


class PollRefused(RuntimeError):
    """A poll that Meko or the ledger refused, or that degraded the gateway: not a "not found".
    The tuning run is an infrastructure failure (the protocol's "Measuring time-to-searchable")."""


class SearchableLogUnreadable(RuntimeError):
    """The measurement log holds a line it cannot read: it fails closed until it is repaired."""


# ----- no poll in the named month (L13) -----------------------------------------------------------


def polls_allowed(now: datetime, named_month: str = NAMED_MONTH) -> bool:
    """Whether a time-to-searchable poll (or a retry of one) may be sent at ``now``: never in the
    named month, and never once the ledger would count the attempt in it (from ten minutes before
    it starts, ``MONTH_END_MARGIN``): for January 2027, none from 31 Dec 2026 23:50 UTC."""
    year, month = (int(part) for part in named_month.split("-"))
    start = datetime(year, month, 1, tzinfo=UTC)
    end = datetime(year + month // 12, month % 12 + 1, 1, tzinfo=UTC)
    now = now.astimezone(UTC)
    return not (start - MONTH_END_MARGIN <= now < end + MONTH_END_MARGIN)


# ----- the poll budget (S and M) ------------------------------------------------------------------


@dataclass(frozen=True)
class WorldShape:
    """What a tuning world's measurement can poll: the explicit writes of each datapack the arm
    reads (in replay order, only their number matters) and its logged turns."""

    writes: Mapping[str, int]  # per datapack the arm reads: "signals", "patterns"
    turns: int


def worst_case(world: WorldShape, s: int, m: int, *, unmetered: Iterable[str] = ()) -> dict[str, int]:
    """The worst case of one tuning world's polls per ledger bucket, with sample size ``s`` and
    ``m`` memories per turn: seven searches for each sampled write; for each sampled turn, the
    listing before it, seven memory-count reads, seven listings and 7 x M searches; and the final
    listing after the last sampled turn. A listing counts all of its pages, for a signals
    datapack holding every explicit write and M memories for every turn. Every call counts five
    times (its retries). Poll tools in ``unmetered`` (a setting, after the isolated test) count in
    no bucket."""
    if s < 0 or m < MIN_M:
        raise ValueError(f"S is 0 or more and M at least {MIN_M}")
    skip = set(unmetered)
    out: dict[str, int] = {}

    def add(tool: str, bucket: str, calls: int) -> None:
        if tool in skip or calls <= 0:
            return
        out[bucket] = out.get(bucket, 0) + calls * RETRIES

    polls = len(SCHEDULE)
    for pack, writes in world.writes.items():
        add(SEARCH_TOOL[pack], SEARCH_TOOL[pack], polls * min(s, writes))
    turns = min(s, world.turns)
    if turns:
        pages = max(1, math.ceil((world.writes.get("signals", 0) + m * world.turns) / PAGE))
        listings = turns * (1 + polls) + 1  # before each turn, at each poll, and the final one
        add("memory_get_all", POLL_BUCKETS["memory_get_all"], listings * pages)
        add("datapack_describe", POLL_BUCKETS["datapack_describe"], turns * polls)
        add("memory_search", "memory_search", turns * polls * m)
    return out


def fits(
    worlds: Sequence[WorldShape],
    s: int,
    m: int,
    balance: Mapping[str, int],
    own_cost: Mapping[str, int],
    *,
    unmetered: Iterable[str] = (),
) -> bool:
    """Whether the worlds' worst cases with ``s``, plus their expected own cost, fit ``balance``
    (the unreserved balance of the month) in every bucket."""
    skip = frozenset(unmetered)
    need = dict(own_cost)
    for world in worlds:
        for bucket, calls in worst_case(world, s, m, unmetered=skip).items():
            need[bucket] = need.get(bucket, 0) + calls
    return all(calls <= balance.get(bucket, 0) for bucket, calls in need.items())


def fit_sample_size(
    worlds: Sequence[WorldShape],
    m: int,
    balance: Mapping[str, int],
    own_cost: Mapping[str, int],
    *,
    unmetered: Iterable[str] = (),
) -> int:
    """S: lowered from 20 until the worst case of the worlds, plus their own cost, fits the
    balance. 0 means no polls (the runs only take the waits). Set once, before the first live
    tuning run; a later run checks :func:`fits` with that S and makes no polls if it fails."""
    for s in range(MAX_S, -1, -1):
        if fits(worlds, s, m, balance, own_cost, unmetered=unmetered):
            return s
    return 0


# ----- the measurement log (L10, L7, L11) ---------------------------------------------------------

EVENTS = ("sample", "poll", "measured", "late", "wait")
STATUSES = ("found", "not_found", "non_extracting", "stopped")


@dataclass
class Measurement:
    run: str
    kind: str  # "write" or "turn"
    key: str
    pack: str
    status: str
    seconds: float | None
    memories: int


@dataclass
class _State:
    samples: dict[str, dict[str, Any]] = field(default_factory=dict)
    polls: int = 0
    measurements: list[Measurement] = field(default_factory=list)
    late: list[tuple[str, str]] = field(default_factory=list)
    waits: list[float] = field(default_factory=list)
    largest_turn: int = 0


class SearchableLog:
    """Every poll, measurement, late memory and wait of every live tuning run, superseded runs
    included: nothing is ever removed, since Meko's timing does not depend on the arm's
    configuration. Appended under a file lock and synced; a line it cannot read refuses every read
    (it fails closed). Nothing in it is secret: run ids, keys, memory ids, tools and times."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @classmethod
    def beside(cls, ledger_file: Path) -> SearchableLog:
        return cls(ledger_file.with_name(SEARCHABLE_LOG))

    @property
    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    # writing

    def sample(self, run: str, world: str, s: int, m: int) -> None:
        """A live tuning run's sample size and M, before its first poll."""
        self._append({"event": "sample", "run": run, "world": world, "s": s, "m": m})

    def poll(self, run: str, kind: str, key: str, tool: str, sent_at: datetime, outcome: str) -> None:
        self._append({
            "event": "poll", "run": run, "kind": kind, "key": key, "tool": tool, "outcome": outcome,
            "sent_at": _stamp(sent_at), "month": sent_at.astimezone(UTC).strftime("%Y-%m"),
        })  # fmt: skip

    def measured(self, item: Measurement) -> None:
        if item.status not in STATUSES:
            raise ValueError(f"unknown status: {item.status}")
        self._append({
            "event": "measured", "run": item.run, "kind": item.kind, "key": item.key, "pack": item.pack,
            "status": item.status, "seconds": item.seconds, "memories": item.memories,
        })  # fmt: skip

    def late(self, run: str, memory_id: str) -> None:
        self._append({"event": "late", "run": run, "memory": memory_id})

    def wait(self, run: str, seconds: float, slept: float, at: datetime) -> None:
        """A tuning wait: its length (twice the longest time so far, or 10 minutes) and the part
        of it still to sleep at ``at`` (time the replay was held counts toward it)."""
        self._append({"event": "wait", "run": run, "seconds": seconds, "slept": slept, "at": _stamp(at)})

    # reading

    def measurements(self) -> list[Measurement]:
        return list(self._state().measurements)

    def longest(self) -> float | None:
        """The longest time-to-searchable over all live tuning runs (a found write, or a turn
        whose every memory was found), or None before the first."""
        times = [
            m.seconds for m in self._state().measurements if m.status == "found" and m.seconds is not None
        ]
        return max(times) if times else None

    def wait_seconds(self) -> float:
        """The wait before each model call or memory read after a write or turn that needs one
        (L7): twice the longest time-to-searchable so far, 10 minutes before the first."""
        longest = self.longest()
        return FIRST_WAIT if longest is None else 2 * longest

    def assumption_failed(self, *, final: bool = False) -> bool:
        """Whether the settle-time assumption failed in tuning: a sampled write or a turn's memory
        not found by the seventh poll, or a late memory, in any live tuning run; with ``final``
        (no more measurement can be made), also when no live tuning run was measured at all."""
        state = self._state()
        if state.late or any(m.status == "not_found" for m in state.measurements):
            return True
        return final and not any(m.status == "found" for m in state.measurements)

    def settle_time(self) -> float | None:
        """The settle time to freeze (L11): twice the longest time-to-searchable, and at least the
        last wait the live tuning runs took. None before any measurement or wait."""
        state = self._state()
        longest = self.longest()
        candidates = [2 * longest] if longest is not None else []
        if state.waits:
            candidates.append(state.waits[-1])
        return max(candidates) if candidates else None

    def largest_turn(self) -> int:
        """The most memories one turn has produced in live tuning (it replaces M in later checks
        when it is larger)."""
        return self._state().largest_turn

    def report(self) -> dict[str, Any]:
        """What the freeze commit reports: S per run, the writes and turns measured per datapack
        and run, the longest time, the last wait, the settle time and the assumption."""
        state = self._state()
        measured: dict[str, dict[str, int]] = {}
        for item in state.measurements:
            if item.status == "stopped":
                continue
            where = "turns" if item.kind == "turn" else item.pack
            measured.setdefault(item.run, {}).setdefault(where, 0)
            measured[item.run][where] += 1
        return {
            "samples": {
                run: {"s": v["s"], "m": v["m"], "world": v["world"]} for run, v in state.samples.items()
            },
            "measured": measured,
            "polls": state.polls,
            "longest_seconds": self.longest(),
            "last_wait_seconds": state.waits[-1] if state.waits else None,
            "settle_seconds": self.settle_time(),
            "late_memories": len(state.late),
            "assumption_failed": self.assumption_failed(),
        }

    def _state(self) -> _State:
        state = _State()
        if not self.path.exists():
            return state
        with file_lock(self.lock_path):
            heal_torn_tail(self.path)
            lines = self.path.read_bytes().decode("utf-8", "replace").splitlines()
        for line in lines:
            if not line.strip():
                continue
            try:
                _apply(json.loads(line), state)
            except (ValueError, KeyError, TypeError):
                raise SearchableLogUnreadable(
                    "the time-to-searchable log holds a line it cannot read; repair it first"
                ) from None
        return state

    def _append(self, record: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(self.lock_path):
            heal_torn_tail(self.path)
            with self.path.open("ab") as handle:
                stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                handle.write((json.dumps({"ts": stamp, **record}, sort_keys=True) + "\n").encode())
                handle.flush()
                os.fsync(handle.fileno())


def _apply(entry: Any, state: _State) -> None:
    if not isinstance(entry, dict) or entry["event"] not in EVENTS or not isinstance(entry["run"], str):
        raise ValueError
    kind = entry["event"]
    if kind == "sample":
        s, m = entry["s"], entry["m"]
        if type(s) is not int or type(m) is not int or s < 0 or s > MAX_S or m < MIN_M:
            raise ValueError
        state.samples[entry["run"]] = {"s": s, "m": m, "world": str(entry["world"])}
    elif kind == "poll":
        datetime.fromisoformat(entry["sent_at"])
        state.polls += 1
    elif kind == "measured":
        status, seconds, memories = entry["status"], entry["seconds"], entry["memories"]
        if status not in STATUSES or entry["kind"] not in ("write", "turn") or type(memories) is not int:
            raise ValueError
        if seconds is not None and (not isinstance(seconds, int | float) or seconds < 0):
            raise ValueError
        if status == "found" and seconds is None:
            raise ValueError
        state.measurements.append(
            Measurement(
                entry["run"], entry["kind"], str(entry["key"]), str(entry["pack"]), status, seconds, memories
            )
        )
        state.largest_turn = max(state.largest_turn, memories if entry["kind"] == "turn" else 0)
    elif kind == "late":
        state.late.append((entry["run"], str(entry["memory"])))
    else:  # wait
        seconds, slept = entry["seconds"], entry["slept"]
        if not all(isinstance(v, int | float) and v >= 0 for v in (seconds, slept)):
            raise ValueError
        datetime.fromisoformat(entry["at"])
        state.waits.append(float(seconds))


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="milliseconds")


# ----- the measurement (L4) -----------------------------------------------------------------------


async def _await_poll(anchor: datetime, wait: int, clock: Clock, sleep: Sleep) -> datetime:
    """Sleep until ``wait`` seconds after ``anchor`` (the previous poll's actual send) and return
    the send time of the next poll."""
    remaining = (anchor + timedelta(seconds=wait) - clock()).total_seconds()
    if remaining > 0:
        await sleep(remaining)
    return clock()


async def measure_write(
    gateway: MemoryGateway,
    log: SearchableLog,
    run: str,
    pack: Pack,
    key: str,
    text: str,
    written_at: datetime,
    *,
    top_k: int,
    clock: Clock,
    sleep: Sleep,
    named_month: str = NAMED_MONTH,
) -> Measurement:
    """Poll one sampled explicit write with the arm's own read (its text as the query, the arm's
    top-k) until a hit carries its ``rta_key``. Its time-to-searchable is the send time of the
    poll that found it; anything found by the seventh poll counts. A poll that would fall in the
    named month is not sent: the measurement stops without a result (``stopped``), and the write
    needs a wait like an unmeasured one. Raises :class:`PollRefused` on a refusal."""
    anchor = written_at
    for wait in WAITS:
        sent = await _await_poll(anchor, wait, clock, sleep)
        if not polls_allowed(sent, named_month):
            return _keep(log, Measurement(run, "write", key, pack, "stopped", None, 0))
        if pack == "signals":
            recall = await gateway.recall_behavior(text, limit=top_k)
        else:
            recall = await gateway.recall_pattern_candidates(text, limit=top_k)
        if recall.degraded:
            log.poll(run, "write", key, SEARCH_TOOL[pack], sent, "refused")
            raise PollRefused("a time-to-searchable poll was refused or degraded the gateway")
        found = any(hit.metadata.get("rta_key") == key for hit in recall.hits)
        log.poll(run, "write", key, SEARCH_TOOL[pack], sent, "found" if found else "not_found")
        if found:
            seconds = (sent - written_at).total_seconds()
            return _keep(log, Measurement(run, "write", key, pack, "found", seconds, 0))
        anchor = sent
    return _keep(log, Measurement(run, "write", key, pack, "not_found", None, 0))


@dataclass(frozen=True)
class TurnResult:
    measurement: Measurement
    listing: frozenset[str]  # the ids of the last listing taken, to find late memories after it


async def take_listing(
    gateway: MemoryGateway,
    log: SearchableLog,
    run: str,
    key: str,
    clock: Clock,
    named_month: str = NAMED_MONTH,
) -> frozenset[str] | None:
    """One listing of the signals datapack (all pages), logged as a poll: the one before a
    sampled turn, or the final one. None when no poll may be sent (the named month)."""
    sent = clock()
    if not polls_allowed(sent, named_month):
        return None
    listing = await gateway.list_memories("signals")
    if listing is None:
        log.poll(run, "turn", key, "memory_get_all", sent, "refused")
        raise PollRefused("a time-to-searchable listing was refused or degraded the gateway")
    log.poll(run, "turn", key, "memory_get_all", sent, "listed")
    return frozenset(memory.id for memory in listing.memories)


async def measure_turn(
    gateway: MemoryGateway,
    log: SearchableLog,
    run: str,
    key: str,
    before: frozenset[str],
    ended_at: datetime,
    *,
    top_k: int,
    clock: Clock,
    sleep: Sleep,
    named_month: str = NAMED_MONTH,
) -> TurnResult:
    """Poll one sampled logged turn: each poll reads the signals datapack's memory count and lists
    it only when the count changed. The turn's memories are the ids listed that were not in
    ``before`` (the listing taken just before the turn); each is searched with its own text, at
    that poll and every later one, until a hit carries its id. Listing continues to the seventh
    poll. Its time-to-searchable is the time until its last memory is found; with no memory by the
    seventh poll it is ``non_extracting`` (not in the maximum), with one not found ``not_found``."""
    # The count compared at the first poll is that of the listing taken just before the turn.
    anchor, count, listing = ended_at, len(before), before
    memories: dict[str, str] = {}
    found: dict[str, datetime] = {}
    for wait in WAITS:
        sent = await _await_poll(anchor, wait, clock, sleep)
        if not polls_allowed(sent, named_month):
            return TurnResult(
                _keep(log, Measurement(run, "turn", key, "signals", "stopped", None, len(memories))), listing
            )
        now_count = await gateway.count_memories("signals")
        if now_count is None:
            log.poll(run, "turn", key, "datapack_describe", sent, "refused")
            raise PollRefused("a time-to-searchable memory count was refused or degraded the gateway")
        log.poll(run, "turn", key, "datapack_describe", sent, str(now_count))
        if now_count != count:
            count = now_count
            listed = await gateway.list_memories("signals")
            if listed is None:
                log.poll(run, "turn", key, "memory_get_all", sent, "refused")
                raise PollRefused("a time-to-searchable listing was refused or degraded the gateway")
            log.poll(run, "turn", key, "memory_get_all", sent, "listed")
            listing = frozenset(memory.id for memory in listed.memories)
            for memory in listed.memories:
                if memory.id not in before:
                    memories.setdefault(memory.id, memory.text)
        for memory_id, text in memories.items():
            if memory_id in found:
                continue
            recall = await gateway.recall_behavior(text, limit=top_k)
            if recall.degraded:
                log.poll(run, "turn", key, "memory_search", sent, "refused")
                raise PollRefused("a time-to-searchable poll was refused or degraded the gateway")
            hit = any(h.id == memory_id for h in recall.hits)
            log.poll(run, "turn", key, "memory_search", sent, "found" if hit else "not_found")
            if hit:
                found[memory_id] = sent
        anchor = sent
    if not memories:
        status, seconds = "non_extracting", None
    elif len(found) < len(memories):
        status, seconds = "not_found", None
    else:
        status, seconds = "found", (max(found.values()) - ended_at).total_seconds()
    return TurnResult(
        _keep(log, Measurement(run, "turn", key, "signals", status, seconds, len(memories))), listing
    )


def late_memories(
    log: SearchableLog, run: str, previous: frozenset[str], listing: frozenset[str], written: Iterable[str]
) -> list[str]:
    """The late memories between two listings: ids in ``listing`` that were not in ``previous``
    (the last listing of the previous turn's measurement) and are not the memory id of an
    explicit write made in between (``written``). Each is logged."""
    late = sorted(listing - previous - set(written))
    for memory_id in late:
        log.late(run, memory_id)
    return late


def _keep(log: SearchableLog, item: Measurement) -> Measurement:
    log.measured(item)
    return item


# ----- the waits (L7) -----------------------------------------------------------------------------


class Waits:
    """The tuning waits of one run: every write or turn that needs a wait (unmeasured, measured
    and not found, a turn with no memory, a measurement stopped) is marked; before each model call
    or memory read the run waits, counted from the last of them, twice the longest
    time-to-searchable measured so far in any live tuning run (10 minutes before the first). Each
    wait that still had time to run is logged with its length, which the settle time must reach
    (L11)."""

    def __init__(self, log: SearchableLog, run: str, *, clock: Clock, sleep: Sleep) -> None:
        self.log, self.run, self.clock, self.sleep = log, run, clock, sleep
        self.last: datetime | None = None

    def needs_wait(self, at: datetime) -> None:
        if self.last is None or at > self.last:
            self.last = at

    def mark(self, item: Measurement, at: datetime) -> None:
        """A measured write or turn needs a wait unless its measurement found it."""
        if item.status != "found":
            self.needs_wait(at)

    async def before_read(self) -> float:
        """Wait as needed before a model call or memory read; returns the seconds waited."""
        if self.last is None:
            return 0.0
        length = self.log.wait_seconds()
        now = self.clock()
        remaining = (self.last + timedelta(seconds=length) - now).total_seconds()
        if remaining <= 0:
            return 0.0
        self.log.wait(self.run, length, round(remaining, 3), now)
        await self.sleep(remaining)
        return remaining
