"""The Meko context tab's "What our agents could not find" section (``rta.ui.gaps``) on real replays of
development worlds 100 and 107 (rules agents, FakeMeko), and (with the ui extra) in the app."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from rta.detect import retrieval_gaps as R
from rta.ui import data as D
from rta.ui import gaps as G
from rta.ui import meko as M
from rta.ui.runs import prepare
from tests.test_ui import _app, _copy, _rendered, _scramble_held_out
from tests.test_ui_guide import EVALUATOR_ONLY, FORBIDDEN

SEEDS = (100, 107)


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("gap-runs")
    for seed in SEEDS:
        asyncio.run(prepare(directory, seed))
    return directory


@pytest.fixture(scope="module")
def loaded(runs: Path) -> dict[int, dict[str, M.MekoRun]]:
    return {seed: M.load_meko(runs, seed) for seed in SEEDS}


def _texts(meko: M.MekoRun) -> str:
    """Every text the section can show for a run."""
    view = meko.gaps
    return json.dumps(
        [
            G.unknown_step(view, meko.last).text,
            [G.resolution_story(g) for g in view.gaps],
            G.table(view.gaps),
            G.search_table(view.gaps),
            [G.update_text(t["retrieval_gap"]) for t in meko.run.traces if t.get("retrieval_gap")],
            G.GAP_NOTE,
        ],
        ensure_ascii=False,
    )


def test_the_gap_layer_imports_no_ui_library() -> None:
    code = (
        "import sys, rta.ui.gaps; "
        "bad = [m for m in ('streamlit', 'plotly') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603


@pytest.mark.parametrize("seed", SEEDS)
def test_every_unexplained_case_is_one_gap(seed: int, loaded: dict[int, dict[str, M.MekoRun]]) -> None:
    on = loaded[seed][D.ON]
    view, traces = on.gaps, on.run.traces
    assert loaded[seed][D.OFF].gaps == G.GapsView()  # memory off searches nothing
    cases = {t["case_id"] for t in traces if t["retrieval_gap"]}
    explained = {t["case_id"] for t in traces if t["guard"]["pattern_matches"]}
    assert {g.case_id for g in view.gaps} | set(view.recognised_later) == cases
    assert set(view.recognised_later) == cases & explained - {g.case_id for g in view.gaps}
    assert len({g.case_id for g in view.gaps}) == len(view.gaps)
    severities = [(D.SEVERITY[g.action], g.score) for g in view.gaps]
    assert severities == sorted(severities, reverse=True)
    for g in view.gaps:
        assert g.action != "allow"
        if g.resolution is None:  # its highest-scoring unexplained update
            own = [t["score"] for t in traces if t["case_id"] == g.case_id and t["retrieval_gap"]]
            assert g.score == max(own)
    assert len(view.unsettled) + len(view.of(R.CLOSED)) == len(view.gaps)
    assert not [g for g in view.unsettled if g.status == R.CLOSED]


def test_the_story_says_then_confirmed_and_the_same_search_after(
    loaded: dict[int, dict[str, M.MekoRun]],
) -> None:
    on = loaded[107][D.ON]
    told = G.settled(on.gaps)
    assert [g.status for g in told] == [R.CLOSED, R.CONFIRMED, R.LOOK_AGAIN]
    closed, confirmed, look_again = (" ".join(G.resolution_story(g)) for g in told)
    for text in (closed, confirmed, look_again):
        assert "The decision made then was not changed." in text
        assert "self-learning verdict:** improved" in text
        assert "0.3999 to 0.4" in text  # Meko's verdict never stands without its caveat
        assert "FakeMeko answers for Meko" in text
    assert "so the gap is closed" in closed
    assert "built from this very case" in closed
    # Meko's verdict is the same here, and code still says no.
    assert "code still cannot recognise the case by behaviour" in confirmed
    assert "code needs 4 over 3" in confirmed
    assert "confirms another case" in look_again
    assert "worth another look" in look_again
    assert "built from this very case" not in look_again
    step = G.unknown_step(on.gaps, on.last)
    assert step.title.startswith("4 · ")
    assert f"{len(on.gaps.gaps)} cases were" in step.text
    assert "closed 1." in step.text
    assert f"the other {len(on.gaps.gaps) - 1}, " in step.text


@pytest.mark.parametrize("seed", SEEDS)
def test_the_section_keeps_the_arms_view(seed: int, loaded: dict[int, dict[str, M.MekoRun]]) -> None:
    text = _texts(loaded[seed][D.ON])
    assert not EVALUATOR_ONLY.search(text), EVALUATOR_ONLY.search(text)
    assert not [f for f in FORBIDDEN if f in text.lower()]
    assert "does not mean that the case is an attack" in text


def test_the_texts_name_each_reason_and_what_would_close_it() -> None:
    gap: dict[str, Any] = {
        "query": "new payee added", "degraded": False, "patterns_known": 3, "candidates": [],
        "missed": [], "steps": 5, "channels": 2, "recognisable": False, "log": None,
    }  # fmt: skip
    assert G.came_back(gap) == "nothing"
    assert G.came_back({**gap, "patterns_known": 0}) == "nothing, because no attack was confirmed yet"
    refused = {**gap, "degraded": True, "patterns_known": 0}
    assert G.searched(gap) == '"new payee added"'
    assert G.searched(refused) == "nothing, Meko did not answer"
    assert G.came_back(refused) == "nothing"  # not "because no attack was confirmed yet"
    assert "did not answer the decider's search" in G.why_rejected(refused)

    def came(n: int, why: str, steps: int = 0, channels: int = 0) -> dict[str, Any]:
        return {"pattern_id": f"pattern-{n}", "score": 0.5, "why": why, "matched_steps": steps,
                "matched_channels": channels}  # fmt: skip

    mixed = {**gap, "candidates": [came(2, R.TOO_FEW, 5, 2), came(1, R.NOT_OPENED), came(3, R.NOT_OPENED)]}
    assert G.came_back(mixed) == "pattern-2 (0.50), pattern-1 (0.50), pattern-3 (0.50)"
    assert G.why_rejected(mixed) == (
        "in order and tempo the case matches only 5 steps over 2 channels of pattern-2 "
        "(code needs 4 over 3); the case never shows the first step of pattern-1, pattern-3"
    )
    unknown = {**gap, "candidates": [{**came(1, R.UNKNOWN), "pattern_id": None, "score": None}]}
    assert G.came_back(unknown) == "an unknown pattern"
    assert G.why_rejected(unknown) == "a result names no pattern this run learned"
    assert G.what_closes(gap).startswith("no confirmation can: 5 steps over 2 channels are not enough")
    enough = {**gap, "channels": 3, "recognisable": True}
    assert G.what_closes(enough).startswith("an analyst's confirmation: 5 steps over 3 channels are enough")
    assert "finds pattern-2" in G.what_closes({**enough, "missed": ["pattern-2"]})
    look_again = {"status": R.LOOK_AGAIN}
    assert G.what_closes(enough, look_again) == "a confirmation of this very case that fits its steps"
    assert G.log_text(gap) == "not looked up"
    assert G.log_text({**gap, "log": {"state": "degraded"}}) == "degraded"
    found = {"state": "found", "band": "low", "best_score": None}
    assert G.log_text({**gap, "log": found}) == "low (no result)"


def test_a_confirmed_gap_says_what_its_pattern_can_still_recognise(
    loaded: dict[int, dict[str, M.MekoRun]],
) -> None:
    """The confirmation may hold more steps than the gap did: then its pattern can recognise a later case."""
    (short,) = loaded[107][D.ON].gaps.of(R.CONFIRMED)
    assert short.resolution is not None
    assert short.resolution["recognisable"] is False
    assert "cannot recognise it by behaviour" in G.status_text(short)
    assert "only an exact identifier" in G.what_closes(short.gap, short.resolution)
    longer = dataclasses.replace(short, resolution={**short.resolution, "recognisable": True})
    pattern = short.resolution["pattern_id"]
    assert G.status_text(longer).endswith(f"but its steps then do not match {pattern}")
    assert G.what_closes(longer.gap, longer.resolution) == (
        f"nothing for this update, but {pattern} can recognise a later case by behaviour"
    )
    story = " ".join(G.resolution_story(longer))
    assert "does not accept it for the steps the case had then" in story
    assert "cannot recognise" not in story


def test_the_story_names_no_list_when_every_gap_is_closed(loaded: dict[int, dict[str, M.MekoRun]]) -> None:
    on = loaded[100][D.ON]
    closed = on.gaps.of(R.CLOSED)
    text = G.unknown_step(dataclasses.replace(on.gaps, gaps=closed), on.last).text
    assert text.startswith("1 case was stepped up, held or blocked")
    assert text.endswith("Later confirmations closed 1.")


@pytest.mark.parametrize("seed", SEEDS)
def test_each_update_shows_its_own_gap(seed: int, loaded: dict[int, dict[str, M.MekoRun]]) -> None:
    on = loaded[seed][D.ON]
    shown = {u.event_id: u.gap for c in M.case_ids(on) for u in M.case_context(on, c).updates}
    assert len(shown) == len(on.run.traces)
    for t in on.run.traces:
        gap = t["retrieval_gap"]
        assert shown[t["event_id"]] == (None if gap is None else G.update_text(gap))
    assert any(shown.values())


def test_a_search_or_verdict_meko_did_not_answer_says_so(loaded: dict[int, dict[str, M.MekoRun]]) -> None:
    told = G.settled(loaded[100][D.ON].gaps)[0]
    assert told.resolution is not None
    broken = dataclasses.replace(
        told,
        resolution={
            **told.resolution,
            "replay": {"state": "degraded", "candidates": []},
            "meko": {"state": "no logged search"},
        },
    )
    text = " ".join(G.resolution_story(broken))
    assert "was not made (degraded)" in text
    assert "self-learning verdict:** none (no logged search)" in text
    assert "improved" not in text
    empty = dataclasses.replace(broken, resolution={**told.resolution, "replay": {
        "state": "searched", "candidates": []
    }})  # fmt: skip
    assert "still does not find pattern-1" in " ".join(G.resolution_story(empty))
    assert "had a confirmed pattern" in G.unknown_step(G.GapsView(), loaded[100][D.ON].last).text


def test_held_out_inputs_change_no_gap(
    runs: Path, loaded: dict[int, dict[str, M.MekoRun]], tmp_path: Path
) -> None:
    on = loaded[100][D.ON]
    target = _copy(runs, tmp_path / "runs")
    assert _scramble_held_out(target) > 100
    shown = {t["event_id"] for t in on.run.traces}
    directory = D.run_directory(target, 100, D.ON)
    lines = [json.loads(line) for line in (directory / "trace.jsonl").read_text("utf-8").splitlines()]
    held = [t for t in lines if t["event_id"] not in shown]
    some = next(t["retrieval_gap"] for t in lines if t["event_id"] in shown and t["retrieval_gap"])
    assert held
    for t in held:
        t["retrieval_gap"] = {**some, "query": "scrambled"}
        t["score"], t["action"] = 99, "block"
    (directory / "trace.jsonl").write_text("".join(json.dumps(t) + "\n" for t in lines), "utf-8")
    summary = json.loads((directory / "summary.json").read_text("utf-8"))
    block = summary["stats"]["retrieval_gaps"]
    late = {**block["resolutions"][0], "status": R.CONFIRMED, "confirmed_at": "2026-11-29T00:00:00Z"}
    block["resolutions"].append(late)  # a confirmation after the last shown event
    block["cases"] = 9999
    (directory / "summary.json").write_text(json.dumps(summary), "utf-8")
    again = M.load_meko(target, 100)[D.ON]
    assert again.gaps == on.gaps
    assert _texts(again) == _texts(on)


def test_the_section_is_in_the_meko_tab(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch)
    text = repr(_rendered(at))
    for expected in (
        "4 · What it still does not know",
        "What our agents could not find",
        "before and after a confirmation (closed by confirmed-1)",
        "The same search after it",
        "Retrieval gaps not closed",
        "The other 23 gaps not closed",  # in a fold under the first five
        "What each of these cases searched for, and the search log's rating",
        "It does not mean that the case is an attack",
    ):
        assert expected in text, expected
    assert text.index("3 · A later case matched it") < text.index("4 · What it still does not know")
    assert text.index("What our agents could not find") < text.index("How Meko is used")


def test_a_case_shows_its_gaps_at_each_update(
    runs: Path, loaded: dict[int, dict[str, M.MekoRun]], monkeypatch: pytest.MonkeyPatch
) -> None:
    on = loaded[100][D.ON]
    gap = on.gaps.unsettled[0]
    at = _app(runs, monkeypatch)
    at.selectbox(key="meko-case").select_index(M.case_ids(on).index(gap.case_id)).run()
    assert not at.exception
    shown = [str(e.value) for e in at.markdown if str(e.value).startswith("**Retrieval gap.** ")]
    own = [u.gap for u in M.case_context(on, gap.case_id).updates if u.gap is not None]
    assert shown == [f"**Retrieval gap.** {g}" for g in own] != []
