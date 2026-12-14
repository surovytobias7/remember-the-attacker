"""τ(C, live) from the live tuning runs' records (rta.eval.live_tau, ``rta tau``; item A8).

No live run is made here and no model or Meko is called. Most "live" runs are synthetic: tuning
worlds 0 and 1 replayed on FakeMeko with the rules agents (``run_world``), their decisions copied
into run directories shaped like a guided live tuning run's (arm C's live run id, a model record
under the pin, a completed ``live.json``), with a live-run log that holds them. The end-to-end test
at the end takes the live path's own dry run on FakeMeko instead: development world 100 (rules
agents) to measure M, then tuning worlds 0 and 1 with model agents on a fake in-process CLI
(tests/test_model_mode.py's ``FakeCli``: no program, no network, no model). Only worlds 0, 1 and
100 are generated; a run that names any other seed is refused before any world is built (and the
guard of tests/reported_guard.py stops seeds 2-22 in any case).
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

import rta.world
from rta.cli import main
from rta.detect.live import world_key
from rta.detect.live_log import LiveLog, Slot
from rta.detect.run import run_id_for, run_world
from rta.detect.score import pooled_cutoff
from rta.eval.live_tau import DRY_RUN_FILE_NAME, FILE_NAME, LiveTauRefused, fit_live_tau
from rta.freeze import TauFit
from rta.world import generate
from tests.test_eval_frozen import model_record

STAMP = "-20261216T100000Z-a1b2c3"


@pytest.fixture(scope="module")
def rules_runs(tmp_path_factory):
    """Tuning worlds 0 and 1 on FakeMeko in arm C's shape with the rules agents, and the expected
    fit by the other implementation of the same procedure (``pooled_cutoff``)."""
    out = tmp_path_factory.mktemp("rules")
    pairs = []
    for seed in (0, 1):
        asyncio.run(run_world(seed, out, memory="patterns", agents="rules"))
        directory = out / run_id_for(seed, "patterns", "rules")
        lines = (directory / "decisions.jsonl").read_text("utf-8").splitlines()
        pairs.append((generate(seed), [json.loads(line) for line in lines if line]))
    return out, pooled_cutoff(pairs, 0.05)


def live_run(rules: Path, runs: Path, seed: int, *, backend: str = "live", status: str = "completed",
             **summary_changes: Any) -> Path:  # fmt: skip
    """A synthetic guided live tuning run of ``seed``: the rules run's decisions as arm C's live run."""
    source = rules / run_id_for(seed, "patterns", "rules")
    run_id = run_id_for(seed, "patterns", "model") + STAMP
    target = runs / run_id
    target.mkdir(parents=True)
    shutil.copy(source / "decisions.jsonl", target / "decisions.jsonl")
    summary = json.loads((source / "summary.json").read_text("utf-8"))
    summary.update(run_id=run_id, agents="model")
    summary["stats"]["model"] = model_record()
    summary.update(summary_changes)
    (target / "summary.json").write_text(json.dumps(summary), "utf-8")
    live = {
        "run_id": run_id, "seed": seed, "memory": "patterns", "agents": "model", "backend": backend,
        "status": status, "allocation": {"turns": 10}, "used_in_run": {"turns": 8},
        "reconciliation": {"turns": {"ledger": 3, "portal": 4}}, "degradations": [],
    }  # fmt: skip
    (target / "live.json").write_text(json.dumps(live), "utf-8")
    return target


def log_runs(ledger: Path, *dirs: Path, status: str = "completed") -> list[Any]:
    log = LiveLog.beside(ledger)
    for directory in dirs:
        summary = json.loads((directory / "summary.json").read_text("utf-8"))
        log.start(summary["run_id"], world_key(summary["seed"], "patterns", "model"), Slot(None, None))
        log.end(summary["run_id"], status)
    return log.runs()


@pytest.fixture
def setup(rules_runs, tmp_path):
    rules, expected = rules_runs
    runs = tmp_path / "runs"
    dirs = [live_run(rules, runs, seed) for seed in (0, 1)]
    ledger = tmp_path / "ledger" / "ledger.jsonl"
    ledger.parent.mkdir()
    return rules, expected, runs, dirs, ledger


def test_the_fit_is_the_protocol_s_on_the_live_records(setup, tmp_path, monkeypatch):
    _rules, expected, _runs, dirs, ledger = setup

    def forbid(*_: Any, **__: Any) -> Any:
        raise AssertionError("the fit makes no replay, model or Meko call")

    import rta.detect.model_client
    import rta.detect.run
    import rta.memory

    monkeypatch.setattr(rta.detect.run, "replay_world", forbid)
    monkeypatch.setattr(rta.detect.model_client.ModelClient, "from_settings", forbid)
    monkeypatch.setattr(rta.memory, "open_gateway", forbid)
    out = tmp_path / "fit"
    result = fit_live_tau(list(reversed(dirs)), out, log_runs=log_runs(ledger, *dirs))
    assert result["cutoff"] == expected["cutoff"]
    assert result["benign_cohort"] == sum(w["benign_cohort"] for w in expected["worlds"])
    assert (result["arm"], result["backend"], result["dry_run_records"]) == ("C", "live", False)
    assert [w["seed"] for w in result["worlds"]] == [0, 1]
    entry = TauFit.model_validate(result["freeze_entry"])
    assert (entry.arm, entry.backend, entry.tau) == ("C", "live", expected["cutoff"])
    assert entry.tuning_benign_fp_customers == result["benign_fp_customers"]
    written = json.loads((out / FILE_NAME).read_text("utf-8"))
    assert written["freeze_entry"] == result["freeze_entry"]
    run = written["runs"][json.loads((dirs[0] / "summary.json").read_text("utf-8"))["run_id"]]
    assert run["reconciliation_before_world"] == {"turns": {"ledger": 3, "portal": 4}}
    assert run["degradations"] == []
    assert run["model"]["no_fallback"] is True


@pytest.mark.parametrize("seed", [2, 3, 12, 22, 100])
def test_a_run_of_any_other_seed_is_refused_before_any_world_is_built(setup, tmp_path, monkeypatch, seed):
    _rules, _expected, _runs, dirs, ledger = setup
    built: list[int] = []
    real = rta.world.generate
    monkeypatch.setattr(rta.world, "generate", lambda s, *a, **k: (built.append(s), real(s, *a, **k))[1])
    for name in ("summary.json", "live.json"):
        path = dirs[1] / name
        data = json.loads(path.read_text("utf-8"))
        data["seed"] = seed
        path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(LiveTauRefused, match=rf"seed {seed} is not a tuning seed.*seeds 0-1 only"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(ledger, *dirs))
    assert built == []  # not even the good run's tuning world
    assert not (tmp_path / "fit").exists()


def test_seeds_that_disagree_or_are_not_integers_are_refused(setup, tmp_path):
    _rules, _expected, _runs, dirs, _ledger = setup
    live = json.loads((dirs[0] / "live.json").read_text("utf-8"))
    (dirs[0] / "live.json").write_text(json.dumps({**live, "seed": 1}), "utf-8")
    with pytest.raises(LiveTauRefused, match="name different seeds"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=[])
    for bad in (0.0, True, "0", [0], {"a": 0}, None):
        for name in ("summary.json", "live.json"):
            data = json.loads((dirs[0] / name).read_text("utf-8"))
            (dirs[0] / name).write_text(json.dumps({**data, "seed": bad}), "utf-8")
        with pytest.raises(LiveTauRefused, match="not a tuning seed"):
            fit_live_tau(dirs, tmp_path / "fit", log_runs=[])


def test_one_run_of_each_tuning_world(setup, tmp_path):
    _rules, _expected, _runs, dirs, ledger = setup
    with pytest.raises(LiveTauRefused, match="one live tuning run per tuning world"):
        fit_live_tau(dirs[:1], tmp_path / "fit", log_runs=[])
    with pytest.raises(LiveTauRefused, match=r"each tuning world \[0, 1\], got seeds \[0, 0\]"):
        fit_live_tau([dirs[0], dirs[0]], tmp_path / "fit", log_runs=log_runs(ledger, dirs[0]))


def test_dry_runs_only_for_a_rehearsal_with_no_freeze_entry(rules_runs, tmp_path):
    rules, expected = rules_runs
    dirs = [live_run(rules, tmp_path / "runs", seed, backend="fake-dry-run") for seed in (0, 1)]
    runs = log_runs(tmp_path / "ledger.jsonl", *dirs)
    with pytest.raises(LiveTauRefused, match=r"not live Meko.*--dry-run-records"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=runs)
    real = tmp_path / "fit" / FILE_NAME
    real.parent.mkdir()
    real.write_text("the real fit", "utf-8")
    result = fit_live_tau(dirs, tmp_path / "fit", log_runs=runs, dry_run_records=True)
    assert result["cutoff"] == expected["cutoff"]
    assert result["file"] == str(tmp_path / "fit" / DRY_RUN_FILE_NAME)
    assert real.read_text("utf-8") == "the real fit"  # a rehearsal never replaces a real fit
    assert result["dry_run_records"] is True
    assert result["freeze_entry"] is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"agents": "rules"}, "agents is 'rules'"),
        ({"memory": "signals"}, "memory is 'signals'"),
        ({"poisoning": "governed"}, "poisoning is 'governed'"),
        ({"generator_version": "0"}, "generator_version is '0'"),
        ({"run_id": run_id_for(0, "patterns", "model")}, "plus the live path's stamp"),
        ({"decisions_sha256": "0" * 64}, "decisions_sha256"),
        ({"cutoff": 0}, "not a cutoff from 1 to 101"),
    ],
)
def test_a_run_that_is_not_arm_c_s_live_run_is_refused(rules_runs, tmp_path, change, message):
    rules, _ = rules_runs
    dirs = [live_run(rules, tmp_path / "runs", 0, **change), live_run(rules, tmp_path / "runs", 1)]
    with pytest.raises(LiveTauRefused, match=message):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(tmp_path / "ledger.jsonl", *dirs))


@pytest.mark.parametrize("backend", [[], {"x": 1}, None, 7])
def test_a_corrupt_backend_is_refused_not_a_crash(rules_runs, tmp_path, backend):
    rules, _ = rules_runs
    dirs = [live_run(rules, tmp_path / "runs", 0, backend=backend), live_run(rules, tmp_path / "runs", 1)]
    with pytest.raises(LiveTauRefused, match="not live Meko"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(tmp_path / "ledger.jsonl", *dirs))


def test_a_run_that_did_not_complete_is_refused(rules_runs, tmp_path):
    rules, _ = rules_runs
    dirs = [live_run(rules, tmp_path / "runs", 0, status="failed"), live_run(rules, tmp_path / "runs", 1)]
    with pytest.raises(LiveTauRefused, match="status is 'failed'"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(tmp_path / "ledger.jsonl", *dirs))


def test_the_live_run_log_decides_which_run_counts(setup, tmp_path, rules_runs):
    _rules, _expected, _runs, dirs, ledger = setup
    with pytest.raises(LiveTauRefused, match="the live-run log holds no run"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(ledger, dirs[1]))
    other = tmp_path / "other" / "ledger.jsonl"
    other.parent.mkdir()
    with pytest.raises(LiveTauRefused, match="as failed, not completed"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(other, *dirs, status="failed"))
    # A later run of world 0 (a declared rerun after a change) replaces the run given.
    later = tmp_path / "later" / "ledger.jsonl"
    later.parent.mkdir()
    entries = log_runs(later, *dirs)
    log = LiveLog.beside(later)
    rerun = run_id_for(0, "patterns", "model") + "-20261217T100000Z-ffffff"
    log.start(rerun, world_key(0, "patterns", "model"), Slot(None, "changed the prompts"))
    log.end(rerun, "failed", reason="crash: X")
    assert len(log.runs()) == len(entries) + 1
    with pytest.raises(LiveTauRefused, match=f"run {rerun} .* replaces it"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log.runs())


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"no_fallback": False}, "not strict"),
        ({"cache": "shared"}, "answer cache was 'shared'"),
        ({"answers": {"fresh": 0, "from_run": 0, "from_cache": 3}}, "came from the cache"),
        ({"pin": None}, "no model record with its pin"),
    ],
)
def test_the_model_record_must_be_a_strict_run_under_the_pin(rules_runs, tmp_path, changes, message):
    rules, _ = rules_runs
    first = live_run(rules, tmp_path / "runs", 0)
    summary = json.loads((first / "summary.json").read_text("utf-8"))
    summary["stats"]["model"] = model_record(**changes)
    (first / "summary.json").write_text(json.dumps(summary), "utf-8")
    dirs = [first, live_run(rules, tmp_path / "runs", 1)]
    with pytest.raises(LiveTauRefused, match=message):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(tmp_path / "ledger.jsonl", *dirs))


def test_another_pin_is_refused(setup, tmp_path):
    _rules, _expected, _runs, dirs, ledger = setup
    pin = json.loads((dirs[0] / "summary.json").read_text("utf-8"))["stats"]["model"]["pin"]
    with pytest.raises(LiveTauRefused, match="model pin cli_version"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(ledger, *dirs),
                     pin={**pin, "cli_version": "0.0.1"})  # fmt: skip


def test_decisions_that_are_not_the_world_s_are_refused(setup, tmp_path):
    _rules, _expected, _runs, dirs, ledger = setup
    path = dirs[0] / "decisions.jsonl"
    lines = path.read_text("utf-8").splitlines()[:-1]  # one event short
    raw = ("\n".join(lines) + "\n").encode()
    path.write_bytes(raw)
    summary = json.loads((dirs[0] / "summary.json").read_text("utf-8"))
    summary["decisions_sha256"] = hashlib.sha256(raw).hexdigest()
    (dirs[0] / "summary.json").write_text(json.dumps(summary), "utf-8")
    with pytest.raises(LiveTauRefused, match="not one per world event"):
        fit_live_tau(dirs, tmp_path / "fit", log_runs=log_runs(ledger, *dirs))


def test_rta_tau(setup, tmp_path, capsys):
    _rules, expected, _runs, dirs, ledger = setup
    log_runs(ledger, *dirs)
    out = tmp_path / "fit"
    args = ["tau", "--run", str(dirs[0]), "--run", str(dirs[1]), "--ledger", str(ledger), "--out", str(out)]
    assert main(args) == 0
    printed = capsys.readouterr().out
    assert f"τ(C, live) = {expected['cutoff']}" in printed
    assert (out / FILE_NAME).exists()
    assert main([*args[:3], "--ledger", str(ledger), "--out", str(out)]) == 2
    assert "τ(C, live) refused: give one live tuning run per tuning world" in capsys.readouterr().out


# ----- end to end, through the live path's own records -------------------------------------------


def test_the_fit_reads_the_records_the_live_path_writes(tmp_path, monkeypatch):
    """The real guided path, as a dry run on FakeMeko: development world 100 measures M (rules
    agents), then tuning worlds 0 and 1 run with model agents whose CLI is a fake in-process object
    (tests/test_model_mode.py's ``FakeCli``: no program, no network, no model). The fit then takes
    those two runs' own ``live.json``, summary, decisions and live-run log, so a change to the shape
    the live path writes shows here."""
    from rta.config import Settings
    from rta.detect.live import LiveOptions, run_live_world
    from rta.detect.model_client import ModelClient
    from rta.detect.tuning import VirtualClock
    from tests.test_live_tuning import COSTS, START
    from tests.test_model_mode import FakeCli, FakeTime

    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")
    dry = tmp_path / "out" / "live-dry-run"
    opts = LiveOptions(costs=COSTS, portal=None, dry_run=True, dry_dir=dry, clock=VirtualClock(START))

    def go(seed: int, **kwargs: Any) -> dict[str, Any]:
        world = run_live_world(seed, tmp_path / "out", opts, memory="patterns", settings=Settings(), **kwargs)
        return asyncio.run(world)

    measured = dataclasses.replace(opts, measure=True)
    asyncio.run(run_live_world(100, tmp_path / "out", measured, memory="patterns", settings=Settings()))
    dirs = []
    for seed in (0, 1):
        fake = FakeTime()
        client = ModelClient(FakeCli(by_input=True), strict=True, parallel=1, cache_mode="off",
                             sleep=fake.sleep, clock=fake.clock, notify=lambda m: None)  # fmt: skip
        result = go(seed, agents="model", runner=client)
        assert result["status"] == "completed"
        dirs.append(Path(result["directory"]))
    out = tmp_path / "fit"
    with pytest.raises(LiveTauRefused, match="--dry-run-records"):
        fit_live_tau(dirs, out, log_runs=LiveLog.beside(dry / "ledger.jsonl").runs())
    fit = fit_live_tau(dirs, out, log_runs=LiveLog.beside(dry / "ledger.jsonl").runs(), dry_run_records=True)
    assert fit["dry_run_records"] is True
    assert [w["seed"] for w in fit["worlds"]] == [0, 1]
    assert 1 <= fit["cutoff"] <= 101
    for run in fit["runs"].values():
        assert run["backend"] == "fake-dry-run"
        assert run["model"]["no_fallback"] is True
        assert isinstance(run["degradations"], list)
        assert set(run["reconciliation_before_world"]) >= {"turns", "memory_search"}
