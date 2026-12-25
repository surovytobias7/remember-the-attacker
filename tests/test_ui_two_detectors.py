"""The demo's second detector (``rta.ui.two_detectors``): what it shows against the study's own replays and
counts, the forged pattern, and the way through the app. Rules agents, FakeMeko, development worlds. The app
tests need the ui extra and are skipped without it.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from rta.detect import second as S
from rta.detect.behaviour import JOINS, Step
from rta.detect.features import WEIGHTS, epoch
from rta.ui import data as D
from rta.ui import lesson as L
from rta.ui import two_detectors as T
from rta.ui.runs import prepare
from tests.test_ui import _rendered
from tests.test_ui_whatif import _app
from tests.test_ui_whatif import _tab as _tab_of

ROOT = Path(__file__).parents[1]
COUNTED = json.loads((ROOT / "docs" / "results" / "second-detector.json").read_text("utf-8"))["kinds"][
    "normal"
]
SEEDS = (105, 100, 104)  # the demo's main attack; another one, and a place lost in a search; none


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("second-runs")
    for seed in SEEDS:
        asyncio.run(prepare(directory, seed))
    return directory


@pytest.fixture(scope="module")
def meetings(runs: Path) -> dict[int, T.Meeting]:
    demos = {seed: D.load_demo(runs, seed) for seed in SEEDS}
    return {seed: asyncio.run(T.meet(demo, D.pick_showcase(demo))) for seed, demo in demos.items()}


@pytest.fixture(scope="module")
def forged(meetings: dict[int, T.Meeting]) -> dict[tuple[int, str], T.Forged | None]:
    found = {}
    for seed in (105, 100):
        whose = T.target(meetings[seed])
        assert whose is not None
        for kind in T.FORGERIES:
            found[seed, kind] = asyncio.run(T.forge(meetings[seed], whose, kind))
    return found


# ----- the replays ---------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", SEEDS)
def test_it_is_the_studys_replay(seed: int, meetings: dict[int, T.Meeting]) -> None:
    """The decisions and traces of the study's own rows (b) and (a), on the world that the demo shows."""
    meeting = meetings[seed]
    world = S.read(S.NORMAL, seed)
    ours = meeting.demo.runs
    for row, arm in ((S.REBUILD, D.ON), (S.WITHOUT, D.OFF)):
        theirs = asyncio.run(S.replay_offline(world, row))  # for (a) this is the call the tab makes too
        assert list(ours[arm].decisions) == theirs.decisions
        assert list(ours[arm].traces) == theirs.traces
    later = [e["event_id"] for e in S.after(world, world.events)]
    assert [d["event_id"] for d in ours[D.ON].decisions] == later
    shown = meeting.demo.world.event_by_id
    assert all(shown[e["event_id"]] == e for e in S.after(world, world.events))
    # The handover that the page names is the study's.
    assert T.handed_over(meeting.demo).timestamp() == S.handover(world)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_example_follows_the_rule(seed: int, meetings: dict[int, T.Meeting]) -> None:
    """Against the committed counts of this world, not against the code that chose it."""
    (row,) = [w for w in COUNTED["worlds"] if w["seed"] == seed]
    fit = [
        c["campaign_id"]
        for c in row["campaigns"]
        if c["rebuild"] == "behaviour" and c["no_rebuild"] is None and c["without_meko"] is None
    ]
    example = meetings[seed].example
    if seed == 104:
        assert not fit
        assert example is None
        return
    assert example is not None
    assert example.campaign.campaign_id in fit
    if seed == 105:
        assert "W2-05" in fit
        assert (example.campaign.campaign_id, example.is_the_demos) == ("W2-05", True)
    else:
        assert (example.campaign.campaign_id, example.is_the_demos) == (fit[0], False)


