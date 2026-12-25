"""``rta secondlive`` (rta.detect.second_live, docs/live-second-detector.md): the live run's path rehearsed on
FakeMeko, and the page's numbers. No live Meko call, no quota, no model."""

from __future__ import annotations

import asyncio
import base64
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from rta.cli import main
from rta.config import Settings
from rta.detect import live, replication, second, second_live, showcase
from rta.detect.decision_record import differences, read_turn
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.second_live import FIRST, SECOND, THIRD, WORLD, december
from rta.detect.showcase import ShowcaseOptions
from rta.freeze import load_record
from rta.memory import FakeMeko, MekoError
from rta.memory.gateway import Datapacks
from rta.memory.ledger import allocation_for
from tests.test_live_january import RECORD, fail_once, move_clock
from tests.test_live_january_doc import parsed

DOCS = Path(__file__).parents[1] / "docs"
# The result page with the rule, and the runbook with the costs and the commands.
TEXT = "\n".join((DOCS / f"live-second-detector{part}.md").read_text("utf-8") for part in ("", "-runbook"))
WORDS = " ".join(TEXT.split())
DECEMBER = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
OPTIONS = ShowcaseOptions(confirmed=True, datapacks=10)
COUNTED = {"turns": 175, "memory_search": 176, "context_search": 177, "memory_add": 179}


@pytest.fixture(scope="module")
def world() -> Any:
    return second.read(second.NO_REUSE, second_live.SEED)


@pytest.fixture(scope="module")
def offline(world) -> dict[str, Any]:
    return {row: asyncio.run(second.replay_offline(world, row)) for row in second_live.OFFLINE}


@pytest.fixture(scope="module")
def bait(world) -> second_live.Bait:
    return asyncio.run(second_live.bait_of(world))


@pytest.fixture
def frozen(monkeypatch):
    """The committed freeze record, which the tests otherwise do not see, and a day in December."""
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(replication, "load_record", lambda: record)
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")  # as on the server
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")
    move_clock(monkeypatch.setattr, DECEMBER)
    return monkeypatch


def backend(tmp_path: Path) -> Any:
    return live._Backend(Settings(), tmp_path / "dry")


@pytest.fixture
def go(world, offline, bait, tmp_path):
    """The live run's path with every refusal."""

    def run(options: ShowcaseOptions = OPTIONS, allocation: Any = None) -> dict[str, Any]:
        there = backend(tmp_path)
        record = asyncio.run(
            showcase.guarded(
                second_live.KIND, second_live._body(world, offline, bait, None), tmp_path / "out", there,
                allocation or allocation_for(COUNTED), second_live.restarted(options, there.log()),
                refuse=True,
            )
        )  # fmt: skip
        return {**record, "fake": there.fake}

    return run


def ledger(tmp_path: Path) -> list[dict[str, Any]]:
    path = backend(tmp_path).ledger_file
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []


# ----- the run ------------------------------------------------------------------------------------


def test_a_second_detector_learns_from_the_first_through_meko_only(frozen, go, world, offline, tmp_path):
    record = go()
    (run,) = backend(tmp_path).log().runs()
    assert (run.world, run.status, len(run.datapacks)) == (WORLD, "completed", 2)
    assert record["incomplete"] == []
    # Each detector has a run id of its own, the calls of all of them are counted, and in one pool.
    ids = record["run_ids"]
    assert ids[FIRST] == run.run_id
    assert (ids[SECOND], ids[THIRD]) == (f"{run.run_id}-detector-2", f"{run.run_id}-detector-3")
    spent = Counter((line["bucket"], line["run"]) for line in ledger(tmp_path))
    assert {line["pool"] for line in ledger(tmp_path)} == {"second"}
    assert record["used_by"][SECOND]["context_search"] == spent["context_search", ids[SECOND]] == 124
    assert {b: n for b, n in record["used"].items() if n} == COUNTED
    assert {who for _, who in spent} == set(ids.values())
    # The decisions are those of the offline row, and so is what they catch.
    ours = [json.loads(s) for s in (Path(record["directory"]) / "detector-2.decisions.jsonl").open()]
    theirs = offline[second.REBUILD].decisions
    assert [(d["score"], d["action"]) for d in ours] == [(d["score"], d["action"]) for d in theirs]
    found = record["comparison"]
    assert [c["this_run"] for c in found["campaigns"]] == [c[second.REBUILD] for c in found["campaigns"]]
    assert found["genuine_flagged"]["this_run"] == found["genuine_flagged"][second.REBUILD]


