"""``rta ask --question 4 --memory live`` (rta.investigate.live): the live run's path without live Meko and
without a model. A stub stands in the model's place, and FakeMeko in Meko's: in one test behind an MCP server
on this machine (tests/local_meko.py)."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.commands.ask import _refusal, register
from rta.config import MekoMode, Settings
from rta.detect import exchange_story as story
from rta.detect import live as frame
from rta.detect import replication, showcase
from rta.detect.claude_cli import CliReply
from rta.detect.exchange_count import EXCHANGE, WITHDRAWN, replay
from rta.detect.exchange_world import PACKS, PATTERNS, A, B, wrong_confirmation
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.second import read
from rta.detect.showcase import ShowcaseOptions, guarded
from rta.detect.tuning import VirtualClock
from rta.freeze import load_record
from rta.investigate import agent, live, session, two_banks
from rta.investigate.lookups import AGENT, LISTING, READS, TOOLS, Desk, ReadOnly
from rta.memory import MekoError, MemoryGateway
from rta.memory.errors import QuotaExhausted
from rta.memory.factory import FAKE_DATAPACKS
from rta.ui import investigator as I
from rta.world.generator import dumps_json
from tests.local_meko import HOST, KEY, local_meko
from tests.test_investigator import PIN, Cli, answer, look
from tests.test_live_january import RECORD, move_clock

EVENT, LESSON = "ev-01131", "bank-a/a-1/pattern-1"  # the event is of a customer of bank B
NOT_OPENED = "00000000-0000-4000-8000-00000000a05a"
DECEMBER = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
STEPS = (
    look("open_decision", EVENT),
    look("search_patterns", "a caller number already heard about another account"),
    answer(("Bank A taught us that.", EVENT, LESSON)),
)


@pytest.fixture(scope="module")
def built() -> Any:
    return asyncio.run(two_banks.build())


@pytest.fixture
def frozen(monkeypatch):
    """The committed freeze record, and the metering as on the server."""
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(replication, "load_record", lambda: record)
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")
    return monkeypatch


def folder(tmp_path: Path, built: Any, **changes: Any) -> Path:
    """The folder of a completed live run of the exchange, as far as this run reads it."""
    record = {
        "run_id": "exchange-101-x", "pool": "exchange", "backend": "live", "status": "completed",
        # Built in the layout of the recorded session, so bank B's own is the one that both banks used then.
        "datapacks": {"bank-a": NOT_OPENED, "bank-b": str(FAKE_DATAPACKS.signals),
                      "patterns": str(FAKE_DATAPACKS.patterns)},
        "public_keys": dict(built.trust), "block": {"event_id": EVENT, "action": "block"},
        "read_back": {"turn": True},
    }  # fmt: skip
    path = tmp_path / "exchange-101-x"
    path.mkdir()
    (path / "live.json").write_bytes(dumps_json({**record, **changes}))
    return path


def client(*steps: Any) -> Any:
    async def no_wait(seconds: float) -> None:
        pass

    return agent.InvestigatorClient(Cli(*steps), cache_mode="off", strict=True, pin=PIN, sleep=no_wait)


# ----- the whole way ------------------------------------------------------------------------------------


def test_the_live_run_s_own_path_over_http_only_reads(built, frozen, tmp_path):
    source = live.source_of(folder(tmp_path, built))
    assert str(source.datapacks.signals) != NOT_OPENED
    asked: Counter[str] = Counter()
    with local_meko(frozen, lambda tool: asked.update([tool]), built.transport) as meko:
        settings = Settings()
        assert settings.meko_mode is MekoMode.LIVE
        assert settings.meko_mcp_url.startswith(f"http://{HOST}:")  # this machine, and nothing else
        backend = frame._Backend(settings, None)
        body = live.body_of(source, client(*STEPS))
        record = asyncio.run(
            guarded(source.kind, body, tmp_path / "out", backend, live.MOST, ShowcaseOptions(confirmed=True),
                    refuse=False)
        )  # fmt: skip
    assert meko.keys == {f"Bearer {KEY}"}
    # The preflight looks at the development datapacks; everything else is a read of the investigator.
    assert set(asked) - READS - LISTING <= {"datapack_describe"}
    assert (record["status"], record["backend"], record["incomplete"]) == ("completed", "live", [])
    assert record["statements"] == {"of": 1, "backed": 1}
    assert (record["used"]["turns"], record["used"]["memory_add"]) == (0, 0)
    assert record["used"]["context_search"] == asked["context_search"] > 0
    # The session is a file like the recorded ones, and says where it was asked.
    path = Path(record["directory"]) / record["session"]
    found = session.load_session(path)
    assert found["memory"]["meko"] == "live"
    assert "Memory: live Meko" in session.as_text(found)
    assert "on live Meko, development world 101" in I.intro(found)
    text = path.read_text("utf-8")
    packs = (str(FAKE_DATAPACKS.signals), str(FAKE_DATAPACKS.patterns))
    assert not any(private in text for private in (KEY, *packs))
    assert NOT_OPENED not in {args.get("datapack_id") for _, args in meko.store.calls}


def test_in_a_live_run_s_layout_it_needs_only_bank_b_s_own_datapack_and_the_shared_one(built, tmp_path):
    """The other tests here read the memory of the recorded session, in the old layout. A live run makes a
    datapack for each bank, and the most that a session can look up is all found without bank A's."""
    world = read(story.KIND, story.SEED)
    wrong = wrong_confirmation(world, asyncio.run(replay(world, EXCHANGE)).sides)
    done = asyncio.run(replay(world, WITHDRAWN, wrong, whole=True))
    packs = {"bank-a": str(PACKS[A].signals), "bank-b": str(PACKS[B].signals), "patterns": PATTERNS}
    source = live.source_of(folder(tmp_path, built, datapacks=packs, public_keys=dict(done.public)))
    reader = ReadOnly(done.store, reads=READS | LISTING)
    gateway = MemoryGateway(reader, source.datapacks, agent_id=AGENT, run_id="x")
    since = len(done.store.calls)
    lookups = asyncio.run(live._the_most(Desk(source.memory("fake", gateway), "x"), source.event_id))
    assert {args["datapack_id"] for _, args in done.store.calls[since:]} == {packs["bank-b"], PATTERNS}
    assert {one["tool"] for one in lookups} == set(TOOLS)
    assert live._missing(None, source, lookups, ()) == []
    # Bank A's lesson is there, as the turn of bank B's own decision names it.
    assert LESSON in json.dumps(lookups[0])


