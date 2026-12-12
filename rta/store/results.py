"""Writes of detection results: runs, the confirmed-pattern registry, cases and decisions.

A run is written in three steps, so it costs few round trips (Meko AMP is remote and has a small
CPU budget): ``begin_run`` creates the run under a staging id of its own, each confirmation is
one ``confirm_pattern`` under that id while the run goes on (the indicator lookups of later
events read it), and ``finish_run`` replaces the finished run of the same id in one transaction:
it deletes the old run, moves the staged run and its patterns to the final id and copies the
cases, the events in them and one decision per event. Until that commit the old run and its
results stay as they were; a run that fails leaves at most its unfinished staging run, which
``abandon_run`` deletes. Times are world (simulated) time, except the run's own start and end.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg

from rta.store.db import WORLD_ID, StoreError, describe


@dataclass(frozen=True, slots=True)
class CaseRow:
    case_id: str
    account_id: str
    trigger_event_id: str
    opened_at: datetime
    closed_at: datetime | None  # None while the case is still open at the end of the run
    event_ids: tuple[str, ...]  # every event in the case, its decisions' evidence included


@dataclass(frozen=True, slots=True)
class DecisionRow:
    decision_id: str
    event_id: str
    case_id: str | None
    decided_at: datetime
    action: str
    risk_score: float  # 0-1
    rationale: str | None
    evidence: Mapping[str, Any]


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


STAGING = ".part-"  # a staging id is the final id, this marker and 8 hex digits


def begin_run(
    conn: psycopg.Connection,
    run_id: str,
    world_id: str,
    *,
    arm: str,
    meko_mode: str,
    config: Mapping[str, Any],
) -> str:
    """Create the run under a fresh staging id and return it. A finished run with the final id
    is left alone until ``finish_run`` replaces it."""
    staging = f"{run_id}{STAGING}{secrets.token_hex(4)}"
    if not WORLD_ID.fullmatch(run_id) or not WORLD_ID.fullmatch(staging):
        raise StoreError(
            "A run id may use letters, digits, '.', '_' and '-' (at most 50 characters, so a staging"
            " suffix fits)."
        )
    try:
        conn.execute(
            "INSERT INTO runs (run_id, world_id, arm, meko_mode, config) VALUES (%s, %s, %s, %s, %s)",
            (staging, world_id, arm, meko_mode, _json(config)),
        )
    except psycopg.Error as exc:
        raise StoreError(f"Starting run '{run_id}' failed: {describe(exc)}.") from None
    return staging


def abandon_run(conn: psycopg.Connection, staging: str) -> None:
    """Delete an unfinished staging run and the patterns it recorded. The finished run with the
    final id, if any, is not touched."""
    if STAGING not in staging:
        raise StoreError("Only a staging run can be abandoned.")
    try:
        conn.execute("DELETE FROM runs WHERE run_id = %s AND finished_at IS NULL", (staging,))
    except psycopg.Error as exc:
        raise StoreError(f"Abandoning a run failed: {describe(exc)}.") from None


def confirm_pattern(
    conn: psycopg.Connection,
    run_id: str,
    pattern_id: str,
    *,
    summary: str,
    confirmed_at: datetime,
    evidence: Mapping[str, Any],
) -> None:
    """Record a confirmed pattern with its provenance in ``evidence`` (who confirmed it, from which
    feed item, its signals, indicators and events). It is confirmed when it is created."""
    try:
        conn.execute(
            """
            INSERT INTO pattern_registry
                (run_id, pattern_id, status, summary, created_at, confirmed_at, evidence)
            VALUES (%s, %s, 'confirmed', %s, %s, %s, %s)
            """,
            (run_id, pattern_id, summary, confirmed_at, confirmed_at, _json(evidence)),
        )
    except psycopg.Error as exc:
        raise StoreError(f"Recording pattern '{pattern_id}' failed: {describe(exc)}.") from None


def finish_run(
    conn: psycopg.Connection,
    staging: str,
    run_id: str,
    world_id: str,
    cases: Sequence[CaseRow],
    decisions: Iterable[DecisionRow],
) -> None:
    """Replace the finished run ``run_id`` with the staged run, in one transaction: delete the old
    run and everything it wrote, move the staged run and its patterns to ``run_id``, copy the
    cases, the events in them and the decisions, and mark the run finished. A run with this id
    over another world is refused, never replaced.

    Safe against a concurrent writer of the same id: the existing run is locked before it is
    checked, the delete names the world as well, so it can never remove another world's run
    even if one was committed after the check, and the insert does nothing on a conflict, which
    is then refused: as a run of another world, or as the same run finished concurrently by
    another writer (whose results stay; this run's are not written)."""
    refused = f"Run '{run_id}' is stored for another world; refusing to replace it."
    try:
        with conn.transaction(), conn.cursor() as cursor:
            existing = cursor.execute(
                "SELECT world_id FROM runs WHERE run_id = %s FOR UPDATE", (run_id,)
            ).fetchone()
            if existing is not None and existing[0] != world_id:
                raise StoreError(refused)
            cursor.execute("DELETE FROM runs WHERE run_id = %s AND world_id = %s", (run_id, world_id))
            moved = cursor.execute(
                """
                INSERT INTO runs (run_id, world_id, arm, meko_mode, started_at, config)
                SELECT %s, world_id, arm, meko_mode, started_at, config
                FROM runs WHERE run_id = %s AND world_id = %s AND finished_at IS NULL
                ON CONFLICT (run_id) DO NOTHING
                """,
                (run_id, staging, world_id),
            ).rowcount
            if moved != 1:
                taken = cursor.execute("SELECT world_id FROM runs WHERE run_id = %s", (run_id,)).fetchone()
                if taken is not None and taken[0] != world_id:  # committed by another writer after the check
                    raise StoreError(refused)
                if taken is not None:
                    raise StoreError(
                        f"Run '{run_id}' was finished concurrently by another writer for the same world;"
                        " its results stay and this run's were not written."
                    )
                raise StoreError(f"The staged run of '{run_id}' is missing; nothing was replaced.")
            cursor.execute("UPDATE pattern_registry SET run_id = %s WHERE run_id = %s", (run_id, staging))
            with cursor.copy(
                "COPY cases (run_id, world_id, case_id, account_id, trigger_event_id, opened_at, status,"
                " closed_at) FROM STDIN"
            ) as copy:
                for c in cases:
                    status = "open" if c.closed_at is None else "closed"
                    copy.write_row(
                        (run_id, world_id, c.case_id, c.account_id, c.trigger_event_id, c.opened_at, status,
                         c.closed_at)
                    )  # fmt: skip
            with cursor.copy("COPY case_events (run_id, world_id, case_id, event_id) FROM STDIN") as copy:
                for c in cases:
                    for event_id in dict.fromkeys(c.event_ids):
                        copy.write_row((run_id, world_id, c.case_id, event_id))
            with cursor.copy(
                "COPY decisions (run_id, world_id, decision_id, event_id, case_id, decided_at, action,"
                " risk_score, rationale, evidence) FROM STDIN"
            ) as copy:
                for d in decisions:
                    copy.write_row(
                        (run_id, world_id, d.decision_id, d.event_id, d.case_id, d.decided_at, d.action,
                         d.risk_score, d.rationale, _json(d.evidence))
                    )  # fmt: skip
            cursor.execute("UPDATE runs SET finished_at = now() WHERE run_id = %s", (run_id,))
            cursor.execute("DELETE FROM runs WHERE run_id = %s", (staging,))
    except psycopg.Error as exc:
        raise StoreError(f"Writing the results of run '{run_id}' failed: {describe(exc)}.") from None
