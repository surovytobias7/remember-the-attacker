"""The demo's tab "Ask why": the recorded sessions in the app. No model is called. Needs the ui extra."""

from __future__ import annotations

import asyncio
from html import escape
from pathlib import Path

import pytest

from rta.investigate import agent, recorded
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
    for number, session in recorded.recorded().items():
        if number > 1:
            at.segmented_control(key="ask-question").set_value(number).run()
        shown = _words(_tab(at))
        assert I.plain_markdown(session["question"]["text"]) in shown
        assert "A recorded session, not a live one." in shown
        assert "FakeMeko, development world 105. No model runs here." in shown
        for claim in session["answer"]["claims"]:
            assert escape(I._plain(claim["text"])) in shown
        for lookup in session["lookups"]:
            assert escape(lookup["note"]) in shown
        assert f"{len(session['answer']['claims'])} statements give only ids that came back." in shown
        assert "not that it is true" in shown
        for name, text in recorded.READING[number].items():
            assert f"**{name}.** {text}" in shown

        # The alert opens with the decision that the investigator read.
        event = session["question"]["event_id"]
        at.toggle(key="ask-alert").set_value(True).run()
        tab = _tab(at)
        case = session["lookups"][0]["items"][0]["found"]["text"]
        assert event in tab.toggle[0].label
        score, action = (m.value for m in tab.metric)
        assert f"score {score} of 100" in case
        assert case.startswith(action.split()[-1].upper())
        at.toggle(key="ask-alert").set_value(False).run()


def test_on_another_world_the_tab_links_to_the_sessions_world(runs, monkeypatch):
    tab = _tab(_app(runs, monkeypatch, 100))
    assert not tab.toggle
    assert "[open that world](?world=105)" in _words(tab)


def test_a_damaged_session_leaves_the_rest_of_the_demo(runs, monkeypatch, tmp_path):
    monkeypatch.setattr(recorded, "FOLDER", tmp_path)
    (tmp_path / "ask-1-a.json").write_text("{}", "utf-8")
    at = _app(runs, monkeypatch, 105)
    assert "cannot be shown" in _tab(at).error[0].value
    assert D.DEFAULT_SEED == 105
    assert len(at.tabs[0].markdown) > 2
