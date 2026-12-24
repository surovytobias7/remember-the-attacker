"""Event store tests against a real PostgreSQL.

They run when RTA_TEST_DATABASE_URL is set (CI sets it for a postgres:16 service container;
locally, `scripts/dev_postgres.py start` prints a URL) and names a server on this machine: the
tests create and drop schemas, so they refuse to run against a remote database. Each module run
uses its own throwaway schema, dropped at the end, so the tests never touch the `rta` schema of a
real store.
"""

from __future__ import annotations

import dataclasses
import json
import os
import secrets
import threading
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from rta import commands
from rta.cli import main
from rta.config import Settings
from rta.store import (
    GATE_LIMIT_S,
    Entity,
    StoreError,
    account_windows,
    connect,
    delete_world,
    load_world,
    migrate,
    read_world,
    schema_version,
    session,
    sightings,
    time_account_windows,
    time_gate,
)
from rta.store import bench as bench_module
from rta.store import loader as loader_module
from rta.store.db import migrations
from rta.store.loader import LABEL_FIELDS
from rta.store.queries import CREDENTIAL_CHANGES, TRANSFER_TYPES
from tests.dbguard import explicit_settings, local_conninfo
from tests.worlds import START, account, event, synthetic, write_world

DB_URL = os.environ.get("RTA_TEST_DATABASE_URL")
# The URL with the checked host and address pinned, so no environment variable can redirect any
# connection of these tests (set-up and teardown alike); None if it does not name this machine.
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
    # Built from these values only: no environment, secrets file or ./.env can redirect the tests
    # or make them fail (an AMP target or a bad RTA_MEKO_MODE, say).
    return explicit_settings(
        {"RTA_DATABASE": "url", "RTA_DATABASE_URL": LOCAL_DB, "RTA_DATABASE_SCHEMA": schema}
    )


def _use_in_cli(monkeypatch: pytest.MonkeyPatch, schema: str) -> None:
    # The command line reads the same explicit settings instead of the developer's files.
    monkeypatch.setattr(commands, "load_settings", lambda: _settings(schema))


def _drop_schema(settings: Settings) -> None:
    # The same settings that created the schema drop it: never a different server or schema.
    with session(settings) as conn:
        conn.execute(
            sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(settings.database_schema))
        )


@pytest.fixture(scope="module")
def settings() -> Settings:
    settings = _settings(f"rta_test_{secrets.token_hex(4)}")
    yield settings
    _drop_schema(settings)


@pytest.fixture
def conn(settings: Settings):
    with session(settings) as connection:
        migrate(connection)
        yield connection


@pytest.fixture(scope="module")
def big_world(tmp_path_factory: pytest.TempPathFactory):
    accounts, events = synthetic(2000)
    return read_world(write_world(tmp_path_factory.mktemp("big"), accounts, events))


def one_login_world(directory: Path, minutes: int = 0):
    return read_world(
        write_world(directory, [account("C0001")], [event("ev-1", minutes, "C0001", "login", "login")])
    )


def _fresh_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(3)}"


# ----- schema ---------------------------------------------------------------------------------


def test_migrate_is_idempotent_and_safe_in_parallel(settings: Settings) -> None:
    schema = f"rta_test_{secrets.token_hex(4)}"
    parallel = _settings(schema)
    applied: list[int] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            with session(parallel) as c:
                applied.append(len(migrate(c)))
        except BaseException as exc:  # reported below
            errors.append(exc)

    try:
        threads = [threading.Thread(target=run) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        assert sorted(applied) == [0, 0, len(migrations())]  # exactly one process applied them all
        with session(parallel) as c:
            assert migrate(c) == []
            assert schema_version(c) == len(migrations())
    finally:
        _drop_schema(parallel)


def test_no_column_can_hold_ground_truth(conn: psycopg.Connection, settings: Settings) -> None:
    columns = {
        row[0]
        for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = %s",
            (settings.database_schema,),
        )
    }
    assert columns  # the query saw the store's tables
    # pattern_registry.confirmed_at records when a run confirmed a pattern; that is agent output.
    assert not columns & (LABEL_FIELDS - {"confirmed_at"})


