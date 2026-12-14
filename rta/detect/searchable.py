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

The measurement is wired into the replay of a live run by :mod:`rta.detect.tuning`
(docs/live-tuning.md).
"""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from rta.memory.errors import MekoError, ReservationExpired
from rta.memory.gateway import ATTEMPT_OUTCOMES, MemoryGateway
from rta.memory.ledger import MONTH_END_MARGIN, POLL_BUCKETS, Reservation, file_lock
from rta.memory.transport import SUPPORTED_TOOLS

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
    if skip - set(POLL_BUCKETS):
        raise ValueError(f"only the poll tools may be left unmetered: {sorted(POLL_BUCKETS)}")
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
    skip = frozenset(unmetered)  # once: an iterator would be used up by the first candidate
    for s in range(MAX_S, -1, -1):
        if fits(worlds, s, m, balance, own_cost, unmetered=skip):
            return s
    return 0


# ----- the measurement log (L10, L7, L11) ---------------------------------------------------------

EVENTS = ("sample", "poll", "listed", "measured", "late", "wait")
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
    polls: int = 0  # poll attempts logged, sent or not
    sent: int = 0  # poll attempts actually sent
    measurements: list[Measurement] = field(default_factory=list)
    late: list[tuple[str, str]] = field(default_factory=list)
    waits: list[float] = field(default_factory=list)
    largest_turn: int = 0
    turns: list[tuple[str, str, int]] = field(default_factory=list)  # (run, key, memories) seen
    sent_metered: Counter[tuple[str, str]] = field(default_factory=Counter)  # (run, tool) polls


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

    def poll(
        self,
        run: str,
        kind: str,
        key: str,
        tool: str,
        attempt: int,
        sent_at: datetime | None,
        outcome: str,
        metered: bool,
    ) -> None:
        """One attempt of a poll (a retry or a listing page is an attempt of its own): its actual
        send time and month, None if it was never sent."""
        self._append({
            "event": "poll", "run": run, "kind": kind, "key": key, "tool": tool, "attempt": attempt,
            "outcome": outcome, "metered": metered, "sent_at": None if sent_at is None else _stamp(sent_at),
            "month": None if sent_at is None else sent_at.astimezone(UTC).strftime("%Y-%m"),
        })  # fmt: skip

    def listed(self, run: str, key: str, memories: int) -> None:
        """A sampled turn's memories so far, logged as soon as a listing finds more."""
        self._append({"event": "listed", "run": run, "key": key, "memories": memories})

    def measured(self, item: Measurement) -> None:
        if item.status not in STATUSES:
            raise ValueError(f"unknown status: {item.status}")
        if (item.seconds is None) != (item.status != "found") or (
            item.seconds is not None and not _duration(item.seconds)
        ):
            raise ValueError("a found write or turn has a time in seconds, and nothing else has one")
        if type(item.memories) is not int or item.memories < 0:
            raise ValueError("memories is a count")
        self._append({
            "event": "measured", "run": item.run, "kind": item.kind, "key": item.key, "pack": item.pack,
            "status": item.status, "seconds": item.seconds, "memories": item.memories,
        })  # fmt: skip

    def late(self, run: str, memory_id: str) -> None:
        self._append({"event": "late", "run": run, "memory": memory_id})

    def wait(self, run: str, seconds: float, slept: float, at: datetime) -> None:
        """A tuning wait: its length (twice the longest time so far, or 10 minutes) and the part
        of it still to sleep at ``at`` (time the replay was held counts toward it)."""
        if not (_duration(seconds, MAX_WAIT) and _duration(slept, MAX_WAIT) and slept <= seconds):
            raise ValueError("a wait is a number of seconds")
        self._append({"event": "wait", "run": run, "seconds": seconds, "slept": slept, "at": _stamp(at)})

    # reading

    def measurements(self) -> list[Measurement]:
        return list(self._state().measurements)

    def turn_memories(self) -> list[tuple[str, str, int]]:
        """Every count of a measured turn's memories, in the log's order, as (run, key, memories):
        each ``listed`` line (so a measurement that never ended still counts) and each turn's
        ``measured`` line."""
        return list(self._state().turns)

    def sent_metered(self) -> dict[tuple[str, str], int]:
        """Per (run, tool): the poll attempts that were sent and that the ledger metered."""
        return dict(self._state().sent_metered)

    def samples(self) -> list[dict[str, Any]]:
        """Every run's ``sample`` line, in the log's order: its run, world, S and M. The first is
        the first live tuning run's, whose S and M are frozen."""
        return [{"run": run, **sample} for run, sample in self._state().samples.items()]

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
        (no more measurement can be made), also when no time-to-searchable was measured at all (no
        write or turn found in any live tuning run)."""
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

    def report(self, *, final: bool = False) -> dict[str, Any]:
        """What the freeze commit reports: S per run, the writes and turns measured per datapack
        and run, the poll attempts (logged and sent), the longest time, the last wait, the settle
        time and the assumption. The freeze commit uses ``final=True``: no live tuning run can be
        measured any more, so no time measured at all means the assumption failed."""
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
            "polls_sent": state.sent,
            "longest_seconds": self.longest(),
            "last_wait_seconds": state.waits[-1] if state.waits else None,
            "settle_seconds": self.settle_time(),
            "late_memories": len(state.late),
            "assumption_failed": self.assumption_failed(final=final),
        }

    def _state(self) -> _State:
        state = _State()
        if not self.path.exists():
            return state
        with file_lock(self.lock_path):
            data = self.path.read_bytes()
        _require_whole_lines(data)
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeDecodeError:
            raise SearchableLogUnreadable(
                "the time-to-searchable log holds a line it cannot read; repair it first"
            ) from None
        for line in lines:  # a blank line too: it may be a record that was wiped
            try:
                _apply(json.loads(line, parse_constant=_no_constant, object_pairs_hook=_unique), state)
            except (ValueError, KeyError, TypeError, OverflowError):
                raise SearchableLogUnreadable(
                    "the time-to-searchable log holds a line it cannot read; repair it first"
                ) from None
        return state

    def _append(self, record: dict[str, Any]) -> None:
        entry = {"ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), **record}
        try:
            _validate(entry)  # the reader's own check: the writer never appends what it refuses
            line = json.dumps(entry, sort_keys=True, allow_nan=False) + "\n"
        except (ValueError, TypeError, OverflowError):
            raise ValueError("not a valid time-to-searchable record; nothing was written") from None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(self.lock_path):
            if self.path.exists():
                _require_whole_lines(self.path.read_bytes())
            with self.path.open("ab") as handle:
                handle.write(line.encode())
                handle.flush()
                os.fsync(handle.fileno())


def _require_whole_lines(data: bytes) -> None:
    """Fail closed on a log whose last line has no newline: a record left by a writer that died
    mid-write, or a whole record whose newline was lost. Neither is cut off nor glued onto: the
    log keeps every record, and an unfinished one needs the owner's repair, since the measurement
    it records may have happened (a late memory, say)."""
    if data and not data.endswith(b"\n"):
        raise SearchableLogUnreadable(
            "the time-to-searchable log ends in an unfinished line; repair it first"
        )


# The fields of each event, besides "event", "run" and "ts". Every record is checked against them
# before it is written and when it is read, so the writer can never append what the reader refuses.
FIELDS = {
    "sample": {"world", "s", "m"},
    "poll": {"kind", "key", "tool", "attempt", "outcome", "metered", "sent_at", "month"},
    "listed": {"key", "memories"},
    "measured": {"kind", "key", "pack", "status", "seconds", "memories"},
    "late": {"memory"},
    "wait": {"seconds", "slept", "at"},
}


def _validate(entry: Any) -> None:
    """Raise ValueError unless ``entry`` is a whole, consistent record of the log."""
    if not isinstance(entry, dict) or entry.get("event") not in EVENTS:
        raise ValueError
    kind = entry["event"]
    if set(entry) != FIELDS[kind] | {"event", "run", "ts"}:
        raise ValueError  # a field missing, or one it does not have
    if not _text(entry["run"]) or not _moment(entry["ts"]):
        raise ValueError
    if kind == "sample":
        s, m = entry["s"], entry["m"]
        ok = _text(entry["world"]) and type(s) is int and type(m) is int and 0 <= s <= MAX_S and m >= MIN_M
    elif kind == "poll":
        sent_at = entry["sent_at"]
        sent = sent_at is not None and _moment(sent_at)
        ok = (
            entry["kind"] in ("write", "turn")
            and _text(entry["key"])
            and entry["tool"] in SUPPORTED_TOOLS
            and type(entry["attempt"]) is int
            and entry["attempt"] >= 0
            and entry["outcome"] in ATTEMPT_OUTCOMES
            and type(entry["metered"]) is bool
            and (sent_at is None or sent)
            # The month of its send, None if it was never sent.
            and entry["month"] == (_month(sent_at) if sent else None)
            # An attempt never sent has no send time, one Meko answered has one; attempt 0 is a
            # call refused before the gateway made an attempt for it.
            and not (entry["outcome"] in NEVER_SENT and sent_at is not None)
            and not (entry["outcome"] in ANSWERED and sent_at is None)
            and (entry["attempt"] > 0 or (entry["outcome"] == "skipped" and not entry["metered"]))
        )
    elif kind == "listed":
        ok = _text(entry["key"]) and _count(entry["memories"])
    elif kind == "measured":
        seconds, memories = entry["seconds"], entry["memories"]
        ok = (
            entry["kind"] in ("write", "turn")
            and _text(entry["key"])
            and entry["pack"] in SEARCH_TOOL
            and entry["status"] in STATUSES
            and _count(memories)
            # A time exactly for a found write or turn.
            and (seconds is None) == (entry["status"] != "found")
            and (seconds is None or _duration(seconds))
            and _measurement_consistent(entry["kind"], entry["pack"], entry["status"], memories)
        )
    elif kind == "late":
        ok = _text(entry["memory"])
    else:  # wait
        ok = (
            _duration(entry["seconds"], MAX_WAIT)
            and _duration(entry["slept"], MAX_WAIT)
            and entry["slept"] <= entry["seconds"]  # the part still to sleep is part of the wait
            and _moment(entry["at"])
        )
    if not ok:
        raise ValueError


# Attempt outcomes that never left (see ``ATTEMPT_OUTCOMES``), and those Meko answered.
NEVER_SENT = frozenset({"not_sent", "ledger_refused", "skipped"})
ANSWERED = frozenset({"answered", "rate_limited", "quota"})


def _measurement_consistent(kind: str, pack: str, status: str, memories: int) -> bool:
    """A write has no memories of its own and always extracts; a turn is in the signals datapack,
    has no memory exactly when it is non-extracting, and one at least when found or not found (a
    stopped turn may have any number so far)."""
    if kind == "write":
        return memories == 0 and status != "non_extracting"
    if pack != "signals":
        return False
    if status == "non_extracting":
        return memories == 0
    return memories > 0 or status == "stopped"


def _apply(entry: Any, state: _State) -> None:
    _validate(entry)
    kind = entry["event"]
    if kind == "sample":
        state.samples[entry["run"]] = {"s": entry["s"], "m": entry["m"], "world": entry["world"]}
    elif kind == "poll":
        state.polls += 1
        state.sent += entry["sent_at"] is not None
        if entry["sent_at"] is not None and entry["metered"]:
            state.sent_metered[(entry["run"], entry["tool"])] += 1
    elif kind == "listed":
        state.largest_turn = max(state.largest_turn, entry["memories"])
        state.turns.append((entry["run"], entry["key"], entry["memories"]))
    elif kind == "measured":
        memories = entry["memories"]
        state.measurements.append(
            Measurement(
                entry["run"], entry["kind"], entry["key"], entry["pack"], entry["status"], entry["seconds"],
                memories,
            )
        )  # fmt: skip
        state.largest_turn = max(state.largest_turn, memories if entry["kind"] == "turn" else 0)
        if entry["kind"] == "turn":
            state.turns.append((entry["run"], entry["key"], memories))
    elif kind == "late":
        state.late.append((entry["run"], entry["memory"]))
    else:  # wait
        state.waits.append(float(entry["seconds"]))


def _text(value: Any) -> bool:
    return type(value) is str and value != ""


def _count(value: Any) -> bool:
    return type(value) is int and value >= 0


def _moment(value: Any) -> bool:
    """Whether ``value`` is an ISO 8601 time with its offset."""
    if type(value) is not str:
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def _month(value: str) -> str:
    return datetime.fromisoformat(value).astimezone(UTC).strftime("%Y-%m")


# The longest time the log takes (a week). A measurement spans 600 seconds plus its polls' retry and
# rate-limit waits, a wait twice the longest time: far less. A bound keeps every sum, doubling and
# ``timedelta`` made from a logged time finite.
MAX_SECONDS = 7 * 24 * 3600
MAX_WAIT = 2 * MAX_SECONDS  # a wait is twice the longest time


def _duration(value: Any, limit: float = MAX_SECONDS) -> bool:
    """Whether ``value`` is a number of seconds: finite, from 0 to ``limit`` (a bool is no
    number)."""
    if type(value) not in (int, float):
        return False
    try:
        number = float(value)  # an int too large for a float is no time either
    except OverflowError:
        return False
    return math.isfinite(number) and 0 <= number <= limit


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object whose keys are all different: a repeated key makes the record ambiguous."""
    entry = dict(pairs)
    if len(entry) != len(pairs):
        raise ValueError("a repeated key")
    return entry


