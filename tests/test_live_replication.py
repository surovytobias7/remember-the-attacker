"""Arm C's live replication on the reported worlds (rta.detect.replication, step 6), always through
the dry run on FakeMeko with a synthetic freeze record and an injected clock in January 2027.

**No reported world is ever built here.** The guard of tests/reported_guard.py, which conftest
installs, replaces the generator's builder: a run the gate lets through gets as far as building its
world and stops there with ``ReportedWorldBuilt`` (the live path logs it as a crash, and its one
repeat stops the same way). No model is called: the agents are the model's only in name, with a
bare runner that fails the test if it is ever asked, and the replay never reaches it. No Meko or
quota is used.

**The dry run is refused on every reported seed** (``replication.refuse_dry_run``, the owner's
decision of 14 Dec 2026; its tests are in tests/test_dry_run_ban.py). A real live run is never made
from a test, so this file lifts that one refusal (``lift_the_dry_run_ban``) to run the
replication's checks through the dry-run path on FakeMeko; every other refusal holds, and the guard
still stops each run before its world is built.
"""

from __future__ import annotations

import asyncio
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import rta.freeze
from rta.cli import main
from rta.config import Settings
from rta.detect import replication
from rta.detect.live import STUDY_POOL, LiveOptions, LiveRunFailed, run_live_world
from rta.detect.live_log import LiveRunRefused
from rta.detect.tuning import FALLBACK_SETTLE_SECONDS, VirtualClock, held, hold_agents
from rta.memory import FakeMeko, QuotaLedger, open_gateway
from tests.test_freeze import COSTS, fake_record

RUN_BUCKETS = ("turns", "memory_search", "context_search", "memory_add")
# The record's costs, the larger tuning world per bucket: the --cost of every replication world.
RECORD_COSTS = {b: max(COSTS[b]) for b in RUN_BUCKETS}
ALLOCATION = {b: math.ceil(1.25 * RECORD_COSTS[b]) for b in RUN_BUCKETS}
JANUARY = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)
TAU_C_LIVE = 74  # fake_record's τ(C, live)


def no_model(*_: Any) -> Any:
    raise AssertionError("no model call is made in these tests")


@pytest.fixture(autouse=True)
def lift_the_dry_run_ban(monkeypatch):
    monkeypatch.setattr(replication, "refuse_dry_run", lambda seed, dry_run: None)


@pytest.fixture
def record_path(tmp_path, monkeypatch):
    path = tmp_path / "tuning-freeze.json"
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", path)
    return path


def install(path: Path, record: dict[str, Any] | None = None) -> dict[str, Any]:
    record = fake_record() if record is None else record
    path.write_text(json.dumps(record), "utf-8")
    return record


def reserve(tmp_path: Path, worlds: int = 3, repeats: int = 2) -> None:
    """``rta live reserve`` in the dry run's own ledger, made in January 2027."""
    ledger = QuotaLedger(tmp_path / "dry" / "ledger.jsonl", clock=lambda: JANUARY)
    ledger.reserve_pool(STUDY_POOL, "2027-01", {b: a * (worlds + repeats) for b, a in ALLOCATION.items()})


def options(tmp_path: Path, **changes: Any) -> LiveOptions:
    values: dict[str, Any] = {
        "costs": RECORD_COSTS, "portal": None, "dry_run": True, "dry_dir": tmp_path / "dry",
        "clock": VirtualClock(JANUARY),
    }  # fmt: skip
    return LiveOptions(**{**values, **changes})


def run(tmp_path: Path, seed: int = 3, *, opts: LiveOptions | None = None, **kwargs: Any) -> dict[str, Any]:
    arm = {"memory": "patterns", "agents": "model", "runner": no_model, **kwargs}
    return asyncio.run(
        run_live_world(seed, tmp_path / "out", opts or options(tmp_path), settings=Settings(), **arm)
    )