def test_what_the_example_shows(meetings: dict[int, T.Meeting]) -> None:
    meeting = meetings[105]
    example = meeting.example
    assert example is not None
    assert (example.flag.index, example.flag.score, example.flag.action) == (5, 76, "block")
    assert (example.without_meko, example.no_patterns) == (64, 64)
    assert [(r.name, r.accepted) for r in example.returned] == [
        ("confirmed-2", True), ("confirmed-1", False), ("confirmed-3", False),
    ]  # fmt: skip
    assert T.moment(meeting, D.OFF, example) == "At step 5: score 64, step-up"
    assert T.moment(meeting, D.ON, example) == "At step 5: score 76, block; a hold or block needs 72"
    assert [seen for seen, _ in T.step_lines(example)] == [True] * 4 + [False]
    # The steps on the page are the signed ones, and the shown ones are those the trace cites.
    signed = json.loads(example.signed)
    assert [s.channel for s in example.steps] == [channel for channel, _, _ in signed["steps"]]
    trace = meeting.demo.runs[D.ON].trace_by_event[example.flag.event_id]
    (match,) = trace["guard"]["pattern_matches"]
    assert sum(s.followed for s in example.steps) == len(match["evidence_ids"])
    assert match["pattern_id"] == f"detector-1/{signed['pattern_id']}"
    # Nothing in the signed content names a customer, a device, a payee or a number.
    assert not re.search(r"\bC\d{4}\b|\bfp-|\bpayee-|\+\d", example.signed)


def test_a_genuine_pattern_that_no_case_can_match_says_why(meetings: dict[int, T.Meeting]) -> None:
    """confirmed-1 is introduced with 7 steps, its events. Four of them raised a signal, in two channels."""
    meeting = meetings[105]
    assert meeting.example is not None
    (one,) = [r for r in meeting.example.returned if r.name == "confirmed-1"]
    assert (one.verdict, one.trace) == (T.TOO_LITTLE, "too_few_steps")
    steps = json.loads(meeting.b.store.memories[T.PACK][one.memory_id].metadata["signed"])["steps"]
    assert (len(steps), len({channel for channel, *_ in steps})) == (4, 2)
    assert "fewer than 4 risky steps or fewer than 3 channels" in T.TOO_LITTLE
    (item,) = [f for f in meeting.demo.world.feed if f.feed_id == "confirmed-1"]
    assert "(7 steps, " in L.earlier_attack(meeting.demo.world, item)


def test_every_signal_of_a_step_has_short_words() -> None:
    assert T.SHORT.keys() == WEIGHTS.keys() - JOINS


def test_the_steps_that_a_case_shows() -> None:
    def step(channel: str, name: str, t: int) -> Step:
        return Step(channel, frozenset({name}), t, f"e{t}")

    pattern = [
        step("login", "new_device", 0),
        step("transaction", "new_payee", 600),
        step("transaction", "new_payee", 60_000),
        step("device", "contact_change", 61_000),
    ]
    case = [step("login", "new_device", 5), step("transaction", "new_payee", 40_000)]
    # The payee comes too late for the second step at the pattern's pace, so it is the third.
    assert T.follows(pattern, case) == {0, 2}
    assert T.follows(pattern, [*case[:1], step("transaction", "new_payee", 700)]) == {0, 1}
    assert T.follows(pattern, []) == set()
    assert T.follows(pattern, case[1:]) == set()


# ----- the forged pattern --------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "reason"), [(T.NOBODY, "unsigned"), (T.CHANGED, "bad_signature")])
def test_the_forged_pattern_is_rejected_and_our_key_is_the_difference(
    kind: str, reason: str, meetings: dict[int, T.Meeting], forged: dict[tuple[int, str], T.Forged | None]
) -> None:
    f = forged[105, kind]
    assert f is not None
    assert f.rejected == reason
    assert (f.score, f.action, f.before) == (65, "step_up", 65)
    assert (f.believed, f.believed_action) == (77, "block")
    first = f.returned[0]
    assert (first.name, first.accepted, first.trace) == ("the forged pattern", False, reason)
    assert not any(r.accepted for r in f.returned)
    assert (f.changed, f.decisions) == (0, len(meetings[105].b.result.decisions))
    assert f.outcome == "Blocked 13 min before the cash-out"
    assert T.unchanged(f) == (
        f"All {f.decisions} decisions of B are the same as before. The attack: blocked 13 min before the "
        "cash-out (evaluator's view)."
    )


def test_the_forged_pattern_has_a_genuine_customers_steps(meetings: dict[int, T.Meeting]) -> None:
    meeting = meetings[105]
    whose = T.target(meeting)
    assert whose is not None
    assert whose.customer not in {c["victim_account_id"] for c in meeting.world.truth.campaigns}
    events = {e["event_id"]: e for e in meeting.world.events}
    assert {events[s.event_id]["account_id"] for s in whose.steps} == {whose.customer}
    assert all(epoch(events[s.event_id]["ts"]) > S.handover(meeting.world) for s in whose.steps)


