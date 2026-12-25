"""A person's signed decision about a case of the review list (``rta.detect.exchange_decision``,
docs/exchange.md, "A person decides"): what it holds, what counts when it is read back, and that no detector
decides otherwise for it. FakeMeko and rules agents only."""

from __future__ import annotations

import argparse
import asyncio
import copy
import dataclasses
import functools
import json
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.commands import exchange as command
from rta.detect import exchange_count
from rta.detect import exchange_decision as D
from rta.detect import exchange_decision_run as run
from rta.detect import exchange_review as R
from rta.detect import exchange_story as story
from rta.detect.exchange import Exchange, Ref, canonical, new_key
from rta.detect.exchange_count import EXCHANGE, WITHDRAWN, Run, replay
from rta.detect.exchange_review_run import Reviewed
from rta.detect.exchange_world import PACKS, RUNS, A, B, wrong_confirmation
from rta.detect.features import epoch
from rta.detect.second import read
from rta.memory import FakeMeko, MemoryGateway

DOCS = Path(__file__).parents[1] / "docs"
AT = epoch("2026-11-10T07:12:00Z")


@pytest.fixture(scope="module")
def told() -> tuple[Run, Reviewed]:
    return asyncio.run(run.story(story.SEED))


@pytest.fixture(scope="module")
def done(told: tuple[Run, Reviewed]) -> Run:
    return told[0]


@pytest.fixture(scope="module")
def row(told: tuple[Run, Reviewed]) -> R.Row:
    bank, one = run.chosen(told[1])
    assert (bank, one.customer, one.advice) == (B, "C0020", R.LOWER)
    return one


@pytest.fixture(scope="module")
def bank(done: Run) -> Exchange:
    exchange: Exchange = done.sides[B].memory.exchange
    return exchange


@pytest.fixture(scope="module")
def lesson(bank: Exchange) -> Ref:
    [ref] = bank.withdrawn
    return ref


def turn(signed: tuple[str, str] | None, name: str = "one", **more: Any) -> dict[str, Any]:
    """A stored turn that says it is a person's decision."""
    metadata = {"record": D.RECORD} | (
        dict(zip(("signed", "signature"), signed, strict=True)) if signed else {}
    )
    return {"message_id": name, "input": D.INPUT, "output": "", "metadata": metadata} | more


def found(done: Run, *turns: Mapping[str, Any], name: str = B) -> D.Found:
    side = done.sides[name]
    exchange = side.memory.exchange
    own = R.case_list(side.pipeline.decisions)
    return D.read(turns, exchange, set(exchange.withdrawn), own, {RUNS[name]})


def signed(exchange: Exchange, content: str) -> tuple[str, str]:
    """Any content with a good signature of this bank."""
    key = D.Ed25519PrivateKey.from_private_bytes(exchange.key)
    return content, key.sign(D.DOMAIN + content.encode()).hex()


# ----- the statement ------------------------------------------------------------------------------


def test_the_statement_holds_what_was_decided_and_names_no_customer(
    done: Run, bank: Exchange, row: R.Row, lesson: Ref
) -> None:
    content, _ = D.sign(bank, row, lesson, D.RELEASE, AT)
    said = json.loads(content)
    assert said == {
        "advice": D.HOLD, "at": AT, "case_id": row.case_id, "datapack": bank.datapack,
        "decision": D.RELEASE, "events": ["ev-00468"],
        "pattern": {"pattern_id": "pattern-1", "run": "b-1", "sha256": lesson.sha256, "signer": bank.signer},
        "reason": D.HARMLESS, "run": "b-1", "signer": bank.signer,
    }  # fmt: skip
    [one] = [m for m in kept(done, row, D.RELEASE).messages.values() if m["input"] == D.INPUT]
    assert "A person decided to release the customer." in one["output"]
    assert "Signed with the bank's key, not the person's." in one["output"]
    # Nothing in the turn is a customer or one of their identifiers.
    world = read(story.KIND, story.SEED)
    stored = json.dumps(one)
    assert not re.search(r"\bC\d{4}\b", stored)
    of_customer = [e for e in world.events if e["account_id"] == row.customer]
    named = {v for e in of_customer for k, v in _values(e) if k not in ("event_id", "ts", "type")}
    identifiers = {v for v in named if re.search(r"\d", v) and len(v) > 5}
    assert {v.partition("-")[0] for v in identifiers} >= {"fp", "s", "py"}  # devices, sessions, payees
    assert not {v for v in identifiers if v in re.sub("[0-9a-f]{32,}", "", stored)}  # without keys and hashes


