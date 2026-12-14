"""FakeMeko's agreement with live Meko (rta.eval.agreement, ``rta agreement``): retrieval hit@3 and
decision agreement from two existing runs, with no Meko or model call.

No live run exists, and none is made: two FakeMeko runs of development world 100 stand in for
the FakeMeko and the live run, written by ``run_world`` with the rules agents at two different
cutoffs (as each backend has its own τ). Each test copies them into its own temporary directory
and perturbs the copy (a trace line, a decision, a synthetic ``live.json``). No reported world is
ever built: the guard of tests/reported_guard.py, which conftest installs, stops the generator.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import rta.freeze
from rta.cli import main
from rta.commands.agreement import _taus
from rta.detect.run import run_id_for, run_world
from rta.eval.agreement import PIN_KEYS, AgreementError, compare, decision_agreement, hit_at_3, render
from rta.eval.arms import arm_by_name
from tests.test_freeze import PIN, fake_record

SEED = 100  # a development world
TAU_FAKE, TAU_LIVE = 60, 70  # each run's own cutoff, as each backend has its own τ
ARM = arm_by_name("C").with_agents("rules")  # arm C's memory in the rules shape
RUN_ID = run_id_for(SEED, "patterns", "rules")
LIVE_ID = f"{RUN_ID}-20261214T000000Z-abcdef"  # a live-path run id (the arm's id, a stamp, a suffix)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Arm C's run of world 100 (rules shape, FakeMeko) at both cutoffs."""
    base = tmp_path_factory.mktemp("agreement")
    for name, tau in (("fake", TAU_FAKE), ("live", TAU_LIVE)):
        asyncio.run(run_world(SEED, base / name, memory="patterns", agents="rules", cutoff=tau))
        shutil.rmtree(base / name / RUN_ID / "world")  # the comparison never reads the world files
    return base


@pytest.fixture
def runs(built, tmp_path) -> tuple[Path, Path]:
    """Private copies of the FakeMeko run and its stand-in for the live run."""
    fake, live = tmp_path / "fake", tmp_path / "live"
    shutil.copytree(built / "fake" / RUN_ID, fake)
    shutil.copytree(built / "live" / RUN_ID, live)
    return fake, live


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")


def edit_summary(run: Path, change: Callable[[dict[str, Any]], None]) -> None:
    summary = json.loads((run / "summary.json").read_text("utf-8"))
    change(summary)
    (run / "summary.json").write_text(json.dumps(summary), "utf-8")


def edit_decisions(run: Path, change: Callable[[list[dict[str, Any]]], None]) -> None:
    """Change the decisions and record their new digest, as a run that wrote them would."""
    decisions = read_jsonl(run / "decisions.jsonl")
    change(decisions)
    write_jsonl(run / "decisions.jsonl", decisions)
    digest = hashlib.sha256((run / "decisions.jsonl").read_bytes()).hexdigest()
    edit_summary(run, lambda s: s.update(decisions_sha256=digest))


def edit_trace(run: Path, change: Callable[[list[dict[str, Any]]], None]) -> None:
    traces = read_jsonl(run / "trace.jsonl")
    change(traces)
    write_jsonl(run / "trace.jsonl", traces)


def make_live(run: Path, **fields: Any) -> None:
    """Turn a FakeMeko run into a synthetic completed live-path run: a live run id in its summary
    and trace, and a ``live.json`` as the live path writes it."""
    edit_summary(run, lambda s: s.update(run_id=LIVE_ID))
    edit_trace(run, lambda traces: [t.update(run_id=LIVE_ID) for t in traces])
    record = {"run_id": LIVE_ID, "seed": SEED, "memory": "patterns", "agents": "rules", "backend": "live",
              "status": "completed", "degradations": []}  # fmt: skip
    record.update(fields)
    (run / "live.json").write_text(json.dumps(record), "utf-8")


def accepted(trace: dict[str, Any]) -> list[dict[str, Any]]:
    return [m for m in trace["memories_used"] if m["pack"] == "patterns" and m["verified"]]


def agree(fake: Path, live: Path, **kwargs: Any) -> dict[str, Any]:
    options: dict[str, Any] = {
        "arm": ARM,
        "seed": SEED,
        "tau_fake": TAU_FAKE,
        "tau_live": TAU_LIVE,
        "stand_in": True,
    }
    options.update(kwargs)
    return compare(fake, live, **options)


# --- What it measures --------------------------------------------------------------------------


