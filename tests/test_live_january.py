"""The live replication of January 2027 rehearsed offline, in the order of docs/live-january.md.

Development worlds 100, 101 and 102 stand in for the reported worlds 3, 4 and 5 (``enter_january``):
the committed freeze record with its frozen costs, allocation, settle time and τ, but with the stand-ins
as its live replication, and rules agents in place of the model. Everything else is the code that
runs in January, called through the real ``rta`` commands: the reservation, ``rta live check``,
``rta budget reconcile`` and the options it prints, and the run through its dry run on FakeMeko, with
the clock moved into January.

It rehearses what could lose a world without anything being wrong with it: a failure in the middle, a
process killed in the middle, the first minutes of 1 January, the end date, another world started
before a waiting repeat, and a model or a Meko that does not answer.

No Meko or model call, no quota, no seed 2-22 (tests/reported_guard.py would stop one).
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import rta
import rta.freeze
from rta.cli import main
from rta.config import Settings
from rta.detect import datapack_check, live, preflight, replication, tuning
from rta.detect.claude_cli import CliReply
from rta.detect.live import RUN_BUCKETS, STUDY_POOL, LiveOptions, LiveRunFailed, run_live_world
from rta.detect.live_log import LiveLog, LiveRunRefused
from rta.detect.model_client import ModelClient
from rta.detect.model_runs import run_world_model
from rta.detect.run import run_id_for, run_world
from rta.freeze import load_record
from rta.memory import FakeMeko, MekoError, MemoryGateway, QuotaLedger, TransportFailed
from rta.memory.errors import LedgerCorrupt
from rta.memory.factory import datapacks_from
from tests.test_model_mode import FakeCli, client

RECORD = Path(rta.__file__).with_name("tuning-freeze.json")
WORLDS = (100, 101, 102)  # development worlds standing in for the reported worlds 3, 4 and 5
START = datetime(2027, 1, 2, 9, 0, tzinfo=UTC)
CLOCK_MODULES = ("rta.commands.budget", "rta.commands.live", "rta.detect.live", "rta.detect.live_log",
                 "rta.detect.tuning", "rta.memory.gateway", "rta.memory.ledger")  # fmt: skip
COSTED = ["--cost", "turns=273", "--cost", "memory_search=273", "--cost", "context_search=273",
          "--cost", "memory_add=275"]  # fmt: skip
PORTAL = [f"--portal={bucket}=0" for bucket in RUN_BUCKETS]  # what the portal has always shown


def enter_january(patch: Callable[[Any, str, Any], None], start: datetime = START) -> None:
    """The stand-ins and the clock, set with ``patch`` (``monkeypatch.setattr``, or ``setattr`` in a
    process of its own)."""
    record = load_record(RECORD)
    assert record is not None
    assert record.live_replication is not None
    worlds = record.live_replication.model_copy(update={"seeds": list(WORLDS)})
    stand_in = record.model_copy(update={"live_replication": worlds})
    budget = importlib.import_module("rta.commands.budget")
    for module in (replication, preflight, budget):
        patch(module, "load_record", lambda: stand_in)
    for module in (replication, budget):
        patch(module, "REPORTED_SEEDS", WORLDS)
    patch(replication, "AGENTS", "rules")
    patch(replication, "refuse_dry_run", lambda seed, dry_run: None)
    patch(live, "pool_for", lambda seed: STUDY_POOL)
    move_clock(patch, start)


def move_clock(patch: Callable[[Any, str, Any], None], start: datetime) -> None:
    origin = time.monotonic()

    class Moved(datetime):
        @classmethod
        def now(cls, tz=None):
            moment = start + timedelta(seconds=time.monotonic() - origin)
            return moment.astimezone(tz) if tz is not None else moment.replace(tzinfo=None)

    for name in CLOCK_MODULES:
        patch(importlib.import_module(name), "datetime", Moved)


@pytest.fixture
def january(monkeypatch, tmp_path) -> Path:
    """The folder of the rehearsal's runs. Its dry run's ledger stands in for the real one."""
    enter_january(monkeypatch.setattr)
    out = tmp_path / "runs"
    monkeypatch.setenv("RTA_LEDGER_FILE", str(ledger_file(out)))
    return out


def ledger_file(out: Path) -> Path:
    return out / "live-dry-run" / "ledger.jsonl"


def log(out: Path) -> LiveLog:
    return LiveLog.beside(ledger_file(out))


def rta_command(capsys, *argv: str) -> tuple[int, str]:
    capsys.readouterr()
    code = main(list(argv))
    return code, capsys.readouterr().out


def reserve(capsys) -> None:
    """The study's reservation ("The study's reservation", docs/live-runs.md), at the frozen costs."""
    months = ["--month", "2027-01", "--worlds", "3", "--repeats", "2"]
    code, out = rta_command(capsys, "live", "reserve", *months, *COSTED)
    assert code == 0, out
    assert "memory_search: 1710 held for pool study in 2027-01" in out


