"""The demo's reading aids (``rta.ui.guide``): the intro, the "memory recognised" highlight and the
Meko context labels, on real replays of development world 100 (rules agents, FakeMeko).

The texts in the arm's view must never name what only the evaluator knows (campaigns, crews,
rings), and nothing held out may change them. The app test needs the ui extra and is skipped
without it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
import subprocess
import sys
from pathlib import Path

import pytest

from rta.ui import data as D
from rta.ui import guide as G
from rta.ui.runs import prepare
from tests.test_ui import _copy, _scramble_held_out

SEED = 100
EVALUATOR_ONLY = re.compile(r"\bW[123]-\d\d\b|\bcrew\b|\bring\b|\bR\d\b", re.IGNORECASE)
FORBIDDEN = ("same attacker", "returns", "remembers this attacker")


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("guide-runs")
    asyncio.run(prepare(directory, SEED))
    return directory


@pytest.fixture(scope="module")
def demo(runs: Path) -> D.Demo:
    return D.load_demo(runs, SEED)


def _recognised_views(demo: D.Demo) -> list[D.WhyView]:
    run = demo.runs[D.ON]
    return [D.why(demo, D.ON, t["event_id"]) for t in run.traces if t["guard"]["pattern_matches"]]


def test_the_first_sentence_does_not_say_that_the_demo_runs_on_meko(demo: D.Demo) -> None:
    assert "a memory built for **Meko**:" in G.OPENING
    assert "on **Meko**" not in G.OPENING
    # What answers here stands in the line under it.
    assert "FakeMeko, a stand-in for Meko" in G.status_line(demo)


def test_the_intro_says_development_world_and_not_a_result(demo: D.Demo) -> None:
    for line in (G.status_line(demo), " ".join(G.intro(demo))):  # in sight, and in the folded box
        assert f"development world {SEED}" in line
        assert "not a result" in line
        assert "FakeMeko" in line
        assert not EVALUATOR_ONLY.search(line)
    assert "The same detector runs twice on the same events" in G.status_line(demo)
    assert "Wave 3 of the attacks is not shown" in G.status_line(demo)
    assert D.fmt_ts(demo.world.holdout_start) in G.holdout_line(demo)
    assert G.holdout_line(demo) in G.intro(demo)
    text = " ".join(G.intro(demo))
    assert f"development world {SEED}" in text
    assert "not a result" in text
    # The study is frozen and published: the intro points to it and shows none of its figures.
    assert "docs/results.md" in text
    assert "before the tuning freeze" not in text
    assert "evaluator's view" in text
    assert "FakeMeko" in text
    assert G.RECOGNISED in text
    assert not EVALUATOR_ONLY.search(text)
    # Agents are called on case updates only, and the intro must not say they score every event.
    assert "score each event" not in text
    assert "no agent call" in text


def test_recognition_text_is_the_arms_view_only(demo: D.Demo) -> None:
    views = _recognised_views(demo)
    assert views, "memory on recognised no confirmed pattern on world 100"
    for view in views:
        found = G.recognitions(view)
        assert [r.pattern_id for r in found] == [m.pattern_id for m in view.pattern_matches]
        text = G.recognition_text(found)
        assert text.startswith(G.RECOGNISED)
        for r in found:
            assert r.pattern_id in text
        assert not EVALUATOR_ONLY.search(text), text
        assert not any(f in text.lower() for f in FORBIDDEN)
    # Memory off never recognises anything, so its Why panel gets no highlight.
    off = demo.runs[D.OFF]
    assert all(not G.recognitions(D.why(demo, D.OFF, t["event_id"])) for t in off.traces)


def test_the_showcase_highlight_keeps_the_ring_in_the_evaluators_view(demo: D.Demo) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    highlight = G.showcase_highlight(demo, show)
    case_id = demo.runs[D.ON].decision_by_event[show.flag.event_id]["case_id"]
    assert case_id in highlight
    assert "pattern-1" in highlight
    assert "device fp-d6c71945d150" in highlight
    assert show.feed_id is not None
    assert show.feed_id in highlight
    assert not EVALUATOR_ONLY.search(highlight), highlight
    link = G.showcase_link(show)
    assert link is not None
    assert link.startswith("Evaluator's view (labels, after the run)")
    for expected in ("W1-04", "W2-02", "crew static", "crew harbor", "ring R1"):
        assert expected in link
    for text in (highlight, link):
        assert not any(f in text.lower() for f in FORBIDDEN)


def test_the_ring_sentence_needs_an_indicator_match_across_two_crews(demo: D.Demo) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    assert show.source is not None
    shared = "infrastructure that the ring's crews share"
    assert shared in (G.showcase_link(show) or "")  # world 100: indicator, crews static and harbor
    same_crew = dataclasses.replace(show, campaign=dataclasses.replace(show.campaign, crew=show.source.crew))
    behaviour = dataclasses.replace(show, how="behaviour", matched=())
    other_ring = dataclasses.replace(show, campaign=dataclasses.replace(show.campaign, ring_id=None))
    for variant in (same_crew, behaviour, other_ring):
        link = G.showcase_link(variant)
        assert link is not None
        assert shared not in link
        assert not any(f in link.lower() for f in FORBIDDEN)
    assert "the crew of W1-04" in (G.showcase_link(same_crew) or "")
    assert G.showcase_link(dataclasses.replace(show, source=None)) is None
    text = G.showcase_highlight(demo, behaviour)
    assert "ordered steps" in text
    assert "fp-d6c71945d150" not in text
    assert not EVALUATOR_ONLY.search(text)


def test_the_case_legend_follows_the_arm() -> None:
    off, on = G.case_section_note(D.OFF), G.case_section_note(D.ON)
    assert "no Meko call" in off
    assert "conversation turn" in on
    assert "reads memory" in on
    assert "reads memory (" not in off


def test_the_queue_marks_exactly_the_cases_that_counted_a_pattern(demo: D.Demo) -> None:
    for arm, run in demo.runs.items():
        recognised = G.recognised_cases(run)
        queue = D.analyst_queue(run)
        assert {i.case_id for i in queue if i.patterns} == set(recognised)
        for item in queue:
            label = G.recognised_label(recognised.get(item.case_id, ()))
            assert bool(label) == bool(item.patterns)
            assert all(p in label for p in item.patterns)
            assert not EVALUATOR_ONLY.search(label)
        if arm == D.OFF:
            assert not recognised
    on = G.recognised_cases(demo.runs[D.ON])
    assert on
    sources = [G.pattern_sources(demo, pairs) for pairs in on.values()]
    assert any("ring R1" in s for s in sources)


def test_case_labels_and_update_counts() -> None:
    item = D.QueueItem(
        case_id="case-0001",
        account_id="C0001",
        opened=D.parse_ts("2026-11-02T00:00:00Z"),
        first_flag=None,
        status="block",
        peak_score=90,
        updates=2,
        last_activity=D.parse_ts("2026-11-02T00:00:00Z"),
        patterns=("pattern-1",),
        signals=(),
        focus_event="ev-00001",
    )
    pairs = (("pattern-1", "behaviour"), ("pattern-1", "indicator"))
    assert G.case_label("case-0001", item, pairs) == f"case-0001 · C0001 · block · {G.RECOGNISED} pattern-1"
    assert G.case_label("case-0001", item, ()) == "case-0001 · C0001 · block"
    assert G.case_label("case-0002", None, ()) == "case-0002"
    assert G.recognised_label(pairs) == f"{G.RECOGNISED} pattern-1 (behaviour, exact indicator)"
    assert G.update_counts(2, 1, 1) == "2 memory reads, 1 accepted by code, 1 memory written"
    assert G.update_counts(1, 0, 4) == "1 memory read, 0 accepted by code, 4 memories written"


def test_the_short_texts_for_memories_and_signals() -> None:
    assert G.accepted_text(1, 11) == "Code accepted 1 of 11 recalled memories."
    assert G.accepted_text(0, 1) == "Code did not accept the one recalled memory."
    assert G.accepted_text(0, 6) == "Code accepted none of the 6 recalled memories."
    assert G.listed_text(8, 0.8804) == (
        "8 recalled signals listed only (best search score 0.880): not verified, no effect on the score"
    )
    assert G.listed_text(1, None).startswith("1 recalled signal listed only: not verified")
    assert G.in_process_text(()) == G.in_process_text((("pattern-1", "behaviour"),)) == ""
    three = ("new_payee", "limit_change", "new_device")
    words = [D.signal_phrase(s) for s in three]
    assert G.short_signals(three) == f"{words[0]}; {words[1]}; and 1 more"
    assert G.short_signals(three[:2]) == f"{words[0]}; {words[1]}"


def test_the_learning_tab_says_how_much_recall_counted(demo: D.Demo) -> None:
    learned = D.learning(demo, D.ON)
    assert G.verification_text(learned).startswith(
        "Code accepted 21 of 685 signal recalls as a corroboration and 30 of 488 pattern candidates."
    )


def _note(demo: D.Demo, show: D.Showcase) -> str | None:
    return G.choice_note(demo, show, D.ON, demo.runs[D.ON].decision_by_event[show.flag.event_id]["case_id"])


def _guide_views(demo: D.Demo) -> list:
    show = D.pick_showcase(demo)
    views: list = [G.intro(demo)]
    if show is not None:
        views += [G.showcase_highlight(demo, show), G.showcase_link(show)]
        views += [G.choice(demo, show), _note(demo, show), G.price(demo)]
    for run in demo.runs.values():
        recognised = G.recognised_cases(run)
        views += [recognised, [G.pattern_sources(demo, p) for p in recognised.values()]]
    views += [G.recognition_text(G.recognitions(v)) for v in _recognised_views(demo)]
    return views


def test_held_out_inputs_change_no_reading_aid(runs: Path, demo: D.Demo, tmp_path: Path) -> None:
    target = _copy(runs, tmp_path / "runs")
    assert _scramble_held_out(target) > 100
    assert _guide_views(D.load_demo(target, SEED)) == _guide_views(demo)


def test_the_guide_imports_no_ui_library() -> None:
    code = (
        "import sys, rta.ui.guide; "
        "bad = [m for m in ('streamlit', 'plotly') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603


# ----- the app (ui extra only) ---------------------------------------------------------------------


def _app(runs: Path, monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    app = Path(D.__file__).with_name("app.py")
    monkeypatch.setattr(sys, "argv", ["app.py", "--runs", str(runs), "--seed", str(SEED)])
    at = AppTest.from_file(str(app), default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error
    return at


def _shown(at) -> dict[str, list[str]]:
    return {
        "text": [str(e.value) for e in (*at.markdown, *at.caption, *at.info, *at.success)],
        "tables": [t.value.to_csv() for t in (*at.dataframe, *at.table)],
        "options": [repr(s.options) for s in at.selectbox],
        "expanders": [e.label for e in at.expander],
    }


def test_the_playbook_caption_says_where_the_section_came_from() -> None:
    found = G.playbook_origin("meko", D.ON, 0.5581)
    assert found == (
        "A passage of Meko's knowledge base returned by this update's own pattern search, search score 0.558."
    )
    off = G.playbook_origin("local", D.OFF, 0.5581)
    assert off == (
        "The best-ranked section of the local playbook files (ranking score 0.558): memory off makes "
        "no pattern search."
    )
    # Memory on did search; the search only returned no playbook passage.
    on = G.playbook_origin("local", D.ON, None)
    assert on.endswith("files: this update's own pattern search returned no playbook passage.")
    assert all("search score" not in text for text in (off, on))


def test_the_long_texts_are_in_tables_that_wrap(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``st.dataframe`` cuts a long cell off at the column's edge; ``st.table`` wraps it."""
    columns = [set(t.value.columns) for t in _app(runs, monkeypatch).table]
    for wanted in (
        "Signals", "Verdict", "Memory on, in detail", "Cases that matched its pattern", "Harm (evaluator)",
        "What carried the lead", "Memory recognised", "What would close it", "What was searched",
        "Verification by code", "Calls", "Tool",
    ):  # fmt: skip
        assert any(wanted in c for c in columns), wanted