def test_the_gateway_of_the_session_cannot_write(built, frozen, tmp_path):
    backend = frame._Backend(Settings(), tmp_path / "dry", fake=built.transport)
    gateway = backend.open("rta-investigator", "x", FAKE_DATAPACKS)
    source = live.source_of(folder(tmp_path, built))
    desk = Desk(source.memory("fake", gateway), "x")
    before = len(built.transport.calls)
    with pytest.raises(MekoError, match="only reads"):
        asyncio.run(desk.gateway.write_pattern("k", "a note", {}))
    sent = [tool for tool, _ in built.transport.calls[before:]]
    assert "memory_add" not in sent


# ----- a run with every refusal of a live one, on FakeMeko -------------------------------------------------


@pytest.fixture
def go(built, frozen, tmp_path):
    move_clock(frozen.setattr, DECEMBER)
    source = live.source_of(folder(tmp_path, built))

    def run(*steps: Any, again: str | None = None) -> dict[str, Any]:
        backend = frame._Backend(Settings(), tmp_path / "dry", fake=built.transport)
        options = ShowcaseOptions(confirmed=True, again=again, clock=VirtualClock(DECEMBER))
        body = live.body_of(source, client(*steps))
        return asyncio.run(
            guarded(source.kind, body, tmp_path / "out", backend, live.MOST, options, refuse=True)
        )

    return run


