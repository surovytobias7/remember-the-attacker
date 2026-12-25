"""``rta exchange --memory live`` (rta.detect.exchange_live, docs/exchange.md, "The live run"): the live run's
path rehearsed on FakeMeko, also on one that is slow, lists late, refuses or dies. Two real processes each
time. No live Meko call, no quota, no model."""

from __future__ import annotations

import asyncio
import json
import multiprocessing
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.config import Settings
from rta.detect import live, replication, showcase
from rta.detect.decision_record import differences, read_turn
from rta.detect.exchange_live import BANKS, JANUARY, LIVE, PARENT, Seated, body_of, january, shares, tale
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.showcase import ShowcaseOptions, guarded, rehearse_kind
from rta.detect.tuning import VirtualClock
from rta.freeze import load_record
from rta.memory import FakeMeko, MekoError
from rta.memory.errors import TransportFailed
from rta.memory.ledger import allocation_for
from tests.test_live_january import RECORD, move_clock
from tests.test_live_january_doc import parsed

PAGE = (Path(__file__).parents[1] / "docs/exchange.md").read_text("utf-8")
DECEMBER = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
COUNTED = {"turns": 98, "memory_search": 100, "context_search": 105, "memory_add": 104}
FILES = {f"{name}.{what}.jsonl" for name in BANKS for what in ("decisions", "trace")}


@pytest.fixture(scope="module")
def told() -> Any:
    return asyncio.run(tale())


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


class Meko(FakeMeko):
    """FakeMeko on the run's clock, which its answers move on by ``seconds`` each."""

    def __init__(self, clock: VirtualClock, seconds: float = 0, late: float = 0, found: float = 0) -> None:
        super().__init__(spends_quota=True)
        self.clock, self.seconds, self.late, self.found = clock, seconds, late, found
        self.written: dict[str, datetime] = {}

    async def call(self, tool: str, args: Any, *, reservation: Any = None) -> Any:
        self.clock.skipped += self.seconds
        answer = await super().call(tool, args, reservation=reservation)
        for pack in self.memories.values():
            for one in pack:
                self.written.setdefault(one, self.clock())
        return answer

    def _memory_get_all(self, args: dict[str, Any]) -> Any:
        """A listing that holds a memory only ``late`` seconds after its write."""
        return self._as_of(self.late, super()._memory_get_all, args)

    def _context_search(self, args: dict[str, Any]) -> Any:
        """A search that finds a memory only ``found`` seconds after its write."""
        return self._as_of(self.found, super()._context_search, args)

    def _as_of(self, late: float, answer: Any, args: dict[str, Any]) -> Any:
        there, seen = self.memories, self.clock() - timedelta(seconds=late)
        self.memories = {
            pack: {key: one for key, one in kept.items() if self.written[key] <= seen}
            for pack, kept in there.items()
        }
        try:
            return answer(args)
        finally:
            self.memories = there


@pytest.fixture
def go(told, tmp_path):
    """The live run's path with every refusal. ``make`` gives its Meko, from the run's clock."""

    def run(make: Any = Meko, allocation: Any = None, options: Any = None, dry: Any = None) -> dict[str, Any]:
        clock = VirtualClock(DECEMBER)
        there = backend(tmp_path)
        there.fake = make(clock)
        given = options or ShowcaseOptions(confirmed=True, datapacks=10, clock=clock)
        body = body_of(told, dry)
        record = asyncio.run(
            guarded(LIVE, body, tmp_path / "out", there, allocation or allocation_for(COUNTED), given,
                    refuse=True)
        )  # fmt: skip
        return {**record, "fake": there.fake}

    return run


def backend(tmp_path: Path) -> Any:
    return live._Backend(Settings(), tmp_path / "dry")


def rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def files(record: Any) -> set[str]:
    return {path.name for path in Path(record["directory"]).iterdir()}


# ----- the run ------------------------------------------------------------------------------------