def reconcile(capsys, out: Path, *extra: str) -> list[str]:
    """``rta budget reconcile`` from the freeze record, and the options it prints for the run."""
    code, shown = rta_command(
        capsys, "budget", "reconcile", "--ledger", str(ledger_file(out)), *PORTAL, *extra
    )
    assert code == 0, shown
    assert "The world may start" in shown
    return shown.strip().splitlines()[-1].split()


def start(capsys, out: Path, seed: int, options: list[str]) -> tuple[int, str]:
    return rta_command(capsys, "run", "--seed", str(seed), "--memory", "patterns", "--live-dry-run",
                       "--out", str(out), *options)  # fmt: skip


def saved(out: Path, run_id: str) -> dict[str, Any]:
    return json.loads((out / run_id / "live.json").read_text("utf-8"))


def fail_once(monkeypatch, tool: str, error: BaseException, *, at: int = 1) -> None:
    """FakeMeko answers call number ``at`` of ``tool`` with ``error``, and every other as usual."""
    original, seen = getattr(FakeMeko, f"_{tool}"), {"n": 0}

    def patched(self, args):
        seen["n"] += 1
        if seen["n"] == at:
            raise error
        return original(self, args)

    monkeypatch.setattr(FakeMeko, f"_{tool}", patched)


def fail_first_probe(monkeypatch) -> None:
    """The first memory-count probe finds a memory in the new datapack, so the first run fails."""
    original, seen = FakeMeko._datapack_describe, []

    def patched(self, args):
        seen.append(args)
        return {**original(self, args), **({"memory_count": 1} if len(seen) == 1 else {})}

    monkeypatch.setattr(FakeMeko, "_datapack_describe", patched)


# ----- the three worlds ---------------------------------------------------------------------------


def test_the_three_worlds_run_with_a_failure_and_its_repeat(january, tmp_path, capsys, monkeypatch):
    reserve(capsys)
    # World one. A write's answer is lost in the middle of the run: it fails and is repeated at once.
    options = reconcile(capsys, january)
    assert options[:8] == COSTED
    fail_once(monkeypatch, "memory_add", TransportFailed("memory_add", "connection lost"), at=120)
    code, out = start(capsys, january, WORLDS[0], options)
    assert code == 0, out
    failed, repeat = log(january).runs()
    assert "write in doubt" in failed.reason
    assert (repeat.status, repeat.repeat_of) == ("completed", failed.run_id)
    # The run is the frozen arm's: τ, allocation, pool and settle time come from the freeze record.
    record = saved(january, repeat.run_id)
    assert record["pool"] == STUDY_POOL
    assert record["replication"]["cutoff"] == 89
    assert record["replication"]["settle_seconds"] == 14
    assert record["replication"]["waits"] > 200  # one before the next read or model call after a write
    assert record["replication"]["waited_seconds"] <= 14 * record["replication"]["waits"]
    assert {b: record["allocation"][b] for b in RUN_BUCKETS} == {
        "turns": 342, "memory_search": 342, "context_search": 342, "memory_add": 344,
    }  # fmt: skip
    # Worlds two and three, each after its own reconciliation.
    for done, seed in enumerate(WORLDS[1:], 1):
        options = reconcile(capsys, january, "--worlds-done", str(done), "--repeats-used", "1")
        code, out = start(capsys, january, seed, options)
        assert code == 0, out
    assert [run.status for run in log(january).runs()] == ["failed", "completed", "completed", "completed"]
    # No world runs a second time.
    code, out = start(capsys, january, WORLDS[0], options)
    assert code == 2
    assert "already has a complete live run" in out

    # Afterwards: FakeMeko's run of the first world next to its live run (docs/agreement.md). The
    # settle waits, the failure before it and the live path change no decision.
    asyncio.run(run_world(WORLDS[0], tmp_path / "fake", memory="patterns", agents="rules", cutoff=89))
    fake, lived = tmp_path / "fake" / run_id_for(WORLDS[0], "patterns", "rules"), january / repeat.run_id
    assert (fake / "decisions.jsonl").read_bytes() == (lived / "decisions.jsonl").read_bytes()
    code, out = rta_command(capsys, "agreement", "--fake", str(fake), "--live", str(lived), "--seed",
                            str(WORLDS[0]), "--agents", "rules", "--tau-fake", "89", "--tau-live", "89",
                            "--stand-in", "--out", str(tmp_path / "agreement"))  # fmt: skip
    assert code == 0, out
    (report,) = (tmp_path / "agreement").glob("*.json")
    agreement = json.loads(report.read_text("utf-8"))
    assert agreement["retrieval"]["hit_at_3"] == agreement["decisions"]["agreement"] == 1.0


