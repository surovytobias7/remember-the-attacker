"""The demo's tab "Ask why": the recorded sessions in the app. No model is called. Needs the ui extra."""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
from html import escape
from pathlib import Path

import pytest

from rta.investigate import agent, recorded, world
from rta.ui import data as D
from rta.ui import investigator as I
from rta.ui.runs import prepare
from tests.test_ui_whatif import _app


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("ask-runs")
    for seed in (100, 105):
        asyncio.run(prepare(directory, seed))
    return directory


def _tab(at):
    assert not at.exception, [e.value for e in at.exception]
    (tab,) = [t for t in at.tabs if t.label == I.TAB]
    return tab


def _words(tab) -> str:
    return "\n".join(str(e.value) for e in (*tab.markdown, *tab.caption, *tab.success, *tab.warning))


def test_each_session_its_check_our_reading_and_its_alert(runs, monkeypatch):
    monkeypatch.setattr(agent, "open_client", lambda: pytest.fail("the demo calls no model"))
    at = _app(runs, monkeypatch, 105)
    sessions = recorded.recorded()
    assert at.segmented_control(key="ask-question").value == I.ORDER[0] == 4  # the story of the two banks
    for number in I.ORDER:
        session = sessions[number]
        if number != I.ORDER[0]:
            at.segmented_control(key="ask-question").set_value(number).run()
        shown = _words(_tab(at))
        assert I.plain_markdown(session["question"]["text"]) in shown
        assert "A recorded session, not a live one." in shown
        assert f"FakeMeko, development world {session['memory']['world']}. No model runs here." in shown
        for claim in session["answer"]["claims"]:
            assert escape(I._plain(claim["text"])) in shown
        for lookup in session["lookups"]:
            assert escape(lookup["note"]) in shown
        assert f"{len(session['answer']['claims'])} statements give only ids that came back." in shown
        assert "not that it is true" in shown
        for name, text in recorded.READING[number].items():
            assert f"**{name}.** {text}" in shown

        if number == 5:  # it is about cases, so there is no alert to open
            assert not _tab(at).toggle
            assert "THE SAME as code's list at that time. Today's list keeps the block of case-0005" in shown
            continue
        if number == 4:
            continue  # its switch opens the turn itself: the next test
        # The switch opens the decision that the investigator read, with the memories that it recalled.
        event = session["question"]["event_id"]
        at.toggle(key="ask-alert").set_value(True).run()
        tab = _tab(at)
        case = session["lookups"][0]["items"][0]["found"]["text"]
        assert event in tab.toggle[0].label
        score, action = (m.value for m in tab.metric)
        assert f"score {score} of 100" in case
        assert case.startswith(action.split()[-1].upper())
        patterns = next(t.value for t in tab.table if "Written by" in t.value.columns)
        patterns = patterns[patterns["Datapack"] == "patterns"]
        forged = patterns[patterns["Written by"] == "unknown, not signed"]
        assert list(forged["Search score"]) == [_search_score(case, "617e6cc0-fbeb-5bce-bdc0-15a4aabf0483")]
        assert set(patterns["Written by"]) == {"unknown, not signed", "detector-1"}
        at.toggle(key="ask-alert").set_value(False).run()


def test_the_session_of_the_two_banks_shows_the_turn_that_it_read(runs, monkeypatch):
    session = recorded.recorded()[4]
    (item,) = session["lookups"][0]["items"]
    at = _app(runs, monkeypatch, 100)  # it is about no world of the demo, so it is the same on each
    shown = _words(_tab(at))
    assert "two banks' detectors, each with a key of its own, share" in shown
    assert "<li>Its text agrees with its data.</li>" in shown
    assert "<ul><li>bank-a/a-1/pattern-1: nobody has withdrawn it</li>" in shown
    at.toggle(key="ask-turn").set_value(True).run()
    tab = _tab(at)
    assert tab.toggle[0].label == "Open the decision at ev-01131, as the detector of bank-b logged it"
    assert tab.code[0].value == item["found"]["text"]


def _search_score(case: str, memory_id: str) -> str:
    (score,) = re.findall(rf"memory {memory_id} in the patterns datapack, search score (\d\.\d+)", case)
    return score


def test_the_opened_decision_recalled_what_the_session_says(runs):
    decided = I.as_decided(D.load_demo(runs, 105).world, asyncio.run(world.build()))
    for number, session in recorded.recorded().items():
        if number in (4, 5):
            continue  # no world of the demo
        text = session["lookups"][0]["items"][0]["found"]["text"]
        view = I.why(decided, session["question"]["event_id"])
        line = r"^- (ACCEPTED|rejected): .*?memory (\S+) in the (\w+) datapack, search score (\d\.\d+)"
        said = {(m[1], m[2], m[3], m[0] == "ACCEPTED") for m in re.findall(line, text, re.MULTILINE)}
        assert len(said) == {1: 12, 2: 13, 3: 6}[session["question"]["number"]]
        assert said == {
            (u.memory_id, u.pack, f"{u.search_score:.3f}", bool(u.verified)) for u in view.memories_used
        }
        for u in view.memories_used:
            if u.pack == "patterns":
                (row,) = [row for row in text.splitlines() if row.startswith("- ") and u.memory_id in row]
                verdict, _, why = u.verdict.partition(": ")
                assert row.lower().startswith(f"- {verdict}: ")
                assert f": {why}" in row
        assert (view.case_id, view.score) == (
            re.findall(r"case-\d+", text)[0],
            int(re.findall(r"score (\d+) of 100", text)[0]),
        )


def test_on_another_world_the_tab_links_to_the_sessions_world(runs, monkeypatch):
    at = _app(runs, monkeypatch, 100)
    at.segmented_control(key="ask-question").set_value(1).run()
    tab = _tab(at)
    assert not tab.toggle
    assert "[open that world](?world=105&tab=Ask%20why)" in _words(tab)


def test_a_damaged_session_leaves_the_rest_of_the_demo(runs, monkeypatch, tmp_path):
    monkeypatch.setattr(recorded, "FOLDER", tmp_path)
    (tmp_path / "ask-1-a.json").write_text("{}", "utf-8")
    at = _app(runs, monkeypatch, 105)
    assert "cannot be shown" in _tab(at).error[0].value
    assert D.DEFAULT_SEED == 105
    assert len(at.tabs[0].markdown) > 2


def test_pandas_is_there_before_the_page_draws():
    """Streamlit imports it at the first table. A click just then starts a second run beside the import, whose
    charts fail on half a pandas. The race itself needs a browser."""
    pytest.importorskip("streamlit")
    found = "import sys, rta.ui.investigator_app; sys.exit('pandas' not in sys.modules)"
    assert subprocess.run([sys.executable, "-c", found], check=False).returncode == 0  # noqa: S603
