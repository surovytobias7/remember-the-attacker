"""The evaluation harness: Holm, the protocol's wording, the fast per-cutoff counts, the arms and
the CLI's guards."""

from __future__ import annotations

import asyncio
from fractions import Fraction

import pytest

from rta.cli import main
from rta.eval import ARMS, arm_by_name, run_eval
from rta.eval.harness import FAMILY, GRID, WorldRun, check_against_score_run, evaluate
from rta.eval.stats import holm, primary_verdict, secondary_verdict
from rta.world import generate


def test_holm_step_down():
    p = {
        "a": Fraction(1, 100),
        "b": Fraction(4, 100),
        "c": Fraction(3, 100),
        "d": Fraction(5, 1000),
        "e": Fraction(1),
    }
    adjusted = holm(p)
    # Ascending: d 0.005*5, a 0.01*4, c 0.03*3, b 0.04*2, e 1*1 - made non-decreasing.
    assert adjusted == {
        "d": Fraction(25, 1000),
        "a": Fraction(4, 100),
        "c": Fraction(9, 100),
        "b": Fraction(9, 100),  # 0.08 raised to the running maximum 0.09
        "e": Fraction(1),
    }
    assert holm({"x": Fraction(1, 2), "y": Fraction(1, 2)}) == {"x": Fraction(1), "y": Fraction(1)}


@pytest.mark.parametrize(
    ("lift", "p", "guard", "words"),
    [
        (3, Fraction(1, 100), True, "no-difference rejected"),
        (3, Fraction(1, 10), True, "not statistically confirmed"),
        (3, Fraction(1, 100), False, "at the price of more false alarms"),
        (0, Fraction(1), True, "no observed difference"),
        (-3, Fraction(1, 100), True, "fewer caught early; no-difference rejected"),
        (-3, Fraction(1, 10), True, "fewer caught early"),
    ],
)
def test_primary_verdict_follows_the_protocol_table(lift, p, guard, words):
    assert primary_verdict(lift, p, guard).endswith(words)


def test_secondary_verdicts():
    assert secondary_verdict(2, Fraction(1, 100), True).startswith("finding")
    assert secondary_verdict(2, Fraction(6, 100), True) == "positive, not confirmed"
    assert secondary_verdict(-2, Fraction(1, 100), True) == "significant difference in the opposite direction"
    assert secondary_verdict(0, Fraction(1), True) == "no observed difference"
    assert "p = 1" in secondary_verdict(0, Fraction(1), False)


def test_arms_and_rules_shape():
    assert [a.name for a in ARMS] == ["B0", "A", "B", "C", "D", "D-naive"]
    a = arm_by_name("A")
    assert a.agents == "model"
    assert a.memory == "off"
    # In the rules shape, A replays exactly like B0, so one run serves both.
    assert a.with_agents("rules").run_key == arm_by_name("B0").run_key
    assert not arm_by_name("D").available
    assert not arm_by_name("D-naive").available
    with pytest.raises(ValueError, match="unknown arm"):
        arm_by_name("E")


@pytest.fixture(scope="module")
def small_eval(tmp_path_factory):
    out = tmp_path_factory.mktemp("eval")
    return asyncio.run(run_eval(out, arms=("B0", "A", "B", "C", "D"), seeds=(100, 101), agents="rules")), out


def test_eval_report_shape(small_eval):
    report, _ = small_eval
    assert report["seeds"] == [100, 101]
    assert report["unavailable_arms"] == ["D"]
    assert set(report["arms"]) == {"B0", "A", "B", "C"}
    # Rules shape: A equals B0 exactly.
    assert report["arms"]["A"] == report["arms"]["B0"]
    family = {h["name"]: h for h in report["family"]}
    assert list(family) == [name for name, *_ in FAMILY]
    assert family["H5"]["sum_d"] == 0
    assert family["H6"]["runnable"] is False
    assert family["H6"]["p"] == 1.0
    assert family["H6"]["p_holm"] == 1.0
    primary = report["primary"]
    assert primary["runnable"]
    assert primary["campaigns"] == 12
    assert primary["sum_d"] == sum(w["d"] for w in primary["worlds"])
    assert sum(primary["cells"].values()) == 12
    assert {"guard_passes", "benign_fp_rate", "verdict"} <= set(primary)
    sweep = report["descriptive"]["sweep"]["C"]
    assert [row["cutoff"] for row in sweep] == list(GRID)
    assert sweep[-1]["wave2_caught_before"] == 0
    assert sweep[-1]["benign_fp_rate"] == 0.0
    # The sweep at the arm's own cutoff is the arm's own result.
    c = report["arms"]["C"]
    at_tau = sweep[c["cutoff"] - 1]
    assert at_tau["wave2_caught_before"] == c["caught_before_by_wave"]["2"]
    assert at_tau["benign_fp_rate"] == c["benign_fp_rate"]
    # A memory arm never catches fewer wave-2 campaigns here than the same agents without memory.
    assert c["caught_before_by_wave"]["2"] >= report["arms"]["A"]["caught_before_by_wave"]["2"]


