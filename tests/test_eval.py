"""The evaluation harness: Holm, the protocol's wording, the fast per-cutoff counts, the arms and
the CLI's guards."""

from __future__ import annotations

import asyncio
from fractions import Fraction

import pytest

from rta.cli import main
from rta.eval import ARMS, arm_by_name, run_eval
from rta.eval.harness import FAMILY, GRID, WorldRun, check_against_score_run, evaluate
from rta.eval.stats import holm, primary_verdict, secondary_verdict, sign_flip_p
from rta.world import generate

SHOWN = frozenset({1, 2})
ALL_WAVES = frozenset({1, 2, 3})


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
def small_eval():
    keep: dict = {}
    report = asyncio.run(
        run_eval(arms=("B0", "A", "B", "C", "D", "D-naive"), seeds=(100, 101), agents="rules", keep=keep)
    )
    return report, keep


def test_eval_report_shape(small_eval):
    report, _ = small_eval
    assert report["seeds"] == [100, 101]
    # D and D-naive enter no test but H6: a fitted tau, but no row in the arms table.
    assert set(report["arms"]) == {"B0", "A", "B", "C"}
    assert report["arms_requested"] == ["B0", "A", "B", "C", "D", "D-naive"]
    # Rules shape: A equals B0 exactly.
    assert report["arms"]["A"] == report["arms"]["B0"]
    family = {h["name"]: h for h in report["family"]}
    assert list(family) == [name for name, *_ in FAMILY]
    assert family["H5"]["sum_d"] == 0
    h6 = family["H6"]
    assert h6["runnable"] is True
    assert [w["seed"] for w in h6["worlds"]] == [100, 101]
    assert all(w["d"] == w["D-naive"] - w["D"] for w in h6["worlds"])
    assert h6["sum_d"] == sum(w["d"] for w in h6["worlds"])
    assert sum(h6["citations_by_claim"]["D-naive"].values()) == sum(w["D-naive"] for w in h6["worlds"])
    assert h6["p"] == float(sign_flip_p([w["d"] for w in h6["worlds"]]))
    primary = report["primary"]
    assert primary["runnable"]
    assert primary["campaigns"] == 12
    assert primary["sum_d"] == sum(w["d"] for w in primary["worlds"])
    assert sum(primary["cells"].values()) == 12
    assert {"guard_passes", "benign_fp_rate", "verdict"} <= set(primary)
    sweep = report["descriptive"]["sweep"]["C"]
    assert [row["cutoff"] for row in sweep] == list(GRID)
    assert sweep[-1]["caught_before_by_wave"]["2"] == 0
    assert sweep[-1]["benign_fp_rate"] == 0.0
    # The sweep at the arm's own cutoff is the arm's own result.
    c = report["arms"]["C"]
    at_tau = sweep[c["cutoff"] - 1]
    assert at_tau["caught_before_by_wave"]["2"] == c["caught_before_by_wave"]["2"]
    assert at_tau["benign_fp_rate"] == c["benign_fp_rate"]
    # A memory arm never catches fewer wave-2 campaigns here than the same agents without memory.
    assert c["caught_before_by_wave"]["2"] >= report["arms"]["A"]["caught_before_by_wave"]["2"]


def test_fast_counts_agree_with_the_shared_scoring(small_eval):
    _, keep = small_eval
    for name in ("A", "C"):
        for run in keep[name]:
            assert run.waves == SHOWN
            for cutoff in (1, 30, 50, 60, 72, 80, 95, 101):
                assert check_against_score_run(run, cutoff), (name, run.seed, cutoff)


def test_infeasible_arm_makes_the_primary_unavailable(small_eval):
    _, keep = small_eval
    off, patterns = keep["A"], keep["C"]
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
    report = evaluate(by_arm, arms, seeds=[100, 101], budget=0.05)
    assert report["primary"]["runnable"] is False
    assert report["primary"]["verdict"].startswith("unavailable")
    assert report["arms"]["C"]["feasible"] is False
    assert all(h["p"] == 1.0 for h in report["family"])


