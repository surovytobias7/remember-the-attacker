"""The analyst feed: confirmed wave-1 campaigns, delivered as event ids at their confirmation time.

The evaluation protocol ("What each arm sees") gives every arm this feed: at each confirmed
wave-1 campaign's ``confirmed_at`` the arm learns that campaign's event ids as "confirmed attack".
It is read from ``campaigns.json`` because that is where the generator writes the analyst's
verdicts, but only these three facts leave this module: an opaque feed id, the time and the event
ids. The playbook, crew, victim, completion and indicators stay with the evaluator.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rta.detect.features import epoch

LEARNING_WAVE = 1


@dataclass(frozen=True)
class FeedItem:
    feed_id: str  # "confirmed-1", "confirmed-2", ... in time order; says nothing about the campaign
    confirmed_at: int  # epoch seconds
    event_ids: tuple[str, ...]


def read_feed(path: Path) -> list[FeedItem]:
    return feed_from_campaigns(json.loads(Path(path).read_text(encoding="utf-8")))


def feed_from_campaigns(campaigns: Iterable[Mapping[str, Any]]) -> list[FeedItem]:
    """The feed from the campaigns as the generator writes them (``campaigns.json``)."""
    confirmed = sorted(
        (epoch(c["confirmed_at"]), tuple(c["event_ids"]))
        for c in campaigns
        if c["wave"] == LEARNING_WAVE and c["analyst_confirmed"] and c["confirmed_at"]
    )
    return [FeedItem(f"confirmed-{i}", t, ids) for i, (t, ids) in enumerate(confirmed, start=1)]
