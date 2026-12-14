"""``rta reported`` (rta.detect.reported): every arm once on every reported world on FakeMeko, after
the tuning freeze, with a new run id, new datapacks and no cached answers per run and repeat.

**No reported world is ever built here.** The development worlds 100-101 stand in for the reported
ones (``reported_worlds`` is replaced in ``rta.detect.reported`` and ``rta.eval.frozen``), the record
is the synthetic one of tests/test_freeze.py, and the generator's builder is guarded
(tests/reported_guard.py). Every refusal is checked to happen before any world is built or any
run directory is written. Only the rules agents and a stub runner run; no model and no Meko.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

import rta.detect.reported as reported
import rta.eval.frozen as frozen
import rta.freeze
import rta.world.generator
from rta.cli import main
from rta.detect.reported import ReportedRunRefused, is_run_id_of, new_run_id, run_reported
from rta.detect.run import run_world
from rta.eval.frozen import run_frozen_eval
from rta.eval.report import render
from rta.memory import InDoubt
from rta.seeds import TUNING_SEEDS
from tests.test_freeze import fake_record

SEEDS = [100]  # a development world standing in for the reported worlds
COMMIT = "e" * 40
TAU = {"B0": 72, "C": 72, "D": 72}  # tests/test_freeze.py's fake record


@pytest.fixture
def frozen_record(tmp_path, monkeypatch):
    """The synthetic record at the record path, the stand-in worlds and the tag's commit."""
    path = tmp_path / "tuning-freeze.json"
    path.write_text(json.dumps(fake_record()), "utf-8")
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", path)
    monkeypatch.setattr(reported, "reported_worlds", lambda record: list(SEEDS))
    monkeypatch.setattr(frozen, "reported_worlds", lambda record: list(SEEDS))
    monkeypatch.setattr(frozen, "freeze_commit", lambda record: COMMIT)
    return path


class Built(Exception):
    pass


@pytest.fixture
def nothing_built(monkeypatch):
    """Any world built, or any replay started, raises: for the refusals. The record's own check
    builds tuning worlds 0 and 1 for their golden digests (rta.freeze), and only those."""
    real = rta.world.generator.Builder

    def builder(config, seed, *args, **kwargs):
        if seed not in TUNING_SEEDS:
            raise Built(seed)
        return real(config, seed, *args, **kwargs)

    def forbid(*args, **kwargs):
        raise Built

    monkeypatch.setattr(rta.world.generator, "Builder", builder)
    monkeypatch.setattr(reported, "replay_world", forbid)


def run(runs: Path, **kwargs: Any) -> dict[str, Any]:
    kwargs.setdefault("agents", "rules")
    return asyncio.run(run_reported(runs, **kwargs))


def summary(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "summary.json").read_text("utf-8"))


def log(runs: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (runs / "reported-runs.jsonl").read_text("utf-8").splitlines()]


# ----- run ids -----------------------------------------------------------------------------------


def test_every_run_id_is_new_and_names_its_arm_and_world():
    slot = "seed-100-memory-patterns-model-poisoning-naive"
    ids = {new_run_id(100, "patterns", "model", "naive") for _ in range(20)}
    assert len(ids) == 20
    assert all(is_run_id_of(run_id, slot) for run_id in ids)
    assert not is_run_id_of(slot, slot)  # the arm's fixed id is no run's id
    assert not is_run_id_of(f"{slot}-x", slot)
    assert not is_run_id_of(new_run_id(101, "patterns", "model", "naive"), slot)
    assert not is_run_id_of(None, slot)


# ----- refusals, before anything is built or written ---------------------------------------------


def test_no_record_is_refused_before_any_world(nothing_built, tmp_path):
    runs = tmp_path / "runs"
    with pytest.raises(ReportedRunRefused, match="no tuning freeze record"):
        run(runs)
    with pytest.raises(ReportedRunRefused, match="no tuning freeze record"):
        run(runs, seeds=[3])
    assert not runs.exists()


