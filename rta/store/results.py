"""Writes of detection results: runs, the confirmed-pattern registry, cases and decisions.

A run is written in three steps, so it costs few round trips (Meko AMP is remote and has a small
CPU budget): ``start_run`` creates the run row (replacing an earlier run with the same id), each
confirmation is one ``confirm_pattern`` while the run goes on (the indicator lookups of later
events read it), and ``finish_run`` copies the cases, the events in them and one decision per
event in one transaction. Times are world (simulated) time, except the run's own start and end.
"""

from __future__ import annotations

import json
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


def start_run(
    conn: psycopg.Connection,
    run_id: str,
    world_id: str,
    *,
    arm: str,
    meko_mode: str,
    config: Mapping[str, Any],
) -> None:
    """Create the run, replacing an earlier run with the same id and everything it wrote."""
    if not WORLD_ID.fullmatch(run_id):
        raise StoreError("A run id may use letters, digits, '.', '_' and '-' (at most 64 characters).")
    try:
        with conn.transaction():
            conn.execute("DELETE FROM runs WHERE run_id = %s", (run_id,))
            conn.execute(
                "INSERT INTO runs (run_id, world_id, arm, meko_mode, config) VALUES (%s, %s, %s, %s, %s)",
                (run_id, world_id, arm, meko_mode, _json(config)),
            )
    except psycopg.Error as exc:
        raise StoreError(f"Starting run '{run_id}' failed: {describe(exc)}.") from None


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
    run_id: str,
    world_id: str,
    cases: Sequence[CaseRow],
    decisions: Iterable[DecisionRow],
) -> None:
    """Copy the run's cases, the events in them and its decisions, and mark the run finished; all
    of it in one transaction."""
    try:
        with conn.transaction(), conn.cursor() as cursor:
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
    except psycopg.Error as exc:
        raise StoreError(f"Writing the results of run '{run_id}' failed: {describe(exc)}.") from None
