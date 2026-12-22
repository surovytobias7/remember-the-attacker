"""The event-store backend of the detector without a database: refusals, errors and row building.
The runs against PostgreSQL are in ``tests/test_detect_store_db.py``."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import psycopg
import pytest

from rta.cli import main
from rta.detect import store_backend
from rta.detect.pipeline import RunResult
from rta.detect.run import replay_world
from rta.detect.store_backend import StoreBackend, StoreRegistry, result_rows, store_run_id
from rta.store import StoreError
from rta.store.queries import IndicatorHit


def test_poisoning_arms_refuse_the_store_backend(tmp_path, capsys):
    with pytest.raises(ValueError, match="in process only"):
        asyncio.run(replay_world(0, memory="patterns", poisoning="naive", store="postgres"))
    args = ["run", "--poisoning", "governed", "--store", "postgres", "--out", str(tmp_path)]
    assert main(args) == 2
    assert "in process only" in capsys.readouterr().out
    with pytest.raises(ValueError, match="sqlite"):
        asyncio.run(replay_world(0, memory="off", store="sqlite"))


def test_an_unreachable_store_is_reported_without_the_url(tmp_path, monkeypatch, capsys):
    url = "postgresql://someone:hunter2@127.0.0.1:1/rta"  # nothing listens on port 1
    monkeypatch.setenv("RTA_DATABASE_URL", url)
    assert main(["run", "--memory", "off", "--store", "postgres", "--out", str(tmp_path)]) == 2
    out = capsys.readouterr().out
    assert out.startswith("Event store: ")
    assert "could not connect" in out
    assert "hunter2" not in out
    assert "someone" not in out
    assert "127.0.0.1" not in out
    assert not list(tmp_path.iterdir())  # nothing written


def test_a_database_error_is_reported_by_category_only(tmp_path, monkeypatch, capsys):
    def failing(*args, **kwargs):
        raise psycopg.errors.InsufficientPrivilege(
            "permission denied at 10.1.2.3 for someone, password hunter2"
        )

    monkeypatch.setattr(StoreBackend, "open", failing)
    assert main(["run", "--memory", "off", "--store", "postgres", "--out", str(tmp_path)]) == 2
    out = capsys.readouterr().out
    assert out.strip() == "Event store: database: database error 42501 (InsufficientPrivilege)."


def test_only_tuning_and_development_worlds_run_on_the_store(monkeypatch):
    """The gate comes before any connection, and no freeze record opens it. No world is built here."""
    asked = []

    def connect(settings):
        asked.append(settings)
        raise StoreError("no database here")

    monkeypatch.setattr(store_backend, "connect", connect)
    monkeypatch.setattr("rta.freeze.unlocked_seeds", lambda *a, **k: frozenset(range(3, 23)))

    def start(seed: int) -> None:
        world = SimpleNamespace(seed=seed, manifest={"sha256": {"events.jsonl": "a" * 64}})
        StoreBackend.open(None, world, "r", arm="patterns", meko_mode="fake", config={})

    for seed in (0, 1, *range(100, 120)):
        with pytest.raises(StoreError, match="no database here"):
            start(seed)
    assert len(asked) == 22
    # Seed 2 and the reported seeds, the seeds next to the development worlds, and v2's scenarios.
    for seed in (*range(2, 23), 99, 120, -20001, -21001, -21020):
        with pytest.raises(StoreError, match="the development worlds 100-119 only"):
            start(seed)
    assert len(asked) == 22


def test_the_stored_run_id_names_the_world():
    def world(digest: str) -> SimpleNamespace:
        return SimpleNamespace(seed=0, manifest={"sha256": {"events.jsonl": digest * 64}})

    one, other = (
        store_run_id("seed-0-memory-off-rules", world("a")),
        store_run_id("seed-0-memory-off-rules", world("b")),
    )
    assert one == "seed-0-memory-off-rules.aaaaaaaaaaaa"
    assert other == "seed-0-memory-off-rules.bbbbbbbbbbbb"


def _decision(event_id: str, ts: str, case_id: str | None, *, called: bool, evidence=()) -> dict:
    return {
        "event_id": event_id, "ts": ts, "account_id": "C1", "score": 60 if case_id else 3,
        "action": "step_up" if case_id else "allow", "case_id": case_id, "agent_called": called,
        "evidence_ids": [*evidence, event_id],
    }  # fmt: skip


def _trace(event_id: str, ts: str, case_id: str) -> dict:
    return {"event_id": event_id, "ts": ts, "case_id": case_id, "reasoning": f"why {event_id}"}


def test_result_rows_build_cases_and_decisions_from_a_run():
    decisions = [
        _decision("ev-1", "2026-11-02T00:00:00Z", None, called=False),
        _decision("ev-2", "2026-11-02T01:00:00Z", "case-0001", called=True, evidence=("ev-1",)),
        _decision("ev-3", "2026-11-02T02:00:00Z", "case-0001", called=False, evidence=("ev-2",)),
        _decision("ev-4", "2026-11-04T01:00:00Z", "case-0001", called=True),  # last signal
        _decision("ev-5", "2026-11-06T02:00:00Z", None, called=False),  # 49 h later: case-0001 closed
        _decision("ev-6", "2026-11-06T03:00:00Z", "case-0002", called=True),  # still open at the end
    ]
    traces = [
        _trace("ev-2", "2026-11-02T01:00:00Z", "case-0001"),
        _trace("ev-4", "2026-11-04T01:00:00Z", "case-0001"),
        _trace("ev-6", "2026-11-06T03:00:00Z", "case-0002"),
    ]
    cases, rows = result_rows(RunResult(decisions, traces, {}))
    first, second = cases
    assert (first.case_id, first.trigger_event_id, first.account_id) == ("case-0001", "ev-2", "C1")
    assert first.opened_at == datetime(2026, 11, 2, 1, tzinfo=UTC)
    assert first.closed_at == datetime(2026, 11, 6, 1, tzinfo=UTC)  # 48 h after the last signal
    assert sorted(first.event_ids) == ["ev-1", "ev-2", "ev-3", "ev-4"]  # decided and cited, once each
    assert (second.case_id, second.closed_at, second.event_ids) == ("case-0002", None, ("ev-6",))
    assert [r.decision_id for r in rows] == [d["event_id"] for d in decisions]
    assert [r.rationale for r in rows] == [None, "why ev-2", None, "why ev-4", None, "why ev-6"]
    assert rows[1].risk_score == 0.6
    assert rows[1].evidence == {"score": 60, "evidence_ids": ["ev-1", "ev-2"], "agent_called": True}


def test_registry_takes_the_first_pattern_per_kind_in_the_kinds_order(monkeypatch):
    hits = [
        IndicatorHit("ev-1", "ip", "pattern-1", 1),
        IndicatorHit("ev-1", "payee", "pattern-3", 3),
        IndicatorHit("ev-1", "payee", "pattern-2", 2),
        IndicatorHit("ev-1", "device", "pattern-3", 3),
        IndicatorHit("ev-2", "caller", "pattern-2", 2),
    ]
    monkeypatch.setattr(store_backend, "indicator_hits", lambda *a, **k: (["ev-1", "ev-2", "ev-3"], hits))
    registry = StoreRegistry(None, "w", "r")  # type: ignore[arg-type]  # never queried here
    registry.confirmed = 3
    answer = registry._fetch((datetime(2026, 11, 2, tzinfo=UTC), "ev-1"))
    # device -> pattern-3, payee -> pattern-2 (confirmed before pattern-3), ip -> pattern-1.
    assert [m.pattern_id for m in answer["ev-1"]] == ["pattern-3", "pattern-2", "pattern-1"]
    assert [(m.pattern_id, m.how, m.evidence_ids) for m in answer["ev-2"]] == [
        ("pattern-2", "indicator", ("ev-2",))
    ]
    assert answer["ev-3"] == []