def test_same_reads_give_full_hit_at_3_and_actions_differ_only_by_tau(runs):
    fake, live = runs
    report = agree(fake, live)
    traces = read_jsonl(live / "trace.jsonl")
    relevant = sum(1 for t in traces if accepted(t))
    assert relevant > 0  # world 100 has updates that accept a confirmed pattern
    r = report["retrieval"]
    assert r["hit_at_3"] == 1.0
    assert r["hits"] == r["live_updates_with_accepted_pattern"] == relevant
    assert r["matched_updates"] == r["live_updates"] == r["fake_updates"] == len(traces)
    assert r["live_only_updates"] == r["fake_only_updates"] == r["misses_without_fake_update"] == 0
    assert r["fake_updates_accepting_a_pattern_live_did_not"] == 0
    # Decision agreement, counted directly: the same scores at two cutoffs.
    a, b = read_jsonl(fake / "decisions.jsonl"), read_jsonl(live / "decisions.jsonl")
    same = sum(1 for x, y in zip(a, b, strict=True) if x["action"] == y["action"])
    d = report["decisions"]
    assert d["events"] == len(a)
    assert d["same"] == same < len(a)
    assert d["agreement"] == same / len(a)
    assert sum(d["pairs"].values()) == len(a)
    assert report["stand_in"] is True
    assert "STAND-IN" in render(report)


def test_a_live_pattern_missing_from_fakes_top_3_is_a_miss(runs):
    fake, live = runs
    relevant = [t["event_id"] for t in read_jsonl(live / "trace.jsonl") if accepted(t)]

    def drop(traces):
        trace = next(t for t in traces if t["event_id"] == relevant[0])
        wanted = {m["pattern_id"] for m in accepted(trace)}
        trace["memories_used"] = [
            {**m, "pattern_id": "pattern-999", "verified": False} if m.get("pattern_id") in wanted else m
            for m in trace["memories_used"]
        ]

    edit_trace(fake, drop)
    r = agree(fake, live)["retrieval"]
    assert r["hits"] == len(relevant) - 1
    assert r["hit_at_3"] == (len(relevant) - 1) / len(relevant)


def test_only_fakes_first_three_pattern_candidates_count(runs):
    fake, live = runs
    first = next(t["event_id"] for t in read_jsonl(live / "trace.jsonl") if accepted(t))

    def push_down(traces):
        trace = next(t for t in traces if t["event_id"] == first)
        empty = {"pack": "patterns", "score": 1.0, "pattern_id": None, "verified": False}
        filler = [{"memory_id": f"x{i}", **empty} for i in range(3)]
        trace["memories_used"] = filler + trace["memories_used"]  # the accepted ones are now 4th or later

    edit_trace(fake, push_down)
    r = agree(fake, live)["retrieval"]
    assert r["hits"] == r["live_updates_with_accepted_pattern"] - 1


def test_every_accepted_pattern_must_be_in_fakes_top_3(runs):
    fake, live = runs
    first = next(t["event_id"] for t in read_jsonl(live / "trace.jsonl") if accepted(t))

    def add_second(traces):  # live accepted one more pattern that FakeMeko did not retrieve
        trace = next(t for t in traces if t["event_id"] == first)
        trace["memories_used"].append(
            {
                "memory_id": "y",
                "pack": "patterns",
                "score": 0.1,
                "pattern_id": "pattern-998",
                "verified": True,
            }
        )

    edit_trace(live, add_second)
    r = agree(fake, live)["retrieval"]
    assert r["hits"] == r["live_updates_with_accepted_pattern"] - 1


# A valid run's trace is one line per case update of its own decisions (see the refusals below),
# and which events are case updates does not depend on memory, so two valid runs of one world have
# the same updates. Unmatched updates are still defined; they are tested on the traces directly.


def test_a_live_update_without_a_fake_update_is_a_miss_and_counted(runs):
    fake, live = runs
    live_traces, fake_traces = read_jsonl(live / "trace.jsonl"), read_jsonl(fake / "trace.jsonl")
    first = next(t["event_id"] for t in live_traces if accepted(t))
    r = hit_at_3([t for t in fake_traces if t["event_id"] != first], live_traces)
    assert r["misses_without_fake_update"] == 1
    assert r["live_only_updates"] == 1
    assert r["fake_only_updates"] == 0
    assert r["hits"] == r["live_updates_with_accepted_pattern"] - 1


