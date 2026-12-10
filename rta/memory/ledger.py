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
from collections import Counter
from collections.abc import Callable, Mapping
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


@dataclass
class QuotaLedger:
    """Counts metered attempts in a JSONL file and refuses calls past the caps.

    ``run_caps`` limit one run (``run_id``); a run's attempts are counted from the file too, so a
    restarted run keeps its count. One process should write a ledger file at a time.
    """

    path: Path
    monthly_caps: Mapping[str, int] = MONTHLY_CAPS
    run_caps: Mapping[str, int] = field(default_factory=dict)
    run_id: str | None = None
    clock: Callable[[], datetime] = _now
    _month: Counter[tuple[str, str]] = field(default_factory=Counter, init=False, repr=False)
    _run: Counter[tuple[str, str]] = field(default_factory=Counter, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                bucket = record["bucket"]
                self._month[(record["ts"][:7], bucket)] += 1
                if record.get("run"):
                    self._run[(record["run"], bucket)] += 1

    @staticmethod
    def bucket_for(tool: str) -> str | None:
        return TOOL_BUCKETS.get(tool)

    def used(self, bucket: str) -> int:
        """Attempts in the current month."""
        return self._month[(self._month_key(), bucket)]

    def used_in_run(self, bucket: str) -> int:
        return self._run[(self.run_id, bucket)] if self.run_id else 0

    def reserve(self, tool: str) -> None:
        """Record an attempt of ``tool``, or raise :class:`BudgetExceeded` without recording it."""
        bucket = self.bucket_for(tool)
        if bucket is None:
            return
        month = self._month_key()
        cap = self.monthly_caps.get(bucket)
        if cap is not None and self._month[(month, bucket)] >= cap:
            raise BudgetExceeded(bucket, "monthly", cap)
        run_cap = self.run_caps.get(bucket)
        if run_cap is not None and self.run_id and self._run[(self.run_id, bucket)] >= run_cap:
            raise BudgetExceeded(bucket, "run", run_cap)
        record = {"ts": self.clock().strftime("%Y-%m-%dT%H:%M:%SZ"), "tool": tool, "bucket": bucket}
        if self.run_id:
            record["run"] = self.run_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record) + "\n")
        self._month[(month, bucket)] += 1
        if self.run_id:
            self._run[(self.run_id, bucket)] += 1

    def _month_key(self) -> str:
        return self.clock().strftime("%Y-%m")
