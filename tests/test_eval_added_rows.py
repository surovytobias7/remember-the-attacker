"""The rows of D and D-naive and the cost per world (rta.eval.added_rows), on development worlds
100-101 with the rules agents on FakeMeko, and on made-up run records. No reported world is built (the
guard of tests/reported_guard.py is on for every test)."""

from __future__ import annotations

import asyncio
import copy
import statistics

import pytest

from rta.detect.run import replay_world
from rta.eval import added_rows, run_eval
from rta.eval import runs as records
from rta.eval.harness import WorldRun
from rta.eval.report import render

SEEDS = (100, 101)
SHOWN = frozenset({1, 2})
ARMS = ("C", "D", "D-naive")
TABLES = ("sweep", "time_early", "fp_per_campaign_caught", "avoidable_transfer_value", "analyst_load",
          "step_ups", "ring_after_confirmation", "per_world")  # fmt: skip


@pytest.fixture(scope="module")
def report():
    return asyncio.run(run_eval(arms=ARMS, seeds=SEEDS, agents="rules"))


def test_with_rules_agents_the_poisoning_arms_have_arm_cs_rows(report):
    """The rules agents read no text and ask no model, so D and D-naive decide these worlds as arm C
    does (docs/evaluation-protocol.md, Changes). Scored like the other arms, they get its rows."""
    found = report["descriptive"]["poisoning_arms"]
    assert set(found) == {"arms", *TABLES}
    for name in ("D", "D-naive"):
        assert found["arms"][name] == report["arms"]["C"]
        for table in TABLES:
            assert found[table][name] == report["descriptive"][table]["C"], table
    assert found["arms"]["D"]["caught_before_by_wave"]["2"] > 0


def test_the_other_tables_and_the_tests_do_not_change(report):
    alone = asyncio.run(run_eval(arms=("C",), seeds=SEEDS, agents="rules"))
    assert set(report["arms"]) == {"C"}
    assert report["arms"] == alone["arms"]
    assert all(set(report["descriptive"][table]) == {"C"} for table in TABLES)
    assert {t: report["descriptive"][t] for t in TABLES} == {t: alone["descriptive"][t] for t in TABLES}
    assert [t["name"] for t in report["family"]] == ["H2", "H3", "H4", "H5", "H6"]
    assert alone["descriptive"]["poisoning_arms"] is None


def test_wave_3_stays_withheld_on_development_worlds(report):
    found = report["descriptive"]["poisoning_arms"]
    for name in ("D", "D-naive"):
        assert set(found["arms"][name]["campaigns_by_wave"]) == {"1", "2"}
        assert set(found["time_early"][name]) == {"1", "2"}
        assert not [metric for metric in found["per_world"][name]["spread"] if "wave3" in metric]
    text = "\n".join(added_rows.render(report, "stamp"))
    assert "Wave 3 is withheld on development worlds." in text
    assert "Wave 3 |" not in text


def test_each_arm_is_scored_from_its_own_run_at_its_own_cutoff():
    world, result = asyncio.run(replay_world(100, memory="off", agents="rules"))
    quiet = [{**d, "score": 0, "action": "allow"} for d in result.decisions]

    def arm(cutoff, decisions):
        run = WorldRun(100, world, decisions, SHOWN)
        return {"cutoff": cutoff, "tuning_benign_fp_customers": 12, "tuning_benign_cohort": 268,
                "model_fallbacks": 0, "worlds": [{"seed": 100, "run": run, "citing": 0}]}  # fmt: skip

    found = added_rows.describe(
        {"D": arm(60, result.decisions), "D-naive": arm(101, result.decisions)}, 0.05, SHOWN
    )
    d, naive = found["arms"]["D"], found["arms"]["D-naive"]
    assert d["caught_before_by_wave"] == found["sweep"]["D"][59]["caught_before_by_wave"]
    assert sum(d["caught_before_by_wave"].values()) > 0
    assert (naive["cutoff"], naive["benign_fp_customers"]) == (101, 0)
    assert set(naive["caught_before_by_wave"].values()) == {0}
    assert found["fp_per_campaign_caught"]["D-naive"] is None
    found = added_rows.describe({"D": arm(60, quiet)}, 0.05, SHOWN)
    assert set(found["arms"]) == {"D"}
    assert set(found["arms"]["D"]["caught_before_by_wave"].values()) == {0}
    assert added_rows.describe({}, 0.05, SHOWN) is None