def _values(value: Any, key: str = "") -> list[tuple[str, str]]:
    """Every single value in an event, also inside another one, with its name."""
    if isinstance(value, dict):
        return [found for name, inner in value.items() for found in _values(inner, name)]
    if isinstance(value, list):
        return [found for inner in value for found in _values(inner, key)]
    return [(key, str(value))]


def kept(done: Run, row: R.Row, decision: str) -> FakeMeko:
    """A copy of the replay's FakeMeko that holds the decision."""
    store, exchange = copy.deepcopy(done.store), done.sides[B].memory.exchange
    [ref] = exchange.withdrawn
    gateway = MemoryGateway(store, PACKS[B], agent_id=run.AGENT, run_id="b-1-decisions")
    said = D.sign(exchange, row, ref, decision, AT)
    turns = {asyncio.run(D.log(gateway, *said)) for _ in range(2)}
    assert len(turns) == 1  # the same statement is stored once
    assert turns < store.messages.keys()
    return store


@pytest.mark.parametrize(
    ("advice", "decision", "reason"),
    [(D.HOLD, D.HOLD, D.ADVISED), (D.HOLD, D.RELEASE, D.HARMLESS), (D.HOLD, D.KEEP, D.ENOUGH),
     (D.KEEP, D.KEEP, D.ADVISED), (D.KEEP, D.RELEASE, D.HARMLESS), (D.LOOK, D.KEEP, D.ENOUGH),
     (D.LOOK, D.HOLD, D.HARMLESS), (D.RELEASE, D.PROOF, D.ENOUGH), (D.PROOF, D.HOLD, D.ENOUGH),
     (D.PROOF, D.RELEASE, D.HARMLESS)],
)  # fmt: skip
def test_the_reason_is_a_fixed_word(advice: str, decision: str, reason: str) -> None:
    assert D.reason_for(advice, decision) == reason
    assert reason in D.REASONS


def test_only_a_listed_case_and_a_withdrawn_pattern_can_be_decided(
    bank: Exchange, row: R.Row, lesson: Ref
) -> None:
    with pytest.raises(ValueError, match="a person decides one of"):
        D.sign(bank, row, lesson, "delete the customer", AT)
    with pytest.raises(ValueError, match="something to undo"):
        D.sign(bank, dataclasses.replace(row, advice=R.NOTHING), lesson, D.RELEASE, AT)
    with pytest.raises(ValueError, match="withdrawn"):
        D.sign(bank, row, dataclasses.replace(lesson, sha256="0" * 64), D.RELEASE, AT)
    with pytest.raises(ValueError, match="cannot be signed: at"):
        D.sign(bank, row, lesson, D.RELEASE, -1)
    assert set(D.ADVICE) == {*R.ADVICE} - {R.NOTHING}


# ----- reading it back ----------------------------------------------------------------------------


def test_a_decision_reads_back_as_it_was_signed(done: Run, bank: Exchange, row: R.Row, lesson: Ref) -> None:
    back = found(done, turn(D.sign(bank, row, lesson, D.RELEASE, AT)))
    [one] = back.counted
    assert back.refused == ()
    assert (one.case_id, one.run, one.events, one.pattern) == (row.case_id, "b-1", ("ev-00468",), lesson)
    assert (one.advice, one.decision, one.reason) == (D.HOLD, D.RELEASE, D.HARMLESS)
    assert one.at == "2026-11-10T07:12:00Z"
    # It is bank B's, so bank A's list has nothing to say about it.
    assert found(done, turn(D.sign(bank, row, lesson, D.RELEASE, AT)), name=A) == D.Found((), ())