def _no_constant(token: str) -> Any:
    raise ValueError(f"not a JSON number: {token}")  # NaN, Infinity and -Infinity


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="milliseconds")


# ----- the measurement (L4) -----------------------------------------------------------------------


class MeasurementStopped(Exception):
    """The measurement stops without a result (``stopped``): its write or turn needs a wait like
    an unmeasured one. A turn already missed at its seventh poll is recorded as ``not_found``
    instead (see :func:`measure_turn`)."""


class PollCutoff(MeasurementStopped):
    """Raised by the cutoff guard just before a poll (or a retry or page of one) would be reserved
    and sent in the named month: the measurement stops without a result."""


class ClockWentBack(MeasurementStopped):
    """The clock read earlier than one already seen in this measurement (beyond
    ``CLOCK_TOLERANCE``), or a wait ended before its deadline: its times cannot be trusted, so the
    measurement stops without a result."""


# How far a clock reading may fall behind the latest moment seen (a reading, or the deadline of a
# wait) before the measurement stops. A smaller step back is kept: an actual send time is so never
# more than this before an earlier reading or its planned poll (one planned 5 seconds after the
# write may be measured at 4.9 seconds).
CLOCK_TOLERANCE = 0.1


class _ClockHistory:
    """The measurement gateway's clock (see :func:`guard_polls`): the gateway's, its ledger's, the
    cutoff guard's and the measurement's own readings all go through it, and each is kept, in
    order, for the measurement's :class:`_Watch`."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.moments: list[datetime] = []

    def __call__(self) -> datetime:
        now = self.clock()
        self.moments.append(now)
        return now


class _Watch:
    """The clock history of one measurement, from the write or the end of the turn on: every
    reading taken through the measurement gateway's clock, in order, must be no more than
    ``CLOCK_TOLERANCE`` earlier than the latest moment seen, and no wait may end more than the
    tolerance before its deadline (which then counts as seen; a late end is fine)."""

    def __init__(self, history: _ClockHistory, since: datetime | None) -> None:
        self.history, self.latest = history, since
        self.cursor = len(history.moments)

    def see(self, moment: datetime) -> None:
        if self.latest is not None and (self.latest - moment).total_seconds() > CLOCK_TOLERANCE:
            raise ClockWentBack("the clock went back during a time-to-searchable measurement")
        if self.latest is None or moment > self.latest:
            self.latest = moment

    def sync(self) -> None:
        """Check every reading taken since the last check, in the order taken."""
        moments = self.history.moments
        while self.cursor < len(moments):
            moment = moments[self.cursor]
            self.cursor += 1
            self.see(moment)

    def read(self) -> datetime:
        now = self.history()
        self.sync()
        return now

    async def sleep_until(self, deadline: datetime, sleep: Sleep) -> None:
        """Sleep until ``deadline``. The clock must then read no more than the tolerance before it
        (a late wake-up is fine), and the deadline counts as seen, so no later reading may fall
        more than the tolerance before it."""
        remaining = (deadline - self.read()).total_seconds()
        if remaining <= 0:
            return
        await sleep(remaining)
        woke = self.read()
        if (deadline - woke).total_seconds() > CLOCK_TOLERANCE:  # before its deadline
            raise ClockWentBack("a time-to-searchable wait ended before its deadline")
        if self.latest is None or deadline > self.latest:  # a late wake-up is no step back
            self.latest = deadline


class _CutoffThrottle:
    """The measurement gateway's throttle, wrapped: after the throttle's own wait, the gateway's
    last step before it reserves the call in the ledger and sends it, it refuses an attempt that
    would fall in the named month (retries and listing pages included, since each goes through
    here). Not sent, so not reserved, not counted and not in doubt."""

    def __init__(self, inner: Any, clock: Clock, named_month: str) -> None:
        self.inner, self.clock, self.named_month = inner, clock, named_month

    async def acquire(self) -> None:
        if self.inner is not None:
            await self.inner.acquire()
        if not polls_allowed(self.clock(), self.named_month):
            raise PollCutoff("no time-to-searchable poll is sent in the named month")


class _CutoffCheck:
    """The last check before a measurement call leaves, passed to the transport as the call's
    reservation: the transport calls :meth:`confirm` immediately before it sends (live Meko's with
    no await in between, FakeMeko first thing), for metered and unmetered calls alike. It confirms
    the ledger's reservation, if there is one, and then refuses the call if the clock, read last,
    falls in the named month. Not sent, so not in doubt."""

    def __init__(
        self,
        tool: str,
        inner: Reservation | None,
        clock: Clock,
        named_month: str,
        send: _Send,
    ) -> None:
        self.tool, self.inner, self.clock, self.named_month, self.send = tool, inner, clock, named_month, send

    def confirm(self) -> None:
        expired: ReservationExpired | None = None
        if self.inner is not None:
            try:
                self.inner.confirm()
            except ReservationExpired as exc:
                expired = exc
        # Read after the reservation's own check, so it is the last reading before the send; and a
        # reservation that expired because the named month came is reported as the cutoff.
        now = self.clock()
        if not polls_allowed(now, self.named_month):
            raise PollCutoff("no time-to-searchable poll is sent in the named month")
        if expired is not None:
            raise expired
        self.send.at = now  # the call leaves now: its actual send time


@dataclass
class _Send:
    """One call the measurement gateway handed to its transport, and the time its last check
    passed, when it left (None if it never did)."""

    tool: str
    at: datetime | None = None


class _CutoffConnection:
    """A connection whose every call carries a :class:`_CutoffCheck`."""

    def __init__(self, transport: _CutoffTransport, inner: Any) -> None:
        self.transport, self.inner = transport, inner

    async def call(
        self, tool: str, args: Mapping[str, Any], *, reservation: Reservation | None = None
    ) -> Any:
        t = self.transport
        send = _Send(tool)
        t.sends.append(send)
        check = _CutoffCheck(tool, reservation, t.history, t.named_month, send)
        return await self.inner.call(tool, args, reservation=check)


class _CutoffTransport:
    """The measurement gateway's transport, wrapped so that every call it sends, through a session
    (``connect``) or not, carries a :class:`_CutoffCheck`. Anything else is the inner transport's
    (its quota flag, cassette, uploads). ``sends`` lists every call handed to the transport, in
    order, with the time it left; ``history``, the measurement gateway's clock."""

    def __init__(self, inner: Any, history: _ClockHistory, named_month: str) -> None:
        self.inner, self.history, self.named_month = inner, history, named_month
        self.sends: list[_Send] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    async def connect(self) -> _CutoffConnection:
        connect = getattr(self.inner, "connect", None)
        connection = self.inner if connect is None else await connect()
        return _CutoffConnection(self, connection)

    async def call(
        self, tool: str, args: Mapping[str, Any], *, reservation: Reservation | None = None
    ) -> Any:
        return await (await self.connect()).call(tool, args, reservation=reservation)

    async def aclose(self) -> None:
        await self.inner.aclose()


