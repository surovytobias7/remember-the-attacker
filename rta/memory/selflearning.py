"""What the gateway reads from Meko's self-learning tools (``MemoryGateway.logged_search`` and
``verify_search``): a search as Meko logged it, and Meko's verdict on its replay.

Neither is proof of anything. The band follows the best score, which did not separate hits from
misses in the hands-on tests, and Meko called a change from 0.3999 to 0.4 ``improved``: it checks what
a search finds, not whether that is right. Code never decides by either; they are shown beside the
project's own check (docs/retrieval-gaps.md).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LoggedSearch:
    """One row of a datapack's search log (``selflearning_query_log``)."""

    log_id: str
    band: str
    best_score: float | None  # None: the search found nothing
    reason: str | None


@dataclass(frozen=True)
class ReplayVerdict:
    """Meko's own verdict on a replayed search (``selflearning_verify``)."""

    outcome: str
    before_band: str
    before_score: float | None
    after_band: str
    after_score: float | None


def newest_for(query: str, reply: Mapping[str, Any]) -> LoggedSearch | None:
    """The first row (newest first) for exactly ``query`` on the page ``reply`` holds, if any."""
    row = next((r for r in reply["rows"] if r["query"] == query), None)
    return None if row is None else LoggedSearch(row["id"], row["band"], row["best_score"], row["reason"])


def verdict_of(reply: Mapping[str, Any]) -> ReplayVerdict:
    before, after = reply["before"], reply["after"]
    return ReplayVerdict(
        reply["outcome"], before["band"], before["best_score"], after["band"], after["best_score"]
    )
