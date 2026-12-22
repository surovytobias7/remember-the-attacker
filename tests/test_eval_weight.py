"""Arm C's flags without the points for memory (rta.eval.weight): when the first flag comes, and the sweep.
Development worlds with the rules agents on FakeMeko, and made-up runs; no reported world is built (the
guard of tests/reported_guard.py is on for every test)."""

from __future__ import annotations

import asyncio

import pytest

from rta.eval import run_eval, weight
from rta.eval.evidence import Evidence
from rta.eval.harness import WorldRun
from rta.eval.report import render
from rta.world import WorldData

SEEDS = (102, 105)


@pytest.fixture(scope="module")
def report():
    return asyncio.run(run_eval(arms=("A", "C"), seeds=SEEDS, agents="rules"))


def test_with_the_rules_agents_arm_c_without_the_points_is_arm_a(report):
    """The rules agents give both arms the same channel risks, and they are asked on the same events here,
    so the rescored arm C must be arm A, which was replayed on its own: at every cutoff, and in its lead."""
    d = report["descriptive"]
    found = d["memory_weight"]
    assert d["memory_evidence"]["asked_only_by_treatment"] == 0
    assert found["cutoff"] == report["arms"]["C"]["cutoff"] == report["arms"]["A"]["cutoff"]
    assert found["sweep_without_points"] == [
        {
            "cutoff": row["cutoff"],
            "wave2_caught_before": row["caught_before_by_wave"]["2"],
            "benign_fp_rate": row["benign_fp_rate"],
        }
        for row in d["sweep"]["A"]
    ]
    assert found["time_early"] == {"recorded": d["time_early"]["C"]["2"],
                                   "without_points": d["time_early"]["A"]["2"]}  # fmt: skip
    assert found["time_early"]["recorded"] != found["time_early"]["without_points"]


def test_the_catches_are_arm_cs_and_the_lost_ones_those_of_the_memory_evidence(report):
    d = report["descriptive"]
    flags = d["memory_weight"]["first_flag"]
    assert sum(flags.values()) == report["arms"]["C"]["caught_before_by_wave"]["2"]
    assert flags["none"] == sum(d["memory_evidence"]["all_caught"]["missed_without_memory"].values()) > 0
    delay = d["memory_weight"]["delay"]
    assert sum(row["count"] for row in delay["by_steps"]) == flags["later"] > 0
    assert sum(d["memory_weight"]["later_by_evidence"].values()) == flags["later"]
    assert (
        d["memory_weight"]["later_identifier_enough"] <= d["memory_weight"]["later_by_evidence"]["indicator"]
    )
    assert d["memory_weight"]["genuine_customers_with_exact_match"] == 0  # by the world's design


def test_the_points_only_ever_raise_a_score(report):
    rows = report["descriptive"]["sweep"]["C"]
    for row, bare in zip(rows, report["descriptive"]["memory_weight"]["sweep_without_points"], strict=True):
        assert row["cutoff"] == bare["cutoff"]
        assert bare["wave2_caught_before"] <= row["caught_before_by_wave"]["2"]
        assert bare["benign_fp_rate"] <= row["benign_fp_rate"]


def test_it_changes_no_other_part_of_the_report(report, monkeypatch):
    monkeypatch.setattr(weight, "describe", lambda by_arm: None)
    without = asyncio.run(run_eval(arms=("A", "C"), seeds=SEEDS, agents="rules"))
    for key in ("arms", "primary", "family"):
        assert without[key] == report[key]
    timed = {"cost_and_latency", "cost_and_latency_per_world", "memory_weight"}
    for key in set(report["descriptive"]) - timed:
        assert without["descriptive"][key] == report["descriptive"][key], key
    assert "without the points for memory (no test)" not in render(without)


def test_the_markdown_report_has_the_section_with_the_version_line(report):
    section = render(report).split("## Arm C's wave-2 flags without the points for memory (no test)")[1]
    section = section.split("\n## ")[0]
    assert section.count("_Generator world-v1.1;") == 1
    caught = [report["arms"][name]["caught_before_by_wave"]["2"] for name in ("C", "A")]
    assert f"| Caught early (of 12) | {caught[0]} | {caught[1]} |" in section


# ----- made-up runs --------------------------------------------------------------------------------


def world_run(campaigns, genuine=((0, None),), withheld=(), kinds=None, identifier=None) -> WorldRun:
    """Campaigns of wave 2 (wave 3 for ``withheld``), each a list of (minute, score, score without the
    points) with the completion event last, and the single events of ``genuine`` customers. An event whose
    last value is None has no evidence: it lies outside a case. The evidence is an exact identifier in a
    campaign and a recalled pattern for a genuine customer, unless ``kinds`` names another. All points are
    the exact identifier's, unless ``identifier`` gives the score with its points alone."""
    events, labels, decisions, made, found = [], [], [], [], {}

    def add(event, account, minute, score, bare, attack):
        ts = f"2027-01-01T{minute // 60:02}:{minute % 60:02}:00Z"
        events.append({"event_id": event, "account_id": account, "ts": ts})
        labels.append({"is_attack": attack})
        decisions.append({"event_id": event, "score": score})
        if bare is not None:
            kind = (kinds or {}).get(event, "indicator" if attack else "behaviour")
            alone = (identifier or {}).get(event, score if kind == "indicator" else bare)
            found[event] = Evidence(kind, False, False, bare, alone)

    for name, rows in campaigns.items():
        ids = [f"{name}-{i}" for i in range(len(rows))]
        for event, row in zip(ids, rows, strict=True):
            add(event, name, *row, True)
        made.append({"campaign_id": name, "wave": 3 if name in withheld else 2, "victim_account_id": name,
                     "event_ids": ids, "completion": {"event_id": ids[-1]}})  # fmt: skip
    for i, (score, bare) in enumerate(genuine):
        add(f"g{i}-0", f"g{i}", 0, score, bare, False)
    accounts = [{"account_id": name} for name in dict.fromkeys(e["account_id"] for e in events)]
    world = WorldData(seed=100, accounts=accounts, campaigns=made, manifest={}, events=events,
                      labels=labels, config=None)  # fmt: skip
    return WorldRun(100, world, decisions, frozenset({1, 2}), found)