def log_lines(tmp_path: Path) -> list[dict[str, Any]]:
    path = tmp_path / "dry" / "meko-live-runs.jsonl"
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()] if path.exists() else []


def refused(tmp_path: Path, match: str, seed: int = 3, **kwargs: Any) -> None:
    """Refused before anything is made, logged or spent."""
    with pytest.raises(LiveRunRefused, match=match):
        run(tmp_path, seed, **kwargs)
    assert not (tmp_path / "out").exists()
    assert log_lines(tmp_path) == []


# ----- acceptance -------------------------------------------------------------------------------


def test_a_replication_world_gets_as_far_as_building_its_world(record_path, tmp_path):
    install(record_path)
    reserve(tmp_path)
    with pytest.raises(LiveRunFailed) as failed:
        run(tmp_path)
    # Both the run and its one repeat got past every check, made and probed their datapacks, and
    # stopped where the world would be built: the guard, logged as a crash.
    runs = failed.value.runs
    assert [r["reason"] for r in runs] == ["crash: ReportedWorldBuilt"] * 2
    assert runs[1]["repeat_of"] == runs[0]["run_id"]
    for item in runs:
        saved = json.loads((Path(item["directory"]) / "live.json").read_text("utf-8"))
        assert (saved["seed"], saved["memory"], saved["agents"]) == (3, "patterns", "model")
        assert saved["pool"] == STUDY_POOL
        assert {b: saved["allocation"][b] for b in RUN_BUCKETS} == ALLOCATION
        assert saved["probes"]["memory_count"] == {"signals": 0, "patterns": 0}
        assert saved["replication"]["cutoff"] == TAU_C_LIVE
        assert saved["replication"]["settle_seconds"] == 600
        assert saved["replication"]["worlds"] == [3, 4, 5]
        assert saved["replication"]["waits"] == 0  # the replay never started
    starts = [line for line in log_lines(tmp_path) if line["event"] == "start"]
    assert [line["replication"]["cutoff"] for line in starts] == [TAU_C_LIVE] * 2
    assert all(line["pool"] == STUDY_POOL for line in starts)


def test_the_cutoff_given_must_be_the_records(record_path, tmp_path):
    install(record_path)
    reserve(tmp_path)
    with pytest.raises(LiveRunFailed, match="ReportedWorldBuilt"):
        run(tmp_path, cutoff=TAU_C_LIVE)


def test_the_gate_reads_the_record_and_the_settle_time(record_path, tmp_path):
    record = install(record_path)
    plan = replication.gate(
        4, memory="patterns", agents="model", cutoff=None, costs=RECORD_COSTS, buckets=RUN_BUCKETS,
        rerun=None, measure=False, clock=lambda: JANUARY, sleep=no_model,
        ledger=lambda: (reserve(tmp_path), QuotaLedger(tmp_path / "dry" / "ledger.jsonl"))[1],
    )  # fmt: skip
    assert plan is not None
    assert (plan.seed, plan.cutoff, dict(plan.allocation)) == (4, TAU_C_LIVE, ALLOCATION)
    assert plan.settle_seconds == record["settle"]["seconds"]
    assert plan.end_date == datetime(2027, 1, 10, 23, 59, tzinfo=UTC)
    # Not a reported seed: the gate has nothing to say, the live path's own checks hold.
    for seed in (0, 1, 100, 119):
        assert replication.gate(
            seed, memory="signals", agents="rules", cutoff=1, costs={}, buckets=RUN_BUCKETS, rerun="x",
            measure=True, clock=lambda: JANUARY, sleep=no_model, ledger=no_model,
        ) is None  # fmt: skip