def test_a_model_that_fails_leaves_its_session_and_a_failed_run(go):
    with pytest.raises(LiveRunFailed, match="the investigator gave no answer") as failure:
        go(STEPS[0], *[CliReply("fatal", detail="it is gone")] * 9)
    (failed,) = failure.value.runs
    directory = Path(failed["directory"])
    said = json.loads((directory / "live.json").read_text("utf-8"))
    assert said["status"] == "failed"
    kept = session.load_session(directory / said["session"])
    assert (kept["outcome"], len(kept["lookups"])) == ("failed", 1)
    with pytest.raises(LiveRunRefused, match="give its reason with --again"):
        go(*STEPS)
    assert go(*STEPS, again="the model was gone")["status"] == "completed"


def test_an_answer_that_rests_on_no_lookup_is_no_complete_run(go):
    with pytest.raises(LiveRunFailed, match="no lookup brought anything"):
        go(look("open_decision", "ev-99999"), answer(("I found nothing.",)))
    assert go(*STEPS, again="Meko was down")["status"] == "completed"


def test_an_answered_question_is_not_asked_again(go):
    assert go(*STEPS)["status"] == "completed"
    with pytest.raises(LiveRunRefused, match="has a complete run, and is not run again"):
        go(*STEPS, again="for a better answer")


def test_a_session_that_names_a_datapack_is_marked(go, built):
    told = f"see {built.datapacks.patterns}"
    record = go(STEPS[0], answer((told, EVENT)))
    assert record["incomplete"] == ["the session names a datapack: do not publish it as it is"]


def test_what_meko_did_not_answer_is_in_the_record(go, built, frozen):
    def refuse(args):
        raise MekoError("x", "no", "INVALID_ARGUMENT")

    with frozen.context() as patched:
        patched.setattr(built.transport, "_memory_get_all", refuse)
        assert go(*STEPS)["incomplete"] == ["2 of 2 lookups could not read the withdrawals"]


def test_failed_lookups_and_a_gateway_that_stopped_are_in_the_record(go, built, frozen):
    def used_up(args):
        raise QuotaExhausted("context_search", "q", "free_tier_limit_reached")

    with frozen.context() as patched:
        patched.setattr(built.transport, "_context_search", used_up)
        record = go(*STEPS)
    stopped, *lines = record["incomplete"]
    assert re.fullmatch(rf"{AGENT} stopped calling Meko \(.+\)", stopped)
    assert lines == ["1 of 2 lookups failed", "1 of 2 lookups could not search for a memory that counted"]


# ----- what it may spend, and what it refuses --------------------------------------------------------------


def test_the_dry_run_calls_no_model_and_stays_below_what_a_live_run_may_spend(frozen, capsys, tmp_path):
    frozen.setattr(agent, "open_client", lambda: pytest.fail("a model"))
    assert main(["ask", "--question", "4", "--memory", "live", "--out", str(tmp_path / "out")]) == 0
    out = capsys.readouterr().out
    assert "completed on FakeMeko (a dry run)" in out
    assert "No model was called" in out
    assert "INCOMPLETE" not in out
    (run,) = (tmp_path / "out").iterdir()
    record = json.loads((run / "live.json").read_text("utf-8"))
    assert {one["tool"] for one in record["lookups"]} == set(TOOLS)
    assert len(record["lookups"]) == 8
    assert record["allocation"] == live.MOST
    assert (live.MOST["turns"], live.MOST["memory_add"], live.MOST["kb_upload"]) == (0, 0, 0)
    assert all(n <= live.MOST[bucket] for bucket, n in record["used"].items())
    assert not (tmp_path / "ledger").exists()  # a ledger of its own


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({"backend": "fake-dry-run"}, "on live Meko"),
        ({"pool": "showcase"}, "of rta exchange"),
        ({"status": "failed"}, "not complete"),
        ({"block": {"event_id": EVENT, "action": "allow"}}, "was not blocked"),
        ({"read_back": {"turn": False}}, "did not give the decision back"),
        ({"public_keys": {}}, "does not name"),
        ({"datapacks": {"bank-a": NOT_OPENED, "patterns": NOT_OPENED}}, "does not name"),
        ({"datapacks": {"bank-b": "x", "patterns": "y"}}, "does not name"),
        ({"block": {"event_id": "ev-99999", "action": "block"}}, "does not name"),
    ],
)
def test_only_a_complete_live_run_of_the_exchange_is_asked_about(built, tmp_path, changes, why):
    with pytest.raises(LiveRunRefused, match=why):
        live.source_of(folder(tmp_path, built, **changes))
    with pytest.raises(LiveRunRefused, match="no live"):
        live.source_of(tmp_path)


