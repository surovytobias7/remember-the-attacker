"""The six parts of Meko for one case (``rta.ui.parts``), on real replays of development worlds 105 and 100
(rules agents, FakeMeko). The app test needs the ui extra and is skipped without it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
from pathlib import Path

import pytest

from rta.detect import retrieval_gaps as R
from rta.ui import data as D
from rta.ui import guide as G
from rta.ui import meko as M
from rta.ui import parts as P
from rta.ui.gaps import status_text
from rta.ui.runs import prepare
from tests.test_ui_guide import EVALUATOR_ONLY, FORBIDDEN
from tests.test_ui_whatif import SEEDS, _app, _tab

SCORECARD = Path(__file__).parents[1] / "docs" / "meko-usage.md"


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("parts-runs")
    for seed in SEEDS:
        asyncio.run(prepare(directory, seed))
    return directory


@pytest.fixture(scope="module")
def loaded(runs: Path) -> dict[int, tuple[D.Demo, dict[str, M.MekoRun]]]:
    return {seed: (D.load_demo(runs, seed), M.load_meko(runs, seed)) for seed in SEEDS}


def _parts(loaded, seed: int, arm: str, case_id: str) -> dict[str, P.Part]:
    demo, meko = loaded[seed]
    pairs = G.recognised_cases(demo.runs[arm]).get(case_id, ())
    return {p.name: p for p in P.parts(meko[arm], M.case_context(meko[arm], case_id), pairs)}


def test_they_are_the_six_parts_of_the_scorecard(loaded) -> None:
    parts = list(_parts(loaded, 105, D.ON, "case-0046"))
    assert re.findall(r"^\| \*\*(.+?)\*\* \|", SCORECARD.read_text("utf-8"), re.M)[:6] == parts


def test_the_chosen_example(loaded) -> None:
    trace = "The evidence, signals, score and reason are in each turn. First block at score 76."
    assert {name: p.case for name, p in _parts(loaded, 105, D.ON, "case-0046").items()} == {
        "Conversations": "5 turns in the decider's conversation, one for each update of the case.",
        "Memory": "5 signals written. Its searches found 18 memories; code accepted pattern-2.",
        "Learning": "The case matched pattern-2, learned from confirmed-2.",
        "Knowledge": "Playbook “Account takeover through a phishing proxy”, and card pattern-2.md.",
        "Artifacts": "5 case files, one for each update. Each update's turn has its file's sha256.",
        "Decision traces": trace,
    }
    # On world 100 the case matched by an exact identifier, and no search is credited with it.
    demo, _ = loaded[100]
    show = D.pick_showcase(demo)
    assert show is not None
    case_id = demo.runs[D.ON].decision_by_event[show.flag.event_id]["case_id"]
    assert _parts(loaded, 100, D.ON, case_id)["Memory"].case.endswith(
        "code accepted none. pattern-1 matched by an exact identifier, which needs no search."
    )


@pytest.mark.parametrize("seed", SEEDS)
def test_every_case_says_what_its_trace_has(seed: int, loaded) -> None:
    demo, runs_ = loaded[seed]
    meko = runs_[D.ON]
    pairs = G.recognised_cases(demo.runs[D.ON])
    seen, statuses = set(), set()
    for case_id in M.case_ids(meko):
        parts = _parts(loaded, seed, D.ON, case_id)
        traces = [t for t in meko.run.traces if t["case_id"] == case_id]
        used = [u for t in traces for u in t["memories_used"]]
        text = " ".join(p.case for p in parts.values())
        assert parts["Conversations"].case.startswith(D.plural(len(traces), "turn"))
        assert parts["Artifacts"].case.startswith(D.plural(len(traces), "case file"))
        written = sum(len(t["memories_written"]) for t in traces)
        assert parts["Memory"].case.startswith(D.plural(written, "signal") + " written")
        found = len({u["memory_id"] for u in used})
        searched = any(meko.derived.window[t["event_id"]] for t in traces)
        assert ("No search was made" in parts["Memory"].case) == (not searched)
        assert ("found nothing" in parts["Memory"].case) == (searched and found == 0)
        if found:
            assert f"found {D.plural(found, 'memory', 'memories')};" in parts["Memory"].case
        for u in used:
            if u["pack"] == M.PATTERNS and u["verified"]:
                assert u["pattern_id"] in parts["Memory"].case
        assert ("signal of another case" in text or "signals of other cases" in text) == any(
            u["verified"] for u in used if u["pack"] == M.SIGNALS
        )
        learning = parts["Learning"].case
        assert learning.startswith("The case matched") == (case_id in pairs)
        gap = next((g for g in meko.gaps.gaps if g.case_id == case_id), None)
        assert learning.startswith("No confirmed attack") == (gap is not None and case_id not in pairs)
        if gap is not None and case_id not in pairs:  # the box and the list in the fold say the same
            assert _status_of(learning) == status_text(gap)
            statuses.add(gap.status)
        seen.add(learning.split(" ")[0])
        assert not EVALUATOR_ONLY.search(text), text
        assert not any(f in text.lower() for f in FORBIDDEN)
        assert "W1-" not in text
        assert "W2-" not in text
    assert seen == {"The", "No", "Nothing:"}  # matched, unexplained, and nothing to learn
    assert R.OPEN in statuses


def _status_of(learning: str) -> str:
    """The status in the list of gaps (``gaps.status_text``) that the Learning box's sentence stands for."""
    if learning == "No confirmed attack explains this case, so it is on the analyst's list of gaps.":
        return "open"
    first = "No confirmed attack matched then. "
    assert learning.startswith(first)
    later = learning.removeprefix(first)
    for sentence, status in (
        (r"(confirmed-\d) closed the gap later\.", r"closed by \1"),
        (
            r"(confirmed-\d) confirmed the case later, but its steps then did not match (pattern-\d)\.",
            r"confirmed by \1, but its steps then do not match \2",
        ),
        (
            r"(confirmed-\d) confirmed the case later, but code cannot recognise it by behaviour\.",
            r"confirmed by \1, but code cannot recognise it by behaviour",
        ),
        (
            r"The case's steps match (pattern-\d), confirmed later on another case: look again\.",
            r"look again: its steps match \1, confirmed later on another case",
        ),
    ):
        if re.fullmatch(sentence, later):
            return re.sub(sentence, status, later)
    raise AssertionError(learning)