def test_every_foreign_key_has_an_index(conn: psycopg.Connection, settings: Settings) -> None:
    # A cascade from the referenced table (deleting a world, run or case) scans the referencing
    # table unless an index starts with the columns that match the referenced primary key; the
    # other key columns (world_id next to run_id, say) are determined by those.
    keys = conn.execute(
        """
        SELECT c.conrelid, c.conrelid::regclass::text, c.conname, c.conkey, c.confkey, p.conkey
        FROM pg_constraint c
        JOIN pg_constraint p ON p.conrelid = c.confrelid AND p.contype = 'p'
        WHERE c.contype = 'f' AND c.connamespace = %s::regnamespace
        """,
        (settings.database_schema,),
    ).fetchall()
    indexes = defaultdict(list)
    for table, columns in conn.execute(
        "SELECT indrelid, indkey::int2[] FROM pg_index WHERE indrelid = ANY(%s)", ([k[0] for k in keys],)
    ):
        indexes[table].append(list(columns))
    assert keys
    unindexed = []
    for table, name, constraint, local, remote, primary in keys:
        needed = {local[remote.index(column)] for column in primary}
        if not any(set(columns[: len(needed)]) == needed for columns in indexes[table]):
            unindexed.append((name, constraint))
    assert unindexed == []


def test_schema_version_of_an_empty_schema_is_zero() -> None:
    empty = _settings("rta_test_never_created")
    with session(empty) as c:
        assert schema_version(c) == 0


# ----- loading --------------------------------------------------------------------------------