def described(*runs, cutoff=89):
    return weight.describe({"C": {"cutoff": cutoff, "worlds": list(runs)}})


CAMPAIGNS = {
    "same": [(0, 97, 95), (10, 97, 97), (20, 99, 99)],
    "later": [(0, 91, 80), (10, 95, 88), (30, 96, 89), (60, 99, 99)],  # two steps, half an hour
    "at-once": [(5, 90, 70), (5, 90, 90), (25, 99, 99)],  # a step later at the same time
    "lost": [(0, 91, 80), (10, 95, 88), (20, 99, 99)],  # without the points only the harm is flagged
    "no-case": [(0, 90, None), (40, 99, None)],  # nothing was added, so the score stays
    "missed": [(0, 50, 40), (10, 88, 80), (20, 99, 99)],  # not one of arm C's catches
    "wave-3": [(0, 91, 10), (50, 99, 99)],
}


def test_the_first_flag_is_the_first_event_before_completion_that_reaches_the_cutoff():
    kinds = {"at-once-0": "behaviour", "later-2": "behaviour"}  # the second is not a first flag
    found = described(world_run(CAMPAIGNS, withheld=("wave-3",), kinds=kinds))
    assert found["first_flag"] == {"same": 2, "later": 2, "none": 1}
    assert found["later_by_evidence"] == {"indicator": 1, "behaviour": 1, "corroboration": 0, "none": 0}
    assert found["later_identifier_enough"] == 1
    assert found["delay"] == {
        "mean_steps": 1.5, "median_steps": 1.5, "mean_minutes": 15.0, "median_minutes": 15.0,
        "by_steps": [{"steps": 1, "count": 1}, {"steps": 2, "count": 1}],
    }  # fmt: skip
    # Over all six campaigns of wave 2; a miss counts as zero.
    # As recorded: same 2 steps and 20 min, later 3 and 60, at-once 2 and 20, lost 2 and 20, no-case 1 and
    # 40. Without the points: same 2 and 20, later 1 and 30, at-once 1 and 20, no-case 1 and 40.
    assert found["time_early"] == {
        "recorded": {"campaigns": 6, "mean_minutes": round(160 / 6, 1), "mean_steps": round(10 / 6, 2)},
        "without_points": {"campaigns": 6, "mean_minutes": round(110 / 6, 1), "mean_steps": round(5 / 6, 2)},
    }


def test_a_flag_that_also_needed_the_points_of_a_recalled_signal_is_not_the_identifiers():
    runs = [
        world_run({"later": CAMPAIGNS["later"]}, identifier={"later-0": 88, "later-1": 95}),
        world_run({"later": CAMPAIGNS["later"]}, identifier={"later-0": 89}),
    ]
    found = described(*runs)
    assert found["later_by_evidence"]["indicator"] == found["first_flag"]["later"] == 2
    assert found["later_identifier_enough"] == 1


def test_the_sweep_rescores_campaigns_and_genuine_customers():
    # Four genuine customers: two in a case with a memory match, one outside a case, one never flagged.
    genuine = [(92, 80), (97, 95), (92, None), (0, None)]
    found = described(world_run(CAMPAIGNS, genuine, withheld=("wave-3",)))
    rows = found["sweep_without_points"]
    assert [row["cutoff"] for row in rows] == list(range(1, 102))
    # At 80 every campaign of wave 2 is caught without the points too, and three of four are flagged.
    assert rows[79] == {"cutoff": 80, "wave2_caught_before": 6, "benign_fp_rate": 0.75}
    assert rows[88] == {"cutoff": 89, "wave2_caught_before": 4, "benign_fp_rate": 0.5}
    assert rows[94] == {"cutoff": 95, "wave2_caught_before": 1, "benign_fp_rate": 0.25}
    assert rows[97] == {"cutoff": 98, "wave2_caught_before": 0, "benign_fp_rate": 0.0}


def test_genuine_customers_with_an_exact_match_are_counted_and_victims_are_not():
    genuine = [(92, 80), (97, 95), (92, None)]
    found = described(
        world_run(CAMPAIGNS, genuine), world_run(CAMPAIGNS, genuine, kinds={"g1-0": "indicator"})
    )
    assert found["genuine_customers_with_exact_match"] == 1


def test_the_recorded_run_is_left_as_it_is():
    run = world_run(CAMPAIGNS, withheld=("wave-3",))
    before = [dict(d) for d in run.decisions], list(run.scores), dict(run.evidence)
    described(run)
    assert (run.decisions, run.scores, run.evidence) == before


def test_without_a_later_flag_there_is_no_delay():
    found = described(world_run({"same": CAMPAIGNS["same"]}), world_run({"no-case": CAMPAIGNS["no-case"]}))
    assert found["first_flag"] == {"same": 2, "later": 0, "none": 0}
    assert found["delay"] is None
    assert found["time_early"]["recorded"] == found["time_early"]["without_points"]


def test_without_the_arm_or_its_traces_there_is_no_description():
    run = world_run(CAMPAIGNS)
    run.evidence = None
    assert described(run) is None
    assert described(world_run(CAMPAIGNS), run) is None
    assert weight.describe({"A": {"cutoff": 88, "worlds": [run]}}) is None
