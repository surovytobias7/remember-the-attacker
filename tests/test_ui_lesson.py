"""The demo's lesson (``rta.ui.lesson``): the viewer confirms an earlier attack and sees what it changes,
on development worlds 105 and 100 (rules agents, FakeMeko). The app tests need the ui extra and are skipped
without it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from pathlib import Path

import pytest

from rta.ui import data as D
from rta.ui import lesson as L
from rta.ui import whatif as W
from rta.ui.runs import prepare
from rta.world import generate, write_world
from tests.test_ui import _rendered
from tests.test_ui_guide import EVALUATOR_ONLY, FORBIDDEN
from tests.test_ui_whatif import CONFIRMATIONS, SEEDS, _app, _tab


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("lesson-runs")
    for seed in SEEDS:
        asyncio.run(prepare(directory, seed))
    return directory


@pytest.fixture(scope="module")
def demos(runs: Path) -> dict[int, D.Demo]:
    return {seed: D.load_demo(runs, seed) for seed in SEEDS}


def _campaign(demo: D.Demo, campaign_id: str) -> D.Campaign:
    return next(c for c in demo.world.campaigns if c.campaign_id == campaign_id)


def test_the_words_of_the_lesson(demos: dict[int, D.Demo]) -> None:
    demo = demos[105]
    wi = asyncio.run(W.what_if(demo, ("confirmed-2",)))
    assert L.before(wi) == (
        "**You are the analyst.** An attack on customer C0010 began on Sun 8 Nov (7 steps, €4,543 "
        "transferred), and nobody told the detector. Confirm it and watch the result."
    )
    assert L.confirm_label(wi.withheld) == "Confirm this attack"
    assert L.after(wi, _campaign(demo, "W2-05")) == (
        "**You taught the detector.** Without your confirmation, the attack in the chart: never flagged. "
        "With it: blocked 13 min before the cash-out (evaluator's view)."
    )
    # An attack that did not need it.
    assert L.after(wi, _campaign(demo, "W2-06")) == (
        "**You taught the detector.** The attack in the chart: blocked 12 min before the cash-out, with your "
        "confirmation and without it (evaluator's view)."
    )
    two = dataclasses.replace(wi, withheld=demo.world.feed[:2])
    assert L.before(two) == (
        "**You are the analyst.** Nobody told the detector of 2 earlier attacks: confirmed-1 (customer "
        "C0009) and confirmed-2 (customer C0010). Confirm them and watch the result."
    )
    assert L.confirm_label(two.withheld) == "Confirm these 2 attacks"


def test_an_attack_that_moved_no_money_has_words_too(demos: dict[int, D.Demo]) -> None:
    world = demos[105].world
    item = dataclasses.replace(world.feed[1], event_ids=world.feed[1].event_ids[:3])
    assert (
        L.earlier_attack(world, item)
        == "An attack on customer C0010 began on Sun 8 Nov (3 steps, no transfer)"
    )


def test_an_attack_over_midnight_is_dated_by_its_beginning(tmp_path: Path) -> None:
    """World 107's confirmed-3 logs in on Thursday evening and transfers the money on Friday."""
    write_world(generate(107), tmp_path)
    world = D.load_world(tmp_path)
    item = next(f for f in world.feed if f.feed_id == "confirmed-3")
    transfers = [r["Time (UTC)"] for r in L.evidence(world, item) if "ransfer" in r["What happened"]]
    assert transfers
    assert all(t.startswith("Fri 13 Nov") for t in transfers)
    assert (
        L.earlier_attack(world, item)
        == "An attack on customer C0043 began on Thu 12 Nov (9 steps, €4,326 transferred)"
    )


@pytest.mark.parametrize("seed", SEEDS)
def test_the_analyst_sees_the_feed_items_events_only(seed: int, demos: dict[int, D.Demo]) -> None:
    world = demos[seed].world
    for item in world.feed:
        rows = L.evidence(world, item)
        events = [world.event_by_id[e] for e in item.event_ids]
        assert [r["What happened"] for r in rows] == [D.describe_event(e) for e in events]
        text = json.dumps(rows) + L.earlier_attack(world, item) + L.evidence_title(item)
        assert not EVALUATOR_ONLY.search(text)
        assert not any(f in text.lower() for f in FORBIDDEN)


# ----- the app (ui extra only) ---------------------------------------------------------------------


def _results(at) -> list[str]:
    """The two results over the chart, each with the name of its run."""
    return [m.value for m in _tab(at, "One attack, step by step").markdown[:2]]


def _buttons(at) -> list[str]:
    """The lesson's button, above the tabs; the second detector's tab has one of its own."""
    return [b.label for b in at.main.button if b.key.startswith("lesson-")]


def test_the_viewer_teaches_the_detector(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)
    opened = _rendered(at)
    assert _buttons(at) == [L.TEACH]  # one button, and the strong picture beside it
    off, on = _results(at)
    assert "Never flagged" in off
    assert "Blocked 13 min before the cash-out" in on
    # Another attack is in the chart: the lesson shows the one it is about.
    box = at.selectbox(key="campaign")
    box.select_index(next(i for i, title in enumerate(box.options) if title.startswith("W2-06"))).run()

    at.button(key="lesson-start").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.selectbox(key="campaign").value.campaign_id == "W2-05"
    assert _buttons(at) == ["Confirm this attack"]
    assert [t.value for t in at.sidebar.toggle] == [True, False, True]
    assert "You are the analyst" in at.warning[0].value
    assert "not a result" in at.warning[0].value
    assert "FakeMeko" in at.warning[0].value
    assert _results(at)[0] == off  # memory off stays where it is
    assert "without confirmed-2" in _results(at)[1]
    assert "Never flagged" in _results(at)[1]
    assert any(e.label == "The earlier attack, event by event (confirmed-2)" for e in at.expander)

    at.button(key="lesson-confirm").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert _buttons(at) == [L.AGAIN]
    assert not at.warning
    assert "You taught the detector" in at.success[0].value
    assert "not a result" in at.success[0].value
    assert "FakeMeko" in at.success[0].value
    assert _results(at) == [off, on]  # the block appears in place
    now = _rendered(at)
    assert now["charts"] == opened["charts"]  # the saved replays, as the page opened with them
    assert now["tables"] == opened["tables"]
    assert now["metrics"] == opened["metrics"]

    at.button(key="lesson-again").click().run()
    assert [t.value for t in at.sidebar.toggle] == [True, False, True]
    assert _buttons(at) == ["Confirm this attack"]
    at.sidebar.toggle(key="confirmation-105-confirmed-2").set_value(True).run()  # not by the button
    assert not at.success or "You taught" not in at.success[0].value
    assert _rendered(at) == opened


def test_several_attacks_are_confirmed_at_once(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)
    for feed_id in CONFIRMATIONS:
        at.session_state[f"confirmation-105-{feed_id}"] = False
    at.run()
    assert at.button(key="lesson-confirm").label == "Confirm these 3 attacks"
    at.button(key="lesson-confirm").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert all(t.value for t in at.sidebar.toggle)
    assert "Without your confirmations" in at.success[0].value
    at.selectbox(key="world").set_value(100).run()  # another world starts as it opens
    assert not at.exception, [e.value for e in at.exception]
    assert at.button(key="lesson-start").label == L.TEACH
    at.selectbox(key="world").set_value(105).run()
    assert at.button(key="lesson-start").label == L.TEACH