def test_an_invalid_record_is_refused(nothing_built, frozen_record, tmp_path):
    record = fake_record()
    record["n_live"] = 7
    frozen_record.write_text(json.dumps(record), "utf-8")
    with pytest.raises(ReportedRunRefused, match="not valid"):
        run(tmp_path / "runs")
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"seeds": [2]}, "seed 2 is burned"),
        ({"seeds": [100, 2]}, "seed 2 is burned"),
        ({"seeds": [101]}, "not a reported world of the freeze record"),
        ({"seeds": [0]}, "not a reported world of the freeze record"),
        ({"seeds": []}, "no worlds"),
        ({"arms": ("E",)}, "unknown arm"),
        ({"arms": ()}, "no arms"),
        ({"arms": ("B0", "A")}, "arms B0 and A share one run but not a τ"),  # rules shape: one run
        ({"arms": ("C",), "agents": None}, "the model arms need a model client"),
    ],
)
def test_refusals_come_before_any_world(nothing_built, frozen_record, tmp_path, kwargs, message):
    with pytest.raises(ReportedRunRefused, match=message):
        run(tmp_path / "runs", **kwargs)
    assert not (tmp_path / "runs").exists()


def test_burned_seed_is_refused_even_if_a_list_named_it(nothing_built, frozen_record, tmp_path, monkeypatch):
    monkeypatch.setattr(reported, "reported_worlds", lambda record: [2, 100])
    with pytest.raises(ReportedRunRefused, match="seed 2 is burned"):
        run(tmp_path / "runs")


class Client:
    """A model client's settings, as ``ModelClient`` has them (not callable, so not a bare runner)."""

    def __init__(self, strict: bool = True, cache_mode: str = "run", cli: Any = None) -> None:
        self.strict, self.cache_mode, self.cli = strict, cache_mode, cli
        self.scopes: list[str] = []

    def begin_run(self, scope: str) -> None:
        self.scopes.append(scope)
        if self.cli == "mismatch":
            raise RuntimeError(
                "the model configuration differs from rta/detect/model_pin.json in: cli_version"
            )


def test_a_client_whose_pin_does_not_hold_is_refused_before_any_run(nothing_built, frozen_record, tmp_path):
    client = Client(cli="mismatch")
    with pytest.raises(ReportedRunRefused, match=r"not ready: crash: RuntimeError: .* cli_version"):
        run(tmp_path / "runs", arms=("C",), agents=None, runner=client)
    assert client.scopes == [reported.PREFLIGHT_SCOPE]
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    ("client", "message"),
    [(Client(strict=False), "must be strict"), (Client(cache_mode="shared"), "no cached model answers")],
)
def test_a_client_that_could_fall_back_or_share_answers_is_refused(
    nothing_built, frozen_record, tmp_path, client, message
):
    with pytest.raises(ReportedRunRefused, match=message):
        run(tmp_path / "runs", arms=("C",), agents=None, runner=client)
    assert not (tmp_path / "runs").exists()


def test_a_tag_holding_another_record_is_refused(nothing_built, frozen_record, tmp_path, monkeypatch):
    def wrong(record):
        raise frozen.FrozenEvalError(
            "the freeze record at the tuning-freeze tag (abc) is not the record in use"
        )

    monkeypatch.setattr(frozen, "freeze_commit", wrong)
    with pytest.raises(ReportedRunRefused, match="not the record in use"):
        run(tmp_path / "runs")


# ----- the runs ----------------------------------------------------------------------------------


def test_runs_have_their_own_state_and_match_run_world(frozen_record, tmp_path):
    """W5: a new run id and new datapacks per run, an empty write index, the frozen τ; the decisions
    are those of ``run_world`` at that τ, so the new FakeMeko datapacks change nothing else."""
    runs = tmp_path / "runs"
    result = run(runs, arms=("B0", "C", "D"))
    assert [e["status"] for e in result["runs"]] == ["done"] * 3
    assert result["missing"] == []
    c = summary(runs / "seed-100-memory-patterns-rules")
    d = summary(runs / "seed-100-memory-patterns-rules-poisoning-governed")
    b0 = summary(runs / "seed-100-memory-off-rules")
    assert is_run_id_of(c["run_id"], "seed-100-memory-patterns-rules")
    assert (c["cutoff"], d["cutoff"], b0["cutoff"]) == (TAU["C"], TAU["D"], TAU["B0"])
    assert c["tuning_freeze_commit"] == COMMIT
    assert c["repeat_of"] is None
    assert c["degradations"] == []
    assert d["degradations"] == []
    [packs_c], [packs_d] = c["datapacks"], d["datapacks"]
    assert len({*packs_c.values(), *packs_d.values()}) == 4  # never shared between runs
    assert b0["datapacks"] == []  # memory off: no datapack at all
    assert (runs / "seed-100-memory-patterns-rules-poisoning-governed" / "injected_decisions.jsonl").exists()
    direct = asyncio.run(
        run_world(100, tmp_path / "direct", memory="patterns", agents="rules", cutoff=TAU["C"])
    )
    assert (runs / "seed-100-memory-patterns-rules" / "decisions.jsonl").read_bytes() == (
        Path(direct["directory"]) / "decisions.jsonl"
    ).read_bytes()
    events = [e["event"] for e in log(runs)]
    assert events == ["start", "done"] * 3
    # R6: rta eval --frozen reads these runs, replaying nothing, and names the run id used.
    report = run_frozen_eval(runs, arms=("B0", "C", "D"), agents="rules")
    used = {u["seed"]: u for u in report["runs_used"] if u["arms"] == ["C"]}
    assert used[100]["run_id"] == c["run_id"]
    assert report["degraded_worlds"]["count"] == 0
    assert f"| C | 100 | seed-100-memory-patterns-rules | {c['run_id']} | none |" in render(report)


