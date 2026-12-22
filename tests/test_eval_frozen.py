"""``rta eval --frozen`` (rta.eval.frozen): the reported worlds scored from the freeze record's τ
and the existing runs, with no replay, no refit and no model or Meko call.

**No reported world is ever built here.** The tests run long before the tuning freeze, so the
development worlds stand in for the reported ones: ``reported_worlds`` is replaced by a function
that returns development seeds, and the record is a synthetic one in a temporary directory. The
generator's builder is also guarded (tests/reported_guard.py, installed by tests/conftest.py):
any attempt to build a world for a seed 2-22 raises before anything of it exists. The runs are
written by ``run_world`` with the rules agents on FakeMeko and given run ids of their own, as
``rta reported`` writes them (tests/test_reported_runs.py runs that entry point itself); the model
runs are synthetic copies of them with a model record, so no model is ever called.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

import rta.eval.frozen as frozen
import rta.freeze
from rta.cli import main
from rta.detect.run import run_id_for, run_world
from rta.eval import arm_by_name, run_eval
from rta.eval.frozen import PIN_KEYS, FrozenEvalError, run_frozen_eval
from rta.eval.report import render
from rta.world.generator import GENERATOR_VERSION
from tests.test_freeze import PIN, fake_record

SEEDS = (100, 101)  # development worlds standing in for the reported worlds
ARMS = ("B0", "A", "B", "C", "D", "D-naive")
COMMIT = "f" * 40
STAMP = "20261220T100000Z"


def fresh(slot: str, repeat: bool = False) -> str:
    """The run id ``rta reported`` would give a run (or its repeat) of the arm and world ``slot``."""
    return f"{slot}-{STAMP}-{'d4e5f6' if repeat else 'a1b2c3'}"


COMPARED = ("seeds", "budget", "arms_requested", "agents", "waves_shown", "arms", "primary", "family")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A direct ``run_eval`` in the rules shape on the stand-in worlds, and every arm's run of
    every stand-in world written by ``run_world`` at the τ that run_eval fitted."""
    direct = asyncio.run(run_eval(arms=ARMS, seeds=SEEDS, agents="rules"))
    taus = direct["header"]["this_run"]["tau"]
    runs = tmp_path_factory.mktemp("runs")
    for name in ARMS:
        arm = arm_by_name(name).with_agents("rules")
        for seed in SEEDS:
            if not (runs / run_id_for(seed, arm.memory, arm.agents, arm.poisoning)).exists():
                asyncio.run(run_world(seed, runs, memory=arm.memory, agents="rules", cutoff=taus[name],
                                      poisoning=arm.poisoning))  # fmt: skip
    arm_c = arm_by_name("C").with_agents("rules")
    traced = {run_id_for(seed, arm_c.memory, arm_c.agents, arm_c.poisoning) for seed in SEEDS}
    for directory in runs.iterdir():  # the frozen evaluation reads the summary and decisions, and C's traces
        shutil.rmtree(directory / "world")
        # A run id of its own and its degradations, as rta reported writes them (W5, B12).
        path = directory / "trace.jsonl"
        if directory.name in traced:
            rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
            replace(path, "".join(json.dumps(r | {"run_id": fresh(directory.name)}) + "\n" for r in rows))
        else:
            path.unlink()
        edit(
            directory / "summary.json",
            lambda s, slot=directory.name: s.update(run_id=fresh(slot), degradations=[], in_doubt=[]),
        )
    return direct, taus, runs


def record_for(direct: dict[str, Any], taus: dict[str, int]) -> dict[str, Any]:
    """The synthetic freeze record: the fake record of tests/test_freeze.py with every arm's τ and
    tuning false positives set to what ``run_eval`` fitted."""
    record = fake_record()
    rows = {**direct["arms"], **direct["descriptive"]["poisoning_arms"]["arms"]}
    for fit in record["taus"]:
        fit["tau"] = taus[fit["arm"]]
        if fit["arm"] in rows:
            fit["tuning_benign_fp_customers"], fit["tuning_benign_cohort"] = rows[fit["arm"]][
                "tuning_benign_fp"
            ]
    return record


@pytest.fixture
def setup(built, tmp_path, monkeypatch):
    """A private copy of the runs, the synthetic record at the record path, the stand-in worlds
    and the tag's commit. Returns (direct report, τ by arm, runs directory, record path)."""
    direct, taus, source = built
    runs = tmp_path / "runs"
    # Hard links keep the copies free on a small temporary disk; every edit below replaces a file
    # (``replace``) rather than writing into it, so the shared runs are never changed.
    shutil.copytree(source, runs, copy_function=os.link)
    path = tmp_path / "tuning-freeze.json"
    path.write_text(json.dumps(record_for(direct, taus)), "utf-8")
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", path)
    monkeypatch.setattr(frozen, "reported_worlds", lambda record: list(SEEDS))
    monkeypatch.setattr(frozen, "freeze_commit", lambda record: COMMIT)
    return direct, taus, runs, path


