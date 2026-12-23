"""``rta showcase`` (rta.detect.showcase, docs/live-showcase.md): its dry run, and the live run's own path
and refusals rehearsed on FakeMeko with the clock moved. No live Meko call, no quota, no model."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from pydantic import SecretStr

from rta.cli import main
from rta.config import MekoMode, Settings
from rta.detect import live, replication, showcase
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveLog, LiveRunRefused, Slot
from rta.detect.pattern_cards import CURATOR
from rta.detect.run import AGENT_NAMES, replay_world
from rta.detect.showcase import ShowcaseOptions, check_options, rehearse, report, run_showcase
from rta.freeze import FreezeRecordError, load_record
from rta.memory import FakeMeko, MekoError, MemoryGateway, QuotaLedger, TransportFailed
from rta.memory.ledger import MONTHLY_CAPS, allocation_for
from tests.test_live_january import (
    RECORD,
    WORLDS,
    enter_january,
    fail_once,
    ledger_file,
    move_clock,
    reconcile,
    reserve,
    start,
)

DECEMBER = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
ALLOCATION = allocation_for({**dict.fromkeys(live.RUN_BUCKETS, 350), "kb_upload": 9, "kb_search": 108})
OPTIONS = ShowcaseOptions(confirmed=True, datapacks=10)
PACK_IDS = ("11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222")


@pytest.fixture(scope="module")
def committed():
    return load_record(RECORD)


@pytest.fixture
def frozen(monkeypatch, committed):
    """The committed freeze record, which the tests otherwise do not see, and a day in December."""
    monkeypatch.setattr(showcase, "load_record", lambda: committed)
    monkeypatch.setattr(replication, "load_record", lambda: committed)
    move_clock(monkeypatch.setattr, DECEMBER)
    return monkeypatch


def backend(tmp_path: Path) -> Any:
    return live._Backend(Settings(), tmp_path / "dry")


def one_run(seed: int, out: Path, there: Any, allocation: Any, options: ShowcaseOptions) -> Any:
    body = showcase._body(seed, options, None)
    return showcase.guarded(showcase.kind_of(seed), body, out, there, allocation, options, refuse=True)


def go(tmp_path: Path, options: ShowcaseOptions = OPTIONS, seed: int = 100, **changes: Any) -> dict[str, Any]:
    """The live run's path with every refusal, on FakeMeko."""
    allocation = changes.get("allocation", ALLOCATION)
    return asyncio.run(one_run(seed, tmp_path / "out", backend(tmp_path), allocation, options))


def refused(tmp_path: Path, why: str, options: ShowcaseOptions = OPTIONS) -> None:
    before = backend(tmp_path).log().runs()
    with pytest.raises(LiveRunRefused, match=why):
        go(tmp_path, options)
    assert backend(tmp_path).log().runs() == before  # refused before a run is logged


def complete(log: LiveLog, seed: int, status: str = "completed", **end: Any) -> None:
    """A line of the live replication in the log: ids only, no world is built."""
    run_id = f"replication-{seed}"
    log.start(run_id, live.world_key(seed, "patterns", "model"), Slot(None, None))
    log.end(run_id, status, **end)


# ----- the dry run --------------------------------------------------------------------------------


