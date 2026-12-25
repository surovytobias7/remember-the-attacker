"""The demo's tab "Two banks" (rta.ui.two_banks): its replays, its picture and its words against the
exchange's own story and count, and the way through the tab. FakeMeko and rules agents only."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from rta.detect import exchange_decision as D
from rta.detect import exchange_story as story
from rta.detect.exchange_count import EXCHANGE, replay
from rta.detect.exchange_process import together
from rta.detect.exchange_review import CONFIRMED, KEEP, LOWER
from rta.detect.exchange_story import called
from rta.detect.exchange_world import A, B, in_order
from rta.detect.second import read
from rta.ui import two_banks as T
from tests.test_ui_whatif import _app, runs  # noqa: F401 - a fixture

DOCS = Path(__file__).parents[1] / "docs"
COUNTED = json.loads((DOCS / "results" / "exchange.json").read_text("utf-8"))["kinds"]


@pytest.fixture(scope="module")
def told() -> T.Told:
    return T.tell()


def test_the_tab_shows_what_rta_exchange_tells_with_two_processes(told: T.Told) -> None:
    world = read(story.KIND, story.SEED)
    done = asyncio.run(together(world, told.story.wrong))
    assert in_order(world, done.results.values()) == told.story.decisions
    kept = {name: result.stats["patterns"] for name, result in done.results.items()}
    assert kept == told.story.confirmations


def test_without_the_confirmation_the_attack_is_stopped_only_at_the_harm(told: T.Told) -> None:
    assert told.silent["event_id"] == told.story.stopped.decision["event_id"]
    assert told.silent["score"] < 72 <= told.story.stopped.decision["score"]
    without, with_it = T.attack_sides(told)
    assert (without.result, with_it.result) == ("Blocked only at the harm", "Blocked in time")
    # Both lines speak of one moment, so that the two scores can be compared.
    assert without.more.split(" score ")[0] == with_it.more.split(" score ")[0]


def test_the_words_about_the_mistake_are_what_the_replay_shows(told: T.Told) -> None:
    story = told.story
    # The event with the largest difference is the wrongly confirmed customer's own, and the page says so.
    most = max(story.changed, key=lambda c: c.with_it["score"] - c.without_it["score"])
    assert most.account_id == story.wrong.account_id
    stood, back = T.mistake_sides(told)
    assert stood.more.endswith(": the customer confirmed by mistake must prove who they are")
    assert back.more == "the same moment: the customer is let through"
    # "Both detectors trust it": it counted in a case of each, and each signed a pattern built on it.
    wrong = called(story.withdrawn)
    assert {
        p["signed_by"] for patterns in story.confirmations.values() for p in patterns
        if wrong in map(called, p["derived_from"])
    } == {A, B}  # fmt: skip
    assert "Both detectors trust the wrong pattern" in T.ran(told)
    # Bank A's detector blocked its attack with no pattern; the wrong one counted later in that case.
    assert story.earlier.lineage == ()
    assert called(story.withdrawn) in map(called, story.lesson["derived_from"])
    assert "counted only after its first alarm" in " ".join(T.LIMITS)


def test_the_mistake_s_harm_on_the_screen_is_what_the_replay_shows(told: T.Told) -> None:
    """Counted here once more: a block of a genuine customer that would be a hold without the mistake."""
    turned = {
        row.customer for one in told.reviewed.banks.values() for row in one.rows
        for look in row.looks
        if row.customer in told.reviewed.genuine and (look.then.score, look.without.score) != (None, None)
        and look.then.action == "block" and look.without.action == "hold"
    }  # fmt: skip
    assert turned == T.harmed(told) == {"C0020", "C0055"}
    said = "It has turned the holds of two genuine customers into blocks (evaluator's view), and one of these"
    assert f"{said} blocks would have come later anyway." in T.ran(told)
    # That is C0055, blocked on the same day in the replay in which nobody made the mistake.
    never = asyncio.run(replay(read(story.KIND, story.SEED), EXCHANGE)).decisions
    blocked = {d["account_id"] for d in never if d["action"] == "block"}
    assert turned & blocked == {"C0055"}


def test_the_list_is_the_one_that_rta_exchange_review_prints(told: T.Told) -> None:
    kept = json.loads((DOCS / "results" / "exchange-review.json").read_text("utf-8"))
    (world,) = [w for w in kept["kinds"]["no_reuse"]["worlds"] if w["seed"] == story.SEED]
    rows = T.review_rows(told)
    assert len(rows) == len(world["cases"]) == 5
    assert [r["Customer"] for r in rows] == ["C0020", "C0069", "C0055", "C0086", "C0077"]
    advice = [LOWER, KEEP, KEEP, CONFIRMED, CONFIRMED]
    assert all(r["What to do"].replace("**", "").startswith(a) for r, a in zip(rows, advice, strict=True))
    assert [r["What to do"].startswith("**") for r in rows] == [True, False, False, False, False]
    assert [r["Evaluator's view"] for r in rows].count("genuine") == 2
    # C0055's row says which of its decisions is the reason to keep it.
    assert rows[2]["Without the mistake"].startswith("held")
    assert rows[2]["What to do"].replace("\u00a0", " ").endswith("(without it: blocked, 76 on 10 Nov 12:27)")
    assert rows[3]["What to do"].endswith("(on 8 Nov 19:20)")
    derived = [r["Customer"] for r in rows if "a derived pattern counted, too" in r["What to do"]]
    assert derived == ["C0069", "C0077"]
    note = T.review_note()
    assert "it releases nobody" in note
    assert "What a bank's own analyst has confirmed as an attack stays." in note
    assert "no proof" in note
    named = re.findall(r"\bC\d{4}\b", " ".join(T.indirect(told)))
    assert len(named) == 5
    assert T.INDIRECT.startswith("Five more customers: ")  # some for a look, and some confirmed
    assert T.indirect(told)[:2] == [
        "**Bank A:** for a look: C0139. Its analyst has already confirmed: C0025",
        "**Bank B:** for a look: C0126. Its analyst has already confirmed: C0008, C0070",
    ]
    assert not {r["Customer"] for r in rows} & set(named)


def test_bank_a_would_have_blocked_its_own_attack_alone(told: T.Told) -> None:
    assert told.story.earlier.decision["action"] == "block"
    assert told.story.earlier.lineage == ()  # no pattern counted
    assert T.stopped(told).endswith("Bank A would have blocked its own attack alone.")


def test_the_fold_says_what_speaks_against_the_example(told: T.Told) -> None:
    said = " ".join(T.LIMITS)
    assert "the first attack that a detector catches with a pattern of the other bank" in said
    assert "one of the two parents" in said
    assert len(told.story.lesson["derived_from"]) == 2
    more = [COUNTED[kind]["total"]["exchange_against_alone"] for kind in ("no_reuse", "normal")]
    gained, resets = (
        sum(m["only_with_it"] for m in more),
        sum(m["only_with_it_by_playbook"]["A5"] for m in more),
    )
    assert f"Of the {gained} attacks that only the exchange catches, {resets} are the help-desk reset" in said
    assert "and so is this one" in said
    assert told.story.stopped.campaign["playbook"] == "A5"


def test_the_picture_is_the_signed_lineage(told: T.Told) -> None:
    """Every arrow of the last picture is a parent that a pattern names, and none of them is missing."""
    signed = {called(p): p for patterns in told.story.confirmations.values() for p in patterns}
    boxes = {box.name: box for box in T.boxes(told, 4)}
    assert set(boxes) <= set(signed)
    assert {box.bank for box in boxes.values()} == {A, B}
    for name, box in boxes.items():
        parents = {called(p) for p in signed[name]["derived_from"]}
        assert set(box.parents) == parents & set(boxes)
        assert parents <= set(boxes)
        assert (box.state == "withdrawn") == ("withdrawn" in signed[name])
        assert box.bank == signed[name]["signed_by"]
    assert [box.state for box in boxes.values()].count("withdrawn") == 1
    # Each bank builds on the other's: A's pattern on B's, and B's on A's.
    across = {(boxes[p].bank, box.bank) for box in boxes.values() for p in box.parents}
    assert {(A, B), (B, A)} <= across


def test_the_picture_grows_with_the_story(told: T.Told) -> None:
    states = [[box.state for box in T.boxes(told, step)] for step in (2, 3, 4)]
    assert states == [
        ["mistake", "valid", "open"],
        ["withdrawn", "valid", "open"],
        ["withdrawn", "valid", "valid", "valid"],
    ]


def test_the_limits_are_the_committed_counts() -> None:
    said = " ".join(T.LIMITS)
    totals = [COUNTED[kind]["total"] for kind in ("no_reuse", "normal")]
    for text in (
        "catches {} of 120 returning attacks where attackers reuse nothing, and each detector"
        " alone {}".format(totals[0]["caught"]["exchange"], totals[0]["caught"]["alone"]),
        "In the normal worlds it is {} and {}".format(
            totals[1]["caught"]["exchange"], totals[1]["caught"]["alone"]
        ),
        "{} against {}, and {} against {}, of 2,680".format(
            *(t["genuine_flagged"][row] for t in totals for row in ("exchange", "alone"))
        ),
        "it is {} and {}".format(*(t["caught"]["plain_list"] for t in totals)),
        f"Only {sum(t['fits_the_example'] for t in totals)} of the 240 returning attacks fit, and"
        f" the detector misses all {sum(t['fits_and_missed_alone'] for t in totals)} alone",
    ):
        assert text in said, text
    assert not sum(t["fits_missed_alone_and_lesson_began_with_its_own"] for t in totals)


def test_the_numbers_in_the_docs_are_the_story_s(told: T.Told) -> None:
    page = " ".join((DOCS / "ui.md").read_text("utf-8").split())
    refused = told.story.refused
    stood, back = T.mistake_sides(told)
    for text in (
        f"in {refused[A].updates} and {refused[B].updates} case updates and counted it 0 times",
        f"is allowed with score {back.result.rsplit(' ', 1)[1]}",
        f"a step-up with score {stood.result.rsplit(' ', 1)[1]}",
        f"{told.story.stopped.minutes_before_the_harm} minutes before the harm: score"
        f" {told.story.stopped.decision['score']}",
        f"the score is {told.silent['score']} there, and the attack is blocked only at the harm",
    ):
        assert text in page, text
    assert {found.counted for found in refused.values()} == {0}


# ----- the app (ui extra only) ---------------------------------------------------------------------


def _tab(at: Any) -> Any:
    (tab,) = [t for t in at.tabs if t.label == T.TAB]
    return tab


def _words(tab: Any) -> str:
    parts = (*tab.info, *tab.warning, *tab.success, *tab.markdown, *tab.caption)
    return " ".join(str(e.value) for e in parts)


def _press(at: Any, label: str) -> None:
    (button,) = [b for b in at.main.button if b.label == label]
    button.click().run()
    assert not at.exception, [e.value for e in at.exception]


def test_the_way_through_the_tab(
    runs: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    at = _app(runs, monkeypatch, 105, T.TAB)
    assert at.tabs[1].label == T.TAB  # beside the other story of a second detector
    assert at.main.caption[0].value == T.STATUS
    assert "One chosen example, not a result" in T.STATUS
    assert "development world 101" in T.STATUS
    assert "development world 101" in at.sidebar.markdown[0].value
    assert not at.sidebar.selectbox  # neither the world nor the switches of the other tabs
    assert not at.sidebar.toggle
    opened = _words(_tab(at))
    assert "Two banks teach each other" in opened
    assert not _tab(at).get("plotly_chart")  # nothing is replayed before the viewer asks

    _press(at, T.START)
    text = _words(_tab(at))
    assert "Bank B's analyst confirmed a genuine customer as an attack." in text
    assert "It has turned the holds of two genuine customers into blocks (evaluator's view)" in text
    assert _notes(at).count("signed") == 2

    _press(at, T.WITHDRAW)
    text = _words(_tab(at))
    assert "Bank B has withdrawn the pattern." in text
    assert T.TOUCHED in text
    rows = _tab(at).table[0].value
    assert list(rows["Customer"]) == [r["Customer"] for r in T.review_rows(T.tell())]
    only, fold, _ = _tab(at).expander  # everything else is in folds
    assert not only.proto.expanded
    assert not fold.proto.expanded
    assert (only.label, fold.label) == (T.INDIRECT, T.REFUSALS)
    folded = " ".join(m.value for m in fold.markdown)
    assert "Step-up, score 56" in folded
    assert "Allowed, score 0" in folded
    assert folded.count("counted it 0 times") == 2  # for each detector
    assert fold.get("plotly_chart")
    assert _notes(at).count("withdrawn") == 1

    assert "Of the five customers whom the mistake touched, one is left to Bank B's analyst" in text
    assert "C0020 would have been held, not blocked. Decide." in text
    asked = list(T.choices(T.tell()).values())
    assert [b.label for b in _tab(at).button] == asked  # the story goes on once a person has decided

    _press(at, asked[0])
    text = _words(_tab(at))
    assert "Bank B's analyst has decided to release C0020." in text
    assert T.LIFE in text
    for n, link in enumerate(T.decided(T.RELEASE).chain, 1):
        assert f"**{n}. {link.who}** {link.did}" in text
        assert all(one in text for one in (link.when, *link.ids))
    assert "That is the evaluator's view" in text
    assert _tab(at).expander[0].label == T.LISTED  # the list is folded now
    assert [e.proto.expanded for e in _tab(at).expander] == [False] * 4
    assert [b.label for b in _tab(at).button] == [T.CONFIRM]

    _press(at, T.CONFIRM)
    text = _words(_tab(at))
    assert "Bank B's detector stopped an attack with Bank A's pattern" in text
    assert "Blocked only at the harm" in text
    assert "Blocked in time" in text
    assert "Bank A would have blocked its own attack alone." in text
    rows = _tab(at).table[0].value
    assert list(rows["Pattern"]) == ["Bank A's pattern-1", "Bank B's pattern-1", "Bank B's pattern-2"]
    assert next(iter(rows["Derived from"])) == "Bank B's pattern-1 and Bank B's pattern-2"
    assert "genuine customer" in list(rows["Withdrawn"])[1]
    assert not re.search(r"\bC\d{4}\b", text + rows.to_csv())  # no customer is named here

    _press(at, T.AGAIN)
    assert _words(_tab(at)) == opened
    for label in (T.START, T.WITHDRAW):  # the next time round the viewer decides anew
        _press(at, label)
    _press(at, asked[1])
    assert "Bank B's analyst has decided to lower the block of C0020 to a hold." in _words(_tab(at))


def test_every_choice_is_signed_and_reads_back(told: T.Told) -> None:
    calls = len(told.done.store.messages)
    for choice, (what, reason) in {
        T.RELEASE: (D.RELEASE, D.HARMLESS), T.ADVISED: (D.HOLD, D.ADVISED), T.KEPT: (D.KEEP, D.ENOUGH),
    }.items():  # fmt: skip
        one = T.decided(choice)
        assert (one.bank, one.customer) == (B, "C0020")
        assert (one.decided.decision, one.decided.reason, one.decided.advice) == (what, reason, D.HOLD)
        assert one.refused == ()
        assert "Confirm it." in T.finished(told, one)
    assert list(T.choices(told)) == [T.RELEASE, T.ADVISED, T.KEPT]
    # Each choice went into a copy, so one viewer's decision is never in another one's story.
    assert len(told.done.store.messages) == calls
    assert "could also release an attacker" in T.life_note(T.decided(T.RELEASE))


def _notes(at: Any) -> list[str]:
    """The last line of each box in the picture."""
    (chart,) = _tab(at).get("plotly_chart")
    notes = [n["text"] for n in json.loads(chart.proto.spec)["layout"]["annotations"]]
    return [re.sub(r"</?b>", "", n.split("<br>")[-1]) for n in notes if "<br>" in n]
