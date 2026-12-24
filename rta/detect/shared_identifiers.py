"""Opt-in: detectors share the exact identifiers of confirmed attacks through a table, signed and hashed.

Off everywhere unless :func:`attach_identifiers` is called: in no arm, no run of ``rta run``, no saved
replay of the demo (docs/shared-identifiers.md). Signed patterns (``rta.detect.shared_patterns``) bring a
second detector the behaviour of a confirmed attack through Meko. Its devices, payees, caller numbers and
hosting IPs never go to Meko, so a second detector does not know them. Here they go through the project's
PostgreSQL.

**What is written.** When an analyst's confirmation becomes a pattern, one row per identifier
(:class:`rta.store.identifiers.IdentifierRow`): a keyed hash of the identifier, the confirmation it came from,
when that was given, who signed, and the signature. The identifier itself is not in it.

**What is read.** For an event with an identifier that this process did not learn, the rows of its keyed
hash in the detector's own world that were confirmed before the event. A row counts if its signature is
valid, it was signed for this world, and its confirmation is older than the event; the trace names the
reason for any other. A row that counts is an exact match like one of the detector's own. No score, rule or
weight is new.

**One key, two uses.** The hash and the signature are HMACs with the key of the signed patterns
(``RTA_PATTERN_KEY``), each with its own words in front, so none can pass for another. The key is never
written to the database, a trace or a log. Whoever has it can sign rows, and can find out a hashed
identifier by trying values.

The table is an :class:`Shelf`: PostgreSQL (``rta.store.identifiers.IdentifierTable``) or a list in memory
(:class:`MemoryShelf`). Everything that decides whether a row counts is in this module, so it is the same
code.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from rta.detect.agents import PatternMatch
from rta.detect.features import entities, epoch
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.shared_patterns import MIN_KEY_CHARS, canonical, pattern_key
from rta.store.identifiers import IdentifierRow

if TYPE_CHECKING:
    from rta.detect.feed import FeedItem
    from rta.detect.memory import Pattern

LOOKUP_DOMAIN = b"remember-the-attacker/identifier-lookup/v1\n"
ROW_DOMAIN = b"remember-the-attacker/confirmed-identifier/v1\n"

# Why a row that was found does not count, as the trace names it.
UNSIGNED = "unsigned"
BAD_SIGNATURE = "bad_signature"  # changed after it was signed, or signed with another key
OTHER_WORLD = "other_world"  # a genuine row, signed for another world and copied here
NOT_YET_CONFIRMED = "not_yet_confirmed"  # genuine, but its confirmation is not older than the event

THIS_PROCESS, SHARED_STORE = "this_process", "shared_store"

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_HEX = re.compile(r"[0-9a-f]{64}")


class Shelf(Protocol):
    """Where the rows are kept."""

    def add(self, rows: Sequence[IdentifierRow]) -> None: ...

    def find(self, lookups: Sequence[str], before: datetime) -> list[IdentifierRow]: ...


class MemoryShelf:
    """The rows of one world in a list: the table without a database."""

    def __init__(self) -> None:
        self.rows: list[IdentifierRow] = []

    def add(self, rows: Sequence[IdentifierRow]) -> None:
        self.rows += [row for row in rows if row not in self.rows]

    def find(self, lookups: Sequence[str], before: datetime) -> list[IdentifierRow]:
        return [row for row in self.rows if row.lookup in lookups and row.confirmed_at < before]


@dataclass
class SharedIdentifiers:
    """One detector's side of the shared identifiers: signs its own, checks what it finds."""

    shelf: Shelf
    scope: str  # the world this detector works in, as it knows it itself; never read from the table
    run: str  # this detector's run id
    agent: str
    key: bytes = field(repr=False)
    rejected: list[dict[str, Any]] = field(default_factory=list)  # every rejection of the run, for its stats
    accepted: int = 0  # how often a shared row matched an identifier of an event
    # (pattern as the trace names it, event) -> where the match came from.
    _origins: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if len(self.key) < MIN_KEY_CHARS:
            raise ValueError(f"the key must have at least {MIN_KEY_CHARS} characters")
        for name in ("scope", "run", "agent"):  # now, and not at the first confirmation
            if not _ID.fullmatch(getattr(self, name)):
                raise ValueError(
                    f"shared identifiers: the {name} needs 1 to 128 of A-Z a-z 0-9 . _ : -,"
                    " and a letter or a digit first"
                )

    # ----- the two HMACs ---------------------------------------------------------------------------

    def lookup(self, kind: str, value: str) -> str:
        """The keyed hash that stands for an identifier. The world is left out, so a row copied from another
        world is found, rejected and named in the trace instead of being missed without a word."""
        return self._mac(LOOKUP_DOMAIN, {"kind": kind, "value": value})

    def signature(self, row: IdentifierRow) -> str:
        """The signature over everything the row says, the exact time included."""
        return self._mac(
            ROW_DOMAIN,
            {
                "agent": row.agent,
                "confirmed_at": row.confirmed_at.astimezone(UTC).isoformat(),
                "feed_id": row.feed_id,
                "lookup": row.lookup,
                "pattern_id": row.pattern_id,
                "run": row.run,
                "scope": row.scope,
            },
        )

    def _mac(self, domain: bytes, content: Mapping[str, str]) -> str:
        return hmac.new(self.key, domain + canonical(content).encode(), hashlib.sha256).hexdigest()

    # ----- writing ---------------------------------------------------------------------------------

    def publish(self, item: FeedItem, pattern: Pattern) -> None:
        """Share the identifiers of an attack that this detector just learned from the analyst feed."""
        confirmed_at = datetime.fromtimestamp(item.confirmed_at, UTC)
        rows = []
        for kind, value in pattern.indicators:
            row = IdentifierRow(
                self.lookup(kind, value), self.scope, confirmed_at, self.agent, self.run, item.feed_id,
                pattern.pattern_id, "",
            )  # fmt: skip
            rows.append(replace(row, signature=self.signature(row)))
        # In the order of the hashes: a table keeps the order of writing, and by kind it would tell the kinds.
        self.shelf.add(sorted(rows, key=lambda row: row.lookup))

    # ----- reading ---------------------------------------------------------------------------------

    def matches(
        self, event: Mapping[str, Any], day0_devices: frozenset[str], own: Mapping[tuple[str, str], str]
    ) -> list[PatternMatch]:
        """The confirmed attacks that an identifier of the event belongs to. What this process learned itself
        (``own``) comes first; the shared rows are asked only for the rest. If several shared confirmations
        list an identifier, the earliest one that is accepted counts."""
        event_id, t = event["event_id"], epoch(event["ts"])
        pairs = tuple(entities(event, day0_devices).items())
        shared = self._shared(event_id, t, {self.lookup(*pair): pair for pair in pairs if pair not in own})
        self.accepted += len(shared)
        found: dict[str, PatternMatch] = {}
        for pair in pairs:
            origin: dict[str, Any]
            if pair in own:
                pattern_id, origin = own[pair], {"source": THIS_PROCESS}
            elif pair in shared:
                row = shared[pair]
                # Named with its run, as a rebuilt pattern is: every detector counts from ``pattern-1``.
                pattern_id, origin = f"{row.run}/{row.pattern_id}", {
                    "source": SHARED_STORE,
                    "confirmed_by": {"agent": row.agent, "run": row.run, "feed_id": row.feed_id,
                                     "confirmed_at": row.confirmed_at.strftime("%Y-%m-%dT%H:%M:%SZ")},
                }  # fmt: skip
            else:
                continue
            found[pattern_id] = PatternMatch(pattern_id, "indicator", (event_id,))
            self._origins.setdefault((pattern_id, event_id), {"kinds": [], **origin})["kinds"].append(pair[0])
        return list(found.values())

    def _shared(
        self, event_id: str, t: int, asked: Mapping[str, tuple[str, str]]
    ) -> dict[tuple[str, str], IdentifierRow]:
        """The earliest acceptable row of each identifier in ``asked`` (keyed hash -> kind and value). The
        other rows are noted with their reason."""
        if not asked:
            return {}
        good: dict[tuple[str, str], IdentifierRow] = {}
        reasons: Counter[tuple[str, str]] = Counter()
        for row in self.shelf.find(list(asked), datetime.fromtimestamp(t, UTC)):
            pair, reason = asked[row.lookup], self.reject(row, t)
            if reason is not None:
                reasons[pair[0], reason] += 1
            elif pair not in good or _order(row) < _order(good[pair]):
                good[pair] = row
        # What a rejected row says about itself is not repeated: nobody vouches for it.
        self.rejected += [
            {"event_id": event_id, "kind": kind, "rejected": reason, "rows": rows}
            for (kind, reason), rows in sorted(reasons.items())
        ]
        return good

    def reject(self, row: IdentifierRow, t: int) -> str | None:
        """Why the row does not count for an event at ``t``, or None if it does."""
        if not row.signature:
            return UNSIGNED
        if not _HEX.fullmatch(row.signature) or not hmac.compare_digest(row.signature, self.signature(row)):
            return BAD_SIGNATURE
        if row.scope != self.scope:
            return OTHER_WORLD
        if not row.confirmed_at < datetime.fromtimestamp(t, UTC):  # the shelf was asked for older ones only
            return NOT_YET_CONFIRMED
        return None

    # ----- the trace -------------------------------------------------------------------------------

    def explain(self, event_id: str, patterns: Sequence[PatternMatch]) -> dict[str, Any]:
        """For a trace line: where each identifier match that the case counts came from, and the rows that
        were rejected at this event."""
        return {
            "matched": [
                {"pattern_id": p.pattern_id, "event_id": at, **self._origins[p.pattern_id, at]}
                for p in patterns
                if p.how == "indicator"
                for at in p.evidence_ids
            ],
            "rejected": [
                {k: v for k, v in r.items() if k != "event_id"}
                for r in self.rejected
                if r["event_id"] == event_id
            ],
        }

    def summary(self) -> dict[str, Any]:
        """For the run's statistics. All rejections are here, because an event that opens no
        case has no trace line."""
        return {"matched_in_the_shared_store": self.accepted, "rejected": self.rejected}