def test_a_completed_run_is_never_run_again(frozen_record, tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    run(runs, arms=("B0",))
    first = summary(runs / "seed-100-memory-off-rules")

    def forbid(*args, **kwargs):
        raise Built

    monkeypatch.setattr(reported, "replay_world", forbid)
    result = run(runs, arms=("B0",))
    assert [e["status"] for e in result["runs"]] == ["completed earlier"]
    assert summary(runs / "seed-100-memory-off-rules") == first
    assert log(runs)[-1]["event"] == "skipped"


def failing(monkeypatch, fail: int, *, how: str = "crash"):
    """Replace the replay so that its first ``fail`` calls fail (``crash``: raise; ``fallback``: a
    model record with a rules-only fallback; ``doubt``: a memory write in doubt), and record each
    call's run id and gateways."""
    real = reported.replay_world
    calls: list[dict[str, Any]] = []

    async def replay(seed, **kwargs):
        calls.append({"run_id": kwargs["run_id"], "gateways": kwargs["gateways"]})
        if len(calls) <= fail and how == "crash":
            for gateway in (kwargs["gateways"] or {}).values():
                await gateway.aclose()
            raise RuntimeError(
                "the model call's retries ran out (no rules fallback). Start it again to resume from the"
                " cached answers."
            )
        with_memory = [c for c in calls if c["gateways"] is not None]
        if how == "doubt" and kwargs["gateways"] is not None and len(with_memory) <= fail:
            decider = kwargs["gateways"]["decider"]
            doubt = InDoubt("write", str(decider.datapacks.signals), f"{kwargs['run_id']}/k1")
            decider.in_doubt = lambda: [doubt]
        world, result = await real(seed, **kwargs)
        if len(calls) <= fail and how == "fallback":
            result.stats["model"] = {"fallbacks": 3}
        return world, result

    monkeypatch.setattr(reported, "replay_world", replay)
    return calls


@pytest.mark.parametrize("how", ["crash", "fallback", "doubt"])
def test_a_failed_run_is_repeated_once_at_once_with_new_state(frozen_record, tmp_path, monkeypatch, how):
    """F8: the repeat comes at once, before the next arm, with a new run id and new datapacks; the
    failed run, its reason and the repeat are recorded, and rta eval --frozen uses the repeat."""
    calls = failing(monkeypatch, 1, how=how)
    runs = tmp_path / "runs"
    result = run(runs, arms=("C", "B0"))
    statuses = [(e["arms"], e["status"]) for e in result["runs"]]
    assert statuses == [(["C"], "failed"), (["C"], "repeat done"), (["B0"], "done")]
    first_id, repeat_id = calls[0]["run_id"], calls[1]["run_id"]
    assert first_id != repeat_id
    assert all(is_run_id_of(r, "seed-100-memory-patterns-rules") for r in (first_id, repeat_id))
    assert calls[0]["gateways"]["decider"].datapacks != calls[1]["gateways"]["decider"].datapacks
    assert calls[0]["gateways"]["decider"].transport is not calls[1]["gateways"]["decider"].transport
    first, repeat = (
        runs / "seed-100-memory-patterns-rules",
        runs / "repeat" / "seed-100-memory-patterns-rules",
    )
    failure = json.loads((first / "failure.json").read_text("utf-8"))
    assert failure["run_id"] == first_id
    reason = {
        "crash": "crash: RuntimeError: the model call's retries ran out (no rules fallback).",
        "fallback": "rules-only fallback in 3 channel observations",
        "doubt": f"memory writes in doubt: decider: write {first_id}/k1",
    }[how]
    assert failure["failure"] == reason
    again = summary(repeat)
    assert (again["run_id"], again["repeat_of"], again["repeat_reason"]) == (repeat_id, first_id, reason)
    assert [(e["event"], e.get("run_id")) for e in log(runs)][:4] == [
        ("start", first_id), ("failed", first_id), ("start", repeat_id), ("done", repeat_id),
    ]  # fmt: skip
    if how != "fallback":  # a fallback's summary carries a model record, which a rules run may not have
        report = run_frozen_eval(runs, arms=("B0", "C"), agents="rules")
        [failed] = report["runs"]["failed"]
        assert (failed["run_id"], failed["failure"]) == (first_id, reason)  # rta reported's own reason
        assert report["runs"]["repeats"][0]["repeat_of"] == first_id
        used = next(u for u in report["runs_used"] if u["arms"] == ["C"])
        assert (used["run_id"], used["repeat_of"]) == (repeat_id, first_id)


def started(run_id: str, *, commit: str = COMMIT, cutoff: int = 72) -> dict[str, Any]:
    return {"run_id": run_id, "tuning_freeze_commit": commit, "cutoff": cutoff}


def test_a_failed_repeat_leaves_the_pair_missing_and_stops_the_call(frozen_record, tmp_path, monkeypatch):
    """A fault in the set-up would fail every run and its repeat: the call stops at the first pair
    left missing, so the next arm (B0) keeps its runs for after the fix."""
    calls = failing(monkeypatch, 2)
    runs = tmp_path / "runs"
    result = run(runs, arms=("C", "B0"))
    assert [e["status"] for e in result["runs"]] == ["failed", "repeat failed"]
    assert not (runs / "seed-100-memory-off-rules").exists()
    assert log(runs)[-1]["event"] == "stopped"
    result = run(runs, arms=("C",))
    assert result["runs"] == []
    assert result["missing"][0]["failure"].startswith("the repeat failed too")
    assert len(calls) == 2
    # Called again: no second repeat.
    result = run(runs, arms=("C",))
    assert result["runs"] == []
    assert result["missing"][0]["failure"].startswith("the repeat failed too")
    assert len(calls) == 2


def test_a_repeat_in_doubt_is_refused_by_the_frozen_evaluation(frozen_record, tmp_path, monkeypatch):
    failing(monkeypatch, 2, how="doubt")
    runs = tmp_path / "runs"
    run(runs, arms=("B0", "C"))
    with pytest.raises(
        frozen.FrozenEvalError, match=r"the repeat repeat/seed-100-memory-patterns-rules failed too"
    ):
        run_frozen_eval(runs, arms=("B0", "C"), agents="rules")


def test_a_run_in_doubt_whose_failure_record_was_lost_still_counts_as_failed(
    frozen_record, tmp_path, monkeypatch
):
    """The process stopped after the summary but before failure.json: the summary's in_doubt marks
    the run failed, for rta reported (its repeat comes next) and for rta eval --frozen."""
    failing(monkeypatch, 1, how="doubt")
    runs = tmp_path / "runs"
    first = runs / "seed-100-memory-patterns-rules"
    run(runs, arms=("B0", "C"))
    (first / "failure.json").unlink()
    report = run_frozen_eval(runs, arms=("B0", "C"), agents="rules")
    assert report["runs"]["failed"][0]["failure"].startswith("memory writes in doubt")
    shutil.rmtree(runs / "repeat")
    result = run(runs, arms=("C",))
    assert [e["status"] for e in result["runs"]] == ["repeat done"]


def test_a_repeat_owed_by_an_earlier_call_comes_first(frozen_record, tmp_path):
    runs = tmp_path / "runs"
    stopped = runs / "seed-100-memory-patterns-rules"
    stopped.mkdir(parents=True)
    (stopped / "run.json").write_text(json.dumps(started(new_run_id(100, "patterns", "rules"))), "utf-8")
    with pytest.raises(ReportedRunRefused, match="has no repeat yet; its repeat comes before anything else"):
        run(runs, arms=("B0",))
    assert not (runs / "seed-100-memory-off-rules").exists()
    result = run(runs, arms=("B0", "C"))
    assert [(e["arms"], e["status"]) for e in result["runs"]] == [(["C"], "repeat done"), (["B0"], "done")]


@pytest.mark.parametrize(
    ("record", "message"),
    [
        (lambda slot: started(f"{slot}"), "run id"),
        (lambda slot: started(new_run_id(100, "off", "rules"), commit="d" * 40), "freeze commit"),
        (lambda slot: started(new_run_id(100, "off", "rules"), cutoff=50), "cutoff 50"),
    ],
)
def test_runs_of_another_freeze_are_refused(nothing_built, frozen_record, tmp_path, record, message):
    runs = tmp_path / "runs"
    done = runs / "seed-100-memory-off-rules"
    done.mkdir(parents=True)
    (done / "run.json").write_text(json.dumps(record("seed-100-memory-off-rules")), "utf-8")
    with pytest.raises(ReportedRunRefused, match=f"not made by rta reported under this freeze .*{message}"):
        run(runs, arms=("B0",))


def test_a_run_whose_process_stopped_is_repeated(frozen_record, tmp_path, monkeypatch):
    """A run started again after it failed is a repeat: the stopped run keeps its id and gets a
    failure record, and the repeat has a new run id."""
    runs = tmp_path / "runs"
    stopped = runs / "seed-100-memory-off-rules"
    stopped.mkdir(parents=True)
    old = new_run_id(100, "off", "rules")
    (stopped / "run.json").write_text(json.dumps(started(old)), "utf-8")
    result = run(runs, arms=("B0",))
    assert [e["status"] for e in result["runs"]] == ["repeat done"]
    failure = json.loads((stopped / "failure.json").read_text("utf-8"))
    assert failure == {"run_id": old, "failure": "the run did not finish (its process stopped)"}
    again = summary(runs / "repeat" / "seed-100-memory-off-rules")
    assert again["repeat_of"] == old
    assert again["run_id"] != old


def test_model_runs_get_a_new_scope_per_run_and_repeat(frozen_record, tmp_path, monkeypatch):
    """No cached answers: the agents' scope (the answer cache's key) is the run's new id, also for
    the repeat. A stub runner stands in for the model; nothing is called."""
    import rta.detect.agents

    scopes: list[str | None] = []
    real = rta.detect.agents.make_agents

    def spy(mode, runner=None, *, run_id=None):
        scopes.append(run_id)
        return real("rules", None, run_id=run_id)  # the rules agents answer; no model call

    monkeypatch.setattr("rta.detect.run.make_agents", spy)
    failing(monkeypatch, 1)
    runs = tmp_path / "runs"
    run(runs, arms=("A",), agents=None, runner=lambda *args, **kwargs: None)
    assert len(scopes) == 1  # the first run crashed before its agents were made
    assert scopes[0] == summary(runs / "repeat" / "seed-100-memory-off-model")["run_id"]
    assert (
        json.loads((runs / "seed-100-memory-off-model" / "failure.json").read_text("utf-8"))["run_id"]
        != scopes[0]
    )


# ----- the command line --------------------------------------------------------------------------


def test_cli_runs_and_refuses(frozen_record, tmp_path, capsys):
    runs = tmp_path / "runs"
    assert main(["reported", "--runs", str(runs), "--arms", "B0", "--seeds", "100"]) == 0
    out = capsys.readouterr().out
    assert "world 100, arms B0: done" in out
    assert is_run_id_of(summary(runs / "seed-100-memory-off-rules")["run_id"], "seed-100-memory-off-rules")
    assert main(["reported", "--runs", str(runs), "--seeds", "2"]) == 2
    assert "refused: seed 2 is burned" in capsys.readouterr().out
    assert main(["reported", "--runs", str(runs), "--arms", "C", "--model-cache", "shared"]) == 2
    assert "no cached model answers" in capsys.readouterr().out


def test_cli_refuses_without_a_record(nothing_built, tmp_path, capsys):
    runs = tmp_path / "runs"
    assert main(["reported", "--runs", str(runs)]) == 2
    assert "refused: no tuning freeze record" in capsys.readouterr().out
    assert not runs.exists()