def test_reported_seeds_are_refused(tmp_path):
    with pytest.raises(ValueError, match="tuning freeze"):
        asyncio.run(run_eval(arms=("B0",), seeds=(2,), agents="rules"))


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


def test_wave_three_is_tested_once_shown():
    # Synthetic scores, never an arm's replay: before the freeze no wave-3 outcome of a real run
    # is computed, also not by the tests.
    import random

    def runs(salt):
        worlds = []
        for seed in (100, 101):
            world = generate(seed)
            rng = random.Random(seed * 10 + salt)
            decisions = [{"event_id": e["event_id"], "score": rng.randrange(101), "action": "allow",
                          "account_id": e["account_id"]} for e in world.events]  # fmt: skip
            worlds.append(WorldRun(seed, world, decisions, ALL_WAVES))
        return worlds

    run = {"cutoff": 72, "tuning_benign_fp_customers": 10, "tuning_benign_cohort": 268}
    by_arm = {"A": {**run, "worlds": runs(1)}, "C": {**run, "worlds": runs(2)}}
    arms = [arm_by_name("A").with_agents("rules"), arm_by_name("C").with_agents("rules")]
    report = evaluate(by_arm, arms, seeds=[100, 101], budget=0.05, waves=ALL_WAVES)
    h2 = next(h for h in report["family"] if h["name"] == "H2")
    assert h2["runnable"] is True
    assert "withheld" not in h2
    assert h2["campaigns"] == sum(1 for s in (100, 101) for c in generate(s).campaigns if c["wave"] == 3)


def test_repeated_worlds_are_refused(tmp_path):
    # Worlds are the independent units: six copies of one world must not look like six worlds.
    with pytest.raises(ValueError, match="only once"):
        asyncio.run(run_eval(arms=("B0", "C"), seeds=(103,) * 6, agents="rules"))


def test_a_killed_evaluation_leaves_nothing_behind(tmp_path, monkeypatch):
    # A replay runs in memory: stopping the evaluation halfway leaves no file anywhere.
    import tempfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.chdir(tmp_path)
    calls = 0

    def dies(system, prompt, schema):
        nonlocal calls
        calls += 1
        if calls > 3:
            raise KeyboardInterrupt
        return {"error": "transport"}

    with pytest.raises(KeyboardInterrupt):
        asyncio.run(run_eval(arms=("B0", "A"), seeds=(100,), agents=None, runner=dies))
    assert calls > 3
    assert sorted(p.name for p in tmp_path.rglob("*")) == ["scratch"]


def test_model_fallbacks_make_an_arm_ineligible():
    def failing(system, prompt, schema):
        return {"error": "transport"}

    report = asyncio.run(run_eval(arms=("B0", "A"), seeds=(100,), agents=None, runner=failing))
    assert report["agents"] == {"B0": "rules", "A": "model"}
    assert report["arms"]["A"]["model_fallbacks"] > 0
    assert report["arms"]["B0"]["model_fallbacks"] == 0
    h5 = next(h for h in report["family"] if h["name"] == "H5")
    assert h5["runnable"] is False
    assert h5["p"] == 1.0
    assert "fall back" in h5["reason"]


def test_analyst_load_leaves_out_withheld_cases():
    # Synthetic cases on a whole world: one per campaign (its events), plus benign ones.
    from rta.eval.harness import _analyst_load

    world = generate(100)
    case_of = {}
    for campaign in world.campaigns:
        for event_id in campaign["event_ids"]:
            case_of[event_id] = campaign["campaign_id"]
    benign = [e for e, label in zip(world.events, world.labels, strict=True) if not label["is_attack"]]
    for i, e in enumerate(benign[::50]):
        case_of[e["event_id"]] = f"benign-{i}"
    decisions = [{"event_id": e["event_id"], "ts": e["ts"], "score": 0, "action": "allow",
                  "account_id": e["account_id"], "case_id": case_of.get(e["event_id"])}
                 for e in world.events]  # fmt: skip
    run = WorldRun(100, world, decisions, SHOWN)
    withheld = sum(1 for c in world.campaigns if c["wave"] == 3)
    assert withheld
    load = _analyst_load([run], SHOWN)
    assert load["cases"] == len(set(case_of.values())) - withheld
    assert _analyst_load([run], ALL_WAVES)["cases"] == len(set(case_of.values()))