def attach_identifiers(
    memory: SharedMemory, shelf: Shelf, scope: str, key: bytes | None = None
) -> SharedIdentifiers:
    """Turn the mode on for one detector, before its first event. ``scope`` is the world it works in and
    ``key`` replaces ``RTA_PATTERN_KEY``."""
    if memory.mode is not MemoryMode.PATTERNS or type(memory) is not SharedMemory:
        raise ValueError("shared identifiers need memory 'patterns' with the in-process store")
    if memory.gaps is not None or memory.cards is not None:  # they know the patterns of this process only
        raise ValueError("shared identifiers do not go together with the retrieval gaps or the pattern cards")
    if memory.patterns:
        raise ValueError("shared identifiers are turned on before the detector learns its first pattern")
    decider = memory.gateways["decider"]
    if not decider.run_id:
        raise ValueError("shared identifiers name the run that confirmed them, so the detector needs one")
    memory.identifiers = SharedIdentifiers(
        shelf, scope, decider.run_id, decider.agent_id, pattern_key() if key is None else key
    )
    return memory.identifiers


def _order(row: IdentifierRow) -> tuple[Any, ...]:
    """The earliest confirmation first; at the same time by run, then in the order the run learned them."""
    return row.confirmed_at, row.run, len(row.pattern_id), row.pattern_id