@pytest.mark.parametrize(
    "argv",
    [
        ["--question", "4", "--check"], ["--question", "4", "--run", "x"],
        ["--question", "4", "--live-confirm"], ["--question", "1", "--memory", "live"],
        ["--question", "4", "--memory", "live", "--check"],
        ["--question", "4", "--memory", "live", "--live-confirm"],
        ["--question", "4", "--memory", "live", "--run", "x", "--check", "--live-confirm"],
        ["--question", "4", "--memory", "live", "--run", "x", "--dry-run", "--live-confirm"],
        ["--session", "x", "--memory", "live"],
    ],
    ids=" ".join,
)  # fmt: skip
def test_switches_that_do_not_go_together_are_refused(capsys, argv):
    assert main(["ask", *argv]) == 2
    assert re.search(r"--.*(goe?s? |give it )|^give --run", capsys.readouterr().out)


def test_the_model_and_live_meko_are_never_called_without_live_settings(built, frozen, capsys, tmp_path):
    frozen.setattr(agent, "open_client", lambda: pytest.fail("a model"))
    run = str(folder(tmp_path, built))
    assert main(["ask", "--question", "4", "--memory", "live", "--run", run, "--live-confirm"]) == 2
    assert "nothing was spent" in capsys.readouterr().out
    # And not from a test either, with live settings.
    with pytest.raises(LiveRunRefused, match="never called from the tests"), local_meko(frozen):
        asyncio.run(live.run_ask(Path(run), tmp_path, ShowcaseOptions(confirmed=True), Settings()))


def test_a_wrong_model_pin_is_said_before_the_run_is_logged(built, frozen, tmp_path):
    frozen.setattr(live, "check_live", lambda *_: None)
    other = client()
    other.cli.version = lambda: "0.0.0"
    options = ShowcaseOptions(confirmed=True)
    with local_meko(frozen) as meko, pytest.raises(agent.ModelRunFailed):
        asyncio.run(
            live.run_ask(folder(tmp_path, built), tmp_path, options, Settings(), client=lambda: other)
        )
    assert meko.ports == set()
    assert not frame._Backend(Settings(), None).log().runs()


def test_the_page_names_what_a_live_run_may_spend_and_real_commands():
    page = (Path(__file__).parents[1] / "docs/investigator.md").read_text("utf-8")
    section = page.partition("## On live Meko\n")[2].partition("\n## ")[0]
    said = (live.MOST["context_search"], live.MOST["memory_search"], live.MOST["kb_search"])
    assert re.findall(r"(\d+)\s(?:context|memory|knowledge-base)\ssearches", section) == [*map(str, said)]
    commands = [line.split("rta ask ")[1] for line in section.splitlines() if "uv run rta ask " in line]
    assert [("--check" in c, "--live-confirm" in c) for c in commands] == [
        (False, False), (True, False), (False, True)
    ]  # fmt: skip
    parser = argparse.ArgumentParser()
    register(parser.add_subparsers())
    for command in commands:
        args = parser.parse_args(["ask", *command.replace("<run>", "x").split()])
        assert _refusal(args) is None
