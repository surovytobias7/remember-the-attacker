"""The quota ledger's per-run allocations, pool reservations and poll-tool metering (no network)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from rta.config import MekoMode, Settings
from rta.memory import BudgetExceeded, Datapacks, FakeMeko, MemoryGateway, QuotaLedger, open_gateway
from rta.memory.errors import LedgerCorrupt
from rta.memory.ledger import MONTHLY_CAPS, POLL_BUCKETS, TOOL_BUCKETS, allocation_for
from rta.memory.metering import MeteringSettings
from rta.memory.throttle import TokenBucket

DECEMBER = datetime(2026, 12, 14, 12, tzinfo=UTC)
JANUARY = datetime(2027, 1, 5, 12, tzinfo=UTC)
PACKS = Datapacks(UUID("37849a1a-0000-4000-8000-000000000001"), UUID("6ee5ba35-0000-4000-8000-000000000002"))


def ledger(path: Path, at: datetime = JANUARY, **kwargs: Any) -> QuotaLedger:
    return QuotaLedger(path, clock=lambda: at, **kwargs)


# ----- allocations (B3) --------------------------------------------------------------------------


def test_allocation_is_the_ceiling_of_one_and_a_quarter_times_the_cost() -> None:
    assert allocation_for({"memory_search": 273, "context_search": 272, "turns": 0}) == {
        "memory_search": 342,
        "context_search": 340,
        "turns": 0,
        "kb_search": 0,  # a bucket without a cost gets a cap of 0, not none
        "kb_upload": 0,
        "memory_add": 0,
    }
    assert allocation_for({"memory_add": 4})["memory_add"] == 5  # exact: 5.0, no rounding up
    with pytest.raises(ValueError, match="bucket"):
        allocation_for({"memory_searches": 1})
    with pytest.raises(ValueError, match="whole number"):
        allocation_for({"turns": -1})
    with pytest.raises(ValueError, match="whole number"):
        allocation_for({"turns": 1.5})  # type: ignore[dict-item]


def test_run_caps_are_checked_when_the_ledger_is_made(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not metered"):
        QuotaLedger(tmp_path / "l.jsonl", run_caps={"memory_searches": 3}, run_id="r")
    with pytest.raises(ValueError, match="whole number"):
        QuotaLedger(tmp_path / "l.jsonl", run_caps={"turns": True}, run_id="r")
    with pytest.raises(ValueError, match="run id"):
        QuotaLedger(tmp_path / "l.jsonl", run_caps={"turns": 3})


def test_a_run_allocation_set_from_code_stops_that_run_only(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    caps = allocation_for({"memory_search": 1})  # 2 calls, and 0 in every other bucket
    first = ledger(path, run_caps=caps, run_id="seed-2-run-a")
    first.reserve("memory_search")
    first.reserve("memory_search")
    with pytest.raises(BudgetExceeded) as refused:
        first.reserve("memory_search")
    assert refused.value.scope == "run"
    ledger(path, run_caps=caps, run_id="seed-3-run-a").reserve("memory_search")  # its own allocation
    assert first.used("memory_search") == 3


def test_factory_passes_run_caps_pool_and_metering_to_the_ledger(tmp_path: Path) -> None:
    live = Settings.model_validate(
        {
            "RTA_MEKO_MODE": MekoMode.LIVE,
            "MEKO_API_KEY": "mko_tkn_test-not-a-real-key",
            "RTA_DATAPACK_SIGNALS": PACKS.signals,
            "RTA_DATAPACK_PATTERNS": PACKS.patterns,
            "RTA_LEDGER_FILE": tmp_path / "ledger.jsonl",
        }
    )
    gw = open_gateway(
        live,
        agent_id="arm-c",
        run_id="seed-2",
        run_caps={"memory_search": 342},
        pool="study",
        metering=MeteringSettings.model_validate({"RTA_MEKO_METER_MEMORY_GET_ALL": "false"}),
    )
    assert gw.ledger is not None
    assert dict(gw.ledger.run_caps) == {"memory_search": 342}
    assert gw.ledger.pool == "study"
    assert gw.ledger.unmetered == {"memory_get_all"}
    default = open_gateway(live, agent_id="arm-c", run_id="seed-3")
    assert default.ledger is not None
    assert default.ledger.unmetered == frozenset()  # metered unless the settings say otherwise
    assert default.ledger.pool is None
    assert not default.ledger.run_caps


# ----- poll tools (L9) ---------------------------------------------------------------------------


def test_poll_tools_are_metered_as_memory_searches_by_default(tmp_path: Path) -> None:
    assert dict(POLL_BUCKETS) == {"datapack_describe": "memory_search", "memory_get_all": "memory_search"}
    assert all(TOOL_BUCKETS[tool] == bucket for tool, bucket in POLL_BUCKETS.items())
    counted = ledger(tmp_path / "l.jsonl")
    assert counted.reserve("datapack_describe") is not None
    assert counted.reserve("memory_get_all") is not None
    assert counted.used("memory_search") == 2


def test_a_poll_tool_can_be_left_unmetered(tmp_path: Path) -> None:
    free = ledger(
        tmp_path / "l.jsonl", monthly_caps={"memory_search": 0}, unmetered=frozenset({"memory_get_all"})
    )
    assert free.reserve("memory_get_all") is None  # neither refused nor counted
    free.check("memory_get_all")
    with pytest.raises(BudgetExceeded):
        free.reserve("datapack_describe")
    assert free.used("memory_search") == 0
    with pytest.raises(ValueError, match="poll tools"):
        QuotaLedger(tmp_path / "l.jsonl", unmetered=frozenset({"memory_search"}))


def test_metering_settings_read_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    assert MeteringSettings().unmetered() == frozenset()
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    assert MeteringSettings().unmetered() == {"datapack_describe"}


# ----- pool reservations (B6) --------------------------------------------------------------------


def test_a_reservation_holds_calls_back_from_other_traffic(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    caps = {"memory_search": 10}
    study = ledger(path, monthly_caps=caps, pool="study")
    study.reserve_pool("study", "2027-01", {"memory_search": 6})
    development = ledger(path, monthly_caps=caps)
    for _ in range(4):
        development.reserve("memory_search")
    with pytest.raises(BudgetExceeded) as refused:
        development.reserve("memory_search")
    assert refused.value.scope == "reserved"
    assert refused.value.cap == 4  # what other traffic may use
    with pytest.raises(BudgetExceeded):
        development.check("memory_search")
    assert development.held("memory_search") == 6
    assert study.held("memory_search") == 0  # its own reservation does not hold it back
    for _ in range(6):
        study.reserve("memory_search")
    with pytest.raises(BudgetExceeded) as capped:
        study.reserve("memory_search")
    assert capped.value.scope == "monthly"
    assert development.held("memory_search") == 0
    assert study.used("memory_search") == 10


def test_pool_spending_frees_the_reservation_for_others_only_once_spent(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    caps = {"turns": 10}
    ledger(path, monthly_caps=caps).reserve_pool("study", "2027-01", {"turns": 5})
    study = ledger(path, monthly_caps=caps, pool="study")
    for _ in range(7):  # beyond its reservation it spends the unreserved balance like anyone
        study.reserve("conversation_add_message")
    other = ledger(path, monthly_caps=caps, pool="smoke")
    for _ in range(3):
        other.reserve("conversation_add_message")
    with pytest.raises(BudgetExceeded):
        other.reserve("conversation_add_message")


def test_a_reservation_lasts_until_its_month_ends(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    caps = {"memory_search": 10}
    ledger(path, DECEMBER, monthly_caps=caps).reserve_pool("study", "2027-01", {"memory_search": 10})
    december = ledger(path, DECEMBER, monthly_caps=caps)
    december.reserve("memory_search")  # the reservation is January's
    assert december.held("memory_search") == 0
    assert december.held("memory_search", "2027-01") == 10
    with pytest.raises(BudgetExceeded):
        ledger(path, JANUARY, monthly_caps=caps).reserve("memory_search")
    ledger(path, datetime(2027, 2, 1, 1, tzinfo=UTC), monthly_caps=caps).reserve("memory_search")


def test_a_reservation_near_the_month_end_holds_in_both_months(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    caps = {"memory_search": 3}
    ledger(path, monthly_caps=caps).reserve_pool("study", "2027-01", {"memory_search": 3})
    late = ledger(path, datetime(2026, 12, 31, 23, 55, tzinfo=UTC), monthly_caps=caps)
    with pytest.raises(BudgetExceeded) as refused:
        late.reserve("memory_search")  # it would count in January too
    assert refused.value.scope == "reserved"
    study = ledger(path, datetime(2026, 12, 31, 23, 55, tzinfo=UTC), monthly_caps=caps, pool="study")
    study.reserve("memory_search")  # counts in both months, and against January's reservation
    assert study.held("memory_search", "2027-01") == 0
    assert ledger(path, monthly_caps=caps).held("memory_search") == 2


def test_a_reservation_replaces_the_last_and_zero_releases_it(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    first = ledger(path)
    first.reserve_pool("study", "2027-01", {"memory_search": 300, "context_search": 300})
    first.reserve_pool("study", "2027-01", {"memory_search": 100})
    assert first.reserved("study", "memory_search") == 100
    assert first.reserved("study", "context_search") == 300  # not named, so kept
    other = ledger(path)  # a ledger that reads the file fresh agrees
    assert other.held("memory_search") == 100
    other.reserve_pool("study", "2027-01", {"memory_search": 0})
    assert first.held("memory_search") == 0
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert records[-1] == {
        "ts": "2027-01-05T12:00:00Z",
        "bucket": "memory_search",
        "pool": "study",
        "month": "2027-01",
        "reserve": 0,
    }
    assert first.used("memory_search") == 0  # a reservation is not an attempt


def test_a_reservation_cannot_promise_what_is_spent_or_promised(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    caps = {"memory_search": 10, "turns": 10}
    spender = ledger(path, monthly_caps=caps)
    for _ in range(4):
        spender.reserve("memory_search")
    spender.reserve_pool("smoke", "2027-01", {"memory_search": 2})
    with pytest.raises(BudgetExceeded) as refused:
        spender.reserve_pool("study", "2027-01", {"turns": 1, "memory_search": 5})
    assert refused.value.scope == "reservation"
    assert spender.reserved("study", "turns") == 0  # nothing recorded, in any bucket
    spender.reserve_pool("study", "2027-01", {"turns": 1, "memory_search": 4})
    # The pool's own calls already made count against its new reservation.
    study = ledger(path, monthly_caps=caps, pool="study")
    study.reserve("memory_search")
    # 5 spent (1 by the study) + 2 held for smoke + 3 unspent of the study's 4 = the cap of 10.
    study.reserve_pool("study", "2027-01", {"memory_search": 4})
    with pytest.raises(BudgetExceeded):
        study.reserve_pool("study", "2027-01", {"memory_search": 5})
    assert study.reserved("study", "memory_search") == 4


def test_reservation_arguments_are_checked(tmp_path: Path) -> None:
    book = ledger(tmp_path / "l.jsonl")
    for pool, month, allocations, match in (
        ("Study", "2027-01", {"turns": 1}, "pool"),
        ("study", "2027-13", {"turns": 1}, "month"),
        ("study", "January", {"turns": 1}, "month"),
        ("study", "2027-01", {"turnz": 1}, "bucket"),
        ("study", "2027-01", {"turns": -1}, "whole number"),
        ("study", "2027-01\n", {"turns": 1}, "month"),  # $ alone would match before the newline
        ("study", "\uff12\uff10\uff12\uff17-01", {"turns": 1}, "month"),  # full-width digits
        ("study\n", "2027-01", {"turns": 1}, "pool"),
        ("study", "2026-12", {"turns": 1}, "this month or a later one"),  # the clock is in January
    ):
        with pytest.raises(ValueError, match=match):
            book.reserve_pool(pool, month, allocations)
    for pool in ("has space", "study\n"):
        with pytest.raises(ValueError, match="pool"):
            QuotaLedger(tmp_path / "l.jsonl", pool=pool)
    book.reserve_pool("study", "2027-01", {})  # nothing to do
    assert not (tmp_path / "l.jsonl").exists()


def test_pool_attempts_are_recorded_with_their_pool(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    ledger(path, pool="study", run_id="seed-2", run_caps={"turns": 5}).reserve("conversation_add_message")
    record = json.loads(path.read_text())
    assert record == {
        "ts": "2027-01-05T12:00:00Z",
        "tool": "conversation_add_message",
        "bucket": "turns",
        "run": "seed-2",
        "pool": "study",
    }


_TS = '"ts": "2027-01-05T12:00:00Z", "bucket": "turns"'


@pytest.mark.parametrize(
    "fields",
    [
        '"month": "2027-01", "reserve": 5',  # no pool
        '"pool": "study", "month": "2027-1", "reserve": 5',
        '"pool": "study", "month": "2027-13", "reserve": 5',
        '"pool": "study", "month": "2027-01\\n", "reserve": 5',
        '"pool": "study\\n", "month": "2027-01", "reserve": 5',
        '"pool": "study", "month": "2027-01", "reserve": -1',
        '"pool": "study", "month": "2027-01", "reserve": "5"',
        '"pool": "Study"',
        '"pool": 3',
    ],
)
def test_a_malformed_reservation_or_pool_makes_the_ledger_fail_closed(tmp_path: Path, fields: str) -> None:
    path = tmp_path / "l.jsonl"
    path.write_text(f"{{{_TS}, {fields}}}\n", encoding="utf-8")
    with pytest.raises(LedgerCorrupt):
        ledger(path).reserve("conversation_add_message")


def test_a_gateway_of_other_traffic_degrades_at_the_reserved_balance(tmp_path: Path) -> None:
    import asyncio

    class Metered(FakeMeko):
        def __init__(self) -> None:
            super().__init__()
            self.spends_quota = True

    path = tmp_path / "l.jsonl"
    caps = dict(MONTHLY_CAPS, memory_search=2)
    ledger(path, monthly_caps=caps).reserve_pool("study", "2027-01", {"memory_search": 1})
    gw = MemoryGateway(
        Metered(),
        PACKS,
        agent_id="dev",
        ledger=ledger(path, monthly_caps=caps),
        throttle=TokenBucket(per_minute=6000, burst=100),
    )

    async def two() -> tuple[bool, bool]:
        first = await gw.recall_behavior("x")
        second = await gw.recall_behavior("x")
        return first.degraded, second.degraded

    assert asyncio.run(two()) == (False, True)
    assert gw.degraded is not None
    assert "reserved" in gw.degraded


def test_a_reservation_for_a_bucket_meko_used_up_is_refused(tmp_path: Path) -> None:
    book = ledger(tmp_path / "l.jsonl")
    book.mark_exhausted("memory_search")
    with pytest.raises(BudgetExceeded) as refused:
        book.reserve_pool("study", "2027-01", {"memory_search": 1})
    assert refused.value.scope == "meko"
    book.reserve_pool("study", "2027-01", {"memory_search": 0})  # releasing is still allowed
    book.reserve_pool("study", "2027-02", {"memory_search": 1})  # another month
