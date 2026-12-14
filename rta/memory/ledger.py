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

The ledger sees only the gateway's own calls. The Meko portal and the research spikes use the same
allowance without passing through it, which is why the monthly caps sit below the allowance.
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

# Metered tools and the allowance each one draws on. ``selflearning_verify`` replays a saved
# search and counts as a context search; ``memory_update`` is counted as an add to be safe.
# Whether Meko meters a knowledge-base upload or a status poll is not known: an upload is counted
# in a bucket of its own (``kb_upload``, as the research spikes counted it), and a status poll
# as a knowledge-base search, to be safe.
TOOL_BUCKETS: Mapping[str, str] = MappingProxyType(
    {
        "conversation_add_message": "turns",
        "memory_search": "memory_search",
        "context_search": "context_search",
        "selflearning_verify": "context_search",
        "knowledgebase_search": "kb_search",
        "knowledgebase_document_status": "kb_search",
        "knowledgebase_upload_document": "kb_upload",
        "memory_add": "memory_add",
        "memory_update": "memory_add",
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


# An attempt reserved this close to midnight at a month boundary counts in both months.
MONTH_END_MARGIN = timedelta(minutes=10)
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_MONTH = re.compile(r"^\d{4}-\d{2}$")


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
    (``run_id``) the same way.
    """

    path: Path
    monthly_caps: Mapping[str, int] = MONTHLY_CAPS
    run_caps: Mapping[str, int] = field(default_factory=dict)
    run_id: str | None = None
    clock: Callable[[], datetime] = _now
    _month: Counter[tuple[str, str]] = field(default_factory=Counter, init=False, repr=False)
    _run: Counter[tuple[str, str]] = field(default_factory=Counter, init=False, repr=False)
    _exhausted: set[tuple[str, str]] = field(default_factory=set, init=False, repr=False)
    _offset: int = field(default=0, init=False, repr=False)
    # The file counted (device, inode) and its last record counted, ending at ``_offset``.
    _identity: tuple[int, int] | None = field(default=None, init=False, repr=False)
    _tail: bytes = field(default=b"", init=False, repr=False)
    _guard: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    @property
    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    @staticmethod
    def bucket_for(tool: str) -> str | None:
        return TOOL_BUCKETS.get(tool)

    def used(self, bucket: str) -> int:
        """Attempts in the current month. Raises :class:`LedgerCorrupt` if the file is unreadable."""
        return self._locked(bucket, lambda: self._month[(_month_of(self.clock()), bucket)])

    def used_in_run(self, bucket: str) -> int:
        return self._locked(bucket, lambda: self._run[(self.run_id, bucket)] if self.run_id else 0)

    def check(self, tool: str) -> None:
        """Raise :class:`BudgetExceeded` if :meth:`reserve` would refuse ``tool`` now (a cap
        reached, Meko's quota error, an unreadable file), without recording anything. A check
        only refuses early: the reservation checks again, in the same step as it records."""
        bucket = self.bucket_for(tool)
        if bucket is None:
            return
        self._locked(bucket, lambda: self._refuse(bucket, _months_of(self.clock())))

    def reserve(self, tool: str) -> Reservation | None:
        """Record an attempt of ``tool`` and return its :class:`Reservation` (``None`` for a tool
        that is not metered), or raise :class:`BudgetExceeded` without recording it."""
        bucket = self.bucket_for(tool)
        if bucket is None:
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
        self._append(record)
        # The months it counted in, not the time it was taken: writing and syncing the record
        # may take a while, and the transport checks the clock again just before it sends.
        return Reservation(tool, tuple(months), self.clock)

    def _refuse(self, bucket: str, months: list[str]) -> None:
        """Raise :class:`BudgetExceeded` if another attempt in ``months`` is over a cap. Called
        under the lock, after catching up."""
        for month in months:
            if (month, bucket) in self._exhausted:
                raise BudgetExceeded(bucket, "meko", self._month[(month, bucket)])
            cap = self.monthly_caps.get(bucket)
            if cap is not None and self._month[(month, bucket)] >= cap:
                raise BudgetExceeded(bucket, "monthly", cap)
        run_cap = self.run_caps.get(bucket)
        if run_cap is not None and self.run_id and self._run[(self.run_id, bucket)] >= run_cap:
            raise BudgetExceeded(bucket, "run", run_cap)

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
        try:
            lines = complete.decode("utf-8").split("\n")
        except UnicodeDecodeError:
            raise _Unreadable from None
        for line in lines:
            if not line.strip():
                continue
            _count(_record(line), month, run, exhausted)
        self._month.update(month)
        self._run.update(run)
        self._exhausted |= exhausted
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
    if also is not None and not (isinstance(also, str) and _MONTH.match(also)):
        raise _Unreadable
    if run is not None and not isinstance(run, str):
        raise _Unreadable
    return record


def _count(
    record: dict[str, object],
    month: Counter[tuple[str, str]],
    run: Counter[tuple[str, str]],
    exhausted: set[tuple[str, str]],
) -> None:
    ts, bucket = str(record["ts"]), str(record["bucket"])
    if record.get("exhausted"):
        exhausted.add((ts[:7], bucket))
        return
    month[(ts[:7], bucket)] += 1
    if record.get("also"):
        month[(str(record["also"]), bucket)] += 1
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