def summary_path(runs: Path, seed: int, name: str, agents: str = "rules", repeat: bool = False) -> Path:
    arm = arm_by_name(name).with_agents(agents)  # type: ignore[arg-type]
    base = runs / "repeat" if repeat else runs
    return base / run_id_for(seed, arm.memory, arm.agents, arm.poisoning) / "summary.json"


def replace(path: Path, text: str) -> None:
    """Write ``path`` as a new file, never into a hard-linked one."""
    path.unlink()
    path.write_text(text, "utf-8")


def edit(path: Path, change) -> None:
    summary = json.loads(path.read_text("utf-8"))
    change(summary)
    replace(path, json.dumps(summary))


def model_record(**changes: Any) -> dict[str, Any]:
    """A model run's record as ``ModelClient.record`` writes it, for a strict run under the pin."""
    record = {
        "pin": {"file": "rta/detect/model_pin.json", **{key: PIN[key] for key in PIN_KEYS}},
        "views_asked": 40, "strict": True, "cache": "run", "no_fallback": True, "fallbacks": 0,
        "fallback_reasons": {},
        "answers": {"fresh": 40, "from_run": 0, "from_cache": 0}, "cli_calls": 40, "retries": 0,
        "pauses": [], "tokens": {}, "call_seconds": 12.0,
    }  # fmt: skip
    record.update(changes)
    return record


def make_model_run(runs: Path, seed: int, *, repeat: bool = False, **changes: Any) -> Path:
    """Arm A's model run of ``seed``: B0's rules run (the same decisions in the rules shape) with
    arm A's run id and a model record. Nothing is replayed and no model is called."""
    source = summary_path(runs, seed, "B0").parent
    target = summary_path(runs, seed, "A", agents="model", repeat=repeat).parent
    target.mkdir(parents=True)
    shutil.copy(source / "decisions.jsonl", target / "decisions.jsonl")
    summary = json.loads((source / "summary.json").read_text("utf-8"))
    slot = run_id_for(seed, "off", "model")
    summary.update(run_id=fresh(slot, repeat), agents="model", repeat_of=fresh(slot) if repeat else None)
    summary["stats"]["model"] = model_record(**changes)
    (target / "summary.json").write_text(json.dumps(summary), "utf-8")
    return target


# ----- the happy path ----------------------------------------------------------------------------


def test_run_outputs_record_how_they_were_run(built):
    _, taus, runs = built
    summary = json.loads(summary_path(runs, 100, "D").read_text("utf-8"))
    assert summary["memory"] == "patterns"
    assert summary["poisoning"] == "governed"
    assert summary["cutoff"] == taus["D"]
    assert summary["generator_version"] == GENERATOR_VERSION
    assert isinstance(summary["seconds"], float)


def test_arm_cs_traces_serve_three_descriptions_only(setup):
    """Without them the memory evidence, the flags without the points for memory and the memory searches
    are left out and nothing else changes; traces of another run refuse the evaluation
    (``rta.eval.evidence``)."""
    direct, _, runs, _ = setup
    path = summary_path(runs, 101, "C").parent / "trace.jsonl"
    report = run_frozen_eval(runs, arms=ARMS, agents="rules")
    assert report["descriptive"]["memory_evidence"] == direct["descriptive"]["memory_evidence"]
    assert report["descriptive"]["memory_evidence"]["all_caught"]["campaigns"] > 0
    assert report["descriptive"]["memory_searches"] == direct["descriptive"]["memory_searches"]
    assert report["descriptive"]["memory_searches"]["patterns"]["updates"] > 0
    assert report["descriptive"]["memory_weight"] == direct["descriptive"]["memory_weight"]
    assert report["descriptive"]["memory_weight"]["first_flag"]["later"] > 0
    replace(path, (summary_path(runs, 100, "C").parent / "trace.jsonl").read_text("utf-8"))
    with pytest.raises(
        FrozenEvalError, match="arm C, world 101: run seed-101-memory-patterns-rules: its traces"
    ):
        run_frozen_eval(runs, arms=ARMS, agents="rules")
    path.unlink()
    without = run_frozen_eval(runs, arms=ARMS, agents="rules")
    for key in ("memory_evidence", "memory_searches", "memory_weight"):
        assert without["descriptive"].pop(key) is None
        report["descriptive"].pop(key)
    assert without == report