KILLED = """
import os, sys
from rta.cli import main
from rta.memory import FakeMeko
from tests.test_live_january import enter_january
enter_january(setattr)
original, seen = FakeMeko._memory_add, []
def die(self, args):
    seen.append(1)
    if len(seen) == 60:
        os._exit(9)  # as SIGKILL or a restarted server: no handler runs, nothing is logged
    return original(self, args)
FakeMeko._memory_add = die
sys.exit(main(sys.argv[1:]))
"""


def test_a_killed_run_is_repeated_by_the_same_command(january, capsys):
    reserve(capsys)
    options = reconcile(capsys, january)
    argv = ["run", "--seed", "100", "--memory", "patterns", "--live-dry-run", "--out", str(january), *options]
    root = str(Path(rta.__file__).parents[1])
    env = {**os.environ, "PYTHONPATH": root}
    done = subprocess.run(  # noqa: S603 - this interpreter, this test's own code
        [sys.executable, "-c", KILLED, *argv], env=env, capture_output=True, timeout=300, check=False
    )
    assert done.returncode == 9, done.stderr.decode()
    (dead,) = log(january).runs()
    assert dead.status is None  # it never ended
    code, out = rta_command(capsys, "live", "runs")
    assert "its process died" in out
    # Another world first would take the repeat away: refused, and nothing is lost by asking.
    code, out = start(capsys, january, WORLDS[1], options)
    assert code == 2
    assert f"run {dead.run_id} failed and its repeat comes first" in out
    # No lock was left behind. The same command is the repeat; the dead run ends with the write it
    # had sent and never saw answered.
    code, out = start(capsys, january, WORLDS[0], options)
    assert code == 0, out
    first, second = log(january).runs()
    assert first.reason == "crash: the run started and never ended, with a memory write in doubt"
    assert (second.status, second.repeat_of) == ("completed", dead.run_id)
    assert start(capsys, january, WORLDS[1], options)[0] == 0  # now the next world may run


# ----- the clock ----------------------------------------------------------------------------------


def test_no_world_starts_in_the_first_ten_minutes_of_january(january, capsys, monkeypatch):
    """Until 00:10 the ledger counts a call in December as well. With December's searches used up, a
    run started then would degrade at its first probe, and so would its repeat a moment later."""
    move_clock(monkeypatch.setattr, datetime(2026, 12, 31, 12, 0, tzinfo=UTC))
    december = QuotaLedger(ledger_file(january))
    december.reconcile("memory_search", 2500)  # December's cap is used up
    move_clock(monkeypatch.setattr, datetime(2027, 1, 1, 0, 3, tzinfo=UTC))
    reserve(capsys)
    code, out = rta_command(capsys, "budget", "reconcile", "--ledger", str(ledger_file(january)), *PORTAL)
    assert code == 1
    assert "Refused: a live world of the study starts from 2027-01-01T00:10:00Z on" in out
    code, out = start(capsys, january, WORLDS[0], [*COSTED, *PORTAL])
    assert code == 2
    assert "starts from 2027-01-01 00:10 UTC on" in out
    assert log(january).runs() == []  # nothing is lost
    move_clock(monkeypatch.setattr, datetime(2027, 1, 1, 0, 10, tzinfo=UTC))
    code, out = start(capsys, january, WORLDS[0], reconcile(capsys, january))
    assert code == 0, out