def test_the_app_shows_the_intro_highlights_and_case_labels(
    runs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _app(runs, monkeypatch)
    assert G.INTRO_TITLE in [e.label for e in at.expander]
    successes = [s.value for s in at.success]
    assert any("Attack pattern remembered" in s for s in successes)
    assert any("Memory recognised a confirmed attack pattern" in s for s in successes)
    for s in successes:
        assert not EVALUATOR_ONLY.search(s), s
    queue = next(t.value for t in at.table if "Memory recognised" in t.value.columns)
    assert queue["Memory recognised"].str.startswith(G.RECOGNISED).any()
    assert "Pattern learned from (evaluator)" not in queue.columns
    at.toggle(key="queue-recognised").set_value(True).run()
    at.toggle(key="queue-truth").set_value(True).run()
    assert not at.exception, [e.value for e in at.exception]
    queue = next(t.value for t in at.table if "Memory recognised" in t.value.columns)
    assert len(queue) > 0
    assert queue["Memory recognised"].str.startswith(G.RECOGNISED).all()
    assert queue["Pattern learned from (evaluator)"].str.contains("ring R1").any()
    meko_case = at.selectbox(key="meko-case")
    assert G.RECOGNISED in meko_case.format_func(meko_case.value)
    assert any("accepted by code" in e.label for e in at.expander)
    assert "W3-" not in repr(_shown(at))


def test_held_out_inputs_change_nothing_the_reading_aids_show(
    runs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _copy(runs, tmp_path / "runs")
    _scramble_held_out(target)
    shown = []
    for directory in (runs, target):
        at = _app(directory, monkeypatch)
        at.toggle(key="queue-recognised").set_value(True).run()
        at.toggle(key="queue-truth").set_value(True).run()
        shown.append(_shown(at))
    assert shown[0]["text"]
    assert shown[0] == shown[1]
