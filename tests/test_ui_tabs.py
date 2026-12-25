"""The demo's five tabs and the five inside "More": what the page's address, the line under the title and
the sidebar say for each. Development worlds 105 and 100, rules agents, FakeMeko. Needs the ui extra and is
skipped without it."""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from rta.ui import data as D
from rta.ui import investigator as I
from rta.ui import two_banks as B
from rta.ui import two_detectors as T
from rta.ui.runs import prepare
from tests.test_ui_whatif import _app, _tab

FIVE = ("Why Meko?", "Two banks", "Ask why", "One attack, step by step", "More")
INNER = ("Memory on vs off", "Analyst queue", "What memory learned", "Meko context")
PLACES = (*FIVE[:4], *INNER)


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("tab-runs")
    for seed in (100, 105):
        asyncio.run(prepare(directory, seed))
    return directory


def _open(at: Any) -> str:
    """The open tab, or the open one inside "More"."""
    tab = at.session_state["tab"]
    return at.session_state["more"] if tab == "More" else tab


def _address(at: Any) -> dict[str, str]:
    """The names in the page's address. The test's own are texts, the app's are lists of one."""
    found = {name: at.query_params[name] for name in at.query_params}
    return {name: value[0] if isinstance(value, list) else value for name, value in found.items()}


def _go(at: Any, place: str) -> None:
    """What a click on the tab does."""
    if place in INNER:
        at.session_state["more"] = place
    at.session_state["tab"] = "More" if place in INNER else place
    at.run()
    assert not at.exception, [e.value for e in at.exception]


def _press(at: Any, label: str) -> None:
    (button,) = [b for b in at.main.button if b.label == label]
    button.click().run()
    assert not at.exception, [e.value for e in at.exception]


def _in_sight(at: Any) -> str:
    """The words of the open tab and above it, without its closed folds and the other tabs."""

    def walk(block: Any) -> list[str]:
        kind = getattr(block, "type", "")
        if kind == "expander" and not block.proto.expanded:
            return [block.label]
        if kind == "tab" and block.label not in ("More" if place in INNER else place, place):
            return []
        children = getattr(block, "children", None)
        if children is not None:
            return [w for child in children.values() for w in walk(child)]
        value = getattr(block, "value", None)
        return [] if value is None or "<style>" in str(value) else [str(value)]

    place = _open(at)
    return "\n".join((*walk(at.sidebar), *walk(at.main)))


def test_the_tabs_and_the_addresses_that_open_them(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(sys, "argv", ["app.py", "--runs", str(runs), "--seed", "105"])

    def visit(**address: str) -> Any:
        at = AppTest.from_file(str(Path(D.__file__).with_name("app.py")), default_timeout=120)
        for name, value in address.items():
            at.query_params[name] = value
        at.run()
        assert not at.exception, [e.value for e in at.exception]
        return at

    at = visit()
    assert _open(at) == T.TAB == FIVE[0]
    assert not _address(at)  # a plain address stays plain
    assert sorted(t.label for t in at.tabs) == sorted((*FIVE, *INNER))
    assert [t.label for t in _tab(at, "More").tabs] == list(INNER)
    for place in PLACES:
        at = visit(tab=place, world="100")
        assert _open(at) == place
        if place != FIVE[0]:  # the page opens on it, so its address needs no name
            assert _address(at)["tab"] == ("More" if place in INNER else place)
        assert _address(at)["world"] == "100"
    # The address follows the tabs, and what it says after a click opens the same place again.
    _go(at, "Analyst queue")
    assert _address(at) == {"tab": "More", "more": "Analyst queue", "world": "100"}
    assert _open(visit(tab="More", more="Analyst queue")) == "Analyst queue"
    _go(at, FIVE[0])
    assert _address(at) == {"world": "100"}
    assert _open(visit(tab="no such tab", more="nor this")) == FIVE[0]


def test_the_sidebar_shows_only_what_counts_in_the_open_tab(
    runs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _app(runs, monkeypatch, 105)
    for place in PLACES:
        _go(at, place)
        assert bool(at.sidebar.selectbox) == (place not in (B.TAB, I.TAB)), place
        assert bool(at.sidebar.toggle) == (place in (FIVE[3], *INNER[:3])), place
        if place in (T.TAB, B.TAB, I.TAB):  # one tab, one story, one button
            assert not [b for b in at.main.button if b.key.startswith("lesson-")]
    # The world and a switch stay as they are while another tab does not show them.
    _go(at, FIVE[3])
    at.selectbox(key="world").set_value(100).run()
    at.sidebar.toggle(key="confirmation-100-confirmed-1").set_value(False).run()
    assert "without confirmed-1" in at.warning[0].value
    for place in (B.TAB, I.TAB, T.TAB):
        _go(at, place)
        assert "without confirmed-1" not in _in_sight(at)
    _go(at, FIVE[3])
    assert at.selectbox(key="world").value == 100
    assert [t.value for t in at.sidebar.toggle] == [False, True, True]
    assert "without confirmed-1" in at.warning[0].value


def test_each_caveat_is_said_once_on_a_screen(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)

    def once(*more: str) -> None:
        text = _in_sight(at)
        # A recorded session says FakeMeko in its own words, whichever is shown first and however often.
        stand_in = [] if _open(at) == I.TAB else ["FakeMeko"]
        assert "FakeMeko" in text
        for caveat in ("not a result", *stand_in, *more):
            assert len(re.findall(caveat, text, re.IGNORECASE)) == 1, (_open(at), caveat)

    for place in PLACES:
        _go(at, place)
        once("wave 3( of the attacks is)? not shown")
    _go(at, T.TAB)
    for button in (T.START, T.PLANT):
        _press(at, button)
        once()
    _go(at, B.TAB)
    for button in (B.START, B.WITHDRAW, f"Release {B.chosen(B.tell().reviewed)[1].customer}", B.CONFIRM):
        _press(at, button)
        once()
    _go(at, FIVE[3])
    for button in ("Teach the detector yourself", "Confirm this attack"):
        _press(at, button)
        once()


def test_the_lesson_opens_the_tab_that_shows_its_result(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its button stands above the tabs inside "More" too."""
    at = _app(runs, monkeypatch, 105, "Analyst queue")
    _press(at, "Teach the detector yourself")
    assert _open(at) == "One attack, step by step"
    _go(at, "Analyst queue")
    _press(at, "Confirm this attack")
    assert _open(at) == "Analyst queue"  # the viewer stays in the tab that they are in
