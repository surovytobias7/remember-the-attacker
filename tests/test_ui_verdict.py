"""The top of the tab "One attack, step by step": the result with and without memory, and why
(``rta.ui.verdict``), on development worlds 105 and 100 (rules agents, FakeMeko).

The app tests check what is in sight before any scrolling: the result and the chart come before every
control and fold, in both states of its tab, and no internal name is among their words. They need
the ui extra and are skipped without it.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from rta.ui import data as D
from rta.ui import verdict as V
from rta.ui.runs import prepare
from tests.test_ui_guide import EVALUATOR_ONLY, FORBIDDEN
from tests.test_ui_whatif import _app, _tab

SEEDS = (105, 100)
# The project's own names, which a stranger cannot know. The reason alone names the pattern, once and beside
# the confirmation it came from, because the other tabs and the documents call the same attack by it.
INTERNAL = re.compile(
    r"\barms?\b|\bshapes?\b|showcase|\bcase-\d|(?<!kept it as )\bpattern-\d|\bev-\d|\bW[123]-\d", re.I
)


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("verdict-runs")
    for seed in SEEDS:
        asyncio.run(prepare(directory, seed))
    return directory


@pytest.fixture(scope="module")
def demos(runs: Path) -> dict[int, D.Demo]:
    return {seed: D.load_demo(runs, seed) for seed in SEEDS}


def _told(demo: D.Demo, campaign_id: str) -> tuple[str, str, str]:
    campaign = next(c for c in demo.world.campaigns if c.campaign_id == campaign_id)
    off, on = (V.outcome_line(demo, arm, campaign) for arm in D.ARMS)
    return off, on, V.reason(demo, campaign)


@pytest.mark.parametrize(
    ("seed", "campaign_id", "off", "on", "why"),
    [
        (
            105,
            "W2-05",  # the demo's default: a recalled pattern
            "Never flagged",
            "Blocked 13 min before the cash-out",
            "11 days earlier an analyst had confirmed an attack that went through the same steps "
            "(confirmed-2), and memory kept it as pattern-2. At step 5 of 6 the score is 76 with memory and "
            "64 without; a hold or block needs 72.",
        ),
        (
            100,
            "W2-02",  # an exact identifier
            "Blocked only at the cash-out",
            "Blocked 59 min before the cash-out",
            "11 days earlier an analyst had confirmed an attack that used the same device (confirmed-1), and "
            "memory kept it as pattern-1. At step 3 of 8 the score is 76 with memory and 46 without; a hold "
            "or block needs 72.",
        ),
        (
            105,
            "W1-05",  # another case's signal
            "Held only at the cash-out",
            "Held 12 min before the cash-out",
            "Memory recalled a signal from another customer's case, and code accepted it. At step 6 of 8 the "
            "score is 74 with memory and 68 without; a hold or block needs 72.",
        ),
        (
            100,
            "W1-04",  # nothing from memory
            "Held only at the cash-out",
            "Held only at the cash-out",
            "Memory added nothing here: the agents' own signals were enough. At step 7 of 8 the score is 74 "
            "with memory and without; a hold or block needs 72.",
        ),
        (
            100,
            "W1-02",  # missed by both
            "Never flagged",
            "Never flagged",
            "The score peaks at 68 with memory and without; a hold or block needs 72.",
        ),
    ],
)
def test_the_result_and_its_reason(
    demos: dict[int, D.Demo], seed: int, campaign_id: str, off: str, on: str, why: str
) -> None:
    assert _told(demos[seed], campaign_id) == (off, on, why)


def test_the_step_ups_stand_under_the_result(demos: dict[int, D.Demo]) -> None:
    def lines(seed: int, campaign_id: str) -> list[str]:
        campaign = next(c for c in demos[seed].world.campaigns if c.campaign_id == campaign_id)
        return [V.step_ups(demos[seed], arm, campaign) for arm in D.ARMS]

    never = "5 of its 6 events got a step-up (one more proof asked)"
    assert lines(105, "W2-05") == [never, "3 step-ups before that"]
    assert lines(105, "W2-04") == ["No step-up before that"] * 2
    # Counted again from the decisions, for every attack and both runs.
    for demo in demos.values():
        for campaign in demo.world.campaigns:
            for arm in D.ARMS:
                actions = [demo.runs[arm].decision_by_event[e]["action"] for e in campaign.event_ids]
                flag = next((i for i, a in enumerate(actions) if a in D.FLAGS), None)
                asked = sum(a == "step_up" for a in actions[:flag])
                line = V.step_ups(demo, arm, campaign)
                assert line.startswith(str(asked) if asked else "No"), (campaign.campaign_id, arm, line)
                assert (" of its " in line) == (flag is None)


@pytest.mark.parametrize("seed", SEEDS)
def test_every_campaign_has_a_result_in_plain_words(demos: dict[int, D.Demo], seed: int) -> None:
    demo = demos[seed]
    for campaign in demo.world.campaigns:
        for arm in D.ARMS:
            side, line = D.arm_on_campaign(demo.runs[arm], campaign), V.outcome_line(demo, arm, campaign)
            assert (line == "Never flagged") == (side.first_flag is None)
            assert (" before the " in line) == (side.outcome == "before")
        why = V.reason(demo, campaign)
        assert not INTERNAL.search(why), why
        assert not EVALUATOR_ONLY.search(why), why
        assert not any(f in why.lower() for f in FORBIDDEN)


# ----- the app (ui extra only) ---------------------------------------------------------------------


def _walk(block) -> Iterator:
    """The elements of a block in the order they are on the page."""
    for child in block.children.values():
        if getattr(child, "children", None) is not None:
            yield child
            yield from _walk(child)
        else:
            yield child


def _kinds(block) -> list[str]:
    return [e.type for e in _walk(block)]


@pytest.mark.parametrize("seed", SEEDS)
def test_the_chart_comes_before_every_control_and_fold(
    seed: int, runs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    at = _app(runs, monkeypatch, seed)
    saved = _kinds(_tab(at, "One attack, step by step"))
    chart = saved.index("plotly_chart")
    results = [m.value for m in _tab(at, "One attack, step by step").markdown[:2]]
    assert "Blocked" in results[1]
    assert all("evaluator's view" in r for r in results)  # marked where it stands, not only under the chart
    for kind in ("selectbox", "metric", "expander", "subheader", "table", "select_slider"):
        assert chart < saved.index(kind), kind
    assert "button" not in saved  # the one button is under the title, above the tabs
    folds = _tab(at, "One attack, step by step").expander[:2]  # why this case, and the introduction
    assert not any(e.proto.expanded for e in folds)
    # Without a confirmation the same things stand in the same places down to the picker.
    at.button(key="lesson-start").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert all("evaluator's view" in m.value for m in _tab(at, "One attack, step by step").markdown[:2])
    whatif = _kinds(_tab(at, "One attack, step by step"))
    assert whatif[: whatif.index("selectbox")] == saved[: saved.index("selectbox")]


def test_the_first_screen_has_no_internal_name(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)
    words = [at.title[0].value, *(t.label for t in at.tabs)]
    above = [*at.main.caption[:1], *_walk(_tab(at, "One attack, step by step"))]
    chart = next(i for i, e in enumerate(above) if e.type == "plotly_chart")
    words += [
        e.value for e in above[:chart] if e.type in ("markdown", "caption") and "<style>" not in e.value
    ]
    figure = json.loads(above[chart].proto.spec)
    words += [t["name"] for t in figure["data"]]
    words += [a["text"] for a in figure["layout"]["annotations"]]
    words += figure["layout"]["yaxis"]["ticktext"]
    words += [e.value for e in _walk(at.sidebar) if e.type in ("markdown", "caption", "header")]
    words += [e.label for e in _walk(at.sidebar) if e.type in ("selectbox", "toggle")]
    assert "One attack, step by step" in words
    assert "**Memory off**: no memory.  \n**Memory on**: shared signals and confirmed attacks." in words
    for text in words:
        assert not INTERNAL.search(text), text
    # What it is, that it is one example, FakeMeko and the held-out wave are said there.
    everything = " ".join(words)
    for said in ("One chosen example, not a result", "FakeMeko", "synthetic", "Wave 3", "evaluator's view"):
        assert said in everything, said


def test_the_chart_names_the_scores_where_memory_decided(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)

    def notes() -> list[str]:
        layout = json.loads(_tab(at, "One attack, step by step").get("plotly_chart")[0].proto.spec)["layout"]
        assert layout["yaxis"]["ticktext"] == ["0", "step-up from 50", "hold or block from 72", "100"]
        return [a["text"] for a in layout["annotations"]]

    assert notes() == [
        "<b>76</b> block",
        "<b>64</b> step-up",
        "cash-out (evaluator's view)",
        "memory on matches confirmed-2",
    ]
    at.button(key="lesson-start").click().run()
    assert notes() == ["<b>64</b> step-up", "cash-out (evaluator's view)"]  # both runs give it 64
    at.button(key="lesson-confirm").click().run()
    assert notes()[:2] == ["<b>76</b> block", "<b>64</b> step-up"]
    # Another attack, one that both runs miss: its result replaces the first, with no score singled out.
    box = at.selectbox(key="campaign")
    box.select_index(next(i for i, title in enumerate(box.options) if title.startswith("W1-02"))).run()
    assert not at.exception, [e.value for e in at.exception]
    assert notes() == ["cash-out (evaluator's view)"]
    top = "".join(m.value for m in _tab(at, "One attack, step by step").markdown[:3])
    assert top.count("Never flagged") == 2
    assert "Blocked" not in top


def test_the_folds_title_names_what_is_in_it(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The story stays the chosen example's when the viewer picks another attack, and the title says so."""
    title = (
        "More: how memory recognised the chosen example, every event of this attack, and the decision trace"
    )

    def fold(at, label: str) -> list[str]:
        (rest,) = [e for e in _tab(at, "One attack, step by step").expander if e.label == label]
        return [s.value for s in rest.subheader]

    at = _app(runs, monkeypatch, 105)
    chosen, trace = "How memory recognised W2-05", "Why? The decision trace"
    assert fold(at, title) == [chosen, "Every event of W2-05", trace]
    (picker,) = [s for s in at.selectbox if s.label.startswith("Attack in the chart")]
    (other,) = [n for n, name in enumerate(picker.options) if "W1-01" in name]
    picker.select_index(other).run()
    assert not at.exception, [e.value for e in at.exception]
    assert fold(at, title) == [chosen, "Every event of W1-01", trace]

    monkeypatch.setattr(D, "pick_showcase", lambda demo: None)  # a world where memory was never earlier
    at = _app(runs, monkeypatch, 105)
    assert fold(at, "More: every event of this attack, and the decision trace")[1:] == [trace]