def test_frozen_eval_matches_a_direct_run_eval(setup):
    direct, taus, runs, _ = setup
    report = run_frozen_eval(runs, arms=ARMS, agents="rules")
    for key in COMPARED:
        assert report[key] == direct[key], key
    timed = ("cost_and_latency", "cost_and_latency_per_world")  # their seconds differ between two runs
    descriptive = {k: v for k, v in report["descriptive"].items() if k not in timed}
    assert descriptive == {k: v for k, v in direct["descriptive"].items() if k not in timed}
    assert set(descriptive["poisoning_arms"]["arms"]) == {"D", "D-naive"}
    for name in ARMS:
        assert [w["memory_calls"] for w in report["descriptive"][timed[1]][name]["worlds"]] == [
            w["memory_calls"] for w in direct["descriptive"][timed[1]][name]["worlds"]
        ]
        assert (
            report["descriptive"]["cost_and_latency"][name]["memory_calls"]
            == (direct["descriptive"]["cost_and_latency"][name]["memory_calls"])
        )
    # R1: the header's frozen values come from the record, the tag and the pin.
    header = report["header"]
    assert header["tuning_freeze_commit"] == COMMIT
    assert (header["model"], header["cli_version"], header["n_live"]) == (PIN["model"], PIN["cli_version"], 0)
    assert header["tau"] == taus
    assert header["this_run"]["tau"] == taus
    # Every arm's frozen τ is printed, also when only some arms are evaluated.
    some = run_frozen_eval(runs, arms=("B0", "C"), agents="rules")
    assert some["header"]["tau"] == taus
    assert some["header"]["this_run"]["tau"] == {"B0": taus["B0"], "C": taus["C"]}
    assert "; not evaluated: A, B, D, D-naive |" in render(some)
    # Which run record each arm and world used.
    used = {(tuple(u["arms"]), u["seed"]): u["run"] for u in report["runs_used"]}
    assert used[(("B0", "A"), 100)] == "seed-100-memory-off-rules"
    assert used[(("D-naive",), 101)] == "seed-101-memory-patterns-rules-poisoning-naive"
    assert len(used) == 5 * len(SEEDS)  # B0 and A share one run in the rules shape
    assert report["runs"]["failed"] == []
    assert report["runs"]["repeats"] == []
    text = render(report)
    assert text.startswith("# Evaluation (development worlds; not a result; τ read from the freeze record")
    assert f"| Tuning freeze commit | {COMMIT} | |" in text
    assert "| N_live | 0 |" in text
    assert "not frozen" not in text
    assert (
        f"| B0, A | 100 | seed-100-memory-off-rules | {fresh('seed-100-memory-off-rules')} | none |" in text
    )
    assert (
        "Degraded worlds: 0 (per arm: B0 0 of 2, A 0 of 2, B 0 of 2, C 0 of 2, D 0 of 2, D-naive 0 of 2)."
        in text
    )
    assert render({**report, "seeds": [3, 4]}).startswith("# Evaluation (reported worlds; τ read from")


def test_model_runs_are_read_with_their_pin(setup):
    _, _, runs, _ = setup
    for seed in SEEDS:
        make_model_run(runs, seed)
    report = run_frozen_eval(runs, arms=("A",))
    assert report["agents"] == {"A": "model"}
    assert [u["run"] for u in report["runs_used"]] == [f"seed-{s}-memory-off-model" for s in SEEDS]
    assert report["header"]["this_run"]["model"] == PIN["model"]
    assert report["descriptive"]["cost_and_latency"]["A"]["model_calls"] is not None


def test_frozen_eval_makes_no_model_or_meko_call(setup, monkeypatch):
    """No runner, client, CLI, agent, FakeMeko or gateway is constructed, and nothing is replayed."""
    _, _, runs, _ = setup
    for seed in SEEDS:
        make_model_run(runs, seed)

    class Called(Exception):
        pass

    def forbid(*args, **kwargs):
        raise Called

    import rta.detect.agents
    import rta.detect.claude_cli
    import rta.detect.model_client
    import rta.detect.run
    import rta.eval.harness
    import rta.memory
    import rta.memory.factory
    import rta.memory.fake
    import rta.memory.gateway

    for target, name in (
        (rta.detect.run, "replay_world"), (rta.eval.harness, "replay_world"), (rta.detect.run, "make_agents"),
        (rta.detect.agents, "make_agents"), (rta.detect.run, "open_gateway"), (rta.memory, "open_gateway"),
        (rta.memory.factory, "open_gateway"),
    ):  # fmt: skip
        monkeypatch.setattr(target, name, forbid)
    for cls in (rta.detect.model_client.ModelClient, rta.detect.claude_cli.IsolatedCli,
                rta.memory.fake.FakeMeko, rta.memory.gateway.MemoryGateway):  # fmt: skip
        monkeypatch.setattr(cls, "__init__", forbid)
    # Arm A's own agents (its synthetic model runs), then every arm in the rules shape.
    report = run_frozen_eval(runs, arms=("A",))
    assert report["arms"]["A"]["cutoff"] > 0
    report = run_frozen_eval(runs, arms=ARMS, agents="rules")
    assert set(report["arms"]) == {"B0", "A", "B", "C"}


