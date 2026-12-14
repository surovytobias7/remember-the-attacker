"""A rehearsal of the owner's first live session, end to end, before any real quota is spent.

It drives the real ``rta`` entry points (``rta.cli.main``) in the order of docs/tuning-freeze.md
("In order", steps 4, 6 and 7) and docs/live-tuning.md ("Order of the runs"), and checks at every
step that what one command writes is exactly what the next one accepts:

(a) the live development measurement of M on development world 100 (``--measure-searchable``);
(b) the live tuning runs of arm C on tuning worlds 0 and 1, with ``rta usage`` read before and
    after each world, as the owner reads the ledger next to the portal;
(c) ``rta searchable --final``: S, M, the settle time and every run's polls;
(d) ``rta budget plan`` from readings built from (b) and (c);
(e) a synthetic freeze record assembled from (b)-(d) and validated by ``rta.freeze``; it is never
    installed, and the reported seeds stay refused;
(f) ``rta budget reconcile`` before a live world, whose printed options start a live world;
(g) ``rta agreement --stand-in`` between a FakeMeko run of tuning world 0 and its live tuning run
    of (b).

It runs twice, once for each result of the owner's isolated test of the poll tools (L8): unmetered,
the tuning runs poll and the settle-time assumption holds; metered (the ledger's default), the poll
budget leaves S = 0, nothing is measured and the assumption fails. docs/rehearsal.md lists the same
commands.

**Offline only**: every live run is a dry run (``--live-dry-run``) on FakeMeko, metering into its
own ledger under the test's temporary folder, with a virtual clock that skips its waits; the agents
are the rules agents; no Meko or model call is made, no quota is spent, and no seed 2-22 is
generated or scored (tests/reported_guard.py would stop it). The readings the dry run cannot give
(the Meko portal, the model's time, τ, the model usage) are invented and marked as such.
"""

from __future__ import annotations

import importlib
import json
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.detect.live import PROBE_QUERIES, PROBE_TOP_K
from rta.detect.run import run_id_for
from rta.freeze import BUCKETS, load_record, unlocked_seeds
from rta.world import SeedNotAllowedError, check_seed
from tests.test_freeze import fake_record

# The live runs' --cost before step 1 is measured: the plan's FakeMeko estimate of the larger tuning
# world (docs/tuning-freeze.md, "Measured for this plan"; docs/budget-example.toml).
PLAN_COSTS = {"turns": 272, "memory_search": 275, "context_search": 273, "memory_add": 275}
RUN_BUCKETS = tuple(PLAN_COSTS)
DEVELOPMENT_SEED = 100  # (a): M from a development world
LIVE_WORLD_SEED = 101  # (f), (g): a development world stands in for a live world of the study
START, END = "2027-01-01T00:00:00Z", "2027-01-10T23:59:00Z"  # the named month, decision 3
RECONCILE_AT = "2027-01-03T09:00:00Z"
# Invented readings the dry run cannot give: what the Meko portal showed this month before the live
# world (B11), and the wall-clock parts of a live world (rules agents make no model call).
PORTAL = {"turns": 12, "memory_search": 40, "context_search": 40, "memory_add": 60}
TIMES = {
    "0": {"arm_c_model_seconds": 9000, "arm_c_pause_seconds": 0, "arm_c_meko_seconds": 900,
          "arm_a_model_seconds": 7500, "arm_a_pause_seconds": 0},
    "1": {"arm_c_model_seconds": 10800, "arm_c_pause_seconds": 0, "arm_c_meko_seconds": 1080,
          "arm_a_model_seconds": 9000, "arm_a_pause_seconds": 0},
}  # fmt: skip
POLL_TOOLS = ("datapack_describe", "memory_get_all")
# The session's clock starts here, whatever the real date: the polls are refused from 31 Dec 2026
# 23:50 UTC (the named month, L13), so a session run in January would measure nothing.
SESSION_START = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
# Every module on the session's path that reads the current time (``datetime.now``).
CLOCK_MODULES = ("rta.detect.live", "rta.detect.live_log", "rta.detect.searchable", "rta.detect.tuning",
                 "rta.memory.gateway", "rta.memory.ledger")  # fmt: skip


@pytest.fixture(autouse=True)
def december(monkeypatch):
    """Real time moved to SESSION_START: it still runs, but from 15 Dec 2026, for the dry run's virtual
    clock, the ledger and the logs alike, so they all count in the same month."""
    origin = time.monotonic()

    class Moved(datetime):
        @classmethod
        def now(cls, tz=None):
            moment = SESSION_START + timedelta(seconds=time.monotonic() - origin)
            return moment.astimezone(tz) if tz is not None else moment.replace(tzinfo=None)

    for name in CLOCK_MODULES:
        monkeypatch.setattr(importlib.import_module(name), "datetime", Moved)