def test_fake_only_updates_and_acceptances_are_counted_not_scored(runs):
    fake, live = runs
    live_traces, fake_traces = read_jsonl(live / "trace.jsonl"), read_jsonl(fake / "trace.jsonl")
    plain = next(
        t["event_id"]
        for t in live_traces
        if not accepted(t) and any(m["pack"] == "patterns" for m in t["memories_used"])
    )
    with_pattern = next(t["event_id"] for t in live_traces if accepted(t))
    trace = next(t for t in fake_traces if t["event_id"] == plain)  # FakeMeko accepts what live rejected
    next(m for m in trace["memories_used"] if m["pack"] == "patterns").update(
        pattern_id="pattern-1", verified=True
    )
    r = hit_at_3(fake_traces, [t for t in live_traces if t["event_id"] != with_pattern])
    assert r["fake_only_updates"] == 1
    assert r["live_only_updates"] == 0
    assert r["fake_updates_accepting_a_pattern_live_did_not"] == 2  # the edited one and the fake-only one
    assert r["hit_at_3"] == 1.0  # neither has a relevant item: no live acceptance


def test_hit_at_3_is_undefined_without_a_live_acceptance(runs):
    fake, live = runs
    edit_trace(live, lambda rows: [m.update(verified=False) for t in rows for m in t["memories_used"]])
    report = agree(fake, live)
    assert report["retrieval"]["hit_at_3"] is None
    assert report["retrieval"]["live_updates_with_accepted_pattern"] == 0
    assert "hit@3: undefined" in render(report)


def test_the_pure_functions():
    live = [{"event_id": "e1", "memories_used": [{"pack": "patterns", "pattern_id": "p1", "verified": True}]}]
    signal = {"pack": "signals", "pattern_id": None, "verified": True}
    pattern = {"pack": "patterns", "pattern_id": "p1", "verified": True}
    fake = [{"event_id": "e1", "memories_used": [signal, pattern]}]
    assert hit_at_3(fake, live)["hit_at_3"] == 1.0
    d = decision_agreement(
        [{"event_id": "a", "action": "hold"}, {"event_id": "b", "action": "allow"}],
        [{"event_id": "b", "action": "allow"}, {"event_id": "a", "action": "block"}],
    )
    assert d == {"agreement": 0.5, "same": 1, "events": 2, "pairs": {"allow/allow": 1, "hold/block": 1}}


def test_a_completed_live_run_needs_no_stand_in(runs):
    fake, live = runs
    make_live(live, degradations=[{"bucket": "memory_search"}])
    report = agree(fake, live, stand_in=False)
    assert report["live"]["run_id"] == LIVE_ID
    assert report["live"]["backend"] == "live"
    assert report["live"]["degradations"] == 1
    assert report["retrieval"]["hit_at_3"] == 1.0
    assert "STAND-IN" not in render(report)


# --- Refusals ----------------------------------------------------------------------------------


def _set(key: str, value: Any) -> Callable[[dict[str, Any]], None]:
    return lambda s: s.update({key: value})


SUMMARY_REFUSALS = {
    "run id": ("fake", _set("run_id", "seed-100-memory-signals-rules"), "run_id is"),
    "fake live-style run id": ("fake", _set("run_id", LIVE_ID), "run_id is"),
    "seed": ("live", _set("seed", 101), "seed is 101"),
    "agents": ("live", _set("agents", "model"), "agents is 'model'"),
    "memory": ("fake", _set("memory", "signals"), "memory is 'signals'"),
    "poisoning": ("fake", _set("poisoning", "naive"), "poisoning is 'naive'"),
    "generator version": ("live", _set("generator_version", "old"), "generator_version is 'old'"),
    "no generator version": ("live", lambda s: s.pop("generator_version"), "generator_version is None"),
    "decisions digest": ("fake", _set("decisions_sha256", "0" * 64), "decisions_sha256"),
}


@pytest.mark.parametrize("name", sorted(SUMMARY_REFUSALS))
def test_refuses_runs_that_are_not_the_arms_runs_of_the_world(runs, name):
    side, change, message = SUMMARY_REFUSALS[name]
    fake, live = runs
    edit_summary(fake if side == "fake" else live, change)
    with pytest.raises(AgreementError, match=message):
        agree(fake, live)


@pytest.mark.parametrize(
    ("tau_fake", "tau_live", "side"), [(TAU_LIVE, TAU_LIVE, "FakeMeko"), (TAU_FAKE, TAU_FAKE, "live")]
)
def test_refuses_a_cutoff_that_is_not_the_backends_tau(runs, tau_fake, tau_live, side):
    fake, live = runs
    with pytest.raises(AgreementError, match=f"{side} run .*cutoff is"):
        agree(fake, live, tau_fake=tau_fake, tau_live=tau_live)