def test_the_settle_time_is_twenty_minutes_when_the_assumption_failed(record_path):
    record = fake_record()
    record["poll"].update(S=0, writes_measured=0, turns_measured=0)
    record["settle"] = {"seconds": 1200, "assumption_held": False, "longest_time_to_searchable_seconds": None,
                        "last_tuning_wait_seconds": 600}  # fmt: skip
    install(record_path, record)
    frozen = rta.freeze.load_record()
    assert frozen is not None
    assert replication.settle_of(frozen)[0] == FALLBACK_SETTLE_SECONDS == 20 * 60
    record["settle"]["seconds"] = 900  # a frozen time below 20 minutes: the replication still waits 20
    install(record_path, record)
    frozen = rta.freeze.load_record()
    assert frozen is not None
    assert replication.settle_of(frozen)[0] == 1200
    assert "failed" in replication.settle_of(frozen)[1]


# ----- refusals ---------------------------------------------------------------------------------


def test_the_burned_seed_is_refused_always(record_path, tmp_path, monkeypatch):
    install(record_path)
    reserve(tmp_path)
    with pytest.raises(LiveRunRefused, match="burned"):
        run(tmp_path, 2)
    # Even if the record's lists could name it, the gate refuses it before reading the record.
    monkeypatch.setattr(replication, "load_record", no_model)
    with pytest.raises(LiveRunRefused, match="burned"):
        replication.gate(2, memory="patterns", agents="model", cutoff=None, costs=RECORD_COSTS,
                         buckets=RUN_BUCKETS, rerun=None, measure=False, clock=lambda: JANUARY,
                         sleep=no_model, ledger=no_model)  # fmt: skip
    assert not (tmp_path / "out").exists()
    assert log_lines(tmp_path) == []


def test_no_record_refuses_every_reported_seed(record_path, tmp_path):
    for seed in (3, 4, 22):
        refused(tmp_path, "only after the tuning freeze", seed)


def test_an_invalid_record_refuses(record_path, tmp_path):
    record = fake_record()
    record["named_month"] = "2027-02"
    install(record_path, record)
    refused(tmp_path, "reported worlds stay refused: the tuning freeze record is not valid")
    record_path.write_text("{not json", "utf-8")
    refused(tmp_path, "not valid")


def test_a_seed_outside_the_replication_is_refused(record_path, tmp_path):
    install(record_path)
    reserve(tmp_path)
    for seed in (6, 22):  # unlocked for the FakeMeko lists, but not a live replication world
        refused(tmp_path, "not a world of the live replication", seed)
    record = fake_record()
    record["live_replication"] = None
    install(record_path, record)
    refused(tmp_path, r"the record names: none")


@pytest.mark.parametrize(
    ("arm", "match"),
    [
        ({"memory": "signals"}, "arm C's"),
        ({"agents": "rules", "runner": None}, "arm C's"),
    ],
)
def test_only_arm_c_runs_the_replication(record_path, tmp_path, arm, match):
    install(record_path)
    reserve(tmp_path)
    refused(tmp_path, match, **arm)


def test_no_measurement_and_no_rerun(record_path, tmp_path):
    install(record_path)
    reserve(tmp_path)
    refused(tmp_path, "no --measure-searchable", opts=options(tmp_path, measure=True))
    refused(tmp_path, "no --live-rerun", opts=options(tmp_path, rerun="changed the prompts"))


def test_a_cutoff_other_than_the_records_is_refused(record_path, tmp_path):
    install(record_path)
    reserve(tmp_path)
    for cutoff in (72, 75, 101):
        refused(tmp_path, f"τ\\(C, live\\) = {TAU_C_LIVE}", cutoff=cutoff)


@pytest.mark.parametrize(
    ("now", "match"),
    [
        (datetime(2026, 12, 14, 12, 0, tzinfo=UTC), "named month 2027-01 only"),
        (datetime(2027, 2, 1, 0, 0, tzinfo=UTC), "named month 2027-01 only"),
        (datetime(2027, 1, 10, 23, 59, tzinfo=UTC), "past the end date"),
        (datetime(2027, 1, 20, 8, 0, tzinfo=UTC), "past the end date"),
    ],
)
def test_the_run_starts_in_the_named_month_before_the_end_date(record_path, tmp_path, now, match):
    install(record_path)
    reserve(tmp_path)
    refused(tmp_path, match, opts=options(tmp_path, clock=VirtualClock(now)))