def test_the_story_runs_in_two_processes_that_share_only_one_datapack(frozen, go, told, tmp_path):
    called = {name: set() for name in BANKS}
    answer = Seated._answer

    async def heard(self, tool, args):
        called[self.plan.name].add(args["datapack_id"])
        return await answer(self, tool, args)

    frozen.setattr(Seated, "_answer", heard)
    record = go()
    (run,) = backend(tmp_path).log().runs()
    assert (run.world, run.status, len(run.datapacks)) == (LIVE.world, "completed", 3)
    assert (record["incomplete"], record["processes"]) == ([], 2)
    assert not multiprocessing.active_children()
    # What the story is about, as offline.
    block = record["block"]
    assert (block["event_id"], block["score"], block["action"], block["alone"]) == (
        "ev-01131", 79, "block", 68,
    )  # fmt: skip
    assert [one["pattern"] for one in block["brought_by"]] == ["bank-a pattern-1"]
    by_name = {row["pattern"]: row for row in record["patterns"]}
    assert by_name["bank-a pattern-1"]["derived_from"] == ["bank-b pattern-1", "bank-b pattern-2"]
    assert [name for name, row in by_name.items() if row["withdrawn"]] == ["bank-b pattern-1"]
    assert {row["counted"] for row in record["after"].values()} == {0}
    assert all(row["updates"] > 0 for row in record["after"].values())
    assert record["read_back"] == {"turn": True, "names_the_signers": True, "case_file": "matches"}
    # Every id is a memory of this run on Meko.
    kept = record["fake"].memories[record["datapacks"]["patterns"]]
    named = {record["withdrawal"]["memory_id"], record["planted"]}
    named |= {row["memory_id"] for row in record["patterns"]}
    assert named == set(kept)
    # A datapack each, for the bank's own signals, turns and case files; none of them is in the shared one.
    packs, fake = record["datapacks"], record["fake"]
    assert list(packs) == [*BANKS, "patterns"]
    assert len(set(packs.values())) == 3
    assert called == {name: {packs[name], packs["patterns"]} for name in BANKS}
    assert record["memories"] == {pack: len(fake.memories[packs[pack]]) for pack in packs}
    whose = {fake.conversations[m["conversation_id"]]["datapack_id"]: set() for m in fake.messages.values()}
    for message in fake.messages.values():
        pack = fake.conversations[message["conversation_id"]]["datapack_id"]
        whose[pack].add(read_turn(message)["run_id"])
    assert whose == {packs[name]: {record["run_ids"][name]} for name in BANKS}
    assert {pack for pack, _ in fake.artifacts} == {packs[name] for name in BANKS}
    # A process, a run id and a key each; nothing after the story's last event.
    assert set(record["run_ids"]) == {PARENT, *BANKS}
    assert len(set(record["public_keys"].values())) == 2
    assert files(record) == {*FILES, "live.json", "meko-attempts.jsonl"}
    kept_files = [Path(record["directory"]) / f"{name}.decisions.jsonl" for name in BANKS]
    events = [d["event_id"] for file in kept_files for d in rows(file)]
    assert max(events) == told.until
    assert len(events) == sum(record["events"].values()) == 1131


def test_every_call_is_counted_for_the_process_that_made_it(frozen, go, tmp_path):
    record = go()
    ledger = rows(backend(tmp_path).ledger_file)
    spent = Counter((line["run"], line["bucket"]) for line in ledger)
    assert {line["pool"] for line in ledger} == {"exchange"}
    for name, run_id in record["run_ids"].items():
        used = {b: n for b, n in record["used_by"][name].items() if n}
        assert used == {b: n for (run, b), n in spent.items() if run == run_id}
    # What the allocation is made from takes every look at a memory for made: 10 more.
    assert sum(row["context_search"] for row in record["used_by"].values()) == COUNTED["context_search"]
    assert record["used"]["context_search"] == 115
    attempts = Counter(a["run_id"] for a in rows(Path(record["directory"]) / "meko-attempts.jsonl"))
    assert set(attempts) >= set(record["run_ids"].values())