def test_an_unsigned_a_changed_and_a_foreign_one_are_named_and_do_not_count(
    done: Run, bank: Exchange, row: R.Row, lesson: Ref
) -> None:
    content, signature = D.sign(bank, row, lesson, D.KEEP, AT)
    released = canonical({**json.loads(content), "decision": D.RELEASE, "reason": D.HARMLESS})
    key, public = new_key()
    stranger = dataclasses.replace(bank, key=key, trust={B: public, A: done.public[A]})
    other = done.sides[A].memory.exchange
    twisted = signature[:-1] + ("0" if signature[-1] != "0" else "1")
    said = json.loads(content)
    for bad, why in (
        (None, D.UNSIGNED),
        ((released, signature), D.BAD_SIGNATURE),
        ((content, twisted), D.BAD_SIGNATURE),
        (signed(stranger, canonical({**said, "signer": public})), D.UNKNOWN_SIGNER),
        (signed(stranger, content), D.BAD_SIGNATURE),  # it says it is the bank's, with another key
        (signed(other, canonical({**said, "signer": other.signer})), D.NOT_ITS_BANK),
        (signed(bank, canonical({**said, "datapack": "elsewhere"})), D.OTHER_DATAPACK),
        (signed(bank, canonical({**said, "pattern": {**said["pattern"], "sha256": "0" * 64}})),
         D.NOT_WITHDRAWN),
        (signed(bank, canonical({**said, "events": ["ev-00403"]})), D.NOT_ITS_CASE),  # of another case
        (signed(bank, canonical({**said, "events": ["ev-00590"]})), D.NOT_ITS_CASE),  # of bank A
        (signed(bank, canonical({**said, "run": "b-2"})), D.NOT_ITS_CASE),
        (signed(bank, canonical({**said, "note": "C0020"})), "malformed: fields"),
        (signed(bank, canonical({**said, "reason": "C0020 called"})), "malformed: reason"),
        (signed(bank, canonical({**said, "events": []})), "malformed: events"),
        (signed(bank, content + " "), "malformed: content"),
        ((content, "no signature"), "malformed: signature"),
    ):  # fmt: skip
        assert found(done, turn(bad)) == D.Found((), (("one", why),)), why
        # It takes nothing from the real one.
        both = found(done, turn(bad, "bad"), turn((content, signature)))
        assert [one.turn for one in both.counted] == ["one"]
        assert both.refused == (("bad", why),)
    assert {D.UNSIGNED, D.BAD_SIGNATURE, D.UNKNOWN_SIGNER, D.OTHER_DATAPACK} <= set(D.WHY_NOT)


def test_a_pattern_s_or_a_withdrawal_s_signature_is_none_on_a_decision(
    done: Run, bank: Exchange, row: R.Row, lesson: Ref
) -> None:
    from rta.detect.exchange import PATTERN_DOMAIN, WITHDRAWAL_DOMAIN

    content, _ = D.sign(bank, row, lesson, D.RELEASE, AT)
    key = D.Ed25519PrivateKey.from_private_bytes(bank.key)
    for domain in (PATTERN_DOMAIN, WITHDRAWAL_DOMAIN, b""):
        bad = (content, key.sign(domain + content.encode()).hex())
        assert found(done, turn(bad)).refused == (("one", D.BAD_SIGNATURE),)


def test_a_doubled_decision_counts_once_and_a_later_one_replaces_it(
    done: Run, bank: Exchange, row: R.Row, lesson: Ref
) -> None:
    first, other = (D.sign(bank, row, lesson, what, AT) for what in (D.KEEP, D.RELEASE))
    later = D.sign(bank, row, lesson, D.HOLD, AT + 60)
    twice = found(done, turn(first), turn(first, "copy"))
    assert ([one.turn for one in twice.counted], twice.refused) == (["one"], (("copy", D.COPY),))
    # The signed time decides, not the order in Meko.
    for turns in ((turn(first), turn(later, "later")), (turn(later, "later"), turn(first))):
        both = found(done, *turns)
        assert [(one.turn, one.decision) for one in both.counted] == [("later", D.HOLD)]
        assert both.refused == (("one", D.REPLACED),)
    # Two for the same time: nobody can say which is meant.
    tie = found(done, turn(first), turn(other, "other"))
    assert (tie.counted, tie.refused) == ((), (("one", D.TWO), ("other", D.TWO)))


