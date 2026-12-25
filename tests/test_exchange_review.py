"""The review list after a withdrawal (``rta.detect.exchange_review``, docs/exchange.md): against the replay
in which nobody made the mistake, with crafted and missing turns, and the page's numbers. FakeMeko and rules
agents only."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.detect import exchange_review as R
from rta.detect import exchange_review_run as run
from rta.detect import exchange_story as story
from rta.detect.exchange import _iso
from rta.detect.exchange_count import EXCHANGE, WITHDRAWN, Run, replay
from rta.detect.exchange_review import (
    CONFIRMED,
    KEEP,
    LOOK,
    LOWER,
    NOTHING,
    PROOF,
    RELEASE,
    Confirmation,
    Held,
    Outcome,
    Own,
    review,
)
from rta.detect.exchange_world import PACKS, PATTERNS, RUNS, A, B, Wrong, bank, wrong_confirmation
from rta.detect.features import epoch
from rta.detect.second import KINDS, World, read
from rta.investigate.lookups import LISTING, READS, ReadOnly
from rta.memory import FakeMeko, MekoError, MemoryGateway

DOCS = Path(__file__).parents[1] / "docs"
COUNTED = json.loads((DOCS / "results" / "exchange-review.json").read_text("utf-8"))["kinds"]
TOUCHED = {A: {"C0069", "C0077", "C0055"}, B: {"C0086", "C0020"}}


@pytest.fixture(scope="module")
def world() -> World:
    return read(story.KIND, story.SEED)


@pytest.fixture(scope="module")
def never(world: World) -> Run:
    """The replay in which nobody made the mistake."""
    return asyncio.run(replay(world, EXCHANGE))


@pytest.fixture(scope="module")
def wrong(world: World, never: Run) -> Wrong:
    found = wrong_confirmation(world, never.sides)
    assert found is not None
    return found


@pytest.fixture(scope="module")
def done(world: World, wrong: Wrong) -> Run:
    return asyncio.run(replay(world, WITHDRAWN, wrong, whole=True))


Helds = dict[str, Held]  # what each bank's own datapack and the shared one hold


def gateway(store: Any, name: str = B) -> MemoryGateway:
    return MemoryGateway(store, PACKS[name], agent_id="rta-reviewer", run_id="review")


@pytest.fixture(scope="module")
def held(done: Run) -> Helds:
    both = {}
    for name in (A, B):
        found = asyncio.run(R.read_meko(gateway(done.store, name), done.public))
        assert found is not None
        both[name] = found
    return both


@pytest.fixture(scope="module")
def own(done: Run) -> dict[str, dict[str, Own]]:
    return {name: R.case_list(side.pipeline.decisions) for name, side in done.sides.items()}


def of(name: str, held: Helds, own: Mapping[str, Mapping[str, Own]], *confirmed: Confirmation) -> R.Review:
    """The list. Without ``confirmed`` it is the one of the two actions alone."""
    return review(name, held[name], own[name], {RUNS[name]}, confirmed)


@pytest.fixture(scope="module")
def said(done: Run) -> dict[str, tuple[Confirmation, ...]]:
    """What each bank's own analyst confirmed."""
    return {name: R.confirmations(side.result()) for name, side in done.sides.items()}


def row(found: R.Review, customer: str) -> R.Row:
    [one] = [r for r in found.rows if r.customer == customer]
    return one


# ----- against the replays ------------------------------------------------------------------------


def test_the_list_is_every_decision_that_the_mistake_touched_and_no_other(
    world: World, never: Run, done: Run, held: Helds, own: dict[str, dict[str, Own]]
) -> None:
    assert held[A].withdrawn == held[B].withdrawn
    [lesson] = held[B].withdrawn
    without = {d["event_id"]: Outcome(d["action"], d["score"]) for d in never.decisions}
    then = {d["event_id"]: Outcome(d["action"], d["score"]) for d in done.decisions}
    for name, side in done.sides.items():
        found = of(name, held, own)
        called = side.memory.exchange.known[lesson].name
        counted = {
            line["event_id"] for line in side.pipeline.traces
            if called in {p["pattern_id"] for p in line["guard"]["pattern_matches"]}
        }  # fmt: skip
        looks = [look for one in found.rows for look in one.looks]
        assert {look.event_id for look in looks} == counted
        assert {one.customer for one in found.rows} == TOUCHED[name]
        assert (found.turns, found.left_out, found.lineage_cut) == (len(side.pipeline.traces), 0, 0)
        for look in looks:
            assert look.then == then[look.event_id]
            # The score that the turn gives without the pattern is the one of a world without the mistake.
            assert look.without == without[look.event_id]
    listed = {look.event_id for name in own for one in of(name, held, own).rows for look in one.looks}
    assert {e for e, d in then.items() if d != without[e]} <= listed


