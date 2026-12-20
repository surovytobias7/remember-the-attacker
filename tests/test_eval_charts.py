"""``rta.eval.charts`` and ``rta charts``: the frozen result charts, drawn from an evaluator report.

Every report here is a synthetic dictionary shaped like ``eval.json``; its numbers are made up.
Nothing generates, replays or scores a world: the charts only read a report.
"""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path

import pytest

from rta.cli import main
from rta.eval import charts as C

SEEDS = list(range(3, 23))
ARMS = ["B0", "A", "B", "C", "D", "D-naive"]


def _arm(caught: tuple[int, int, int], flagged: int) -> dict:
    return {
        "benign_cohort": 2680,
        "benign_fp_customers": flagged,
        "benign_fp_rate": flagged / 2680,
        "campaigns_by_wave": {"1": 100, "2": 120, "3": 100},
        "caught_before_by_wave": {str(w): k for w, k in zip((1, 2, 3), caught, strict=True)},
        "worlds_over_budget": 2,
    }


def _comparison(name: str, treatment: str, baseline: str, wave: int | None, sum_d: int, p: float) -> dict:
    return {
        "name": name,
        "treatment": treatment,
        "baseline": baseline,
        "wave": wave,
        "sum_d": sum_d,
        "p": p,
        "p_holm": min(1.0, 2 * p),
        "runnable": True,
        "verdict": "made-up verdict",
    }


def synthetic_report() -> dict:
    naive = [i % 3 for i in range(len(SEEDS))]
    h6 = _comparison("H6", "D-naive", "D", None, sum(naive), 0.001)
    h6["worlds"] = [{"seed": s, "D": 0, "D-naive": n, "d": n} for s, n in zip(SEEDS, naive, strict=True)]
    primary = _comparison("primary", "C", "A", 2, 20, 0.0001)
    del primary["p_holm"]
    primary |= {"lift_pp": 16.7, "guard_passes": True}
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
        "arms": {
            "A": _arm((40, 70, 9), 120),
            "B": _arm((41, 72, 8), 121),
            "B0": _arm((45, 75, 1), 90),
            "C": _arm((44, 90, 3), 119),
        },
        "primary": primary,
        # Out of order, so H6 must be found by name.
        "family": [
            h6,
            _comparison("H3", "B", "A", 2, 2, 0.8),
            _comparison("H2", "C", "A", 3, -6, 0.03),
            _comparison("H5", "A", "B0", 2, -5, 0.3),
            _comparison("H4", "C", "B", 2, 18, 0.0002),
        ],
        "runs_used": [{"arms": [a], "seed": s, "run_id": f"run-{a}-{s}"} for a in ARMS for s in SEEDS],
        "runs": {
            "records": [
                {"run_id": f"run-{a}-{s}", "status": "completed", "role": "evaluation", "backend": "FakeMeko"}
                for a in ARMS
                for s in SEEDS
            ]
            + [{"run_id": "failed-run", "status": "failed", "role": "evaluation", "backend": "FakeMeko"}]
        },
    }


def _write(tmp_path: Path, report: dict) -> Path:
    path = tmp_path / "eval.json"
    path.write_text(json.dumps(report), "utf-8")
    return path


# ----- parsing (no extra needed) -------------------------------------------------------------------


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

    def extremes(r: dict) -> None:
        r["arms"]["C"]["caught_before_by_wave"] = {"1": 100, "2": 120, "3": 0}
        for w in r["family"][0]["worlds"]:
            w.update({"D-naive": 0, "d": 0})
        r["family"][0]["sum_d"] = 0

    paths = C.write_charts(C.parse_results(_broken(extremes)), tmp_path / "out")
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


def test_the_results_page_refuses_a_development_report(tmp_path: Path, monkeypatch) -> None:
    at = _page(_write(tmp_path, _broken(lambda r: r.update(mode="development"))), monkeypatch)
    assert any("not a frozen report" in str(e.value) for e in at.error)
    assert not at.get("image")
