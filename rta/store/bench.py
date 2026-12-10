"""The store's test gate: load a world and run the first window query over it in under a second."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

import psycopg

from rta.store.db import StoreError
from rta.store.loader import WorldFiles, load_world, world_exists
from rta.store.queries import account_windows

GATE_LIMIT_S = 1.0


@dataclass(frozen=True, slots=True)
class GateTiming:
    """Timing of the gate. The load is never committed, so ``load_seconds`` excludes the commit
    (the WAL flush to disk) that a real ``rta store load`` pays on top."""

    events: int
    load_seconds: float
    query_seconds: float  # the first query after the load, not a best of several

    @property
    def seconds(self) -> float:
        return self.load_seconds + self.query_seconds

    @property
    def passed(self) -> bool:
        return self.seconds < GATE_LIMIT_S


def time_gate(conn: psycopg.Connection, world: WorldFiles) -> GateTiming:
    """Load ``world`` under a fresh temporary id and time the load and the first window query in
    one span, inside a transaction that is always rolled back. Nothing is deleted afterwards, so
    a world already in the store is never touched, even if its id were drawn. The rollback means
    the timing excludes the commit (the WAL flush) that a real load pays."""
    with conn.transaction(force_rollback=True):
        world_id = f"bench-{secrets.token_hex(6)}"
        if world_exists(conn, world_id):
            raise StoreError("The benchmark drew the id of a loaded world; run it again.")
        started = time.perf_counter()
        report = load_world(conn, world, world_id=world_id)
        loaded = time.perf_counter()
        if not report.loaded:  # pragma: no cover - the id was free inside this transaction
            raise StoreError("The benchmark world was not loaded.")
        rows = len(account_windows(conn, world_id))
        done = time.perf_counter()
    return GateTiming(rows, loaded - started, done - loaded)
