"""``rta.eval.charts`` and ``rta charts``: the frozen result charts, drawn from an evaluator report.

Every report here is a synthetic dictionary shaped like ``eval.json``; its numbers are made up.
Nothing generates, replays or scores a world: the charts only read a report.
"""

from __future__ import annotations

import copy
import dataclasses
import io
import json
from pathlib import Path

import pytest

from rta.cli import main
from rta.eval import charts as C

SEEDS = list(range(3, 23))
ARMS = ["B0", "A", "B", "C", "D", "D-naive"]


CAUGHT = {"B0": (45, 75, 1), "A": (40, 70, 9), "B": (41, 72, 8), "C": (44, 90, 3)}
FLAGGED = {"B0": 90, "A": 120, "B": 121, "C": 119}


def _spread(total: int) -> list[int]:
    """A wave's total split over the 20 worlds (as even as possible)."""
    base, extra = divmod(total, len(SEEDS))
    return [base + (i < extra) for i in range(len(SEEDS))]


def _arm(name: str) -> dict:
    return {
        "benign_cohort": 2680,
        "benign_fp_customers": FLAGGED[name],
        "benign_fp_rate": FLAGGED[name] / 2680,
        "campaigns_by_wave": {"1": 100, "2": 120, "3": 100},
        "caught_before_by_wave": {str(w): k for w, k in zip((1, 2, 3), CAUGHT[name], strict=True)},
        "worlds_over_budget": 2,
    }


def _comparison(name: str, treatment: str, baseline: str, wave: int | None, p: float) -> dict:
    raw = {
        "name": name,
        "treatment": treatment,
        "baseline": baseline,
        "wave": wave,
        "p": p,
        "p_holm": min(1.0, 2 * p),
        "runnable": True,
        "verdict": "made-up verdict",
    }
    if wave is not None:  # a detection comparison: per-world counts consistent with the arms table
        t, b = _spread(CAUGHT[treatment][wave - 1]), _spread(CAUGHT[baseline][wave - 1])
        raw["worlds"] = [
            {"seed": s, treatment: x, baseline: y, "d": x - y, "campaigns": 6}
            for s, x, y in zip(SEEDS, t, b, strict=True)
        ]
        raw["sum_d"] = sum(t) - sum(b)
    return raw


def synthetic_report() -> dict:
    naive = [i % 3 for i in range(len(SEEDS))]
    h6 = _comparison("H6", "D-naive", "D", None, 0.001)
    h6["worlds"] = [{"seed": s, "D": 0, "D-naive": n, "d": n} for s, n in zip(SEEDS, naive, strict=True)]
    h6["sum_d"] = sum(naive)
    primary = _comparison("primary", "C", "A", 2, 0.0001)
    del primary["p_holm"]
    primary |= {
        "lift_pp": round(100 * primary["sum_d"] / 120, 1),
        "campaigns": 120,
        "guard_passes": True,
        "benign_fp_rate": {"A": FLAGGED["A"] / 2680, "C": FLAGGED["C"] / 2680},
    }
    return {
        "mode": "frozen",
        "seeds": SEEDS,
        "waves_shown": [1, 2, 3],
        "arms_requested": ["B0", "A", "B", "C", "D", "D-naive"],
        "budget": 0.05,
        "header": {
            "generator_version": "world-test",
            "tuning_freeze_commit": "0123456789abcdef",
            "model": "test-model",
            "cli_version": "9.9.9",
            "n_live": 0,
            "tau": {"B0": 70, "A": 80, "B": 81, "C": 82, "D": 83, "D-naive": 84},
        },
        # Sorted like json.dumps(sort_keys=True), so the arm order must come from the module.
        "arms": {name: _arm(name) for name in sorted(CAUGHT)},
        "primary": primary,
        # Out of order, so H6 must be found by name.
        "family": [
            h6,
            _comparison("H3", "B", "A", 2, 0.8),
            _comparison("H2", "C", "A", 3, 0.03),
            _comparison("H5", "A", "B0", 2, 0.3),
            _comparison("H4", "C", "B", 2, 0.0002),
        ],
        "runs_used": [{"arms": [a], "seed": s, "run_id": f"run-{a}-{s}"} for a in ARMS for s in SEEDS],
        "runs": {
            "records": [
                {
                    "run_id": f"run-{a}-{s}",
                    "arms": [a],
                    "seed": s,
                    "status": "completed",
                    "role": "evaluation",
                    "backend": "FakeMeko",
                }
                for a in ARMS
                for s in SEEDS
            ]
            + [{"run_id": "failed-run", "arms": ["B0"], "seed": 3, "status": "failed", "role": "evaluation"}]
        },
    }