def test_the_turns_on_meko_are_the_decisions(frozen, go):
    record = go()
    traces = {
        (line["run_id"], line["event_id"]): line
        for name in BANKS for line in rows(Path(record["directory"]) / f"{name}.trace.jsonl")
    }  # fmt: skip
    read = [read_turn(message) for message in record["fake"].messages.values()]
    assert len(read) == len(traces) == COUNTED["turns"]
    assert not [d for d in read if differences(d, traces[d["run_id"], d["event_id"]])]


# ----- a Meko that is slow, lists late, refuses or dies ---------------------------------------------


def test_a_slow_meko_changes_no_decision(frozen, go):
    slow = go(lambda clock: Meko(clock, seconds=2.5))
    assert slow["incomplete"] == []
    assert slow["block"]["score"] == 79
    assert {row["counted"] for row in slow["after"].values()} == {0}
    assert all(row["listed"]["by"] >= 2.5 for row in slow["delays"])


def test_the_time_until_a_listing_holds_a_memory_is_measured(frozen, go):
    record = go(lambda clock: Meko(clock, late=7))
    assert [row["what"] for row in record["delays"]] == [
        "bank-b pattern-1", "bank-b pattern-2", "bank-b withdrawal", "bank-a pattern-1", "bank-b pattern-3",
    ]  # fmt: skip
    for row in record["delays"]:
        assert 5 <= row["listed"]["not_by"] < 7 <= row["listed"]["by"] < 11
        assert row.get("found", {"by": 0})["by"] < 1
    # The settle wait of 14 seconds is longer, so no detector noticed.
    assert (record["incomplete"], record["block"]["score"]) == ([], 79)
    assert {row["counted"] for row in record["after"].values()} == {0}


def test_until_a_listing_holds_the_withdrawal_the_pattern_counts(frozen, go):
    """As docs/exchange.md says. Afterwards it counts no more, and the cases lose it."""
    record = go(lambda clock: Meko(clock, late=200))
    after = record["after"]
    assert 0 < sum(row["counted"] for row in after.values()) < sum(row["updates"] for row in after.values())
    assert record["incomplete"] == ["5 memories never seen in a listing"]
    assert {row["listed"]["by"] for row in record["delays"]} == {None}


@pytest.mark.parametrize(("late", "metered"), [(7, "false"), (7, "true"), (40, "true")])
def test_late_answers_leave_enough_quota_for_every_look(frozen, told, go, tmp_path, late, metered):
    """As a live run does it: with the allocation and the split that the dry run gives. After 40 seconds the
    run has stopped looking."""
    frozen.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", metered)
    options = ShowcaseOptions(clock=VirtualClock(DECEMBER))
    dry = asyncio.run(
        rehearse_kind(LIVE, lambda one: body_of(told, one), tmp_path / "rehearsed", options, Settings())
    )
    record = go(lambda clock: Meko(clock, late=late, found=late), dry["allocation"], dry=dry)
    assert record["status"] == "completed"
    assert record["degradations"] == []
    assert record["read_back"] == {"turn": True, "names_the_signers": True, "case_file": "matches"}
    seen = [row["found"]["by"] for row in record["delays"] if "found" in row]
    assert len(seen) == 2
    assert all((by is not None) == (late == 7) for by in seen)
    assert all(record["used"][bucket] <= most for bucket, most in dry["allocation"].items())


def test_a_used_up_quota_ends_the_searches_and_is_said(frozen, go):
    def poor(clock):
        meko = Meko(clock)
        meko.quota = {"context_search": 60}
        return meko

    record = go(poor)
    assert record["status"] == "completed"
    assert any("stopped calling Meko" in line for line in record["incomplete"])
    assert any(line.startswith("searches without an answer: ") for line in record["incomplete"])
    assert record["fake"]._used["context_search"] == 60