def test_each_catch_names_the_first_detector_s_confirmation_and_the_memory_on_meko(frozen, go):
    record = go()
    catches = record["catches"]
    assert [c["campaign_id"] for c in catches] == [
        c["campaign_id"] for c in record["comparison"]["campaigns"] if c["this_run"]
    ]
    kept = record["fake"].memories[record["datapacks"]["patterns"]]
    for catch in catches:
        assert catch["score"] >= second.CUTOFF > catch["scores"][second.WITHOUT]
        assert catch["scores"][second.REBUILD] == catch["score"]
        assert catch["brought_by"]
        for who in catch["brought_by"]:
            assert who["confirmed_by"]["run"] == record["run_ids"][FIRST]
            signed = json.loads(kept[who["memory_id"]].metadata["signed"])
            assert signed["feed_id"] == who["confirmed_by"]["feed_id"]
    (example,) = [c for c in catches if c["campaign_id"] == "W2-03"]
    assert (example["event_id"], example["score"], example["scores"][second.TODAY]) == ("ev-01545", 79, 68)


def test_what_comes_back_to_a_detector_that_stored_nothing(frozen, go):
    record = go()
    back = record["returned"]
    assert back["first_search_of_signals"] == {FIRST: 3}
    first = back["first_search_of_patterns"]
    assert {m["confirmed_by"]["feed_id"] for m in first} == {"confirmed-1", "confirmed-2", "confirmed-3"}
    assert {m["confirmed_by"]["run"] for m in first} == {record["run_ids"][FIRST]}
    assert (back["pattern_searches"], back["with_every_pattern"], back["with_none"]) == (124, 124, 0)
    assert back["rejected"] == {}
    # No pattern was written by the second detector, and the stranger's came after it.
    patterns = record["fake"].memories[record["datapacks"]["patterns"]].values()
    assert [m.agent_id for m in patterns] == ["rta-decider"] * 3 + [second_live.STRANGER]


def test_the_planted_pattern_comes_back_and_is_rejected(frozen, go, world, bait):
    record = go()
    planted = record["planted"]
    assert (planted["customer"], planted["searches"], planted["came_back"]) == ("C0107", 4, 4)
    assert planted["verdicts"] == {"unsigned": 4}
    assert Counter((row["planted"], row["verdict"]) for row in planted["last_search"]) == {
        (True, "unsigned"): 1, (False, "accepted"): 3,
    }  # fmt: skip
    assert (planted["score"], planted["flagged"], planted["score_if_signed"]) == (71, False, 81)
    assert bait.customer not in {c["victim_account_id"] for c in world.truth.campaigns}
    assert len(bait.events(world)) == 8