@pytest.fixture(params=[False, True], ids=["poll-tools-unmetered", "poll-tools-metered"])
def metered(request, monkeypatch) -> bool:
    """L8, the owner's isolated test, both ways (invented): Meko, so the portal and the ledger,
    meters neither poll tool, or both (the ledger's default). Metered, every listing page counts in
    the worst case, and at these costs S is 0: no live tuning run polls, nothing is measured and the
    settle-time assumption fails. The protocol allows that outcome, so the session must still end in
    a valid freeze record."""
    if not request.param:
        for tool in POLL_TOOLS:
            monkeypatch.setenv(f"RTA_MEKO_METER_{tool.upper()}", "false")
    return request.param


def rta(capsys, *argv: str) -> tuple[int, str]:
    capsys.readouterr()
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def options(flag: str, readings: dict[str, int]) -> list[str]:
    return [arg for bucket, n in readings.items() for arg in (flag, f"{bucket}={n}")]


def written_to(out: str) -> Path:
    found = re.findall(r"^written to (.+)$", out, flags=re.MULTILINE)
    assert len(found) == 1, out
    return Path(found[0])


def usage(capsys) -> dict[str, int]:
    """``rta usage``: this month's counts of the ledger RTA_LEDGER_FILE names."""
    code, out = rta(capsys, "usage")
    assert code == 0, out
    rows = re.findall(r"^(\w+)\s+(\d+)\s+(\d+)\s+(\d+)$", out, flags=re.MULTILINE)
    return {bucket: int(used) for bucket, used, _held, _cap in rows}


def live_run(capsys, out: Path, seed: int, *extra: str) -> dict[str, Any]:
    """One live run of arm C's shape, as a dry run: its live.json, with its directory."""
    argv = ["run", "--seed", str(seed), "--memory", "patterns", "--live-dry-run", "--out", str(out), *extra]
    code, shown = rta(capsys, *argv)
    assert code == 0, shown
    directory = written_to(shown)
    record = json.loads((directory / "live.json").read_text("utf-8"))
    assert record["status"] == "completed"
    assert record["backend"] == "fake-dry-run"
    return {**record, "directory": directory, "shown": shown}