def test_each_bank_sees_its_own_customers_only(held: Helds, own: dict[str, dict[str, Own]]) -> None:
    for name in (A, B):
        found = of(name, held, own)
        assert found.rows
        assert found.indirect
        assert {bank(one.customer) for one in (*found.rows, *found.indirect)} == {name}


def test_the_advice_in_the_story_s_world(held: Helds, own: dict[str, dict[str, Own]]) -> None:
    a, b = of(A, held, own), of(B, held, own)
    assert [(one.customer, one.advice) for one in b.rows] == [("C0086", LOWER), ("C0020", LOWER)]
    assert row(b, "C0020").shown.then == Outcome("block", 86)
    assert row(b, "C0020").shown.without == Outcome("hold", 79)
    assert {one.customer: one.advice for one in a.rows} == dict.fromkeys(TOUCHED[A], KEEP)
    # One event alone was a hold without the pattern, but the case was blocked for other reasons later.
    kept = row(a, "C0055")
    assert (kept.shown.without, kept.other and kept.other.without) == (
        Outcome("hold", 74),
        Outcome("block", 76),
    )
    assert "blocked, 76" in run.note(kept)
    # The first block came from the pattern alone. The case was blocked without it four minutes later.
    first = row(a, "C0069").looks[0]
    assert (first.then, first.without) == (Outcome("block", 79), Outcome("step_up", 68))
    assert row(a, "C0069").shown.without == Outcome("block", 83)


def test_a_pattern_derived_from_the_mistake_is_named_for_a_look_only(
    held: Helds, own: dict[str, dict[str, Own]]
) -> None:
    found = {name: of(name, held, own) for name in (A, B)}
    assert {name: {one.customer for one in r.indirect} for name, r in found.items()} == {
        A: {"C0025", "C0139"},  # C0139 is two steps away: a pattern of B that was derived from one of A
        B: {"C0008", "C0070", "C0126"},
    }
    for one in (row for r in found.values() for row in r.indirect):
        assert one.advice == LOOK
        assert one.derived
        assert all(look.without is None for look in one.looks)
    # In two cases of the list itself one counted as well, and the list says so.
    beside = {one.customer for r in found.values() for one in r.rows if one.derived}
    assert beside == {"C0069", "C0077"}
    for customer in beside:
        assert run.note(row(found[A], customer)) == "a derived pattern counted, too"


def test_a_case_whose_pattern_came_from_the_mistake_over_the_other_bank_is_missing() -> None:
    """The page says how many. With the turns of both banks, as before each had its own datapack, the lists
    name them."""
    missing = {}
    for seed in (102, 112):
        there = read("no_reuse", seed)
        wrong = wrong_confirmation(there, asyncio.run(replay(there, EXCHANGE)).sides)
        done = asyncio.run(replay(there, WITHDRAWN, wrong, whole=True))
        helds = [asyncio.run(R.read_meko(gateway(done.store, name), done.public)) for name in (A, B)]
        both = [turn for one in helds if one is not None for turn in one.turns]
        found = {}
        for name, one in zip((A, B), helds, strict=True):
            assert one is not None
            cases = R.case_list(done.sides[name].pipeline.decisions)
            for what, turns in (("own", one.turns), ("both", both)):
                listed = review(name, dataclasses.replace(one, turns=turns), cases, {RUNS[name]}).indirect
                found.setdefault(what, set()).update((name, case.case_id) for case in listed)
        assert found["own"] < found["both"]
        missing[seed] = len(found["both"] - found["own"])
    assert missing == {102: 1, 112: 2}
    page = " ".join((DOCS / "exchange.md").read_text("utf-8").split())
    assert "over one that only the other bank used: 3 such cases in 2 of the 40 worlds" in page


