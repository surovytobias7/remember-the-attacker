"""The demo's recording from live Meko (``rta.ui.live_run``): every number on its screens against the two
committed files and against docs/three-decisions.md, the portal's pictures, and the way through the app. No
Meko, no model. The app tests need the ui extra and are skipped without it."""

from __future__ import annotations

import asyncio
import copy
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from rta.eval import three_decisions as P
from rta.ui import live_run as R
from rta.ui import live_run_app
from rta.ui import two_detectors as T
from rta.ui.runs import prepare
from tests.test_ui_tabs import _in_sight, _press
from tests.test_ui_whatif import _app, _tab

DATA = json.loads(P.DATA.read_text("utf-8"))
RUN = json.loads(P.RUN.read_text("utf-8"))
LINE = {x["event_id"]: x for x in DATA["trace"]}
MAIN = {R.CATCH: P.CATCH, R.FORGED: P.FORGED, R.MISS: P.MISS}
PAGE = dict(zip(R.STEPS, P.PAGE.read_text("utf-8").split("\n## ")[1:4], strict=True))


@pytest.fixture(scope="module")
def shown() -> R.Recording:
    return R.load()


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("live-runs")
    asyncio.run(prepare(directory, 105))
    return directory


def _at(event_id: str) -> datetime:
    return datetime.fromisoformat(DATA["events"][event_id]["ts"])