def test_the_turns_on_meko_hold_the_whole_decision_with_the_signer_or_the_reason(frozen, go):
    record = go()
    fake, ids = record["fake"], record["run_ids"]
    titles = {key: conversation["title"] for key, conversation in fake.conversations.items()}
    turns: dict[str, list[Any]] = {}
    for message in fake.messages.values():
        turns.setdefault(titles[message["conversation_id"]], []).append(message)
    # No conversation grows past 40 turns, and each detector has its own.
    assert {title: len(kept) for title, kept in turns.items()} == {
        f"rta-decider {ids[FIRST]}, turns 1-40": 40, f"rta-decider {ids[FIRST]}, turns 41-80": 7,
        f"rta-decider {ids[SECOND]}, turns 1-40": 40, f"rta-decider {ids[SECOND]}, turns 41-80": 40,
        f"rta-decider {ids[SECOND]}, turns 81-120": 40, f"rta-decider {ids[SECOND]}, turns 121-160": 4,
        f"rta-decider {ids[THIRD]}, turns 1-40": 4,
    }  # fmt: skip
    traces = {
        (line["run_id"], line["event_id"]): line
        for path in Path(record["directory"]).glob("*.trace.jsonl")
        for line in map(json.loads, path.read_text("utf-8").splitlines())
    }
    read = [read_turn(message) for kept in turns.values() for message in kept]
    assert len(read) == len(traces) == COUNTED["turns"]
    assert not [d for d in read if differences(d, traces[d["run_id"], d["event_id"]])]
    # The turn that the log names for the example: accepted, and whose confirmation it is.
    (example,) = [c for c in record["catches"] if c["campaign_id"] == "W2-03"]
    (message,) = [m for m in turns[example["turn"]["conversation"]]
                  if read_turn(m)["event_id"] == example["turn"]["event_id"]]  # fmt: skip
    for who in example["brought_by"]:
        feed_id = who["confirmed_by"]["feed_id"]
        said = f"- ACCEPTED: {who['pattern_id']}, signed for {feed_id}, memory {who['memory_id']}"
        assert said in message["output"]
        assert who["pattern_id"].startswith(f"{ids[FIRST]}/pattern-")
    # Detector 3's: the planted one, with the reason.
    for message in turns[f"rta-decider {ids[THIRD]}, turns 1-40"]:
        assert f"- rejected: memory {record['planted']['memory_id']} in the patterns" in message["output"]
        assert "but carries no signature of our detectors" in message["output"]


def test_the_key_is_written_nowhere(frozen, go, tmp_path):
    made = []
    original = second_live.secrets.token_bytes
    frozen.setattr(second_live.secrets, "token_bytes", lambda n: made.append(original(n)) or made[-1])
    record = go()
    (key,) = [found for found in made if len(found) == 32]  # one for the whole run
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert len(files) > 5
    # What FakeMeko was sent: every memory, turn and search, with its metadata.
    sent = repr(record["fake"].calls)
    assert {"memory_add", "conversation_add_message"} <= {tool for tool, _ in record["fake"].calls}
    texts = [json.dumps(record, default=str), sent]
    for data in [path.read_bytes() for path in files] + [text.encode() for text in texts]:
        assert key not in data
        assert key.hex().encode() not in data
        assert repr(key)[2:-1].encode() not in data
        assert base64.b64encode(key) not in data


def test_the_detectors_share_one_allocation(frozen, go):
    allocation = allocation_for(COUNTED) | {"context_search": 100}
    record = go(allocation=allocation)
    assert record["used"]["context_search"] == 100
    assert any("decider of detector-2 stopped calling Meko" in line for line in record["incomplete"])
    assert any(line.startswith("searches without an answer: ") for line in record["incomplete"])


# ----- what live Meko may do otherwise ------------------------------------------------------------


def of_the_run(monkeypatch, tool: str, answer: Any) -> None:
    original = getattr(FakeMeko, tool)
    monkeypatch.setattr(FakeMeko, tool, lambda self, args: answer(args, original(self, args)))


def test_a_conversation_that_meko_does_not_open_is_said(frozen, go):
    opened = []
    original = FakeMeko._conversation_create

    def patched(self, args):
        if args["title"].endswith("detector-2, turns 41-80"):
            raise MekoError("conversation_create", "no", "INTERNAL")
        opened.append(args["title"])
        return original(self, args)

    frozen.setattr(FakeMeko, "_conversation_create", patched)
    record = go()
    assert record["incomplete"] == ["new conversations not opened: 1 (their turns are in the one before)"]
    # The log names the conversation that holds the turn.
    first = record["catches"][0]
    assert first["turn"]["conversation"].endswith("detector-2, turns 1-40")