def _write(tmp_path: Path, report: dict) -> Path:
    path = tmp_path / "eval.json"
    path.write_text(json.dumps(report), "utf-8")
    return path


# ----- parsing (no extra needed) -------------------------------------------------------------------


def with_poisoning_rows(**changes) -> dict:
    """The synthetic report with rows of D and D-naive (``rta.eval.added_rows``)."""
    report = synthetic_report()
    rows = {"D": {**_arm("C"), "caught_before_by_wave": {"1": 43, "2": 88, "3": 4}}, "D-naive": _arm("C")}
    rows["D"] |= changes
    report["descriptive"] = {"poisoning_arms": {"arms": rows}}
    return report


def test_the_poisoning_arms_rows_are_read_when_the_report_has_them() -> None:
    assert C.parse_results(synthetic_report()).poisoning_arms == ()
    r = C.parse_results(with_poisoning_rows())
    assert [(a.name, a.tau, a.caught) for a in r.poisoning_arms] == [
        ("D", 83, (43, 88, 4)),
        ("D-naive", 84, (44, 90, 3)),
    ]
    assert [a.name for a in r.arms] == ["B0", "A", "B", "C"]  # the charts keep the compared arms
    assert C.poisoning_note(r).endswith("their detection rows are in docs/results.md.")
    older = C.poisoning_note(C.parse_results(synthetic_report()))
    assert older.endswith("this report has no detection rows for them.")
    with pytest.raises(C.ResultsError, match=r"poisoning_arms\.arms\.D: benign rate"):
        C.parse_results(with_poisoning_rows(benign_fp_customers=1))
    with pytest.raises(C.ResultsError, match="same number of wave-2 campaigns"):
        C.parse_results(with_poisoning_rows(campaigns_by_wave={"1": 100, "2": 119, "3": 100}))


def test_a_frozen_report_is_read_field_by_field() -> None:
    r = C.parse_results(synthetic_report())
    assert [a.name for a in r.arms] == ["B0", "A", "B", "C"]
    assert r.arm("C").caught == (44, 90, 3)
    assert r.arm("C").campaigns == (100, 120, 100)
    assert r.arm("B0").benign_flagged == 90
    assert [t.name for t in r.family] == ["H2", "H3", "H4", "H5", "H6"]
    assert r.test("H2").p_holm == 0.06
    assert r.primary.p_holm is None
    assert r.poisoning == {"D": 0, "D-naive": sum(i % 3 for i in range(20))}
    assert r.backends == ("FakeMeko",)
    assert r.tau["D-naive"] == 84


def test_p_values_are_printed_as_the_evaluator_prints_them() -> None:
    assert C.format_p(0.0000152587890625) == "0.000015"
    assert C.format_p(0.064453125) == "0.0645"
    assert C.format_pct(125 / 2680) == "4.7%"


def test_the_source_note_names_backend_worlds_versions_and_cutoffs() -> None:
    note = C.source_note(C.parse_results(synthetic_report()))
    assert "worlds 3-22" in note
    assert "worlds 3-22 · FakeMeko" in note
    assert "N_live 0" in note
    assert "world-test" in note
    assert "freeze 0123456789ab" in note
    assert "model test-model, CLI 9.9.9" in note
    assert "cutoffs B0 70, A 80, B 81, C 82, D 83, D-naive 84" in note


