"""Quota ledger: the project's own hard stop for metered Meko calls.

On the Standard plan Meko does not block MCP conversation turns at the allowance, and overage
must stay off, so this ledger is the only guaranteed stop (research report, "Quotas, rate limits
and latency"). Every metered attempt is written **before** the call is sent and counts whatever
its outcome, and is synced to disk before the call is sent, so a crash or power loss cannot lose an
attempt Meko may already have accepted. Counters are per calendar month in UTC, like Meko's, and
optionally per run. An attempt reserved within minutes of midnight at the end of a month counts in
both months, because the clocks of Meko and of this machine may disagree in either direction.

A reservation (:class:`Reservation`) names the months it counted the attempt in, and the call may
leave only while they cover the clock: the transport checks this immediately before it sends, so
a process paused after reserving (a suspended machine, a stalled disk) cannot send the call into
a month that did not count it.

The file is append-only JSONL. Every read and write happens under one lock, and a record is only
counted once the whole batch it arrived in has been read and checked. A record that cannot be read
makes the ledger refuse every metered call until the file is repaired (fail closed). So does a file
that disappears, shrinks, is replaced or is rewritten below its cursor after this ledger counted
records from it: its counts are no longer the file's, and records appended after such a change
could otherwise be skipped or miscounted. A fresh ledger reads a repaired file. A file that cannot
be read or written at all (a missing permission, a full disk, a file where its folder should be)
refuses calls the same way, with a fixed message: the file system's error names the path, which
may hold anything, so it is neither the cause nor the context of the refusal.

Two limits sit on top of the monthly caps. A ledger made for one run (``run_id``) may have
per-run caps (``run_caps``), the evaluation protocol's per-world allocation ("How many worlds run
live", step 2; :func:`allocation_for` computes it). And a named traffic *pool* (the study's
reported runs, say) may hold a reservation per bucket for one month (:meth:`QuotaLedger.reserve_pool`,
step 3): calls of a ledger with another pool, or none, are refused once they would leave less than
the unspent part of that reservation under the cap, so other traffic can never spend it.

The ledger records the gateway's own calls. The Meko portal and the research spikes use the same
allowance without passing through it, which is why the monthly caps sit below the allowance. Before
a live world the owner's portal reading is reconciled (:meth:`QuotaLedger.reconcile`): when it is
higher, one ``adjust`` record adds the difference, so from then on the month's count also holds
calls made outside the gateway.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType

from rta.memory.errors import BudgetExceeded, LedgerCorrupt, ReservationExpired

# The time-to-searchable measurement's poll tools that have no obvious bucket ("Measuring
# time-to-searchable" in the evaluation protocol). Whether Meko meters them is not known yet (the
# owner measures it, item L8 of docs/tuning-freeze.md), so they are metered conservatively, as
# memory searches (the bucket a poll draws on in the worst case), until a ledger is told they are
# not (``QuotaLedger.unmetered``, set from ``RTA_MEKO_METER_*`` by ``rta.memory.metering``).
POLL_BUCKETS: Mapping[str, str] = MappingProxyType(
    {
        "datapack_describe": "memory_search",
        "memory_get_all": "memory_search",
    }
)

# Metered tools and the allowance each one draws on. ``selflearning_verify`` replays a saved
# search and counts as a context search; reading the search log (``selflearning_query_log``) is counted
# as one too, to be safe, because whether Meko meters it is not known; ``memory_update`` is counted as
# an add to be safe.
# Whether Meko meters a knowledge-base upload or a status poll is not known: an upload is counted
# in a bucket of its own (``kb_upload``, as the research spikes counted it), and a status poll
# as a knowledge-base search, to be safe.
TOOL_BUCKETS: Mapping[str, str] = MappingProxyType(
    {
        "conversation_add_message": "turns",
        "memory_search": "memory_search",
        "context_search": "context_search",
        "selflearning_query_log": "context_search",
        "selflearning_verify": "context_search",
        "knowledgebase_search": "kb_search",
        "knowledgebase_document_status": "kb_search",
        "knowledgebase_upload_document": "kb_upload",
        "memory_add": "memory_add",
        "memory_update": "memory_add",
        **POLL_BUCKETS,
    }
)

# Budgeted monthly caps (research report, quota table): below the Standard allowance where the
# allowance is known, at the lower public figure where it is not yet confirmed.
MONTHLY_CAPS: Mapping[str, int] = MappingProxyType(
    {
        "turns": 9_000,
        "memory_search": 2_500,
        "context_search": 2_500,
        "kb_search": 2_500,
        "kb_upload": 50,  # the project's own cap, not an allowance: six playbooks need six uploads
        "memory_add": 30_000,
    }
)


# The protocol's allocation per live world: ceil(ALLOCATION_FACTOR * cost) per bucket ("How many worlds
# run live", step 2), as a fraction so that the ceiling is exact.
ALLOCATION_FACTOR = (5, 4)


def allocation_for(costs: Mapping[str, int]) -> dict[str, int]:
    """The per-run caps of one live world, ceil(1.25 * cost) in every metered bucket (the cost is
    the larger of the two tuning worlds' counts, step 1). A bucket missing from ``costs`` cost
    nothing and gets an allocation of 0, so every bucket has a cap. For ``QuotaLedger.run_caps``."""
    numerator, denominator = ALLOCATION_FACTOR
    allocation: dict[str, int] = dict.fromkeys(MONTHLY_CAPS, 0)
    for bucket, cost in costs.items():
        if bucket not in MONTHLY_CAPS:
            raise ValueError(f"not a metered bucket: {bucket!r}")
        if not _whole(cost):
            raise ValueError(f"the cost of {bucket} must be a whole number of calls, 0 or more")
        allocation[bucket] = -(-cost * numerator // denominator)
    return allocation


def _whole(value: object) -> bool:
    """A whole number of calls, 0 or more (not a bool)."""
    return type(value) is int and value >= 0


# An attempt reserved this close to midnight at a month boundary counts in both months.
MONTH_END_MARGIN = timedelta(minutes=10)
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
# Matched whole (``fullmatch``) and in ASCII digits only: ``$`` also matches before a final
# newline, and ``\d`` takes any script's digits, which ``int`` reads too.
_MONTH = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])")
_POOL = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


def _now() -> datetime:
    return datetime.now(UTC)


def heal_torn_tail(path: Path) -> None:
    """Cut off a last line without its newline. Called under the file's lock, where no writer is
    active, so such a line was left by a writer that died mid-write: its record never took effect
    (the ledger writes before sending, the write index before sending), and the next record must
    not be glued onto it."""
    if not path.exists():
        return
    with path.open("r+b") as handle:
        size = handle.seek(0, 2)
        if size == 0:
            return
        handle.seek(size - 1)
        if handle.read(1) == b"\n":
            return
        handle.seek(0)
        data = handle.read()
        handle.truncate(data.rfind(b"\n") + 1)


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    """An exclusive lock on ``path`` (created if missing), held by the OS for this process:
    released when the block ends or the process dies, on Windows and POSIX alike."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:  # LK_LOCK gives up after ~10 s; keep waiting
                    continue
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class _Unreadable(Exception):
    pass


@dataclass(frozen=True)
class Reservation:
    """One attempt the ledger counted, and the months it counted it in (one, or both months near
    midnight at the end of a month).

    The call may leave only while these months cover the clock, that is while every month Meko's
    clock may show (ours, give or take ``MONTH_END_MARGIN``) is one of them. An attempt reserved at
    23:45 on the last day of a month counts in that month alone and may leave until 23:50; one
    reserved at 23:55 counts in both months and may leave until 23:50 at the end of the next one.
    The transport calls :meth:`confirm` immediately before the call leaves, so a process paused
    after reserving (a suspended machine, a stalled disk, a slow connection) cannot send it into
    a month that did not count it."""

    tool: str
    months: tuple[str, ...]
    clock: Callable[[], datetime] = field(repr=False, compare=False)

    def covers(self, moment: datetime) -> bool:
        return set(_months_of(moment)) <= set(self.months)

    def confirm(self) -> None:
        """Raise :class:`ReservationExpired` (nothing was sent) unless the reservation covers the
        clock now. The attempt stays counted; a new attempt takes a new reservation."""
        if not self.covers(self.clock()):
            raise ReservationExpired(self.tool, "not sent, its quota reservation no longer covers the month")


@dataclass
class QuotaLedger:
    """Counts metered attempts in a JSONL file and refuses calls past the caps.

    Any number of ledgers, in one process or many, may share a file: every read and reservation
    takes an exclusive lock on ``<file>.lock`` (and a thread lock), reads what others appended
    since, checks the caps and appends, all under the lock. ``run_caps`` limit one run
    (``run_id``) the same way: a run's allocation, settable from code (see :func:`allocation_for`).

    ``pool`` names the traffic this ledger meters (``"study"`` for the reported runs, say). Its
    attempts are recorded with the pool and draw on the pool's reservation for the month, if
    :meth:`reserve_pool` made one; every other ledger on the file (another pool, or none) is
    refused in a bucket once its attempt would leave less than the unspent part of every other
    pool's reservation under the monthly cap (scope ``reserved``). ``unmetered`` names poll tools
    (:data:`POLL_BUCKETS`) that this ledger does not meter, once the owner has shown that Meko
    does not meter them. ``refuse_months`` names months this ledger reserves no attempt in (scope
    ``named-month``): checked with the same clock reading that decides the months an attempt counts
    in, so an attempt within the month-end margin before such a month is refused too (the
    time-to-searchable polls, none of which may count in the month named for the reported runs).
    A refused month comes before every cap, and refuses an unmetered tool too, without recording
    it.
    """

    path: Path
    monthly_caps: Mapping[str, int] = MONTHLY_CAPS
    run_caps: Mapping[str, int] = field(default_factory=dict)
    run_id: str | None = None
    clock: Callable[[], datetime] = _now
    pool: str | None = None
    unmetered: frozenset[str] = frozenset()
    refuse_months: frozenset[str] = frozenset()
    _month: Counter[tuple[str, str]] = field(default_factory=Counter, init=False, repr=False)
    _run: Counter[tuple[str, str]] = field(default_factory=Counter, init=False, repr=False)
    _exhausted: set[tuple[str, str]] = field(default_factory=set, init=False, repr=False)
    # Per (month, pool, bucket): the reservation (the latest record wins) and the pool's attempts.
    _reserved: dict[tuple[str, str, str], int] = field(default_factory=dict, init=False, repr=False)
    _pooled: Counter[tuple[str, str, str]] = field(default_factory=Counter, init=False, repr=False)
    _offset: int = field(default=0, init=False, repr=False)
    # The file counted (device, inode) and its last record counted, ending at ``_offset``.
    _identity: tuple[int, int] | None = field(default=None, init=False, repr=False)
    _tail: bytes = field(default=b"", init=False, repr=False)
    _guard: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    def __post_init__(self) -> None:
        unknown = sorted(bucket for bucket in self.run_caps if bucket not in MONTHLY_CAPS)
        if unknown:
            raise ValueError(f"run caps for buckets that are not metered: {', '.join(unknown)}")
        if not all(_whole(cap) for cap in self.run_caps.values()):
            raise ValueError("a run cap must be a whole number of calls, 0 or more")
        if self.run_caps and not self.run_id:
            raise ValueError("run caps need a run id")
        if self.pool is not None and not (isinstance(self.pool, str) and _POOL.fullmatch(self.pool)):
            raise ValueError("a pool name is 1-64 lower-case letters, digits, '_', '.' or '-'")
        others = sorted(set(self.unmetered) - set(POLL_BUCKETS))
        if others:
            raise ValueError(f"only poll tools can be left unmetered, not: {', '.join(others)}")
        self.unmetered = frozenset(self.unmetered)

    @property
    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    def bucket_for(self, tool: str) -> str | None:
        if tool in self.unmetered:
            return None
        return TOOL_BUCKETS.get(tool)

    def used(self, bucket: str) -> int:
        """Attempts in the current month. Raises :class:`LedgerCorrupt` if the file is unreadable."""
        return self._locked(bucket, lambda: self._month[(_month_of(self.clock()), bucket)])

    def used_in_run(self, bucket: str) -> int:
        return self._locked(bucket, lambda: self._run[(self.run_id, bucket)] if self.run_id else 0)

    def reserved(self, pool: str, bucket: str, month: str | None = None) -> int:
        """The reservation ``pool`` holds in ``bucket`` for ``month`` (default: this month)."""
        return self._locked(
            bucket, lambda: self._reserved.get((month or _month_of(self.clock()), pool, bucket), 0)
        )

    def held(self, bucket: str, month: str | None = None) -> int:
        """What reservations still hold back from this ledger in ``bucket`` for ``month`` (default:
        this month): the unspent part of every other pool's reservation."""
        return self._locked(bucket, lambda: self._held(month or _month_of(self.clock()), bucket))

    def reserve_pool(self, pool: str, month: str, allocations: Mapping[str, int]) -> None:
        """Reserve ``allocations`` (calls per bucket) for ``pool`` in ``month`` (``YYYY-MM``, UTC):
        until that month ends, only ledgers of that pool may spend them. A new reservation for the
        same pool, month and bucket replaces the old one (0 releases it); buckets not named keep
        theirs. The pool's attempts in the month count against it, also those made before.

        Refused with :class:`BudgetExceeded` (scope ``reservation``), with nothing recorded, if in
        any bucket the month's attempts, the other pools' unspent reservations and this one's
        unspent part would exceed the monthly cap: a reservation cannot promise calls that are
        already spent or promised. Refused the same way (scope ``meko``) for a bucket Meko has
        reported used up for that month; a month already past raises ``ValueError``."""
        if not (isinstance(pool, str) and _POOL.fullmatch(pool)):
            raise ValueError("a pool name is 1-64 lower-case letters, digits, '_', '.' or '-'")
        if not (isinstance(month, str) and _MONTH.fullmatch(month)):
            raise ValueError("a month is written YYYY-MM")
        if month < _month_of(self.clock()):
            raise ValueError("a reservation is for this month or a later one")
        for bucket, calls in allocations.items():
            if bucket not in MONTHLY_CAPS:
                raise ValueError(f"not a metered bucket: {bucket!r}")
            if not _whole(calls):
                raise ValueError("a reservation must be a whole number of calls, 0 or more")
        if not allocations:
            return

        def reserve() -> None:
            for bucket, calls in allocations.items():
                if calls and (month, bucket) in self._exhausted:
                    # Meko said the bucket is used up for that month: every call would be refused.
                    raise BudgetExceeded(bucket, "meko", self._month[(month, bucket)])
                cap = self.monthly_caps.get(bucket)
                if cap is None:
                    continue
                unspent = max(0, calls - self._pooled[(month, pool, bucket)])
                if self._month[(month, bucket)] + self._held(month, bucket, pool) + unspent > cap:
                    raise BudgetExceeded(bucket, "reservation", cap)
            stamp = _stamp(self.clock())
            for bucket, calls in allocations.items():
                self._append({"ts": stamp, "bucket": bucket, "pool": pool, "month": month, "reserve": calls})

        self._locked(next(iter(allocations)), reserve)

    def check(self, tool: str) -> None:
        """Raise :class:`BudgetExceeded` if :meth:`reserve` would refuse ``tool`` now (a cap
        reached, Meko's quota error, an unreadable file), without recording anything. A check
        only refuses early: the reservation checks again, in the same step as it records."""
        bucket = self.bucket_for(tool)
        if bucket is None:
            self._refuse_unmetered(tool, self.clock())
            return
        self._locked(bucket, lambda: self._refuse(bucket, _months_of(self.clock())))

    def reserve(self, tool: str) -> Reservation | None:
        """Record an attempt of ``tool`` and return its :class:`Reservation` (``None`` for a tool
        that is not metered), or raise :class:`BudgetExceeded` without recording it."""
        bucket = self.bucket_for(tool)
        if bucket is None:
            self._refuse_unmetered(tool, self.clock())
            return None
        return self._locked(bucket, lambda: self._reserve(tool, bucket))

    def mark_exhausted(self, tool: str) -> None:
        """Meko said this tool's allowance is used up: every ledger on the file refuses the bucket
        for the rest of the month, so other agents stop too instead of each finding out alone."""
        bucket = self.bucket_for(tool)
        if bucket is None:
            return

        def mark() -> None:
            now = self.clock()
            if (_month_of(now), bucket) not in self._exhausted:
                self._append({"ts": _stamp(now), "bucket": bucket, "exhausted": True})

        self._locked(bucket, mark)

    def reconcile(self, bucket: str, portal: int) -> dict[str, int]:
        """Reconcile this month's count in ``bucket`` with the owner's reading of the Meko portal
        before a live world (the evaluation protocol, "How many worlds run live", step 7): the
        ledger takes the larger. If the portal is ahead, one record adds the difference, so every
        ledger on the file counts it from then on (it belongs to no run and no pool). Returns the
        ledger's count before, the portal's reading and what was added, for the run's log."""
        if bucket not in MONTHLY_CAPS:
            raise ValueError(f"not a metered bucket: {bucket!r}")
        if not _whole(portal):
            raise ValueError("a portal reading is a whole number of calls, 0 or more")

        def reconcile() -> dict[str, int]:
            now = self.clock()
            before = self._month[(_month_of(now), bucket)]
            added = max(0, portal - before)
            if added:
                self._append({"ts": _stamp(now), "bucket": bucket, "adjust": added, "portal": portal})
            return {"ledger": before, "portal": portal, "added": added}

        return self._locked(bucket, reconcile)

    # ----- internals ---------------------------------------------------------------------------

    def _reserve(self, tool: str, bucket: str) -> Reservation:
        now = self.clock()  # one sample for the checks and the record
        months = _months_of(now)
        self._refuse(bucket, months)
        record: dict[str, object] = {"ts": _stamp(now), "tool": tool, "bucket": bucket}
        if len(months) > 1:
            record["also"] = months[1]
        if self.run_id:
            record["run"] = self.run_id
        if self.pool:
            record["pool"] = self.pool
        self._append(record)
        # The months it counted in, not the time it was taken: writing and syncing the record
        # may take a while, and the transport checks the clock again just before it sends.
        return Reservation(tool, tuple(months), self.clock)

    def _refuse(self, bucket: str, months: list[str]) -> None:
        """Raise :class:`BudgetExceeded` if another attempt in ``months`` is over a cap. Called
        under the lock, after catching up. A refused month comes before every cap, so an attempt
        that would count in it is always refused as such (scope ``named-month``), even when a cap
        of the other month it would count in is used up too."""
        if any(month in self.refuse_months for month in months):
            raise BudgetExceeded(bucket, "named-month", 0)
        for month in months:
            if (month, bucket) in self._exhausted:
                raise BudgetExceeded(bucket, "meko", self._month[(month, bucket)])
            cap = self.monthly_caps.get(bucket)
            if cap is not None and self._month[(month, bucket)] >= cap:
                raise BudgetExceeded(bucket, "monthly", cap)
            held = self._held(month, bucket)
            if cap is not None and held and self._month[(month, bucket)] + held >= cap:
                raise BudgetExceeded(bucket, "reserved", max(0, cap - held))
        run_cap = self.run_caps.get(bucket)
        if run_cap is not None and self.run_id and self._run[(self.run_id, bucket)] >= run_cap:
            raise BudgetExceeded(bucket, "run", run_cap)

    def _refuse_unmetered(self, tool: str, now: datetime) -> None:
        """Refuse a tool that is not metered if ``now`` may count in a refused month (scope
        ``named-month``, under the bucket it would meter as). Nothing is read or recorded: an
        unmetered call charges no quota, but a refused month refuses it all the same."""
        if any(month in self.refuse_months for month in _months_of(now)):
            raise BudgetExceeded(TOOL_BUCKETS.get(tool, tool), "named-month", 0)

    def _held(self, month: str, bucket: str, pool: str | None = None) -> int:
        """The unspent part of every reservation in ``month`` and ``bucket`` but ``pool``'s
        (default: this ledger's pool)."""
        own = self.pool if pool is None else pool
        return sum(
            max(0, calls - self._pooled[key])
            for key, calls in self._reserved.items()
            if key[0] == month and key[2] == bucket and key[1] != own
        )

    def _locked[T](self, bucket: str, action: Callable[[], T]) -> T:
        """``action`` under the lock, once the records others appended are counted. A record that
        cannot be read, or a file that cannot be read or written, raises :class:`LedgerCorrupt`
        (so the gateway degrades). It is raised after the except block, so neither the file
        system's error, which names the path, nor a decoding error, which quotes the records, is
        its cause or its context."""
        try:
            with self._guard, file_lock(self.lock_path):
                heal_torn_tail(self.path)
                self._catch_up()
                return action()
        except (OSError, _Unreadable):
            pass
        raise LedgerCorrupt(bucket)

    def _append(self, record: dict[str, object]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as handle:
            handle.write((json.dumps(record) + "\n").encode())
            handle.flush()
            os.fsync(handle.fileno())  # on disk before the call is sent
        self._catch_up()

    def _catch_up(self) -> None:
        """Count the records appended since the last read (by this ledger or any other). The
        cursor and the counters move together, and only after every new record was checked."""
        if not self.path.exists():
            if self._offset:
                raise _Unreadable  # the file this ledger counted is gone
            return
        with self.path.open("rb") as handle:
            info = os.fstat(handle.fileno())
            identity = (info.st_dev, info.st_ino)
            # Once records were counted, the file must be the same one, still holding the last
            # record counted where it was: a file replaced, shrunk or rewritten below the cursor
            # (even if it grew back past it) no longer holds these counts.
            if self._offset and identity != self._identity:
                raise _Unreadable
            self._identity = identity
            handle.seek(self._offset - len(self._tail))
            data = handle.read()
        if not data.startswith(self._tail):
            raise _Unreadable
        data = data[len(self._tail) :]
        complete = data[: data.rfind(b"\n") + 1]
        month: Counter[tuple[str, str]] = Counter()
        run: Counter[tuple[str, str]] = Counter()
        exhausted: set[tuple[str, str]] = set()
        reserved: dict[tuple[str, str, str], int] = {}
        pooled: Counter[tuple[str, str, str]] = Counter()
        try:
            lines = complete.decode("utf-8").split("\n")
        except UnicodeDecodeError:
            raise _Unreadable from None
        for line in lines:
            if not line.strip():
                continue
            record = _record(line)
            if "adjust" in record:
                # A reconciliation raised the month's count to the portal's reading: it must still
                # do so, counted from every record before it, or the file was edited (fail closed).
                key = (str(record["ts"])[:7], str(record["bucket"]))
                if self._month[key] + month[key] + int(str(record["adjust"])) != record["portal"]:
                    raise _Unreadable
            _count(record, month, run, exhausted, reserved, pooled)
        self._month.update(month)
        self._run.update(run)
        self._exhausted |= exhausted
        self._reserved.update(reserved)
        self._pooled.update(pooled)
        self._offset += len(complete)
        if complete:
            self._tail = complete[complete.rfind(b"\n", 0, len(complete) - 1) + 1 :]


def _record(line: str) -> dict[str, object]:
    try:
        record = json.loads(line)
    except ValueError:
        raise _Unreadable from None
    if not isinstance(record, dict):
        raise _Unreadable
    ts, bucket, also, run = record.get("ts"), record.get("bucket"), record.get("also"), record.get("run")
    if not (isinstance(ts, str) and _STAMP.match(ts) and isinstance(bucket, str) and bucket):
        raise _Unreadable
    if also is not None and not (isinstance(also, str) and _MONTH.fullmatch(also)):
        raise _Unreadable
    if run is not None and not isinstance(run, str):
        raise _Unreadable
    pool = record.get("pool")
    if pool is not None and not (isinstance(pool, str) and _POOL.fullmatch(pool)):
        raise _Unreadable
    if "adjust" in record or "portal" in record:
        # A reconciliation is that and nothing else: exactly these fields, never mixed with an
        # attempt, a reservation or an exhaustion record (any of which would hide or miscount it).
        added, portal = record.get("adjust"), record.get("portal")
        if set(record) != {"ts", "bucket", "adjust", "portal"}:
            raise _Unreadable
        if not (type(added) is int and added >= 1 and type(portal) is int and portal >= added):
            raise _Unreadable
    if "reserve" in record:
        calls, month = record.get("reserve"), record.get("month")
        if not (type(calls) is int and calls >= 0 and pool is not None):
            raise _Unreadable
        if not (isinstance(month, str) and _MONTH.fullmatch(month)):
            raise _Unreadable
    return record


def _count(
    record: dict[str, object],
    month: Counter[tuple[str, str]],
    run: Counter[tuple[str, str]],
    exhausted: set[tuple[str, str]],
    reserved: dict[tuple[str, str, str], int],
    pooled: Counter[tuple[str, str, str]],
) -> None:
    ts, bucket = str(record["ts"]), str(record["bucket"])
    if record.get("exhausted"):
        exhausted.add((ts[:7], bucket))
        return
    pool = record.get("pool")
    if "adjust" in record:  # a reconciliation with the portal (see QuotaLedger.reconcile)
        month[(ts[:7], bucket)] += int(str(record["adjust"]))
        return
    if "reserve" in record:  # a reservation, not an attempt (see QuotaLedger.reserve_pool)
        reserved[(str(record["month"]), str(pool), bucket)] = int(str(record["reserve"]))
        return
    months = [ts[:7]] + ([str(record["also"])] if record.get("also") else [])
    for name in months:
        month[(name, bucket)] += 1
        if pool:
            pooled[(name, str(pool), bucket)] += 1
    if record.get("run"):
        run[(str(record["run"]), bucket)] += 1


def _month_of(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m")


def _months_of(moment: datetime) -> list[str]:
    """The month of ``moment``, and the neighbouring month too within ``MONTH_END_MARGIN`` of the
    midnight between them: the next one at the end of a month, the previous one at its start."""
    this = _month_of(moment)
    for other in (_month_of(moment + MONTH_END_MARGIN), _month_of(moment - MONTH_END_MARGIN)):
        if other != this:
            return [this, other]
    return [this]


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