def test_the_window_opens_ten_minutes_into_the_month_and_ends_at_the_end_date(january):
    def refusal(now: datetime) -> str:
        plan = replication.gate(
            100, memory="patterns", agents="rules", cutoff=None,
            costs={"turns": 273, "memory_search": 273, "context_search": 273, "memory_add": 275},
            buckets=RUN_BUCKETS, rerun=None, measure=False, clock=lambda: now, sleep=asyncio.sleep,
            ledger=lambda: held,
        )  # fmt: skip
        assert plan is not None
        return "none"

    held = QuotaLedger(ledger_file(january))
    held.reserve_pool(STUDY_POOL, "2027-01", dict.fromkeys(RUN_BUCKETS, 1720))
    for now, match in (
        (datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC), "named month"),
        (datetime(2027, 1, 1, 0, 0, tzinfo=UTC), "00:10 UTC on"),
        (datetime(2027, 1, 1, 0, 9, 59, tzinfo=UTC), "00:10 UTC on"),
        (datetime(2027, 1, 10, 23, 59, tzinfo=UTC), "past the end date"),
    ):
        with pytest.raises(LiveRunRefused, match=match):
            refusal(now)
    assert refusal(datetime(2027, 1, 1, 0, 10, tzinfo=UTC)) == "none"
    assert refusal(datetime(2027, 1, 10, 23, 58, 59, tzinfo=UTC)) == "none"


def test_a_run_that_reaches_the_end_date_stops_and_is_not_repeated(january, capsys, monkeypatch):
    reserve(capsys)
    options = reconcile(capsys, january)
    move_clock(monkeypatch.setattr, datetime(2027, 1, 10, 23, 30, tzinfo=UTC))  # settle waits alone pass it
    assert start(capsys, january, WORLDS[0], options)[0] == 3
    (run,) = log(january).runs()
    assert run.reason.startswith("the end date 2027-01-10 23:59 UTC passed before the run completed")
    assert not run.repeatable


# ----- another world before a waiting repeat ------------------------------------------------------


def waiting(out: Path, seed: int = 100, *, repeats: int = 0) -> LiveLog:
    """A live-run log whose last run, of world ``seed``, failed and may be repeated."""
    made = log(out)
    for n in range(repeats):
        world = live.world_key(WORLDS[n + 1], "patterns", "rules")
        for part in ("first", "repeat"):
            made.start(f"{world}-{part}", world, made.slot(world))
            made.end(f"{world}-{part}", "failed", reason="x", repeatable=True)
    world = live.world_key(seed, "patterns", "rules")
    made.start("run-1", world, made.slot(world))
    made.end("run-1", "failed", reason="x", repeatable=True)
    return made


def test_any_other_live_run_waits_for_the_repeat(january):
    made, now = waiting(january), START
    for world in (live.world_key(101, "patterns", "rules"), live.world_key(119, "signals", "rules")):
        with pytest.raises(LiveRunRefused, match="its repeat comes first"):
            replication.refuse_before_a_waiting_repeat(made, world, now)
    # Its own world is not held up, and neither is anything once the repeat can no longer run.
    replication.refuse_before_a_waiting_repeat(made, live.world_key(100, "patterns", "rules"), now)
    other = live.world_key(101, "patterns", "rules")
    replication.refuse_before_a_waiting_repeat(made, other, datetime(2027, 1, 10, 23, 59, tzinfo=UTC))
    made.no_repeat("run-1", "the balance is short")
    replication.refuse_before_a_waiting_repeat(made, other, now)


def test_a_repeat_the_study_has_no_allocation_for_holds_nothing_up(january):
    made = waiting(january, repeats=2)
    replication.refuse_before_a_waiting_repeat(made, live.world_key(119, "patterns", "rules"), START)


def test_a_development_world_s_failed_run_holds_nothing_up(tmp_path):
    made = waiting(tmp_path)  # no stand-ins here: world 100 is a development world
    replication.refuse_before_a_waiting_repeat(made, live.world_key(101, "patterns", "rules"), START)


# ----- a model or a Meko that does not answer -----------------------------------------------------

COSTS = dict.fromkeys(RUN_BUCKETS, 300)
BROKEN = {
    "another CLI version": (lambda: FakeCli(version="9.9.9"), "differs from rta/detect/model_pin.json"),
    "no login": (lambda: FakeCli(default=CliReply("login", detail="not logged in")), "could not log in"),
    "an outage": (lambda: FakeCli(default=CliReply("transient", detail="cli_error_529")), "cli_error_529"),
    "a refusal": (lambda: FakeCli(default=CliReply("refusal")), "refusal"),
    "another model": (lambda: FakeCli(default=CliReply("ok", model="another-model")), "wrong_model"),
}


def run_100(tmp_path: Path, runner: Any = None, **kwargs: Any) -> dict[str, Any]:
    options = LiveOptions(costs=COSTS, portal=None, dry_run=True, dry_dir=tmp_path / "dry")
    agents = "rules" if runner is None else "model"
    return asyncio.run(run_live_world(100, tmp_path / "out", options, settings=Settings(), agents=agents,
                                      runner=runner, **kwargs))  # fmt: skip