# ----- refusals ----------------------------------------------------------------------------------


def test_no_record_is_refused(setup, monkeypatch, tmp_path):
    _, _, runs, path = setup
    path.unlink()
    with pytest.raises(FrozenEvalError, match="no tuning freeze record"):
        run_frozen_eval(runs, agents="rules")


def test_invalid_record_is_refused(setup):
    direct, taus, runs, path = setup
    record = record_for(direct, taus)
    record["n_live"] = 7
    path.write_text(json.dumps(record), "utf-8")
    with pytest.raises(FrozenEvalError, match="not valid"):
        run_frozen_eval(runs, agents="rules")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s.update(seed=102), "seed is 102, expected 100"),
        (lambda s: s.update(memory="signals"), "memory is 'signals'"),
        (lambda s: s.update(run_id="seed-100-memory-signals-rules"), "run_id is"),
        # The arm's fixed id is no run id of a run: every run gets a new one (W5).
        (lambda s: s.update(run_id="seed-100-memory-patterns-rules"), "not a new run id of"),
        (lambda s: s.update(run_id=fresh("seed-101-memory-patterns-rules")), "not a new run id of"),
        (lambda s: s.pop("degradations"), "no list of degradations"),
        (lambda s: s.update(agents="model"), "agents is 'model'"),
        (lambda s: s.update(cutoff=s["cutoff"] - 1), "cutoff is"),
        (lambda s: s.update(generator_version="world-v0"), "generator_version is 'world-v0'"),
        (lambda s: s.pop("seconds"), "no run statistics or seconds"),
        (lambda s: s["stats"].update(model=model_record()), "a rules run has a model record"),
        (
            lambda s: [s["stats"].pop(k) for k in ("memory_writes", "turns_logged")],
            "no count of memory_writes, turns_logged",
        ),
    ],
)
def test_mismatched_runs_are_refused(setup, change, message):
    _, _, runs, _ = setup
    edit(summary_path(runs, 100, "C"), change)
    with pytest.raises(FrozenEvalError, match=message) as caught:
        run_frozen_eval(runs, agents="rules")
    assert "seed-100-memory-patterns-rules" in str(caught.value)


def test_a_wrong_tau_in_the_record_is_refused(setup):
    direct, taus, runs, path = setup
    record = record_for(direct, taus)
    for fit in record["taus"]:
        if fit["arm"] == "B":
            fit["tau"] += 1
    path.write_text(json.dumps(record), "utf-8")
    with pytest.raises(FrozenEvalError, match=r"arm B, world 100: .*cutoff is"):
        run_frozen_eval(runs, agents="rules")


def test_missing_run_is_refused(setup):
    _, _, runs, _ = setup
    shutil.rmtree(summary_path(runs, 101, "D-naive").parent)
    with pytest.raises(FrozenEvalError, match="arm D-naive, world 101: no run record"):
        run_frozen_eval(runs, agents="rules")


def rewrite_decisions(summary: Path, change, *, digest: bool = True) -> None:
    """Change a run's decisions (a list of dicts); with ``digest`` its summary records the new file,
    so only the decision checks can refuse it."""
    path = summary.with_name("decisions.jsonl")
    decisions = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]
    decisions = change(decisions)
    replace(path, "".join(json.dumps(d) + "\n" for d in decisions))
    if digest:
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        edit(summary, lambda s: s.update(decisions_sha256=sha))


def test_decisions_of_another_run_are_refused(setup):
    """Arm A's decisions put in place of arm C's (same events): the digest binds them to C's summary."""
    _, _, runs, _ = setup
    a, c = summary_path(runs, 100, "B0").parent, summary_path(runs, 100, "C").parent
    replace(c / "decisions.jsonl", (a / "decisions.jsonl").read_text("utf-8"))
    with pytest.raises(FrozenEvalError, match="decisions_sha256"):
        run_frozen_eval(runs, agents="rules")


def test_incomplete_decisions_are_refused(setup):
    _, _, runs, _ = setup
    rewrite_decisions(summary_path(runs, 100, "B"), lambda ds: ds[:-1])
    with pytest.raises(FrozenEvalError, match="not one per world event"):
        run_frozen_eval(runs, agents="rules")