@pytest.mark.parametrize("status", [R.CLOSED, R.CONFIRMED, R.LOOK_AGAIN])
@pytest.mark.parametrize("recognisable", [True, False])
def test_what_a_later_confirmation_did_is_said_as_in_the_list_of_gaps(
    status: str, recognisable: bool, loaded
) -> None:
    check = {
        "status": status,
        "feed_id": "confirmed-3",
        "pattern_id": "pattern-3",
        "recognisable": recognisable,
    }
    meko = loaded[105][1][D.ON]
    gap = dataclasses.replace(meko.gaps.unsettled[0], resolution=check)
    changed = dataclasses.replace(meko, gaps=dataclasses.replace(meko.gaps, gaps=(gap,)))
    parts = {p.name: p.case for p in P.parts(changed, M.case_context(meko, gap.case_id))}
    assert _status_of(parts["Learning"]) == status_text(gap)


def test_a_case_confirmed_later_is_not_called_unexplained(loaded) -> None:
    learning = {c: _parts(loaded, 105, D.ON, c)["Learning"].case for c in ("case-0010", "case-0012")}
    assert learning["case-0010"].startswith(
        "No confirmed attack matched then. confirmed-1 confirmed the case later, but "
    )
    assert learning["case-0012"] == (
        "No confirmed attack matched then. The case's steps match pattern-3, confirmed later on another "
        "case: look again."
    )


def test_the_whole_replay_has_the_counts_of_the_table_of_features(loaded) -> None:
    _, runs_ = loaded[105]
    count = {f.unit: f.count for f in M.usage(runs_[D.ON]).features}
    parts = _parts(loaded, 105, D.ON, "case-0046")
    assert parts["Conversations"].replay == f"{count['decision turns']} turns"
    assert parts["Memory"].replay == f"{count['signals written']} signals, 3 patterns"
    assert parts["Learning"].replay == f"3 attacks learned, {count['retrieval gaps']} gaps"
    assert parts["Knowledge"].replay == "6 playbooks, 3 pattern cards"
    assert parts["Artifacts"].replay == f"{count['case files stored']} case files"
    for part in parts.values():
        assert set(part.tools.split(" · ")) <= set(M.TOOLS)