def test_a_planted_pattern_that_never_comes_back_shows_nothing(frozen, go):
    def without(args, found):
        rows = [r for r in found["results"]["memory"] or [] if "signed" in r["metadata"]]
        return {**found, "results": {**found["results"], "memory": rows}}

    of_the_run(frozen, "_context_search", without)
    record = go()
    assert record["planted"]["came_back"] == 0
    assert record["incomplete"] == ["the planted pattern never came back, so its rejection is not shown"]


def test_patterns_that_meko_changes_are_rejected_and_said(frozen, go):
    def changed(args, found):
        rows = [{**r, "memory": r["memory"] + "."} for r in found["results"]["memory"] or []]
        return {**found, "results": {**found["results"], "memory": rows}}

    of_the_run(frozen, "_context_search", changed)
    record = go()
    assert record["returned"]["rejected"] == {"text_changed": 372}
    assert record["returned"]["with_none"] == 124
    found = record["comparison"]["campaigns"]
    assert [c["this_run"] for c in found] == [c[second.TODAY] for c in found]


@pytest.mark.parametrize("search", [2, 5], ids=["of-detector-3", "the-last-one"])
def test_a_failed_search_at_the_planted_pattern_keeps_the_two_detectors(frozen, go, search):
    before = 1 + 47 + 124  # the probe, and the pattern searches of detectors 1 and 2
    fail_once(frozen, "context_search", MekoError("context_search", "no", "INTERNAL"), at=before + search)
    record = go()
    assert record["status"] == "completed"
    assert len(record["catches"]) == 3
    assert record["incomplete"] == ["the planted pattern's part ended early (a Meko call failed: INTERNAL)"]


# ----- a failed start, and the next ---------------------------------------------------------------


@pytest.mark.parametrize("made", [0, 1])
def test_a_start_without_datapacks_spends_nothing_and_the_next_needs_no_reason(frozen, go, tmp_path, made):
    fail_once(frozen, "datapack_create", MekoError("datapack_create", "no", "INTERNAL"), at=made + 1)
    with pytest.raises(LiveRunFailed) as failure:
        go()
    assert second_live.without_datapacks(failure.value.runs[0])
    assert ledger(tmp_path) == []
    (failed,) = backend(tmp_path).log().runs()
    assert (failed.status, len(failed.datapacks)) == ("failed", made)
    assert go()["status"] == "completed"
    _, run = backend(tmp_path).log().runs()
    assert run.rerun == f"{failed.run_id}: new datapacks could not be made"
    assert not set(run.datapacks) & set(failed.datapacks)
    with pytest.raises(LiveRunRefused, match="has a complete run, and is not run again"):
        go(ShowcaseOptions(confirmed=True, datapacks=10, again="a better number"))


def test_any_other_failure_needs_a_reason_which_a_start_without_datapacks_keeps(frozen, go, tmp_path):
    with frozen.context() as patch:
        fail_once(patch, "conversation_add_message", MekoError("x", "no", "INTERNAL"), at=60)
        with pytest.raises(LiveRunFailed, match="a Meko call failed: INTERNAL") as failure:
            go()
    assert not second_live.without_datapacks(failure.value.runs[0])
    failed = failure.value.runs[0]
    assert failed["used_by"][SECOND]["turns"] > 0  # the second detector was under way
    # The failed run's record counts the calls of both.
    spent = Counter(line["bucket"] for line in ledger(tmp_path))
    assert failed["used_in_run"] == {bucket: spent[bucket] for bucket in live.RUN_BUCKETS}
    assert json.loads((Path(failed["directory"]) / "live.json").read_text("utf-8")) == failed
    with pytest.raises(LiveRunRefused, match="give its reason with --again"):
        go()
    with frozen.context() as patch:
        fail_once(patch, "datapack_create", MekoError("datapack_create", "no", "INTERNAL"))
        with pytest.raises(LiveRunFailed):
            go(ShowcaseOptions(confirmed=True, datapacks=10, again="Meko was down"))
    options = second_live.restarted(OPTIONS, backend(tmp_path).log())
    assert options.again == "Meko was down"


