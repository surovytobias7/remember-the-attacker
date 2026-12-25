"""``rta showcase --store postgres`` (rta.detect.showcase_store, docs/live-showcase.md) against a real
PostgreSQL: the same decisions and traces as in process, what refuses a live run, and a database that
fails in the middle of one. Meko is FakeMeko throughout, on the live run's path too.

They run where ``tests/test_detect_store_db.py`` does, each test in a schema of its own.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from pydantic import SecretStr

from rta.cli import main
from rta.commands.showcase import _print
from rta.config import Settings
from rta.detect import live, replication, showcase, showcase_store, store_backend
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.showcase import ShowcaseOptions, rehearse, run_showcase
from rta.detect.tuning import VirtualClock
from rta.freeze import load_record
from rta.memory import TransportFailed
from rta.store import migrate, session
from rta.store.db import migrations
from tests.dbguard import explicit_settings
from tests.test_detect_store_db import LOCAL_DB, pytestmark  # noqa: F401 - pytest reads the mark
from tests.test_live_january import RECORD, fail_once, move_clock
from tests.test_live_showcase import ALLOCATION, DECEMBER

SEED = 100  # of the live path's runs here; the dry run is the page's world 105
OPTIONS = ShowcaseOptions(confirmed=True, datapacks=10, postgres=True)
TABLES = ("runs", "cases", "case_events", "decisions", "pattern_registry")
NOTHING = dict.fromkeys(TABLES, 0)


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """The committed freeze record, which the tests otherwise do not see, and a day in December."""
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(replication, "load_record", lambda: record)
    move_clock(monkeypatch.setattr, DECEMBER)
    return monkeypatch


def settings_for(schema: str, tmp_path: Path) -> Settings:
    # Only these values: no environment or secrets file can redirect the tests (Meko stays fake).
    return explicit_settings(
        {"RTA_DATABASE": "url", "RTA_DATABASE_URL": LOCAL_DB, "RTA_DATABASE_SCHEMA": schema,
         "RTA_LEDGER_FILE": str(tmp_path / "ledger.jsonl")}
    )  # fmt: skip


@pytest.fixture
def settings(tmp_path: Path) -> Iterator[Settings]:
    made = settings_for(f"rta_test_{secrets.token_hex(4)}", tmp_path)
    with session(made) as conn:
        migrate(conn)
    yield made
    with session(made) as conn:
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(made.database_schema)))


def rows(settings: Settings) -> dict[str, int]:
    with session(settings) as conn:
        count = lambda table: conn.execute(  # noqa: E731
            sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
        ).fetchone()[0]
        return {table: count(table) for table in TABLES}


class StillClock(VirtualClock):
    """Only the waits move it, so two equal runs start in the same second however long each took."""

    def __call__(self) -> datetime:
        return self.start + timedelta(seconds=self.skipped)


def dry_run(out: Path, settings: Settings, *, postgres: bool) -> tuple[dict[str, Any], Path]:
    options = ShowcaseOptions(postgres=postgres, clock=StillClock(DECEMBER))
    record = asyncio.run(run_showcase(showcase.SEED, out, options, settings))
    return record, Path(record["directory"])


def backend(tmp_path: Path, settings: Settings) -> Any:
    return live._Backend(settings, tmp_path / "dry")


@pytest.fixture
def offline(frozen, tmp_path_factory: pytest.TempPathFactory, made: dict[str, Any] = {}) -> dict[str, Any]:  # noqa: B006
    """The live run's rehearsal in process, made once for the module: nothing changes it."""
    if not made:
        made.update(
            asyncio.run(rehearse(SEED, tmp_path_factory.mktemp("offline"), ShowcaseOptions(), Settings()))
        )
    return made


def go(
    tmp_path: Path, settings: Settings, offline: dict[str, Any], options: ShowcaseOptions = OPTIONS
) -> dict[str, Any]:
    """The live run's path with every refusal, on FakeMeko."""
    body, there = showcase._body(SEED, options, offline), backend(tmp_path, settings)
    run = showcase.guarded(
        showcase.kind_of(SEED), body, tmp_path / "out", there, ALLOCATION, options, refuse=True
    )
    return asyncio.run(run)


# ----- the same run -------------------------------------------------------------------------------