def test_refuses_another_world_or_arm(runs):
    fake, live = runs
    with pytest.raises(AgreementError, match="seed is 100, expected 101"):
        agree(fake, live, seed=101)
    with pytest.raises(AgreementError, match="memory is 'patterns', expected 'signals'"):
        agree(fake, live, arm=arm_by_name("B").with_agents("rules"))
    with pytest.raises(AgreementError, match="agents is 'rules', expected 'model'"):
        agree(fake, live, arm=arm_by_name("C"))
    with pytest.raises(AgreementError, match="makes no Meko call"):
        agree(fake, live, arm=arm_by_name("B0"))


def test_refuses_decisions_that_are_not_the_policys_or_not_one_per_event(runs):
    fake, live = runs
    edit_decisions(live, lambda ds: ds[0].update(action="block" if ds[0]["action"] != "block" else "allow"))
    with pytest.raises(AgreementError, match="not the policy's at τ"):
        agree(fake, live)
    edit_decisions(live, lambda ds: ds.pop())
    with pytest.raises(AgreementError, match="not one per world event"):
        agree(fake, live)


def test_refuses_a_trace_of_another_run_or_with_two_lines_of_one_event(runs):
    fake, live = runs
    edit_trace(fake, lambda rows: rows[0].update(run_id="seed-100-memory-patterns-model"))
    with pytest.raises(AgreementError, match="a trace line is not of run"):
        agree(fake, live)
    edit_trace(fake, lambda rows: rows.__setitem__(0, dict(rows[1])))
    with pytest.raises(AgreementError, match="two trace lines are of the same event"):
        agree(fake, live)


@pytest.mark.parametrize("name", ["summary.json", "decisions.jsonl", "trace.jsonl"])
def test_refuses_missing_or_unreadable_outputs(runs, name):
    fake, live = runs
    (live / name).unlink()
    with pytest.raises(AgreementError, match="outputs are incomplete"):
        agree(fake, live)
    (live / name).write_text("{not json", "utf-8")
    with pytest.raises(AgreementError, match="outputs are incomplete"):
        agree(fake, live)


def test_refuses_a_missing_directory_and_the_same_directory_twice(runs, tmp_path):
    fake, _ = runs
    with pytest.raises(AgreementError, match="no such run directory"):
        agree(fake, tmp_path / "nowhere")
    with pytest.raises(AgreementError, match="same directory"):
        agree(fake, fake)


LIVE_REFUSALS = {
    "dry run": ({"backend": "fake-dry-run"}, "not live Meko"),
    "failed": ({"status": "failed"}, "status is 'failed'"),
    "unconfirmed": ({"status": "unconfirmed: see the live-run log"}, "not 'completed'"),
    "other run id": ({"run_id": f"{RUN_ID}-other"}, "live.json has run_id"),
    "other seed": ({"seed": 101}, "live.json has seed"),
    "other memory": ({"memory": "signals"}, "live.json has memory"),
    "other agents": ({"agents": "model"}, "live.json has agents"),
    "backend not a string": ({"backend": []}, "not live Meko"),
    "degradations not a list": ({"degradations": {"bucket": "memory_search"}}, "no list of degradations"),
    "no degradations": ({"degradations": None}, "no list of degradations"),
}


@pytest.mark.parametrize("name", sorted(LIVE_REFUSALS))
def test_refuses_a_live_run_that_is_not_a_completed_live_run(runs, name):
    fields, message = LIVE_REFUSALS[name]
    fake, live = runs
    make_live(live, **fields)
    with pytest.raises(AgreementError, match=message):
        agree(fake, live, stand_in=False)


def test_refuses_a_fakemeko_run_as_live_without_stand_in(runs):
    fake, live = runs
    with pytest.raises(AgreementError, match=r"no live\.json"):
        agree(fake, live, stand_in=False)


def test_refuses_a_live_path_run_as_the_fakemeko_run(runs):
    fake, live = runs
    (fake / "live.json").write_text(json.dumps({"backend": "fake-dry-run"}), "utf-8")
    with pytest.raises(AgreementError, match=r"the FakeMeko run has a live\.json"):
        agree(fake, live)