def test_what_is_no_decision_is_passed_over_and_junk_takes_nothing_with_it(
    done: Run, bank: Exchange, row: R.Row, lesson: Ref
) -> None:
    good = turn(D.sign(bank, row, lesson, D.RELEASE, AT))
    nothing: list[dict[str, Any]] = [
        {}, {"input": None, "metadata": None}, {"input": ["x"], "metadata": {"record": ["x"]}},
        {"input": "x", "metadata": "[" * 100_000}, {"input": "x", "metadata": {"record": "rta-decision/1"}},
        *done.store.messages.values(),
    ]  # fmt: skip
    assert [one.turn for one in found(done, *nothing, good).counted] == ["one"]
    assert found(done, *nothing, good).refused == ()
    for metadata in ("[" * 100_000, "{", [], {"signed": 7, "signature": 7}, {"signed": "[" * 9000,
                     "signature": "0" * 128}, {"signed": '{"signer":[]}', "signature": "0" * 128},
                     {"signed": "é", "signature": "0" * 128}, {"signed": {}, "signature": []}):  # fmt: skip
        back = found(done, turn(None, "junk", metadata=metadata), good)
        assert [one.turn for one in back.counted] == ["one"]
        [(name, why)] = back.refused
        assert name == "junk"
        assert why == D.UNSIGNED or why.startswith("malformed")


# ----- what it changes: nothing -------------------------------------------------------------------


def test_the_list_is_the_same_with_the_decision_in_meko(done: Run, told: tuple[Run, Reviewed]) -> None:
    before = (len(done.store.messages), len(done.store.conversations), repr(done.store.memories))
    store = kept(done, run.chosen(told[1])[1], D.RELEASE)
    assert len(store.messages) == len(done.store.messages) + 1
    assert (len(done.store.messages), len(done.store.conversations), repr(done.store.memories)) == before
    for bank, side in done.sides.items():
        reader = MemoryGateway(store, PACKS[bank], agent_id="rta-reviewer", run_id="again")
        held = asyncio.run(R.read_meko(reader, done.public))
        assert held is not None
        own = R.case_list(side.pipeline.decisions)
        confirmed = R.confirmations(side.result().stats["feed"])
        assert R.review(bank, held, own, {RUNS[bank]}, confirmed) == told[1].banks[bank]