def test_where_the_score_is_not_that_of_a_world_without_the_mistake() -> None:
    """Two reasons, both outside the turn. In world 100 the search would have brought another pattern in the
    place of the wrong one. In world 113 no case would have been open: the exact identifiers of the wrong
    confirmation opened it."""
    differ = {
        (kind, one["seed"]): one["other_than_without_the_mistake"]
        for kind, counted in COUNTED.items() for one in counted["worlds"]
        if one.get("other_than_without_the_mistake")
    }  # fmt: skip
    assert set(differ) == {("no_reuse", 100), ("normal", 113), ("no_reuse", 113)}
    for kind, seed, how in (("no_reuse", 100, "behaviour"), ("no_reuse", 113, None)):
        [one] = differ[kind, seed]
        before = asyncio.run(replay(read(kind, seed), EXCHANGE))
        [decision] = [d for d in before.decisions if d["event_id"] == one["event_id"]]
        assert [decision["action"], decision["score"]] == one["never"] != one["without"]
        traces = [t for side in before.sides.values() for t in side.pipeline.traces]
        lines = [t for t in traces if t["event_id"] == one["event_id"]]
        matched = [p["how"] for t in lines for p in t["guard"]["pattern_matches"]]
        assert matched == ([how] if how else [])
        assert (decision["case_id"] is None) == (how is None)


# ----- a turn is untrusted ------------------------------------------------------------------------


def event_of(message: Mapping[str, Any]) -> str:
    return str(json.loads(message["input"])["event_id"])


def edited(
    held: Helds, event_id: str, edit: Callable[[dict[str, Any]], None], *, keep: bool = False
) -> Helds:
    """What Meko holds after somebody changed the turn of an event, or with ``keep`` added a changed copy."""
    [name] = [n for n, one in held.items() if any(event_of(turn) == event_id for turn in one.turns)]
    turns = []
    for message in held[name].turns:
        if event_of(message) == event_id:
            changed = json.loads(json.dumps(message))
            edit(changed)
            turns += [message, changed] if keep else [changed]
        else:
            turns.append(message)
    assert turns != list(held[name].turns)
    return held | {name: dataclasses.replace(held[name], turns=turns)}


def sets(**values: Any) -> Callable[[dict[str, Any]], None]:
    return lambda message: message["metadata"].update(values)


BLOCKED = "ev-00468"  # C0020 of bank B, whose block would have been a hold


@pytest.mark.parametrize(
    ("edit", "why"),
    [
        (sets(score=99), R.OTHER_SCORE),
        (sets(action="hold"), R.OTHER_SCORE),
        (sets(risk_parts=["part=login risk=400 by=rules"]), R.OTHER_SCORE),
        (sets(step_up_at=10), R.OTHER_SCORE),
        (sets(action="arrest"), R.NOT_READ),
        (sets(case_id="case-0099"), R.NOT_READ),
        (sets(event_id="ev-00001"), R.NOT_READ),
        (sets(record="something else"), R.NOT_READ),
        (sets(signed_patterns=["pattern_id=pattern-1"]), R.NOT_READ),
        (sets(signed_patterns=7), R.NOT_READ),
        (sets(action=["block"]), R.NOT_READ),
        (sets(case_id=["case-0001"]), R.NOT_READ),
        (sets(run_id=["r"]), R.NOT_READ),
        (sets(score="1" * 5000), R.NOT_READ),
        (sets(risk_parts=["part=fax risk=40 by=rules"]), R.OTHER_SCORE),
        (sets(exchange="another form"), R.NO_SIGNERS),
        (sets(signed_patterns=[]), R.NO_SIGNERS),
        (lambda m: m.update(metadata=None), R.NOT_READ),
        (lambda m: m["metadata"].update(
            risk_parts=[p.replace("by=rules", "by=model") for p in m["metadata"]["risk_parts"]]), R.A_MODEL),
    ],
)  # fmt: skip
def test_a_turn_that_does_not_add_up_is_one_to_look_at(
    held: Helds, own: dict[str, dict[str, Own]], edit: Callable[[dict[str, Any]], None], why: str
) -> None:
    one = row(of(B, edited(held, BLOCKED, edit), own), "C0020")
    assert (one.advice, one.shown.without, one.shown.unsaid) == (LOOK, None, why)
    assert why in run.note(one)