def _broken(change) -> dict:
    report = copy.deepcopy(synthetic_report())
    change(report)
    return report


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: r.update(mode="development"), "not a frozen report"),
        (lambda r: r.update(seeds=list(range(100, 120))), "not the reported worlds"),
        (lambda r: r.update(waves_shown=[1, 2]), "all three waves"),
        (lambda r: r["arms_requested"].remove("D-naive"), "lacks arms"),
        (lambda r: r["arms"].pop("B"), "arms.B"),
        (lambda r: r["arms"]["C"]["caught_before_by_wave"].update({"2": 121}), "121 caught of 120"),
        (lambda r: r["arms"]["A"].update(benign_fp_rate=0.5), "does not match"),
        (lambda r: r["arms"]["A"].update(benign_fp_customers=-1), "not a count"),
        (lambda r: r["arms"]["A"].update(benign_fp_rate=float("nan")), "not a number"),
        (lambda r: r["family"][0].update(runnable=False), "H6 did not run"),
        (lambda r: r["family"][1].update(name="H7"), "family.H3"),
        (lambda r: r["family"][0]["worlds"].pop(), "one record per reported world"),
        (lambda r: r["family"][0].update(sum_d=1), "do not add up"),
        (lambda r: r["arms"]["C"].pop("campaigns_by_wave"), "arms.C.campaigns_by_wave"),
        (lambda r: r["arms"]["C"].update(caught_before_by_wave=None), "caught_before_by_wave"),
        (lambda r: r["primary"].update(wave=3), "not the protocol's"),
        (lambda r: r["primary"].update(baseline="B"), "not the protocol's"),
        (lambda r: r["family"][2].update(wave=2), "H2 is"),
        (lambda r: r["family"].append(dict(r["family"][1])), "five distinct tests"),
        (lambda r: r["primary"].update(guard_passes="false"), "not true or false"),
        (lambda r: r["primary"].update(lift_pp=float("inf")), "not a number"),
        (lambda r: r["header"].pop("cli_version"), "header.cli_version"),
        (lambda r: r.update(runs={"records": []}), "no completed evaluation record"),
        (lambda r: r["runs_used"].pop(), "exactly one run per arm"),
        (lambda r: r["runs_used"].append(r["runs_used"][0]), "exactly one run per arm"),
        (lambda r: r["runs_used"][0].update(run_id="failed-run"), "no completed evaluation record"),
        # Round 2: every use pointing at one completed run, counts that contradict the tests, nulls.
        (lambda r: [u.update(run_id="run-B0-3") for u in r["runs_used"]], "its record is not world"),
        (lambda r: r["runs"]["records"][1].update(seed=99), "its record is not world"),
        (lambda r: r["arms"]["C"]["caught_before_by_wave"].update({"2": 0}), "primary: C caught 90"),
        (lambda r: r["arms"]["A"]["caught_before_by_wave"].update({"3": 0}), "H2: A caught 9"),
        (lambda r: r["primary"]["worlds"][0].update(d=5), "per-world differences"),
        (lambda r: r["primary"].update(lift_pp=27.5), "lift_pp 27.5 does not match"),
        (lambda r: r["primary"]["benign_fp_rate"].update(C=0.01), "guard's benign rate for C"),
        (lambda r: r["runs"].update(records=None), "runs.records is not a list"),
        (lambda r: r.update(runs_used=None), "runs_used is not a list"),
        (lambda r: r.update(family=None), "family is not a list"),
        (lambda r: r["family"][0].update(worlds=None), "H6.worlds is not a list"),
        # Round 3: denominators that differ between arms, and nulls or wrong types anywhere.
        (lambda r: r["arms"]["C"]["campaigns_by_wave"].update({"2": 200}), "same number of wave-2"),
        (lambda r: r.update(waves_shown=None), "waves_shown is not a list"),
        (lambda r: r.update(arms_requested=None), "arms_requested is not a list"),
        (lambda r: r.update(seeds=None), "seeds is not a list"),
        (lambda r: r["arms_requested"].append(["B0"]), "an arm is not a text"),
        (lambda r: r["family"][0]["worlds"][0].update(seed="3"), "H6 seed is not a count"),
        (lambda r: r["primary"]["worlds"][0].update(seed=None), "primary seed is not a count"),
        (lambda r: r["family"][1].update(name=["H3"]), "five distinct tests"),
        (lambda r: r["runs_used"][0].update(seed="3"), "seed is not a count"),
        (lambda r: r["runs_used"][0].update(run_id=["x"]), "a run id is not a text"),
        (lambda r: r["runs"]["records"][0].update(run_id={"x": 1}), "a run id is not a text"),
        (lambda r: r["runs_used"][0].update(arms="B0"), "arms is not a list"),
    ],
)
def test_an_incomplete_or_inconsistent_report_is_refused(change, message: str) -> None:
    with pytest.raises(C.ResultsError, match=message):
        C.parse_results(_broken(change))