def runs_of(tmp_path: Path) -> list[Any]:
    return LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()


@pytest.mark.parametrize("fault", BROKEN)
def test_a_model_that_does_not_answer_costs_no_run(tmp_path, fault):
    make, match = BROKEN[fault]
    made, _ = client(make(), strict=True)
    with pytest.raises(LiveRunRefused, match=match) as refused:
        run_100(tmp_path, made)
    assert "cached answers" not in str(refused.value)  # a live run has none
    assert runs_of(tmp_path) == []  # no run, no datapack, no quota: the world still has both its runs
    assert not (tmp_path / "dry" / "ledger.jsonl").exists()


def test_the_model_s_check_is_one_call_that_is_no_part_of_the_run(tmp_path):
    cli = FakeCli([CliReply("transient", detail="timeout")], by_input=True)  # retried as every call is
    made, _ = client(cli, tmp_path, strict=True)
    result = run_100(tmp_path, made)
    asked = [json.loads(prompt)["case_id"] for prompt in cli.calls]
    assert asked[:2] == ["preflight", "preflight"]
    assert "preflight" not in asked[2:]
    assert result["stats"]["model"]["cli_calls"] == len(asked) - 2
    assert result["stats"]["model"]["retries"] == 0


def test_what_the_run_waits_for_the_check_waits_for_too(tmp_path):
    """A usage limit or a login about to run out refuses nothing: the check waits, and the run starts."""
    made, clock = client(FakeCli(by_input=True), strict=True)
    made.cli.login_waits = [60.0]
    made.cli.replies = [CliReply("usage_limit", resets_at=clock.now + 3600)]
    start_of_run = clock.now
    result = run_100(tmp_path, made)
    assert result["status"] == "completed"
    assert len(result["runs"]) == 1
    assert clock.now - start_of_run >= 3660
    assert result["stats"]["model"]["pauses"] == []  # they came before the run


def test_a_failed_run_whose_repeat_would_meet_the_same_fault_keeps_its_repeat(tmp_path):
    """The login fails in the middle of the run. Its repeat, at once, would fail at its first call and
    leave the world with nothing; it does not start, and the next command runs it."""
    cli = FakeCli(by_input=True)
    made, _ = client(cli, strict=True)
    original, seen = cli.call, []

    def call(system, prompt, schema):
        seen.append(prompt)
        return (
            CliReply("login", detail="the CLI is not logged in")
            if len(seen) > 50
            else original(system, prompt, schema)
        )

    cli.call = call
    with pytest.raises(LiveRunFailed, match="its repeat has not started and is still to run") as failed:
        run_100(tmp_path, made)
    assert len(failed.value.runs) == 1
    (first,) = runs_of(tmp_path)
    assert (first.status, first.repeatable) == ("failed", True)
    cli.call = original  # logged in again
    result = run_100(tmp_path, client(cli, strict=True)[0])
    assert (result["status"], result["repeat_of"]) == ("completed", first.run_id)


def test_each_check_restores_the_model_client_first(tmp_path, monkeypatch):
    """Also when the failed run never reached the model, so the check before it was the last to ask."""
    fail_first_probe(monkeypatch)
    cli, seen = FakeCli(by_input=True), []
    restore, call = cli.restore, cli.call
    cli.restore = lambda: (seen.append("restore"), restore())[1]
    cli.call = lambda system, prompt, schema: (
        seen.append("check" if '"preflight"' in prompt else "case"),
        call(system, prompt, schema),
    )[1]
    made, _ = client(cli, strict=True)
    result = run_100(tmp_path, made)
    assert [run["status"] for run in result["runs"]] == ["failed", "completed"]
    assert seen[:6] == ["restore", "check", "restore", "check", "restore", "case"]


@pytest.mark.parametrize("late", [1, 2])  # the check before the run, or the one before its repeat
def test_no_run_starts_after_a_check_that_passed_the_end_date(january, capsys, monkeypatch, late):
    """The check can wait for the model for long, so the time is read again after it."""
    reserve(capsys)
    options = reconcile(capsys, january)
    move_clock(monkeypatch.setattr, datetime(2027, 1, 10, 23, 0, tzinfo=UTC))
    fail_first_probe(monkeypatch)
    clock_for, check, clocks, checks = tuning.clock_for, preflight.check, [], []

    def kept(*args: Any) -> Any:
        clocks.append(clock_for(*args))
        return clocks[-1]

    async def slow(**kwargs: Any) -> None:
        await check(**kwargs)
        checks.append(kwargs["scope"])
        if len(checks) == late:
            _, sleep = clocks[0]  # the run's own clock
            await sleep(3600)

    monkeypatch.setattr(tuning, "clock_for", kept)
    monkeypatch.setattr(preflight, "check", slow)
    code, out = start(capsys, january, WORLDS[0], options)
    assert "the live replication does not run past the end date" in out
    assert len(set(checks)) == late
    if late == 1:
        assert code == 2
        assert log(january).runs() == []
    else:
        assert code == 3
        assert "not repeated:" in out
        assert [run.status for run in log(january).runs()] == ["failed"]


