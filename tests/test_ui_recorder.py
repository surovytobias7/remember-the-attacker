"""The video's recorder (``scripts/record_demo.py``) finds the demo as it is: its buttons, the places it
films and the words behind the spoken figures, on development world 105 (rules agents, FakeMeko). The app is
driven as the recorder drives it, but without a browser. Needs the ui extra and is skipped without it.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from rta.ui.runs import prepare
from tests.test_ui_whatif import _app
from tests.test_video_script import R


def _words(block: Any) -> list[str]:
    """What a part of the app shows, in the page's order, without its Markdown and HTML."""
    tab = getattr(block, "type", "") == "tab"
    out = ["" if tab else str(getattr(block, "label", None) or "")]
    children = getattr(block, "children", None)
    if children is not None:  # the names of all tabs stand above the tabs
        out += [c.label for c in children.values() if getattr(c, "type", "") == "tab"]
        return out + [w for child in children.values() for w in _words(child)]
    if getattr(block, "type", "") == "plotly_chart":  # the notes in a chart are text on the page too
        notes = json.loads(block.proto.spec)["layout"].get("annotations", [])
        return [str(note.get("text", "")) for note in notes]
    value = getattr(block, "value", None)
    if hasattr(value, "to_csv"):
        value = value.to_csv(sep=" ")
    return [*out, str(value or "")]


def _page(at: Any) -> str:
    """The sidebar and then the page, as one line of text."""
    text = " ".join(w for part in (at.sidebar, at.main) for w in _words(part))
    text = re.sub(r"</?(div|p)\b[^>]*>|<br>", " ", text)
    text = re.sub(r"<[^>]+>|[*`\\#]", "", text)
    return re.sub(r"\s+", " ", f" {text} ")


def _missing(page: str, places: dict[str, dict[str, Any]]) -> list[str]:
    """The places that the recorder would not find: it looks for a text after other texts."""
    out = []
    for name, wanted in places.items():
        start = 0
        for text in (*wanted["after"], wanted["text"]):
            found = page.find(text, start)
            if found < 0:
                out.append(f"{name}: {text!r}")
                break
            start = found + len(text)
    return out


def _press(at: Any, label: str) -> None:
    (button,) = [b for b in at.main.button if b.label == label]
    button.click().run()
    assert not at.exception, [e.value for e in at.exception]


def test_the_recorder_finds_its_places_buttons_and_figures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("streamlit")
    asyncio.run(prepare(tmp_path, R.SEED))
    at = _app(tmp_path, monkeypatch, R.SEED)
    assert [t.label for t in at.tabs].count(R.ATTACK_TAB) == 1
    (more,) = [t for t in at.tabs if t.label == R.MORE_TAB]
    (meko,) = [t for t in more.tabs if t.label == R.MEKO_TAB]
    (fold,) = [e for e in meko.expander if e.label == R.LEARNED_FOLD]
    assert not _missing(" ".join(_words(fold)), {"learned": R.MEKO["learned"]})

    (attack,) = [t for t in at.tabs if t.label == R.ATTACK_TAB]
    (rest,) = [e for e in attack.expander if e.label == R.REST_FOLD]
    assert not rest.proto.expanded  # the recorder opens it
    assert not _missing(" ".join(_words(rest)), {"story": R.FIRST["story"], **R.TRACE})

    opened = _page(at)
    pages = {"first screen": opened, "wide": opened, "trace": opened, "meko": opened}
    (picker,) = [s for s in at.selectbox if R.PICKER in s.label]
    (easy,) = [n for n, title in enumerate(picker.options) if R.EASY_CASE in title]
    picker.select_index(easy).run()
    pages["easy case"] = _page(at)
    _press(at, R.TEACH)
    pages["what-if"] = _page(at)
    _press(at, R.CONFIRM)
    pages["taught"] = _page(at)

    places = {
        "first screen": R.FIRST,
        "wide": R.WIDE,
        "trace": R.WHY_BLOCKED,
        "easy case": R.EASY,
        "what-if": R.WHAT_IF,
        "taught": R.TAUGHT,
        "meko": R.MEKO,
    }
    assert places.keys() == pages.keys()
    assert {view: gone for view in places if (gone := _missing(pages[view], places[view]))} == {}
    figures = [(view, text) for _, _, view, texts in R.FIGURES if view in pages for text in texts]
    assert {view for view, _ in figures} == set(pages)
    assert [(view, text) for view, text in figures if text not in pages[view]] == []


def test_the_script_names_the_buttons_and_the_folds_that_the_recorder_presses() -> None:
    script = re.sub(r"\s+", " ", R.SCRIPT.read_text(encoding="utf-8"))
    for pressed in (
        f"**{R.TEACH}**",
        f"**{R.CONFIRM}**",
        f'"{R.REST_FOLD}"',
        f'"{R.LEARNED_FOLD}"',
        f'"{R.PICKER}"',
    ):
        assert pressed in script


def test_each_press_has_a_visible_down_frame_and_changes_the_page():
    from collections import Counter

    pytest.importorskip("PIL")
    from scripts import demo_cut as cut
    from scripts.demo_motion import DOWN, Film

    class ClickLog(Film):
        def __init__(self):
            self.presses = []

        def page(self, view, name, rect, press=None, age=-1, **_kwargs):
            if press and age >= DOWN:
                self.presses.append(press)
            return name

        def portal(self, view, t):
            return view

    film = ClickLog()
    pending = None
    for _, view, elapsed, t in cut.samples(cut.cues(), "video"):
        if 40 <= t < 183:
            before = len(film.presses)
            page = film.picture(view, elapsed)
            if len(film.presses) > before:
                pending = film.presses[-1]
            elif pending:
                assert page == pending
                pending = None
    assert pending is None
    expected = [name for steps in cut.STEPS.values() for name, click, _ in steps if click]
    assert list(dict.fromkeys(film.presses)) == expected
    assert min(Counter(film.presses).values()) >= 7