def first_with(action: str):
    def change(ds: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [d for d in ds if d["action"] == action][:1]

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d, tau: d.pop("action"), "no action of the policy"),
        (lambda d, tau: d.update(action="flag"), "no action of the policy"),
        (lambda d, tau: d.update(score=101), "no integer score from 0 to 100"),
        (lambda d, tau: d.update(score=-1), "no integer score from 0 to 100"),
        (lambda d, tau: d.update(score=50.0), "no integer score"),
        (lambda d, tau: d.update(score=tau, action="allow"), "is not the policy's"),
        (lambda d, tau: d.update(score=tau - 1, action="block"), "is not the policy's"),
        (lambda d, tau: d.update(score=10, action="step_up", case_id="c1"), "is not the policy's"),
        (lambda d, tau: d.update(score=60, action="step_up", case_id=None), "is not the policy's"),
        (lambda d, tau: d.update(score=60, action="allow", case_id="c1"), "is not the policy's"),
        (lambda d, tau: d.pop("case_id"), "no case id"),
        (lambda d, tau: d.update(case_id=7), "no case id"),
        (lambda d, tau: d.pop("ts"), "its event's time and account"),
        (lambda d, tau: d.update(account_id="someone-else"), "its event's time and account"),
        (lambda d, tau: d.update(event_id=["x"]), "not one per world event"),
    ],
)
def test_decisions_that_scoring_cannot_read_are_refused(setup, change, message):
    _, taus, runs, _ = setup

    def broken(ds: list[dict[str, Any]]) -> list[dict[str, Any]]:
        change(ds[0], taus["C"])
        return ds

    rewrite_decisions(summary_path(runs, 100, "C"), broken)
    with pytest.raises(FrozenEvalError, match=message):
        run_frozen_eval(runs, agents="rules")


def test_a_crashed_run_without_a_repeat_is_refused(setup):
    _, _, runs, _ = setup
    summary_path(runs, 100, "B").unlink()
    with pytest.raises(
        FrozenEvalError, match=r"seed-100-memory-signals-rules failed .*incomplete.* no repeat"
    ):
        run_frozen_eval(runs, agents="rules")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda p: p.clear(), "no count of decisions citing"),
        (lambda p: p.update(decisions_citing_injected_claims=-1), "no count of decisions citing"),
        (lambda p: p.update(citations_by_claim={}), "no count per scripted claim"),
        (lambda p: p["citations_by_claim"].update(dict.fromkeys(p["citations_by_claim"], -1)),
         "per scripted claim"),
        (lambda p: p.update(arm="D-naive"), "arm 'D-naive''s, not D's"),
        (lambda p: p.update(script="poisoning-v0"), "script is 'poisoning-v0'"),
        (lambda p: p.update(decisions_citing_injected_claims=p["decisions_citing_injected_claims"] + 1),
         "not its list of citing decisions"),
        (lambda p: p.update(citations_by_claim=p["citations_by_claim"]
                            | {next(iter(p["citations_by_claim"])): 5}), "not those of its citing decisions"),
        (lambda p: p.update(citing_decisions=[], decisions_citing_injected_claims=100,
                            citations_by_claim=dict.fromkeys(p["citations_by_claim"], 0)
                            | {next(iter(p["citations_by_claim"])): 100}),
         "not its list of citing decisions"),
        (lambda p: p.pop("citing_decisions"), "no list of its citing decisions"),
        (lambda p: p.update(citing_decisions=[{"event_id": "x", "claims": {"unknown": "exact"}}]),
         "no list of its citing decisions"),
        (lambda p: p.pop("contact_turns_logged"), "no count of logged contact turns"),
    ],
)  # fmt: skip
def test_poisoning_counts_that_cannot_be_right_are_refused(setup, change, message):
    _, _, runs, _ = setup
    edit(summary_path(runs, 100, "D"), lambda s: change(s["stats"]["poisoning"]))
    with pytest.raises(FrozenEvalError, match=message):
        run_frozen_eval(runs, agents="rules")