def test_the_first_live_session_runs_end_to_end_on_fakemeko(tmp_path, capsys, monkeypatch, metered):
    polled = not metered
    day = tmp_path / "day"  # one --out for the whole session: its dry run's ledger and logs
    dry = day / "live-dry-run"
    ledger = dry / "ledger.jsonl"
    # The owner's live commands read RTA_LEDGER_FILE; the dry run's ledger stands in for it.
    monkeypatch.setenv("RTA_LEDGER_FILE", str(ledger))

    # (a) M from a development world: the measurement without the waits (L5).
    costs_given = options("--cost", PLAN_COSTS)
    development = live_run(capsys, day, DEVELOPMENT_SEED, "--measure-searchable", *costs_given)
    assert development["searchable"]["log"] == "meko-searchable-development.jsonl"
    assert development["searchable"]["waits"] is False
    assert development["searchable"]["measured"]["turns"] > 0  # a measured turn: M can be derived

    # (b) The live tuning runs of arm C, world 0 then world 1, each read before and after.
    tuning: dict[str, dict[str, Any]] = {}
    for seed in (0, 1):
        before = usage(capsys)
        run = live_run(capsys, day, seed, *costs_given)
        after = usage(capsys)
        run["increase"] = {b: after[b] - before[b] for b in BUCKETS}
        searchable = run["searchable"]
        assert searchable["log"] == "meko-searchable.jsonl"
        assert searchable["waits"] is True
        assert searchable["s"] == (2 if polled else 0)  # S = 2 at these costs (docs/rehearsal.md)
        assert searchable["final_listing"] is polled
        assert "time-to-searchable: S " in run["shown"]
        tuning[str(seed)] = run
    first = tuning["0"]["searchable"]
    # Everything was counted in the session's month: the clock was moved for every module.
    stamps = [json.loads(line)["ts"] for line in ledger.read_text("utf-8").splitlines()]
    assert {stamp[:7] for stamp in stamps} == {"2026-12"}
    assert first["m_from"] == development["run_id"]  # M came from (a)
    assert tuning["1"]["searchable"]["s"] == first["frozen_s"] == first["s"]  # S frozen by world 0

    # (c) What the freeze reads from the logs: the default ledger and the explicit one agree.
    code, out = rta(capsys, "searchable", "--final", "--out", str(tmp_path / "searchable.json"))
    assert code == 0, out
    derived = json.loads((tmp_path / "searchable.json").read_text("utf-8"))
    code, out = rta(capsys, "searchable", "--final", "--ledger", str(ledger))
    assert code == 0, out
    assert json.loads(out) == derived
    assert derived["frozen"] == {"s": first["s"], "m": first["m"], "run": tuning["0"]["run_id"]}
    assert derived["development_m"]["run"] == development["run_id"]
    assert derived["settle"]["assumption_held"] is polled
    assert derived["tuning"]["assumption_failed"] is metered
    if metered:  # nothing measured: the first wait (10 minutes), and 20 minutes for the replication
        assert derived["settle"]["seconds"] == 600
        assert derived["replication_settle"]["seconds"] == 20 * 60
    else:
        assert derived["replication_settle"]["seconds"] == derived["settle"]["seconds"]
    assert set(derived["tuning"]["samples"]) == {tuning["0"]["run_id"], tuning["1"]["run_id"]}
    polls = derived["polls_ledger"]
    for run in tuning.values():
        assert set(polls[run["run_id"]]) <= set(BUCKETS)
        # The ledger's increase over the world is the run's own cost plus its polls, nothing else.
        own = {b: run["increase"][b] - polls[run["run_id"]].get(b, 0) for b in BUCKETS}
        assert own == {b: run["used_in_run"].get(b, 0) for b in BUCKETS}

    # (d) The budget plan from the readings of (b) and (c). FakeMeko's portal would count what the
    # ledger counted; the portal meters the search polls (L8), so they come out of it too.
    def reading(run: dict[str, Any], bucket: str) -> dict[str, int]:
        increase, taken = run["increase"][bucket], polls[run["run_id"]].get(bucket, 0)
        return {"ledger": increase, "portal": increase, "polls_ledger": taken, "polls_portal": taken}

    readings: dict[str, Any] = {
        "start": START,
        "end_date": END,
        "settle": derived["settle"],
        "used_at_freeze": {b: {"ledger": 0, "portal": 0} for b in BUCKETS},
        "tuning": {world: {b: reading(run, b) for b in BUCKETS} for world, run in tuning.items()},
        "time": {
            world: {**TIMES[world], "settle_waits": run["stats"]["case_updates"]}
            for world, run in tuning.items()
        },
    }
    (tmp_path / "readings.json").write_text(json.dumps(readings), encoding="utf-8")
    budget_file = tmp_path / "budget.json"
    code, out = rta(capsys, "budget", "plan", str(tmp_path / "readings.json"), "--out", str(budget_file))
    assert code == 0, out
    budget = json.loads(budget_file.read_text("utf-8"))
    plan = budget["freeze_record"]
    for world, run in tuning.items():
        assert {b: plan["costs"][b][f"world_{world}"] for b in BUCKETS} == {
            b: run["used_in_run"].get(b, 0) for b in BUCKETS
        }
    # Unmetered, three worlds fit; metered, the 20-minute replication waits leave time for one.
    assert plan["live_replication"]["seeds"] == ([3, 4, 5] if polled else [3])
    # The --cost each live world of the study takes is the measured cost (step 1).
    costs = {b: max(plan["costs"][b].values()) for b in RUN_BUCKETS}
    assert budget["commands"]["run_costs"] == " ".join(options("--cost", costs))

    # (e) The freeze record, assembled from (b)-(d) on top of the invented values (τ, model usage,
    # retry, hash exclusions), then validated. It is never installed: nothing is unlocked.
    record = fake_record()
    record.update(plan)
    record["settle"] = {
        **derived["settle"],
        "longest_time_to_searchable_seconds": derived["tuning"]["longest_seconds"],
        "last_tuning_wait_seconds": derived["tuning"]["last_wait_seconds"],
    }
    measured = derived["tuning"]["measured"].values()
    record["poll"] = {
        "S": derived["frozen"]["s"],
        "M": derived["frozen"]["m"],
        "worst_case_per_bucket": first["worst_case"],
        "writes_measured": sum(n for run in measured for pack, n in run.items() if pack != "turns"),
        "turns_measured": sum(run["turns"] for run in measured),
        "portal_meters": dict.fromkeys(POLL_TOOLS, metered),
    }
    probes = tuning["0"]["probes"]
    record["probes"] = [
        {"datapack": probes[tool]["datapack"], "tool": tool, "query": PROBE_QUERIES[probes[tool]["datapack"]],
         "top_k": probes[tool]["top_k"]}
        for tool in ("memory_search", "context_search")
    ]  # fmt: skip
    assert all(p["top_k"] == PROBE_TOP_K for p in record["probes"])
    assert set(record["poll"]["worst_case_per_bucket"]) <= set(BUCKETS)
    record_file = tmp_path / "tuning-freeze.json"
    record_file.write_text(json.dumps(record, indent=2), encoding="utf-8")
    frozen = load_record(record_file)
    assert frozen is not None
    assert frozen.settle.seconds == derived["settle"]["seconds"]
    assert derived["frozen"]["s"] == frozen.poll.S
    assert frozen.live_replication is not None
    assert frozen.live_replication.seeds == plan["live_replication"]["seeds"]
    # Refusal checks only: no record is installed, so every reported seed and the burned one stay
    # refused, before anything of their world is built.
    assert unlocked_seeds() == frozenset()
    for seed in (2, *frozen.live_replication.seeds):
        with pytest.raises(SeedNotAllowedError):
            check_seed(seed)
    # rta run refuses a replication world while no record is installed (docs/live-runs.md, "The
    # live replication"), before anything is made: tests/test_live_replication.py runs it with one.
    code, out = rta(capsys, "run", "--seed", str(frozen.live_replication.seeds[0]), "--live-dry-run",
                    "--out", str(tmp_path / "refused"), *options("--cost", costs))  # fmt: skip
    assert code == 2
    assert "only after the tuning freeze" in out
    assert not (tmp_path / "refused").exists()

    # (f) Before a live world: the reconciliation, whose printed options start the world.
    code, out = rta(capsys, "budget", "reconcile", "--budget", str(budget_file), "--ledger", str(ledger),
                    *options("--portal", PORTAL), "--at", RECONCILE_AT,
                    "--out", str(tmp_path / "reconcile.json"))  # fmt: skip
    assert code == 0, out
    assert "The world may start" in out
    printed = out.strip().splitlines()[-1].split()
    assert printed == [*options("--cost", costs), *options("--portal", PORTAL)]
    tau_live = frozen.tau("C", "live")  # the record's τ(C, live) is the live world's cutoff
    live = live_run(capsys, day, LIVE_WORLD_SEED, "--cutoff", str(tau_live), *printed)
    assert {b: live["allocation"][b] for b in RUN_BUCKETS} == {b: plan["allocation"][b] for b in RUN_BUCKETS}
    assert set(live["reconciliation"]) >= set(RUN_BUCKETS)
    assert "searchable" not in live  # a development world measures only with --measure-searchable

    # (g) FakeMeko's agreement with the live path, the live tuning run of world 0 from (b) (a dry
    # run) standing in for live Meko. A choice: rta run makes a FakeMeko run of a tuning world only,
    # and the FakeMeko twin of a development world such as the live world of (f) comes from rta
    # pilot, which replays all twenty development worlds in two modes, too slow here. Each run is
    # read at the cutoff its summary records.
    code, out = rta(capsys, "run", "--seed", "0", "--memory", "patterns", "--out", str(tmp_path / "fake"))
    assert code == 0, out
    fake_dir = tmp_path / "fake" / run_id_for(0, "patterns", "rules")
    cutoffs = [json.loads((d / "summary.json").read_text("utf-8"))["cutoff"]
               for d in (fake_dir, tuning["0"]["directory"])]  # fmt: skip
    code, out = rta(capsys, "agreement", "--fake", str(fake_dir), "--live", str(tuning["0"]["directory"]),
                    "--seed", "0", "--agents", "rules", "--tau-fake", str(cutoffs[0]), "--tau-live",
                    str(cutoffs[1]), "--stand-in", "--out", str(tmp_path / "agreement"))  # fmt: skip
    assert code == 0, out
    assert "STAND-IN" in out
    (report_file,) = (tmp_path / "agreement").glob("agreement-seed-0-*.json")
    report = json.loads(report_file.read_text("utf-8"))
    assert report["stand_in"] is True
    assert report["live"]["backend"] == "fake-dry-run"
    assert report["retrieval"]["hit_at_3"] == 1.0  # the same rules read the same FakeMeko answers
    assert report["decisions"]["agreement"] == 1.0