@pytest.mark.parametrize("edit", [sets(score=99), sets(action="allow"), sets(step_up_at=10)])
def test_a_turn_that_does_not_add_up_and_lists_no_pattern_is_not_dropped(
    held: Helds, own: dict[str, dict[str, Own]], edit: Callable[[dict[str, Any]], None]
) -> None:
    """Its customer would be missing in the list, although the turn may have left the pattern out."""
    touched = {look.event_id for one in of(B, held, own).rows for look in one.looks}
    plain = next(
        turn for turn in held[B].turns
        if (event_id := json.loads(turn["input"])["event_id"]) in own[B] and event_id not in touched
        and [o.customer for o in own[B].values()].count(own[B][event_id].customer) == 1
        and not turn["metadata"].get("confirmed_patterns")
    )  # fmt: skip
    event_id = json.loads(plain["input"])["event_id"]
    one = row(of(B, edited(held, event_id, edit), own), own[B][event_id].customer)
    assert (one.advice, one.shown.event_id, one.shown.unsaid) == (LOOK, event_id, R.OTHER_SCORE)


def test_a_second_turn_of_the_same_decision_leaves_nothing_to_say(
    held: Helds, own: dict[str, dict[str, Own]]
) -> None:
    def forged(message: dict[str, Any]) -> None:
        """A turn that adds up, and would keep the block: the pattern counts under another hash."""

        def other(match: re.Match[str]) -> str:  # the keys are new in every run, so any digit may be there
            return "sha256=" + ("1" if match[1] == "0" else "0")

        rows = message["metadata"]["signed_patterns"]
        message["metadata"]["signed_patterns"] = [re.sub("sha256=(.)", other, r) for r in rows]

    assert not [r for r in of(B, edited(held, BLOCKED, forged), own).rows if r.customer == "C0020"]
    one = row(of(B, edited(held, BLOCKED, forged, keep=True), own), "C0020")
    assert (one.advice, one.shown.unsaid) == (LOOK, R.TWO_TURNS)
    same = edited(held, BLOCKED, lambda m: m.update(message_id="a copy"), keep=True)
    assert row(of(B, same, own), "C0020").advice == LOWER
    # An unreadable turn that names another run is not the detector's. One that names its run may be damaged.
    ordinary = edited(held, BLOCKED, sets(record="something else", run_id="an-arm"), keep=True)
    found = of(B, ordinary, own)
    assert (row(found, "C0020").advice, found.left_out) == (LOWER, 1)
    damaged = edited(held, BLOCKED, sets(record="something else"), keep=True)
    assert row(of(B, damaged, own), "C0020").shown.unsaid == R.TWO_TURNS


def test_the_pattern_is_told_by_its_hash_and_not_by_its_name(
    held: Helds, own: dict[str, dict[str, Own]]
) -> None:
    def renamed(message: dict[str, Any]) -> None:
        for name in ("signed_patterns", "confirmed_patterns"):
            rows = message["metadata"][name]
            message["metadata"][name] = [re.sub("(pattern(?:_id)?)=pattern-1", r"\1=other", r) for r in rows]

    assert row(of(B, edited(held, BLOCKED, renamed), own), "C0020").advice == LOWER
    [lesson] = held[B].withdrawn
    for other in ({"sha256": "0" * 64}, {"signer": "0" * 64}, {"run": "b-2"}, {"pattern_id": "pattern-2"}):
        another = {dataclasses.replace(lesson, **other): held[B].withdrawn[lesson]}
        assert of(B, held | {B: dataclasses.replace(held[B], withdrawn=another)}, own).rows == ()


def test_a_turn_about_nobody_of_the_bank_is_left_out_and_never_shown(
    held: Helds, own: dict[str, dict[str, Own]]
) -> None:
    """Somebody who reaches both banks' own datapacks logs a decision on a customer of bank A under bank B's
    run in each of them."""
    planted = edited(held, "ev-00590", sets(run_id=RUNS[B]), keep=True)
    [forged] = [turn for turn in planted[A].turns if turn not in held[A].turns]
    planted[B] = dataclasses.replace(held[B], turns=[*held[B].turns, forged])
    before, after = of(B, held, own), of(B, planted, own)
    assert (after.rows, after.indirect, after.left_out) == (before.rows, before.indirect, 1)
    assert of(A, planted, own).left_out == 1
    assert row(of(A, planted, own), "C0055") == row(of(A, held, own), "C0055")
    assert "C0055" not in str(after)