def test_a_reported_run_of_rta_reported_is_the_fakemeko_run(runs, tmp_path, monkeypatch):
    """After the freeze, rta reported writes the FakeMeko runs of the reported worlds, with run ids
    of their own (W5): such a run is compared as written, and one that failed is refused. World 100
    stands in for a reported world, with a synthetic record at τ(C, fake) = TAU_FAKE."""
    import rta.detect.reported as reported
    import rta.eval.frozen as frozen

    _, live = runs
    record = fake_record()
    for fit in record["taus"]:
        if fit["arm"] == "C" and fit["backend"] == "fake":
            fit["tau"] = TAU_FAKE
    path = tmp_path / "tuning-freeze.json"
    path.write_text(json.dumps(record), "utf-8")
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", path)
    monkeypatch.setattr(reported, "reported_worlds", lambda record: [SEED])
    monkeypatch.setattr(frozen, "freeze_commit", lambda record: "e" * 40)
    out = tmp_path / "reported"
    asyncio.run(reported.run_reported(out, arms=("C",), agents="rules"))
    fake = out / RUN_ID
    assert reported.is_run_id_of(json.loads((fake / "summary.json").read_text("utf-8"))["run_id"], RUN_ID)
    report = agree(fake, live)
    assert report["decisions"]["events"] > 0
    # A stand-in for the live run is a plain FakeMeko run with the arm's exact id, never a reported run.
    copy = tmp_path / "stand-in"
    shutil.copytree(fake, copy)
    with pytest.raises(AgreementError, match=r"live run stand-in: run_id is '[^']*', expected 'seed-100"):
        agree(live, copy)
    (fake / "failure.json").write_text(json.dumps({"run_id": "x", "failure": "crash"}), "utf-8")
    with pytest.raises(AgreementError, match=r"the FakeMeko run failed .*compare its repeat"):
        agree(fake, live)


def _as_model(run: Path, **record: Any) -> None:
    """A synthetic model run: the summary and trace of a model-agent run with a model record as
    ``ModelClient.record`` writes it, under the code's pin unless ``record`` changes it. No model is
    called; the decisions stay the rules agents'."""
    model_id = run_id_for(SEED, "patterns", "model")
    model = {
        "pin": {key: PIN[key] for key in PIN_KEYS}, "cache": "run", "no_fallback": True, "fallbacks": 0,
        "answers": {"from_cache": 0}, "cli_calls": 10, "call_seconds": 1.0, "tokens": {}, "pauses": [],
    }  # fmt: skip
    model.update(record)
    edit_summary(
        run, lambda s: s.update(run_id=model_id, agents="model", stats={**s["stats"], "model": model})
    )
    edit_trace(run, lambda rows: [t.update(run_id=model_id) for t in rows])


def test_model_runs_under_the_codes_pin_are_compared(runs):
    fake, live = runs
    _as_model(fake)
    _as_model(live)
    assert agree(fake, live, arm=arm_by_name("C"))["agents"] == "model"


@pytest.mark.parametrize("key", PIN_KEYS)
def test_refuses_model_runs_under_another_or_incomplete_pin_even_when_both_share_it(runs, key):
    fake, live = runs
    other = {k: PIN[k] for k in PIN_KEYS} | {key: "other"}
    _as_model(fake, pin=other)
    _as_model(live, pin=other)
    with pytest.raises(
        AgreementError, match=f"FakeMeko run .*model pin {key} is 'other'.*live run .*model pin {key}"
    ):
        agree(fake, live, arm=arm_by_name("C"))
    incomplete = {k: PIN[k] for k in PIN_KEYS if k != key}
    _as_model(fake, pin=incomplete)
    _as_model(live, pin=incomplete)
    with pytest.raises(AgreementError, match=f"model pin {key} is None"):
        agree(fake, live, arm=arm_by_name("C"))


MODEL_REFUSALS = {
    "fallback": ({"fallbacks": 2}, "fell back to the rules"),
    "not strict": ({"no_fallback": False}, "not strict"),
    "shared cache": ({"cache": "shared"}, "not per run"),
    "cached answers": ({"answers": {"from_cache": 3}}, "came from the cache"),
    "no fallback count": ({"fallbacks": None}, "no count of fallbacks"),
}


@pytest.mark.parametrize("name", sorted(MODEL_REFUSALS))
def test_refuses_a_model_run_that_failed_or_reused_answers(runs, name):
    change, message = MODEL_REFUSALS[name]
    fake, live = runs
    _as_model(fake)
    _as_model(live, **change)
    with pytest.raises(AgreementError, match=f"live run .*{message}"):
        agree(fake, live, arm=arm_by_name("C"))