def test_per_world_spread(small_eval):
    report, _ = small_eval
    per_world = report["descriptive"]["per_world"]["C"]
    assert [w["seed"] for w in per_world["worlds"]] == [100, 101]
    caught = [w["wave2_caught_before"] for w in per_world["worlds"]]
    spread = per_world["spread"]["wave2_caught_before"]
    assert spread["mean"] == sum(caught) / 2
    assert spread["worlds"] == 2
    assert not any(k.startswith("wave3") for k in per_world["worlds"][0])


def test_fast_counts_agree_on_random_scores_at_every_cutoff():
    import random

    for seed in (100, 101):
        world = generate(seed)
        rng = random.Random(seed)
        decisions = [{"event_id": e["event_id"], "score": rng.choice((0, 1, 50, 99, 100, rng.randrange(101))),
                      "action": "allow", "account_id": e["account_id"]} for e in world.events]  # fmt: skip
        run = WorldRun(seed, world, decisions, ALL_WAVES)
        for cutoff in GRID:
            assert check_against_score_run(run, cutoff), (seed, cutoff)


def test_campaign_completed_on_its_first_event_is_never_caught_before():
    import copy

    world = copy.deepcopy(generate(100))
    campaign = world.campaigns[0]
    campaign["completion"] = {**campaign["completion"], "event_id": campaign["event_ids"][0]}
    decisions = [{"event_id": e["event_id"], "score": 100, "action": "block", "account_id": e["account_id"]}
                 for e in world.events]  # fmt: skip
    run = WorldRun(100, world, decisions, ALL_WAVES)
    assert run.campaign_before_max[campaign["campaign_id"]] == 0
    for cutoff in (1, 50, 100, 101):
        assert check_against_score_run(run, cutoff)


def test_cli_survives_a_console_that_cannot_encode(tmp_path):
    import os
    import subprocess
    import sys

    env = {**os.environ, "PYTHONIOENCODING": "cp1250:strict", "RTA_ENV_FILE": str(tmp_path / "none.env")}
    done = subprocess.run(  # noqa: S603 - fixed arguments
        [sys.executable, "-m", "rta", "eval", "--arms", "B0,✓", "--out", str(tmp_path)],
        env=env, capture_output=True, check=False, cwd=tmp_path,
    )  # fmt: skip
    assert done.returncode == 2, done.stderr.decode("utf-8", "replace")
    assert b"unknown arm" in done.stdout


def test_withheld_campaigns_are_never_scored():
    world = generate(100)
    decisions = [{"event_id": e["event_id"], "score": 100, "action": "block", "account_id": e["account_id"]}
                 for e in world.events]  # fmt: skip
    run = WorldRun(100, world, decisions, SHOWN)
    wave3 = {c["campaign_id"] for c in world.campaigns if c["wave"] == 3}
    assert wave3
    assert not wave3 & set(run.campaign_before_max)
    assert not wave3 & set(run.campaign_wave)
    assert run.campaigns(3) == 0


def test_kept_runs_hold_nothing_of_a_withheld_wave(small_eval):
    _, keep = small_eval
    for runs in keep.values():
        for run in runs:
            assert {c["wave"] for c in run.world.campaigns} == {1, 2}
            assert not any(label["is_attack"] and label["wave"] == 3 for label in run.world.labels)
            ids = {e["event_id"] for e in run.world.events}
            assert {d["event_id"] for d in run.decisions} == ids