def test_what_is_no_turn_at_all_takes_no_other_turn_with_it(
    held: Helds, own: dict[str, dict[str, Own]]
) -> None:
    junk: list[dict[str, Any]] = [
        {}, {"input": None}, {"input": "[]"}, {"input": '{"event_id": 7}'}, {"input": '{"event_id": "x"}'},
        {"input": '{"event_id": "x"}', "metadata": "{" * 5000},
        {"input": "{[]: 1}"}, {"input": "[" * 100_000},
        {"input": '{"event_id": "x"}', "metadata": "[" * 100_000},
    ]  # fmt: skip
    more = held | {B: dataclasses.replace(held[B], turns=[*junk, *held[B].turns])}
    assert of(B, more, own) == of(B, held, own)


def test_a_missing_turn_is_said(held: Helds, own: dict[str, dict[str, Own]]) -> None:
    def left(*events: str) -> Helds:
        return {
            name: dataclasses.replace(one, turns=[m for m in one.turns if event_of(m) not in events])
            for name, one in held.items()
        }

    one = row(of(B, left(BLOCKED), own), "C0020")
    assert (one.advice, one.shown.then, one.shown.unsaid) == (LOOK, None, R.NO_TURN)
    assert run.said(one.shown) == ("not known", "cannot be said")
    # Without its first turn, the case of C0069 is still one that was blocked for other reasons.
    kept = row(of(A, left("ev-00516"), own), "C0069")
    assert kept.advice == KEEP
    assert f"ev-00516: {R.NO_TURN}" in run.note(kept)
    # A decision that no withdrawn pattern touched is one to look at too, once its turn is missing.
    other = next(e for e, o in own[B].items() if o.customer not in {*TOUCHED[B], "C0008", "C0070", "C0126"})
    assert row(of(B, left(other), own), own[B][other].customer).advice in (LOOK, KEEP)


# ----- the rule -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("then", "without", "advice"),
    [
        ("block", "block", KEEP), ("block", "hold", LOWER), ("block", "step_up", PROOF),
        ("block", "allow", RELEASE), ("hold", "hold", KEEP), ("hold", "step_up", PROOF),
        ("hold", "allow", RELEASE), ("step_up", "step_up", KEEP), ("step_up", "allow", RELEASE),
        ("step_up", "block", KEEP), ("allow", "allow", NOTHING),
    ],
)  # fmt: skip
def test_the_advice_is_a_rule_of_two_actions(then: str, without: str, advice: str) -> None:
    assert R.advise(then, without) == advice
    assert advice in R.ADVICE


# ----- the bank's own confirmations ---------------------------------------------------------------


Says = dict[str, tuple[Confirmation, ...]]


def test_what_the_bank_s_analyst_confirmed_stays(
    world: World, wrong: Wrong, held: Helds, own: dict[str, dict[str, Own]], said: Says
) -> None:
    plain, found = ({n: of(n, held, own, *(said[n] if on else ())) for n in (A, B)} for on in (False, True))
    rows = {one.customer: one for name in (A, B) for one in found[name].rows}
    assert {customer: one.advice for customer, one in rows.items()} == {
        "C0020": LOWER, "C0086": CONFIRMED, "C0077": CONFIRMED, "C0069": KEEP, "C0055": KEEP,
    }  # fmt: skip
    # Bank B's analyst confirmed the attack on C0086 a day after the block, before the withdrawal.
    attacked = rows["C0086"]
    assert attacked.shown.then == Outcome("block", 88)
    assert attacked.confirmed_at == epoch(attacked.shown.ts) + 24 * 3600 < wrong.withdrawn_at
    assert (attacked.by_actions, rows["C0077"].by_actions) == (LOWER, KEEP)
    # No label is used: C0069 was attacked too, but no analyst has confirmed that.
    [silent] = [c for c in world.truth.campaigns if c["victim_account_id"] == "C0069"]
    assert not silent["analyst_confirmed"]
    # The cases of the list and all that is said of them are the same, and only the advice is another one.
    for name in (A, B):
        for part in ("rows", "indirect"):
            before = {one.case_id: one for one in getattr(plain[name], part)}
            after = {
                one.case_id: dataclasses.replace(
                    one, advice=one.by_actions or one.advice, confirmed_at=None, by_actions=""
                )
                for one in getattr(found[name], part)
            }
            assert before == after
    look = {one.customer for name in (A, B) for one in found[name].indirect if one.advice == LOOK}
    assert look == {"C0139", "C0126"}


