"""The complete decision turns of the exchange (``rta.detect.exchange_record``): what a turn in Meko says of
who taught the detector, and that nothing else changes. FakeMeko and rules agents only."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import Mapping
from hashlib import sha256
from typing import Any

import pytest

from rta.cli import main
from rta.detect import decision_record, exchange_record
from rta.detect import exchange_process as process
from rta.detect import exchange_story as story
from rta.detect.decision_record import NotADecision, open_records, read_turn
from rta.detect.exchange import UNKNOWN_SIGNER, UNREAD, Exchange, new_key
from rta.detect.exchange_count import EXCHANGE, WITHDRAWN, replay
from rta.detect.exchange_detector import exchange_memory
from rta.detect.exchange_record import MAX_CHARS, encode, fit, part, read_part, render
from rta.detect.exchange_world import (
    PATTERNS,
    RUNS,
    A,
    B,
    BankPipeline,
    Local,
    Planter,
    Wrong,
    gateways,
    in_order,
    local,
    lockstep,
    open_local,
    plan,
    wrong_confirmation,
)
from rta.detect.second import World, read
from rta.memory import FakeMeko, MekoError, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS

BLOCK = "ev-01131"  # point 3 of the story: bank B stops an attack with a pattern of bank A
ADDED = ("decision_record", "case_file", "token_records")  # to a trace line
ADDED_TO_A_MEMORY = ("why", "matched_steps", "matched_channels")


@pytest.fixture(scope="module")
def world() -> World:
    return read(story.KIND, story.SEED)


@pytest.fixture(scope="module")
def wrong(world: World) -> Wrong:
    found = wrong_confirmation(world, asyncio.run(replay(world, EXCHANGE)).sides)
    assert found is not None
    return found


@dataclasses.dataclass
class Whole:
    store: FakeMeko
    sides: dict[str, Local]
    keys: dict[str, tuple[bytes, str]]


async def replay_whole(world: World, wrong: Wrong, store: FakeMeko) -> Whole:
    keys = {name: new_key() for name in (A, B)}
    trust = {name: public for name, (_, public) in keys.items()}
    sides = {}
    for name in (A, B):
        what = dataclasses.replace(plan(world, name, wrong, True), whole=True)
        sides[name] = await open_local(what, gateways(store, name), keys[name][0], trust)
    await lockstep(world, sides, Planter(store, wrong))
    return Whole(store, sides, keys)


@pytest.fixture(scope="module")
def whole(world: World, wrong: Wrong) -> Whole:
    return asyncio.run(replay_whole(world, wrong, FakeMeko()))


@pytest.fixture(scope="module")
def usual(world: World, wrong: Wrong) -> Any:
    return asyncio.run(replay(world, WITHDRAWN, wrong))


def turns(found: Whole) -> dict[str, Mapping[str, Any]]:
    return {json.loads(m["metadata"])["event_id"]: m for m in found.store.messages.values()}


def lines(found: Whole) -> dict[str, dict[str, Any]]:
    return {t["event_id"]: t for side in found.sides.values() for t in side.pipeline.traces}


def without(line: Mapping[str, Any]) -> dict[str, Any]:
    """A trace line without what the mode adds. A turn's id depends on its conversation, and complete turns
    start a new one after every 40."""
    line = {k: v for k, v in line.items() if k not in (*ADDED, "turn_message_id")}
    line["memories_used"] = [
        {k: v for k, v in m.items() if k not in ADDED_TO_A_MEMORY} for m in line["memories_used"]
    ]
    return line


# ----- the switch ---------------------------------------------------------------------------------


def test_the_mode_changes_no_decision_and_adds_to_the_trace_only(
    world: World, whole: Whole, usual: Any
) -> None:
    assert in_order(world, [side.result() for side in whole.sides.values()]) == usual.decisions
    for name, side in whole.sides.items():
        before = usual.sides[name].pipeline.traces
        assert [without(t) for t in side.pipeline.traces] == [without(t) for t in before]


def test_without_the_switch_no_turn_and_no_call_changes(usual: Any) -> None:
    assert not usual.store.artifacts
    assert {tool for tool, _ in usual.store.calls} == {
        "conversation_create", "conversation_add_message", "memory_add", "memory_search", "context_search",
        "memory_get_all",
    }  # fmt: skip
    for message in usual.store.messages.values():
        assert "plan" not in message
        assert set(json.loads(message.get("metadata") or "{}")) <= {"lineage"}
        assert set(json.loads(message["output"])) == {"score", "guard_allows_block"}
    result = usual.sides[A].result()
    assert set(result.stats) == {"exchange", "feed", "patterns"}
    assert result.case_files == []
    assert not any(key in t for t in result.traces for key in ADDED)


def test_the_plain_complete_turns_are_refused_because_they_name_no_signer(world: World) -> None:
    key, public = new_key()
    memory = exchange_memory(gateways(FakeMeko(), A), key, {A: public})
    records = asyncio.run(open_records(RUNS[A], memory, memory.gateways, enabled=True))
    with pytest.raises(ValueError, match="needs complete decision turns of its own"):
        BankPipeline(world.accounts, {}, memory, [], run_id=RUNS[A], records=records)
    with pytest.raises(ValueError, match="open_local"):
        local(dataclasses.replace(plan(world, A), whole=True), FakeMeko(), key, {A: public})


# ----- what the turn says -------------------------------------------------------------------------


def test_every_turn_in_meko_says_what_the_trace_says(whole: Whole) -> None:
    stored, traced = turns(whole), lines(whole)
    assert stored.keys() == traced.keys()
    assert len(stored) == len(whole.store.messages) > 100
    for event_id, message in stored.items():
        said, line = read_part(message), traced[event_id]
        assert said is not None
        assert said == line["decision_record"]["exchange"]
        assert decision_record.differences(read_turn(message), line) == []
        text = decision_record.render(read_turn(message))
        assert message["output"] == exchange_record.whole_text(text, said)
        counted = [p["pattern_id"] for p in said["patterns"] if p["counted"]]
        assert counted == [p["pattern_id"] for p in line["guard"]["pattern_matches"]]
        assert all(p["signed_by"] in (A, B) for p in said["patterns"])
        for value in json.loads(message["metadata"]).values():  # the only types that Meko is known to return
            assert isinstance(value, str | int) or all(isinstance(v, str) for v in value)
    assert all(side.result().stats["decision_records"]["turns_without_the_signers"] == 0
               for side in whole.sides.values())  # fmt: skip


def test_the_turn_of_the_story_s_block_names_signer_parents_and_withdrawal(whole: Whole) -> None:
    said = read_part(turns(whole)[BLOCK])
    assert said is not None
    public = {name: key for name, (_, key) in whole.keys.items()}
    assert said["detector"] == {"name": B, "key": public[B]}
    [lesson] = [p for p in said["patterns"] if p["counted"]]
    assert (lesson["pattern_id"], lesson["signed_by"], lesson["key"]) == (
        "bank-a/a-1/pattern-1",
        A,
        public[A],
    )
    above = {p["pattern_id"]: p for p in said["parents"] if p["of"] == lesson["pattern_id"]}
    assert {name: p["status"] for name, p in above.items()} == {
        "pattern-1": "withdrawn", "pattern-2": "valid"}  # fmt: skip
    assert {p["signed_by"] for p in above.values()} == {B}
    [gone] = said["withdrawals"]
    assert (gone["pattern_id"], gone["by"], gone["reason"]) == ("pattern-1", B, "genuine_customer")
    # The hash is the one of the signed content in Meko, which anybody can compute again.
    signed = [m.metadata["signed"] for m in whole.store.memories[PATTERNS].values() if "signed" in m.metadata]
    assert {lesson["sha256"], *(p["sha256"] for p in above.values())} <= {
        sha256(content.encode()).hexdigest() for content in signed
    }
    # The withdrawn pattern and its planted copy came back; the turn names it once, as not counted.
    assert [p["pattern_id"] for p in said["patterns"] if not p["counted"]] == ["pattern-1"]
    text = turns(whole)[BLOCK]["output"]
    assert "COUNTED: bank-a/a-1/pattern-1, signed by bank-a for its analyst's confirmed-1" in text
    assert (
        "pattern-1 of bank-b (withdrawn by bank-b at 2026-11-10T07:12:32Z, because the customer was" in text
    )


def test_a_case_that_lost_a_pattern_says_so_in_every_later_turn(whole: Whole) -> None:
    [revision] = whole.sides[A].pipeline.revisions
    later = [
        read_part(turns(whole)[t["event_id"]])
        for t in whole.sides[A].pipeline.traces
        if t["case_id"] == revision["case_id"] and t["ts"] >= revision["ts"]
    ]
    assert later
    for said in later:
        assert said is not None
        [loss] = said["lost"]
        assert (loss["event_id"], loss["why"]) == (revision["event_id"], "withdrawn")
        assert (loss["score_before"], loss["score"]) == (83, 74)
        assert loss["pattern_id"] in {w["pattern_id"] for w in said["withdrawals"]}
        assert f"this case lost {loss['pattern_id']} at {revision['event_id']}: withdrawn by" in render(said)


def test_each_turn_has_its_case_file_in_meko(whole: Whole) -> None:
    reader = MemoryGateway(whole.store, FAKE_DATAPACKS, agent_id="reader", run_id="r")
    for name, side in whole.sides.items():
        result = side.result()
        made = len(result.traces)
        assert result.stats["case_files"] == {"made": made, "stored": made, "failed": 0}
        last = result.traces[-1]["event_id"]
        found = asyncio.run(exchange_record.stored(reader, RUNS[name], last))
        assert found is not None
        assert found.case_file is not None
        assert sha256(found.case_file).hexdigest() == found.decision["case_file"]["sha256"]
        assert json.loads(found.case_file) == result.case_files[-1]
    assert asyncio.run(exchange_record.stored(reader, RUNS[A], "ev-99999")) is None


def test_no_private_key_no_customer_and_no_identifier_is_in_a_turn_or_a_case_file(
    world: World, whole: Whole
) -> None:
    held = json.dumps(list(whole.store.messages.values())) + "".join(
        data.decode() for data in whole.store.files.values()
    )
    for key, _ in whole.keys.values():
        assert key.hex() not in held
    for account in world.accounts:
        assert account["account_id"] not in held
    for event in world.events:
        for name, value in event["payload"].items():
            if name in ("device_id", "payee_id", "payee_account", "phone", "caller_number", "ip"):
                assert not value or str(value) not in held


# ----- when something fails -----------------------------------------------------------------------


def test_a_turn_says_when_the_withdrawals_could_not_be_read(world: World, wrong: Wrong) -> None:
    store = FakeMeko()

    def refuse(_args: Any) -> Any:
        raise MekoError("memory_get_all", "internal error")

    store._memory_get_all = refuse  # type: ignore[method-assign]
    found = asyncio.run(replay_whole(world, wrong, store))
    said = [read_part(m) for m in turns(found).values()]
    # An update without a signal in the window searches nothing, so nothing had to be read.
    unread = [s for s in said if s is not None and not s["withdrawals_read"]]
    assert unread
    assert all("could not be read, so no pattern recalled from Meko counts" in render(s) for s in unread)


def test_the_exchange_s_reasons_have_words() -> None:
    assert {UNKNOWN_SIGNER, UNREAD} <= set(decision_record.REASONS["patterns"])


def test_a_part_that_cannot_be_made_costs_no_decision_and_no_turn(
    world: World, wrong: Wrong, usual: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: Any) -> Any:
        raise RuntimeError("a bug")

    monkeypatch.setattr(exchange_record, "part", broken)
    found = asyncio.run(replay_whole(world, wrong, FakeMeko()))
    results = {name: side.result() for name, side in found.sides.items()}
    assert in_order(world, results.values()) == usual.decisions
    assert len(found.store.messages) == len(usual.store.messages)
    for result in results.values():
        assert result.stats["decision_records"]["turns_without_the_signers"] == len(result.traces)
    assert all(read_part(m) is None for m in turns(found).values())
    assert all(read_turn(m) for m in turns(found).values())


def test_a_turn_that_is_not_complete_names_no_signer_and_the_trace_says_none(
    world: World, wrong: Wrong, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: Any) -> Any:
        raise RuntimeError("a bug")

    monkeypatch.setattr(decision_record, "fit", broken)
    found = asyncio.run(replay_whole(world, wrong, FakeMeko()))
    for side in found.sides.values():
        result = side.result()
        assert result.stats["decision_records"]["turns_without_the_signers"] == len(result.traces)
        assert not any("exchange" in t["decision_record"] for t in result.traces)
    assert not any("rta-exchange/1" in str(m) for m in found.store.messages.values())


def test_a_case_file_that_meko_did_not_take_is_said_and_the_story_is_told(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse(*_args: Any) -> Any:
        raise MekoError("artifact_put", "internal error")

    monkeypatch.setattr(FakeMeko, "_artifact_put", refuse)
    assert main(["exchange", "--complete-turns"]) == 0
    said = capsys.readouterr().out
    assert "5. What the trace of the attack in point 3 says" in said
    assert "BLOCK case-0016" in said
    assert "Its case file is missing in Meko." in said
    assert story.kept_lines(None) == ["Meko holds no complete turn of the decision of point 3."]


# ----- the form and the length --------------------------------------------------------------------


def many(patterns: int, parents: int) -> dict[str, Any]:
    keys = [new_key(), new_key()]
    trust = {"bank-a": keys[0][1], "bank-b": keys[1][1]}
    writer = Exchange("pack", "a-1", "agent", keys[0][0], trust)
    reader = Exchange("pack", "b-1", "agent", keys[1][0], trust)
    metadata = {"signals": ["credential_change"], "steps": [["device", ["credential_change"], 0]]}
    refs: list[Any] = []
    for number in range(patterns + parents):
        writer.confirming = (1_700_000_000 + number, tuple(refs[:parents]) if number >= parents else ())
        signed = writer.sign(
            f"confirmed-{number + 1}", "text", {**metadata, "pattern_id": f"pattern-{number + 1}"}
        )
        refs.append(writer.signed_for(f"confirmed-{number + 1}"))
        reader._know(json.loads(signed["signed"]), signed["signed"])
    names = [reader.known[ref].name for ref in refs[parents:]]
    taken = [writer.withdraw(f"confirmed-{parents + n}", 1_700_009_999, "wrong_events")[1]
             for n in range(2, patterns + 1)]  # fmt: skip
    reader.read(taken)
    recalled = [{"pack": "patterns", "pattern_id": name, "rejected": "withdrawn"} for name in names[1:]]
    return part(reader, names[:1], recalled, [])


def test_what_is_written_is_read_back_and_too_much_is_cut_but_never_what_counted() -> None:
    small, large = many(2, 2), many(12, 32)
    assert fit(small) == small
    short = fit(large)
    assert short["cut"]
    assert len(render(short)) + len(str(encode(short))) <= MAX_CHARS
    assert [p for p in short["patterns"] if p["counted"]] == [p for p in large["patterns"] if p["counted"]]
    assert "Left out for length: " in render(short)
    named = {p["pattern_id"] for p in (*short["patterns"], *short["parents"])}
    assert {w["pattern_id"] for w in short["withdrawals"]} <= named
    for said in (small, short):
        assert read_part({"metadata": json.dumps(encode(said))}) == said


@pytest.mark.parametrize(
    "changes",
    [
        {"detector": "name=bank-a"},
        {"signed_patterns": ["pattern=1"]},
        {"signed_patterns": ["'"]},
        {"lost_patterns": ["pattern_id=p event_id=e why=w score_before=x score=1"]},
        {"withdrawals": ["pattern_id=p"]},
        {"withdrawals": 7},
    ],
)
def test_a_damaged_part_is_refused(changes: dict[str, Any]) -> None:
    metadata = encode(many(2, 1)) | changes
    with pytest.raises(NotADecision, match="exchange record is damaged"):
        read_part({"metadata": metadata})


def test_a_turn_of_another_detector_has_no_such_part() -> None:
    assert read_part({"metadata": '{"record": "rta-decision/1"}'}) is None


# ----- two processes, and the command -------------------------------------------------------------


def test_two_processes_keep_the_same_whole_decisions_as_one(world: World, wrong: Wrong, whole: Whole) -> None:
    done = asyncio.run(process.together(world, wrong, whole=True))
    for name, result in done.results.items():
        ours = whole.sides[name].result()
        assert result.decisions == ours.decisions
        assert result.case_files == ours.case_files
        for line, one in zip(result.traces, ours.traces, strict=True):
            theirs, mine = line["decision_record"]["exchange"], one["decision_record"]["exchange"]
            for key in ("withdrawals_read", "withdrawals", "lost", "cut"):
                assert theirs[key] == mine[key]
            assert [p["pattern_id"] for p in theirs["patterns"]] == [
                p["pattern_id"] for p in mine["patterns"]
            ]


def test_the_command_shows_the_decision_as_meko_holds_it(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["exchange", "--complete-turns"]) == 0
    said = capsys.readouterr().out
    assert "5. What the trace of the attack in point 3 says" in said
    assert "The decision of point 3, read back from Meko." in said
    assert f"BLOCK case-0016 at event {BLOCK}, score 79 of 100." in said
    assert "Who taught bank-b, by signatures that code checked:" in said
    assert "has the sha256 that the turn names" in said
    assert main(["exchange", "--count", "--complete-turns"]) == 2


@pytest.mark.parametrize(
    ("change", "words"),
    [({"case_file": None}, "is missing"), ({"case_file": b"{}"}, "DOES NOT HAVE the sha256")],
)
def test_a_missing_or_other_case_file_is_said(whole: Whole, change: dict[str, Any], words: str) -> None:
    reader = MemoryGateway(whole.store, FAKE_DATAPACKS, agent_id="reader", run_id="r")
    found = asyncio.run(exchange_record.stored(reader, RUNS[B], BLOCK))
    assert found is not None
    assert words in story.kept_lines(dataclasses.replace(found, **change))[-1]
