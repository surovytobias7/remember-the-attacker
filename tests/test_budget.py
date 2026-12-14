"""The live study's budget arithmetic (rta/eval/budget.py, rta budget). Synthetic numbers only: no
Meko call, no model, no reported world is generated (the seeds are only listed)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.eval import budget
from rta.eval.budget import BudgetRefused, parse_readings, plan, reconcile
from rta.freeze import BUCKETS, NAMED_MONTH, Budget, TuningCost, WorldList
from rta.memory.ledger import MONTHLY_CAPS, QuotaLedger
from rta.world import REPORTED_SEEDS

EXAMPLE = Path(__file__).resolve().parents[1] / "docs" / "budget-example.toml"
HOUR = 3600


def readings(search: tuple[int, int] = (100, 120), **changes: Any) -> dict[str, Any]:
    """Readings where every bucket but kb_search costs ``search`` on worlds 0 and 1, nothing is
    used at the freeze, and a live world takes 1 h of arm C and 1 h of arm A (no settle wait)."""
    data: dict[str, Any] = {
        "start": "2027-01-01T00:00:00Z",
        "end_date": "2027-01-10T23:59:00Z",
        "settle": {"seconds": 60, "assumption_held": True},
        "used_at_freeze": {b: {"ledger": 0, "portal": 0} for b in BUCKETS},
        "tuning": {
            seed: {b: {"ledger": 0 if b == "kb_search" else n, "portal": 0} for b in BUCKETS}
            for seed, n in zip(("0", "1"), search, strict=True)
        },
        "time": {
            seed: {"arm_c_model_seconds": HOUR, "settle_waits": 0, "arm_a_model_seconds": HOUR}
            for seed in ("0", "1")
        },
    }
    data.update(changes)
    return data


def test_cost_is_the_larger_count_with_polls_taken_out() -> None:
    data = readings()
    data["tuning"]["0"]["memory_search"] = {
        "ledger": 400,
        "portal": 150,
        "polls_ledger": 300,
        "polls_portal": 0,
    }
    data["tuning"]["1"]["memory_search"] = {
        "ledger": 380,
        "portal": 130,
        "polls_ledger": 300,
        "polls_portal": 20,
    }
    result = plan(parse_readings(data))
    record = result["freeze_record"]
    # World 0: max(400 - 300, 150) = 150; world 1: max(80, 110) = 110; the cost is 150.
    assert record["costs"]["memory_search"] == {"world_0": 150, "world_1": 110}
    assert result["details"]["cost"]["memory_search"] == 150
    assert record["allocation"]["memory_search"] == 188  # ceil(1.25 * 150)
    assert record["costs"]["kb_search"] == {"world_0": 0, "world_1": 0}
    assert record["allocation"]["kb_search"] == 0


def test_allocation_rounds_up_and_budget_holds_reserve_and_two_repeats() -> None:
    data = readings(search=(100, 101))
    data["used_at_freeze"]["memory_search"] = {"ledger": 40, "portal": 70}
    record = plan(parse_readings(data))["freeze_record"]
    assert record["allocation"]["memory_search"] == 127  # ceil(126.25)
    assert record["budget"]["memory_search"] == {
        "cap": MONTHLY_CAPS["memory_search"],
        "used_at_freeze": 70,
        "reserve": 500,
        "available": MONTHLY_CAPS["memory_search"] - 70 - 500 - 2 * 127,
    }


@pytest.mark.parametrize(
    ("search", "n_live"),
    [((50, 50), 20), ((70, 80), 15), ((100, 120), 10), ((140, 150), 8), ((150, 170), 0)],
)
def test_n_live_is_the_largest_choice_that_fits_the_budget(search: tuple[int, int], n_live: int) -> None:
    result = plan(parse_readings(readings(search=search)))
    assert result["freeze_record"]["n_live"] == n_live
    for n, fits in result["details"]["n_live_fits_budget"].items():
        assert fits == (int(n) <= n_live)


def test_n_live_is_lowered_until_the_runs_finish_by_the_end_date() -> None:
    # 20 worlds fit the budget. At 11 h of arm C a world (12 h with arm A) and two repeats of
    # 11 h, 20 worlds need 262 h, more than the 239.98 h window, and 15 need 202 h.
    data = readings(search=(50, 50))
    for seed in ("0", "1"):
        data["time"][seed]["arm_c_model_seconds"] = 11 * HOUR
    result = plan(parse_readings(data))
    assert result["freeze_record"]["n_live"] == 15
    assert result["details"]["n_live_hours"]["20"] == 262.0


def test_the_settle_waits_count_and_the_larger_world_is_taken() -> None:
    data = readings()
    data["time"]["0"] = {"arm_c_model_seconds": HOUR, "settle_waits": 120, "arm_a_model_seconds": HOUR}
    data["time"]["1"] = {
        "arm_c_model_seconds": 2 * HOUR,
        "settle_waits": 60,
        "arm_a_model_seconds": 3 * HOUR,
        "arm_a_pause_seconds": HOUR,
    }
    hours = plan(parse_readings(data))["details"]["world_hours"]
    # World 0: 1 h + 120 min = 3 h; world 1: 2 h + 60 min = 3 h; arm A: max(1, 4) = 4 h.
    assert hours == {"arm_c_frozen_settle": 3.0, "arm_c_replication_settle": 3.0, "arm_a": 4.0}


def test_replication_takes_the_first_reported_seeds_within_budget() -> None:
    result = plan(parse_readings(readings(search=(300, 340))))
    record = result["freeze_record"]
    # Allocation 425; available 2500 - 500 - 850 = 1150: two worlds.
    assert result["details"]["replication_worlds_by_budget"] == 2
    assert record["live_replication"] == {"backend": "live", "seeds": sorted(REPORTED_SEEDS)[:2]}
    assert result["reservation"] == {
        "pool": "study",
        "month": NAMED_MONTH,
        "allocations": {b: 4 * record["allocation"][b] for b in BUCKETS},
    }
    assert record["live_world_hours"] == 2.0
    assert result["details"]["fits_by_end_date"] is True


def test_replication_uses_twenty_minutes_when_the_assumption_failed() -> None:
    data = readings(search=(100, 120))
    data["settle"] = {"seconds": 60, "assumption_held": False}
    for seed in ("0", "1"):
        data["time"][seed]["settle_waits"] = 300  # 100 h at 20 minutes, 5 h at the frozen 60 s
    result = plan(parse_readings(data))
    details = result["details"]
    assert details["world_hours"]["arm_c_frozen_settle"] == 6.0
    assert details["world_hours"]["arm_c_replication_settle"] == 101.0
    # One world: 101 + 1 + one repeat of 101 = 203 h fits the 239.98 h window; two need 406 h.
    assert details["replication_worlds_by_time"] == 1
    assert result["freeze_record"]["live_replication"]["seeds"] == sorted(REPORTED_SEEDS)[:1]
    # N_live uses the frozen settle time: 10 worlds take 10 * 7 + 2 * 6 = 82 h.
    assert result["freeze_record"]["n_live"] == 10


def test_no_world_fits_reserves_nothing() -> None:
    data = readings(search=(900, 900))
    result = plan(parse_readings(data))
    record = result["freeze_record"]
    assert record["budget"]["memory_search"]["available"] < 0
    assert record["n_live"] == 0
    assert record["live_replication"] is None
    assert record["live_world_hours"] is None
    assert set(result["reservation"]["allocations"].values()) == {0}


def test_the_record_fields_are_what_the_freeze_record_takes() -> None:
    record = plan(parse_readings(readings(search=(300, 340))))["freeze_record"]
    assert set(record["costs"]) == set(record["allocation"]) == set(record["budget"]) == set(BUCKETS)
    for b in BUCKETS:
        TuningCost.model_validate(record["costs"][b])
        Budget.model_validate(record["budget"][b])
    WorldList.model_validate(record["live_replication"])
    assert record["named_month"] == NAMED_MONTH
    assert record["end_date"] == "2027-01-10T23:59:00Z"


def _broken(change) -> dict[str, Any]:
    data = copy.deepcopy(readings())
    change(data)
    return data


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["tuning"]["0"]["turns"].update(polls_ledger=500), "polls_ledger is larger"),
        (lambda d: d["tuning"]["1"]["turns"].update(polls_portal=1, portal=0), "polls_portal is larger"),
        (lambda d: d["tuning"]["0"].pop("memory_add"), "tuning.0 needs exactly the buckets"),
        (lambda d: d["tuning"].update({"2": d["tuning"]["0"]}), "tuning needs exactly the tuning worlds"),
        (lambda d: d["time"].pop("1"), "time needs exactly the tuning worlds"),
        (lambda d: d["used_at_freeze"].pop("turns"), "used_at_freeze needs exactly"),
        (lambda d: d.update(caps={"kb_upload": 50}), "caps names buckets"),
        (lambda d: d["tuning"]["0"]["turns"].update(ledger=True), "valid integer"),
        (lambda d: d["tuning"]["0"]["turns"].update(ledger=1.5), "valid integer"),
        (lambda d: d["tuning"]["0"]["turns"].update(ledger=-1), "greater than or equal to 0"),
        (lambda d: d["tuning"]["0"]["turns"].update(extra=1), "Extra inputs"),
        (lambda d: d.update(end_date="2027-02-01T00:00:00Z"), "the end date must lie in the named month"),
        (lambda d: d.update(start="2026-12-31T00:00:00Z"), "start must lie in the named month"),
        (lambda d: d.update(start="2027-01-11T00:00:00Z"), "before the end date"),
        (lambda d: d.update(start="2027-01-01T00:00:00"), "start is a UTC time"),
        (lambda d: d.update(end_date="2027-01-10T23:59:00+01:00"), "end_date is a UTC time"),
        (lambda d: d.update(model_usage={"0": {}, "1": {}}), "needs exactly arms A and C"),
        (lambda d: d.pop("settle"), "settle"),
        (lambda d: d.update(caps={"memory_search": 10_000}), "caps above the ledger's MONTHLY_CAPS"),
        (lambda d: d["time"]["0"].update(arm_c_model_seconds=0), "greater than 0"),
        (lambda d: d["time"]["1"].update(arm_a_model_seconds=0), "greater than 0"),
        (lambda d: d["time"]["1"].update(arm_c_pause_seconds=float("inf")), "finite number"),
    ],
)
def test_impossible_readings_are_refused(change, message: str) -> None:
    with pytest.raises(BudgetRefused, match=message):
        parse_readings(_broken(change))


def test_model_usage_totals_the_planned_live_runs() -> None:
    use = {"calls": 10, "input_tokens": 100, "output_tokens": 5}
    data = readings(search=(300, 340))
    data["model_usage"] = {
        "0": {"A": use, "C": use},
        "1": {"A": {**use, "calls": 20}, "C": {**use, "calls": 30, "usage_limit_pauses": 1}},
    }
    usage = plan(parse_readings(data))["details"]["model_usage"]
    assert usage["per_world"]["C"] == {
        "calls": 30,
        "input_tokens": 100,
        "output_tokens": 5,
        "usage_limit_pauses": 1,
    }
    # Two worlds: arm A twice, arm C twice and two repeats.
    assert usage["planned_live_runs"]["calls"] == 2 * 20 + 4 * 30


JAN = datetime(2027, 1, 3, 9, tzinfo=UTC)
END = datetime(2027, 1, 10, 23, 59, tzinfo=UTC)
ALLOC = {"turns": 100, "memory_search": 100, "context_search": 100, "memory_add": 100}
CAPS = {"turns": 9000, "memory_search": 2500, "context_search": 2500, "memory_add": 30000}


def test_reconcile_agrees_and_starts() -> None:
    counts = dict.fromkeys(ALLOC, 40)
    result = reconcile(
        ledger=counts, portal=counts, alloc=ALLOC, caps=CAPS, end_date=END, at=JAN, still_needed=3
    )
    assert result["agree"]
    assert result["start"]
    assert result["buckets"]["memory_search"] == {
        "ledger": 40,
        "portal": 40,
        "difference": 0,
        "reconciled": 40,
        "cap": 2500,
        "balance": 2460,
        "allocation": 100,
    }


def test_reconcile_takes_the_larger_and_refuses_a_short_balance() -> None:
    ledger = dict.fromkeys(ALLOC, 40)
    portal = {**ledger, "memory_search": 2450, "turns": 10}
    result = reconcile(ledger=ledger, portal=portal, alloc=ALLOC, caps=CAPS, end_date=END, at=JAN)
    assert not result["agree"]
    assert not result["start"]
    assert result["buckets"]["memory_search"]["reconciled"] == 2450
    assert result["buckets"]["turns"]["reconciled"] == 40  # the ledger is ahead: it keeps its count
    assert result["refusals"] == [
        "memory_search: the balance 50 after reconciling is below the allocation 100"
    ]


def test_reconcile_warns_when_the_reservation_is_eaten_into() -> None:
    ledger = dict.fromkeys(ALLOC, 0)
    portal = {**ledger, "context_search": 2300}
    result = reconcile(
        ledger=ledger, portal=portal, alloc=ALLOC, caps=CAPS, end_date=END, at=JAN, still_needed=3
    )
    assert result["start"]
    assert result["warnings"] == [
        "context_search: the balance 200 holds fewer than the 3 allocations the study may still need"
    ]


@pytest.mark.parametrize("at", [datetime(2026, 12, 31, 23, tzinfo=UTC), datetime(2027, 1, 11, tzinfo=UTC)])
def test_reconcile_refuses_outside_the_month_or_after_the_end_date(at: datetime) -> None:
    counts = dict.fromkeys(ALLOC, 0)
    result = reconcile(ledger=counts, portal=counts, alloc=ALLOC, caps=CAPS, end_date=END, at=at)
    assert not result["start"]
    assert "by the end date" in result["refusals"][0]


@pytest.mark.parametrize(
    ("ledger", "portal", "message"),
    [
        ({"turns": 0}, dict.fromkeys(ALLOC, 0), "ledger has no reading for memory_search"),
        (dict.fromkeys(ALLOC, 0), {**dict.fromkeys(ALLOC, 0), "turns": -1}, "portal of turns must be"),
        (dict.fromkeys(ALLOC, 0), {**dict.fromkeys(ALLOC, 0), "turns": True}, "portal of turns must be"),
    ],
)
def test_reconcile_refuses_bad_readings(ledger, portal, message: str) -> None:
    with pytest.raises(BudgetRefused, match=message):
        reconcile(ledger=ledger, portal=portal, alloc=ALLOC, caps=CAPS, end_date=END, at=JAN)


def test_the_worked_example_plans_three_replication_worlds(tmp_path: Path, capsys) -> None:
    out = tmp_path / "budget.json"
    assert main(["budget", "plan", str(EXAMPLE), "--out", str(out)]) == 0
    result = json.loads(out.read_text("utf-8"))
    record = result["freeze_record"]
    assert result["details"]["cost"] == {
        "context_search": 273,
        "kb_search": 0,
        "memory_add": 275,
        "memory_search": 275,
        "turns": 272,
    }
    assert record["allocation"]["memory_search"] == 344
    assert record["allocation"]["context_search"] == 342
    assert record["budget"]["memory_search"]["available"] == 1312
    assert record["n_live"] == 0
    assert record["live_replication"]["seeds"] == sorted(REPORTED_SEEDS)[:3]
    reserve = result["commands"]["reserve"]
    assert reserve.startswith("rta live reserve --month 2027-01 --worlds 3 --repeats 2 ")
    assert "--cost memory_search=275" in result["commands"]["run_costs"]
    assert "Live replication: 3 world(s)" in capsys.readouterr().out


def test_plan_reads_json_and_refuses_bad_files(tmp_path: Path, capsys) -> None:
    good = tmp_path / "r.json"
    good.write_text(json.dumps(readings()), encoding="utf-8")
    assert main(["budget", "plan", str(good), "--out", str(tmp_path / "o.json")]) == 0
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_broken(lambda d: d["time"].pop("0"))), encoding="utf-8")
    assert main(["budget", "plan", str(bad), "--out", str(tmp_path / "x.json")]) == 2
    assert "time needs exactly the tuning worlds" in capsys.readouterr().err
    assert not (tmp_path / "x.json").exists()
    (tmp_path / "list.json").write_text("[]", encoding="utf-8")
    assert main(["budget", "plan", str(tmp_path / "list.json"), "--out", str(tmp_path / "y.json")]) == 2
    assert main(["budget", "plan", str(tmp_path / "missing.json"), "--out", str(tmp_path / "z.json")]) == 2


def _planned(tmp_path: Path) -> Path:
    out = tmp_path / "budget.json"
    assert main(["budget", "plan", str(EXAMPLE), "--out", str(out)]) == 0
    return out


def _pairs(flag: str, counts: dict[str, int]) -> list[str]:
    return [part for b, n in counts.items() for part in (flag, f"{b}={n}")]


def test_reconcile_command_reads_a_ledger_file(tmp_path: Path, capsys) -> None:
    plan_file = _planned(tmp_path)
    ledger_path = tmp_path / "ledger.jsonl"
    ledger = QuotaLedger(ledger_path, clock=lambda: JAN)
    for _ in range(5):
        ledger.reserve("memory_search")
    portal = {"turns": 0, "memory_search": 7, "context_search": 0, "memory_add": 0}
    out = tmp_path / "reconcile.json"
    argv = [
        "budget",
        "reconcile",
        "--budget",
        str(plan_file),
        "--ledger",
        str(ledger_path),
        "--at",
        "2027-01-03T09:00:00Z",
        "--out",
        str(out),
        *_pairs("--portal", portal),
    ]
    capsys.readouterr()
    assert main(argv) == 0
    result = json.loads(out.read_text("utf-8"))
    assert result["buckets"]["memory_search"]["ledger"] == 5
    assert result["buckets"]["memory_search"]["reconciled"] == 7
    text = capsys.readouterr().out
    assert "--cost memory_search=275" in text
    assert "--portal memory_search=7" in text
    # The command only reads: the ledger still counts its own five attempts.
    assert QuotaLedger(ledger_path, clock=lambda: JAN).used("memory_search") == 5


def test_reconcile_command_refuses(tmp_path: Path, capsys) -> None:
    plan_file = _planned(tmp_path)
    zero = dict.fromkeys(ALLOC, 0)
    base = ["budget", "reconcile", "--budget", str(plan_file), *_pairs("--ledger-count", zero)]
    short = {**zero, "memory_search": 2400}
    assert main([*base, *_pairs("--portal", short), "--at", "2027-01-03T09:00:00Z"]) == 1
    assert "Do not start the world." in capsys.readouterr().out
    assert main([*base, *_pairs("--portal", {"turns": 0}), "--at", "2027-01-03T09:00:00Z"]) == 2
    assert "portal has no reading" in capsys.readouterr().err
    assert main([*base, "--portal", "kb_upload=1", "--at", "2027-01-03T09:00:00Z"]) == 2
    assert main([*base, *_pairs("--portal", zero), "--at", "2027-01-03T09:00:00"]) == 2
    assert main([*base, *_pairs("--portal", zero), "--at", "2027-01-03T09:00:00Z", "--worlds-done", "3"]) == 2
    other = tmp_path / "other.json"
    other.write_text("{}", encoding="utf-8")
    assert (
        main(
            [
                "budget",
                "reconcile",
                "--budget",
                str(other),
                *_pairs("--ledger-count", zero),
                *_pairs("--portal", zero),
            ]
        )
        == 2
    )
    assert "not a result of `rta budget plan`" in capsys.readouterr().err


def test_constants_come_from_the_code() -> None:
    from rta.detect import live

    assert budget.RUN_BUCKETS is live.RUN_BUCKETS
    assert budget.STUDY_POOL == live.STUDY_POOL
    assert budget.REPORTED_SEEDS is REPORTED_SEEDS


def test_a_lower_cap_is_taken() -> None:
    data = readings(caps={"memory_search": 1500})
    record = plan(parse_readings(data))["freeze_record"]
    assert record["budget"]["memory_search"]["cap"] == 1500


def test_every_date_problem_is_named() -> None:
    data = readings(start="2026-12-31T00:00:00Z", end_date="2027-02-01T00:00:00Z")
    with pytest.raises(BudgetRefused, match=r"start must lie.*; the end date must lie"):
        parse_readings(data)


def test_a_world_estimate_that_rounds_to_zero_is_refused() -> None:
    data = readings()
    for seed in ("0", "1"):
        data["time"][seed].update(arm_c_model_seconds=1, arm_a_model_seconds=1)
    with pytest.raises(BudgetRefused, match="rounds to 0 hours"):
        plan(parse_readings(data))


def test_reconcile_refuses_a_bucket_meko_reported_used_up(tmp_path: Path, capsys) -> None:
    plan_file = _planned(tmp_path)
    ledger_path = tmp_path / "ledger.jsonl"
    ledger = QuotaLedger(ledger_path, clock=lambda: JAN)
    ledger.reserve("context_search")
    ledger.mark_exhausted("context_search")
    zero = dict.fromkeys(ALLOC, 0)
    argv = [
        "budget",
        "reconcile",
        "--budget",
        str(plan_file),
        "--ledger",
        str(ledger_path),
        "--at",
        "2027-01-03T09:00:00Z",
        *_pairs("--portal", {**zero, "context_search": 1}),
    ]
    capsys.readouterr()
    assert main(argv) == 1
    assert "context_search: Meko has reported this bucket used up this month" in capsys.readouterr().out
    result = reconcile(
        ledger=zero, portal=zero, alloc=ALLOC, caps=CAPS, end_date=END, at=JAN, exhausted=frozenset({"turns"})
    )
    assert result["refusals"] == ["turns: Meko has reported this bucket used up this month"]


def test_an_unwritable_out_is_refused(tmp_path: Path, capsys) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("", encoding="utf-8")
    assert main(["budget", "plan", str(EXAMPLE), "--out", str(blocker / "budget.json")]) == 2
    assert "cannot write --out" in capsys.readouterr().err
