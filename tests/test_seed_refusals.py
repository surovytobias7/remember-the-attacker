"""Refusals of the burned seed 2 and of the reported seeds 3-22 before the freeze, in the entry
points that read existing outputs: `rta walkthrough`, `rta store load` and `rta budget reconcile`.
Refusal only: no world is generated (the run and world directories hold only the files the
refusal reads), no database, no Meko call and no model call."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rta import freeze
from rta.cli import main
from rta.detect.run import check_runnable
from rta.detect.walkthrough import WalkthroughError, load_run
from rta.store import StoreError, read_world
from rta.world import SeedNotAllowedError
from tests.worlds import account, event, write_world

EXAMPLE = Path(__file__).resolve().parents[1] / "docs" / "budget-example.toml"
REFUSED = (2, 3, 22)  # the burned seed and the first and last reported seeds


def test_the_burned_seed_message_is_one_sentence_each() -> None:
    with pytest.raises(SeedNotAllowedError) as burned:
        check_runnable(2)
    text = str(burned.value)
    assert "Until then" not in text
    assert text.endswith("(docs/evaluation-protocol.md). Runs accept the tuning seeds 0-1 and the development"
                         " seeds 100-119.")  # fmt: skip
    with pytest.raises(SeedNotAllowedError) as reported:
        check_runnable(3)
    assert "Until then, runs accept" in str(reported.value)


def _run_directory(tmp_path: Path, seed: int) -> Path:
    """A run directory with only a summary naming ``seed`` and empty decisions and trace."""
    directory = tmp_path / f"run-{seed}"
    directory.mkdir()
    (directory / "summary.json").write_text(json.dumps({"seed": seed, "stats": {}}), encoding="utf-8")
    (directory / "decisions.jsonl").write_text("", encoding="utf-8")
    (directory / "trace.jsonl").write_text("", encoding="utf-8")
    return directory


@pytest.mark.parametrize("seed", REFUSED)
def test_walkthrough_refuses_a_run_of_a_refused_seed(tmp_path: Path, seed: int, capsys) -> None:
    directory = _run_directory(tmp_path, seed)
    # No world directory is given: the refusal comes before the world is looked for.
    with pytest.raises(WalkthroughError, match=f"seed {seed} is"):
        load_run(directory)
    assert main(["walkthrough", str(directory), "--out", str(tmp_path / "w.md")]) == 2
    assert f"seed {seed} is" in capsys.readouterr().out
    assert not (tmp_path / "w.md").exists()


def _world_directory(tmp_path: Path, seed: int) -> Path:
    """A small synthetic world whose manifest names ``seed`` (not the generator's world)."""
    events = [event("ev-00001", 0, "C0001", "login", "login", {"result": "success"})]
    return write_world(tmp_path / f"world-{seed}", [account("C0001")], events, seed=seed)


@pytest.mark.parametrize("seed", REFUSED)
def test_store_load_refuses_a_world_of_a_refused_seed(tmp_path: Path, seed: int, capsys) -> None:
    directory = _world_directory(tmp_path, seed)
    with pytest.raises(StoreError, match=f"not loaded: seed {seed} is"):
        read_world(directory)
    assert main(["store", "load", str(directory)]) == 2  # refused before any connection
    assert f"seed {seed} is" in capsys.readouterr().out


def test_reconcile_refuses_a_plan_naming_seeds_outside_the_reported_worlds(tmp_path: Path, capsys) -> None:
    planned = tmp_path / "budget.json"
    assert main(["budget", "plan", str(EXAMPLE), "--out", str(planned)]) == 0
    zero = {"turns": 0, "memory_search": 0, "context_search": 0, "memory_add": 0}
    readings = [part for b, n in zero.items() for flag in ("--portal", "--ledger-count")
                for part in (flag, f"{b}={n}")]  # fmt: skip
    for seeds in ([2, 3, 4], [1, 3, 4], [3, 4, 23]):
        saved = json.loads(planned.read_text("utf-8"))
        saved["freeze_record"]["live_replication"]["seeds"] = seeds
        edited = tmp_path / "edited.json"
        edited.write_text(json.dumps(saved), encoding="utf-8")
        capsys.readouterr()
        argv = ["budget", "reconcile", "--budget", str(edited), *readings, "--at", "2027-01-03T09:00:00Z"]
        assert main(argv) == 2
        err = capsys.readouterr().err
        assert "not reported worlds (3-22)" in err
        assert f"(3-22): {next(s for s in seeds if not 3 <= s <= 22)};" in err


@pytest.mark.parametrize("seed", [3, 22])
def test_an_unlocked_reported_seed_is_accepted(
    tmp_path: Path, seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the freeze, the seeds its record names pass both checks (the record is stood in for by
    ``unlocked_seeds``; no world is generated: the files are hand-written)."""
    monkeypatch.setattr(freeze, "unlocked_seeds", lambda: frozenset({2, seed}))
    # The run directory has no world: past the seed check, load_run asks for one.
    with pytest.raises(WalkthroughError, match="has no world directory"):
        load_run(_run_directory(tmp_path, seed))
    assert read_world(_world_directory(tmp_path, seed)).seed == seed
    with pytest.raises(SeedNotAllowedError, match="burned"):
        check_runnable(2)  # the burned seed stays refused whatever the record says