def test_only_what_was_known_when_the_list_was_made_counts(
    held: Helds, own: dict[str, dict[str, Own]]
) -> None:
    case = own[B][BLOCKED].case_id
    moment = max(epoch(one.ts) for one in own[B].values())
    assert moment > max(epoch(why["at"]) for why in held[B].withdrawn.values())

    def advice(named: str, at: int, withdrawn_at: int | None = None) -> str:
        return row(of(B, held, own, Confirmation(frozenset({named}), at, withdrawn_at)), "C0020").advice

    assert advice(case, moment - 1) == CONFIRMED
    assert advice(case, moment) == LOWER
    assert advice(case, 0, withdrawn_at=moment) == LOWER
    assert advice(case, 0, withdrawn_at=moment + 1) == CONFIRMED
    assert advice(next(one.case_id for one in own[B].values() if one.case_id != case), 0) == LOWER
    # A list right after a withdrawal later than every decision: the withdrawal is the moment.
    [(lesson, why)] = held[B].withdrawn.items()
    late = held | {B: dataclasses.replace(held[B], withdrawn={lesson: {**why, "at": _iso(moment + 60)}})}
    found = of(B, late, own, Confirmation(frozenset({case}), moment + 59))
    assert row(found, "C0020").advice == CONFIRMED


def test_the_withdrawn_confirmation_itself_does_not_count(
    wrong: Wrong, held: Helds, own: dict[str, dict[str, Own]], said: Says
) -> None:
    [mistake] = [one for one in said[B] if one.withdrawn_at is not None]
    assert (mistake.at, mistake.withdrawn_at) == (wrong.confirmed_at, wrong.withdrawn_at)
    assert all(one.withdrawn_at is None for one in said[A])
    same = dataclasses.replace(mistake, cases=frozenset({own[B][BLOCKED].case_id}))
    assert row(of(B, held, own, same), "C0020").advice == LOWER


def test_any_event_of_the_case_is_enough(done: Run) -> None:
    """Also one at which nothing was new, so that the detector logged no turn."""
    result = done.sides[B].result()
    quiet = next(d for d in result.decisions if d["case_id"] and not d["agent_called"])
    loose = next(d for d in result.decisions if not d["case_id"])
    feed = [
        {"event_ids": [loose["event_id"], quiet["event_id"], "x"], "confirmed_at": 1, "withdrawn_at": None}
    ]
    one = dataclasses.replace(result, stats={"feed": feed})
    assert R.confirmations(one) == (Confirmation(frozenset({quiet["case_id"]}), 1),)


def test_the_bank_needs_no_turn_to_know_its_own_confirmation(
    held: Helds, own: dict[str, dict[str, Own]]
) -> None:
    gone = held | {
        B: dataclasses.replace(held[B], turns=[m for m in held[B].turns if event_of(m) != BLOCKED])
    }
    one = row(of(B, gone, own, Confirmation(frozenset({own[B][BLOCKED].case_id}), 0)), "C0020")
    assert (one.advice, one.by_actions) == (CONFIRMED, LOOK)
    assert run.note(one) == f"on 1 Jan 00:00; {BLOCKED}: {R.NO_TURN}"
    allowed = R.Row("C0001", "case-0001", NOTHING, one.shown, one.looks)
    assert R._confirmed(allowed, {"case-0001": 1}) == allowed


def test_the_mistake_is_never_a_reason_to_change_a_confirmed_attack() -> None:
    """In the count: what the list still advises to change, and the one of it that is an attack."""
    for kind in KINDS:
        cases = [(w["seed"], case) for w in COUNTED[kind]["worlds"] for case in w.get("cases", ())]
        changes = [(seed, case) for seed, case in cases if run.advised(case)]
        assert all("by_actions" in case for _, case in cases if case["advice"] == CONFIRMED)
        attacked = [(seed, case["customer"], case["advice"]) for seed, case in changes if not case["genuine"]]
        assert attacked == [(107, "C0150", PROOF)]
        total = COUNTED[kind]["total"]
        assert len(changes) == total["changes_advised"] == 5
        assert total["cases_changed"] - total["changes_advised"] == 1  # C0086 in world 101
        assert sum(case["advice"] == CONFIRMED for _, case in cases) == total["cases_confirmed"] == 8


