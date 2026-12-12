"""The detector on the event store (``rta run --store postgres``) against a real PostgreSQL.

Like ``tests/test_store_db.py``, these run when RTA_TEST_DATABASE_URL is set and names a server
on this machine, each module run in its own throwaway schema that is dropped at the end. CI runs
them in the job "Event store on PostgreSQL 16" and fails if any is skipped.
"""

from __future__ import annotations

import asyncio
import os
import secrets
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from rta import commands
from rta.cli import main
from rta.config import Settings
from rta.detect import store_backend
from rta.detect.features import InProcessReuse
from rta.detect.feed import FeedItem
from rta.detect.memory import Pattern
from rta.detect.run import replay_world, run_world
from rta.detect.store_backend import StoreRegistry, StoreReuse
from rta.replay import order
from rta.store import StoreError, load_world, migrate, read_world, session
from rta.store.results import begin_run, finish_run
from tests.dbguard import explicit_settings, local_conninfo
from tests.worlds import START, account, event, synthetic, write_world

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
    # Only these values: no environment or secrets file can redirect the tests (Meko stays fake).
    return explicit_settings(
        {"RTA_DATABASE": "url", "RTA_DATABASE_URL": LOCAL_DB, "RTA_DATABASE_SCHEMA": schema}
    )


@pytest.fixture(scope="module")
def settings() -> Settings:
    settings = _settings(f"rta_test_{secrets.token_hex(4)}")
    yield settings
    with session(settings) as conn:
        conn.execute(
            sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(settings.database_schema))
        )


@pytest.fixture
def conn(settings: Settings):
    with session(settings) as connection:
        migrate(connection)
        yield connection


def _load(conn, directory: Path, accounts: list[dict], events: list[dict]) -> str:
    world_id = f"t-{secrets.token_hex(4)}"
    load_world(conn, read_world(write_world(directory, accounts, events)), world_id=world_id)
    return world_id


# ----- the identity: same decisions and traces on both backends --------------------------------


@pytest.mark.parametrize("memory", ["off", "signals", "patterns"])
@pytest.mark.parametrize("seed", [0, 1])
def test_postgres_backend_gives_byte_identical_decisions_and_traces(
    settings: Settings, tmp_path: Path, seed: int, memory: str
) -> None:
    files = ("decisions.jsonl", "trace.jsonl")
    outputs = {}
    for store in ("memory", "postgres"):
        result = asyncio.run(run_world(seed, tmp_path / store, memory=memory, settings=settings, store=store))
        directory = Path(result["directory"])
        outputs[store] = {name: (directory / name).read_bytes() for name in files}
        assert ("store" in result["stats"]) is (store == "postgres")
    for name in files:
        assert outputs["postgres"][name] == outputs["memory"][name], name


# ----- what a run writes -----------------------------------------------------------------------