def test_shown_world_drops_withheld_campaigns_and_keeps_the_cohort():
    from rta.eval.harness import shown_world
    from rta.world.oracle import evaluate as oracle_evaluate

    world = generate(100)
    shown = shown_world(world, SHOWN)
    assert {c["wave"] for c in shown.campaigns} == {1, 2}
    assert len(shown.events) == len(shown.labels)
    # Nothing flagged: no outcome is computed that matters, and both cohorts are the same.
    none = oracle_evaluate(world, [False] * len(world.events))
    assert oracle_evaluate(shown, [False] * len(shown.events)).cohort == none.cohort


def test_fit_cutoff_agrees_with_the_pooled_fit_on_synthetic_scores():
    # Synthetic scores on worlds without campaigns: the shared fit would score every campaign.
    import random

    from rta.detect.score import pooled_cutoff
    from rta.eval.harness import fit_cutoff, shown_world

    for salt in range(5):
        pairs, runs = [], []
        for seed in (100, 101):
            world = generate(seed)
            rng = random.Random(seed + 1000 * salt)
            scores = (0, 30, 60, 75, 90, rng.randrange(101))
            decisions = [{"event_id": e["event_id"], "score": rng.choice(scores), "action": "allow",
                          "account_id": e["account_id"]} for e in world.events]  # fmt: skip
            pairs.append((shown_world(world, frozenset()), decisions))  # no campaign is scored
            runs.append(WorldRun(seed, world, decisions, frozenset()))
        assert fit_cutoff(runs, 0.05)["cutoff"] == pooled_cutoff(pairs, 0.05)["cutoff"]