def test_refuses_a_model_run_without_a_record_and_a_rules_run_with_one(runs):
    fake, live = runs
    _as_model(fake)
    _as_model(live)
    edit_summary(live, lambda s: s["stats"].pop("model"))
    with pytest.raises(AgreementError, match="no model record"):
        agree(fake, live, arm=arm_by_name("C"))
    # Back to rules runs, but the FakeMeko run keeps its model record.
    edit_summary(fake, lambda s: s.update(run_id=RUN_ID, agents="rules"))
    edit_trace(fake, lambda rows: [t.update(run_id=RUN_ID) for t in rows])
    edit_summary(live, lambda s: s.update(run_id=RUN_ID, agents="rules"))
    edit_trace(live, lambda rows: [t.update(run_id=RUN_ID) for t in rows])
    with pytest.raises(AgreementError, match=r"FakeMeko run .*a rules run has a model record"):
        agree(fake, live)


@pytest.mark.parametrize("seed", [2, 3, 22])
def test_refuses_a_reported_world_before_the_freeze(runs, seed):
    fake, live = runs
    with pytest.raises(ValueError, match="tuning freeze"):
        agree(fake, live, seed=seed)


# --- The command -------------------------------------------------------------------------------


def _cli(fake: Path, live: Path, out: Path, *extra: str) -> int:
    return main(
        [
            "agreement",
            "--fake",
            str(fake),
            "--live",
            str(live),
            "--seed",
            str(SEED),
            "--out",
            str(out),
            *extra,
        ]
    )


def test_command_writes_the_report(runs, tmp_path, capsys):
    fake, live = runs
    out = tmp_path / "out"
    code = _cli(
        fake,
        live,
        out,
        "--agents",
        "rules",
        "--tau-fake",
        str(TAU_FAKE),
        "--tau-live",
        str(TAU_LIVE),
        "--stand-in",
    )
    assert code == 0
    report = json.loads((out / f"agreement-seed-{SEED}-C-rules.json").read_text("utf-8"))
    assert report["retrieval"]["hit_at_3"] == 1.0
    assert "retrieval hit@3: 1.000" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (("--agents", "rules", "--stand-in"), "give --tau-fake and --tau-live"),
        (("--agents", "rules", "--tau-fake", "60", "--tau-live", "70"), "no live.json"),
        (("--agents", "rules", "--tau-fake", "61", "--tau-live", "70", "--stand-in"), "cutoff is 60"),
        (("--arm", "Z", "--tau-fake", "60", "--tau-live", "70"), "unknown arm"),
        (("--frozen", "--tau-fake", "60"), "give no --tau-fake"),
        (("--frozen", "--stand-in"), "no --stand-in or --agents"),
        (("--frozen",), "no tuning freeze record"),
        (("--frozen", "--arm", "B"), "arm C's"),
    ],
)
def test_command_refusals(runs, tmp_path, capsys, monkeypatch, extra, message):
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", tmp_path / "no-record.json")
    fake, live = runs
    assert _cli(fake, live, tmp_path / "out", *extra) == 2
    assert message in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_frozen_reads_both_tau_from_the_record(tmp_path, monkeypatch, capsys, runs):
    path = tmp_path / "tuning-freeze.json"
    path.write_text(json.dumps(fake_record()), "utf-8")
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", path)
    record = rta.freeze.load_record()
    assert record is not None
    # World 3 is in the record's live replication; reading τ builds no world.
    args = argparse.Namespace(frozen=True, tau_fake=None, tau_live=None, stand_in=False, agents=None, seed=3)
    assert _taus(args, "C") == (record.tau("C", "fake"), record.tau("C", "live"))
    assert "not in the freeze record's live replication" in str(
        _taus(argparse.Namespace(**{**vars(args), "seed": 6}), "C")
    )
    assert "arm C's" in str(_taus(args, "B"))  # step 6's report is arm C's only
    fake, live = runs
    assert _cli(fake, live, tmp_path / "out", "--frozen") == 2  # world 100 is not in it
    assert "live replication" in capsys.readouterr().out


def _rename_live(run: Path, run_id: str) -> None:
    edit_summary(run, lambda s: s.update(run_id=run_id))
    edit_trace(run, lambda traces: [t.update(run_id=run_id) for t in traces])
    record = json.loads((run / "live.json").read_text("utf-8"))
    (run / "live.json").write_text(json.dumps({**record, "run_id": run_id}), "utf-8")