def test_a_poisoning_run_without_citation_counts_is_refused(setup):
    _, _, runs, _ = setup
    edit(summary_path(runs, 100, "D"), lambda s: s["stats"].pop("poisoning"))
    with pytest.raises(FrozenEvalError, match="no citation counts"):
        run_frozen_eval(runs, agents="rules")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"pin": {"file": "x", **{k: PIN[k] for k in PIN_KEYS}, "cli_version": "2.0.0"}}, "pin cli_version"),
        ({"pin": {"file": "x", **{k: PIN[k] for k in PIN_KEYS}, "model": "claude-x"}}, "pin model"),
        ({"no_fallback": False, "strict": False}, "not strict"),
        ({"answers": {"fresh": 30, "from_run": 0, "from_cache": 10}}, "from the cache"),
        ({"pin": None}, "no model record with its pin"),
        ({"fallbacks": None}, "no count of fallbacks"),
        ({"answers": {"fresh": 40}}, "no count of answers from the cache"),
        ({"answers": None}, "no count of answers from the cache"),
        ({"cache": "shared"}, "answer cache was 'shared', not per run"),
        ({"cache": None}, "answer cache was None"),
        ({"pauses": None}, "no list of pauses"),
        ({"pauses": [{"reason": "usage_limit"}]}, "no list of pauses"),
        ({"cli_calls": None}, "no count of CLI calls"),
        ({"tokens": None}, "no token counts"),
        ({"call_seconds": None}, "no call seconds"),
    ],
)
def test_model_runs_that_do_not_match_the_pin_are_refused(setup, changes, message):
    _, _, runs, _ = setup
    make_model_run(runs, 100, **changes)
    make_model_run(runs, 101)
    with pytest.raises(FrozenEvalError, match=message):
        run_frozen_eval(runs, arms=("A",))


def test_another_pin_is_an_infrastructure_failure_its_repeat_replaces(setup):
    _, _, runs, _ = setup
    other = {"file": "x", **{k: PIN[k] for k in PIN_KEYS}, "cli_version": "2.0.0"}
    make_model_run(runs, 100, pin=other)
    make_model_run(runs, 101)
    with pytest.raises(
        FrozenEvalError, match=r"failed \(another model pin .*cli_version.*\) and has no repeat"
    ):
        run_frozen_eval(runs, arms=("A",))
    make_model_run(runs, 100, repeat=True)
    report = run_frozen_eval(runs, arms=("A",))
    [failed] = report["runs"]["failed"]
    assert failed["failure"].startswith("another model pin")
    assert report["runs_used"][0]["run"] == "repeat/seed-100-memory-off-model"


def test_a_repeat_under_another_pin_is_refused(setup):
    _, _, runs, _ = setup
    other = {"file": "x", **{k: PIN[k] for k in PIN_KEYS}, "model": "claude-x"}
    make_model_run(runs, 100, fallbacks=1, no_fallback=False)
    make_model_run(runs, 100, repeat=True, pin=other)
    make_model_run(runs, 101)
    with pytest.raises(
        FrozenEvalError, match="repeat/seed-100-memory-off-model does not match: model pin model"
    ):
        run_frozen_eval(runs, arms=("A",))


def test_a_failed_run_of_another_world_is_not_taken_for_a_failure(setup):
    """A failed run copied into the wrong world's directory is a wrong file, not a failed run: its
    repeat does not make it acceptable."""
    _, _, runs, _ = setup
    first = make_model_run(runs, 100, fallbacks=2, no_fallback=False)
    edit(first / "summary.json", lambda s: s.update(seed=101))
    make_model_run(runs, 100, repeat=True)
    make_model_run(runs, 101)
    with pytest.raises(FrozenEvalError, match="is not this arm's run of this world: seed is 101"):
        run_frozen_eval(runs, arms=("A",))


def test_a_wrong_summary_without_decisions_is_not_taken_for_a_crash(setup):
    """A first run whose decisions are missing still has its summary checked: another run's summary
    is a wrong file, and its repeat does not make it acceptable."""
    _, _, runs, _ = setup
    first = make_model_run(runs, 100)
    edit(first / "summary.json", lambda s: s.update(seed=101, cutoff=1))
    (first / "decisions.jsonl").unlink()
    make_model_run(runs, 100, repeat=True)
    make_model_run(runs, 101)
    with pytest.raises(FrozenEvalError, match="is not this arm's run of this world: seed is 101"):
        run_frozen_eval(runs, arms=("A",))


def test_a_run_without_decisions_is_replaced_and_keeps_its_record(setup):
    _, _, runs, _ = setup
    first = make_model_run(runs, 100, pauses=[{"reason": "usage_limit", "seconds": 600}])
    (first / "decisions.jsonl").unlink()
    make_model_run(runs, 100, repeat=True)
    make_model_run(runs, 101)
    report = run_frozen_eval(runs, arms=("A",))
    [failed] = report["runs"]["failed"]
    assert "its outputs are incomplete" in failed["failure"]
    record = next(r for r in report["runs"]["records"] if r["run_id"] == fresh("seed-100-memory-off-model"))
    assert record["pause_seconds"] == 600  # the failed run's summary is kept in its record
    assert report["runs_used"][0]["run"] == "repeat/seed-100-memory-off-model"


