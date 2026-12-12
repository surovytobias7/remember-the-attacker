"""Read queries over the event store.

Every feature is computed *as of* an event: windows cover events with strictly earlier
timestamps, so an event never sees itself, anything after it, or another event of the same
second. Detectors therefore get the same values in a batch run as they would in a replay.

Exact-entity correlation (the same device, address, payee or caller number on several
accounts) belongs here, in SQL: it is exact, cheap and spends no Meko quota.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

import psycopg
from psycopg.rows import class_row

TRANSFER_TYPES = ("sepa_transfer", "instant_transfer")
CREDENTIAL_CHANGES = (
    "phone_change",
    "email_change",
    "password_change",
    "password_reset",
    "mfa_enroll",
    "mfa_remove",
)


@dataclass(frozen=True, slots=True)
class AccountWindow:
    """Per-account activity before one event."""

    event_id: str
    ts: datetime
    account_id: str
    channel: str
    event_type: str
    events_1h: int
    failed_logins_1h: int
    logins_24h: int
    transfer_eur_24h: Decimal
    payees_added_24h: int
    credential_changes_7d: int
    device_unknown_day0: bool  # the event's device was not registered to the account on day 0


ACCOUNT_WINDOWS = """
SELECT
    e.event_id,
    e.ts,
    e.account_id,
    e.channel,
    e.event_type,
    count(*) OVER w1h AS events_1h,
    count(*) FILTER (WHERE e.channel = 'login' AND e.payload ->> 'result' <> 'success') OVER w1h
        AS failed_logins_1h,
    count(*) FILTER (WHERE e.channel = 'login') OVER w24h AS logins_24h,
    coalesce(
        sum((e.payload ->> 'amount_eur')::numeric)
            FILTER (WHERE e.event_type = ANY (%(transfers)s)) OVER w24h,
        0
    ) AS transfer_eur_24h,
    count(*) FILTER (WHERE e.event_type = 'payee_add') OVER w24h AS payees_added_24h,
    count(*) FILTER (WHERE e.channel = 'device' AND e.event_type = ANY (%(changes)s)) OVER w7d
        AS credential_changes_7d,
    (e.device_fp IS NOT NULL AND d.device_fp IS NULL) AS device_unknown_day0
FROM events AS e
LEFT JOIN devices AS d
    ON d.world_id = e.world_id AND d.account_id = e.account_id AND d.device_fp = e.device_fp
WHERE e.world_id = %(world)s AND (%(until)s::timestamptz IS NULL OR e.ts < %(until)s::timestamptz)
WINDOW
    w1h AS (PARTITION BY e.account_id ORDER BY e.ts
            RANGE BETWEEN interval '1 hour' PRECEDING AND CURRENT ROW EXCLUDE GROUP),
    w24h AS (PARTITION BY e.account_id ORDER BY e.ts
             RANGE BETWEEN interval '24 hours' PRECEDING AND CURRENT ROW EXCLUDE GROUP),
    w7d AS (PARTITION BY e.account_id ORDER BY e.ts
            RANGE BETWEEN interval '7 days' PRECEDING AND CURRENT ROW EXCLUDE GROUP)