def _minutes(a: str, b: str) -> int:
    return int((_at(b) - _at(a)).total_seconds() // 60)


# ----- the numbers -----------------------------------------------------------------------------------


@pytest.mark.parametrize("step", R.STEPS)
def test_a_screen_is_the_traces_decision(step: str, shown: R.Recording) -> None:
    x, d = LINE[MAIN[step]], shown.decisions[step]
    assert d.result == f"{ {'block': 'Blocked', 'step_up': 'Step-up'}[x['action']] }, score {x['score']}"
    assert x["run_id"].endswith(d.detector.lower().replace(" ", "-"))
    patterns = [m for m in x["memories_used"] if m["pack"] == "patterns"]
    assert [(a.memory_id, a.score, a.accepted) for a in d.answers] == [
        (m["memory_id"], m["score"], m["verified"]) for m in patterns
    ]
    for a, m in zip(d.answers, patterns, strict=True):
        assert a.name == (
            "the forgery" if m["why"] == "unsigned" else f"pattern {m['pattern_id'][-1]}, signed"
        )
        assert a.verdict.startswith("accepted" if m["verified"] else "rejected")
        steps, channels = m["matched_steps"], m["matched_channels"]
        counts = [str(steps), str(channels)] if m["why"] in ("follows_its_steps", "too_few") else []
        assert re.findall(r"\d+", a.verdict) == counts
    others = sum(m["pack"] == "signals" for m in x["memories_used"])
    assert re.findall(r"\d+", d.signals) == [str(others)]
    risks = {o["channel"]: o["risk"] for o in x["observations"] if o["risk"]}
    assert dict(re.findall(r"(\w+) (\d+)", d.evidence)) == {k: str(v) for k, v in risks.items()}


@pytest.mark.parametrize("step", R.STEPS)
def test_a_story_is_the_customers_events(step: str, shown: R.Recording) -> None:
    story = shown.decisions[step].story
    assert len(story) == len(P.STORY[step])
    for event_id, m in zip(P.STORY[step], story, strict=True):
        event = DATA["events"][event_id]
        assert m.at == f"{_at(event_id):%d %b %H:%M}"
        amount = [f"{event['amount_eur']:,.2f}"] if "amount_eur" in event else []
        assert re.findall(r"[\d,.]*\d", m.what) == amount
        x = LINE.get(event_id)
        assert m.decided == (f"{x['action'].replace('_', '-')}, {x['score']}" if x else "")
        assert m.main == (event_id == MAIN[step])


def test_what_a_screen_says_is_counted_from_the_files(shown: R.Recording) -> None:
    def numbers(text: str) -> list[int]:
        return [int(n) for n in re.findall(r"\d+", text)]

    caught = next(c for c in RUN["catches"] if c["event_id"] == P.CATCH)
    cutoff = LINE[P.CATCH]["decision_record"]["cutoff"]
    d = shown.decisions
    assert numbers(d[R.CATCH].says) == [2, 1, caught["scores"]["without_meko"], cutoff]
    assert numbers(d[R.CATCH].label) == [_minutes(P.CATCH, "ev-01546")]
    assert numbers(d[R.FORGED].says) == [3, RUN["planted"]["score_if_signed"]]
    assert numbers(d[R.FORGED].label) == []
    first = next(m for m in LINE[P.MISS]["memories_used"] if m["pack"] == "patterns")
    assert numbers(d[R.MISS].says) == [
        2, cutoff - LINE[P.MISS]["score"], first["matched_steps"], first["matched_channels"], 4, 3,
        LINE[P.LATE]["score"], _minutes(P.HARM, P.LATE),
    ]  # fmt: skip
    assert numbers(d[R.MISS].label) == [_minutes(P.MISS, P.HARM)]
    assert numbers(shown.who) == [1, RUN["returned"]["patterns_confirmed"], 2, 3]
    assert numbers(shown.status) == [24, 2026, 100]
    assert RUN["started"].startswith("2026-12-24")
    assert RUN["run_id"].startswith("second-100-")

    def caught_by(row: str) -> int:
        return sum(c[row] is not None for c in RUN["campaigns"])

    flagged = RUN["genuine_flagged"]
    assert numbers(shown.limits[0]) == [
        2, caught_by("this_run"), len(RUN["campaigns"]), caught_by("without_meko"), caught_by("no_rebuild"),
        flagged["this_run"], RUN["genuine_customers"], flagged["without_meko"],
    ]  # fmt: skip
    planted = RUN["planted"]
    searches = planted["searches"] + 1  # and the last one, counted apart
    came_back = planted["came_back"] + sum(row["planted"] for row in planted["last_search"])
    assert numbers(shown.limits[1]) == [came_back, searches]
    assert f"in {came_back} of {searches} searches" in (P.DOCS / "live-second-detector.md").read_text("utf-8")
    assert [numbers(line) for line in shown.limits[2:]] == [[2], [], [2, 1], [], []]  # detectors' names only
    assert {c["playbook"] for c in RUN["campaigns"] if c["this_run"]} == {"A5"}
    assert "a help-desk reset" in shown.limits[2]
    assert numbers(shown.world) == [100]


def test_what_only_the_evaluator_knows_is_marked(shown: R.Recording) -> None:
    """The label stands under "Evaluator's view" on every screen; elsewhere the words carry the mark."""
    for d in shown.decisions.values():
        for text in (
            d.says,
            d.evidence,
            d.signals,
            *(m.what for m in d.story),
            *(a.verdict for a in d.answers),
        ):
            if re.search(r"genuine|harm|lockout|\blocked|first transfer|SIM swap|help-desk", text):
                assert "evaluator's view" in text, text


@pytest.mark.parametrize("step", R.STEPS)
def test_the_page_on_the_same_decisions_says_the_same(step: str, shown: R.Recording) -> None:
    page, d = PAGE[step], shown.decisions[step]
    assert MAIN[step] in page
    assert f"**{d.result.replace('Blocked, score', 'Score').replace('Step-up, score', 'Score')}: " in page
    for a in d.answers:
        assert f"| {a.score:.3f} |" in page
    assert ", ".join(d.evidence.removeprefix("Risk by channel: ").split(" · ")) in page
    if step != R.FORGED:  # the page gives no hours there
        assert all(m.at[-5:] in page for m in d.story[:-1])


def test_a_record_that_does_not_carry_the_words_is_refused() -> None:
    for change in ("score", "run"):
        data, run = copy.deepcopy(DATA), copy.deepcopy(RUN)
        if change == "score":
            data["trace"][0]["score"] = 60
        else:
            run["run_id"] = "second-100-another"
        with pytest.raises(P.PageError):
            R.recording(data, run)


def test_nothing_private_is_on_the_screens(shown: R.Recording) -> None:
    text = repr(shown)
    assert not re.search(r"@|/home/|api[_-]?key|conversation", text, re.IGNORECASE)
    assert not re.search(r"\bC\d{4}\b", text)  # a customer's number is not in what Meko holds


# ----- the pictures ----------------------------------------------------------------------------------


@pytest.mark.parametrize("step", R.PICTURES)
def test_a_picture_is_cut_only_where_a_torn_edge_marks_it(step: str) -> None:
    image = pytest.importorskip("PIL.Image")
    name, rows = R.PICTURES[step]
    with image.open(P.DOCS / "images" / name) as opened:
        whole = opened.convert("RGB")
    ground = whole.getpixel((2, 2))
    for y in {y for cut in rows for y in cut} - {whole.height}:
        line = whole.crop((0, y, whole.width, y + 1))
        assert line.getcolors() == [(whole.width, ground)], y
    pytest.importorskip("streamlit")
    assert live_run_app.picture(name, rows).startswith(b"\x89PNG")


# ----- the app ---------------------------------------------------------------------------------------


def _switch(at: Any, to: str) -> None:
    at.session_state[live_run_app.SOURCE] = to
    at.run()
    assert not at.exception, [e.value for e in at.exception]


def _live(at: Any) -> str:
    text = _in_sight(at)
    for once in ("not a result", "recorded on live Meko, 24 December 2026", "fixed rules", "in one process"):
        assert len(re.findall(once, text, re.IGNORECASE)) == 1, once
    assert "FakeMeko" not in text  # the stand-in has no part in this
    assert not at.sidebar.selectbox
    assert "This recording is from world 100, in a variant" in text
    return text


def test_the_way_through_the_recording(
    runs: Path, shown: R.Recording, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _app(runs, monkeypatch, 105, T.TAB)
    assert at.sidebar.selectbox
    assert [b.label for b in _tab(at, T.TAB).button] == [T.START]
    _switch(at, R.LIVE)
    for step in R.STEPS:
        text, d = _live(at), shown.decisions[step]
        assert [b.label for b in _tab(at, T.TAB).button] == [R.NEXT[step]]
        for said in (shown.who, d.says, d.evidence, d.signals):
            assert said in text
        assert d.result in text
        assert d.label in text
        (code,) = _tab(at, T.TAB).code
        assert code.value == d.record
        _press(at, R.NEXT[step])
    assert shown.decisions[R.CATCH].says in _live(at)  # round again
    # Another tab says what it is itself, and the replay is where it was.
    at.session_state["tab"] = "One attack, step by step"
    at.run()
    assert "recorded on live Meko" not in _in_sight(at)
    assert at.sidebar.selectbox[0].value == 105
    at.session_state["tab"] = T.TAB
    at.run()
    _live(at)
    _switch(at, R.TRY)
    assert [b.label for b in _tab(at, T.TAB).button] == [T.START]
    assert "FakeMeko" in _in_sight(at)


def test_without_the_files_the_replay_stays(
    runs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    load = R.load

    def gone() -> R.Recording:
        return load(tmp_path / "none.json")

    monkeypatch.setattr(live_run_app.R, "load", gone)
    at = _app(runs, monkeypatch, 105, T.TAB)
    _switch(at, R.LIVE)
    assert "cannot be shown" in at.error[0].value
    assert [b.label for b in _tab(at, T.TAB).button] == [T.START]