def guard_polls(gateway: MemoryGateway, clock: Clock, named_month: str = NAMED_MONTH) -> None:
    """Install the cutoff guard on the gateway the measurement polls through (once). It needs a
    gateway whose transport meters its calls, as live Meko's does (and the dry run's FakeMeko):
    only such a gateway passes every attempt through its throttle before reserving it. Use a
    gateway of its own for the measurement, so that its refusals never degrade the arm's."""
    if isinstance(gateway.throttle, _CutoffThrottle):
        return
    if not gateway.transport.spends_quota or gateway.ledger is None:
        raise ValueError("the measurement polls through a gateway that meters its calls")
    # One clock for the gateway, its ledger, the guard and the measurement, which keeps every
    # reading in order, so the measurement can tell whether the clock went back (see _Watch).
    history = _ClockHistory(clock)
    gateway._clock = history  # the measurement's own gateway
    gateway.throttle = _CutoffThrottle(gateway.throttle, history, named_month)
    # The last check, at the send: every call the gateway sends carries a _CutoffCheck, which the
    # transport confirms immediately before the call leaves, metered or not (an unmetered tool has
    # no reservation for the transport to confirm otherwise).
    gateway.transport = _CutoffTransport(gateway.transport, history, named_month)
    # The hard stop: the ledger refuses to reserve an attempt that would count in the named month,
    # with the same clock reading that decides its months (scope "named-month"), however long the
    # step between the throttle and the reservation took. A copy of the gateway's ledger, so no
    # other gateway sharing that ledger object is affected; it reads the same file.
    gateway.ledger = replace(
        gateway.ledger, refuse_months=gateway.ledger.refuse_months | {named_month}, clock=history
    )