ORDER BY e.ts, e.event_id
"""


def account_windows(
    conn: psycopg.Connection, world_id: str, *, until: datetime | None = None
) -> list[AccountWindow]:
    """Window features for every event of a world (before ``until``, if given), in time order.
    Filtering by ``until`` never changes a value: windows only look back."""
    params = {
        "world": world_id,
        "until": until,
        "transfers": list(TRANSFER_TYPES),
        "changes": list(CREDENTIAL_CHANGES),
    }
    with conn.cursor(row_factory=class_row(AccountWindow)) as cursor:
        return cursor.execute(ACCOUNT_WINDOWS, params).fetchall()  # type: ignore[arg-type]


class Entity(StrEnum):
    DEVICE = "device"
    IP = "ip"
    PAYEE = "payee"
    CALLER = "caller"


# Constant SQL per entity kind; the value is always a bind parameter. The conditions repeat the
# partial-index predicates of migration 0001 so the planner can use those indexes.
_ENTITY_MATCH = {
    Entity.DEVICE: "device_fp = %(value)s",
    Entity.IP: "ip = %(value)s",
    Entity.PAYEE: (
        "channel = 'transaction' AND payload ->> 'payee_id' IS NOT NULL "
        "AND payload ->> 'payee_id' = %(value)s"
    ),
    Entity.CALLER: (
        "channel = 'support' AND payload ->> 'caller_number_hash' IS NOT NULL "
        "AND payload ->> 'caller_number_hash' = %(value)s"
    ),
}
# Day-0 snapshot tables that also record the entity.
_SNAPSHOT = {
    Entity.DEVICE: ("devices", "device_fp"),
    Entity.PAYEE: ("payees", "payee_id"),
}


@dataclass(frozen=True, slots=True)
class Sighting:
    """One account that used an entity before a point in time."""

    account_id: str
    on_day0: bool  # in the account's day-0 snapshot (registered device, existing payee)
    first_seen: datetime | None  # first event before the cut-off; None if only in the snapshot
    last_seen: datetime | None
    events: int


def sightings(
    conn: psycopg.Connection,
    world_id: str,
    kind: Entity,
    value: str,
    *,
    before: datetime,
    exclude_account: str | None = None,
) -> list[Sighting]:
    """Accounts that used ``value`` (a device, address, payee or caller number) before ``before``.
    Accounts that had it in their day-0 snapshot come first, by id; the others follow in the order
    they first used it."""
    params = {"world": world_id, "value": value, "before": before, "exclude": exclude_account}
    if kind in _SNAPSHOT:
        table, column = _SNAPSHOT[kind]
        snapshot = (
            f"SELECT account_id FROM {table} WHERE world_id = %(world)s AND {column} = %(value)s "  # noqa: S608
            "AND (%(exclude)s::text IS NULL OR account_id <> %(exclude)s::text)"
        )
    else:
        snapshot = "SELECT NULL::text AS account_id WHERE false"
    # One statement, so the snapshot and the event history come from the same database state
    # even while a world is being reloaded.
    rows = conn.execute(
        f"""
        WITH day0 AS ({snapshot}),
        used AS (
            SELECT account_id, min(ts) AS first_seen, max(ts) AS last_seen, count(*) AS events
            FROM events
            WHERE world_id = %(world)s AND {_ENTITY_MATCH[kind]} AND ts < %(before)s
              AND (%(exclude)s::text IS NULL OR account_id <> %(exclude)s::text)
            GROUP BY account_id
        )
        SELECT coalesce(used.account_id, day0.account_id), day0.account_id IS NOT NULL,
               used.first_seen, used.last_seen, coalesce(used.events, 0)
        FROM used FULL JOIN day0 ON day0.account_id = used.account_id
        """,  # noqa: S608  # constant SQL per kind; values are bound
        params,
    ).fetchall()
    seen = [Sighting(account, bool(day0), first, last, int(n)) for account, day0, first, last, n in rows]
    never = datetime.min.replace(tzinfo=before.tzinfo)
    return sorted(
        seen,
        key=lambda s: (not s.on_day0, never if s.on_day0 else (s.first_seen or never), s.account_id),
    )


# Replay order: timestamp, then event id compared byte by byte (``COLLATE "C"``), as Python
# compares the ids in ``rta.replay.order``. A database collation could order them otherwise.
_EARLIER = '(e.ts < c.ts OR (e.ts = c.ts AND e.event_id COLLATE "C" < c.event_id COLLATE "C"))'
# The next ``limit`` events of a world in replay order, from (start ts, start event id) inclusive.
_CHUNK = """
    SELECT event_id, ts, account_id, channel, device_fp, ip, asn_type, payload
    FROM events
    WHERE world_id = %(world)s
      AND (ts > %(ts)s OR (ts = %(ts)s AND event_id COLLATE "C" >= %(event)s COLLATE "C"))
    ORDER BY ts, event_id COLLATE "C"
    LIMIT %(limit)s
"""


@dataclass(frozen=True, slots=True)
class Reuse:
    """Which of an event's identifiers another account used before it, in replay order."""

    event_id: str
    device: bool  # registered to another account on day 0, or in an earlier event of another account
    payee: bool  # a payee_add: another account added the same payee earlier
    caller: bool  # a support contact: the same caller number was heard about another account earlier


REUSE_AS_OF = f"""
WITH c AS ({_CHUNK})
SELECT
    c.event_id,
    c.device_fp IS NOT NULL AND (
        EXISTS (
            SELECT 1 FROM devices AS d
            WHERE d.world_id = %(world)s AND d.device_fp = c.device_fp AND d.account_id <> c.account_id
        )
        OR EXISTS (
            SELECT 1 FROM events AS e
            WHERE e.world_id = %(world)s AND e.device_fp = c.device_fp
              AND e.account_id <> c.account_id AND {_EARLIER}
        )
    ) AS device,
    c.channel = 'transaction' AND c.payload ->> 'type' = 'payee_add' AND EXISTS (
        SELECT 1 FROM events AS e
        WHERE e.world_id = %(world)s AND e.channel = 'transaction' AND e.payload ->> 'type' = 'payee_add'
          AND e.payload ->> 'payee_id' IS NOT DISTINCT FROM c.payload ->> 'payee_id'
          AND e.account_id <> c.account_id AND {_EARLIER}
    ) AS payee,
    c.channel = 'support' AND coalesce(c.payload ->> 'caller_number_hash', '') <> '' AND EXISTS (
        SELECT 1 FROM events AS e
        WHERE e.world_id = %(world)s AND e.channel = 'support'
          AND e.payload ->> 'caller_number_hash' IS NOT NULL
          AND e.payload ->> 'caller_number_hash' = c.payload ->> 'caller_number_hash'
          AND e.account_id <> c.account_id AND {_EARLIER}
    ) AS caller
FROM c
ORDER BY c.ts, c.event_id COLLATE "C"
"""  # noqa: S608  # constant SQL; every value is bound