def test_a_meko_that_does_not_answer_costs_no_run(tmp_path, monkeypatch):
    """Without the check, the run's own set-up would meet the fault: its datapacks could not be made,
    and such a run is never repeated ("Runs and reruns")."""
    fail_once(monkeypatch, "conversation_create", MekoError("conversation_create", "details withheld"))
    with pytest.raises(LiveRunRefused, match="Meko does not answer: MekoError"):
        run_100(tmp_path)
    assert runs_of(tmp_path) == []
    assert run_100(tmp_path)["repeat_of"] is None


def test_local_faults_cost_no_run(tmp_path, monkeypatch):
    (tmp_path / "out").write_text("a file where the folder belongs", "utf-8")
    with pytest.raises(LiveRunRefused, match="output folder"):
        run_100(tmp_path)
    (tmp_path / "out").unlink()
    (tmp_path / "dry" / "meko-writes.jsonl").write_text("not json\n", "utf-8")
    with pytest.raises(LiveRunRefused, match="write index cannot be read"):
        run_100(tmp_path)
    (tmp_path / "dry" / "meko-writes.jsonl").unlink()
    made = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl")
    made.start("old", "w", made.slot("w"))
    made.add_datapack("old", str(live.FAKE_DATAPACKS.signals))
    made.end("old", "completed")
    with pytest.raises(LiveRunRefused, match="development datapacks served a run"):
        run_100(tmp_path)
    assert [run.run_id for run in runs_of(tmp_path)] == ["old"]


def test_a_usage_limit_in_the_middle_only_pauses_the_run(tmp_path):
    cli = FakeCli(by_input=True)
    made, clock = client(cli, strict=True)
    original, seen = cli.call, []

    def call(system, prompt, schema):
        seen.append(prompt)
        if len(seen) == 50:
            return CliReply("usage_limit", resets_at=clock.now + 3 * 3600)
        return original(system, prompt, schema)

    cli.call = call
    result = run_100(tmp_path, made)
    assert result["status"] == "completed"
    assert len(result["runs"]) == 1
    (pause,) = result["stats"]["model"]["pauses"]
    assert pause["reason"] == "usage limit"
    assert pause["seconds"] >= 3 * 3600


# ----- rta live check -----------------------------------------------------------------------------


@pytest.fixture
def live_settings(monkeypatch) -> None:
    """Settings a live run would accept, invented. ``rta live check`` opens no connection."""
    for name, value in {
        "RTA_MEKO_MODE": "live", "MEKO_API_KEY": "not-a-key", "MEKO_MCP_URL": "http://127.0.0.1:9/mcp",
        "RTA_DATAPACK_SIGNALS": "00000000-0000-4000-8000-000000000001",
        "RTA_DATAPACK_PATTERNS": "00000000-0000-4000-8000-000000000002",
        "RTA_MEKO_METER_DATAPACK_DESCRIBE": "false", "RTA_MEKO_METER_MEMORY_GET_ALL": "false",
    }.items():  # fmt: skip
        monkeypatch.setenv(name, value)

    def no_gateway(*_: Any, **__: Any) -> Any:
        raise AssertionError("rta live check opens no gateway")

    monkeypatch.setattr(live, "open_gateway", no_gateway)


def states(out: str) -> dict[str, str]:
    return {name: state for state, name in re.findall(r"^(ok|later|note|NO) +([a-z -]+):", out, re.MULTILINE)}