def test_the_dry_run_stores_everything_and_counts_its_calls(frozen, tmp_path, capsys, monkeypatch):
    # Even with live settings nothing leaves the machine without --live-confirm.
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    monkeypatch.setattr(live, "open_gateway", lambda *a, **k: pytest.fail("a live gateway was opened"))
    assert main(["showcase", "--out", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert "on FakeMeko (a dry run)" in printed
    assert "a demonstration, not a result" in printed
    (directory,) = (tmp_path / "out").iterdir()
    assert directory.name.startswith("showcase-105-2026")
    saved = json.loads((directory / "live.json").read_text("utf-8"))
    assert saved["status"] == "completed"
    assert saved["backend"] == "fake-dry-run"
    assert saved["incomplete"] == []
    assert saved["decided_otherwise"] == 0
    stored, seen, updates = saved["stored"], saved["seen"], saved["stats"]["case_updates"]
    assert stored["decision_turns"] == stored["case_files"] == updates
    assert seen["updates_with_a_playbook_from_meko"] == updates
    # The gaps stay in the run's own trace, so they are never called stored on Meko.
    assert seen["retrieval_gaps_in_the_local_trace"] > 0
    assert not [name for name in stored if "gap" in name]
    assert printed.index("stored on FakeMeko") < printed.index("what the run did with it")
    assert printed.index("what the run did with it") < printed.index("retrieval gaps in the local trace")
    assert (stored["playbooks_indexed"], stored["pattern_cards_indexed"]) == (6, 3)
    assert stored["token_records"] == 4  # one per channel agent
    assert saved["memories"] == {"signals": updates, "patterns": 3}
    # Every call is in the counts, and the allocation is a quarter more in every bucket.
    attempts = [
        json.loads(line) for line in (directory / "meko-attempts.jsonl").read_text("utf-8").splitlines()
    ]
    assert Counter(a["tool"] for a in attempts) == saved["calls"]
    for bucket in MONTHLY_CAPS:
        assert saved["allocation"][bucket] >= saved["used"][bucket] * 5 / 4
        assert saved["used"][bucket] > 0
    assert saved["allocation"]["kb_search"] == 135  # nine documents polled at most twelve times each
    # The owner's own ledger and log were not touched.
    assert not Settings().ledger_file.parent.exists()
    # The settle wait of the freeze record comes before the reads.
    assert saved["waits"]["waits"] > 200
    # The case the demo tells is one the portal can show: stopped on a recalled pattern alone.
    (case,) = [c for c in saved["look_at"] if c["attack"] and c["attack"].startswith("W2-05")]
    assert (case["case_id"], case["event_id"], case["patterns"]) == ("case-0046", "ev-01299", ["pattern-2"])
    assert case["cards"] == ["pattern-2.md"]
    files = [json.loads(line) for line in (directory / "case_files.jsonl").read_text("utf-8").splitlines()]
    assert case["event_id"] in {f["event_id"] for f in files}


def test_the_extras_and_the_live_path_change_no_decision(frozen, tmp_path):
    record = asyncio.run(rehearse(105, tmp_path / "out", ShowcaseOptions(), Settings()))
    _, plain = asyncio.run(replay_world(105))
    assert record["decisions"] == [(d["event_id"], d["score"], d["action"]) for d in plain.decisions]


def test_what_it_names_leaves_the_held_out_wave_out(frozen, tmp_path):
    record = asyncio.run(rehearse(105, tmp_path / "out", ShowcaseOptions(gaps=False), Settings()))
    assert {str(case["attack"])[:2] for case in record["look_at"]} <= {"W1", "W2", "No"}
    assert not [name for name in record["seen"] if "gap" in name]
    assert "selflearning_query_log" not in record["calls"]
    assert record["used"]["context_search"] < 250


# ----- the live run's path, on FakeMeko -----------------------------------------------------------


def test_a_december_run_meters_outside_the_study_and_is_in_the_log(frozen, tmp_path):
    record = go(tmp_path)
    assert record["status"] == "completed"
    (run,) = backend(tmp_path).log().runs()
    assert (run.run_id, run.world, run.status) == (
        record["run_id"],
        "showcase/seed-100/rules/live",
        "completed",
    )
    assert len(run.datapacks) == 2
    names = record["datapack_names"].values()
    assert all(name.startswith("rta-showcase-100-20261228T") and len(name) <= 60 for name in names)
    lines = [json.loads(line) for line in backend(tmp_path).ledger_file.read_text("utf-8").splitlines()]
    assert {line["pool"] for line in lines} == {"showcase"}
    assert {line["ts"][:7] for line in lines} == {"2026-12"}


@pytest.mark.parametrize(
    "now", ["2026-12-31T18:00", "2027-01-01T00:30", "2027-01-05T09:00", "2027-01-10T23:58"]
)
def test_the_replication_s_days_are_kept_free(frozen, tmp_path, now):
    move_clock(frozen.setattr, datetime.fromisoformat(f"{now}:00+00:00"))
    log = backend(tmp_path).log()
    refused(tmp_path, "kept for the live replication, and its worlds 3, 4, 5 have no complete run")
    complete(log, 3)
    complete(log, 4)
    complete(log, 5, "failed", reason="x", repeatable=False)
    refused(tmp_path, "and its worlds 5 have no complete run yet")
    complete(LiveLog(log.path), 50)  # another world's complete run changes nothing
    refused(tmp_path, "and its worlds 5 have no")


def test_it_may_run_once_the_replication_is_over(frozen, tmp_path):
    move_clock(frozen.setattr, datetime(2027, 1, 6, 9, 0, tzinfo=UTC))
    for seed in (3, 4, 5):
        complete(backend(tmp_path).log(), seed)
    assert go(tmp_path)["status"] == "completed"
    move_clock(frozen.setattr, datetime(2027, 1, 11, 9, 0, tzinfo=UTC))
    assert go(tmp_path / "later")["status"] == "completed"  # past the end date, whatever ran


def test_a_run_still_going_before_january_stops_itself(frozen, tmp_path):
    move_clock(frozen.setattr, datetime(2026, 12, 31, 17, 55, tzinfo=UTC))
    frozen.setattr(showcase, "STOP_BEFORE", timedelta(hours=5, minutes=45))  # 18:15, not 23:30
    with pytest.raises(LiveRunFailed, match="stopped at 2026-12-31 18:15 UTC") as failure:
        go(tmp_path)
    (run,) = backend(tmp_path).log().runs()
    assert (run.status, run.repeatable) == ("failed", False)
    assert failure.value.runs[0]["run_id"] == run.run_id


def test_without_a_freeze_record_nothing_runs(frozen, tmp_path):
    frozen.setattr(showcase, "load_record", lambda: None)
    refused(tmp_path, "no valid tuning freeze record")


def test_one_live_run_at_a_time(frozen, tmp_path):
    with backend(tmp_path).log().running():
        refused(tmp_path, "another live run is going")


def test_a_waiting_repeat_comes_first(frozen, tmp_path):
    complete(backend(tmp_path).log(), 3, "failed", reason="x", repeatable=True)
    refused(tmp_path, "its repeat comes first")


def test_a_second_showcase_needs_a_reason(frozen, tmp_path):
    first = go(tmp_path)
    refused(tmp_path, "the showcase ran before")
    refused(tmp_path, "needs its reason", ShowcaseOptions(confirmed=True, datapacks=12, again=" "))
    second = go(tmp_path, ShowcaseOptions(confirmed=True, datapacks=12, again="the portal was down"))
    assert second["again"] == "the portal was down"
    assert not set(second["datapacks"].values()) & set(first["datapacks"].values())


def test_datapack_slots_are_kept_for_the_replication(frozen, tmp_path):
    refused(tmp_path, "give --datapacks N", ShowcaseOptions(confirmed=True))
    # Two for the showcase, and ten for three worlds and two repeats.
    refused(tmp_path, "39 datapacks, 2 new and 10 kept", ShowcaseOptions(confirmed=True, datapacks=39))
    checks = showcase.Checks(
        showcase.kind_of(100), backend(tmp_path), ShowcaseOptions(datapacks=38), ALLOCATION, DECEMBER
    )
    assert checks.slots() == "38 of 50 used, 2 needed, 10 kept for the live replication"


def test_the_month_s_balance_must_hold_the_allocation(frozen, tmp_path):
    ledger = backend(tmp_path).ledger()
    ledger.reconcile("context_search", 2500 - ALLOCATION["context_search"] + 1)
    refused(tmp_path, "balance in context_search")
    # A portal that shows more than the ledger counts, before the balance is checked.
    portal = {"memory_search": 2400}
    refused(tmp_path, "balance in memory_search", ShowcaseOptions(True, 10, portal))
    assert ledger.used("memory_search") == 2400


def test_the_study_s_reservation_is_never_spent(frozen, tmp_path):
    move_clock(frozen.setattr, datetime(2027, 1, 6, 9, 0, tzinfo=UTC))
    for seed in (3, 4, 5):
        complete(backend(tmp_path).log(), seed)
    ledger = QuotaLedger(backend(tmp_path).ledger_file)
    ledger.reserve_pool(live.STUDY_POOL, "2027-01", {"context_search": 1800})
    assert go(tmp_path)["status"] == "completed"  # 2500 - 1800 leaves room for one
    refused(tmp_path, "balance in context_search", ShowcaseOptions(True, 12, again="once more"))


# ----- what goes wrong ----------------------------------------------------------------------------


def test_a_write_in_doubt_fails_it_and_nothing_is_repeated(frozen, tmp_path):
    fail_once(frozen, "memory_add", TransportFailed("memory_add", "connection lost"), at=50)
    with pytest.raises(LiveRunFailed, match="write in doubt"):
        go(tmp_path)
    (run,) = backend(tmp_path).log().runs()
    assert (run.status, run.repeatable) == ("failed", False)
    refused(tmp_path, "the showcase ran before")


def test_what_an_extra_loses_is_listed_and_fails_nothing(frozen, tmp_path):
    fail_once(frozen, "artifact_put", TransportFailed("artifact_put", "connection lost"), at=5)
    fail_once(frozen, "track_token_usage", TransportFailed("track_token_usage", "connection lost"))
    # The seventh upload is the first pattern card.
    failure = TransportFailed("knowledgebase_upload_document", "connection lost")
    fail_once(frozen, "knowledgebase_upload_document", failure, at=7)
    record = go(tmp_path)
    assert record["status"] == "completed"
    assert record["incomplete"] == [
        "cards not indexed: 1 (failed: TransportFailed)",
        "case files not stored: 1",
        "token records not stored: 1",
    ]  # fmt: skip
    _, plain = asyncio.run(replay_world(100))
    assert record["decisions"] == [(d["event_id"], d["score"], d["action"]) for d in plain.decisions]


@pytest.mark.parametrize("tool", ["knowledgebase_upload_document", "knowledgebase_document_status"])
def test_a_playbook_meko_does_not_take_is_listed_and_fails_nothing(frozen, tmp_path, tool):
    fail_once(frozen, tool, TransportFailed(tool, "connection lost"))  # the first playbook's
    record = go(tmp_path)
    assert record["status"] == "completed"
    assert record["stored"]["playbooks_indexed"] == 5
    assert record["incomplete"] == ["playbooks not indexed: 1 (failed: TransportFailed)"]
    states = [book["state"] for book in record["stats"]["playbooks"]["uploaded"]]
    assert states == ["failed: TransportFailed", *["completed"] * 5]


@pytest.mark.parametrize(
    ("tool", "lost"),
    [
        ("selflearning_query_log", ["not found in the search log", "not verified by Meko"]),
        ("selflearning_verify", ["not verified by Meko"]),
    ],
)
def test_what_the_gaps_ask_in_vain_is_listed(frozen, tmp_path, tool, lost):
    def refuse(self, args):
        raise MekoError(tool, "server_error")

    frozen.setattr(FakeMeko, f"_{tool}", refuse)
    record = go(tmp_path)
    assert record["status"] == "completed"
    seen, listed = record["seen"], record["incomplete"]
    assert seen["gaps_a_confirmation_changed"] > 0
    assert len(listed) == len(lost)
    for line, what in zip(listed, lost, strict=True):
        assert line.startswith(f"gap searches {what}: ")
    changed = seen["gaps_a_confirmation_changed"]
    if tool == "selflearning_verify":
        assert listed == [f"gap searches not verified by Meko: {changed} (failed: MekoError)"]
    else:
        assert listed[0].endswith("(failed: MekoError)")
        assert listed[1] == f"gap searches not verified by Meko: {changed} (no logged search)"
        assert seen["gap_searches_found_in_the_search_log"] == 0


def test_a_gap_s_search_that_is_not_asked_again_is_listed(frozen, tmp_path):
    asked = MemoryGateway.recall_pattern_candidates

    async def refuse(self, *args, **kwargs):
        if self.agent_id == f"rta-{CURATOR}":  # the decider's own searches go on
            raise MekoError("context_search", "server_error")
        return await asked(self, *args, **kwargs)

    frozen.setattr(MemoryGateway, "recall_pattern_candidates", refuse)
    record = go(tmp_path)
    changed = record["seen"]["gaps_a_confirmation_changed"]
    assert record["incomplete"] == [f"gap searches not asked again: {changed} (failed: MekoError)"]


def test_a_gateway_that_stops_is_listed(frozen, tmp_path):
    record = go(tmp_path, allocation={**ALLOCATION, "turns": 40})
    assert record["status"] == "completed"
    assert any(line.startswith("decider stopped calling Meko") for line in record["incomplete"])
    # Only what Meko took is called stored.
    updates = record["stats"]["case_updates"]
    assert record["stored"]["decision_turns"] == 40
    assert f"decision turns not stored: {updates - 40}" in record["incomplete"]
    assert record["stored"]["case_files"] < updates


@pytest.mark.parametrize("ending", ["completed", "died"])
def test_january_runs_as_if_no_showcase_had_run(monkeypatch, tmp_path, capsys, ending, committed):
    """The same ledger and live-run log: a showcase in December, then the replication's first world."""
    out = tmp_path / "runs"
    monkeypatch.setenv("RTA_LEDGER_FILE", str(ledger_file(out)))
    monkeypatch.setattr(showcase, "load_record", lambda: committed)
    move_clock(monkeypatch.setattr, DECEMBER)
    there = live._Backend(Settings(), ledger_file(out).parent)
    if ending == "died":
        there.log().start("showcase-died", "showcase/seed-100/rules/live", Slot(None, None))
    else:
        asyncio.run(one_run(105, out, there, ALLOCATION, OPTIONS))
    enter_january(monkeypatch.setattr)
    reserve(capsys)
    code, printed = start(capsys, out, WORLDS[0], reconcile(capsys, out))
    assert code == 0, printed
    before, world = there.log().runs()
    assert before.status == ("failed" if ending == "died" else "completed")
    assert (world.status, world.repeat_of) == ("completed", None)
    # And in January another showcase is refused until the other worlds are complete.
    monkeypatch.setattr(showcase, "load_record", replication.load_record)
    with pytest.raises(LiveRunRefused, match=f"its worlds {WORLDS[1]}, {WORLDS[2]} have no complete run"):
        asyncio.run(one_run(105, out, there, ALLOCATION, OPTIONS))


# ----- the command --------------------------------------------------------------------------------


def test_live_meko_needs_its_confirmation_its_mode_and_a_development_world():
    live_settings = Settings().model_copy(update={"meko_mode": MekoMode.LIVE})
    for seed in (0, 1, 2, 3, 22, 99, 120):
        with pytest.raises(LiveRunRefused, match="a development world only"):
            check_options(seed, live_settings, OPTIONS)
    for mode in (MekoMode.FAKE, MekoMode.RECORD, MekoMode.REPLAY):
        with pytest.raises(LiveRunRefused, match="needs RTA_MEKO_MODE=live"):
            check_options(105, live_settings.model_copy(update={"meko_mode": mode}), OPTIONS)
    with pytest.raises(LiveRunRefused, match="never called from the tests"):
        asyncio.run(run_showcase(105, Path("out"), OPTIONS, live_settings))


def test_a_live_run_needs_its_settings_and_real_time(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST")  # its refusal comes first; check_options calls nothing
    settings = Settings().model_copy(update={"meko_mode": MekoMode.LIVE})
    with pytest.raises(LiveRunRefused, match=r"needs: MEKO_API_KEY.*RTA_DATAPACK_SIGNALS"):
        check_options(105, settings, OPTIONS)
    complete_settings = settings.model_copy(update={
        "meko_api_key": SecretStr("mko_tkn_not_a_real_key"),
        "datapack_signals": PACK_IDS[0], "datapack_patterns": PACK_IDS[1],
    })  # fmt: skip
    check_options(105, complete_settings, OPTIONS)
    with pytest.raises(LiveRunRefused, match="keeps real time"):
        check_options(105, complete_settings, replace(OPTIONS, clock=object()))


def test_without_a_valid_freeze_record_there_is_no_showcase(frozen, tmp_path):
    def broken():
        raise FreezeRecordError("damaged")

    for load in (broken, lambda: None):
        frozen.setattr(showcase, "load_record", load)
        refused(tmp_path, "no valid tuning freeze record")


def test_development_datapacks_that_served_a_run_are_refused(frozen, tmp_path):
    there = backend(tmp_path)
    there.log().start("an-earlier-run", "seed-0/patterns/rules/live", Slot(None, None))
    there.log().add_datapack("an-earlier-run", str(there.setup_datapacks().signals))
    there.log().end("an-earlier-run", "completed")
    refused(tmp_path, "development datapacks served a run")


def test_the_live_command_from_its_options_to_its_report(frozen, tmp_path, capsys):
    """``--live-confirm`` with FakeMeko where live Meko would be, and the refusal of the tests lifted."""
    made = live._Backend
    frozen.setattr(live, "_Backend", lambda settings, dry: made(settings, dry or tmp_path / "dry"))
    frozen.setattr(showcase, "check_options", lambda seed, settings, options: None)
    command = ["showcase", "--live-confirm", "--datapacks", "10", "--out", str(tmp_path / "out")]
    assert main(command) == 0
    printed = capsys.readouterr().out
    assert ": completed on live Meko" in printed
    assert "events decided otherwise than offline on FakeMeko: 0" in printed
    assert "a demonstration, not a result" in printed
    (run,) = backend(tmp_path).log().runs()  # the rehearsals before it have logs of their own
    assert run.allocation["context_search"] == 415
    assert main(command) == 2
    assert "showcase refused (nothing was spent): the showcase ran before" in capsys.readouterr().out
    fail_once(frozen, "memory_add", TransportFailed("memory_add", "connection lost"))
    assert main(command) == 3
    assert "showcase failed: " in capsys.readouterr().out


@pytest.mark.parametrize("seed", ["0", "2", "3", "22", "120"])
def test_the_command_takes_development_worlds_only(seed):
    with pytest.raises(SystemExit):
        main(["showcase", "--seed", seed])


def test_the_check_looks_at_everything_and_writes_nothing(frozen, capsys):
    settings = Settings()
    assert main(["showcase", "--check"]) == 1
    printed = capsys.readouterr().out
    assert "NO    settings: needs RTA_MEKO_MODE=live\n" in printed
    assert "NO    datapacks: count the datapacks" in printed
    for name, value in {
        "RTA_MEKO_MODE": "live", "MEKO_API_KEY": "mko_tkn_not_a_real_key",
        "RTA_DATAPACK_SIGNALS": PACK_IDS[0], "RTA_DATAPACK_PATTERNS": PACK_IDS[1],
    }.items():  # fmt: skip
        frozen.setenv(name, value)
    assert main(["showcase", "--check", "--datapacks", "12"]) == 0
    printed = capsys.readouterr().out
    assert "NO" not in printed
    assert "ok    balance: turns 9000 left" in printed
    assert "The live showcase may start now. It takes about" in printed
    # A higher count of the portal's is taken, and still nothing is written.
    portal = ["showcase", "--check", "--datapacks", "12", "--portal"]
    assert main([*portal, "context_search=600"]) == 0
    assert "context_search 1900 left, 415 needed" in capsys.readouterr().out
    assert main([*portal, "context_search=2100"]) == 1
    assert "NO    balance: by the portal's count the month's balance in context_search (400) is below" in (
        capsys.readouterr().out
    )
    assert main([*portal, "searches=1"]) == 1
    assert "NO    balance: not a metered bucket: searches" in capsys.readouterr().out
    assert main(["showcase", "--check", "--live-confirm", "--datapacks", "12"]) == 2
    assert "--check only looks" in capsys.readouterr().out
    move_clock(frozen.setattr, datetime(2027, 1, 3, 9, 0, tzinfo=UTC))
    assert main(["showcase", "--check", "--datapacks", "12"]) == 1
    assert "NO    time: from 2026-12-31 18:00 to 2027-01-10 23:59 UTC" in capsys.readouterr().out
    assert not settings.ledger_file.exists()
    assert LiveLog.beside(settings.ledger_file).runs() == []
    assert report(showcase.kind_of(105), Settings(), OPTIONS, ALLOCATION)  # the same lines as a list


def test_only_the_explicit_argument_takes_extras_on_a_run_s_own_gateways():
    gateways = dict.fromkeys(AGENT_NAMES)
    for given in ({"pattern_cards": True}, {"retrieval_gaps": True}):
        with pytest.raises(ValueError, match="never on the live path"):
            asyncio.run(replay_world(100, gateways=gateways, **given))
        with pytest.raises(ValueError, match="one per agent"):  # the curator's gateway is missing
            asyncio.run(replay_world(100, gateways=gateways, extras_on_own_gateways=True, **given))
    with pytest.raises(ValueError, match="one per agent"):  # and one too many without an extra
        asyncio.run(replay_world(100, gateways={**gateways, CURATOR: None}, extras_on_own_gateways=True))


def test_fakemeko_keeps_what_the_showcase_stores(frozen, tmp_path):
    there = backend(tmp_path)
    asyncio.run(one_run(100, tmp_path / "out", there, ALLOCATION, OPTIONS))
    assert isinstance(there.fake, FakeMeko)
    assert len(there.fake.tokens) == 4
    assert {(row["input_tokens"], row["output_tokens"]) for row in there.fake.tokens} == {(0, 0)}


# ----- the event store, without a database (with one: tests/test_showcase_store_db.py) --------------


def test_without_store_no_database_is_touched(frozen, tmp_path, monkeypatch):
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: pytest.fail("a database was called"))
    record = go(tmp_path)
    assert "event_store" not in record
    assert "store" not in record["stats"]


def test_store_postgres_needs_a_database_that_answers(frozen, tmp_path, capsys, monkeypatch):
    command = ["showcase", "--store", "postgres", "--out", str(tmp_path / "out")]
    assert main(command) == 2
    assert "refused (nothing was spent): the event store is not ready: Database 'url' needs: RTA_" in (
        capsys.readouterr().out
    )
    # Nothing listens on port 1.
    monkeypatch.setenv("RTA_DATABASE_URL", "postgresql://someone:hunter2@127.0.0.1:1/rta")
    assert main(command) == 2
    printed = capsys.readouterr().out
    assert "the event store is not ready: Database: could not connect" in printed
    assert not [word for word in ("someone", "hunter2", "127.0.0.1") if word in printed]
    assert not (tmp_path / "out").exists()
    refused(tmp_path, "the event store is not ready", replace(OPTIONS, postgres=True))


def test_the_log_names_the_conversation_that_holds_the_turn(frozen, tmp_path):
    create = FakeMeko._conversation_create

    def lost(self, args):
        if args["title"].endswith(", turns 121-160") or args["title"].endswith(", turns 1-40"):
            raise TransportFailed("conversation_create", "no answer")
        return create(self, args)

    frozen.setattr(FakeMeko, "_conversation_create", lost)
    record = go(tmp_path, seed=105)
    (case,) = [c for c in record["look_at"] if c["case_id"] == "case-0046"]
    assert (case["turn"], case["conversation"].partition(", ")[2]) == (140, "turns 81-120")
    first = json.loads((Path(record["directory"]) / "trace.jsonl").read_text("utf-8").splitlines()[0])
    assert first["decision_record"]["conversation"] == f"rta-decider {record['run_id']}"  # the probes' own
    assert "new conversations not opened: 2 (their turns are in the one before)" in record["incomplete"]