def test_it_has_the_showcase_s_refusals(frozen, go, tmp_path):
    for why, options in (
        ("give --datapacks N", ShowcaseOptions(confirmed=True)),
        ("39 datapacks, 2 new and 10 kept", ShowcaseOptions(confirmed=True, datapacks=39)),
        ("balance in memory_search", ShowcaseOptions(True, 10, {"memory_search": 2300})),
    ):
        with pytest.raises(LiveRunRefused, match=why):
            go(options)
    move_clock(frozen.setattr, datetime(2027, 1, 4, 9, 0, tzinfo=UTC))
    with pytest.raises(LiveRunRefused, match="kept for the live replication, and its worlds 3, 4, 5"):
        go()
    assert backend(tmp_path).log().runs() == []


# ----- the command --------------------------------------------------------------------------------


def test_the_dry_run_prints_the_result_and_what_december_holds(frozen, tmp_path, capsys):
    frozen.setenv("RTA_MEKO_MODE", "live")  # even so nothing leaves the machine without --live-confirm
    frozen.setattr(live, "open_gateway", lambda *a, **k: pytest.fail("a live gateway was opened"))
    assert main(["secondlive", "--out", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    for line in (
        "completed on FakeMeko (a dry run)",
        "it came back in 4 of detector 3's 4 searches: unsigned 4",
        "the customer scores 71, not flagged; had one of our detectors signed it, 81 (offline)",
        "detector-1 0 of 611, detector-2 0 of 1042, detector-3 0 of 8",
        "FakeMeko, its first two searches, before it stored anything: 3 signals and 3 signed patterns",
        "Under 244 context searches left before this run, the library gives way.",
        "Under 220 memory or 222 context searches this run is refused, and the library can still run.",
        "not a result of the study",
    ):
        assert line in printed, line
    assert "live Meko, " not in printed
    opened = re.search(r"conversation_create (\d+)", printed)
    assert opened is not None
    assert f"It also opens {opened[1]} conversations" in WORDS
    assert re.search(
        r"open the turn of ev-01545 in the conversation .*-detector-2, turns 81-120$", printed, re.M
    )
    assert "DOES NOT FIT" not in printed
    assert re.search(r"^\(b\) on this run +3 +4$", printed, re.MULTILINE)
    # The page has the same numbers.
    for bucket, calls, allocation in re.findall(r"^(\w+) +(\d+) +(\d+) +\d+$", printed, re.MULTILINE):
        assert f"| `{bucket}` | {calls} | {allocation} |" in TEXT
    minutes = re.search(r"a live run would take about (\d+) minutes", printed)
    assert minutes is not None
    assert f"About {minutes[1]} minutes, by calculation" in TEXT
    assert not Settings().ledger_file.parent.exists()


def test_the_live_command_from_a_failed_start_to_its_report(frozen, tmp_path, capsys):
    """``--live-confirm`` with FakeMeko where live Meko would be, and the refusal of the tests lifted."""
    made = live._Backend
    frozen.setattr(live, "_Backend", lambda settings, dry: made(settings, dry or tmp_path / "dry"))
    frozen.setattr(second_live, "check_live", lambda name, settings, options: None)
    command = ["secondlive", "--live-confirm", "--datapacks", "10", "--out", str(tmp_path / "out")]
    with frozen.context() as patch:  # the two rehearsals make two datapacks each
        fail_once(patch, "datapack_create", MekoError("datapack_create", "no", "INTERNAL"), at=6)
        assert main(command) == 4
    printed = capsys.readouterr().out
    assert "ended before its first metered call: new datapacks could not be made: INTERNAL" in printed
    assert "the same command, without --again; count the datapacks first (this start made 1)" in printed
    assert main(["secondlive", "--check", "--datapacks", "11"]) == 1  # the settings here are not live ones
    printed = capsys.readouterr().out
    assert "ok    live-run log: 1 second run before this one" in printed
    assert main(command) == 0
    printed = capsys.readouterr().out
    assert ": completed on live Meko" in printed
    assert "live Meko, all 124 pattern searches: every one of the 3 patterns 124 times" in printed
    assert "detector-2 0 of 1042" in printed
    assert main(command) == 2
    assert "has a complete run, and is not run again" in capsys.readouterr().out


def test_the_refusals_of_the_command(frozen, capsys):
    assert main(["secondlive", "--check", "--live-confirm"]) == 2
    assert main(["secondlive", "--live-confirm", "--datapacks", "10"]) == 2
    assert "--live-confirm needs RTA_MEKO_MODE=live" in capsys.readouterr().out


# ----- the page -----------------------------------------------------------------------------------


def table(header: str) -> list[list[str]]:
    lines = TEXT[TEXT.index(header) :].splitlines()[2:]
    rows = []
    for line in lines:
        if not line.startswith("|"):
            break
        rows.append([cell.strip().strip("*`") for cell in line.strip("|").split("|")])
    return rows


def test_the_page_s_result_is_the_offline_count(world, offline):
    found = second.compare(world, offline)
    assert [row[1:] for row in table("| World 100, after the handover |")] == [
        [str(sum(c[row] is not None for c in found["campaigns"])), str(found["genuine_flagged"][row])]
        for row in second_live.OFFLINE
    ]
    assert len(found["campaigns"]) == 6
    assert found["genuine_customers"] == 134
    assert {c["playbook"] for c in found["campaigns"] if c[second.REBUILD]} == {"A5"}


def test_the_page_s_december_is_calculated_from_the_counts():
    plan = december(COUNTED)
    rows = [
        [row["run"], *(" / ".join(map(str, row[key].values())) for key in ("left", "needed", "count"))]
        for row in plan["runs"]
    ]
    assert table("| Run | Memory / context searches left before it |") == rows
    assert all(row["fits"] for row in plan["runs"])
    need = plan["both_need"]["context_search"]
    assert f"fewer than **{need}** context searches left before this run" in WORDS
    assert "fewer than **{memory_search}** memory or **{context_search}** context".format(
        **plan["this_needs"]
    ) in WORDS  # fmt: skip


@pytest.mark.parametrize(("more", "refused"), [(43, []), (44, ["rta library"]), (66, ["rta secondlive"])])
def test_which_run_gives_way_when_december_has_less(monkeypatch, more, refused):
    left = {**second_live.LEFT, "context_search": second_live.LEFT["context_search"] - more}
    monkeypatch.setattr(second_live, "LEFT", left)
    assert [row["run"] for row in december(COUNTED)["runs"] if not row["fits"]] == refused


def test_the_planted_pattern_holds_every_word_of_the_questions(bait, world):
    """The page warns of it: live Meko can leave out a memory that holds every word of the question."""
    questions = []

    class Asked(second.SharedList):
        async def recall_pattern_candidates(self, query, limit):
            questions.append(query)
            return await super().recall_pattern_candidates(query, limit)

    memory = second.new_detector({"decider": Asked("ask")})
    asyncio.run(second.replay(world, memory, "ask", bait.events(world), []))
    assert len(questions) == 4
    held = set(re.findall(r"\w+", bait.text))
    assert all(set(re.findall(r"\w+", question)) <= held for question in questions)


def test_one_datapack_is_not_enough():
    pack = UUID(int=1)
    with pytest.raises(ValueError, match="must be different datapacks"):
        Datapacks(pack, pack)


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT)
    runs = [args for args in given if args.command == "secondlive"]
    assert [(args.check, args.live_confirm) for args in runs] == [
        (False, False),
        (True, False),
        (False, True),
    ]
    assert [args.event for args in given if args.command == "decision"] == ["ev-01545", None]