def test_a_forged_pattern_can_take_a_place_and_the_page_says_so(
    forged: dict[tuple[int, str], T.Forged | None],
) -> None:
    f = forged[100, T.NOBODY]
    assert f is not None
    assert f.changed == 1
    assert "Of B's 1,040 decisions, 1 changed" in T.unchanged(f)
    assert "take the place of another one in a search" in T.unchanged(f)


def test_a_forgery_is_written_between_the_two_detectors(meetings: dict[int, T.Meeting]) -> None:
    whose = T.target(meetings[105])
    assert whose is not None
    b = asyncio.run(T.second_detector(meetings[105].world, T.forgery(whose, T.CHANGED)))
    rows = list(b.store.memories[T.PACK].values())
    assert len(rows) == 4
    assert rows[-1].id == b.planted
    assert rows[-1].agent_id == "somebody"
    assert rows[-1].metadata["signature"] == rows[0].metadata["signature"]  # A's, on other steps
    assert rows[-1].metadata["signed"] != rows[0].metadata["signed"]


# ----- the counts ----------------------------------------------------------------------------------


def test_the_counts_on_the_page_are_the_studys() -> None:
    total = COUNTED["total"]
    caught, flagged = total["caught"], total["genuine_flagged"]
    assert f"B caught {caught['rebuild']} of {total['campaigns']} later attacks" in T.COUNTS
    assert (
        f"{caught['no_rebuild']} with Meko but without them, {caught['without_meko']} without Meko"
        in T.COUNTS
    )
    assert f"a plain shared list does as well ({caught['plain_list']})" in T.COUNTS
    rows = (flagged["rebuild"], flagged["no_rebuild"], flagged["without_meko"])
    assert "more genuine customers were flagged: {}, {} and {}.".format(*rows) in T.COUNTS
    assert f"Counted the same way on {total['worlds']} development worlds" in T.COUNTS
    # The sentence on the screen, in place of the counts, says no more than they do.
    assert caught["plain_list"] >= caught["rebuild"]
    assert "For catching attacks alone, a plain shared list does as well." in T.BESIDE_A_LIST
    limits = " ".join(T.LIMITS)
    gained = total["rebuild_against_no_rebuild"]
    only = gained["caught_only_with_it"]
    assert f"without taking patterns B caught {caught['no_rebuild']}" in limits
    a5 = gained["caught_only_with_it_by_playbook"]["A5"]
    assert f"Of the {only} attacks that the patterns add, {a5} are a help-desk reset" in limits
    assert f"ran all the time caught {caught['one_detector']}" in limits
    assert f"both detectors can read caught {caught['plain_list']}" in limits
    assert "This demo runs on FakeMeko" in limits


def test_what_the_demos_page_says_about_the_worlds(
    meetings: dict[int, T.Meeting], forged: dict[tuple[int, str], T.Forged | None]
) -> None:
    page = " ".join((ROOT / "docs" / "ui.md").read_text("utf-8").split())
    without = [
        str(w["seed"])
        for w in COUNTED["worlds"]
        if not any(
            c["rebuild"] == "behaviour" and c["no_rebuild"] is None and c["without_meko"] is None
            for c in w["campaigns"]
        )
    ]
    assert f"on worlds {', '.join(without[:-1])} and {without[-1]})" in page
    assert T.target(meetings[104]) is None
    ours, crowded = forged[105, T.NOBODY], forged[100, T.NOBODY]
    assert ours is not None
    assert crowded is not None
    assert f"all {ours.decisions} decisions of B are the same as before" in page
    assert f"genuine customer, {ours.target.customer}" in page
    assert f"keeps the score {ours.score}, a step-up" in page
    assert f"gets {ours.target.customer} blocked, at {ours.believed}" in page
    assert f"changes one of B's {crowded.decisions:,} decisions" in page
    for button in (T.START, T.PLANT, T.FORGERIES[T.CHANGED]):
        assert f"**{button}**" in page


# ----- the app (ui extra only) ---------------------------------------------------------------------


def _words(tab: Any) -> str:
    return " ".join(str(e.value) for e in (*tab.markdown, *tab.caption, *tab.info, *tab.success))


def _tab(at: Any) -> Any:
    (tab,) = [t for t in at.tabs if t.label == T.TAB]
    return tab