def test_a_run_writes_cases_decisions_and_the_pattern_registry(settings: Settings, conn) -> None:
    for _ in range(2):  # a second run with the same id replaces the first
        world, result = asyncio.run(replay_world(0, memory="patterns", settings=settings, store="postgres"))
    stats = result.stats["store"]
    run_id = stats["run_id"]
    world_id = stats["world_id"]
    digest = world.manifest["sha256"]["events.jsonl"][:12]
    assert (run_id, world_id) == (f"seed-0-memory-patterns-rules.{digest}", f"seed-0-{digest}")
    assert stats["world_loaded_now"] is False  # loaded by the first run
    one = lambda q, *p: conn.execute(q, p).fetchone()  # noqa: E731
    # No staging run is left behind, and the finished run exists once.
    assert one("SELECT count(*) FROM runs WHERE run_id LIKE %s", f"{run_id}%")[0] == 1

    finished, arm, config = one("SELECT finished_at, arm, config FROM runs WHERE run_id = %s", run_id)
    assert finished is not None
    assert arm == "patterns"
    assert config["store"] == "postgres"
    assert one("SELECT world_id FROM runs WHERE run_id = %s", run_id)[0] == world_id

    # One decision per event, with the score and evidence ids of decisions.jsonl.
    rows = conn.execute(
        "SELECT event_id, case_id, action, risk_score, evidence, rationale FROM decisions WHERE run_id = %s",
        (run_id,),
    ).fetchall()
    assert len(rows) == len(result.decisions) == len(world.events)
    stored = {r[0]: r for r in rows}
    for d in result.decisions:
        _event_id, case_id, action, risk, evidence, rationale = stored[d["event_id"]]
        assert (case_id, action, evidence["score"], evidence["evidence_ids"]) == (
            d["case_id"], d["action"], d["score"], d["evidence_ids"]
        )  # fmt: skip
        assert risk == pytest.approx(d["score"] / 100)
        assert (rationale is not None) is d["agent_called"]

    # Cases: one per case id, opened by its first update, every decided and cited event in it.
    traces = {}
    for t in result.traces:
        traces.setdefault(t["case_id"], t)
    cases = conn.execute(
        "SELECT case_id, trigger_event_id, status FROM cases WHERE run_id = %s", (run_id,)
    ).fetchall()
    assert {c[0]: c[1] for c in cases} == {k: t["event_id"] for k, t in traces.items()}
    assert stats["cases_written"] == len(cases) == result.stats["cases"]
    members = conn.execute(
        "SELECT case_id, event_id FROM case_events WHERE run_id = %s", (run_id,)
    ).fetchall()
    cited = [(d["case_id"], (d["event_id"], *d["evidence_ids"])) for d in result.decisions if d["case_id"]]
    expected = {(case_id, i) for case_id, ids in cited for i in ids}
    assert set(members) == expected

    # The registry: every confirmed pattern with its provenance, in feed order.
    patterns = conn.execute(
        "SELECT pattern_id, status, confirmed_at, summary, evidence FROM pattern_registry"
        " WHERE run_id = %s ORDER BY (evidence ->> 'learned')::int",
        (run_id,),
    ).fetchall()
    learned = [f for f in result.stats["feed_items"] if f["pattern_id"]]
    assert [p[0] for p in patterns] == [f["pattern_id"] for f in learned]
    for (_, status, confirmed_at, summary, evidence), item in zip(patterns, learned, strict=True):
        assert status == "confirmed"
        assert confirmed_at is not None
        assert summary.startswith("confirmed account takeover pattern: ")
        assert evidence["confirmed_by"] == "analyst feed"
        assert evidence["feed_id"] == item["feed_id"]
        assert len(evidence["event_ids"]) == item["events"]
        assert evidence["indicators"]
        assert evidence["signals"]
        assert all(kind in ("device", "payee", "caller", "ip") for kind, _ in evidence["indicators"])


# ----- time: a lookup sees only what came before -----------------------------------------------


