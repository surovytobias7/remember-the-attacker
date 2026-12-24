"""The table ``shared_identifiers``: exact identifiers of confirmed attacks, for more than one detector.

It only stores and finds rows. What a row means, how it is signed and whether it is accepted is decided in
``rta.detect.shared_identifiers``, the same for this table and for the list in memory that the tests use."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import astuple, dataclass
from datetime import datetime

import psycopg
from psycopg.rows import class_row

from rta.store.db import StoreError, describe

COLUMNS = "lookup, scope, confirmed_at, agent, run, feed_id, pattern_id, signature"


@dataclass(frozen=True, slots=True)
class IdentifierRow:
    """One identifier of one confirmed attack, without the identifier. The fields are the table's columns."""

    lookup: str  # the keyed hash of the identifier
    scope: str  # the world it was signed for
    confirmed_at: datetime  # world time
    agent: str
    run: str
    feed_id: str
    pattern_id: str
    signature: str  # "" for a row that nobody signed


class IdentifierTable:
    """The rows of one world in PostgreSQL. The world must be loaded (``rta.store.load_world``)."""

    def __init__(self, conn: psycopg.Connection, world_id: str) -> None:
        self.conn, self.world_id = conn, world_id

    def add(self, rows: Sequence[IdentifierRow]) -> None:
        """Write the rows, all or none. A row that is there already stays as it is."""
        try:
            with self.conn.transaction(), self.conn.cursor() as cursor:
                cursor.executemany(
                    f"INSERT INTO shared_identifiers (world_id, {COLUMNS})"  # noqa: S608  # constant names
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    [(self.world_id, *astuple(row)) for row in rows],
                )
        except psycopg.Error as exc:
            raise StoreError(f"Sharing identifiers failed: {describe(exc)}.") from None

    def find(self, lookups: Sequence[str], before: datetime) -> list[IdentifierRow]:
        """The rows of these keyed hashes that were confirmed before ``before``, in no particular order."""
        try:
            with self.conn.cursor(row_factory=class_row(IdentifierRow)) as cursor:
                return cursor.execute(
                    f"SELECT {COLUMNS} FROM shared_identifiers"  # noqa: S608  # constant names
                    " WHERE world_id = %s AND lookup = ANY (%s) AND confirmed_at < %s",
                    (self.world_id, list(lookups), before),
                ).fetchall()
        except psycopg.Error as exc:
            raise StoreError(f"Reading shared identifiers failed: {describe(exc)}.") from None
