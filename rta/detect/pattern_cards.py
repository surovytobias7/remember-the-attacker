"""Opt-in pattern cards: each confirmed pattern written down in the knowledge base.

Off in every arm, the harness, the pilot, the stress and the poisoning runs; only the demo and the
live showcase turn it on (``replay_world(..., pattern_cards=True)``; docs/playbooks.md, "Pattern
cards"). When the analyst
feed confirms an attack and code has built the confirmed pattern (``SharedMemory.learn``), code also
writes a short Markdown card for it and uploads the card to the knowledge base of the patterns
datapack. A later case update that counts the pattern names its card in the trace line and in the
decision turn's metadata.

**What a card holds.** The pattern id, the confirmation's feed id, the ordered steps with their
signal names and time after the first step, the tempo and the rule code verifies a match by, and
fixed advice for a reviewer, per channel. That is what the pattern's own memory already holds
(ordered steps, signal names, offsets), plus fixed text. It holds no customer, device, payee, phone
or network identifier, no event id, no date and no text a customer wrote: a card is rendered from
the signal vocabulary and numbers only, so an injected claim has no way into one.

**Explanation only.** A card is named after the score, the action and the guard are set, and
nothing reads it back. A knowledge-base passage is never a pattern candidate, whatever it says
(``SharedMemory.recall`` keeps passages apart), so uploading a card cannot make a case match.

**A gateway of its own.** The cards are uploaded by ``rta-curator``, not by the decider. A gateway
that Meko refuses for its quota stops calling Meko, so a refused card must never stop the decider's
searches. A failed upload is recorded with its state, and such a card is never cited.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from rta.detect.behaviour import (
    JOINS,
    MIN_CHANNELS,
    MIN_STEPS,
    TEMPO_FACTOR_DEN,
    TEMPO_FACTOR_NUM,
    TEMPO_SLACK_SECONDS,
    verified,
)
from rta.detect.features import CHANNELS, PHRASES
from rta.memory.errors import BudgetExceeded, MekoError
from rta.playbooks import index_state, parse_passage

if TYPE_CHECKING:
    from rta.detect.agents import PatternMatch
    from rta.detect.feed import FeedItem
    from rta.detect.memory import Pattern, SharedMemory
    from rta.memory import MemoryGateway

CURATOR = "curator"  # the gateway (agent ``rta-curator``) that uploads the cards
STORED = "completed"  # the indexing state of a card that can be found, and so cited
# Fixed advice per channel the pattern's steps used. Plain words, no identifier, and nothing about
# the protocol's held-out wave-3 playbooks.
CHECKS: Mapping[str, str] = {
    "login": "Login: ask the customer, on a number the bank already holds, whether the logins and any "
    "new device were theirs.",
    "device": "Device and credentials: list every password, second-factor, phone and email change made "
    "since the first step, and undo each one the customer does not recognise.",
    "transaction": "Transactions: hold transfers to payees added since the first step until the customer "
    "confirms them, and ask for the return of any already sent.",
    "support": "Support: check how the caller was identified. A request to change a second factor, a "
    "phone or an email needs a call back to the number on file.",
}
NOT_A_VERDICT = (
    "A match is a reason to look, not a verdict: a genuine customer can go through some of these steps."
)


def _delay(seconds: int) -> str:
    """``40 s``, ``25 min``, ``3 h 10 min``."""
    if seconds < 60:
        return f"{seconds} s"
    hours, minutes = divmod(round(seconds / 60), 60)
    if not hours:
        return f"{minutes} min"
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def _signals(names: Iterable[str]) -> str:
    return ", ".join(f"{PHRASES[n]} (`{n}`)" for n in sorted(names))


def _tempo_rule() -> str:
    factor = f"{TEMPO_FACTOR_NUM / TEMPO_FACTOR_DEN:g}"
    return f"{factor} times this card's delay plus {_delay(TEMPO_SLACK_SECONDS)}"


def card_title(pattern_id: str) -> str:
    """The card's ``#`` line, which Meko repeats in the breadcrumb of each of its passages."""
    return f"Pattern card {pattern_id}"


def card_filename(pattern_id: str) -> str:
    return f"{pattern_id}.md"