@pytest.mark.parametrize("batch", [1, 97, 5000])
def test_store_reuse_matches_the_in_process_dictionaries_event_by_event(
    conn, tmp_path_factory: pytest.TempPathFactory, batch: int
) -> None:
    # A synthetic world with shared devices, payees and caller numbers and many events per second.
    accounts, events = synthetic(2000)
    world_id = _load(conn, tmp_path_factory.mktemp("reuse"), accounts, events)
    in_process, store = InProcessReuse(accounts), StoreReuse(conn, world_id, batch=batch)
    answers = [(in_process.reused(d.event), store.reused(d.event)) for d in order(events)]
    assert all(a == b for a, b in answers)
    assert sum(bool(a) for a, _ in answers) > 100  # the world does reuse identifiers
    assert store.queries == -(-len(events) // batch)


def test_store_reuse_sees_earlier_events_of_the_same_second_but_never_later_ones(conn, tmp_path) -> None:
    accounts = [account("C1"), account("C2"), account("C3")]
    events = [
        # Same second: ev-2 sees ev-1 (earlier in replay order), ev-1 does not see ev-2.
        event("ev-1", 0, "C1", "login", "login", device_fp="fp-x"),
        event("ev-2", 0, "C2", "login", "login", device_fp="fp-x"),
        # A payee: only an earlier payee_add of another account counts, not a transfer.
        event("ev-3", 5, "C1", "transaction", "sepa_transfer", {"type": "sepa_transfer", "payee_id": "py-m"}),
        event("ev-4", 6, "C2", "transaction", "payee_add", {"type": "payee_add", "payee_id": "py-m"}),
        event("ev-5", 7, "C3", "transaction", "payee_add", {"type": "payee_add", "payee_id": "py-m"}),
        # A caller number heard first about C3, later about C1; the same account again is no reuse.
        event("ev-6", 8, "C3", "support", "support_contact", {"caller_number_hash": "cn-9"}),
        event("ev-7", 9, "C3", "support", "support_contact", {"caller_number_hash": "cn-9"}),
        event("ev-8", 9, "C1", "support", "support_contact", {"caller_number_hash": "cn-9"}),
        # A day-0 device of C1 used by C3.
        event(
            "ev-9", 10, "C3", "device", "new_device_seen", {"action": "new_device_seen"}, device_fp="fp-C1"
        ),
    ]
    world_id = _load(conn, tmp_path, accounts, events)
    store = StoreReuse(conn, world_id, batch=3)
    got = {d.event["event_id"]: store.reused(d.event) for d in order(events)}
    assert got == {
        "ev-1": (), "ev-2": ("device",), "ev-3": (), "ev-4": (), "ev-5": ("payee",),
        "ev-6": (), "ev-7": (), "ev-8": ("caller",), "ev-9": ("device",),
    }  # fmt: skip
    in_process = InProcessReuse(accounts)
    assert {d.event["event_id"]: in_process.reused(d.event) for d in order(events)} == got


def test_registry_matches_only_after_the_confirmation_and_the_first_pattern_wins(conn, tmp_path) -> None:
    accounts = [account("C1"), account("C2")]
    events = [
        event("ev-1", 0, "C1", "login", "login", device_fp="fp-evil"),
        event("ev-2", 10, "C2", "login", "login", device_fp="fp-evil"),
        event("ev-3", 11, "C2", "transaction", "payee_add", {"type": "payee_add", "payee_id": "py-m"}),
        event("ev-4", 12, "C2", "login", "login", device_fp="fp-C2"),  # day-0 device: never an indicator
    ]
    world_id = _load(conn, tmp_path, accounts, events)
    staging = begin_run(
        conn, f"r-{secrets.token_hex(4)}", world_id, arm="patterns", meko_mode="fake", config={}
    )
    registry = StoreRegistry(conn, world_id, staging, batch=10)
    delivered = list(order(events))
    assert registry.matches(delivered[0].event) == []  # nothing confirmed yet: no query at all
    assert registry.queries == 0

    at = int((START + timedelta(minutes=10)).timestamp())  # the second of ev-2
    evil, mule = ("device", "fp-evil"), ("payee", "py-m")
    first = Pattern("pattern-1", frozenset({"new_device"}), frozenset({evil}), ("ev-1",))
    second = Pattern("pattern-2", frozenset({"new_payee"}), frozenset({evil, mule}), ("ev-1",))
    registry.confirm(first, FeedItem("confirmed-1", at, ("ev-1",)))
    registry.confirm(second, FeedItem("confirmed-2", at, ("ev-1",)))
    # ev-2 is in the confirmation's own second: a pattern applies only to later events.
    assert registry.matches(delivered[1].event) == []
    # ev-3's payee is pattern-2's; fp-evil is pattern-1's (the first pattern confirmed with it).
    assert [(m.pattern_id, m.how, m.evidence_ids) for m in registry.matches(delivered[2].event)] == [
        ("pattern-2", "indicator", ("ev-3",))
    ]
    assert registry.matches(delivered[3].event) == []


def test_a_confirmation_empties_the_cached_batch(conn, tmp_path) -> None:
    accounts = [account("C1"), account("C2")]
    events = [
        event("ev-1", 0, "C1", "login", "login", device_fp="fp-evil"),
        event("ev-2", 10, "C2", "login", "login", device_fp="fp-evil"),
        event("ev-3", 20, "C2", "transaction", "payee_add", {"type": "payee_add", "payee_id": "py-m"}),
    ]
    world_id = _load(conn, tmp_path, accounts, events)
    staging = begin_run(
        conn, f"r-{secrets.token_hex(4)}", world_id, arm="patterns", meko_mode="fake", config={}
    )
    registry = StoreRegistry(conn, world_id, staging, batch=10)
    delivered = list(order(events))
    at = int(START.timestamp())
    registry.confirm(
        Pattern("pattern-1", frozenset(), frozenset({("device", "fp-evil")}), ("ev-1",)),
        FeedItem("confirmed-1", at, ("ev-1",)),
    )
    # One query answers ev-2 and caches ev-3, which matches nothing yet.
    assert [m.pattern_id for m in registry.matches(delivered[1].event)] == ["pattern-1"]
    assert registry.queries == 1
    assert registry._batches.cache == {"ev-3": []}
    # A new confirmation lists ev-3's payee: the cached answer must not be used.
    registry.confirm(
        Pattern("pattern-2", frozenset(), frozenset({("payee", "py-m")}), ("ev-1",)),
        FeedItem("confirmed-2", at, ("ev-1",)),
    )
    assert [m.pattern_id for m in registry.matches(delivered[2].event)] == ["pattern-2"]
    assert registry.queries == 2


# ----- replacing a run -------------------------------------------------------------------------


def _fail_on_second_query(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the second reuse query fail mid-run, with a message that must never be printed."""
    real, calls = store_backend.reuse_as_of, []

    def failing(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise psycopg.errors.UndefinedTable("relation at 10.9.8.7 failed, password hunter2")
        return real(*args, **kwargs)

    monkeypatch.setattr(store_backend, "reuse_as_of", failing)


def test_a_failed_run_leaves_the_finished_run_as_it_was(
    settings: Settings, conn, monkeypatch: pytest.MonkeyPatch, capsys, tmp_path
) -> None:
    _, done = asyncio.run(replay_world(0, memory="patterns", settings=settings, store="postgres"))
    run_id = done.stats["store"]["run_id"]

    def snapshot() -> tuple:
        count = lambda table: conn.execute(  # noqa: E731
            sql.SQL("SELECT count(*) FROM {} WHERE run_id = %s").format(sql.Identifier(table)), (run_id,)
        ).fetchone()[0]
        finished = conn.execute("SELECT finished_at FROM runs WHERE run_id = %s", (run_id,)).fetchone()
        return finished, *(count(t) for t in ("decisions", "cases", "case_events", "pattern_registry"))

    before = snapshot()
    assert before[0] is not None
    assert before[1] == len(done.decisions)
    assert before[4] > 0

    _fail_on_second_query(monkeypatch)
    with pytest.raises(psycopg.errors.UndefinedTable):
        asyncio.run(replay_world(0, memory="patterns", settings=settings, store="postgres"))
    assert snapshot() == before
    assert (
        conn.execute("SELECT count(*) FROM runs WHERE run_id LIKE %s", (f"{run_id}.part-%",)).fetchone()[0]
        == 0
    )

    # The command line reports the failure by category only.
    monkeypatch.setattr(commands, "load_settings", lambda: settings)
    _fail_on_second_query(monkeypatch)  # a fresh count for this run
    out_dir = tmp_path / "out"
    assert main(["run", "--memory", "patterns", "--store", "postgres", "--out", str(out_dir)]) == 2
    out = capsys.readouterr().out
    assert out.strip() == "Event store: database: database error 42P01 (UndefinedTable)."
    assert snapshot() == before


def test_a_run_over_another_world_is_never_replaced(conn, tmp_path) -> None:
    one_world = _load(conn, tmp_path / "a", [account("C1")], [event("ev-1", 0, "C1", "login", "login")])
    other_world = _load(conn, tmp_path / "b", [account("C1")], [event("ev-1", 5, "C1", "login", "login")])
    run_id = f"r-{secrets.token_hex(4)}"
    first = begin_run(conn, run_id, one_world, arm="off", meko_mode="none", config={})
    finish_run(conn, first, run_id, one_world, [], [])
    second = begin_run(conn, run_id, other_world, arm="off", meko_mode="none", config={})
    with pytest.raises(StoreError, match="another world"):
        finish_run(conn, second, run_id, other_world, [], [])
    stored = conn.execute("SELECT world_id, finished_at FROM runs WHERE run_id = %s", (run_id,)).fetchone()
    assert stored[0] == one_world
    assert stored[1] is not None


def test_a_run_of_another_world_committed_during_the_finish_is_never_deleted(
    settings: Settings, conn, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    # Two connections race for one final id: A finishes a run over one world while B commits a
    # finished run of the same id over another world right after A has checked for one.
    one_world = _load(conn, tmp_path / "a", [account("C1")], [event("ev-1", 0, "C1", "login", "login")])
    other_world = _load(conn, tmp_path / "b", [account("C1")], [event("ev-1", 5, "C1", "login", "login")])
    run_id = f"r-{secrets.token_hex(4)}"
    staging = begin_run(conn, run_id, one_world, arm="off", meko_mode="none", config={})
    real_execute = psycopg.Cursor.execute
    raced: list[bool] = []

    with session(settings) as other:

        def execute(cursor, query, *args, **kwargs):
            result = real_execute(cursor, query, *args, **kwargs)
            if cursor.connection is conn and not raced and "FOR UPDATE" in str(query):
                raced.append(True)  # B commits between A's check and A's delete
                real_execute(
                    other.cursor(),
                    "INSERT INTO runs (run_id, world_id, arm, meko_mode, finished_at)"
                    " VALUES (%s, %s, 'off', 'none', now())",
                    (run_id, other_world),
                )
            return result

        monkeypatch.setattr(psycopg.Cursor, "execute", execute)
        with pytest.raises(StoreError, match="another world"):
            finish_run(conn, staging, run_id, one_world, [], [])
        monkeypatch.undo()
    assert raced
    stored = conn.execute("SELECT world_id, finished_at FROM runs WHERE run_id = %s", (run_id,)).fetchone()
    assert stored[0] == other_world  # B's finished run survives
    assert stored[1] is not None
    # A's staged run was rolled back with the transaction, not lost: it can still be abandoned.
    assert conn.execute("SELECT count(*) FROM runs WHERE run_id = %s", (staging,)).fetchone()[0] == 1


def test_a_run_of_the_same_world_finished_concurrently_is_reported_as_such(
    settings: Settings, conn, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    # A and B finish the same run of the same world; B commits right after A's delete, so A's
    # insert meets B's run. B's run stays and A is told it lost the race, not "another world".
    world_id = _load(conn, tmp_path, [account("C1")], [event("ev-1", 0, "C1", "login", "login")])
    run_id = f"r-{secrets.token_hex(4)}"
    staging = begin_run(conn, run_id, world_id, arm="off", meko_mode="none", config={})
    real_execute = psycopg.Cursor.execute
    raced: list[bool] = []

    with session(settings) as other:

        def execute(cursor, query, *args, **kwargs):
            result = real_execute(cursor, query, *args, **kwargs)
            if cursor.connection is conn and not raced and str(query).startswith("DELETE FROM runs"):
                raced.append(True)  # B commits between A's delete and A's insert
                real_execute(
                    other.cursor(),
                    "INSERT INTO runs (run_id, world_id, arm, meko_mode, finished_at)"
                    " VALUES (%s, %s, 'off', 'none', now())",
                    (run_id, world_id),
                )
            return result

        monkeypatch.setattr(psycopg.Cursor, "execute", execute)
        with pytest.raises(StoreError, match="finished concurrently by another writer") as raised:
            finish_run(conn, staging, run_id, world_id, [], [])
        monkeypatch.undo()
    assert raced
    assert "another world" not in str(raised.value)
    stored = conn.execute("SELECT world_id, finished_at FROM runs WHERE run_id = %s", (run_id,)).fetchone()
    assert stored[0] == world_id  # B's finished run survives
    assert stored[1] is not None
