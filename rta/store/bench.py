"""The store's test gate: load a world and run the first window query over it in under a second."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

import psycopg

from rta.store.loader import WorldFiles, delete_world, load_world
from rta.store.queries import account_windows

GATE_LIMIT_S = 1.0


@dataclass(frozen=True, slots=True)
class GateTiming:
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
    """Load ``world`` under a fresh temporary id, time the load and the first window query in one
    span, then delete it again. Worlds already in the store are never touched."""
    world_id = f"bench-{secrets.token_hex(6)}"
    try:
        started = time.perf_counter()
        load_world(conn, world, world_id=world_id)
        loaded = time.perf_counter()
        rows = len(account_windows(conn, world_id))
        done = time.perf_counter()
    finally:
        delete_world(conn, world_id)
    return GateTiming(rows, loaded - started, done - loaded)