def test_replays_leave_nothing_behind(tmp_path, monkeypatch, capsys):
    import tempfile

    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "out"
    assert main(["eval", "--arms", "B0,C", "--seeds", "119,100,103", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "Worlds 119, 100, 103 (3)" in printed
    # Only the filtered report persists: no replay, label, campaign or unfiltered count anywhere.
    assert sorted(str(p.relative_to(tmp_path)).replace("\\", "/") for p in tmp_path.rglob("*")) == [
        "out",
        "out/eval.json",
        "out/eval.md",
        "scratch",
    ]


def test_cli_refuses_repeated_seeds_and_descending_ranges(capsys, tmp_path):
    with pytest.raises(SystemExit):
        main(["eval", "--seeds", "100,100", "--out", str(tmp_path)])
    assert "only once" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["eval", "--seeds", "100-102,101", "--out", str(tmp_path)])
    with pytest.raises(SystemExit):
        main(["eval", "--seeds", "102-100,105", "--out", str(tmp_path)])
    assert "must go up" in capsys.readouterr().err


def test_report_flags_model_fallbacks():
    from rta.eval.report import render

    def failing(system, prompt, schema):
        return {"error": "transport"}

    report = asyncio.run(run_eval(arms=("B0", "A"), seeds=(100,), agents=None, runner=failing))
    text = render(report)
    assert "Model fallbacks in arms A" in text
    assert "| A (fallbacks) |" in text
    assert "| B0 |" in text


def test_per_world_time_early_for_every_shown_wave(small_eval):
    report, _ = small_eval
    row = report["descriptive"]["per_world"]["C"]["worlds"][0]
    for v in (1, 2):
        assert f"wave{v}_minutes_early" in row
        assert f"wave{v}_steps_early" in row
    assert "wave1_minutes_early" in report["descriptive"]["per_world"]["C"]["spread"]


def test_report_names_the_exact_worlds():
    from rta.eval.report import _worlds

    assert _worlds(list(range(100, 120))) == "Worlds 100-119 (20)"
    assert _worlds([119, 100, 103]) == "Worlds 119, 100, 103 (3)"
    assert _worlds([100, 102]) == "Worlds 100, 102 (2)"
    assert _worlds([105]) == "World 105 (1)"


def test_a_failed_publication_keeps_the_previous_report(tmp_path, monkeypatch):
    import os

    from rta.commands import eval as command

    command._publish(tmp_path, {"eval.json": "old json", "eval.md": "old md"})
    real = os.replace

    def locked(src, dst):
        if str(dst).endswith(".eval.md.old"):  # eval.md is open elsewhere and cannot be moved
            raise PermissionError("locked")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(PermissionError):
        command._publish(tmp_path, {"eval.json": "new json", "eval.md": "new md"})
    monkeypatch.setattr(os, "replace", real)
    assert (tmp_path / "eval.json").read_text("utf-8") == "old json"
    assert (tmp_path / "eval.md").read_text("utf-8") == "old md"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["eval.json", "eval.md"]
    command._publish(tmp_path, {"eval.json": "new json", "eval.md": "new md"})
    assert (tmp_path / "eval.md").read_text("utf-8") == "new md"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["eval.json", "eval.md"]


# ----- result header, descriptive rows, run records and H6 (tuning freeze R1-R3, R5, H3) ---------


def test_header_prints_not_frozen_until_the_freeze_record_gives_values(small_eval):
    from rta.eval.report import render
    from rta.world.generator import GENERATOR_VERSION

    report, _ = small_eval
    header = report["header"]
    assert header["generator_version"] == GENERATOR_VERSION
    for field in ("tuning_freeze_commit", "model", "cli_version", "n_live"):
        assert header[field] is None
    assert header["tau"] == dict.fromkeys(["B0", "A", "B", "C", "D", "D-naive"])
    fitted = header["this_run"]["tau"]
    assert {name: fitted[name] for name in report["arms"]} == {
        n: report["arms"][n]["cutoff"] for n in report["arms"]
    }
    assert set(fitted) == {"B0", "A", "B", "C", "D", "D-naive"}  # the poisoning arms are fitted too
    assert header["this_run"]["model"] is None  # rules shape: no model called
    text = render(report)
    assert "| Tuning freeze commit | not frozen | |" in text
    assert "| N_live | not frozen |" in text
    assert "not fitted" not in text
    # The header goes with every result table.
    stamp = f"_Generator {GENERATOR_VERSION}; freeze commit not frozen;"
    # Arms, primary, family, H6, the actions on its targeted events, the four descriptive tables, arm C
    # at arm A's cutoff, the two tables of D and D-naive, cost and latency per world, the memory
    # evidence of arm C's catches, arm C's memory searches, and its flags without the points for memory.
    assert text.count(stamp) == 16
    for table in ("| Claim | Targeted events |", "| Arm | FP per campaign caught", "| Arm | Step-ups per 100",
                  "| Arm | Model calls | Input tokens (of", "Per-world spread", "| Arm | tau | Wave 1 |",
                  "| Arm | Time early, wave 1", "per world (mean +/- sd"):  # fmt: skip
        after = text[text.index(table) :]
        end = after.index("\n\n", after.index("|---|"))
        assert after[end + 2 :].startswith(stamp), table
    assert text.index(stamp) > text.index("## Arms")


def test_frozen_header_values_are_printed_and_unknown_ones_refused():
    from rta.eval.runs import header

    frozen = {"tuning_freeze_commit": "abc1234", "model": "claude-opus-5-5", "cli_version": "2.1.346",
              "n_live": 3, "tau": {"C": 70}}  # fmt: skip
    h = header(frozen, arms=["A", "C"], fitted_tau={"A": 72, "C": 72}, records=[])
    assert (h["tuning_freeze_commit"], h["n_live"], h["tau"]) == ("abc1234", 3, {"A": None, "C": 70})
    with pytest.raises(ValueError, match="unknown header fields: commit"):
        header({"commit": "x"}, arms=[], fitted_tau={}, records=[])
    refused = (
        ({"tau": 72}, "map arm names"),
        ({"tau": {"E": 72}}, "unknown arms in the frozen tau: E"),
        ({"tau": {"C": "72"}}, "integer cutoff"),
        ({"commit": "x"}, "unknown header fields"),
    )
    for bad, message in refused:
        with pytest.raises(ValueError, match=message):
            asyncio.run(run_eval(arms=("B0",), seeds=(100,), agents="rules", frozen=bad))


def test_frozen_values_that_differ_from_the_run_are_flagged():
    from rta.eval.report import render

    frozen = {"tau": {"B0": 60}, "model": "claude-opus-5-5"}
    report = asyncio.run(run_eval(arms=("B0",), seeds=(100,), agents="rules", frozen=frozen))
    text = render(report)
    assert "**Frozen values differ from this run's" in text
    assert f"tau of B0: frozen 60, fitted {report['arms']['B0']['cutoff']}" in text
    assert "model:" not in text.split("**Frozen values differ")[1].split("\n")[0]  # no model was called
    same = {"tau": {"B0": report["arms"]["B0"]["cutoff"]}}
    assert "Frozen values differ" not in render(
        asyncio.run(run_eval(arms=("B0",), seeds=(100,), agents="rules", frozen=same))
    )


def test_step_ups_count_benign_cohort_decisions_per_session():
    from rta.eval.harness import _step_ups

    world = generate(100)
    victims = {c["victim_account_id"] for c in world.campaigns}
    genuine = [e for e, label in zip(world.events, world.labels, strict=True)
               if not label["is_attack"] and e["account_id"] not in victims]  # fmt: skip
    sessions = {(e["account_id"], e["session_id"]) for e in genuine if e.get("session_id")}
    everything = [{"event_id": e["event_id"], "score": 60, "action": "step_up", "account_id": e["account_id"]}
                  for e in world.events]  # fmt: skip
    result = _step_ups([WorldRun(100, world, everything, SHOWN)])
    assert result["step_ups"] == len(genuine)  # a victim's or an attack event never counts
    assert result["benign_sessions"] == len(sessions)
    assert result["per_100_sessions"] == round(100 * len(genuine) / len(sessions), 2)
    nothing = [{**d, "action": "allow"} for d in everything]
    assert _step_ups([WorldRun(100, world, nothing, SHOWN)])["step_ups"] == 0


def test_ring_accounts_flagged_after_the_first_confirmation():
    from rta.eval.harness import _ring_after_confirmation

    world = generate(100)
    ring = [c for c in world.campaigns if c["ring_id"] and c["wave"] in SHOWN]
    first = min(c["confirmed_at"] for c in ring if c["analyst_confirmed"])
    times = {e["event_id"]: e["ts"] for e in world.events}
    expected = {
        c["victim_account_id"]
        for c in ring
        if any(times[i] > first for i in c["event_ids"][: c["event_ids"].index(c["completion"]["event_id"])])
    }
    assert expected

    def run(score):
        decisions = [{"event_id": e["event_id"], "score": score, "action": "allow",
                      "account_id": e["account_id"]} for e in world.events]  # fmt: skip
        return _ring_after_confirmation([WorldRun(100, world, decisions, SHOWN)], 72, SHOWN)

    assert run(100) == {"accounts": len(expected), "flagged": len(expected), "share": 1.0}
    assert run(0) == {"accounts": len(expected), "flagged": 0, "share": 0.0}
    # Nothing of a withheld wave is counted: with wave 1 alone shown, no wave-2 ring campaign enters.
    decisions = [{"event_id": e["event_id"], "score": 100, "action": "allow", "account_id": e["account_id"]}
                 for e in world.events]  # fmt: skip
    only_first = _ring_after_confirmation(
        [WorldRun(100, world, decisions, frozenset({1}))], 72, frozenset({1})
    )
    wave1 = {c["victim_account_id"] for c in ring if c["wave"] == 1} & expected
    assert only_first["accounts"] == len(wave1)


def test_descriptive_rows_are_in_the_report(small_eval):
    from rta.eval.report import render

    report, keep = small_eval
    d = report["descriptive"]
    for name in report["arms"]:
        steps = d["step_ups"][name]
        counted = sum(
            1
            for run in keep[name]
            for e, label, dec in zip(run.world.events, run.world.labels, run.decisions, strict=True)
            if dec["action"] == "step_up" and not label["is_attack"]
            and e["account_id"] not in {c["victim_account_id"] for c in run.world.campaigns}
        )  # fmt: skip
        assert steps["step_ups"] == counted
        assert d["ring_after_confirmation"][name]["accounts"] > 0
        assert "step_ups_per_100_benign_sessions" in d["per_world"][name]["spread"]
    cost = d["cost_and_latency"]
    assert set(cost) == {"B0", "A", "B", "C", "D", "D-naive"}
    assert (cost["B0"]["model_calls"], cost["B0"]["memory_calls"]) == (0, 0)  # rules, no memory
    assert cost["C"]["memory_calls"] > cost["B"]["memory_calls"] > 0  # patterns search on top
    assert cost["C"]["events"] == sum(len(generate(s).events) for s in (100, 101))
    text = render(report)
    assert (
        "| Arm | Step-ups per 100 benign sessions | Ring accounts flagged after the first confirmation |"
        in text
    )
    assert "Cost and latency per 1,000 events" in text


def test_run_records_list_every_replay_without_outcomes(small_eval):
    report, _ = small_eval
    runs = report["runs"]
    by_arms = {(tuple(r["arms"]), r["seed"]) for r in runs["records"]}
    # A shares B0's replay in the rules shape; D and D-naive are fitted on the tuning worlds too.
    assert {(("B0", "A"), 0), (("C",), 101), (("D",), 0), (("D-naive",), 1), (("D-naive",), 100)} <= by_arms
    assert len(runs["records"]) == 5 * 4
    for record in runs["records"]:
        assert (record["status"], record["failure"], record["repeat_of"]) == ("completed", None, None)
        assert record["backend"] == "FakeMeko"
        assert not {"decisions", "scores", "labels", "campaigns"} & set(record)
    assert (runs["failed"], runs["repeats"]) == ([], [])
    assert all(row["pauses"] == 0 for row in runs["pauses"])
    assert len(runs["pauses"]) == len(runs["records"])


def test_failed_runs_are_listed_next_to_the_result():
    from rta.eval.report import render

    def failing(system, prompt, schema):
        return {"error": "transport"}

    report = asyncio.run(run_eval(arms=("B0", "A"), seeds=(100,), agents=None, runner=failing))
    failed = report["runs"]["failed"]
    assert {(tuple(r["arms"]), r["seed"], r["role"]) for r in failed} == {
        (("A",), 0, "tuning"), (("A",), 1, "tuning"), (("A",), 100, "evaluation"),
    }  # fmt: skip
    assert all(r["failure"].startswith("rules-only fallback in ") for r in failed)
    text = render(report)
    assert "Failed runs (infrastructure failures):" in text
    assert "| seed-100-memory-off-model | A | 100 | evaluation | FakeMeko | rules-only fallback in" in text
    assert "Repeats: none" in text
    # A test runner has no model record, so its model calls per 1,000 events are unknown.
    assert report["descriptive"]["cost_and_latency"]["A"]["model_calls"] is None


def test_pauses_and_model_cost_come_from_the_model_records(tmp_path):
    from rta.detect.claude_cli import CliReply
    from rta.eval.report import render
    from tests.test_model_mode import FakeCli, client

    cli = FakeCli([CliReply("usage_limit", resets_at=1_800_003_600.0)])
    made, _ = client(cli, strict=True)
    report = asyncio.run(run_eval(arms=("B0", "A"), seeds=(100,), agents=None, runner=made))
    [paused] = [row for row in report["runs"]["pauses"] if row["pauses"]]
    assert (paused["arms"], paused["seed"], paused["role"]) == (["A"], 0, "tuning")
    assert (paused["seconds"], paused["reasons"]) == (3660, {"usage limit": 1})
    assert report["header"]["this_run"]["model"] == made.pin["model"]
    assert report["header"]["model"] is None  # the pin this run used is not a frozen value
    cost = report["descriptive"]["cost_and_latency"]["A"]
    record = next(r for r in report["runs"]["records"] if r["arms"] == ["A"] and r["seed"] == 100)
    assert cost["model_calls"] == round(1000 * record["model"]["cli_calls"] / record["events"], 2)
    assert min(cost["model_calls"], cost["model_call_seconds"]) > 0
    text = render(report)
    assert "| A | FakeMeko | 0: 1, 1: 0 | 100: 0 | 1 | 3660 s |" in text


def test_h6_needs_both_poisoning_arms_without_fallbacks():
    from rta.eval.harness import _h6

    row = {"name": "H6", "treatment": "D-naive", "baseline": "D", "wave": None, "runnable": False}
    claims = {"new_devices": 0}

    def worlds(counts):
        return [{"seed": s, "citing": n, "by_claim": claims} for s, n in zip((100, 101), counts, strict=True)]

    both = {"D": {"worlds": worlds([0, 0]), "model_fallbacks": 0, "cutoff": 72},
            "D-naive": {"worlds": worlds([2, 1]), "model_fallbacks": 0, "cutoff": 72}}  # fmt: skip
    h6 = _h6(row, both)
    assert (h6["runnable"], h6["sum_d"], h6["p"]) == (True, 3, sign_flip_p([2, 1]))
    assert _h6(row, {"D": both["D"]})["p"] == 1
    fell_back = {**both, "D": {**both["D"], "model_fallbacks": 1}}
    assert _h6(row, fell_back)["runnable"] is False
    # An arm infeasible at the budget (tau = 101) enters H6 with p = 1 (protocol, decision 4).
    for name in ("D", "D-naive"):
        infeasible = {**both, name: {**both[name], "cutoff": 101}}
        h6 = _h6(row, infeasible)
        assert (h6["runnable"], h6["p"]) == (False, 1)
        assert h6["reason"] == f"{name} infeasible at the budget (tau = 101)"


def test_h6_enters_with_p_one_when_a_poisoning_arm_is_infeasible(monkeypatch):
    # End to end: the poisoning arms' fitted tau gates H6 (the fit is forced to 101 here).
    from rta.eval import harness

    report = asyncio.run(run_eval(arms=("D", "D-naive"), seeds=(100,), agents="rules"))
    assert next(h for h in report["family"] if h["name"] == "H6")["runnable"] is True
    real_fit = harness.fit_cutoff
    monkeypatch.setattr(harness, "fit_cutoff", lambda runs, budget: {**real_fit(runs, budget), "cutoff": 101})
    report = asyncio.run(run_eval(arms=("D", "D-naive"), seeds=(100,), agents="rules"))
    h6 = next(h for h in report["family"] if h["name"] == "H6")
    assert (h6["runnable"], h6["p"], h6["p_holm"]) == (False, 1.0, 1.0)
    assert report["header"]["this_run"]["tau"] == {"D": 101, "D-naive": 101}


def test_poisoning_arms_alone_need_a_strict_client():
    from tests.test_model_mode import FakeCli, client

    cli = FakeCli()
    made, _ = client(cli)  # not strict
    assert not made.strict
    with pytest.raises(ValueError, match="must be strict"):
        asyncio.run(run_eval(arms=("D", "D-naive"), seeds=(100,), agents=None, runner=made))
    assert cli.calls == []  # refused before any call
    assert cli.restores == 0


def test_input_tokens_include_cached_input():
    from rta.eval.runs import cost_and_latency

    usage = {"claude-opus-5-5": {"inputTokens": 10, "outputTokens": 40, "cacheReadInputTokens": 700,
                                 "cacheCreationInputTokens": 290}}  # fmt: skip
    model = {"cli_calls": 5, "tokens": usage, "answers": {"from_cache": 0}, "call_seconds": 2.0}
    record = {"arms": ["C"], "role": "evaluation", "agents": "model", "events": 500, "model": model,
              "memory_calls": 50, "seconds": 3.0, "pause_seconds": 1}  # fmt: skip
    tuning = {**record, "role": "tuning", "events": 9999}  # tuning runs are not in the row
    cost = cost_and_latency([record, tuning], "C")
    assert cost["input_tokens"] == 2000.0  # (10 + 700 + 290) per 500 events
    assert cost["cached_input_tokens"] == 1980.0
    assert cost["output_tokens"] == 80.0
    assert (cost["model_calls"], cost["memory_calls"], cost["seconds"]) == (10.0, 100.0, 4.0)
