"""View models for the Meko context tab's "What the system learned" section: the confirmation, the
card code wrote for it, and the later cases that matched its pattern.

Pure Python, like ``rta.ui.data``: nothing here imports Streamlit or Plotly. Everything here is the
memory arm's own view: the analyst feed, the pattern cards in the run's statistics
(``rta.detect.pattern_cards``) and the shown trace lines. It names no campaign, crew or ring, which
only the evaluator knows.

**Wave 3 is held out.** The uses are read from the shown traces only, and a card is shown only when
its confirmation came no later than the last shown event. The statistics' own counts of updates that
named a card reach into wave 3, so they are never shown.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from rta.detect import walkthrough as W
from rta.detect.pattern_cards import STORED
from rta.ui import data as D
from rta.ui import guide as G

CARD_NOTE = (
    "Explanation only: a card changes no score, action or guard verdict, and a passage of it is never a "
    "pattern candidate. A trace names a card because code matched its pattern, not because a search "
    "found the card. A card holds no customer, device, payee, phone or network identifier and nothing a "
    "customer wrote."
)


@dataclass(frozen=True)
class CardRef:
    """A card as one case update's trace names it."""

    pattern_id: str
    filename: str
    sha256: str
    returned: bool  # the update's own pattern search also returned a passage of the card


@dataclass(frozen=True)
class CardUse:
    """A case that counted the card's pattern, at the first update that named the card."""

    case_id: str
    account_id: str
    event_id: str
    ts: datetime
    score: int
    action: str
    how: str  # indicator or behaviour
    returned: bool  # any update of the case whose own search returned a passage of the card


@dataclass(frozen=True)
class CardView:
    pattern_id: str
    feed_id: str
    confirmed_at: datetime
    confirmed_events: int
    filename: str
    sha256: str
    state: str
    text: str
    steps: int
    channels: int
    uses: tuple[CardUse, ...]

    @property
    def stored(self) -> bool:
        return self.state == STORED


@dataclass(frozen=True)
class StoryStep:
    title: str
    when: str
    text: str


def card_refs(trace: Mapping[str, Any]) -> tuple[CardRef, ...]:
    """The cards one trace line names (none without the opt-in cards, or with memory off)."""
    return tuple(
        CardRef(c["pattern_id"], c["filename"], c["sha256"], bool(c["returned"]))
        for c in trace.get("pattern_cards") or ()
    )


def _uses(run: W.Run, pattern_id: str) -> tuple[CardUse, ...]:
    found: dict[str, CardUse] = {}
    for trace in run.traces:
        ref = next((c for c in card_refs(trace) if c.pattern_id == pattern_id), None)
        if ref is None:
            continue
        case_id, known = trace["case_id"], found.get(trace["case_id"])
        if known is not None:
            if ref.returned and not known.returned:
                found[case_id] = CardUse(**{**vars(known), "returned": True})
            continue
        how = next(m["how"] for m in trace["guard"]["pattern_matches"] if m["pattern_id"] == pattern_id)
        found[case_id] = CardUse(
            case_id,
            run.decision_by_event[trace["event_id"]]["account_id"],
            trace["event_id"],
            D.parse_ts(trace["ts"]),
            int(trace["score"]),
            trace["action"],
            how,
            ref.returned,
        )
    return tuple(found.values())


def load_cards(run: W.Run, stats: Mapping[str, Any]) -> tuple[CardView, ...]:
    """The run's cards from its statistics, in the order they were written, with their shown uses."""
    if not run.event_by_id:
        return ()
    last = max(e["ts"] for e in run.event_by_id.values())
    feed = {f.feed_id: len(f.event_ids) for f in run.feed}
    return tuple(
        CardView(
            pattern_id=c["pattern_id"],
            feed_id=c["feed_id"],
            confirmed_at=D.parse_ts(c["confirmed_at"]),
            confirmed_events=feed.get(c["feed_id"], 0),
            filename=c["filename"],
            sha256=c["sha256"],
            state=c["state"],
            text=c["text"],
            steps=int(c["steps"]),
            channels=int(c["channels"]),
            uses=_uses(run, c["pattern_id"]),
        )
        for c in (stats.get("pattern_cards") or {}).get("cards", ())
        if c["confirmed_at"] <= last
    )


def featured(cards: Sequence[CardView], pattern_id: str | None = None) -> CardView | None:
    """The card the story tells: the showcase's pattern if it has one, else the first card that a
    later case matched, else the first card."""
    return (
        next((c for c in cards if c.pattern_id == pattern_id), None)
        or next((c for c in cards if c.uses), None)
        or next(iter(cards), None)
    )


def story(card: CardView, case_id: str | None = None) -> list[StoryStep]:
    """Confirmed, written down, matched again: three steps in the arm's view. ``case_id`` prefers the
    showcase's case among the card's uses."""
    use = next((u for u in card.uses if u.case_id == case_id), next(iter(card.uses), None))
    wrote = (
        f"Code turned them into {card.pattern_id} ({D.plural(card.steps, 'ordered step')} over "
        f"{D.plural(card.channels, 'channel')}) and wrote the card `{card.filename}` to Meko's "
        "knowledge base."
        if card.stored
        else f"Code turned them into {card.pattern_id}, but its card was not stored ({card.state})."
    )
    steps = [
        StoryStep(
            "1 · An analyst confirmed it",
            D.fmt_ts(card.confirmed_at),
            f"Feed item {card.feed_id} names {D.plural(card.confirmed_events, 'event')} as a confirmed "
            "attack. The arm gets those event ids and the time, nothing else.",
        ),
        StoryStep("2 · The system wrote it down", D.fmt_ts(card.confirmed_at), wrote),
    ]
    if use is None:
        steps.append(
            StoryStep("3 · No later case matched it yet", "", "No case shown here matched the pattern later.")
        )
        return steps
    others = len(card.uses) - 1
    more = f" {D.plural(others, 'more case')} named the same card." if others else ""
    steps.append(
        StoryStep(
            "3 · A later case matched it",
            D.fmt_ts(use.ts),
            f"{G.RECOGNISED} {use.case_id} on {use.account_id} matched {card.pattern_id} "
            f"({G.HOW_NAMES[use.how]}) and got a {D.ACTION_NAMES[use.action]}. Its decision trace names the "
            f"card.{more}",
        )
    )
    return steps


def card_ref_text(ref: CardRef) -> str:
    """One line for a case update: which card its trace names, and whether its search found it."""
    search = (
        "this update's own pattern search returned a passage of it too"
        if ref.returned
        else "this update's own pattern search did not return it"
    )
    return (
        f"`{ref.filename}`, the card of {ref.pattern_id} (sha256 `{ref.sha256}`). Named because code matched "
        f"the pattern; {search}."
    )


def shown_markdown(text: str) -> str:
    """The card's text with its headings made small enough for a panel; nothing else changes."""
    lines = []
    for line in text.split("\n"):
        if line.startswith("## "):
            line = f"###### {line[3:]}"
        elif line.startswith("# "):
            line = f"##### {line[2:]}"
        lines.append(line)
    return "\n".join(lines)