class _Poller:
    """Sends the polls of one measured write or turn and logs every attempt the gateway made for
    each, retries and listing pages included, from the gateway's attempt log: its tool, attempt
    number, actual send time (None unless it left), outcome and whether the ledger metered it.
    Every poll and every retry is so taken out of the per-world cost. An attempt left when its last
    check passed (see :class:`_CutoffCheck`), immediately before the transport sent it, and its
    actual send time is that check's clock reading, not the earlier time the gateway stamped on
    it. The gateway sends one poll at a time, so its attempts given a send time match, in order,
    the calls its transport was handed.

    A poll's result is decided by the clock read once the call has come back, however it came
    back (an answer, a refusal, an error, a degraded gateway, the guard): at or after the cutoff
    (see :func:`polls_allowed`), the poll raises :class:`PollCutoff`, so the measurement stops
    (see :class:`MeasurementStopped`). Only before it is an answer used or a refusal a
    :class:`PollRefused`."""

    def __init__(
        self,
        gateway: MemoryGateway,
        log: SearchableLog,
        run: str,
        kind: str,
        key: str,
        clock: Clock,
        named_month: str,
        since: datetime | None = None,
    ) -> None:
        self.gateway, self.log, self.run, self.kind, self.key = gateway, log, run, kind, key
        self.clock, self.named_month = clock, named_month
        self.watch = _Watch(gateway.transport.history, since)  # a _CutoffTransport (see guard_polls)

    def _stop_if_cut_off(self) -> None:
        if _cut_off(self.gateway) or not polls_allowed(self.watch.read(), self.named_month):
            raise PollCutoff("no time-to-searchable poll is sent in the named month")

    async def send(self, tool: str, call: Callable[[], Awaitable[Any]]) -> tuple[Any, datetime | None]:
        """The call's result and the actual send time of its answered attempt (the last one, for
        a listing of several pages). Raises PollCutoff at the cutoff, PollRefused before it when
        Meko or the ledger refused the call, its retries ran out, or the gateway degraded."""
        self._stop_if_cut_off()
        attempts = self.gateway.attempt_log.attempts
        start = len(attempts)
        degradations = len(self.gateway.degradations)
        self._sends = self.gateway.transport.sends  # a _CutoffTransport (see guard_polls)
        self._first = len(self._sends)
        try:
            result = await call()
        except MeasurementStopped:
            self._log(attempts[start:])
            raise
        except MekoError:
            self._log(attempts[start:])
            self._stop_if_cut_off()
            raise PollRefused(
                f"a time-to-searchable poll ({tool}) was refused or its retries ran out"
            ) from None
        except BaseException:
            self._log(attempts[start:])
            raise
        made = self._log(attempts[start:])
        refused = result is None or getattr(result, "degraded", False)
        if refused and (not made or made[-1][0].outcome == "answered"):
            # Refused without an attempt of its own: the gateway was degraded already, or refused
            # this call (or a later listing page, after a page that was answered, perhaps after a
            # retry) at its budget check before making one. Logged as a call never sent.
            new = self.gateway.degradations[degradations:]
            self.log.poll(
                self.run, self.kind, self.key, new[-1].tool if new else tool, 0, None, "skipped", False
            )
        self._stop_if_cut_off()  # an answer that came back at or after the cutoff is not used
        if refused:
            raise PollRefused(f"a time-to-searchable poll ({tool}) was refused or degraded the gateway")
        answered = [at for a, at in made if a.outcome == "answered" and at is not None]
        return result, (answered[-1] if answered else None)

    def _log(self, new: Sequence[Any]) -> list[tuple[Any, datetime | None]]:
        """Log the poll's attempts, each with its actual send time, and return them with it."""
        made = [a for a in new if a.agent_id == self.gateway.agent_id and a.run_id == self.gateway.run_id]
        handed = self._sends[self._first :]
        stamped = [a for a in made if a.sent_at]  # each was handed to the transport next
        if len(stamped) != len(handed):
            raise RuntimeError("the measurement gateway sends one poll at a time")
        times = iter(send.at for send in handed)
        out = []
        for a in made:
            at = next(times) if a.sent_at else None
            self.log.poll(self.run, self.kind, self.key, a.tool, a.attempt, at, a.outcome, a.metered)
            out.append((a, at))
        # Every line logged first; then every clock reading taken for this poll (the gateway's, the
        # ledger's, the guard's after each throttle wait and at each send) is checked, in order.
        self.watch.sync()
        return out


