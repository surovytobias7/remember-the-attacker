"""The memory evidence of arm C's early catches (rta.eval.evidence): the pilot's split on the runs that
``rta eval`` compares. Development worlds with the rules agents on FakeMeko, and made-up traces; no
reported world is built (the guard of tests/reported_guard.py is on for every test)."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from rta.detect import recall_report
from rta.detect.run import replay_world, run_world
from rta.eval import evidence, run_eval
from rta.eval.report import render
from rta.world import WorldData

SEEDS = (102, 105)  # the pilot has catches by an exact identifier and by a recalled pattern here
CLASSES = evidence.CLASSES


@pytest.fixture(scope="module")
def report():
    return asyncio.run(run_eval(arms=("A", "C"), seeds=SEEDS, agents="rules"))


def test_the_split_is_the_pilots_on_the_pilots_worlds(report):
    pilot = asyncio.run(recall_report.measure(SEEDS, arms=("off", "patterns")))["arms"]["patterns"]
    found = report["descriptive"]["memory_evidence"]
    only = found["only_treatment"]
    assert only["by_evidence"] == pilot["extra_over_off"]["2"]
    assert only["by_evidence"]["indicator"] > 0
    assert only["by_evidence"]["behaviour"] > 0
    assert only["campaigns"] == report["primary"]["cells"]["only_treatment"]
    assert found["all_caught"]["campaigns"] == report["arms"]["C"]["caught_before_by_wave"]["2"]
    assert found["cutoff"] == pilot["cutoff"] == report["arms"]["C"]["cutoff"]
    # The rules agents give both arms the same channel risks, and both arms have one cutoff here: arm C
    # without memory's weight is arm A, so the catches that needed it are exactly the extra ones.
    assert report["arms"]["A"]["cutoff"] == found["cutoff"]
    assert only["missed_without_memory"] == only["by_evidence"]
    assert found["all_caught"]["missed_without_memory"] == only["by_evidence"]
    assert found["asked_only_by_treatment"] == 0


def test_every_group_adds_up(report):
    found = report["descriptive"]["memory_evidence"]
    for group in (found["only_treatment"], found["all_caught"]):
        assert sum(group["by_evidence"].values()) == group["campaigns"]
        assert [w["seed"] for w in group["worlds"]] == list(SEEDS)
        for kind in CLASSES:
            assert sum(w["by_evidence"][kind] for w in group["worlds"]) == group["by_evidence"][kind]
            assert group["missed_without_memory"][kind] <= group["by_evidence"][kind]
        assert group["missed_without_memory"]["none"] == 0
        assert group["indicator_and_pattern"] <= group["indicator_and_recall"]
        assert group["indicator_and_recall"] <= group["by_evidence"]["indicator"]


def test_it_changes_no_other_part_of_the_report(report, monkeypatch):
    monkeypatch.setattr(evidence, "describe", lambda by_arm: None)
    without = asyncio.run(run_eval(arms=("A", "C"), seeds=SEEDS, agents="rules"))
    for key in ("arms", "primary", "family"):
        assert without[key] == report[key]
    timed = {"cost_and_latency", "cost_and_latency_per_world", "memory_evidence"}
    for key in set(report["descriptive"]) - timed:
        assert without["descriptive"][key] == report["descriptive"][key], key
    assert "Memory evidence at arm C's first flag" not in render(without)


def test_the_markdown_report_has_the_split_with_the_version_line(report):
    section = render(report).split("## Memory evidence at arm C's first flag, wave 2 (no test)")[1]
    section = section.split("\n## ")[0]
    assert section.count("_Generator world-v1.1;") == 1
    only = report["descriptive"]["memory_evidence"]["only_treatment"]["by_evidence"]
    assert f"| {evidence.LABELS['behaviour']} | {only['behaviour']} ({only['behaviour']}) |" in section
    assert "asked its agents and arm A did not: 0 (without the events of wave 3" in section


# ----- made-up traces ------------------------------------------------------------------------------


def trace(event, case="case-0001", *, risk=60, how=(), other=False, recalled=False):
    """A case update whose device channel has ``risk``, with memory evidence and the score it gives."""
    made = {
        "event_id": event, "case_id": case, "action": "hold",
        "observations": [{"channel": "device", "risk": risk}],
        "guard": {"pattern_matches": [{"pattern_id": f"pattern-{i}", "how": h, "evidence_ids": [event]}
                                      for i, h in enumerate(how)]},
        "corroboration": {"evidence_ids": [event], "matched_steps": 4} if other else None,
        "memories_used": [{"pack": "patterns", "verified": recalled}, {"pack": "signals", "verified": other}],
    }  # fmt: skip
    made["score"], made["guard"]["allows_block"] = evidence._score(made)
    return made


def decision(made=None, **changes):
    row = {"event_id": "ev-0", "case_id": None, "action": "allow", "score": 10, "agent_called": False}
    if made is not None:
        row |= {key: made[key] for key in ("event_id", "case_id", "action", "score")} | {"agent_called": True}
    return row | changes


def test_the_strongest_evidence_in_the_case_names_the_class():
    made = [
        trace("ev-1", "case-0001"),
        trace("ev-2", "case-0001", other=True),
        trace("ev-3", "case-0001", other=True, how=("behaviour",), recalled=True),
        trace("ev-4", "case-0001", other=True, how=("behaviour", "indicator")),
        trace("ev-5", "case-0002", how=("indicator",)),
    ]
    rows = [decision(t) for t in made]
    rows.insert(4, decision(event_id="ev-4b", case_id="case-0001", score=made[3]["score"]))  # no update
    rows.append(decision(event_id="ev-6"))  # outside a case
    found = evidence.of_run(made, rows)
    kinds = {event: (e.kind, e.recalled, e.pattern) for event, e in found.items()}
    assert kinds == {
        "ev-1": ("none", False, False),
        "ev-2": ("corroboration", True, False),
        "ev-3": ("behaviour", True, True),
        "ev-4": ("indicator", True, True),  # the case keeps what an earlier update verified
        "ev-4b": ("indicator", True, True),  # the case's standing score has its last update's evidence
        "ev-5": ("indicator", False, False),
    }
    assert {e.without_memory for e in found.values()} == {60}  # the risk alone
    # An exact identifier's points alone: none without one, and not those of the shared signal of ev-4's case.
    alone = trace("ev-5", how=("indicator",))["score"]
    assert {event: e.identifier_only for event, e in found.items()} == {
        "ev-1": 60, "ev-2": 60, "ev-3": 60, "ev-4": alone, "ev-4b": alone, "ev-5": alone,
    }  # fmt: skip
    assert 60 < alone < made[3]["score"]
    weights = [t["score"] for t in made[:4]]
    assert 60 == weights[0] < weights[1] < weights[2] < weights[3]  # stronger evidence weighs more


def world_run(seed, campaigns, evidence_of, asked=(), withheld=()):
    """Wave-2 campaigns, each given as the scores of its events before completion; the agents were
    called on the events ``asked``. The campaigns ``withheld`` are of wave 3, which is not shown."""
    wave = {name: 3 if name in withheld else 2 for name in campaigns}
    made, scores = [], {}
    for name, before in campaigns.items():
        ids = [f"{name}-{i}" for i in range(len(before))]
        scores |= dict(zip(ids, before, strict=True))
        made.append({"campaign_id": name, "wave": wave[name], "victim_account_id": name,
                     "event_ids": [*ids, f"{name}-end"],
                     "completion": {"event_id": f"{name}-end"}})  # fmt: skip
    world = WorldData(
        seed=seed, accounts=[{"account_id": name} for name in campaigns], campaigns=made, manifest={},
        events=[{"event_id": e, "account_id": e.split("-")[0]} for e in scores],
        labels=[{"is_attack": True, "wave": wave[e.split("-")[0]]} for e in scores], config=None,
    )  # fmt: skip
    run = SimpleNamespace(
        seed=seed, world=world, waves=frozenset({1, 2}), scores=list(scores.values()), evidence=evidence_of,
        campaign_wave={name: 2 for name in campaigns if name not in withheld},
        campaign_before_max={name: max(s) for name, s in campaigns.items() if name not in withheld},
        _index={event: i for i, event in enumerate(scores)},
        decisions=[decision(event_id=event, agent_called=event in asked) for event in scores],
    )  # fmt: skip
    run.first_flag = lambda campaign, cutoff: next(
        i for i, event in enumerate(campaign["event_ids"]) if scores[event] >= cutoff
    )
    return run


def test_a_catch_is_classed_at_its_first_flag_and_needs_memory_only_if_every_event_does():
    E = evidence.Evidence
    found = {
        "c0-0": E("indicator", True, True, 95, 95),  # flagged by the model's risks alone
        "c1-0": E("none", False, False, 60, 60),
        "c1-1": E("indicator", False, False, 70, 70),
        "c1-2": E("indicator", True, True, 88, 88),
        "c2-0": E("behaviour", True, True, 80, 80),  # needed memory here, but not at the next event
        "c2-1": E("behaviour", True, True, 89, 89),
        "c3-0": E("none", False, False, 90, 90),
        "c4-0": E("behaviour", True, True, 80, 80),  # arm A caught this one too
        "c6-0": E("indicator", True, False, 95, 95),  # a shared signal, no pattern
    }
    caught = {"c0": [97], "c1": [60, 96, 97], "c2": [91, 95], "c3": [90], "c4": [92], "c5": [88], "c6": [96]}
    c = {"cutoff": 89, "worlds": [world_run(100, caught, found, asked=("c0-0", "c1-1", "c1-2"))]}
    without = {"c0": [10], "c1": [87], "c2": [50], "c3": [10], "c4": [88], "c5": [99], "c6": [0]}
    a = {"cutoff": 88, "worlds": [world_run(100, without, None, asked=("c0-0", "c2-0"))]}
    split = evidence.describe({"A": a, "C": c})
    only, every = split["only_treatment"], split["all_caught"]
    assert (only["campaigns"], every["campaigns"]) == (5, 6)
    assert only["by_evidence"] == {"indicator": 3, "behaviour": 1, "corroboration": 0, "none": 1}
    assert only["missed_without_memory"] == {"indicator": 1, "behaviour": 0, "corroboration": 0, "none": 0}
    assert every["missed_without_memory"]["behaviour"] == 1
    assert only["indicator_and_recall"] == 2  # c1's recalled memory was verified after its first flag
    assert only["indicator_and_pattern"] == 1
    assert every["by_evidence"]["behaviour"] == 2
    assert only["worlds"] == [{"seed": 100, "by_evidence": only["by_evidence"]}]
    assert split["asked_only_by_treatment"] == 2  # c1's two; c2's was asked by arm A only


def test_nothing_of_a_withheld_wave_is_counted():
    found = {"c0-0": evidence.Evidence("indicator", False, False, 95, 95)}
    scores = {"c0": [95], "c1": [95, 96]}
    c = world_run(100, scores, found, asked=("c0-0", "c1-0", "c1-1"), withheld=("c1",))
    a = world_run(100, {"c0": [0], "c1": [0, 0]}, None, withheld=("c1",))
    split = evidence.describe({"A": {"cutoff": 88, "worlds": [a]}, "C": {"cutoff": 89, "worlds": [c]}})
    assert split["asked_only_by_treatment"] == 1
    assert split["all_caught"]["campaigns"] == 1


def test_without_an_arm_or_without_traces_there_is_no_split():
    c = {"cutoff": 89, "worlds": [world_run(100, {"c0": [95]}, {})]}
    assert evidence.describe({"C": c}) is None
    untraced = {"cutoff": 89, "worlds": [world_run(100, {"c0": [95]}, None)]}
    assert evidence.describe({"A": untraced, "C": untraced}) is None


# ----- a saved run's traces ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    """Arm C's run of world 102 in the rules shape, written as a saved run: its directory, decisions
    and run id."""
    runs = tmp_path_factory.mktemp("runs")
    asyncio.run(run_world(102, runs, memory="patterns", agents="rules", cutoff=72))
    (directory,) = runs.iterdir()
    lines = (directory / "decisions.jsonl").read_text("utf-8").splitlines()
    run_id = json.loads((directory / "summary.json").read_text("utf-8"))["run_id"]
    return directory, [json.loads(line) for line in lines], run_id


def test_a_saved_run_gives_the_replays_evidence(saved):
    directory, decisions, run_id = saved
    _, result = asyncio.run(replay_world(102, memory="patterns", agents="rules", cutoff=72))
    found = evidence.read(directory, decisions, run_id, lambda traces: evidence.of_run(traces, decisions))
    assert found == evidence.of_run(result.traces, result.decisions)


def test_a_run_without_traces_has_no_evidence(tmp_path):
    assert evidence.read(tmp_path, [], "a-run", len) is None


def test_a_trace_file_that_cannot_be_read_is_refused(saved, tmp_path):
    directory, decisions, run_id = saved
    path = tmp_path / "trace.jsonl"
    path.write_bytes(b"\xff" + (directory / "trace.jsonl").read_bytes())
    with pytest.raises(evidence.TraceError, match="cannot be read"):
        evidence.read(tmp_path, decisions, run_id, lambda traces: evidence.of_run(traces, decisions))
    path.unlink()
    path.mkdir()  # an OSError: its class differs by platform
    with pytest.raises(evidence.TraceError, match="cannot be read"):
        evidence.read(tmp_path, decisions, run_id, lambda traces: evidence.of_run(traces, decisions))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda rows: rows.pop(), "one per decision"),
        (lambda rows: rows.reverse(), "one per decision"),
        (lambda rows: rows[0].update(score=rows[0]["score"] + 1), "is not its decision's"),
        (lambda rows: rows[0].update(case_id="case-9999"), "is not its decision's"),
        (lambda rows: rows[0].update(run_id="another-run"), "is of run 'another-run'"),
        (lambda rows: rows[0].pop("run_id"), "cannot be read"),
        (lambda rows: rows[-1]["observations"].clear(), "does not give its score"),
        (lambda rows: rows[0].pop("memories_used"), "cannot be read"),
    ],
)
def test_traces_that_are_not_the_runs_are_refused(saved, tmp_path, change, message):
    directory, decisions, run_id = saved
    rows = [json.loads(line) for line in (directory / "trace.jsonl").read_text("utf-8").splitlines()]
    change(rows)
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    with pytest.raises(evidence.TraceError, match=message):
        evidence.read(tmp_path, decisions, run_id, lambda traces: evidence.of_run(traces, decisions))