def test_only_the_naive_arms_turns_take_recall_slots_on_fakemeko():
    """What the report says about the two arms next to C: a raw transcript can be recalled, and D's
    id-only turns are not (docs/poisoning.md, "Limits")."""
    recalled = {}
    for poisoning in ("governed", "naive"):
        _, result = asyncio.run(replay_world(100, memory="patterns", poisoning=poisoning))
        texts = [m["text"] for trace in result.traces for m in trace.get("memories_used", ())]
        assert texts
        recalled[poisoning] = [text for text in texts if text.startswith("{")]  # a logged turn is JSON
    assert recalled["governed"] == []
    assert recalled["naive"]
    assert all('"transcript"' in text for text in recalled["naive"])


def record(
    seed, calls, *, events=1000, arms=("C",), role="evaluation", seconds=100.0, paused=0, agents="model"
):
    model = {"cli_calls": calls, "call_seconds": 2.0 * (calls or 0), "answers": {"from_cache": 0},
             "tokens": {"m": {"inputTokens": 10, "cacheReadInputTokens": 90, "outputTokens": 5}}}  # fmt: skip
    return {"seed": seed, "arms": list(arms), "role": role, "events": events, "agents": agents,
            "model": model if agents == "model" else None, "memory_calls": 7, "seconds": seconds,
            "pause_seconds": paused}  # fmt: skip


def test_cost_per_world_is_each_worlds_own_rate_and_their_spread():
    logged = [
        record(4, 30, events=2000, seconds=500.0, paused=300),
        record(3, 20),
        record(5, 60),
        record(0, 999, role="tuning"),
        record(3, 999, arms=("A",)),
    ]
    found = added_rows.cost_per_world(logged, ("C",))["C"]
    assert [(w["seed"], w["model_calls"], w["seconds"]) for w in found["worlds"]] == [
        (3, 20.0, 100.0),
        (4, 15.0, 100.0),  # per 1,000 of its 2,000 events; the pause is no replay time
        (5, 60.0, 100.0),
    ]
    values = [20.0, 15.0, 60.0]
    assert found["spread"]["model_calls"] == {
        "mean": round(statistics.fmean(values), 4),
        "sd": round(statistics.stdev(values), 4),
        "worlds": 3,
    }
    assert found["spread"]["seconds"] == {"mean": 100.0, "sd": 0.0, "worlds": 3}
    # The pooled row weighs a world by its events: 110 calls in 4,000 events.
    assert records.cost_and_latency(logged, "C")["model_calls"] == 27.5
    one = added_rows.cost_per_world(logged[1:2], ("C",))["C"]
    pooled = records.cost_and_latency(logged[1:2], "C")
    assert {m: s["mean"] for m, s in one["spread"].items()} == {m: pooled[m] for m in added_rows.COSTS}


def test_a_missing_count_is_left_out_of_the_mean():
    found = added_rows.cost_per_world([record(3, None), record(4, 10)], ("C",))["C"]
    assert found["worlds"][0]["model_calls"] is None
    assert found["spread"]["model_calls"] == {"mean": 10.0, "sd": 0.0, "worlds": 1}
    none = added_rows.cost_per_world([record(3, None)], ("C",))["C"]["spread"]["model_calls"]
    assert none is None
    assert added_rows.cost_cell(none, "model_calls") == "n/a"


def test_the_markdown_report_shows_the_rows_with_the_version_line(report):
    text = render(report)
    section = text.split("## Arms D and D-naive: detection and descriptive rows (no test)")[1]
    section = section.split("\n## ")[0]
    assert section.count("_Generator world-v1.1;") == 3  # under each of its tables
    assert "sign-flip" not in section
    c = report["arms"]["C"]
    row = f"| {c['caught_before_by_wave']['1']}/10 | {c['caught_before_by_wave']['2']}/12 |"
    assert f"| D | {c['cutoff']} {row}" in section
    costs = report["descriptive"]["cost_and_latency_per_world"]
    assert list(costs) == list(ARMS)
    assert [w["seed"] for w in costs["D"]["worlds"]] == list(SEEDS)
    assert added_rows.cost_cell(costs["D"]["spread"]["memory_calls"], "memory_calls") in section
    assert "asks the model" not in section  # these are rules agents
    assert "fallbacks)" not in section


def test_the_markdown_report_marks_model_agents_and_fallbacks(report):
    changed = copy.deepcopy(report)
    changed["agents"]["D"] = "model"
    changed["descriptive"]["poisoning_arms"]["arms"]["D"]["model_fallbacks"] = 2
    text = "\n".join(added_rows.render(changed, "stamp"))
    assert "Each run asks the model afresh." in text
    assert "**Model fallbacks in arms D:**" in text
    assert text.count("| D (fallbacks) |") == 2  # detection and descriptive rows
    assert "| D-naive (fallbacks) |" not in text