def reuse_as_of(
    conn: psycopg.Connection, world_id: str, *, start: tuple[datetime, str], limit: int
) -> list[Reuse]:
    """Cross-account reuse for the next ``limit`` events in replay order, from the event ``start``
    (its timestamp and id) on, one row per event. Each event's answer counts only day-0
    snapshots and events strictly before it in replay order (timestamp, then event id), never
    itself or anything after it, so a batch gives every event the answer a lookup at its own
    time would. One statement per batch keeps the round trips few (Meko AMP is remote)."""
    params = {"world": world_id, "ts": start[0], "event": start[1], "limit": limit}
    with conn.cursor(row_factory=class_row(Reuse)) as cursor:
        return cursor.execute(REUSE_AS_OF, params).fetchall()  # type: ignore[arg-type]


@dataclass(frozen=True, slots=True)
class IndicatorHit:
    """One identifier of an event that a confirmed pattern of the run lists as an indicator."""

    event_id: str
    kind: str  # device (not on the account's day-0 list), payee, caller or ip (hosting)
    pattern_id: str
    learned: int  # the pattern's place in the order the run confirmed patterns (1, 2, ...)


# The identifiers an event uses that could be attacker infrastructure, as
# ``rta.detect.features.entities`` finds them, matched against the run's confirmed indicators
# (``pattern_registry.evidence -> 'indicators'``, pairs of kind and value). A pattern counts for
# an event only if it was confirmed before the event's timestamp.
INDICATOR_HITS = f"""
WITH c AS ({_CHUNK}),
found AS (
    SELECT c.event_id, c.ts, 'device' AS kind, c.device_fp AS value
    FROM c
    WHERE c.device_fp IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM devices AS d
        WHERE d.world_id = %(world)s AND d.account_id = c.account_id AND d.device_fp = c.device_fp
    )
    UNION ALL
    SELECT c.event_id, c.ts, 'payee', c.payload ->> 'payee_id'
    FROM c WHERE c.channel = 'transaction' AND coalesce(c.payload ->> 'payee_id', '') <> ''
    UNION ALL
    SELECT c.event_id, c.ts, 'caller', c.payload ->> 'caller_number_hash'
    FROM c WHERE c.channel = 'support' AND coalesce(c.payload ->> 'caller_number_hash', '') <> ''
    UNION ALL
    SELECT c.event_id, c.ts, 'ip', c.ip
    FROM c WHERE c.asn_type = 'hosting' AND coalesce(c.ip, '') <> ''
),
indicators AS (
    SELECT p.pattern_id, p.confirmed_at, (p.evidence ->> 'learned')::integer AS learned,
           i.pair ->> 0 AS kind, i.pair ->> 1 AS value
    FROM pattern_registry AS p
    CROSS JOIN LATERAL jsonb_array_elements(p.evidence -> 'indicators') AS i (pair)
    WHERE p.run_id = %(run)s AND p.status = 'confirmed'
),
hits AS (
    SELECT f.event_id, f.kind, i.pattern_id, i.learned
    FROM found AS f
    JOIN indicators AS i ON i.kind = f.kind AND i.value = f.value AND i.confirmed_at < f.ts
)
SELECT c.event_id, h.kind, h.pattern_id, h.learned
FROM c LEFT JOIN hits AS h ON h.event_id = c.event_id
ORDER BY c.ts, c.event_id COLLATE "C", h.learned
"""  # noqa: S608  # constant SQL; every value is bound


def indicator_hits(
    conn: psycopg.Connection, world_id: str, run_id: str, *, start: tuple[datetime, str], limit: int
) -> tuple[list[str], list[IndicatorHit]]:
    """(the next ``limit`` event ids in replay order from ``start`` on, their hits): the
    identifiers of those events that a pattern the run has confirmed before the event lists as an
    indicator. The answer for an event is only valid while the registry is unchanged; a caller
    asks again after each new confirmation."""
    params = {"world": world_id, "run": run_id, "ts": start[0], "event": start[1], "limit": limit}
    ids: list[str] = []
    hits: list[IndicatorHit] = []
    for event_id, kind, pattern_id, learned in conn.execute(INDICATOR_HITS, params).fetchall():
        if not ids or ids[-1] != event_id:
            ids.append(event_id)
        if pattern_id is not None:
            hits.append(IndicatorHit(event_id, kind, pattern_id, int(learned)))
    return ids, hits


@dataclass(frozen=True)
class Timing:
    rows: int
    seconds: float


def time_account_windows(conn: psycopg.Connection, world_id: str, *, repeats: int = 3) -> Timing:
    """Best-of-``repeats`` wall time of the full window query over one world (the store's
    test gate: 2,000 events in under a second)."""
    best, rows = float("inf"), 0
    for _ in range(max(1, repeats)):
        started = time.perf_counter()
        rows = len(account_windows(conn, world_id))
        best = min(best, time.perf_counter() - started)
    return Timing(rows, best)