def render_card(pattern: Pattern, feed_id: str) -> str:
    """The card's Markdown: deterministic, ``\\n`` line ends, one ``#`` title and ``##`` sections."""
    steps = pattern.steps
    channels = [c for c in CHANNELS if any(s.channel == c for s in steps)]
    lines = [
        f"# {card_title(pattern.pattern_id)}",
        "",
        f"Confirmed account takeover {pattern.pattern_id}, from the analyst's confirmation {feed_id}. "
        "Written by code from signal names and times only.",
        "",
        "## Ordered steps",
        "",
    ]
    for n, step in enumerate(steps, start=1):
        when = "first step" if n == 1 else f"{_delay(step.t - steps[0].t)} after the first step"
        lines.append(f"{n}. {step.channel}, {when}: {_signals(step.signals)}")
    if not steps:
        lines.append("None: the confirmed events raised no signal that describes behaviour.")
    joins = pattern.signals & JOINS
    if joins:
        lines += ["", f"Also seen, outside the steps: {_signals(joins)}."]
    lines += ["", "## Tempo", ""]
    if steps:
        lines.append(
            f"{len(steps)} {'step' if len(steps) == 1 else 'steps'} over {len(channels)} "
            f"{'channel' if len(channels) == 1 else 'channels'} ({', '.join(channels)}), "
            f"{_delay(steps[-1].t - steps[0].t)} from the first to the last."
        )
    else:
        lines.append("No steps, so no tempo.")
    lines += ["", "## How code recognises it again", ""]
    if verified(steps):
        lines.append(
            f"- By behaviour: a later case shows step 1 and then more of these steps in this order, at least "
            f"{MIN_STEPS} in all over {MIN_CHANNELS} channels, each no later after its first step than "
            f"{_tempo_rule()}."
        )
    else:
        lines.append(
            f"- By behaviour: not possible. Code accepts at least {MIN_STEPS} steps over {MIN_CHANNELS} "
            f"channels, and this pattern has {len(steps)} over {len(channels)}."
        )
    lines.append(
        "- By identifier: an exact match with an identifier of the confirmed events. Those identifiers are "
        "kept outside Meko and are not on this card."
    )
    lines += ["", "## What a reviewer should check", ""]
    lines += [f"- {CHECKS[c]}" for c in channels]
    lines += [f"- {NOT_A_VERDICT}", ""]
    return "\n".join(lines)


@dataclass(frozen=True)
class Card:
    """One confirmed pattern's card and what became of its upload."""

    pattern_id: str
    feed_id: str
    confirmed_at: int  # epoch seconds, from the analyst feed; not on the card
    text: str
    steps: int
    channels: int
    state: str  # the last indexing state seen, or "degraded" / "failed: <error>" without one

    @property
    def filename(self) -> str:
        return card_filename(self.pattern_id)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    def as_stat(self) -> dict[str, Any]:
        """As the run's statistics record it; the demo shows the text from here."""
        return {
            "pattern_id": self.pattern_id,
            "feed_id": self.feed_id,
            "confirmed_at": datetime.fromtimestamp(self.confirmed_at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "filename": self.filename,
            "sha256": self.sha256,
            "steps": self.steps,
            "channels": self.channels,
            "state": self.state,
            "text": self.text,
        }


@dataclass
class PatternCards:
    """A run's cards. ``gateway`` is the curator's own (see the module docstring)."""

    gateway: MemoryGateway
    cards: dict[str, Card] = field(default_factory=dict)  # pattern id -> card
    citing: int = 0  # case updates that named a card
    returned: int = 0  # of those, how many got a passage of a named card from their own search

    async def write(self, pattern: Pattern, item: FeedItem) -> Card:
        """Render the card of a pattern code just learned from ``item`` and upload it."""
        text = render_card(pattern, item.feed_id)
        try:
            document = await self.gateway.upload_document(
                card_filename(pattern.pattern_id), text.encode("utf-8")
            )
            state = "degraded" if document is None else await index_state(self.gateway, document.key)
        except (MekoError, BudgetExceeded) as exc:  # an explanation never fails a run
            state = f"failed: {type(exc).__name__}"
        channels = len({s.channel for s in pattern.steps})
        card = Card(
            pattern.pattern_id, item.feed_id, item.confirmed_at, text, len(pattern.steps), channels, state
        )
        self.cards[card.pattern_id] = card
        return card

    def cite(
        self, patterns: Sequence[PatternMatch], passages: Iterable[tuple[str, float | None]]
    ) -> list[dict[str, Any]]:
        """The cards of the confirmed patterns a case update counts, for its trace line and decision
        turn: names and a hash, never the card's text. The pattern id links them, not a search:
        ``returned`` says whether the update's own pattern search also returned a passage of the card."""
        found = {parsed[0] for text, _ in passages if (parsed := parse_passage(text)) is not None}
        cited = [
            {
                "pattern_id": card.pattern_id,
                "filename": card.filename,
                "sha256": card.sha256,
                "returned": card_title(card.pattern_id) in found,
            }
            for p in patterns
            if (card := self.cards.get(p.pattern_id)) is not None and card.state == STORED
        ]
        self.citing += bool(cited)
        self.returned += any(c["returned"] for c in cited)
        return cited

    def summary(self) -> dict[str, Any]:
        return {
            "cards": [card.as_stat() for card in self.cards.values()],
            "updates_citing": self.citing,
            "updates_returned": self.returned,
        }


def check_cards(memory: str, own_gateways: bool) -> None:
    """Refuse pattern cards where there is nothing to write down, or where a run brings its own
    gateways: the live path. Only the live showcase lifts that (``rta.detect.showcase``)."""
    if memory != "patterns":
        raise ValueError("pattern cards need confirmed-pattern memory (memory='patterns')")
    if own_gateways:
        raise ValueError("pattern cards run on a replay's own FakeMeko only, never on the live path")


def attach_cards(shared: SharedMemory, gateways: Mapping[str, MemoryGateway]) -> None:
    """Turn the cards on for a run's memory, uploaded through its curator gateway."""
    if shared.shared is not None:  # a pattern of another detector would have no card, without a word
        raise ValueError("the pattern cards do not go together with shared patterns")
    if shared.identifiers is not None:  # nor are the attacks behind a shared identifier its own
        raise ValueError("the pattern cards do not go together with shared identifiers")
    shared.cards = PatternCards(gateways[CURATOR])