@pytest.mark.parametrize(
    "run_id", [RUN_ID, f"{RUN_ID}-other", f"{RUN_ID}-20261214T000000Z-ABCDEF", f"{RUN_ID}-20261214-abcdef"]
)
def test_refuses_a_live_run_without_the_live_paths_run_id(runs, run_id):
    fake, live = runs
    make_live(live)
    _rename_live(live, run_id)
    with pytest.raises(AgreementError, match="plus the live path's stamp and suffix"):
        agree(fake, live, stand_in=False)


def test_a_stand_in_may_have_either_run_id(runs):
    fake, live = runs
    assert agree(fake, live)["live"]["run_id"] == RUN_ID
    make_live(live, backend="fake-dry-run")  # a live-path dry run on FakeMeko
    assert agree(fake, live)["live"]["run_id"] == LIVE_ID
    _rename_live(live, f"{RUN_ID}-other")
    with pytest.raises(AgreementError, match="run_id is"):
        agree(fake, live)


def test_refuses_a_stand_in_that_is_neither_a_fakemeko_run_nor_a_dry_run(runs):
    fake, live = runs
    make_live(live, backend="fake-dry-run")
    (live / "live.json").unlink()  # a stamped live-path run without its live.json
    with pytest.raises(
        AgreementError, match=r"run_id is '[^']*', expected 'seed-100-memory-patterns-rules'(;|$)"
    ):
        agree(fake, live)
    make_live(live, backend="something")
    with pytest.raises(AgreementError, match="must be a live-path dry run"):
        agree(fake, live)
    make_live(live, backend="fake-dry-run")
    _rename_live(live, RUN_ID)  # a dry run always has a stamped run id
    with pytest.raises(AgreementError, match="plus the live path's stamp"):
        agree(fake, live)


def test_refuses_the_poisoning_arms(runs):
    fake, live = runs
    with pytest.raises(AgreementError, match="FakeMeko only"):
        agree(fake, live, arm=arm_by_name("D").with_agents("rules"))


# --- The trace must be the decisions' own, and the guard must explain hold and block -----------


def test_refuses_an_empty_or_truncated_trace(runs):
    fake, live = runs
    edit_trace(live, lambda rows: rows.pop())
    with pytest.raises(AgreementError, match="no trace line in its place"):
        agree(fake, live)
    edit_trace(live, lambda rows: rows.clear())
    with pytest.raises(AgreementError, match=r"live run .*no trace line in its place"):
        agree(fake, live)


def test_refuses_a_trace_line_of_no_case_update(runs):
    fake, live = runs
    decisions = read_jsonl(live / "decisions.jsonl")
    other = next(d for d in decisions if not d["agent_called"])

    def add(rows):  # a line for an event that did not call the agents, at the end
        rows.append({**rows[-1], "event_id": other["event_id"]})

    edit_trace(live, add)
    with pytest.raises(AgreementError, match="not of a case update"):
        agree(fake, live)


def test_refuses_a_trace_line_that_is_not_its_decisions(runs):
    fake, live = runs
    edit_trace(live, lambda rows: rows[0].update(score=rows[0]["score"] + 1))
    with pytest.raises(AgreementError, match="trace line's case, score and action"):
        agree(fake, live)


def test_refuses_a_trace_line_without_its_guard(runs):
    fake, live = runs
    edit_trace(live, lambda rows: rows[0].pop("guard"))
    with pytest.raises(AgreementError, match="no guard"):
        agree(fake, live)


def _swap(action: str) -> str:
    return "hold" if action == "block" else "block"


def test_refuses_hold_and_block_swapped_against_the_guard(runs):
    fake, live = runs
    decisions = read_jsonl(live / "decisions.jsonl")
    updated = next(d["event_id"] for d in decisions if d["agent_called"] and d["score"] >= TAU_LIVE)

    def swap_update(ds):
        d = next(d for d in ds if d["event_id"] == updated)
        d["action"] = _swap(d["action"])

    edit_decisions(live, swap_update)
    # The trace line says the same action, so only the guard can tell.
    edit_trace(
        live, lambda rows: [t.update(action=_swap(t["action"])) for t in rows if t["event_id"] == updated]
    )
    with pytest.raises(AgreementError, match="does not follow its case's guard"):
        agree(fake, live)