def test_the_dry_run_on_postgres_is_byte_for_byte_the_one_in_process(frozen, settings, tmp_path) -> None:
    # With this and the clock above both runs have the same id, so their files can be equal.
    frozen.setattr(showcase, "secrets", SimpleNamespace(token_hex=lambda n: "0" * 2 * n))
    plain, there = dry_run(tmp_path / "in-process", settings, postgres=False)
    assert rows(settings) == NOTHING  # without --store the database is not touched
    stored, here = dry_run(tmp_path / "postgres", settings, postgres=True)
    assert stored["run_id"] == plain["run_id"]
    for name in ("decisions.jsonl", "trace.jsonl", "case_files.jsonl"):
        assert (here / name).read_bytes() == (there / name).read_bytes(), name
        assert (here / name).stat().st_size > 10_000, name
    # Meko gets the same calls, and the run says the same of them.
    for key in ("used", "calls", "stored", "seen", "look_at", "incomplete", "allocation"):
        assert stored[key] == plain[key], key
    assert stored["decided_otherwise"] == 0
    assert "event_store" not in plain
    assert "store" not in plain["stats"]

    # The database holds this run once: the first pass, which only counts the calls, ran in process.
    stats = stored["stats"]["store"]
    assert stored["event_store"]["database"] == "url"
    assert stats["run_id"] == f"{stored['run_id']}.{stats['world_id'].rpartition('-')[2]}"
    assert rows(settings) == {
        "runs": 1, "cases": stats["cases_written"], "case_events": stats["case_events_written"],
        "decisions": stats["decisions_written"], "pattern_registry": stats["patterns_recorded"],
    }  # fmt: skip
    events = stored["stats"]["events"]
    assert (stats["decisions_written"], stats["events"], stats["events_answered"]) == (events,) * 3
    assert (stats["patterns_recorded"], stats["answered_otherwise"], stats["stopped"]) == (3, 0, None)
    with session(settings) as conn:
        run = conn.execute("SELECT run_id, arm, meko_mode, finished_at IS NOT NULL FROM runs").fetchone()
    assert run == (stats["run_id"], "patterns", "fake", True)


def traced(frozen: pytest.MonkeyPatch, file: Any) -> None:
    """libpq writes the protocol's messages of the run's own connection to ``file`` (not on Windows)."""
    connect = store_backend.connect

    def tracing(settings: Settings) -> psycopg.Connection:
        conn = connect(settings)
        conn.pgconn.trace(file.fileno())
        return conn

    frozen.setattr(store_backend, "connect", tracing)


def round_trips(trace: Path) -> int:
    """The server ends each with one of two messages: the end of a statement, or its readiness for COPY."""
    lines = [line.split("\t") for line in trace.read_text("utf-8", errors="replace").splitlines()]
    kinds = Counter(line[3] for line in lines if len(line) > 3 and line[1] == "B")
    return kinds["ReadyForQuery"] + kinds["CopyInResponse"]


def test_a_run_takes_the_round_trips_the_page_says(frozen, settings, tmp_path) -> None:
    trace = tmp_path / "protocol.txt"
    with trace.open("wb") as file:
        traced(frozen, file)
        dry_run(tmp_path / "out", settings, postgres=True)
    counted = round_trips(trace) + 2  # connect() sets the schema and the time zone before the trace
    page = (Path(__file__).parents[1] / "docs" / "live-showcase-runbook.md").read_text("utf-8")
    assert re.findall(r"\*\*(\d+) round trips\*\*", page) == [str(counted)]
    # --check's estimate leaves room for the connection itself: TCP, TLS and the password.
    assert counted + 5 <= showcase_store.ROUND_TRIPS <= counted + 10


# ----- before anything is spent -------------------------------------------------------------------


def refused(tmp_path: Path, settings: Settings, offline: dict[str, Any], why: str) -> None:
    before = backend(tmp_path, settings).log().runs()
    with pytest.raises(LiveRunRefused, match=why) as refusal:
        go(tmp_path, settings, offline)
    assert "127.0.0.1" not in str(refusal.value)
    assert backend(tmp_path, settings).log().runs() == before  # refused before a run is logged


def test_a_live_run_is_refused_without_a_ready_database(frozen, settings, offline, tmp_path) -> None:
    other = settings_for(f"rta_test_{secrets.token_hex(4)}", tmp_path)
    needed = f"schema is at version 0 and this code needs {len(migrations())}: run rta store migrate"
    refused(tmp_path, other, offline, needed)
    read_only = settings.model_copy(
        update={
            "database_url": SecretStr(make_conninfo(LOCAL_DB, options="-c default_transaction_read_only=on"))
        }
    )
    refused(tmp_path, read_only, offline, "the event store is read-only")
    # An unfinished run counts too: a run whose connection was lost leaves one behind.
    kept = showcase_store.KeptStore.open(settings, SEED, "showcase-100-lost", meko_mode="live")
    world_id = kept.backend.world_id
    refused(tmp_path, settings, offline, f"holds 1 earlier run of this world: .* rta store drop {world_id}")
    kept.close()
    assert rows(settings) == NOTHING
    assert go(tmp_path, settings, offline)["incomplete"] == []  # the loaded world alone refuses nothing
    refused(tmp_path, settings, offline, "the showcase ran before")  # the log's refusal comes first
    again = ShowcaseOptions(confirmed=True, datapacks=12, postgres=True, again="to see it twice")
    with pytest.raises(LiveRunRefused, match="holds 1 earlier run of this world"):
        go(tmp_path, settings, offline, again)