def test_load_stores_every_row(conn: psycopg.Connection, big_world) -> None:
    wid = _fresh_id("load")
    report = load_world(conn, big_world, world_id=wid)
    assert (report.accounts, report.events, report.loaded) == (150, 2000, True)

    def count(table: str) -> int:
        query = sql.SQL("SELECT count(*) FROM {} WHERE world_id = %s").format(sql.Identifier(table))
        return conn.execute(query, (wid,)).fetchone()[0]

    assert count("accounts") == 150
    assert count("events") == 2000
    assert count("devices") == sum(len(a["known_devices"]) for a in big_world.accounts)
    assert count("payees") == sum(len(a["payees"]) for a in big_world.accounts)
    first = big_world.events[0]
    row = conn.execute(
        "SELECT ts, payload, asn FROM events WHERE world_id = %s AND event_id = %s", (wid, first["event_id"])
    ).fetchone()
    assert row[0] == datetime.strptime(first["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert row[1] == first["payload"]
    assert row[2] == first["asn"]


def test_reloading_is_a_no_op_and_other_files_need_replace(conn: psycopg.Connection, tmp_path: Path) -> None:
    wid = _fresh_id("reload")
    one = read_world(
        write_world(tmp_path / "one", [account("C0001")], [event("ev-1", 0, "C0001", "login", "login")])
    )
    two = read_world(
        write_world(tmp_path / "two", [account("C0001")], [event("ev-1", 9, "C0001", "login", "login")])
    )
    assert load_world(conn, one, world_id=wid).loaded
    assert not load_world(conn, one, world_id=wid).loaded
    with pytest.raises(StoreError, match="--replace"):
        load_world(conn, two, world_id=wid)
    assert load_world(conn, two, world_id=wid, replace=True).loaded
    ts = conn.execute("SELECT ts FROM events WHERE world_id = %s", (wid,)).fetchone()[0]
    assert ts == START + timedelta(minutes=9)


def test_a_failed_load_leaves_nothing_behind(
    conn: psycopg.Connection, big_world, monkeypatch: pytest.MonkeyPatch
) -> None:
    wid = _fresh_id("atomic")
    real = loader_module._copy

    def broken(cursor, table, columns, rows):
        def failing():
            for index, row in enumerate(rows):
                if table == "events" and index == 1000:
                    raise RuntimeError("disk full halfway through")
                yield row

        real(cursor, table, columns, failing())

    monkeypatch.setattr(loader_module, "_copy", broken)
    with pytest.raises(RuntimeError):
        load_world(conn, big_world, world_id=wid)
    assert conn.execute("SELECT count(*) FROM worlds WHERE world_id = %s", (wid,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM accounts WHERE world_id = %s", (wid,)).fetchone()[0] == 0


def test_invalid_world_ids_are_refused(conn: psycopg.Connection, big_world) -> None:
    for bad in ("seed 0; drop", "seed-0\n"):
        with pytest.raises(StoreError, match="world id"):
            load_world(conn, big_world, world_id=bad)


def test_a_seed_beyond_32_bits_is_stored(conn: psycopg.Connection, tmp_path: Path) -> None:
    world = read_world(
        write_world(tmp_path, [account("C0001")], [event("ev-1", 0, "C0001", "login", "login")], seed=2**31)
    )
    wid = _fresh_id("bigseed")
    assert load_world(conn, world, world_id=wid).loaded
    assert conn.execute("SELECT seed FROM worlds WHERE world_id = %s", (wid,)).fetchone()[0] == 2**31


def test_changing_the_checked_rows_cannot_change_what_is_loaded(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    world = one_login_world(tmp_path)
    events, accounts = world.events, world.accounts
    events[0]["payload"]["is_attack"] = True
    events[0]["account_id"] = "C9999"
    accounts[0]["known_devices"].append("fp-planted")
    wid = _fresh_id("frozen")
    assert load_world(conn, world, world_id=wid).loaded
    row = conn.execute("SELECT account_id, payload FROM events WHERE world_id = %s", (wid,)).fetchone()
    assert row[0] == "C0001"
    assert "is_attack" not in row[1]
    planted = conn.execute(
        "SELECT count(*) FROM devices WHERE world_id = %s AND device_fp = 'fp-planted'", (wid,)
    ).fetchone()[0]
    assert planted == 0


def test_rows_changed_during_a_load_never_reach_the_store(conn: psycopg.Connection, tmp_path: Path) -> None:
    world = one_login_world(tmp_path)
    row = world.event_rows[0]
    planted = (*row[:-1], json.dumps({**json.loads(row[-1]), "is_attack": True}))
    rows = list(world.event_rows)  # a hand-built WorldFiles may hold a list
    mutable = dataclasses.replace(world, event_rows=rows)  # type: ignore[arg-type]
    real = loader_module._copy

    def swap_then_copy(cursor, table, columns, data):
        rows[0] = planted  # changed after the check, before the events are written
        real(cursor, table, columns, data)

    wid = _fresh_id("swapped")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(loader_module, "_copy", swap_then_copy)
        assert load_world(conn, mutable, world_id=wid).loaded
    payload = conn.execute("SELECT payload FROM events WHERE world_id = %s", (wid,)).fetchone()[0]
    assert "is_attack" not in payload


def test_bench_finds_a_world_without_events(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = write_world(tmp_path / "empty", [account("C0001")], [])
    _use_in_cli(monkeypatch, settings.database_schema)
    wid = _fresh_id("empty")
    assert main(["store", "migrate"]) == 0
    assert main(["store", "load", str(directory), "--world-id", wid]) == 0
    assert main(["store", "bench", wid]) == 0
    assert "over 0 events" in capsys.readouterr().out


def test_hand_built_rows_are_checked_again_before_loading(conn: psycopg.Connection, tmp_path: Path) -> None:
    world = one_login_world(tmp_path)
    row = world.event_rows[0]
    payload = json.loads(row[-1])
    for changed in ({**payload, "is_attack": True}, {k: v for k, v in payload.items() if k != "result"}):
        forged = dataclasses.replace(world, event_rows=((*row[:-1], json.dumps(changed)),))
        with pytest.raises(StoreError, match="refusing to load"):
            load_world(conn, forged, world_id=_fresh_id("forged"))
    wrong_channel = dataclasses.replace(world, event_rows=((*row[:2], "oracle", *row[3:]),))
    with pytest.raises(StoreError, match="refusing to load"):
        load_world(conn, wrong_channel, world_id=_fresh_id("forged"))


def test_unstorable_text_is_refused_before_anything_is_written(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    # COPY would fail on a lone surrogate with an encoding error, and the server would refuse a NUL
    # only after the rows before it were sent; the snapshot check refuses both up front.
    world = read_world(
        write_world(
            tmp_path,
            [account("C0001")],
            [event("ev-1", 0, "C0001", "support", "support_contact")],
        )
    )
    row = world.event_rows[0]
    payload = json.loads(row[-1])
    forged = [
        dataclasses.replace(world, device_rows=(("C0001", "fp-\ud800"),)),
        dataclasses.replace(
            world, event_rows=((*row[:-1], json.dumps({**payload, "transcript": ["a\x00b"]})),)
        ),
    ]
    for world_rows in forged:
        wid = _fresh_id("unstorable")
        with pytest.raises(StoreError, match=r"cannot be stored.*refusing to load"):
            load_world(conn, world_rows, world_id=wid)
        assert not loader_module.world_exists(conn, wid)


# ----- window features ------------------------------------------------------------------------


def _parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def reference_windows(world) -> dict[str, tuple]:
    """The window features computed the slow, obvious way: only strictly earlier events count."""
    known = {(a["account_id"], fp) for a in world.accounts for fp in a["known_devices"]}
    history: dict[str, list[tuple[datetime, dict]]] = defaultdict(list)
    expected = {}
    for e in world.events:
        t = _parse(e["ts"])
        prior = [(pt, p) for pt, p in history[e["account_id"]] if pt < t]

        def within(span: timedelta, prior=prior, t=t):
            return [p for pt, p in prior if t - pt <= span]

        hour, day, week = within(timedelta(hours=1)), within(timedelta(hours=24)), within(timedelta(days=7))
        expected[e["event_id"]] = (
            len(hour),
            sum(1 for p in hour if p["channel"] == "login" and p["payload"]["result"] != "success"),
            sum(1 for p in day if p["channel"] == "login"),
            sum(
                (Decimal(str(p["payload"]["amount_eur"])) for p in day if p["event_type"] in TRANSFER_TYPES),
                Decimal(0),
            ),
            sum(1 for p in day if p["event_type"] == "payee_add"),
            sum(1 for p in week if p["channel"] == "device" and p["event_type"] in CREDENTIAL_CHANGES),
            e["device_fp"] is not None and (e["account_id"], e["device_fp"]) not in known,
        )
        history[e["account_id"]].append((t, e))
    return expected


def test_window_features_match_the_reference(conn: psycopg.Connection, big_world) -> None:
    wid = _fresh_id("windows")
    load_world(conn, big_world, world_id=wid)
    rows = account_windows(conn, wid)
    assert [r.event_id for r in rows] == [e["event_id"] for e in big_world.events]
    expected = reference_windows(big_world)
    got = {
        r.event_id: (
            r.events_1h,
            r.failed_logins_1h,
            r.logins_24h,
            r.transfer_eur_24h,
            r.payees_added_24h,
            r.credential_changes_7d,
            r.device_unknown_day0,
        )
        for r in rows
    }
    mismatches = [eid for eid in expected if expected[eid] != got[eid]]
    assert mismatches == []
    # The fixture must actually exercise the windows, not just agree on zeros.
    assert sum(v[0] for v in expected.values()) > 0
    assert sum(v[1] for v in expected.values()) > 0
    assert any(v[3] > 0 for v in expected.values())
    assert any(v[6] for v in expected.values())
    assert not all(v[6] for v in expected.values())


def test_a_cut_off_never_changes_a_value(conn: psycopg.Connection, big_world) -> None:
    wid = _fresh_id("cutoff")
    load_world(conn, big_world, world_id=wid)
    full = account_windows(conn, wid)
    until = START + timedelta(days=12)
    cut = account_windows(conn, wid, until=until)
    assert cut == [r for r in full if r.ts < until]
    assert 0 < len(cut) < len(full)


def test_load_and_first_query_meet_the_gate(conn: psycopg.Connection, big_world) -> None:
    before = conn.execute("SELECT count(*) FROM worlds").fetchone()[0]
    gate = time_gate(conn, big_world)
    assert gate.events == 2000
    assert gate.passed, f"load {gate.load_seconds:.3f} s + first query {gate.query_seconds:.3f} s"
    assert conn.execute("SELECT count(*) FROM worlds").fetchone()[0] == before  # cleaned up


def test_the_gate_never_touches_a_loaded_world(
    conn: psycopg.Connection, tmp_path: Path, big_world, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The benchmark draws the id of a world that is already loaded: it must refuse, not delete it.
    world = one_login_world(tmp_path)
    load_world(conn, world, world_id="bench-000000000000")
    monkeypatch.setattr(bench_module.secrets, "token_hex", lambda n: "0" * (2 * n))
    with pytest.raises(StoreError, match="drew the id"):
        time_gate(conn, big_world)
    assert (
        conn.execute("SELECT count(*) FROM events WHERE world_id = 'bench-000000000000'").fetchone()[0] == 1
    )
    delete_world(conn, "bench-000000000000")


def test_repeated_window_queries_are_timed(conn: psycopg.Connection, big_world) -> None:
    wid = _fresh_id("timing")
    load_world(conn, big_world, world_id=wid)
    timing = time_account_windows(conn, wid)
    assert timing.rows == 2000
    assert timing.seconds < GATE_LIMIT_S


# ----- entity sightings -----------------------------------------------------------------------


def test_sightings_find_other_accounts_before_a_time(conn: psycopg.Connection, tmp_path: Path) -> None:
    accounts = [
        account("C0001", devices=["fp-family"], payees=["py-landlord"]),
        account("C0002", devices=["fp-family"]),
        account("C0003", devices=[]),
    ]
    events = [
        event(
            "ev-1",
            0,
            "C0001",
            "login",
            "login",
            {"result": "success"},
            device_fp="fp-family",
            ip="2001:db8::1",
        ),
        event(
            "ev-2",
            10,
            "C0003",
            "login",
            "login",
            {"result": "success"},
            device_fp="fp-family",
            ip="2001:db8::1",
        ),
        event("ev-3", 20, "C0003", "transaction", "payee_add", {"payee_id": "py-mule"}),
        event(
            "ev-4", 30, "C0002", "transaction", "sepa_transfer", {"payee_id": "py-mule", "amount_eur": 900.0}
        ),
        event("ev-5", 40, "C0001", "support", "support_contact", {"caller_number_hash": "cn-9"}),
        event("ev-6", 50, "C0003", "support", "support_contact", {"caller_number_hash": "cn-9"}),
    ]
    wid = _fresh_id("sight")
    load_world(conn, read_world(write_world(tmp_path / "w", accounts, events)), world_id=wid)
    at = START + timedelta(minutes=10)  # ev-2 itself is not before this

    device = sightings(conn, wid, Entity.DEVICE, "fp-family", before=at)
    assert [(s.account_id, s.on_day0, s.events) for s in device] == [("C0001", True, 1), ("C0002", True, 0)]
    later = sightings(
        conn, wid, Entity.DEVICE, "fp-family", before=at + timedelta(seconds=1), exclude_account="C0001"
    )
    assert [(s.account_id, s.on_day0, s.events) for s in later] == [("C0002", True, 0), ("C0003", False, 1)]
    assert later[1].first_seen == at

    ip = sightings(conn, wid, Entity.IP, "2001:db8::1", before=START + timedelta(hours=1))
    assert [s.account_id for s in ip] == ["C0001", "C0003"]
    payee = sightings(conn, wid, Entity.PAYEE, "py-mule", before=START + timedelta(hours=1))
    assert [(s.account_id, s.on_day0) for s in payee] == [("C0003", False), ("C0002", False)]
    landlord = sightings(conn, wid, Entity.PAYEE, "py-landlord", before=START)
    assert [(s.account_id, s.on_day0, s.first_seen) for s in landlord] == [("C0001", True, None)]
    caller = sightings(conn, wid, Entity.CALLER, "cn-9", before=START + timedelta(minutes=50))
    assert [s.account_id for s in caller] == ["C0001"]


# ----- runs and cascades ----------------------------------------------------------------------


def _run_with_results(conn: psycopg.Connection, wid: str) -> str:
    run_id = _fresh_id("run")
    with conn.transaction():
        conn.execute(
            "INSERT INTO runs (run_id, world_id, arm, meko_mode) VALUES (%s, %s, 'C', 'fake')", (run_id, wid)
        )
        conn.execute(
            "INSERT INTO cases (run_id, world_id, case_id, account_id, trigger_event_id, opened_at) "
            "VALUES (%s, %s, 'case-1', 'C0001', 'ev-1', %s)",
            (run_id, wid, START),
        )
        conn.execute(
            "INSERT INTO case_events (run_id, world_id, case_id, event_id) VALUES (%s, %s, 'case-1', 'ev-1')",
            (run_id, wid),
        )
        conn.execute(
            "INSERT INTO decisions "
            "(run_id, world_id, decision_id, event_id, case_id, decided_at, action, risk_score) "
            "VALUES (%s, %s, 'd-1', 'ev-1', 'case-1', %s, 'hold', 0.7)",
            (run_id, wid, START),
        )
        conn.execute(
            "INSERT INTO pattern_registry (run_id, pattern_id, status, summary, source_case_id, created_at) "
            "VALUES (%s, 'p-1', 'candidate', 'new device then new payee', 'case-1', %s)",
            (run_id, START),
        )
    return run_id


def test_deleting_a_world_removes_its_runs(conn: psycopg.Connection, tmp_path: Path) -> None:
    wid = _fresh_id("cascade")
    world = read_world(
        write_world(tmp_path / "w", [account("C0001")], [event("ev-1", 0, "C0001", "login", "login")])
    )
    load_world(conn, world, world_id=wid)
    run_id = _run_with_results(conn, wid)
    assert delete_world(conn, wid)
    assert not delete_world(conn, wid)
    for table in ("runs", "cases", "case_events", "decisions", "pattern_registry"):
        query = sql.SQL("SELECT count(*) FROM {} WHERE run_id = %s").format(sql.Identifier(table))
        assert conn.execute(query, (run_id,)).fetchone()[0] == 0, table


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE decisions SET action = 'shrug' WHERE run_id = %s",
        "UPDATE decisions SET risk_score = 1.5 WHERE run_id = %s",
        "UPDATE decisions SET step_up_method = 'sms' WHERE run_id = %s",  # only for step_up
        "UPDATE pattern_registry SET status = 'revoked' WHERE run_id = %s",  # needs revoked_at
        "UPDATE pattern_registry SET status = 'confirmed' WHERE run_id = %s",  # needs confirmed_at
        "UPDATE cases SET status = 'closed' WHERE run_id = %s",  # needs closed_at
    ],
)
def test_constraints_keep_results_consistent(
    conn: psycopg.Connection, tmp_path: Path, statement: str
) -> None:
    wid = _fresh_id("check")
    world = read_world(
        write_world(tmp_path / "w", [account("C0001")], [event("ev-1", 0, "C0001", "login", "login")])
    )
    load_world(conn, world, world_id=wid)
    run_id = _run_with_results(conn, wid)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(statement, (run_id,))


def _two_worlds(conn: psycopg.Connection, tmp_path: Path) -> tuple[str, str, str]:
    """World A (accounts C0001, C0002; ev-1 by C0001) with a run, and world B with its own ev-9."""
    a, b = _fresh_id("fk-a"), _fresh_id("fk-b")
    events = [event("ev-1", 0, "C0001", "login", "login"), event("ev-2", 5, "C0002", "login", "login")]
    load_world(
        conn,
        read_world(write_world(tmp_path / "a", [account("C0001"), account("C0002")], events)),
        world_id=a,
    )
    other = [event("ev-9", 0, "C0001", "login", "login")]
    load_world(conn, read_world(write_world(tmp_path / "b", [account("C0001")], other, seed=109)), world_id=b)
    return a, b, _run_with_results(conn, a)


@pytest.mark.parametrize(
    ("statement", "why"),
    [
        (
            "INSERT INTO cases (run_id, world_id, case_id, account_id, trigger_event_id, opened_at) "
            "VALUES (%(run)s, %(a)s, 'case-2', 'C0002', 'ev-1', now())",
            "the trigger event belongs to another account",
        ),
        (
            "INSERT INTO cases (run_id, world_id, case_id, account_id, trigger_event_id, opened_at) "
            "VALUES (%(run)s, %(a)s, 'case-2', 'C0001', 'ev-9', now())",
            "the trigger event is in another world",
        ),
        (
            "INSERT INTO cases (run_id, world_id, case_id, account_id, trigger_event_id, opened_at) "
            "VALUES (%(run)s, %(b)s, 'case-2', 'C0001', 'ev-9', now())",
            "the run replays another world",
        ),
        (
            "INSERT INTO case_events (run_id, world_id, case_id, event_id) "
            "VALUES (%(run)s, %(a)s, 'case-1', 'ev-9')",
            "the case event is in another world",
        ),
        (
            "INSERT INTO decisions (run_id, world_id, decision_id, event_id, case_id, decided_at, action, "
            "risk_score) VALUES (%(run)s, %(b)s, 'd-2', 'ev-9', NULL, now(), 'allow', 0.1)",
            "the decision is about an event of another world",
        ),
    ],
)
def test_results_cannot_point_into_another_world_or_account(
    conn: psycopg.Connection, tmp_path: Path, statement: str, why: str
) -> None:
    a, b, run_id = _two_worlds(conn, tmp_path)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute(statement, {"run": run_id, "a": a, "b": b})


# ----- command line ---------------------------------------------------------------------------


def test_command_line_round_trip(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    accounts, events = synthetic(300, accounts=20, seed=5)
    directory = write_world(tmp_path / "w", accounts, events, seed=105)
    _use_in_cli(monkeypatch, settings.database_schema)
    wid = _fresh_id("cli")
    assert main(["store", "migrate"]) == 0
    assert main(["store", "bench", "--load", str(directory)]) == 0
    assert main(["store", "load", str(directory), "--world-id", wid]) == 0
    assert main(["store", "load", str(directory), "--world-id", wid]) == 0
    assert main(["store", "status"]) == 0
    assert main(["store", "bench", wid]) == 0
    assert main(["store", "drop", wid]) == 0
    assert main(["store", "bench", wid]) == 2
    out = capsys.readouterr().out
    assert "300 events loaded in" in out
    assert "first window query over 300 events" in out
    assert "already loaded (same files)" in out
    assert f"{wid}: seed 105" in out
    assert "pass" in out
    assert f"World {wid} deleted" in out
    assert DB_URL not in out


def test_connect_reports_a_wrong_schema_name() -> None:
    bad = _settings("rta")
    with pytest.raises(StoreError, match="identifier"):
        connect(bad, schema="Robert'); DROP")


def test_query_errors_are_reported_by_category(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    schema = f"rta_test_{secrets.token_hex(4)}"  # never migrated: the events table is missing
    _use_in_cli(monkeypatch, schema)
    assert main(["store", "bench", "seed-0"]) == 2
    out = capsys.readouterr().out
    assert "database error 42P01" in out
    assert DB_URL not in out