def _cut_off(gateway: MemoryGateway) -> bool:
    """Whether the gateway stopped because its ledger refused an attempt in the named month."""
    return "named-month" in (gateway.degraded or "")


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
    top-k) until a hit carries its ``rta_key``. Its time-to-searchable is the actual send time of
    the poll that found it (after any retry or rate-limit wait), and each wait counts from the
    previous poll's actual send; anything found by the seventh poll counts. An attempt that would
    fall in the named month is not sent: the measurement stops without a result (``stopped``), and
    the write needs a wait like an unmeasured one, as for any poll that comes back at or after the
    cutoff. Raises :class:`PollRefused` on a refusal before it."""
    guard_polls(gateway, clock, named_month)
    poller = _Poller(gateway, log, run, "write", key, clock, named_month, since=written_at)
    tool = SEARCH_TOOL[pack]
    search = gateway.recall_behavior if pack == "signals" else gateway.recall_pattern_candidates
    anchor = written_at
    for wait in WAITS:
        try:
            await poller.watch.sleep_until(anchor + timedelta(seconds=wait), sleep)
            recall, sent = await poller.send(tool, lambda: search(text, limit=top_k))
            sent = sent or poller.watch.read()
        except MeasurementStopped:
            return _keep(log, Measurement(run, "write", key, pack, "stopped", None, 0))
        if any(hit.metadata.get("rta_key") == key for hit in recall.hits):
            return _keep(
                log, Measurement(run, "write", key, pack, "found", (sent - written_at).total_seconds(), 0)
            )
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
    """One listing of the signals datapack (every page, each logged as a poll): the one before a
    sampled turn, or the final one. None when no poll may be sent (the named month)."""
    guard_polls(gateway, clock, named_month)
    try:
        listing, _ = await _Poller(gateway, log, run, "turn", key, clock, named_month).send(
            "memory_get_all", lambda: gateway.list_memories("signals")
        )
    except MeasurementStopped:
        return None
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
    it only when the count differs from the last one seen (at the first poll, the listing taken
    just before the turn, ``before``). The turn's memories are the ids listed that were not in
    ``before``; their number is logged as soon as it grows (so a later failure cannot lose it). Each
    is searched with its own text, at that poll and every later one, until a hit carries its id;
    it is found at that search's actual send. Listing continues to the seventh poll. The turn's
    time-to-searchable is the time until its last memory is found; with no memory by the seventh
    poll it is ``non_extracting`` (not in the maximum), with one not found ``not_found``. A search
    at the seventh poll that misses its memory makes the turn ``not_found`` whatever becomes of
    that poll's other searches (still made): a later stop records it as ``not_found``, and a later
    refusal records it so before raising :class:`PollRefused`."""
    guard_polls(gateway, clock, named_month)
    poller = _Poller(gateway, log, run, "turn", key, clock, named_month, since=ended_at)
    anchor, count, listing = ended_at, len(before), before
    memories: dict[str, str] = {}
    found: dict[str, datetime] = {}
    missed = False  # a search at the seventh poll came back without its memory: not found

    def result(status: str, seconds: float | None) -> TurnResult:
        return TurnResult(
            _keep(log, Measurement(run, "turn", key, "signals", status, seconds, len(memories))), listing
        )

    for number, wait in enumerate(WAITS, start=1):
        try:
            await poller.watch.sleep_until(anchor + timedelta(seconds=wait), sleep)
            now_count, sent = await poller.send(
                "datapack_describe", lambda: gateway.count_memories("signals")
            )
            anchor = sent or poller.watch.read()
            if now_count != count:
                count = now_count
                listed, _ = await poller.send("memory_get_all", lambda: gateway.list_memories("signals"))
                listing = frozenset(memory.id for memory in listed.memories)
                known = len(memories)
                for memory in listed.memories:
                    if memory.id not in before:
                        memories.setdefault(memory.id, memory.text)
                if len(memories) > known:
                    log.listed(run, key, len(memories))
            for memory_id, text in memories.items():
                if memory_id in found:
                    continue
                recall, hit_sent = await poller.send(
                    "memory_search", lambda text=text: gateway.recall_behavior(text, limit=top_k)
                )
                if any(h.id == memory_id for h in recall.hits):
                    found[memory_id] = hit_sent or poller.watch.read()
                elif number == len(WAITS):
                    # Not found by the seventh poll: the turn is not found, whatever becomes of
                    # the searches still to come (they are still made).
                    missed = True
        except MeasurementStopped:
            return result("not_found" if missed else "stopped", None)
        except PollRefused:
            if missed:  # recorded before the refusal ends the tuning run
                result("not_found", None)
            raise
    if not memories:
        return result("non_extracting", None)
    if len(found) < len(memories):
        return result("not_found", None)
    return result("found", (max(found.values()) - ended_at).total_seconds())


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
    wait is logged with its length, which the settle time must reach (L11), also one that time in
    which the replay was held used up (slept 0)."""

    def __init__(self, log: SearchableLog, run: str, *, clock: Clock, sleep: Sleep) -> None:
        self.log, self.run, self.clock, self.sleep = log, run, clock, sleep
        self.last: datetime | None = None
        self._logged: datetime | None = None  # the mark whose wait was logged last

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
        # Never more than the wait itself, even if the clock went back past the last mark.
        remaining = min(length, max(0.0, (self.last + timedelta(seconds=length) - now).total_seconds()))
        if self._logged != self.last or remaining > 0:
            # Logged once per mark, also when the hold used it up (slept 0): its length counts (L11).
            self.log.wait(self.run, length, remaining, now)
            self._logged = self.last
        if remaining > 0:
            await self.sleep(remaining)
        return remaining
