"""The Meko context tab's "What the system learned" section (``rta.ui.learning``) on real replays
of development world 100 (rules agents, FakeMeko), and (with the ui extra) the section in the app."""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from rta.ui import data as D
from rta.ui import learning as L
from rta.ui import meko as M
from rta.ui.runs import prepare
from tests.test_ui import _app, _copy, _rendered, _scramble_held_out
from tests.test_ui_guide import EVALUATOR_ONLY, FORBIDDEN

SEED = 100


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("learning-runs")
    asyncio.run(prepare(directory, SEED))
    return directory


@pytest.fixture(scope="module")
def meko(runs: Path) -> dict[str, M.MekoRun]:
    return M.load_meko(runs, SEED)


def _views(meko: dict[str, M.MekoRun]) -> list:
    cards = meko[D.ON].cards
    return [cards, [L.story(c) for c in cards], L.featured(cards)]


def test_the_learning_layer_imports_no_ui_library() -> None:
    code = (
        "import sys, rta.ui.learning; "
        "bad = [m for m in ('streamlit', 'plotly') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603


def test_every_confirmed_pattern_has_its_card_and_its_shown_uses(meko: dict[str, M.MekoRun]) -> None:
    on = meko[D.ON]
    assert [c.pattern_id for c in on.cards] == list(on.run.pattern_feed)
    assert meko[D.OFF].cards == ()  # memory off learns nothing, so it writes nothing down
    for card in on.cards:
        assert card.stored
        assert card.feed_id == on.run.pattern_feed[card.pattern_id]
        assert card.sha256 == hashlib.sha256(card.text.encode()).hexdigest()
        assert card.confirmed_events > 0
        counted = [
            t
            for t in on.run.traces
            if card.pattern_id in {m["pattern_id"] for m in t["guard"]["pattern_matches"]}
        ]
        assert [u.case_id for u in card.uses] == list(dict.fromkeys(t["case_id"] for t in counted))
        for use in card.uses:
            assert use.ts > card.confirmed_at
            first = next(t for t in counted if t["case_id"] == use.case_id)
            assert use.event_id == first["event_id"]
            assert (use.action, use.score) == (first["action"], first["score"])
            refs = [r for t in counted if t["case_id"] == use.case_id for r in L.card_refs(t)]
            assert use.returned == any(r.returned for r in refs if r.pattern_id == card.pattern_id)


def test_the_story_is_confirmed_written_used_in_the_arms_view(runs: Path, meko: dict[str, M.MekoRun]) -> None:
    show = D.pick_showcase(D.load_demo(runs, SEED))
    assert show is not None
    on = meko[D.ON]
    card = L.featured(on.cards, show.pattern_id)
    assert card is not None
    assert card.pattern_id == show.pattern_id
    case_id = M.first_flag_case(on, [show.flag.event_id])
    steps = L.story(card, case_id)
    assert [s.title[0] for s in steps] == ["1", "2", "3"]
    assert card.feed_id in steps[0].text
    assert card.filename in steps[1].text
    assert str(case_id) in steps[2].text  # the case the first tab's story is about
    text = " ".join(s.text for s in steps) + L.CARD_NOTE + " ".join(c.text for c in on.cards)
    assert not EVALUATOR_ONLY.search(text), text
    assert not any(f in text.lower() for f in FORBIDDEN)


def test_a_card_nobody_used_or_that_was_not_stored_says_so(meko: dict[str, M.MekoRun]) -> None:
    card = dataclasses.replace(meko[D.ON].cards[0], uses=(), state="degraded")
    steps = L.story(card)
    assert "was not stored (degraded)" in steps[1].text
    assert steps[2].title == "3 · No later case matched it yet"
    assert L.featured(()) is None
    assert L.featured([card, meko[D.ON].cards[1]]) == meko[D.ON].cards[1]  # one with a use first


def test_held_out_inputs_change_no_card_and_no_use(
    runs: Path, meko: dict[str, M.MekoRun], tmp_path: Path
) -> None:
    target = _copy(runs, tmp_path / "runs")
    assert _scramble_held_out(target) > 100
    shown = {t["event_id"] for t in meko[D.ON].run.traces}
    directory = D.run_directory(target, SEED, D.ON)
    lines = [json.loads(line) for line in (directory / "trace.jsonl").read_text("utf-8").splitlines()]
    held = [t for t in lines if t["event_id"] not in shown]
    assert held
    for t in held:
        t["pattern_cards"] = [
            {"pattern_id": "pattern-1", "filename": "scrambled.md", "sha256": "0" * 64, "returned": True}
        ]
    (directory / "trace.jsonl").write_text("".join(json.dumps(t) + "\n" for t in lines), "utf-8")
    summary = json.loads((directory / "summary.json").read_text("utf-8"))
    block = summary["stats"]["pattern_cards"]
    block.update(updates_citing=9999, updates_returned=9999)
    late = {**block["cards"][0], "pattern_id": "pattern-99", "confirmed_at": "2026-11-29T00:00:00Z"}
    block["cards"].append(late)  # a confirmation after the last shown event
    (directory / "summary.json").write_text(json.dumps(summary), "utf-8")
    assert _views(M.load_meko(target, SEED)) == _views(meko)


def test_an_update_names_its_cards(meko: dict[str, M.MekoRun]) -> None:
    on = meko[D.ON]
    updates = [u for c in M.case_ids(on) for u in M.case_context(on, c).updates]
    named = [u for u in updates if u.cards]
    assert {r.returned for u in named for r in u.cards} == {True, False}
    for update in named:
        for ref in update.cards:
            text = L.card_ref_text(ref)
            assert ref.filename in text
            assert ref.sha256 in text
            assert ("did not return it" in text) is not ref.returned
    assert not [u for c in M.case_ids(meko[D.OFF]) for u in M.case_context(meko[D.OFF], c).updates if u.cards]


def test_the_section_opens_the_meko_tab(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch)
    text = repr(_rendered(at))
    for expected in (
        "What the system learned, and who confirmed it",
        "1 · An analyst confirmed it",
        "2 · The system wrote it down",
        "3 · A later case matched it",
        "pattern-1.md",
        "What a reviewer should check",
        "Explanation only: a card changes no score",
        "**Pattern card.** `pattern-1.md`",  # on the showcase case's updates
    ):
        assert expected in text, expected
    assert "# Pattern card" not in text.replace("##### Pattern card", "")  # headings fit the panel
    assert text.index("What the system learned") < text.index("How Meko is used")