def test_fast_counts_agree_with_the_shared_scoring(small_eval):
    _, out = small_eval
    import json

    for run_dir in sorted((out / "worlds").glob("*/seed-100-*")):
        decisions = [
            json.loads(x) for x in (run_dir / "decisions.jsonl").read_text("utf-8").splitlines() if x
        ]
        run = WorldRun(100, generate(100), decisions)
        for cutoff in (1, 30, 50, 60, 72, 80, 95, 101):
            assert check_against_score_run(run, cutoff), (run_dir.name, cutoff)


def test_infeasible_arm_makes_the_primary_unavailable(small_eval):
    _, out = small_eval
    import json

    def runs(tag):
        worlds = []
        for seed in (100, 101):
            path = next((out / "worlds" / tag).glob(f"seed-{seed}-*")) / "decisions.jsonl"
            decisions = [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]
            worlds.append(WorldRun(seed, generate(seed), decisions))
        return worlds

    off, patterns = runs("rules-off"), runs("rules-patterns")
    by_arm = {
        "A": {"cutoff": 72, "tuning_benign_fp_customers": 10, "tuning_benign_cohort": 268, "worlds": off},
        "C": {
            "cutoff": 101,
            "tuning_benign_fp_customers": 0,
            "tuning_benign_cohort": 268,
            "worlds": patterns,
        },
    }
    arms = [arm_by_name("A").with_agents("rules"), arm_by_name("C").with_agents("rules")]
    report = evaluate(by_arm, arms, [], seeds=[100, 101], budget=0.05)
    assert report["primary"]["runnable"] is False
    assert report["primary"]["verdict"].startswith("unavailable")
    assert report["arms"]["C"]["feasible"] is False
    assert all(h["p"] == 1.0 for h in report["family"])


def test_reported_seeds_are_refused(tmp_path):
    with pytest.raises(ValueError, match="tuning freeze"):
        asyncio.run(run_eval(tmp_path, arms=("B0",), seeds=(2,), agents="rules"))


def test_cli_guards(capsys, tmp_path):
    assert main(["eval", "--seeds", "2-3", "--out", str(tmp_path)]) == 2
    assert "development worlds 100-119 only" in capsys.readouterr().out
    assert main(["eval", "--arms", "B0,E", "--out", str(tmp_path)]) == 2
    assert "unknown arm" in capsys.readouterr().out


def test_cli_refuses_live_meko(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("RTA_MEKO_MODE", "replay")
    assert main(["eval", "--seeds", "100", "--out", str(tmp_path)]) == 2
    assert "FakeMeko only" in capsys.readouterr().out


def test_wave_three_is_withheld_before_the_freeze(small_eval):
    report, _ = small_eval
    assert report["waves_shown"] == [1, 2]
    for arm in report["arms"].values():
        assert set(arm["caught_before_by_wave"]) == {"1", "2"}
        assert set(arm["campaigns_by_wave"]) == {"1", "2"}
        assert all(set(w["caught_before_by_wave"]) == {"1", "2"} for w in arm["worlds"])
    for times in report["descriptive"]["time_early"].values():
        assert set(times) == {"1", "2"}
    h2 = next(h for h in report["family"] if h["name"] == "H2")
    assert h2["withheld"] is True
    assert h2["p"] == 1.0
    assert "worlds" not in h2
    assert "sum_d" not in h2
    assert "withheld before the tuning freeze" in h2["verdict"]


def test_wave_three_is_tested_once_shown(small_eval):
    _, out = small_eval
    import json

    def runs(tag):
        worlds = []
        for seed in (100, 101):
            path = next((out / "worlds" / tag).glob(f"seed-{seed}-*")) / "decisions.jsonl"
            decisions = [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]
            worlds.append(WorldRun(seed, generate(seed), decisions))
        return worlds

    run = {"cutoff": 72, "tuning_benign_fp_customers": 10, "tuning_benign_cohort": 268}
    by_arm = {"A": {**run, "worlds": runs("rules-off")}, "C": {**run, "worlds": runs("rules-patterns")}}
    arms = [arm_by_name("A").with_agents("rules"), arm_by_name("C").with_agents("rules")]
    report = evaluate(by_arm, arms, [], seeds=[100, 101], budget=0.05, waves=frozenset({1, 2, 3}))
    h2 = next(h for h in report["family"] if h["name"] == "H2")
    assert h2["runnable"] is True
    assert "withheld" not in h2
    assert h2["campaigns"] == 10