def dies(tool: str, at: int, error: Any) -> Any:
    class Dies(Meko):
        def __init__(self, clock):
            super().__init__(clock)
            original, seen = getattr(self, f"_{tool}"), Counter()

            def patched(args):
                seen[tool] += 1
                if seen[tool] == at:
                    if error is None:  # the processes of the detectors are gone
                        for process in multiprocessing.active_children():
                            process.kill()
                        return original(args)
                    raise error
                return original(args)

            setattr(self, f"_{tool}", patched)

    return Dies


@pytest.mark.parametrize(
    ("tool", "error", "reason"),
    [
        ("conversation_add_message", MekoError("x", "no", "INTERNAL"),
         "a Meko call failed: INTERNAL, with a memory write in doubt"),
        ("memory_add", TransportFailed("memory_add", "gone", None), "a memory write in doubt"),
        ("memory_search", None, "stopped without a word"),
        ("memory_add", None, "stopped without a word, with a memory write in doubt"),
    ],
    ids=["an-error", "a-write-without-an-answer", "a-process-that-dies", "a-process-that-dies-as-it-writes"],
)  # fmt: skip
def test_a_failure_in_the_middle_leaves_a_record_and_nothing_that_looks_whole(
    frozen, go, tmp_path, tool, error, reason
):
    with pytest.raises(LiveRunFailed) as failure:
        go(dies(tool, 40, error))
    (failed,) = failure.value.runs
    assert reason in failed["reason"]
    said = json.loads((Path(failed["directory"]) / "live.json").read_text("utf-8"))
    assert (said["status"], said["reason"]) == ("failed", failed["reason"])
    assert "block" not in said
    # What was decided until then can be read, in files that say what they are.
    assert not FILES & files(failed)
    kept = [rows(Path(failed["directory"]) / f"{name}.decisions.partial.jsonl") for name in BANKS]
    assert all(kept)
    assert sum(map(len, kept)) < 1131
    assert not multiprocessing.active_children()
    # Its calls are counted, a write in doubt is named, and it is not run again without a reason.
    spent = Counter(line["bucket"] for line in rows(backend(tmp_path).ledger_file))
    assert {b: n for b, n in failed["used_in_run"].items() if n} == {b: spent[b] for b in COUNTED}
    (run,) = backend(tmp_path).log().runs()
    assert run.status == "failed"
    # A turn in doubt is in no write index: only the detector's own process knows it, and says it.
    kinds = {"conversation_add_message": ["turn"], "memory_add": ["write"]}.get(tool, [])
    assert [doubt["kind"] for doubt in said["writes_in_doubt"]] == kinds
    with pytest.raises(LiveRunRefused, match="give its reason with --again"):
        go()


def test_a_run_stops_before_january_and_a_complete_one_is_not_repeated(frozen, go, tmp_path):
    with pytest.raises(LiveRunFailed, match="before the live replication's month"):
        go(lambda clock: Meko(clock, seconds=3600))
    again = ShowcaseOptions(confirmed=True, datapacks=10, again="it was too slow",
                            clock=VirtualClock(DECEMBER))  # fmt: skip
    assert go(options=again)["status"] == "completed"
    with pytest.raises(LiveRunRefused, match="has a complete run, and is not run again"):
        go(options=again)


# ----- what it may spend ----------------------------------------------------------------------------


def test_the_three_run_ids_never_get_more_than_the_run_together():
    used = {
        PARENT: {"turns": 0, "context_search": 13}, "bank-a": {"turns": 53, "context_search": 55},
        "bank-b": {"turns": 45, "context_search": 47},
    }  # fmt: skip
    whole = {"turns": 123, "context_search": 144}
    split = shares(whole, used)
    for bucket, most in whole.items():
        assert sum(row[bucket] for row in split.values()) == most
        assert all(row[bucket] >= used[name][bucket] for name, row in split.items())