def test_the_allocation_is_the_records(record_path, tmp_path):
    install(record_path)
    reserve(tmp_path)
    for bucket in RUN_BUCKETS:
        refused(tmp_path, "give its costs", opts=options(tmp_path, costs={**RECORD_COSTS, bucket: 400}))


def test_the_study_pool_must_hold_the_reservation(record_path, tmp_path):
    install(record_path)
    with pytest.raises(LiveRunRefused, match="no reservation for 2027-01"):
        run(tmp_path)
    reserve(tmp_path, worlds=3, repeats=1)  # one repeat allocation short
    with pytest.raises(LiveRunRefused, match="no reservation for 2027-01"):
        run(tmp_path)
    assert not (tmp_path / "out").exists()
    assert log_lines(tmp_path) == []


def test_no_repeat_starts_from_the_end_date_on(record_path, tmp_path):
    """The first run starts just before the end date and stops at the guard; by its repeat the end
    date has passed, so the world is not repeated."""

    class Clock:
        def __init__(self) -> None:
            self.times = [datetime(2027, 1, 10, 23, 30, tzinfo=UTC)]

        def __call__(self) -> datetime:
            now = self.times[-1]
            self.times.append(now + timedelta(hours=1))  # each reading an hour later
            return now

        async def sleep(self, seconds: float) -> None:
            return None

    install(record_path)
    reserve(tmp_path)
    with pytest.raises(LiveRunFailed, match="not repeated: the live replication does not run past the end"):
        run(tmp_path, opts=options(tmp_path, clock=Clock()))
    assert [line["event"] for line in log_lines(tmp_path)].count("start") == 1


def test_reported_runs_have_two_repeats_in_all(record_path, tmp_path):
    """Worlds 3 and 4 each fail and use a repeat (stopped by the guard); world 5's failed run then
    has no repeat left: the pair is missing, logged so that no later command repeats it."""
    install(record_path)
    reserve(tmp_path)
    for seed in (3, 4):
        with pytest.raises(LiveRunFailed) as failed:
            run(tmp_path, seed)
        assert len(failed.value.runs) == 2
    with pytest.raises(LiveRunFailed, match="not repeated: the reported runs had their 2 repeats") as failed:
        run(tmp_path, 5)
    assert len(failed.value.runs) == 1
    lines = log_lines(tmp_path)
    assert [line["run"] for line in lines if line["event"] == "no_repeat"] == [failed.value.runs[0]["run_id"]]
    # A later command cannot start it either.
    with pytest.raises(LiveRunRefused):
        run(tmp_path, 5)
    assert [line["event"] for line in log_lines(tmp_path)].count("start") == 5


def test_rta_run_refuses_a_reported_seed_without_the_freeze(record_path, tmp_path, capsys):
    out = tmp_path / "out"
    costs = [f"--cost={b}={c}" for b, c in RECORD_COSTS.items()]
    base = ["run", "--memory", "patterns", "--out", str(out)]
    assert main([*base, "--seed", "3", "--live-dry-run", "--agents", "rules", *costs]) == 2
    assert "live run refused" in capsys.readouterr().out
    assert main([*base, "--seed", "2", "--live-dry-run", *costs]) == 2
    assert "burned" in capsys.readouterr().out
    assert main([*base, "--seed", "3", "--memory", "off"]) == 2  # FakeMeko, not the live path
    assert "live replication" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([*base, "--seed", "23", "--live-dry-run", *costs])  # neither reported nor development
    assert not out.exists()


# ----- the settle wait --------------------------------------------------------------------------


class StepClock:
    """A clock that moves only when told to, and records the waits it is asked to take."""

    def __init__(self) -> None:
        self.now = JANUARY
        self.slept: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)