def test_memory_off_stores_nothing_in_meko(loaded) -> None:
    parts = _parts(loaded, 105, D.OFF, M.case_ids(loaded[105][1][D.OFF])[0])
    assert all(p.case.startswith("Nothing") for p in parts.values())
    assert all(re.findall(r"\d+", p.replay) in (["0"], ["0", "0"]) for p in parts.values())


def test_names_are_listed_with_commas() -> None:
    assert [P._listed(names) for names in ([], ["a"], ["a", "b"], ["a", "b", "c"])] == [
        "",
        "a",
        "a and b",
        "a, b and c",
    ]


def test_the_knowledge_box_names_every_playbook_cited(loaded) -> None:
    """Each playbook that an update of the case cited stands in the box, on every case of world 105."""
    several = 0
    for case_id in M.case_ids(loaded[105][1][D.ON]):
        context = M.case_context(loaded[105][1][D.ON], case_id)
        titles = {u.playbook.title.split(": ", 1)[-1] for u in context.updates if u.playbook is not None}
        text = _parts(loaded, 105, D.ON, case_id)["Knowledge"].case
        assert all(f"“{title}”" in text for title in titles)
        assert text.startswith(("No playbook", "Playbook ", "Playbooks ")[min(len(titles), 2)])
        several += len(titles) > 1
    assert several


def test_a_picked_case_stays_when_the_arm_changes(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)
    demo = D.load_demo(runs, 105)
    by_case = {
        d["case_id"]: e for e, d in reversed(demo.runs[D.ON].decision_by_event.items()) if d["case_id"]
    }
    off = demo.runs[D.OFF].decision_by_event
    at.selectbox(key="meko-case").set_value("case-0012").run()
    at.segmented_control(key="meko-arm").set_value(D.OFF).run()
    assert at.selectbox(key="meko-case-off").value == off[by_case["case-0012"]]["case_id"]
    at.segmented_control(key="meko-arm").set_value(D.ON).run()
    assert at.selectbox(key="meko-case").value == "case-0012"
    at.selectbox(key="meko-case").set_value("case-0046").run()  # back to the chosen example
    at.segmented_control(key="meko-arm").set_value(D.OFF).run()
    assert at.selectbox(key="meko-case-off").value == off[by_case["case-0046"]]["case_id"]


def test_the_tab_shows_the_parts_and_folds_the_rest(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105)
    tab = _tab(at, "Meko context")
    assert tab.caption[0].value == M.LIVE_NOTE
    folds = [c for c in tab.children[0].children.values() if c.type == "expander"]
    assert [f.label for f in folds] == [
        "This case, update by update",
        "What the system learned, and what it could not find",
        "How Meko is used: every feature, agent and call",
        "Trace walkthroughs, to read or download",
    ]
    assert not any(f.proto.expanded for f in folds)
    cards = [m.value for m in tab.markdown if 'class="rta-part"' in m.value]
    assert len(cards) == 6
    assert "code accepted pattern-2" in cards[1]
    # In sight: why this case is shown, and that such a case is rare. Not for another case or memory off.
    chosen = "Chosen because a recalled pattern counted in it, the rarer kind: "
    assert sum(chosen in m.value for m in tab.markdown) == 1
    at.selectbox(key="meko-case").set_value("case-0012").run()
    assert not any(chosen in m.value for m in _tab(at, "Meko context").markdown)
    at.selectbox(key="meko-case").set_value("case-0046").run()
    # Memory off opens on the same attack's case, whatever its number there.
    at.segmented_control(key="meko-arm").set_value(D.OFF).run()
    assert not at.exception, [e.value for e in at.exception]
    demo = D.load_demo(runs, 105)
    show = D.pick_showcase(demo)
    assert show is not None
    case_id = demo.runs[D.OFF].decision_by_event[show.flag.event_id]["case_id"]
    assert at.selectbox(key="meko-case-off").value == case_id
    cards = [m.value for m in _tab(at, "Meko context").markdown if 'class="rta-part"' in m.value]
    assert all("Nothing" in c for c in cards)
    assert not any(chosen in m.value for m in _tab(at, "Meko context").markdown)