def test_the_check_reads_the_database_and_writes_nothing(frozen, settings, tmp_path, capsys) -> None:
    for name, value in {
        "RTA_MEKO_MODE": "live", "MEKO_API_KEY": "mko_tkn_not_a_real_key",
        "RTA_DATAPACK_SIGNALS": "11111111-1111-4111-8111-111111111111",
        "RTA_DATAPACK_PATTERNS": "22222222-2222-4222-8222-222222222222",
        "RTA_DATABASE_URL": LOCAL_DB, "RTA_DATABASE_SCHEMA": settings.database_schema,
    }.items():  # fmt: skip
        frozen.setenv(name, value)
    check = ["showcase", "--check", "--datapacks", "10"]
    assert main(check) == 0
    assert "event store" not in capsys.readouterr().out  # not looked at without --store
    assert main([*check, "--store", "postgres"]) == 0
    line = (
        r"ok    event store: the server of RTA_DATABASE_URL answers \(PostgreSQL \d+\.\d+\), .* takes \d+ ms"
    )
    assert re.search(line, capsys.readouterr().out)
    with session(settings) as conn:
        assert conn.execute("SELECT count(*) FROM worlds").fetchone() == (0,)
    frozen.setenv("RTA_DATABASE_URL", "postgresql://someone:hunter2@127.0.0.1:1/rta")
    assert main([*check, "--store", "postgres"]) == 1
    printed = capsys.readouterr().out
    assert "NO    event store: the event store is not ready: Database: could not connect" in printed
    assert not re.search("someone|hunter2|127", printed)


def test_a_store_that_cannot_be_opened_fails_the_run_before_any_datapack(
    frozen, settings, offline, tmp_path
) -> None:
    def failing(*args: Any, **kwargs: Any) -> str:
        raise psycopg.errors.DiskFull("no space at 10.9.8.7")

    frozen.setattr(store_backend, "begin_run", failing)  # the check before it passes
    frozen.setattr(live, "_new_datapacks", lambda *a: pytest.fail("a datapack was made"))
    why = r"before anything was made on Meko: database: database error 53100 \(DiskFull\)$"
    with pytest.raises(LiveRunFailed, match=why):
        go(tmp_path, settings, offline)
    (run,) = backend(tmp_path, settings).log().runs()
    assert (run.status, run.repeatable, run.datapacks) == ("failed", False, [])


# ----- in the middle of a run ---------------------------------------------------------------------


def cut(settings: Settings, frozen: pytest.MonkeyPatch, name: str, at: int) -> None:
    """The server ends the run's connection just before call number ``at`` of ``store_backend.<name>``."""
    original: Callable[..., Any] = getattr(store_backend, name)
    calls = []

    def cutting(conn: psycopg.Connection, *args: Any, **kwargs: Any) -> Any:
        calls.append(name)
        if len(calls) == at:
            with session(settings) as other:
                other.execute("SELECT pg_terminate_backend(%s, 5000)", (conn.info.backend_pid,))
        return original(conn, *args, **kwargs)

    frozen.setattr(store_backend, name, cutting)


