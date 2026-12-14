"""No ``--live-dry-run`` on the reported seeds 3-22 or the burned seed 2 (the owner's decision of
14 Dec 2026; ``rta.detect.replication.refuse_dry_run``, called first by
``rta.detect.live.check_live_allowed`` and by ``rta run`` before it builds a model client).

Every test checks the refusal before anything is read, made or spent, and before any world is
built: the replay, the model client and the freeze record fail the test if they are reached, and
the guard of tests/reported_guard.py stops a reported world in any case. No model or Meko is called.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest

import rta.detect.model_client
import rta.detect.run
import rta.freeze
from rta.cli import main
from rta.config import Settings
from rta.detect import replication
from rta.detect.live import LiveOptions, check_live_allowed, run_live_world
from rta.detect.live_log import LiveRunRefused
from rta.detect.tuning import VirtualClock
from rta.seeds import BURNED_SEEDS, REPORTED_SEEDS
from tests.test_freeze import fake_record

COSTS = {"turns": 10, "memory_search": 10, "context_search": 10, "memory_add": 10}
JANUARY = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
REFUSED = (*BURNED_SEEDS, *REPORTED_SEEDS)


def forbid(*_: Any, **__: Any) -> Any:
    raise AssertionError("the refusal comes before this")


@pytest.fixture
def nothing_reached(monkeypatch, tmp_path):
    """A valid synthetic freeze record that names seeds 3-5 for the live replication, and every
    later step made to fail: the replay, the model client, and reading the record."""
    path = tmp_path / "tuning-freeze.json"
    path.write_text(json.dumps(fake_record()), "utf-8")
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", path)
    monkeypatch.setattr(replication, "load_record", forbid)
    monkeypatch.setattr(rta.detect.run, "replay_world", forbid)
    monkeypatch.setattr(rta.detect.model_client.ModelClient, "from_settings", forbid)


def dry(tmp_path, **changes: Any) -> LiveOptions:
    values: dict[str, Any] = {"costs": COSTS, "portal": None, "dry_run": True, "dry_dir": tmp_path / "dry",
                              "clock": VirtualClock(JANUARY)}  # fmt: skip
    return LiveOptions(**{**values, **changes})


@pytest.mark.parametrize("seed", REFUSED)
def test_every_reported_seed_and_the_burned_seed_are_refused_a_dry_run(nothing_reached, tmp_path, seed):
    kind = "the burned seed" if seed in BURNED_SEEDS else "a reported seed"
    message = (
        rf"^--live-dry-run is refused on seed {seed}, {kind}: no dry run of the reported seeds 3-22 or"
        r" the burned seed 2, before or after the freeze$"
    )
    with pytest.raises(LiveRunRefused, match=message):
        replication.refuse_dry_run(seed, True)
    # The live path refuses it first, whatever else the run asks (memory off included).
    for memory in ("patterns", "signals", "off"):
        with pytest.raises(LiveRunRefused, match=f"--live-dry-run is refused on seed {seed}"):
            check_live_allowed(seed, memory, Settings(), dry(tmp_path), None)
    with pytest.raises(LiveRunRefused, match=f"--live-dry-run is refused on seed {seed}"):
        asyncio.run(run_live_world(seed, tmp_path / "out", dry(tmp_path), memory="patterns", agents="model",
                                   settings=Settings(), runner=forbid))  # fmt: skip
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "dry").exists()


def test_the_refusal_holds_for_a_replication_world_of_a_valid_record(nothing_reached, tmp_path):
    """Seed 3 is a world of the record's live replication, in its named month, with the record's
    costs: the dry run is refused all the same, before the record is read."""
    with pytest.raises(LiveRunRefused, match="--live-dry-run is refused on seed 3"):
        asyncio.run(run_live_world(3, tmp_path / "out", dry(tmp_path), memory="patterns", agents="model",
                                   settings=Settings(), runner=forbid))  # fmt: skip
    assert not (tmp_path / "out").exists()


def test_tuning_and_development_seeds_and_live_runs_are_not_refused_by_it():
    for seed in (0, 1, 100, 119):
        replication.refuse_dry_run(seed, True)
    for seed in REFUSED:
        replication.refuse_dry_run(seed, False)  # the live run: the replication's gate decides


@pytest.mark.parametrize("seed", [2, 3, 22])
def test_rta_run_refuses_it_before_building_a_model_client(nothing_reached, tmp_path, capsys, seed):
    out = tmp_path / "out"
    costs = [f"--cost={b}={c}" for b, c in COSTS.items()]
    for agents in ("model", "rules"):
        args = ["run", "--seed", str(seed), "--memory", "patterns", "--agents", agents, "--live-dry-run",
                "--out", str(out), *costs]  # fmt: skip
        assert main(args) == 2
        printed = capsys.readouterr().out
        assert f"live run refused (nothing was spent): --live-dry-run is refused on seed {seed}" in printed
    assert not out.exists()