def _counts_are_in_the_fold(at: Any) -> None:
    (fold,) = [e for e in _tab(at).expander if e.label.startswith("How this example was chosen")]
    assert T.COUNTS in [m.value for m in fold.markdown]
    assert _words(_tab(at)).count(T.COUNTS) == 1  # and nowhere else
    assert [c.value for c in _tab(at).caption].count(T.BESIDE_A_LIST) == 1


def _press(at: Any, label: str) -> None:
    (button,) = [b for b in at.main.button if b.label == label]
    button.click().run()
    assert not at.exception, [e.value for e in at.exception]


def test_the_way_through_the_tab(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, 105, T.TAB)
    opened = _rendered(at)
    assert at.tabs[0].label == T.TAB
    assert at.main.caption[0].value == T.status_line(105)
    assert "One chosen example, not a result" in T.status_line(105)
    assert "FakeMeko, a stand-in for Meko" in T.status_line(105)
    assert "Detector A is off" in _words(_tab(at))
    assert not _tab(at).get("plotly_chart")  # nothing is replayed before the viewer asks
    _counts_are_in_the_fold(at)

    _press(at, T.START)
    text = _words(_tab(at))
    assert "Detector B blocked the demo's main attack with a pattern that it got from Meko" in text
    assert "Never flagged" in text
    assert "Blocked 13 min before the cash-out" in text
    assert "Signature checked:** signed by A" in text
    assert "Steps matched:** 4 of its 6" in text
    assert "login: new device, hosting network, abroad" in text  # each step with its signals
    _counts_are_in_the_fold(at)
    (chart,) = _tab(at).get("plotly_chart")
    figure = json.loads(chart.proto.spec)
    assert [t["name"] for t in figure["data"]] == [T.WITHOUT, T.WITH]
    notes = [a["text"] for a in figure["layout"]["annotations"]]
    assert {"<b>76</b> block", "<b>64</b> step-up", "B takes confirmed-2 from Meko"} <= set(notes)

    _press(at, T.PLANT)
    text = _words(_tab(at))
    assert "Detector B rejected the forged pattern: nobody signed it" in text
    assert "Somebody has added one more" in text
    assert "Step-up, score 65" in text
    assert "Blocked, score 77" in text
    assert "a control replay" in text
    rows = _tab(at).table[0].value
    assert list(rows["In the trace"]) == ["`unsigned`", "", "`too_few_steps`"]
    assert rows["What B did"][2] == f"✗ rejected: {T.TOO_LITTLE}"
    assert next(iter(rows["What B did"])).startswith("✗ rejected")

    at.segmented_control(key="second-forgery").set_value(T.CHANGED).run()
    assert not at.exception, [e.value for e in at.exception]
    assert "the signature is A's, but not for these steps" in _words(_tab(at))
    assert next(iter(_tab(at).table[0].value["In the trace"])) == "`bad_signature`"

    _press(at, T.AGAIN)
    assert _rendered(at) == opened


def test_the_rest_of_the_page_stays(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The tab with one attack does not change with the second detector's, nor the other way round."""
    at = _app(runs, monkeypatch, 105)

    def shown(tab: Any) -> list[str]:
        return [str(e.value) for e in tab.markdown]

    first = shown(_tab_of(at, "One attack, step by step"))
    _press(at, T.START)
    second = shown(_tab(at))
    assert shown(_tab_of(at, "One attack, step by step")) == first
    at.session_state["tab"] = "One attack, step by step"
    at.run()
    at.button(key="lesson-start").click().run()  # the lesson's what-if: this tab stays as it was
    assert not at.exception, [e.value for e in at.exception]
    assert shown(_tab_of(at, "One attack, step by step")) != first
    assert shown(_tab(at)) == second
    at.selectbox(key="world").set_value(104).run()  # another world starts at the beginning
    assert not at.exception, [e.value for e in at.exception]
    assert "Detector A is off" in _words(_tab(at))
    _press(at, T.START)
    assert "On world 104 A's patterns stop no attack" in _words(_tab(at))
    assert not [b for b in at.main.button if b.label == T.PLANT]  # no genuine case to forge there


def test_coming_back_to_a_world_starts_at_the_beginning(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Also when nothing was pressed on the world between."""
    at = _app(runs, monkeypatch, 105)
    _press(at, T.START)
    for seed in (104, 105):
        at.selectbox(key="world").set_value(seed).run()
        assert not at.exception, [e.value for e in at.exception]
        assert "Detector A is off" in _words(_tab(at))