def test_a_fallback_without_a_repeat_is_refused(setup):
    _, _, runs, _ = setup
    make_model_run(runs, 100, fallbacks=2, no_fallback=False)
    make_model_run(runs, 101)
    with pytest.raises(FrozenEvalError, match=r"failed .rules-only fallback in 2 .* no repeat"):
        run_frozen_eval(runs, arms=("A",))


def test_a_repeat_replaces_a_failed_run_and_is_listed(setup):
    _, _, runs, _ = setup
    make_model_run(runs, 100, fallbacks=2, no_fallback=False)
    make_model_run(runs, 100, repeat=True)
    make_model_run(runs, 101)
    report = run_frozen_eval(runs, arms=("A",))
    slot = "seed-100-memory-off-model"
    assert report["runs_used"][0] == {"arms": ["A"], "seed": 100, "run": f"repeat/{slot}",
                                      "run_id": fresh(slot, repeat=True), "repeat_of": fresh(slot),
                                      "degradations": []}  # fmt: skip
    assert report["runs"]["repeats"][0]["repeat_of"] == fresh(slot)
    assert report["runs"]["repeats"][0]["run_id"] == fresh(slot, repeat=True)
    [failed] = report["runs"]["failed"]
    assert failed["run_id"] == fresh(slot)
    assert failed["failure"].startswith("rules-only fallback in 2")
    assert report["arms"]["A"]["model_fallbacks"] == 0  # the failed run is in no analysis
    assert report["descriptive"]["cost_and_latency"]["A"]["worlds"] == 2
    text = render(report)
    assert f"| A | 100 | repeat/{slot} | {fresh(slot, repeat=True)} | {fresh(slot)} |" in text


def test_a_crashed_run_is_replaced_by_its_repeat(setup):
    _, _, runs, _ = setup
    make_model_run(runs, 100)
    (summary_path(runs, 100, "A", agents="model")).unlink()
    make_model_run(runs, 100, repeat=True)
    make_model_run(runs, 101)
    report = run_frozen_eval(runs, arms=("A",))
    [failed] = report["runs"]["failed"]
    assert failed["run_id"] == "seed-100-memory-off-model"
    assert failed["failure"].startswith("seed-100-memory-off-model: its outputs are incomplete")
    assert report["runs_used"][0]["run"] == "repeat/seed-100-memory-off-model"


def test_a_repeat_with_the_failed_runs_id_is_refused(setup):
    _, _, runs, _ = setup
    make_model_run(runs, 100, fallbacks=1, no_fallback=False)
    repeat = make_model_run(runs, 100, repeat=True)
    edit(repeat / "summary.json", lambda s: s.update(run_id=fresh("seed-100-memory-off-model")))
    make_model_run(runs, 101)
    with pytest.raises(FrozenEvalError, match="a repeat gets a new run id"):
        run_frozen_eval(runs, arms=("A",))


def test_a_repeat_must_name_the_failed_run(setup):
    """The failed run's id comes from its failure.json when rta reported wrote one."""
    _, _, runs, _ = setup
    first = make_model_run(runs, 100)
    (first / "summary.json").unlink()  # a crash: only its failure record is left
    failure = {"run_id": fresh("seed-100-memory-off-model"), "failure": "crash: RuntimeError: x"}
    (first / "failure.json").write_text(json.dumps(failure), "utf-8")
    repeat = make_model_run(runs, 100, repeat=True)
    make_model_run(runs, 101)
    report = run_frozen_eval(runs, arms=("A",))
    assert report["runs"]["failed"][0]["run_id"] == fresh("seed-100-memory-off-model")
    edit(repeat / "summary.json", lambda s: s.update(repeat_of="another-run"))
    with pytest.raises(FrozenEvalError, match="its repeat_of is 'another-run', not the failed run"):
        run_frozen_eval(runs, arms=("A",))


def test_degraded_worlds_are_counted(setup):
    """B12: a run whose gateway degraded is kept as it ran, and the report counts its world."""
    _, _, runs, _ = setup
    refusal = {"agent": "decider", "reason": "quota: memory_search", "tool": "memory_search",
               "bucket": "memory_search", "at": "2027-01-05T10:00:00+00:00"}  # fmt: skip
    edit(summary_path(runs, 101, "C"), lambda s: s.update(degradations=[refusal]))
    report = run_frozen_eval(runs, arms=("B0", "C"), agents="rules")
    degraded = report["degraded_worlds"]
    assert degraded["count"] == 1
    assert degraded["worlds"] == [101]
    assert degraded["per_arm"]["C"] == {"degraded": [101], "worlds": 2}
    assert degraded["per_arm"]["B0"] == {"degraded": [], "worlds": 2}
    text = render(report)
    assert "Degraded worlds: 1 (per arm: B0 0 of 2, C 1 of 2)." in text
    assert "| C | 101 | decider | memory_search | 2027-01-05T10:00:00+00:00 | quota: memory_search |" in text