@pytest.mark.parametrize(
    ("name", "at", "answered", "patterns"),
    [("reuse_as_of", 3, 1024, 3), ("confirm_pattern", 1, None, 0), ("indicator_hits", 2, None, 2),
     ("finish_run", 1, "all", 3)],
)  # fmt: skip
def test_a_database_that_dies_costs_the_run_nothing_of_meko(
    frozen, settings, offline, tmp_path, capsys, name, at, answered, patterns
) -> None:
    cut(settings, frozen, name, at)
    record = go(tmp_path, settings, offline)
    assert record["status"] == "completed"
    assert record["decided_otherwise"] == 0  # the in-process joins answered the rest
    (run,) = backend(tmp_path, settings).log().runs()
    assert run.status == "completed"
    stats, events = record["stats"]["store"], record["stats"]["events"]
    if answered is None:
        assert 0 < stats["events_answered"] < events
    else:
        assert stats["events_answered"] == (events if answered == "all" else answered)
    (line,) = record["incomplete"]  # and nothing of Meko's is in it
    assert line.startswith(f"the event store stopped answering after {stats['events_answered']} of {events}")
    assert line.endswith("): what it holds of this run is unfinished or unknown")
    counts = ("patterns_recorded", "cases_written", "case_events_written", "decisions_written")
    assert [stats[name] for name in counts] == [None] * 4
    _print(record, live=True)
    printed = capsys.readouterr().out
    assert "  patterns: unknown\n  cases: unknown\n  case events: unknown\n  decisions: unknown\n" in printed
    assert f"  INCOMPLETE: {line}\n" in printed
    assert not re.search("127.0.0.1|terminating", line)
    # What the Meko side did is all there, in the run's files too.
    assert (
        record["stored"]["decision_turns"]
        == record["stored"]["case_files"]
        == record["stats"]["case_updates"]
    )
    directory = Path(record["directory"])
    for file, count in {"decisions.jsonl": events, "trace.jsonl": record["stats"]["case_updates"]}.items():
        assert len((directory / file).read_text("utf-8").splitlines()) == count
    assert (directory / "meko-attempts.jsonl").stat().st_size > 0
    assert json.loads((directory / "live.json").read_text("utf-8"))["incomplete"] == [line]
    # The connection is gone, so the unfinished run stays with the patterns it had confirmed.
    assert rows(settings) == {**NOTHING, "runs": 1, "pattern_registry": patterns}
    with session(settings) as conn:
        assert conn.execute("SELECT count(*) FROM runs WHERE finished_at IS NOT NULL").fetchone() == (0,)


def test_a_statement_that_hangs_counts_as_a_failure(settings) -> None:
    kept = showcase_store.KeptStore.open(settings, SEED, "showcase-100-slow", meko_mode="fake")
    conn = kept.backend.conn
    assert conn.execute("SHOW statement_timeout").fetchone() == ("1min",)
    conn.execute("SET statement_timeout = '20ms'")
    assert kept.ask(lambda: conn.execute("SELECT pg_sleep(5)").fetchone(), "in process") == "in process"
    assert kept.lost == "database: database error 57014 (QueryCanceled)"
    assert kept.ask(lambda: pytest.fail("the store was asked again"), "in process") == "in process"
    kept.close()
    assert rows(settings) == NOTHING  # the connection still works, so the unfinished run is removed


def test_an_answer_that_differs_is_counted_and_listed(frozen, settings, offline, tmp_path) -> None:
    original = store_backend.StoreReuse.reused
    first = []

    def wrong(self: Any, event: Any) -> tuple[str, ...]:
        answer = original(self, event)
        if not answer and event["channel"] == "login" and not first:
            first.append(event["event_id"])
            return ("device",)
        return answer

    frozen.setattr(store_backend.StoreReuse, "reused", wrong)
    record = go(tmp_path, settings, offline)
    assert first
    line = "events whose exact joins SQL answered otherwise than the code in process: 1"
    assert line in record["incomplete"]
    assert record["stats"]["store"]["stopped"] is None


def test_a_run_that_fails_on_meko_leaves_no_run_in_the_database(frozen, settings, offline, tmp_path) -> None:
    fail_once(frozen, "memory_add", TransportFailed("memory_add", "connection lost"), at=50)
    with pytest.raises(LiveRunFailed, match="write in doubt"):
        go(tmp_path, settings, offline)
    assert rows(settings) == NOTHING
    (run,) = backend(tmp_path, settings).log().runs()
    assert run.status == "failed"


def test_the_command_prints_what_the_database_holds(frozen, settings, tmp_path, capsys) -> None:
    frozen.setenv("RTA_DATABASE_URL", LOCAL_DB)
    frozen.setenv("RTA_DATABASE_SCHEMA", settings.database_schema)
    command = ["showcase", "--store", "postgres", "--out", str(tmp_path / "out")]
    assert main(command) == 0
    printed = capsys.readouterr().out
    counts = rows(settings)
    assert re.search(r"in PostgreSQL \d+\.\d+ \(the server of RTA_DATABASE_URL\), run showcase-105-", printed)
    assert "events whose exact joins SQL answered: 2087, otherwise than in process: 0" in printed
    assert f"  patterns: 3\n  cases: {counts['cases']}\n  case events: {counts['case_events']}\n" in printed
    assert f"  decisions: {counts['decisions']}\n" in printed
    assert "events decided otherwise than in process: 0" in printed
    assert main(command) == 0  # a dry run may follow another one
    assert rows(settings)["runs"] == 2
    assert not (tmp_path / "ledger").exists()  # the owner's ledger was not touched