def test_january_holds_it_beside_the_replication_and_its_repeats():
    record = load_record(RECORD)
    assert record is not None
    assert record.live_replication is not None
    assert len(record.live_replication.seeds) == 3
    page = (Path(__file__).parents[1] / "docs/live-january.md").read_text("utf-8")
    assert all(f"--cost {bucket}={n}" in " ".join(page.split()) for bucket, n in JANUARY.items())
    found = {row["bucket"]: row for row in january(allocation_for({**COUNTED, "context_search": 115}))}
    assert all(row["fits"] for row in found.values())
    # Kept: 342 calls for each of three worlds and two repeats.
    assert (found["context_search"]["january"], found["context_search"]["left"]) == (1710, 790)
    assert not january({"context_search": 791})[0]["fits"]


# ----- the command and the page ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [
        ["--check"], ["--live-confirm"], ["--again", "x"], ["--datapacks", "3"], ["--rehearsal", "x"],
        ["--memory", "live", "--count"], ["--memory", "live", "--complete-turns"],
        ["--memory", "live", "--check", "--live-confirm"], ["--publish", "x", "--count"],
    ],
    ids=" ".join,
)  # fmt: skip
def test_switches_that_do_not_go_together_are_refused(capsys, argv):
    assert main(["exchange", *argv]) == 2
    assert re.search(r"--.*(goe?s? |give it without)", capsys.readouterr().out)


def test_live_meko_is_never_called_without_live_settings(capsys):
    assert main(["exchange", "--memory", "live", "--live-confirm", "--datapacks", "3"]) == 2
    assert "nothing was spent" in capsys.readouterr().out


def test_the_dry_run_says_what_a_live_run_can_spend(frozen, capsys, tmp_path):
    assert main(["exchange", "--memory", "live", "--out", str(tmp_path / "out")]) == 0
    out = capsys.readouterr().out
    assert "completed on FakeMeko (a dry run)" in out
    assert "INCOMPLETE" not in out
    assert "DOES NOT FIT" not in out
    most = allocation_for({**COUNTED, "context_search": 115})
    for bucket, n in COUNTED.items():
        assert f"{bucket:<16}{n:>7}{most[bucket]:>12}" in out
    (run,) = (tmp_path / "out").iterdir()
    record = json.loads((run / "live.json").read_text("utf-8"))
    assert record["decided_otherwise"] == dict.fromkeys(BANKS, 0)
    assert record["allocation"] == most
    # The page's time.
    minutes = int(out.split("would take about ")[1].split()[0])
    assert abs(minutes - 35) <= 2
    # The way to the page works on a real run's file, and only as a rehearsal.
    assert main(["exchange", "--publish", str(run)]) == 2
    assert main(["exchange", "--publish", str(run), "--rehearsal", str(tmp_path / "page")]) == 0
    page = (tmp_path / "page/REHEARSAL-exchange.md").read_text("utf-8")
    assert "**REHEARSAL. This is a dry run on FakeMeko" in page
    text = page + (tmp_path / "page/REHEARSAL-exchange-live.json").read_text("utf-8")
    for private in (*record["datapacks"].values(), *record["datapack_names"].values(),
                    *record["public_keys"].values(), record["directory"], str(tmp_path)):  # fmt: skip
        assert private not in text


def test_the_runbook_is_short_and_its_commands_are_the_command_s():
    record = (Path(__file__).parents[1] / "docs/exchange-record.md").read_text("utf-8")
    book = record.split("**The runbook.**")[1].split("## Turning it on")[0]
    assert "(exchange-record.md#before-the-live-run)" in PAGE
    assert len(book.split()) <= 300
    dry, check, confirmed, publish = parsed(book)
    assert (dry.memory, dry.check, dry.live_confirm) == ("live", False, False)
    assert (check.memory, check.check, check.datapacks) == ("live", True, 1)
    assert (confirmed.memory, confirmed.live_confirm, confirmed.datapacks) == ("live", True, 1)
    assert publish.publish is not None
    seconds, _ = replication.settle_of(load_record(RECORD))
    assert f"a detector waits {seconds} seconds" in PAGE