# ----- reading Meko -------------------------------------------------------------------------------


def test_the_review_stores_nothing_in_meko(done: Run) -> None:
    def kept() -> str:
        store = done.store
        return repr((store.messages, store.memories, store.files, store.artifacts, store.tokens))

    before, sent = kept(), len(done.store.calls)
    reader = ReadOnly(done.store, reads=READS | LISTING)
    assert asyncio.run(R.read_meko(gateway(reader), done.public)) is not None
    assert kept() == before
    used = {tool for tool, _ in done.store.calls[sent:]}
    assert used == {"conversation_create", "conversation_list", "conversation_get", "memory_get_all"}


@pytest.mark.parametrize("tool", ["memory_get_all", "conversation_list"])
def test_without_the_withdrawals_or_the_turns_there_is_no_list(
    world: World, done: Run, tool: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: Any) -> Any:
        raise MekoError(tool, "internal error")

    monkeypatch.setattr(FakeMeko, f"_{tool}", refuse)
    assert asyncio.run(R.read_meko(gateway(done.store), done.public)) is None
    results = {name: side.result() for name, side in done.sides.items()}
    with pytest.raises(RuntimeError, match="no review list"):
        asyncio.run(run.of(world, done.store, done.public, results))


def test_a_conversation_that_cannot_be_read_leaves_its_decisions_to_look_at(
    done: Run, own: dict[str, dict[str, Own]], monkeypatch: pytest.MonkeyPatch
) -> None:
    [lost] = {m["conversation_id"] for m in done.store.messages.values()
              if json.loads(m["input"])["event_id"] == BLOCKED}  # fmt: skip
    get = FakeMeko._conversation_get

    def broken(self: FakeMeko, args: dict[str, Any]) -> Any:
        if args["conversation_id"] == lost:
            raise MekoError("conversation_get", "internal error")
        return get(self, args)

    monkeypatch.setattr(FakeMeko, "_conversation_get", broken)
    found = asyncio.run(R.read_meko(gateway(done.store), done.public))
    assert found is not None
    one = row(of(B, {B: found}, own), "C0020")
    assert (one.advice, one.shown.unsaid) == (LOOK, R.NO_TURN)
    assert (found.unread, of(B, {B: found}, own).unread) == (1, 1)
    # It is no conversation of the other bank, whose list lacks nothing.
    other = asyncio.run(R.read_meko(gateway(done.store, A), done.public))
    assert other is not None
    assert other.unread == 0
    named = run.Reviewed((), {B: of(B, {B: found}, own)}, frozenset())
    assert "  1 conversations could not be read, so an indirect case may be missing" in run.lines(named)


def test_only_a_withdrawal_that_its_signer_signed_makes_a_list(held: Helds, done: Run) -> None:
    [(ref, why)] = held[B].withdrawn.items()
    assert (ref.signer, why["by"]) == (done.public[B], B)
    stranger = asyncio.run(R.read_meko(gateway(done.store), {A: done.public[A]}))
    assert stranger is not None
    assert stranger.withdrawn == {}
    assert any(m.text.startswith("rta-withdrawn-pattern/v1") for m in done.store.memories[PATTERNS].values())


# ----- the command, the count and the page --------------------------------------------------------


def test_the_command_prints_both_lists(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["exchange", "--review"]) == 0
    said = capsys.readouterr().out
    assert "Bank B's pattern-1: withdrawn 10 Nov 07:12, because the customer was genuine." in said
    first, second = said.split("\nBank B: ")
    for name, text in ((A, first), (B, second)):
        assert set(re.findall(r"^  (C\d{4})  ", text, re.MULTILINE)) == TOUCHED[name]
    assert re.search(r"C0020  8 Nov 16:39 +blocked, 86 +without it held, 79 +lower to a hold", second)
    assert "Evaluator's view, no part of the advice: genuine are C0020, C0055." in said
    assert "what the bank's own analyst has confirmed stays" in said
    assert re.search(r"C0086  7 Nov 19:20 .+ keep: your analyst has confirmed.+\n +on 8 Nov 19:20\n", said)
    assert "  indirect, only for a look: C0126." in second
    assert "  indirect, confirmed by its analyst: C0008, C0070." in second
    assert "A detector's turn is not signed" in said
    assert "FakeMeko" in said


