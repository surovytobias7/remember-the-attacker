"""Quota ledger: the project's own hard stop for metered Meko calls.

On the Standard plan Meko does not block MCP conversation turns at the allowance, and overage
must stay off, so this ledger is the only guaranteed stop (research report, "Quotas, rate limits
and latency"). Every metered attempt is written **before** the call is sent and counts whatever
its outcome. Counters are per calendar month in UTC, like Meko's, and optionally per run.

The ledger sees only the gateway's own calls. The Meko portal and the research spikes use the same
allowance without passing through it, which is why the monthly caps sit below the allowance.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

from rta.memory.errors import BudgetExceeded

# Metered tools and the allowance each one draws on. ``selflearning_verify`` replays a saved
# search and counts as a context search; ``memory_update`` is counted as an add to be safe.
TOOL_BUCKETS: Mapping[str, str] = MappingProxyType(
    {
        "conversation_add_message": "turns",
        "memory_search": "memory_search",
        "context_search": "context_search",
        "selflearning_verify": "context_search",
        "knowledgebase_search": "kb_search",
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
        "memory_add": 30_000,
    }
)


def _now() -> datetime:
    return datetime.now(UTC)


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


@dataclass
class QuotaLedger:
    """Counts metered attempts in a JSONL file and refuses calls past the caps.

    Any number of ledgers, in one process or many, may share a file: each reservation takes an
    exclusive lock on ``<file>.lock``, reads what others appended since, checks the caps and
    appends, all under the lock. ``run_caps`` limit one run (``run_id``) the same way.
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

    def __post_init__(self) -> None:
        self._catch_up()

    @property
    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    @staticmethod
    def bucket_for(tool: str) -> str | None:
        return TOOL_BUCKETS.get(tool)

    def used(self, bucket: str) -> int:
        """Attempts in the current month, as of the last read of the file."""
        self._catch_up()
        return self._month[(self._month_key(), bucket)]

    def used_in_run(self, bucket: str) -> int:
        self._catch_up()
        return self._run[(self.run_id, bucket)] if self.run_id else 0

    def reserve(self, tool: str) -> None:
        """Record an attempt of ``tool``, or raise :class:`BudgetExceeded` without recording it."""
        bucket = self.bucket_for(tool)
        if bucket is None:
            return
        with file_lock(self.lock_path):
            self._catch_up()
            month = self._month_key()
            if (month, bucket) in self._exhausted:
                raise BudgetExceeded(bucket, "meko", self._month[(month, bucket)])
            cap = self.monthly_caps.get(bucket)
            if cap is not None and self._month[(month, bucket)] >= cap:
                raise BudgetExceeded(bucket, "monthly", cap)
            run_cap = self.run_caps.get(bucket)
            if run_cap is not None and self.run_id and self._run[(self.run_id, bucket)] >= run_cap:
                raise BudgetExceeded(bucket, "run", run_cap)
            record = {"ts": self._stamp(), "tool": tool, "bucket": bucket}
            if self.run_id:
                record["run"] = self.run_id
            self._append(record)

    def mark_exhausted(self, tool: str) -> None:
        """Meko said this tool's allowance is used up: every ledger on the file refuses the bucket
        for the rest of the month, so other agents stop too instead of each finding out alone."""
        bucket = self.bucket_for(tool)
        if bucket is None:
            return
        with file_lock(self.lock_path):
            self._catch_up()
            if (self._month_key(), bucket) not in self._exhausted:
                self._append({"ts": self._stamp(), "bucket": bucket, "exhausted": True})

    # ----- internals ---------------------------------------------------------------------------

    def _append(self, record: dict[str, object]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as handle:
            handle.write((json.dumps(record) + "\n").encode())
        self._catch_up()

    def _catch_up(self) -> None:
        """Count the records appended since the last read (by this ledger or any other)."""
        if not self.path.exists():
            return
        with self.path.open("rb") as handle:
            handle.seek(self._offset)
            data = handle.read()
        complete = data[: data.rfind(b"\n") + 1]  # a line still being written is read next time
        self._offset += len(complete)
        for line in complete.decode("utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            key = (record["ts"][:7], record["bucket"])
            if record.get("exhausted"):
                self._exhausted.add(key)
                continue
            self._month[key] += 1
            if record.get("run"):
                self._run[(record["run"], record["bucket"])] += 1

    def _stamp(self) -> str:
        return self.clock().strftime("%Y-%m-%dT%H:%M:%SZ")

    def _month_key(self) -> str:
        return self.clock().strftime("%Y-%m")
