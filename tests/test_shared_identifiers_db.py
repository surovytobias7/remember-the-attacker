"""Shared identifiers (``rta.detect.shared_identifiers``) in a real PostgreSQL.

Like ``tests/test_store_db.py``, these run when RTA_TEST_DATABASE_URL is set and names a server on this
machine, in a throwaway schema that is dropped at the end. CI runs them in the job "Event store on
PostgreSQL 16" and fails if any is skipped."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from functools import partial
from typing import Any

import psycopg
import pytest
from psycopg import sql

from rta import commands
from rta.cli import main
from rta.config import Settings
from rta.detect import second, second_identifiers
from rta.detect.features import epoch
from rta.detect.second import NORMAL
from rta.detect.second_identifiers import NEW, POSTGRES_ONLY, differences, replay_shared, stored
from rta.detect.shared_identifiers import BAD_SIGNATURE, OTHER_WORLD, UNSIGNED, MemoryShelf
from rta.detect.store_backend import load_world_data, world_id_for
from rta.store import StoreError, delete_world, load_world, migrate, read_world, session
from rta.store import db as db_module
from rta.store.identifiers import IdentifierTable
from tests.dbguard import explicit_settings, local_conninfo
from tests.test_shared_identifiers import KEY, OTHER_KEY, T, alone, exact, patterns, publish, small
from tests.worlds import account, event, write_world

DB_URL = os.environ.get("RTA_TEST_DATABASE_URL")
LOCAL_DB = local_conninfo(DB_URL) if DB_URL else None

pytestmark = [
    pytest.mark.skipif(
        not DB_URL, reason="set RTA_TEST_DATABASE_URL to run the event store tests against PostgreSQL"
    ),
    pytest.mark.skipif(
        bool(DB_URL) and LOCAL_DB is None,
        reason=(
            "RTA_TEST_DATABASE_URL must name a server on this machine (127.0.0.1, ::1 or a socket), "
            "with no service and no PGHOST, PGHOSTADDR or PGSERVICE pointing elsewhere"
        ),
    ),
]


def _settings(schema: str) -> Settings:
    return explicit_settings(
        {"RTA_DATABASE": "url", "RTA_DATABASE_URL": LOCAL_DB, "RTA_DATABASE_SCHEMA": schema}
    )


def _drop(settings: Settings) -> None:
    with session(settings) as conn:
        conn.execute(
            sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(settings.database_schema))
        )


@pytest.fixture(scope="module")
def settings() -> Iterator[Settings]:
    settings = _settings(f"rta_test_{secrets.token_hex(4)}")
    yield settings
    _drop(settings)


@pytest.fixture
def conn(settings: Settings) -> Iterator[psycopg.Connection]:
    with session(settings) as connection:
        migrate(connection)
        yield connection


@pytest.fixture
def table(conn: psycopg.Connection, tmp_path) -> IdentifierTable:
    return IdentifierTable(conn, _world(conn, tmp_path / "here"))


def _world(conn: psycopg.Connection, directory: Any) -> str:
    world_id = f"t-{secrets.token_hex(4)}"
    files = write_world(directory, [account("C0001")], [event("ev-1", 0, "C0001", "login", "login")])
    load_world(conn, read_world(files), world_id=world_id)
    return world_id


def _rows(table: IdentifierTable) -> int:
    found = table.conn.execute(
        "SELECT count(*) FROM shared_identifiers WHERE world_id = %s", (table.world_id,)
    ).fetchone()
    assert found is not None
    return found[0]


def _reasons(reader: Any) -> list[str]:
    return [r["rejected"] for r in reader.rejected]


# ----- the migration ------------------------------------------------------------------------------------


def test_a_store_of_version_1_gets_the_table_and_keeps_its_worlds(monkeypatch, tmp_path) -> None:
    old = _settings(f"rta_test_{secrets.token_hex(4)}")
    both = db_module.migrations()
    assert [(m.version, m.name) for m in both] == [(1, "initial"), (2, "shared_identifiers")]
    try:
        with session(old) as conn:
            with monkeypatch.context() as patch:
                patch.setattr(db_module, "migrations", lambda: both[:1])
                assert [m.version for m in migrate(conn)] == [1]
            world_id = _world(conn, tmp_path / "old")
            assert [m.version for m in migrate(conn)] == [2]
            assert migrate(conn) == []
            table = IdentifierTable(conn, world_id)
            publish(small(table, world_id))
            assert patterns(small(table, world_id), T + 1) == ["detector-2/pattern-1"]
            # Code that does not know version 2 refuses the schema instead of working on it.
            monkeypatch.setattr(db_module, "migrations", lambda: both[:1])
            with pytest.raises(StoreError, match="newer than this code knows"):
                migrate(conn)
    finally:
        _drop(old)


def test_the_rows_go_with_their_world_and_need_one(table: IdentifierTable) -> None:
    publish(small(table, table.world_id))
    assert _rows(table) == 1
    delete_world(table.conn, table.world_id)
    assert _rows(table) == 0
    with pytest.raises(StoreError, match="Sharing identifiers failed: database error 23503"):
        publish(small(table, table.world_id))


# ----- what is rejected ---------------------------------------------------------------------------------


def test_a_genuine_row_counts_once_however_often_it_is_written(table: IdentifierTable) -> None:
    for _ in range(2):
        publish(small(table, table.world_id, run="detector-1"))
    assert _rows(table) == 1
    reader = small(table, table.world_id)
    assert patterns(reader, T + 1) == ["detector-1/pattern-1"]
    assert reader.rejected == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("signature = ''", UNSIGNED),
        ("signature = repeat('f', 64)", BAD_SIGNATURE),
        ("signature = 'é'", BAD_SIGNATURE),
        ("confirmed_at = confirmed_at - interval '1 day'", BAD_SIGNATURE),
        ("confirmed_at = confirmed_at - interval '1 microsecond'", BAD_SIGNATURE),
        ("agent = 'somebody'", BAD_SIGNATURE),
        ("run = 'detector-9'", BAD_SIGNATURE),
        ("feed_id = 'confirmed-9'", BAD_SIGNATURE),
        ("pattern_id = 'pattern-9'", BAD_SIGNATURE),
        ("scope = 'elsewhere'", BAD_SIGNATURE),
    ],
)
def test_a_changed_row_is_rejected(table: IdentifierTable, change: str, reason: str) -> None:
    publish(small(table, table.world_id))
    table.conn.execute(
        f"UPDATE shared_identifiers SET {change} WHERE world_id = %s",  # noqa: S608  # the constants above
        (table.world_id,),
    )
    reader = small(table, table.world_id)
    assert patterns(reader, T + 1) == []
    assert _reasons(reader) == [reason]


def test_a_forged_row_is_rejected_and_takes_no_place(table: IdentifierTable) -> None:
    """A genuine row pointed at another identifier, and a copy with an earlier time beside the genuine one."""
    writer = small(table, table.world_id, run="detector-1")
    publish(writer)
    table.conn.execute(
        "INSERT INTO shared_identifiers SELECT world_id, %s, scope, confirmed_at, agent, run, feed_id,"
        " pattern_id, signature FROM shared_identifiers WHERE world_id = %s",
        (writer.lookup("device", "fp-genuine"), table.world_id),
    )
    table.conn.execute(
        "INSERT INTO shared_identifiers SELECT world_id, lookup, scope, confirmed_at - interval '1 day',"
        " agent, run, feed_id, 'pattern-7', signature FROM shared_identifiers"
        " WHERE world_id = %s AND lookup = %s",
        (table.world_id, writer.lookup("device", "fp-1")),
    )
    reader = small(table, table.world_id)
    assert patterns(reader, T + 1, "fp-genuine") == []
    assert patterns(reader, T + 2) == ["detector-1/pattern-1"]
    assert [(r["event_id"], r["rejected"]) for r in reader.rejected] == [
        (f"ev-{T + 1}", BAD_SIGNATURE), (f"ev-{T + 2}", BAD_SIGNATURE),
    ]  # fmt: skip


@pytest.mark.parametrize(
    "change",
    ["agent = 'x'", "feed_id = 'x'", "scope = 'x'", "confirmed_at = confirmed_at - interval '1 day'"],
)
def test_a_changed_row_does_not_stop_the_genuine_one(table: IdentifierTable, change: str) -> None:
    """It keeps the genuine signature, and the detector that signed it writes its row again."""
    writer = small(table, table.world_id, run="detector-1")
    publish(writer)
    table.conn.execute(
        f"UPDATE shared_identifiers SET {change} WHERE world_id = %s",  # noqa: S608  # the constants above
        (table.world_id,),
    )
    publish(writer)
    assert _rows(table) == 2
    reader = small(table, table.world_id)
    assert patterns(reader, T + 1) == ["detector-1/pattern-1"]
    assert _reasons(reader) == [BAD_SIGNATURE]


def test_a_copied_hash_is_named_and_an_invented_one_is_not(table: IdentifierTable) -> None:
    writer = small(table, table.world_id)
    publish(writer)
    insert = (
        "INSERT INTO shared_identifiers"
        " (world_id, lookup, scope, confirmed_at, agent, run, feed_id, pattern_id)"
        " VALUES (%s, %s, 'x', '2026-01-01', 'x', 'x', 'x', 'x')"
    )
    reader = small(table, table.world_id)
    table.conn.execute(insert, (table.world_id, "f" * 64))
    assert patterns(reader, T + 1) == ["detector-2/pattern-1"]
    assert reader.rejected == []
    table.conn.execute(insert, (table.world_id, writer.lookup("device", "fp-1")))
    assert patterns(reader, T + 2) == ["detector-2/pattern-1"]
    assert _reasons(reader) == [UNSIGNED]


def test_a_row_copied_from_another_world_is_rejected(table: IdentifierTable, tmp_path) -> None:
    there = IdentifierTable(table.conn, _world(table.conn, tmp_path / "there"))
    publish(small(there, there.world_id))
    copy = (
        "INSERT INTO shared_identifiers SELECT %s, lookup, {}, confirmed_at, agent, run, feed_id, pattern_id,"
        " signature FROM shared_identifiers WHERE world_id = %s"
    )
    reader = small(table, table.world_id)
    assert patterns(reader, T + 1) == []
    assert reader.rejected == []  # it is not looked for in the other world
    table.conn.execute(copy.format("scope"), (table.world_id, there.world_id))
    assert patterns(reader, T + 2) == []
    table.conn.execute("DELETE FROM shared_identifiers WHERE world_id = %s", (table.world_id,))
    table.conn.execute(copy.format("%s"), (table.world_id, table.world_id, there.world_id))
    assert patterns(reader, T + 3) == []
    assert _reasons(reader) == [OTHER_WORLD, BAD_SIGNATURE]


def test_a_row_signed_with_another_key_is_rejected(table: IdentifierTable) -> None:
    stranger = small(table, table.world_id, key=OTHER_KEY)
    publish(stranger)
    reader = small(table, table.world_id)
    assert patterns(reader, T + 1) == []
    assert reader.rejected == []  # under the stranger's hash nobody finds it
    table.conn.execute(
        "UPDATE shared_identifiers SET lookup = %s WHERE world_id = %s",
        (reader.lookup("device", "fp-1"), table.world_id),
    )
    assert patterns(reader, T + 2) == []
    assert _reasons(reader) == [BAD_SIGNATURE]


@pytest.mark.parametrize("when", ["infinity", "-infinity", "0044-03-15 12:00:00+00 BC"])
def test_a_time_that_no_program_can_read_is_not_stored(table: IdentifierTable, when: str) -> None:
    publish(small(table, table.world_id))
    with pytest.raises(psycopg.errors.CheckViolation):
        table.conn.execute("UPDATE shared_identifiers SET confirmed_at = %s::timestamptz", (when,))


# ----- the simulated time -------------------------------------------------------------------------------


def test_the_query_gives_nothing_before_the_confirmation(table: IdentifierTable) -> None:
    side = small(table, table.world_id)
    publish(side)
    lookups = [side.lookup("device", "fp-1")]
    for t, rows in ((T - 1, 0), (T, 0), (T + 1, 1)):
        assert len(table.find(lookups, datetime.fromtimestamp(t, UTC))) == rows
        assert len(patterns(side, t)) == rows
    assert side.rejected == []


def test_a_detector_on_a_full_table_sees_no_confirmation_early(conn: psycopg.Connection) -> None:
    world = second.read(NORMAL, 100)
    there = stored(world)
    scope = world_id_for(there)
    load_world_data(conn, there, scope)
    table = IdentifierTable(conn, scope)
    asyncio.run(second.replay_first(world, alone(table, scope, "detector-1"), "detector-1"))
    written = conn.execute(
        "SELECT pattern_id, lookup FROM shared_identifiers WHERE world_id = %s ORDER BY ctid", (scope,)
    ).fetchall()
    assert written == sorted(written)  # as stored: by hash, so the order does not tell the kinds
    memory = alone(table, scope, "detector-2")
    result = asyncio.run(second.replay(world, memory, "detector-2", world.events, []))
    at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
    assert exact(result)
    assert all(epoch(m["confirmed_by"]["confirmed_at"]) < at[m["event_id"]] for m in exact(result))
    assert memory.identifiers is not None
    assert memory.identifiers.rejected == []


# ----- the count ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("row", NEW)
def test_postgres_and_the_table_in_memory_give_the_same_run(settings: Settings, conn, row: str) -> None:
    world = second.read(NORMAL, 106)
    memory = asyncio.run(replay_shared(world, row, MemoryShelf(), KEY))
    postgres = second_identifiers.replay_on_postgres(world, row, settings, KEY)
    assert (memory.decisions, memory.traces, memory.stats) == (
        postgres.decisions, postgres.traces, postgres.stats,
    )  # fmt: skip
    assert exact(postgres)
    found = differences(memory, postgres)
    assert min(found["decisions"], found["traces"]) > 0
    assert found["decisions_that_differ"] == found["traces_that_differ"] == 0
    # Another key is another set of rows: the first ones stay, and are not read.
    again = second_identifiers.replay_on_postgres(world, POSTGRES_ONLY, settings, OTHER_KEY)
    assert again.stats["shared_identifiers"]["rejected"] == []


def test_the_command_compares_the_two_and_leaves_nothing(monkeypatch, capsys, tmp_path) -> None:
    mine, mark = _settings(f"rta_test_{secrets.token_hex(4)}"), secrets.token_hex(4)
    monkeypatch.setattr(second_identifiers.secrets, "token_hex", lambda _: mark)  # names the schema
    monkeypatch.setattr(commands, "load_settings", lambda: mine)
    monkeypatch.setattr(second_identifiers, "study", partial(second_identifiers.study, (100,)))
    assert main(["identifiers", "--store", "postgres", "--processes", "1", "--out", str(tmp_path)]) == 0
    said = capsys.readouterr().out
    assert said.count(": 0 of ") == 4
    written = json.loads((tmp_path / "shared-identifiers.json").read_text("utf-8"))
    assert written["postgres_version"] >= 16
    with session(mine) as conn:
        left = conn.execute(
            "SELECT nspname FROM pg_namespace WHERE nspname IN (%s, %s)",
            (f"rta_identifiers_{mark}", mine.database_schema),
        ).fetchall()
    assert left == []


def test_a_difference_is_counted_and_fails_the_command(monkeypatch, tmp_path) -> None:
    class Deaf(IdentifierTable):
        def find(self, lookups: Any, before: Any) -> list[Any]:
            return []

    monkeypatch.setattr(commands, "load_settings", lambda: _settings("rta"))
    monkeypatch.setattr(second_identifiers, "IdentifierTable", Deaf)
    monkeypatch.setattr(second_identifiers, "study", partial(second_identifiers.study, (100,)))
    assert main(["identifiers", "--store", "postgres", "--processes", "1", "--out", str(tmp_path)]) == 1