def test_rta_live_check_names_what_would_refuse_a_world(january, live_settings, capsys, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST")  # the live path refuses every test
    move_clock(monkeypatch.setattr, datetime(2026, 12, 22, 9, 0, tzinfo=UTC))
    code, out = rta_command(capsys, "live", "check", "--seed", "100")
    assert code == 1  # weeks before the run: the reservation is missing
    assert "run rta live reserve first" in out
    assert "rta run would refuse world 100; nothing would be spent." in out
    reserve(capsys)
    before = ledger_file(january).read_bytes()
    code, out = rta_command(capsys, "live", "check", "--seed", "100")
    assert code == 0, out
    assert states(out) == {"settings": "ok", "freeze record": "ok", "live-run log": "ok", "files": "ok",
                           "time and balance": "later"}  # fmt: skip
    assert "2027-01-01 00:10 UTC" in out
    move_clock(monkeypatch.setattr, START)
    code, out = rta_command(capsys, "live", "check", "--seed", "100")
    assert code == 0, out
    assert "memory_search 2500 left, 342 needed" in out
    assert ledger_file(january).read_bytes() == before  # it writes nothing
    assert not log(january).path.exists()


def test_rta_live_check_sees_the_log_the_settings_and_the_seed(january, live_settings, capsys, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST")  # the live path refuses every test
    reserve(capsys)
    waiting(january)
    code, out = rta_command(capsys, "live", "check", "--seed", "101")
    assert code == 1
    assert "its repeat comes first" in out
    code, out = rta_command(capsys, "live", "check", "--seed", "100")
    assert code == 0, out
    assert "the one repeat of run-1" in out
    with log(january).running():
        assert "another live run is going" in rta_command(capsys, "live", "check", "--seed", "100")[1]
    monkeypatch.setenv("RTA_MEKO_MODE", "fake")
    monkeypatch.delenv("RTA_MEKO_METER_MEMORY_GET_ALL")
    code, out = rta_command(capsys, "live", "check", "--seed", "119")
    assert code == 1
    found = states(out)
    assert found["settings"] == found["freeze record"] == "NO"
    assert found["metering"] == "note"
    assert "not-a-key" not in out


@pytest.fixture
def connected(live_settings, monkeypatch) -> tuple[FakeMeko, FakeCli]:
    """``--connect`` with a FakeMeko and the tests' CLI in the places of the real ones."""
    meko, cli = FakeMeko(spends_quota=True), FakeCli()

    def gateway(settings: Settings, *, agent_id: str, run_id: str, **_: Any) -> MemoryGateway:
        packs = datapacks_from(settings)
        assert packs is not None
        return MemoryGateway(meko, packs, agent_id=agent_id, run_id=run_id,
                             ledger=QuotaLedger(settings.ledger_file))  # fmt: skip

    monkeypatch.setattr(live, "open_gateway", gateway)
    monkeypatch.setattr(ModelClient, "from_settings", lambda **kwargs: client(cli, **kwargs)[0])
    return meko, cli


def test_rta_live_check_can_ask_the_model_and_meko(january, connected, capsys, monkeypatch, tmp_path):
    monkeypatch.delenv("PYTEST_CURRENT_TEST")  # the live path refuses every test
    move_clock(monkeypatch.setattr, datetime(2026, 12, 22, 9, 0, tzinfo=UTC))
    meko, cli = connected
    command = ("live", "check", "--seed", "100", "--connect", "--out", str(tmp_path / "live"))
    assert rta_command(capsys, *command)[0] == 1  # no reservation: it asks nobody
    assert (cli.calls, meko.calls) == ([], [])
    reserve(capsys)
    before = ledger_file(january).read_bytes()
    code, out = rta_command(capsys, *command)
    assert code == 0, out
    assert states(out)["connection"] == "ok"
    assert len(cli.calls) == 1
    assert [tool for tool, _ in meko.calls] == ["conversation_create"]
    assert ledger_file(january).read_bytes() == before  # no quota
    assert log(january).runs() == []
    cli.default = CliReply("login", detail="not logged in")
    code, out = rta_command(capsys, *command)
    assert code == 1
    assert "NO    connection: the model is not ready: the isolated CLI could not log in" in out
    with log(january).running():  # a live run goes on: its model client is left alone
        restores = cli.restores
        assert rta_command(capsys, *command)[0] == 1
        with pytest.raises(LiveRunRefused, match="another live run is going"):  # its own lock, too
            asyncio.run(live.connect(100, tmp_path / "live", Settings(), client(cli, strict=True)[0]))
        assert cli.restores == restores


def test_rta_live_check_can_try_the_call_that_loses_a_world(january, connected, capsys, monkeypatch):
    """``--try-datapacks`` meets the fault that no check right before a run meets: a run whose
    datapacks cannot be made is lost for good."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST")  # the live path refuses every test
    meko, _ = connected
    command = ("live", "check", "--seed", "100", "--connect", "--out", str(january), "--try-datapacks")
    reserve(capsys)
    before = ledger_file(january).read_bytes()
    code, out = rta_command(capsys, *command)
    assert code == 0, out
    assert states(out)["new datapacks"] == "ok"
    assert "Still to check: the portal (rta budget reconcile)." in out
    assert [name.rsplit("-", 1)[1] for name in meko.datapacks] == ["1", "2"]
    assert all(name.startswith("rta-check-") and name in out for name in meko.datapacks)
    assert ledger_file(january).read_bytes() == before  # no quota
    assert log(january).runs() == []

    fail_once(monkeypatch, "datapack_create", MekoError("datapack_create", "details withheld"), at=2)
    code, out = rta_command(capsys, *command)
    assert code == 1
    assert "NO    new datapacks: 1 of 2 made: MekoError" in out
    assert "Do not start world 100" in out
    assert "may start" not in out
    assert log(january).runs() == []  # the world still has its run

    made = len(meko.datapacks)
    with log(january).running(), pytest.raises(LiveRunRefused, match="another live run is going"):
        asyncio.run(datapack_check.try_datapacks(Settings()))
    assert len(meko.datapacks) == made


def test_new_datapacks_are_tried_only_after_the_other_checks(january, connected, capsys, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST")  # the live path refuses every test
    meko, cli = connected
    assert rta_command(capsys, "live", "check", "--seed", "100", "--try-datapacks")[0] == 2
    command = ("live", "check", "--seed", "100", "--connect", "--out", str(january), "--try-datapacks")
    assert rta_command(capsys, *command)[0] == 1  # no reservation
    reserve(capsys)
    cli.default = CliReply("login", detail="not logged in")
    code, out = rta_command(capsys, *command)
    assert code == 1
    assert "NO    connection: the model is not ready" in out
    assert meko.datapacks == {}


# ----- what the runbook says of a run that went wrong ---------------------------------------------


def test_a_world_whose_datapacks_cannot_be_made_is_lost_and_the_next_may_start(january, capsys, monkeypatch):
    reserve(capsys)
    options = reconcile(capsys, january)
    fail_once(monkeypatch, "datapack_create", MekoError("datapack_create", "details withheld"))
    code, out = start(capsys, january, 100, options)
    assert code == 3
    assert "new datapacks could not be made: MekoError" in out
    code, out = start(capsys, january, 100, options)
    assert code != 0
    assert len(log(january).runs()) == 1  # the world has no other run
    assert start(capsys, january, 101, reconcile(capsys, january, "--worlds-done", "1"))[0] == 0


def test_a_fault_of_the_ledger_degrades_a_run_that_completes(january, capsys, monkeypatch):
    """The page tells the two kinds of degraded gateway apart by the text in ``live.json``."""
    reserve(capsys)
    options = reconcile(capsys, january)
    original, seen = QuotaLedger.reserve, []

    def once(self, *args, **kwargs):
        seen.append(args)
        if len(seen) == 40:
            raise LedgerCorrupt("ledger")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(QuotaLedger, "reserve", once)
    code, out = start(capsys, january, 100, options)
    assert code == 0, out
    (run,) = log(january).runs()
    assert run.status == "completed"
    found = saved(january, run.run_id)["degradations"]
    assert "the quota ledger is unreadable or cannot be written" in json.dumps(found)


def test_the_agreement_reads_a_model_run_of_the_live_path(january, tmp_path, capsys, monkeypatch):
    """The page's last command, ``rta agreement --frozen``, on what a run with model agents writes."""
    monkeypatch.setattr(replication, "AGENTS", "model")
    monkeypatch.setattr(rta.freeze, "load_record", replication.load_record)
    monkeypatch.chdir(tmp_path)
    reserve(capsys)
    options = reconcile(capsys, january)
    model, _ = client(FakeCli(by_input=True), tmp_path / "live-model", strict=True)
    monkeypatch.setattr(ModelClient, "from_settings", lambda **_: model)
    assert start(capsys, january, 100, ["--agents", "model", *options])[0] == 0
    (run,) = log(january).runs()
    folder = january / run.run_id
    record = {**saved(january, run.run_id), "backend": "live"}  # the dry run says it was one
    (folder / "live.json").write_text(json.dumps(record), "utf-8")
    stored, _ = client(FakeCli(by_input=True), tmp_path / "fake-model", strict=True)
    asyncio.run(run_world_model(100, tmp_path / "fake", stored, memory="patterns", cutoff=89))
    fake = tmp_path / "fake" / "seed-100-memory-patterns-model"
    code, out = rta_command(capsys, "agreement", "--frozen", "--seed", "100", "--live", str(folder),
                            "--fake", str(fake))  # fmt: skip
    assert code == 0, out
    assert "hit@3" in out