def plan_on(clock: StepClock, settle: int) -> replication.Replication:
    return replication.Replication(
        seed=3, cutoff=TAU_C_LIVE, allocation=ALLOCATION, settle_seconds=settle, settle_why="test",
        named_month="2027-01", end_date=datetime(2027, 1, 10, 23, 59, tzinfo=UTC), worlds=(3, 4, 5),
        clock=clock, sleep=clock.sleep,
    )  # fmt: skip


def test_the_settle_wait_comes_before_the_next_read_or_model_call():
    clock, record = StepClock(), {}
    waits = replication.SettleWaits(plan_on(clock, 600), record)

    async def go() -> None:
        await waits.before_call()  # nothing written yet: no wait
        await waits.after_write("signals", "k1", "t", "m1", clock())
        clock.now += timedelta(seconds=100)
        clock.now += timedelta(seconds=50)
        assert await waits.turn(_message, "seed", "signals") == "msg"  # consecutive: no wait between
        clock.now += timedelta(seconds=30)
        await waits.after_write("signals", "k2", "t", None, clock())  # nothing stored: no new wait
        assert await waits.turn(_nothing, "seed", "signals") is None  # nothing stored: no new wait
        await waits.before_call()  # 600 s from the turn, the last stored: 570 s left
        await waits.before_call()  # nothing new since: no wait

    asyncio.run(go())
    assert clock.slept == [570]
    assert record == {"waits": 1, "waited_seconds": 570.0}


async def _nothing() -> None:
    return None


def test_a_run_stops_at_the_end_date():
    """Before a read or model call, and after a wait that crossed it, the end date fails the run,
    not repeatable: its world is incomplete."""
    clock, record = StepClock(), {}
    clock.now = datetime(2027, 1, 10, 23, 50, tzinfo=UTC)
    plan = plan_on(clock, 1200)
    waits = replication.SettleWaits(plan, record)

    async def go() -> None:
        await waits.after_write("signals", "k1", "t", "m1", clock())
        await waits.before_call()  # the 20-minute wait ends after 23:59

    with pytest.raises(LiveRunFailed, match="end date 2027-01-10 23:59 UTC passed") as failed:
        asyncio.run(go())
    assert failed.value.repeatable is False
    assert clock.slept == [1200]
    clock.now = datetime(2027, 1, 10, 23, 58, tzinfo=UTC)
    plan.check_end()  # still before it
    clock.now = datetime(2027, 1, 10, 23, 59, tzinfo=UTC)
    with pytest.raises(LiveRunFailed, match="incomplete"):
        asyncio.run(replication.SettleWaits(plan, {}).before_call())


async def _message() -> str:
    return "msg"


def test_the_settle_wait_holds_the_agents_gateways_and_model_calls():
    """Through the same hooks a guided run uses: an agent's write, then its read, waits."""
    clock, record = StepClock(), {}
    waits = replication.SettleWaits(plan_on(clock, 1200), record)
    gateway = open_gateway(Settings(), agent_id="rta-decider", run_id="settle-test", fake=FakeMeko())

    class Agent:
        async def observe(self, view: Any) -> Any:
            return view

    agents = {"login": Agent()}
    hold_agents(waits)(agents)  # type: ignore[arg-type]

    async def go() -> None:
        wrapped = held({"decider": gateway}, waits)["decider"]  # type: ignore[arg-type]
        await wrapped.write_signal("key-1", "a new device and a payee added")
        clock.now += timedelta(seconds=200)
        await wrapped.recall_behavior("new device", 3)  # waits the rest: 1000 s
        await wrapped.write_signal("key-1", "a new device and a payee added")  # known key: no write
        await agents["login"].observe("view")  # no new write since: no wait
        await wrapped.write_signal("key-2", "a password reset")
        assert await agents["login"].observe("view") == "view"  # waits the full settle time
        await gateway.aclose()

    asyncio.run(go())
    assert clock.slept == [1000, 1200]
    assert record["waits"] == 2