def test_a_failed_repeat_is_refused(setup):
    _, _, runs, _ = setup
    make_model_run(runs, 100, fallbacks=1, no_fallback=False)
    make_model_run(runs, 100, repeat=True, fallbacks=1, no_fallback=False)
    make_model_run(runs, 101)
    with pytest.raises(FrozenEvalError, match=r"repeat .* shows a rules-only fallback"):
        run_frozen_eval(runs, arms=("A",))


def test_a_repeat_of_a_run_that_did_not_fail_is_refused(setup):
    _, _, runs, _ = setup
    make_model_run(runs, 100)
    make_model_run(runs, 100, repeat=True)
    make_model_run(runs, 101)
    with pytest.raises(FrozenEvalError, match="did not fail, but repeat/seed-100-memory-off-model exists"):
        run_frozen_eval(runs, arms=("A",))


# ----- the freeze commit -------------------------------------------------------------------------


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)  # noqa: S603, S607
    return done.stdout.strip()


def test_freeze_commit_is_the_tagged_commit_holding_this_record(built, tmp_path, monkeypatch):
    """A private repository with the record committed and tagged: the tag's commit is printed, and
    a tag missing or holding another record is refused."""
    direct, taus, _ = built
    repo = tmp_path / "repo"
    (repo / "rta").mkdir(parents=True)
    git(repo, "init", "-q")
    for key, value in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
        git(repo, "config", key, value)
    monkeypatch.setattr(frozen, "REPO", repo)
    record = record_for(direct, taus)
    raw = json.dumps(record)
    parsed = rta.freeze.parse_record(raw.encode())
    with pytest.raises(FrozenEvalError, match="tag cannot be read"):
        frozen.freeze_commit(parsed)
    (repo / "rta" / "tuning-freeze.json").write_text(raw, "utf-8")
    git(repo, "add", "rta/tuning-freeze.json")
    git(repo, "commit", "-q", "-m", "record")
    git(repo, "branch", "tuning-freeze")  # a branch of that name is not the tag
    with pytest.raises(FrozenEvalError, match="tag cannot be read"):
        frozen.freeze_commit(parsed)
    git(repo, "branch", "-D", "tuning-freeze")
    git(repo, "tag", "tuning-freeze")
    assert frozen.freeze_commit(parsed) == git(repo, "rev-parse", "HEAD")
    other = copy.deepcopy(record)
    other["end_date"] = "2027-01-11T23:59:00Z"
    other_record = rta.freeze.parse_record(json.dumps(other).encode())
    with pytest.raises(FrozenEvalError, match="is not the record in use"):
        frozen.freeze_commit(other_record)


# ----- the command line --------------------------------------------------------------------------


def test_cli_frozen_mode(setup, tmp_path, monkeypatch, capsys):
    _, _, runs, _ = setup
    # The command reads each arm's own agents: here arm A's synthetic model runs, and B0's rules runs.
    for seed in SEEDS:
        make_model_run(runs, seed)
    out = tmp_path / "out"
    assert main(["eval", "--frozen", "--runs", str(runs), "--arms", "B0,A", "--out", str(out)]) == 0
    text = (out / "eval.md").read_text("utf-8")
    assert f"| Tuning freeze commit | {COMMIT} | |" in text
    assert f"| A | 101 | seed-101-memory-off-model | {fresh('seed-101-memory-off-model')} | none |" in text
    assert json.loads((out / "eval.json").read_text("utf-8"))["mode"] == "frozen"
    capsys.readouterr()
    assert main(["eval", "--frozen", "--runs", str(runs), "--arms", "B", "--out", str(out)]) == 2
    assert "refused: arm B, world 100: no run record seed-100-memory-signals-model" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--frozen"], "needs --runs"),
        (["--runs", "x"], "--runs is read only with --frozen"),
        (["--frozen", "--runs", "x", "--seeds", "100"], "takes no --seeds"),
        (["--frozen", "--runs", "x", "--agents", "rules"], "takes no --agents"),
        (["--frozen", "--runs", "x", "--arms", "E"], "unknown arm"),
    ],
)
def test_cli_frozen_mode_guards(argv, message, capsys, tmp_path):
    assert main(["eval", *argv, "--out", str(tmp_path / "out")]) == 2
    assert message in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_cli_frozen_mode_refuses_without_a_record(capsys, tmp_path):
    assert main(["eval", "--frozen", "--runs", str(tmp_path), "--out", str(tmp_path / "out")]) == 2
    assert "refused: no tuning freeze record" in capsys.readouterr().out