def test_a_missing_or_unreadable_report_is_refused(tmp_path: Path) -> None:
    with pytest.raises(C.ResultsError, match="no report"):
        C.load_results(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{", "utf-8")
    with pytest.raises(C.ResultsError, match="cannot read"):
        C.load_results(bad)
    binary = tmp_path / "chart.png"
    binary.write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
    with pytest.raises(C.ResultsError, match="cannot read"):
        C.load_results(binary)


def test_the_command_refuses_a_bad_report_and_writes_nothing(tmp_path: Path, capsys) -> None:
    path = _write(tmp_path, _broken(lambda r: r.update(mode="development")))
    out = tmp_path / "charts"
    assert main(["charts", "--report", str(path), "--out", str(out)]) == 2
    assert "not a frozen report" in capsys.readouterr().out
    assert not out.exists()


def test_the_charts_module_imports_no_drawing_or_ui_library() -> None:
    import subprocess
    import sys

    code = (
        "import sys, rta.eval.charts, rta.commands.charts; "
        "print(sorted(m for m in ('PIL', 'streamlit', 'plotly') if m in sys.modules))"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603
    assert result.stdout.strip() == "[]"


def test_memory_and_no_memory_have_the_demos_colours() -> None:
    from rta.ui import app
    from rta.ui import data as D

    assert C.ARM_COLOURS["A"] == app.ARM_COLORS[D.OFF]
    assert C.ARM_COLOURS["C"] == C.ARM_COLOURS["D"] == app.ARM_COLORS[D.ON]
    # Arms drawn in one chart have colours of their own.
    assert len({C.ARM_COLOURS[a] for a in C.DETECTION_ARMS}) == len(C.DETECTION_ARMS)
    assert len({C.ARM_COLOURS[a] for a in C.POISONING_ARMS}) == len(C.POISONING_ARMS)


# ----- drawing (Pillow, from the ui extra) ---------------------------------------------------------


def test_three_pngs_are_drawn_deterministically() -> None:
    image = pytest.importorskip("PIL.Image")
    r = C.parse_results(synthetic_report())
    first, second = C.render_charts(r), C.render_charts(r)
    assert list(first) == list(C.FILES)
    assert first == second
    for data in first.values():
        with image.open(io.BytesIO(data)) as png:
            assert png.format == "PNG"
            assert png.mode == "RGB"
            assert png.width == C.WIDTH
            assert 400 < png.height < 1000


def test_a_chart_changes_with_its_numbers() -> None:
    pytest.importorskip("PIL")
    report = synthetic_report()
    before = C.render_charts(C.parse_results(report))
    report["family"][0]["worlds"][0].update({"D-naive": 9, "d": 9})
    report["family"][0]["sum_d"] += 9
    after = C.render_charts(C.parse_results(report))
    assert after["poisoning.png"] != before["poisoning.png"]
    assert after["early-catches.png"] == before["early-catches.png"]


def test_zero_and_full_counts_draw(tmp_path: Path) -> None:
    pytest.importorskip("PIL")

    r = C.parse_results(synthetic_report())
    full = dataclasses.replace(r.arm("C"), caught=(100, 120, 0))
    r = dataclasses.replace(r, arms=(*r.arms[:3], full), poisoning={"D": 0, "D-naive": 0})
    paths = C.write_charts(r, tmp_path / "out")
    assert [p.name for p in paths] == list(C.FILES)


def test_the_command_writes_the_three_charts(tmp_path: Path, capsys) -> None:
    pytest.importorskip("PIL")
    out = tmp_path / "charts"
    assert main(["charts", "--report", str(_write(tmp_path, synthetic_report())), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == sorted(C.FILES)
    assert capsys.readouterr().out.count("written") == 3


def test_a_drawing_failure_leaves_existing_charts_alone(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("PIL")
    out = tmp_path / "charts"
    out.mkdir()
    (out / "early-catches.png").write_bytes(b"old")

    def boom(results):
        raise RuntimeError("drawing failed")

    monkeypatch.setattr(C, "poisoning_png", boom)
    with pytest.raises(RuntimeError):
        C.write_charts(C.parse_results(synthetic_report()), out)
    assert (out / "early-catches.png").read_bytes() == b"old"


# ----- the results page (Streamlit, from the ui extra) ---------------------------------------------


def _page(report: Path, monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("streamlit")
    pytest.importorskip("PIL")
    import sys

    from streamlit.testing.v1 import AppTest

    app = Path(C.__file__).parent.parent / "ui" / "results_app.py"
    monkeypatch.setattr(sys, "argv", ["results_app.py", "--report", str(report)])
    at = AppTest.from_file(str(app), default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_the_results_page_shows_the_charts_and_tables(tmp_path: Path, monkeypatch) -> None:
    at = _page(_write(tmp_path, synthetic_report()), monkeypatch)
    assert not at.error
    assert len(at.get("image")) == 3
    text = " ".join(str(e.value) for e in (*at.markdown, *at.warning, *at.caption, *at.title))
    assert "90 of 120" in text
    assert "3/100 against A's 9/100" in text
    assert "FakeMeko" in text
    assert len(at.table) == 2
    per_arm, comparisons = (t.value.to_csv() for t in at.table)
    assert "H6 only" in per_arm
    assert "44/100" in per_arm
    assert "not adjusted" in comparisons
    assert "0.0600" in comparisons


def test_the_results_page_shows_the_poisoning_arms_rows(tmp_path: Path, monkeypatch) -> None:
    at = _page(_write(tmp_path, with_poisoning_rows()), monkeypatch)
    assert not at.error
    per_arm = at.table[0].value.to_csv()
    assert "88/120" in per_arm
    assert "H6 only" not in per_arm


def test_the_results_page_refuses_a_development_report(tmp_path: Path, monkeypatch) -> None:
    at = _page(_write(tmp_path, _broken(lambda r: r.update(mode="development"))), monkeypatch)
    assert any("not a frozen report" in str(e.value) for e in at.error)
    assert not at.get("image")
