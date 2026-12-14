"""Guided live tuning (rta.detect.tuning): the time-to-searchable measurement wired into a live run,
always through the dry run on FakeMeko or a FakeMeko gateway, with rules agents and a clock that
skips its waits. No live Meko call, no quota, no model, and only the tuning seeds 0 and 1 and the
development seed 100."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rta.cli import main
from rta.config import Settings
from rta.detect import live, tuning
from rta.detect.live import LiveOptions, run_live_world
from rta.detect.live_log import LiveRunRefused
from rta.detect.searchable import (
    FIRST_WAIT,
    MIN_M,
    PollRefused,
    SearchableLog,
    Waits,
    WorldShape,
    fit_sample_size,
    worst_case,
)
from rta.detect.tuning import (
    HeldGateway,
    Measured,
    SamplePlan,
    TuningRefused,
    VirtualClock,
    derive,
    development_m,
    plan_development,
    plan_tuning,
    shape_from_costs,
)
from rta.memory import FakeMeko, MemoryGateway, QuotaLedger
from rta.memory.factory import FAKE_DATAPACKS

COSTS = {"turns": 300, "memory_search": 300, "context_search": 300, "memory_add": 300}
START = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
DEVELOPMENT = 100
TEXT = "email channel: new device, password reset"


# ----- the guided run, through the dry run --------------------------------------------------------


@pytest.fixture(autouse=True)
def unmetered_poll_tools(monkeypatch):
    """As if the isolated test had shown that Meko meters neither poll tool: otherwise every listing
    page counts in the worst case, and at these costs S would be 0 (no polls at all)."""
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")


def options(tmp_path: Path, **changes) -> LiveOptions:
    values = {"costs": COSTS, "portal": None, "dry_run": True, "dry_dir": tmp_path / "dry",
              "clock": VirtualClock(START)}  # fmt: skip
    return LiveOptions(**{**values, **changes})


def run(tmp_path: Path, seed: int, **changes):
    opts = options(tmp_path, **changes)
    return asyncio.run(run_live_world(seed, tmp_path / "out", opts, settings=Settings()))


def lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def tuning_log(tmp_path: Path) -> Path:
    return tmp_path / "dry" / "meko-searchable.jsonl"


def development_log(tmp_path: Path) -> Path:
    return tmp_path / "dry" / tuning.DEVELOPMENT_LOG


def test_a_tuning_run_needs_m_from_a_development_measurement_first(tmp_path):
    with pytest.raises(LiveRunRefused, match="M needs a live development measurement"):
        run(tmp_path, 0)
    assert not (tmp_path / "out").exists()
    # A development run without --measure-searchable measures nothing, so M is still missing.
    run(tmp_path, DEVELOPMENT)
    assert not development_log(tmp_path).exists()
    with pytest.raises(LiveRunRefused, match="M needs"):
        run(tmp_path, 0)


def test_a_development_measurement_gives_m_and_takes_no_waits(tmp_path):
    result = run(tmp_path, DEVELOPMENT, measure=True)
    assert result["status"] == "completed"
    searchable = result["searchable"]
    assert searchable["log"] == tuning.DEVELOPMENT_LOG
    assert searchable["measurement_run_id"] == result["run_id"] + tuning.POLL_RUN_SUFFIX
    assert searchable["waits"] is False
    entries = lines(development_log(tmp_path))
    assert entries[0]["event"] == "sample"
    assert entries[0]["run"] == result["run_id"]
    assert entries[0]["m"] == MIN_M
    assert not [e for e in entries if e["event"] == "wait"]
    assert not tuning_log(tmp_path).exists()  # the development log only gives M
    measured = [e for e in entries if e["event"] == "measured"]
    turns = [e for e in measured if e["kind"] == "turn"]
    assert turns
    assert len(turns) == searchable["measured"]["turns"] <= searchable["s"]
    # FakeMeko extracts nothing from a turn: every turn is non-extracting, so M is its floor.
    assert {e["status"] for e in turns} == {"non_extracting"}
    m, source = development_m(SearchableLog(development_log(tmp_path)))
    assert (m, source) == (MIN_M, result["run_id"])
    saved = json.loads((Path(result["directory"]) / "live.json").read_text("utf-8"))
    assert saved["searchable"] == searchable
    # The polls are the measurement gateway's, apart from the run's own cost.
    polls = QuotaLedger(tmp_path / "dry" / "ledger.jsonl", run_id=searchable["measurement_run_id"])
    assert polls.used_in_run("memory_search") > 0


def test_a_guided_tuning_run_measures_logs_and_waits(tmp_path):
    first = run(tmp_path, DEVELOPMENT, measure=True)
    result = run(tmp_path, 0)
    assert result["status"] == "completed"
    searchable = result["searchable"]
    assert searchable["log"] == "meko-searchable.jsonl"
    assert searchable["m"] == MIN_M
    assert searchable["m_from"] == first["run_id"]
    # S is set by this first tuning run: both tuning worlds' worst case plus twice the cost fits.
    shape = shape_from_costs(COSTS, ("signals", "patterns"))
    assert searchable["s"] == searchable["frozen_s"] > 0
    assert searchable["fits"] is True
    entries = lines(tuning_log(tmp_path))
    assert entries[0] == {**entries[0], "event": "sample", "run": result["run_id"], "s": searchable["s"],
                          "m": MIN_M}  # fmt: skip
    measured = [e for e in entries if e["event"] == "measured"]
    by = {kind: [e for e in measured if e["kind"] == kind] for kind in ("write", "turn")}
    s = searchable["s"]
    assert len(by["turn"]) == min(s, result["stats"]["case_updates"])
    for pack in ("signals", "patterns"):
        writes = [e for e in by["write"] if e["pack"] == pack]
        assert 0 < len(writes) <= s
        assert searchable["measured"][pack] == len(writes)
        # FakeMeko makes a write searchable at once: found at the first poll, 5 seconds after it.
        assert {e["status"] for e in writes} == {"found"}
        assert all(5 <= e["seconds"] < 6 for e in writes)
    assert {e["status"] for e in by["turn"]} == {"non_extracting"}
    # The final listing came 600 s after the last sampled turn's measurement, and found nothing late.
    assert searchable["final_listing"] is True
    assert not [e for e in entries if e["event"] == "late"]
    # Waits were taken: unmeasured and non-extracting writes and turns need one, twice the longest
    # time so far (10 minutes before the first time).
    waits = [e for e in entries if e["event"] == "wait"]
    assert waits
    assert all(e["slept"] <= e["seconds"] for e in waits)
    log = SearchableLog(tuning_log(tmp_path))
    assert waits[-1]["seconds"] == pytest.approx(2 * log.longest())
    assert log.settle_time() == pytest.approx(max(2 * log.longest(), waits[-1]["seconds"]))
    unmetered = {"datapack_describe", "memory_get_all"}
    assert searchable["worst_case"] == worst_case(shape, s, MIN_M, unmetered=unmetered)


def test_the_first_tuning_run_freezes_s_and_later_runs_keep_it(tmp_path, monkeypatch):
    run(tmp_path, DEVELOPMENT, measure=True)
    first = run(tmp_path, 0)
    frozen = first["searchable"]["s"]
    second = run(tmp_path, 1)
    assert second["searchable"]["s"] == second["searchable"]["frozen_s"] == frozen
    assert second["searchable"]["m_from"] is None  # M was frozen by the first run
    # A later run whose worst case no longer fits the balance makes no polls, only the waits.
    monkeypatch.setattr(tuning, "unreserved_balance", lambda ledger: dict.fromkeys(COSTS, 0))
    third = run(tmp_path, 0, rerun="changed the prefilter")
    assert third["searchable"]["s"] == 0
    assert third["searchable"]["frozen_s"] == frozen
    assert third["searchable"]["fits"] is False
    entries = lines(tuning_log(tmp_path))
    assert not [e for e in entries if e.get("run") == third["run_id"] and e["event"] in ("poll", "measured")]
    assert [e for e in entries if e.get("run") == third["run_id"] and e["event"] == "wait"]
    samples = [e for e in entries if e["event"] == "sample"]
    assert [e["s"] for e in samples] == [frozen, frozen, 0]


def test_no_poll_from_the_cutoff_and_the_run_only_waits(tmp_path):
    run(tmp_path, DEVELOPMENT, measure=True, clock=VirtualClock(START))
    late = VirtualClock(datetime(2026, 12, 31, 23, 49, 30, tzinfo=UTC))
    result = run(tmp_path, 0, clock=late)
    assert result["status"] == "completed"
    assert result["searchable"]["stopped"] is True
    entries = [e for e in lines(tuning_log(tmp_path)) if e.get("run") == result["run_id"]]
    sent = [e for e in entries if e["event"] == "poll" and e["sent_at"]]
    assert all(e["sent_at"] < "2026-12-31T23:50:00" for e in sent)
    assert [e for e in entries if e["event"] == "measured" and e["status"] == "stopped"]
    assert [e for e in entries if e["event"] == "wait"]


def test_a_refused_poll_fails_the_run_and_it_is_repeated_once(tmp_path, monkeypatch):
    run(tmp_path, DEVELOPMENT, measure=True)
    original, calls = tuning.measure_write, {"n": 0}

    async def refused_once(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PollRefused("a time-to-searchable poll (memory_search) was refused")
        return await original(*args, **kwargs)

    monkeypatch.setattr(tuning, "measure_write", refused_once)
    result = run(tmp_path, 0)
    failed, repeat = result["runs"]
    assert failed["status"] == "failed"
    assert failed["reason"] == "a time-to-searchable poll was refused or degraded the gateway"
    assert repeat["status"] == "completed"
    assert repeat["repeat_of"] == failed["run_id"]
    record = json.loads((Path(failed["directory"]) / "live.json").read_text("utf-8"))
    assert record["searchable"]["s"] > 0
    # Both runs are in the tuning log (L10: superseded runs included), and the repeat kept S.
    samples = [e for e in lines(tuning_log(tmp_path)) if e["event"] == "sample"]
    assert [e["run"] for e in samples] == [failed["run_id"], repeat["run_id"]]
    assert samples[0]["s"] == samples[1]["s"]


def test_rta_searchable_derives_what_the_freeze_needs(tmp_path, capsys):
    run(tmp_path, DEVELOPMENT, measure=True)
    result = run(tmp_path, 0)
    ledger = tmp_path / "dry" / "ledger.jsonl"
    out = tmp_path / "searchable.json"
    assert main(["searchable", "--ledger", str(ledger), "--out", str(out)]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown == json.loads(out.read_text("utf-8"))
    log = SearchableLog(tuning_log(tmp_path))
    settle = log.settle_time()
    assert shown["settle"] == {"seconds": -(-settle // 1), "assumption_held": True}
    assert shown["replication_settle"]["seconds"] == shown["settle"]["seconds"]
    assert shown["frozen"] == {"s": result["searchable"]["s"], "m": MIN_M, "run": result["run_id"]}
    assert shown["development_m"]["m"] == MIN_M
    poll_run = QuotaLedger(ledger, run_id=result["searchable"]["measurement_run_id"])
    assert shown["polls_ledger"][result["run_id"]]["memory_search"] == poll_run.used_in_run("memory_search")
    assert shown["tuning"]["assumption_failed"] is False


def test_rta_searchable_reads_a_copy_of_the_ledger_and_refuses_a_missing_one(tmp_path, capsys):
    run(tmp_path, DEVELOPMENT, measure=True)
    run(tmp_path, 0)
    # The ledger and the logs alone, in a folder of their own: no lock file next to the ledger yet.
    alone = tmp_path / "alone"
    alone.mkdir()
    names = ("ledger.jsonl", "meko-searchable.jsonl", tuning.DEVELOPMENT_LOG)
    for name in names:
        (alone / name).write_bytes((tmp_path / "dry" / name).read_bytes())
    before = (alone / "ledger.jsonl").read_bytes()
    assert main(["searchable", "--ledger", str(alone / "ledger.jsonl")]) == 0
    assert (alone / "ledger.jsonl").read_bytes() == before
    assert not (alone / "ledger.jsonl.lock").exists()  # the ledger was read from a copy
    capsys.readouterr()
    # Without the ledger the runs used, the polls cannot be counted: refused, not zero.
    (alone / "ledger.jsonl").unlink()
    with pytest.raises(TuningRefused, match="fewer polls"):
        derive(alone / "ledger.jsonl")
    assert main(["searchable", "--ledger", str(alone / "ledger.jsonl")]) == 2
    assert "fewer polls" in capsys.readouterr().out


def test_derive_falls_back_to_twenty_minutes_when_the_assumption_failed(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    log = SearchableLog.beside(ledger)
    log.sample("run-0", "w", 1, MIN_M)
    log.late("run-0", "m-1")
    derived = derive(ledger)
    assert derived["replication_settle"] == {
        "seconds": tuning.FALLBACK_SETTLE_SECONDS,
        "why": "the settle-time assumption failed in tuning",
    }
    assert derived["settle"] is None  # nothing measured or waited
    assert derive(tmp_path / "other" / "ledger.jsonl", final=True)["settle"] is None


# ----- the run's measurement, on one FakeMeko gateway ---------------------------------------------


class Clock:
    """A clock that only moves when the code sleeps (or a test moves it)."""

    def __init__(self, at: datetime = START) -> None:
        self.at = at
        self.slept: list[float] = []

    def __call__(self) -> datetime:
        return self.at

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.at += timedelta(seconds=seconds)


class _NoWait:
    async def acquire(self) -> None:
        return None


def _gateway(tmp_path, fake, run_id, clock, agent="rta-decider") -> MemoryGateway:
    return MemoryGateway(
        fake, FAKE_DATAPACKS, agent_id=agent, run_id=run_id, throttle=_NoWait(),
        ledger=QuotaLedger(tmp_path / "ledger.jsonl", run_id=run_id, clock=clock), clock=clock,
        sleep=clock.sleep,
    )  # fmt: skip


def measured(tmp_path, s=2, *, waits=True, clock=None, fake=None):
    clock = clock or Clock()
    fake = fake or FakeMeko(spends_quota=True)
    log = SearchableLog(tmp_path / "meko-searchable.jsonl")
    plan = SamplePlan(s, MIN_M, s, True, None, {})
    poll = _gateway(tmp_path, fake, "run-1-searchable", clock, agent="rta-searchable")
    run_waits = Waits(log, "run-1", clock=clock, sleep=clock.sleep) if waits else None
    m = Measured("run-1", log, poll, plan, ("signals", "patterns"), run_waits, clock, clock.sleep)
    arm = HeldGateway(_gateway(tmp_path, fake, "run-1", clock), m)
    return m, arm, clock, fake, log


def go(coro):
    return asyncio.run(coro)


def events(log: SearchableLog, kind: str) -> list[dict]:
    return [e for e in lines(log.path) if e["event"] == kind]


def test_the_first_s_new_writes_of_each_datapack_are_measured_in_order(tmp_path):
    m, arm, clock, _, log = measured(tmp_path, s=2)
    for i in range(3):
        go(arm.write_signal(f"s-{i}", f"{TEXT} {i}"))
    go(arm.write_signal("s-0", f"{TEXT} 0"))  # a key written before: no new write
    go(arm.write_pattern("p-0", "confirmed pattern: shared device"))
    done = events(log, "measured")
    assert [(e["key"], e["pack"], e["status"]) for e in done] == [
        ("s-0", "signals", "found"),
        ("s-1", "signals", "found"),
        ("p-0", "patterns", "found"),
    ]
    assert m.record["measured"] == {"signals": 2, "patterns": 1, "turns": 0}
    # The third signals write was not measured: it needs a wait before the next read.
    assert m.waits.last is not None
    before = clock()
    go(arm.recall_behavior("anything", 3))
    waited = events(log, "wait")
    assert len(waited) == 1
    assert waited[0]["seconds"] == pytest.approx(2 * 5)
    assert clock() - before == timedelta(seconds=waited[0]["slept"])


def test_a_repeated_key_is_not_a_new_write_even_with_room_in_the_sample(tmp_path):
    m, arm, _, _, log = measured(tmp_path, s=5)
    first = go(arm.write_signal("s-0", TEXT))
    again = go(arm.write_signal("s-0", TEXT))
    assert again == first
    assert [e["key"] for e in events(log, "measured")] == ["s-0"]
    assert m.record["measured"]["signals"] == 1
    assert m.waits.last is None  # measured and found, and the repeat needs no wait


def test_a_write_meko_did_not_store_needs_a_wait_and_is_not_sampled(tmp_path, monkeypatch):
    m, arm, _, _, log = measured(tmp_path, s=2)

    async def not_stored(*args, **kwargs):
        return None

    monkeypatch.setattr(arm._inner, "write_signal", not_stored)
    go(arm.write_signal("s-0", TEXT))
    assert not events(log, "measured")
    assert m.waits.last is not None
    assert m.record["measured"]["signals"] == 0


def test_turns_are_listed_before_measured_and_late_memories_found(tmp_path):
    fake = FakeMeko(spends_quota=True, verbatim_extraction=True)
    m, arm, clock, _, log = measured(tmp_path, s=2, fake=fake)
    go(arm.log_turn("turn one", "out", seed="t-1"))
    first = events(log, "measured")[-1]
    assert (first["key"], first["status"], first["memories"]) == ("t-1", "found", 1)
    # A memory appears between the turns that no explicit write of this run made: a late memory.
    other = _gateway(tmp_path, fake, "someone-else", clock, agent="rta-other")
    late_id = go(other.write_signal("late", "an extraction that came late"))
    written = go(arm.write_signal("w-1", "an explicit write in between"))  # its own: not late
    go(arm.log_turn("turn two", "out", seed="t-2"))
    late = events(log, "late")
    assert [e["memory"] for e in late] == [late_id]
    assert written not in [e["memory"] for e in late]
    # The second turn is the S-th: the final listing comes 600 s after its measurement ended.
    listings = [e for e in events(log, "poll") if e["tool"] == "memory_get_all" and e["key"] == "final"]
    assert listings
    assert m.record["final_listing"] is True
    # A third turn is not sampled: it needs a wait.
    go(arm.log_turn("turn three", "out", seed="t-3"))
    assert len([e for e in events(log, "measured") if e["kind"] == "turn"]) == 2


def test_the_final_listing_comes_at_the_end_when_the_world_had_fewer_turns(tmp_path):
    m, arm, clock, _, log = measured(tmp_path, s=5)
    go(arm.log_turn("turn one", "out", seed="t-1"))
    ended = clock()
    assert not [e for e in events(log, "poll") if e["key"] == "final"]
    go(m.finish())
    finals = [e for e in events(log, "poll") if e["key"] == "final"]
    assert finals
    assert finals[0]["sent_at"] >= (ended + timedelta(seconds=600)).strftime("%Y-%m-%dT%H:%M:%S")
    go(m.finish())  # only once
    assert len([e for e in events(log, "poll") if e["key"] == "final"]) == len(finals)


def test_a_measurement_stopped_at_the_cutoff_ends_every_poll(tmp_path):
    clock = Clock(datetime(2026, 12, 31, 23, 49, 58, tzinfo=UTC))
    m, arm, _, _, log = measured(tmp_path, s=5, clock=clock)
    go(arm.write_signal("s-0", TEXT))
    assert events(log, "measured")[-1]["status"] == "stopped"
    assert m.active is False
    assert m.record["stopped"] is True
    polled = len(events(log, "poll"))
    go(arm.write_signal("s-1", f"{TEXT} 1"))
    go(arm.log_turn("turn", "out", seed="t-1"))
    go(m.finish())
    assert len(events(log, "poll")) == polled  # no poll after the stop
    assert m.waits.last is not None


def test_a_development_measurement_takes_no_wait(tmp_path):
    _m, arm, clock, _, log = measured(tmp_path, s=0, waits=False)
    go(arm.write_signal("s-0", TEXT))
    before = clock()
    go(arm.recall_behavior("anything", 3))
    assert clock() == before
    assert not events(log, "wait")


def test_model_calls_take_the_wait_too(tmp_path):
    m, arm, clock, _, _log = measured(tmp_path, s=0)
    go(arm.write_signal("s-0", TEXT))  # S 0: unmeasured, it needs a wait

    class Agent:
        async def observe(self, view):
            return view

    agents = {"email": Agent()}
    tuning.hold_agents(m)(agents)
    before = clock()
    assert go(agents["email"].observe("view")) == "view"
    assert clock() - before == timedelta(seconds=FIRST_WAIT)
    assert isinstance(agents["email"], Agent)


# ----- the sample's plan (L5, L6) -----------------------------------------------------------------


def test_m_is_the_largest_development_turn_and_at_least_ten(tmp_path):
    log = SearchableLog(tmp_path / "dev.jsonl")
    with pytest.raises(TuningRefused):
        development_m(log)
    from rta.detect.searchable import Measurement

    log.measured(Measurement("dev-1", "turn", "t-1", "signals", "non_extracting", None, 0))
    assert development_m(log) == (MIN_M, "dev-1")
    log.measured(Measurement("dev-2", "turn", "t-1", "signals", "found", 30.0, 14))
    assert development_m(log) == (14, "dev-2")
    # A measurement that failed after its listing found 18 memories still counts.
    log.listed("dev-3", "t-1", 18)
    assert development_m(log) == (18, "dev-3")


def test_the_plan_fits_s_once_and_checks_it_later(tmp_path):
    tuning_log_ = SearchableLog(tmp_path / "t.jsonl")
    dev = SearchableLog(tmp_path / "d.jsonl")
    from rta.detect.searchable import Measurement

    dev.measured(Measurement("dev-1", "turn", "t-1", "signals", "found", 30.0, 12))
    balance = {"turns": 9000, "memory_search": 40_000, "context_search": 40_000, "memory_add": 9000}
    packs = ("signals", "patterns")
    shape = shape_from_costs(COSTS, packs)
    first = plan_tuning(tuning_log_, dev, packs, COSTS, balance)
    own = {b: 2 * n for b, n in COSTS.items()}
    assert first.s == first.frozen_s == fit_sample_size([shape, shape], 12, balance, own)
    assert (first.m, first.m_from) == (12, "dev-1")
    tuning_log_.sample("run-0", "w", first.s, first.m)
    later = plan_tuning(tuning_log_, dev, packs, COSTS, balance)
    assert later.s == first.s
    assert later.m_from is None
    assert later.fits
    broke = plan_tuning(tuning_log_, dev, packs, COSTS, dict.fromkeys(balance, 0))
    assert broke.s == 0
    assert broke.frozen_s == first.s
    assert broke.fits is False
    development = plan_development(packs, COSTS, balance)
    assert development.s == fit_sample_size([shape], MIN_M, balance, COSTS)
    assert shape == WorldShape({"signals": 300, "patterns": 300}, 300)


def test_the_live_path_no_longer_refuses_a_tuning_world(tmp_path, monkeypatch):
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    monkeypatch.setenv("MEKO_API_KEY", "test-key-never-sent")
    monkeypatch.setenv("RTA_DATAPACK_SIGNALS", "00000000-0000-4000-8000-000000000001")
    monkeypatch.setenv("RTA_DATAPACK_PATTERNS", "00000000-0000-4000-8000-000000000002")
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    base = options(tmp_path, dry_run=False, confirmed=True, portal=dict.fromkeys(COSTS, 0), clock=None)
    live.check_live_allowed(0, "patterns", Settings(), base, None)  # nothing refuses it here
    with pytest.raises(LiveRunRefused, match="real time"):
        live.check_live_allowed(0, "patterns", Settings(), options(tmp_path, dry_run=False, confirmed=True,
                                portal=base.portal), None)  # fmt: skip


def test_the_virtual_clock_skips_its_waits():
    clock = VirtualClock(START)
    before = clock()
    go(clock.sleep(600))
    assert clock() - before >= timedelta(seconds=600)
    assert clock() - before < timedelta(seconds=660)


def test_rta_run_shows_a_guided_dry_run(tmp_path, capsys):
    costs = [arg for bucket, n in COSTS.items() for arg in ("--cost", f"{bucket}={n}")]
    argv = ["run", "--seed", str(DEVELOPMENT), "--memory", "patterns", "--live-dry-run",
            "--out", str(tmp_path), "--measure-searchable", *costs]  # fmt: skip
    assert main(argv) == 0
    shown = capsys.readouterr().out
    assert "time-to-searchable: S " in shown
    assert "rta searchable shows" in shown
