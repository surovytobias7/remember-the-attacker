"""The development-world pilot: the exact sign-flip test, the comparison and the seed guard."""

from __future__ import annotations

import asyncio
import json
from fractions import Fraction

import pytest

import rta.detect.pilot as pilot_module
from rta.cli import main
from rta.detect.pilot import compare, run_pilot, sign_flip_p
from rta.detect.run import DEVELOPMENT_SEEDS, run_world


@pytest.mark.parametrize(
    ("diffs", "expected"),
    [
        # The protocol's illustration table ("Pilot on development worlds"), twenty worlds each.
        ([1] * 6 + [0] * 14, 0.031),
        ([1] * 7 + [-1] + [0] * 12, 0.070),
        ([1] * 10 + [-1] * 3 + [0] * 7, 0.092),
        ([3] * 20, 0.000002),
    ],
)
def test_sign_flip_p_matches_the_protocol(diffs, expected):
    assert round(float(sign_flip_p(diffs)), 6 if expected < 0.001 else 3) == expected


def test_sign_flip_p_edge_cases():
    assert sign_flip_p([0, 0, 0]) == 1
    assert sign_flip_p([]) == 1
    assert sign_flip_p([2]) == 1  # one world: +2 and -2 are both as extreme
    assert sign_flip_p([1, 1]) == Fraction(2, 4)
    assert sign_flip_p([-1, -1, -1]) == sign_flip_p([1, 1, 1]) == Fraction(2, 8)


def _arm(cutoff, rows):
    worlds = []
    for seed, caught, fp, outcomes in rows:
        worlds.append(
            {
                "seed": seed,
                "caught_before_by_wave": {"1": 0, "2": caught},
                "campaigns_by_wave": {"1": 1, "2": 2},
                "benign_fp_customers": fp,
                "benign_cohort": 100,
                "outcomes": {"W1-01": "missed", **outcomes},
            }
        )
    return {"cutoff": cutoff, "tuning_benign_fp_customers": 5, "tuning_benign_cohort": 200, "worlds": worlds}


def test_compare_counts_worlds_cells_and_the_guard():
    a = _arm(
        70,
        [
            (100, 1, 2, {"W2-01": "before", "W2-02": "after"}),
            (101, 1, 3, {"W2-01": "after", "W2-02": "before"}),
        ],
    )
    c = _arm(
        72,
        [
            (100, 2, 3, {"W2-01": "before", "W2-02": "before"}),
            (101, 0, 3, {"W2-01": "after", "W2-02": "after"}),
        ],
    )
    report = compare(a, c, baseline="off", treatment="patterns")
    assert [r["d"] for r in report["worlds"]] == [1, -1]
    assert report["caught"] == {"off": 2, "patterns": 2}
    assert report["cells"] == {"both": 1, "only_treatment": 1, "only_baseline": 1, "neither": 1}
    none_lost = compare(a, a, baseline="off", treatment="patterns")
    assert none_lost["cells"] == {"both": 2, "only_treatment": 0, "only_baseline": 0, "neither": 2}
    assert report["cutoffs"] == {"off": 70, "patterns": 72}
    assert report["lift_pp"] == 0.0
    assert report["sign_flip_p"] == 1.0
    assert report["benign_fp_rate"] == {"off": 0.025, "patterns": 0.03}
    assert report["guard_passes"]  # 0.5 pp more
    assert report["worlds_over_guard_margin"] == []  # world 100: +1 pp, not more
    assert report["worlds_over_budget"] == {"off": 0, "patterns": 0}
    c["worlds"][1]["benign_fp_customers"] = 5  # 1.5 pp more pooled, +2 pp in world 101
    worse = compare(a, c, baseline="off", treatment="patterns", budget=0.04)
    assert not worse["guard_passes"]
    assert worse["worlds_over_guard_margin"] == [101]
    assert worse["worlds_over_budget"] == {"off": 0, "patterns": 1}  # 5 of 100 is over 4%
    c["worlds"][1]["seed"] = 102
    with pytest.raises(ValueError, match="different worlds"):
        compare(a, c, baseline="off", treatment="patterns")


@pytest.mark.parametrize("seed", [2, 3, 22, 99, 120])
def test_run_world_refuses_reported_and_unknown_seeds(tmp_path, seed):
    with pytest.raises(ValueError, match="development seeds 100-119"):
        asyncio.run(run_world(seed, tmp_path, memory="off"))


def test_development_seeds_never_include_reported_worlds():
    assert tuple(range(100, 120)) == DEVELOPMENT_SEEDS
    assert not set(DEVELOPMENT_SEEDS) & set(range(2, 23))


def test_run_pilot_refuses_equal_arms(tmp_path):
    with pytest.raises(ValueError, match="must differ"):
        asyncio.run(run_pilot(tmp_path, baseline="patterns", treatment="patterns", seeds=(100,)))


def test_run_pilot_on_one_development_world(tmp_path):
    report = asyncio.run(run_pilot(tmp_path, seeds=(100,)))
    (row,) = report["worlds"]
    assert row["seed"] == 100
    assert row["campaigns"] == 6
    assert row["d"] == row["patterns"] - row["off"]
    assert report["cutoffs"]["off"] == report["cutoffs"]["patterns"] == 72
    assert sum(report["cells"].values()) == 6


def test_cli_pilot_writes_a_report(tmp_path, monkeypatch, capsys):
    real = pilot_module.run_pilot

    async def one_world(out, **kwargs):
        return await real(out, seeds=(100, 101), **kwargs)

    monkeypatch.setattr(pilot_module, "run_pilot", one_world)
    assert main(["pilot", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "sign-flip p" in out
    assert "not a result" in out
    assert "more than 1 pp above" in out
    report = json.loads((tmp_path / "pilot.json").read_text("utf-8"))
    assert [r["seed"] for r in report["worlds"]] == [100, 101]


def test_cli_pilot_refuses_equal_arms_and_live_meko(tmp_path, monkeypatch, capsys):
    assert main(["pilot", "--baseline", "off", "--treatment", "off", "--out", str(tmp_path)]) == 2
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    assert main(["pilot", "--out", str(tmp_path)]) == 2
    assert "FakeMeko only" in capsys.readouterr().out