@pytest.mark.parametrize("more", [["--complete-turns"], ["--memory", "live"], ["--publish", "x"]])
def test_the_command_refuses_what_does_not_go_together(more: list[str]) -> None:
    assert main(["exchange", "--review", *more]) == 2


def test_the_committed_count_comes_out_again() -> None:
    committed = {(kind, one["seed"]): one for kind in KINDS for one in COUNTED[kind]["worlds"]}
    for world_of in ((story.KIND, story.SEED), ("no_reuse", 100), ("normal", 113), ("no_reuse", 107)):
        assert run.count(world_of) == committed[world_of]
    for kind in KINDS:
        assert run.total(COUNTED[kind]["worlds"]) == COUNTED[kind]["total"]


def test_the_command_counts_and_writes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    study = run.study
    monkeypatch.setattr(run, "study", lambda processes: study((110,), processes))
    assert main(["exchange", "--review", "--count", "--processes", "1", "--out", str(tmp_path)]) == 0
    written = json.loads((tmp_path / "exchange-review.json").read_text("utf-8"))["kinds"]
    assert not (tmp_path / "exchange.json").exists()
    said = capsys.readouterr().out
    assert said.count("changed what 1 of them come to, in 1 worlds (1 of genuine customers)") == 2
    assert said.count("The list advises to change 1, in 1 worlds (1 of genuine customers)") == 2
    for kind in KINDS:
        assert written[kind]["worlds"] == [w for w in COUNTED[kind]["worlds"] if w["seed"] == 110]


def test_the_page_says_what_was_counted(held: Helds, own: dict[str, dict[str, Own]], said: Says) -> None:
    page = (DOCS / "exchange.md").read_text("utf-8")
    section = page.partition("## The review list\n")[2].partition("\n## ")[0]
    text = " ".join(section.split())
    assert 0 < len(re.sub(r"```.*?```", "", section, flags=re.DOTALL).split()) <= 350
    totals = [COUNTED[kind]["total"] for kind in KINDS]
    changed = [{w["seed"] for w in COUNTED[kind]["worlds"] if run.changed(w)} for kind in KINDS]
    assert changed[0] == changed[1]  # the page gives one number for both kinds
    for name in (
        "cases",
        "cases_changed",
        "genuine_cases_changed",
        "with_an_action_changed",
        "changes_advised",
    ):
        assert totals[0][name] == totals[1][name]
    one = totals[0]
    every = sum(t["decisions"] for t in totals)
    other = sum(t["decisions_other_than_without_the_mistake"] for t in totals)
    lists = [of(name, held, own, *said[name]) for name in (A, B)]
    words = {1: "One", 2: "two", 3: "Three", 5: "five"}
    rows = [row for found in lists for row in found.rows]
    actions = [row.by_actions or row.advice for row in rows]
    indirect = [row.advice for found in lists for row in found.indirect]
    for words_of in (
        f"In world {story.SEED} the mistake touched {words[len(rows)]} customers",
        f"{words[actions.count(KEEP)]} were blocked without it, too",
        f"{words[actions.count(LOWER)].capitalize()} would be holds without it",
        "Bank B's analyst confirmed that attack a day after the block",
        f'So one is left, the genuine customer C0020: "{LOWER}"',
        f"counted for {words[len(indirect)]} more customers: {words[indirect.count(CONFIRMED)].lower()}"
        f" confirmed attacks, and {words[indirect.count(LOOK)]} for a look",
        f"In {one['with_an_action_changed']} of the 20 development worlds",
        f"{one['cases_changed']} of the {one['cases']} cases that it touched",
        f"{one['genuine_cases_changed']} of them of genuine customers",
        f"The list advises to change {one['changes_advised']} of the {one['cases_changed']}",
        "The fifth (C0150, world 107) was really attacked, but no analyst had confirmed it",
        f"in {every - other} of {every} decisions",
    ):
        assert words_of in text, words_of
    assert not any(t["with_a_mistake"] < t["with_a_case_touched"] for t in totals)