@pytest.mark.parametrize("verbatim", [False, True], ids=["as in the arms", "a memory from every input"])
def test_no_detector_decides_otherwise_after_it(
    row: R.Row, verbatim: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The decision reaches Meko while both detectors go on, right after the withdrawal; also when Meko makes
    a memory from the turn's input."""
    world = read(story.KIND, story.SEED)
    wrong = wrong_confirmation(world, asyncio.run(replay(world, EXCHANGE)).sides)
    assert wrong is not None
    monkeypatch.setattr(exchange_count, "FakeMeko", functools.partial(FakeMeko, verbatim_extraction=verbatim))
    without = asyncio.run(replay(world, WITHDRAWN, wrong, whole=True))
    logged, lockstep = [], exchange_count.lockstep

    async def with_a_person(world: Any, sides: Any, planter: Any) -> None:
        async def between(t: int) -> None:
            await planter(t)
            exchange = sides[B].memory.exchange
            if exchange.withdrawn and not logged:
                [ref] = exchange.withdrawn
                gateway = MemoryGateway(planter.store, PACKS[B], agent_id=run.AGENT, run_id="b-1-d")
                logged.append(await D.log(gateway, *D.sign(exchange, row, ref, D.RELEASE, t)))
                logged.append(t)

        await lockstep(world, sides, between)

    monkeypatch.setattr(exchange_count, "lockstep", with_a_person)
    after = asyncio.run(replay(world, WITHDRAWN, wrong, whole=True))
    assert logged[0] in after.store.messages
    assert sum(epoch(e["ts"]) >= logged[1] for e in world.events) > 100  # they went on for long
    assert after.decisions == without.decisions
    memories = [m.text for m in after.store.memories[str(PACKS[B].signals)].values()]
    assert memories.count(D.INPUT) == verbatim


def test_neither_the_live_run_nor_the_count_nor_an_arm_imports_it() -> None:
    """So the live run's calls and caps stay as tests/test_exchange_live.py counts them, and so do the count,
    the arms and the replays."""
    code = (
        "import sys; import rta.detect.exchange_live, rta.detect.exchange_count, rta.detect.exchange_process,"
        " rta.detect.exchange_review_run, rta.eval.harness, rta.detect.run;"
        " print([m for m in sys.modules if 'exchange_decision' in m])"
    )
    ran = subprocess.run(  # noqa: S603 - our own interpreter and our own words
        [sys.executable, "-c", code], capture_output=True, encoding="utf-8", check=True
    )
    assert ran.stdout.strip() == "[]"


# ----- the command and the page -------------------------------------------------------------------


def _ids(text: str) -> list[str]:
    return re.findall(r"\[([^\]]+)\]", text)


def test_the_command_tells_the_whole_life_of_the_case(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["exchange", "--review", "--decide", "release"]) == 0
    said = capsys.readouterr().out
    assert re.search(r"C0020  8 Nov 16:39 +blocked, 86 +without it held, 79 +lower to a hold", said)
    life = said.partition("A person at Bank B decides about C0020:\n")[2].partition("\n\n")[0]
    links = re.findall(r"^  \d\. (\d+ Nov \d\d:\d\d) +(.*)\n +(.*)$", life, re.MULTILINE)
    assert [(at, what) for at, what, _ in links] == [
        ("7 Nov 07:12", "Bank B's analyst taught the detectors a wrong lesson"),
        ("8 Nov 16:39", "Bank B's detector blocked C0020 at score 86"),
        ("10 Nov 07:12", "Bank B withdrew the lesson: it was learned from a genuine customer"),
        ("10 Nov 07:12", "Bank B's analyst decided to release the customer (the list advised: lower it to a"
                         " hold)"),
    ]  # fmt: skip
    taught, blocked, withdrew, decided = (_ids(ids) for *_, ids in links)
    assert blocked == ["ev-00468", "case-0003", "run b-1"]
    assert taught[:2] == ["confirmed-1", "pattern-1"]
    assert withdrew == taught[1:]  # the same pattern by its hash
    assert re.fullmatch(r"turn [0-9a-f]{12}", decided[0])
    assert decided[1] == "signature checked"
    assert "The bank's key signs the decision, not the person's." in said
    assert "the evaluator's view" in said
    assert "FakeMeko" in said


@pytest.mark.parametrize(("seed", "customer"), [(113, "C0048"), (114, "C0004")])
def test_in_two_worlds_the_list_itself_advises_a_release(
    seed: int, customer: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["exchange", "--review", "--decide", "advice", "--world", str(seed)]) == 0
    said = capsys.readouterr().out
    assert f"world {seed}" in said
    assert f"Bank B's detector blocked {customer} at score" in said
    assert "decided to release, and ask for one more proof (as the list advised)" in said


def test_the_command_s_words_are_the_module_s() -> None:
    parser = argparse.ArgumentParser()
    command.register(parser.add_subparsers())
    for argv in (["--decide", choice] for choice in run.CHOICES):
        assert parser.parse_args(["exchange", "--review", *argv]).decide == argv[1]
    for seed in run.WORLDS:
        assert parser.parse_args(["exchange", "--world", str(seed)]).world == seed
    with pytest.raises(SystemExit):
        parser.parse_args(["exchange", "--review", "--decide", "release", "--world", "2"])


@pytest.mark.parametrize(
    "argv",
    [["--decide", "keep"], ["--review", "--count", "--decide", "keep"], ["--review", "--world", "113"],
     ["--review", "--decide", "keep", "--memory", "live"]],
    ids=" ".join,
)  # fmt: skip
def test_the_command_refuses_what_does_not_go_together(argv: list[str]) -> None:
    assert main(["exchange", *argv]) == 2


def test_the_page_says_it_in_fifteen_lines() -> None:
    page = (DOCS / "exchange.md").read_text("utf-8")
    before, _, after = page.partition("## A person decides\n")
    assert before.rpartition("\n## ")[2].startswith("The review list\n")
    section = after.partition("\n## ")[0].strip()
    assert 0 < len(section.splitlines()) <= 15
    text = " ".join(section.split())
    for said in ("--review --decide release", "not the person's", "C0020", "evaluator's view", "FakeMeko"):
        assert said in text, said


def test_the_detector_lets_the_customer_s_next_events_through_by_itself(done: Run, row: R.Row) -> None:
    """The page says so: the decision is about the event that was stopped."""
    of_customer = [d for d in done.decisions if d["account_id"] == row.customer]
    later = [d for d in of_customer if d["ts"] > row.shown.ts]
    assert later[0]["ts"].startswith("2026-11-12")
    assert {d["action"] for d in later} == {"allow"}
    assert "C0020's next events, from 12 November, are allowed anyway" in (DOCS / "exchange.md").read_text(
        "utf-8"
    )