def test_refuses_a_standing_decision_against_its_cases_guard_or_score(runs):
    fake, live = runs
    decisions = read_jsonl(live / "decisions.jsonl")
    standing = next(
        d["event_id"] for d in decisions if not d["agent_called"] and d["case_id"] and d["score"] >= TAU_LIVE
    )
    edit_decisions(
        live, lambda ds: [d.update(action=_swap(d["action"])) for d in ds if d["event_id"] == standing]
    )
    with pytest.raises(AgreementError, match="does not follow its case's guard"):
        agree(fake, live)
    edit_decisions(
        live, lambda ds: [d.update(action=_swap(d["action"])) for d in ds if d["event_id"] == standing]
    )
    agree(fake, live)  # restored
    edit_decisions(live, lambda ds: [d.update(score=d["score"] + 1) for d in ds if d["event_id"] == standing])
    with pytest.raises(AgreementError, match="standing score"):
        agree(fake, live)


def test_refuses_a_decision_that_does_not_say_whether_it_called_the_agents(runs):
    fake, live = runs
    edit_decisions(live, lambda ds: ds[0].pop("agent_called"))
    with pytest.raises(AgreementError, match="fields of a decision"):
        agree(fake, live)


def test_refuses_an_accepted_pattern_without_its_id_or_a_candidate_without_a_verdict(runs):
    fake, live = runs
    edit_trace(live, lambda rows: [m.pop("pattern_id") for t in rows for m in accepted(t)])
    with pytest.raises(AgreementError, match="accepted pattern in a trace line has no pattern id"):
        agree(fake, live)
    edit_trace(live, lambda rows: [m.update(verified=None) for t in rows for m in t["memories_used"]])
    with pytest.raises(AgreementError, match="has no verdict"):
        agree(fake, live)


@pytest.mark.parametrize("pattern_id", ["", "pattern-", "p1", 1])
def test_refuses_an_accepted_pattern_id_that_is_not_one(runs, pattern_id):
    fake, live = runs
    for run in (fake, live):
        edit_trace(run, lambda rows: [m.update(pattern_id=pattern_id) for t in rows for m in accepted(t)])
    with pytest.raises(AgreementError, match="has no pattern id"):
        agree(fake, live)


def test_refuses_json_nested_too_deep(runs):
    fake, live = runs
    (live / "summary.json").write_text("[" * 50_000 + "]" * 50_000, "utf-8")
    with pytest.raises(AgreementError, match="outputs are incomplete"):
        agree(fake, live)


@pytest.mark.parametrize("text", ["null", "[]", '"live"'])
def test_refuses_any_live_json_in_the_fakemeko_run_even_null(runs, text):
    fake, live = runs
    (fake / "live.json").write_text(text, "utf-8")
    with pytest.raises(AgreementError, match=r"summary or live\.json is not an object"):
        agree(fake, live)


@pytest.mark.parametrize(
    ("field", "value"),
    [("action", []), ("action", None), ("score", "50"), ("score", True), ("case_id", 5), ("event_id", None)],
)
def test_refuses_a_decision_with_fields_of_the_wrong_type(runs, field, value):
    fake, live = runs
    edit_decisions(live, lambda ds: ds[0].update({field: value}))
    with pytest.raises(AgreementError, match="fields of a decision"):
        agree(fake, live)


@pytest.mark.parametrize("pack", [None, "knowledge", ["patterns"]])
def test_refuses_a_memory_used_without_a_known_datapack(runs, pack):
    fake, live = runs

    def strip(rows):
        for t in rows:
            for m in accepted(t):
                m["pack"] = pack

    edit_trace(live, strip)
    with pytest.raises(AgreementError, match="names no datapack"):
        agree(fake, live)


@pytest.mark.parametrize("backend", sorted(["live", "record"]))
def test_refuses_a_live_meko_run_with_stand_in(runs, backend):
    fake, live = runs
    make_live(live, backend=backend)
    with pytest.raises(AgreementError, match="compare it without stand_in"):
        agree(fake, live, stand_in=True)


def test_refuses_a_case_update_outside_a_case(runs):
    fake, live = runs
    decisions = read_jsonl(live / "decisions.jsonl")
    updated = next(d["event_id"] for d in decisions if d["agent_called"])
    edit_decisions(live, lambda ds: [d.update(case_id=None) for d in ds if d["event_id"] == updated])
    edit_trace(live, lambda rows: [t.update(case_id=None) for t in rows if t["event_id"] == updated])
    with pytest.raises(AgreementError, match="outside a case"):
        agree(fake, live)
