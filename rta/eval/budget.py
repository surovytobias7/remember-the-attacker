"""The budget arithmetic of the live study: items B1, B3, B5-B7, B9 and B11 of
``docs/tuning-freeze.md``, as code instead of hand arithmetic.

From the owner's measured readings (:class:`Readings`) :func:`plan` computes the cost per world,
the allocation, the available budget, the study's reservation, N_live, the live replication's
worlds and seeds, and the wall-clock estimate against the end date. :func:`reconcile` is the check
before each live world (B11). Both are pure: no Meko call, no file, no clock; ``rta budget``
(``rta/commands/budget.py``) reads and writes the files. See ``docs/budget.md``.

Every rule cites the step of ``docs/evaluation-protocol.md``, "How many worlds run live", that it
implements, with the line numbers of that file on ``main`` at ``efa53bb`` (they move when the
protocol is edited; the step and the quoted words do not). The constants the freeze record also
checks (the buckets, the reserve of 500, the two repeat allocations, the named month, N_live's
choices) come from :mod:`rta.freeze`; the reported seeds from :mod:`rta.world`; the allocation
from :func:`rta.memory.ledger.allocation_for`, so a value here can never disagree with the code
that enforces it.
"""

from __future__ import annotations

import calendar
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from rta.detect.live import RUN_BUCKETS, STUDY_POOL
from rta.freeze import (
    BUCKETS,
    DEVELOPMENT_RESERVE,
    N_LIVE_CHOICES,
    NAMED_MONTH,
    REPEAT_ALLOCATIONS,
    Budget,
    TuningCost,
    WorldList,
)
from rta.memory.ledger import MONTHLY_CAPS, allocation_for
from rta.world import REPORTED_SEEDS, TUNING_SEEDS

# Step 6 (lines 514-516): if the settle-time assumption failed in tuning, the replication waits
# "20 minutes, twice the measurement's limit".
FALLBACK_SETTLE_SECONDS = 20 * 60

Count = Annotated[int, Field(ge=0)]
Seconds = Annotated[float, Field(ge=0, allow_inf_nan=False)]
PositiveSeconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class BudgetRefused(ValueError):
    """The readings are impossible or incomplete, or a live world must not start."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class TuningReading(_Strict):
    """One bucket on one isolated live tuning run of arm C (step 1): the ledger's and the portal's
    increase over the run, and the time-to-searchable polls to take out of each. ``polls_ledger``
    is every poll (with its retries) in the bucket the ledger counted it in; ``polls_portal`` only
    the polls of tools that the isolated test before tuning showed the portal meters (0 if none)."""

    ledger: Count
    portal: Count
    polls_ledger: Count = 0
    polls_portal: Count = 0

    @model_validator(mode="after")
    def _polls_within(self) -> TuningReading:
        if self.polls_ledger > self.ledger:
            raise ValueError("polls_ledger is larger than the ledger's increase")
        if self.polls_portal > self.portal:
            raise ValueError("polls_portal is larger than the portal's increase")
        return self

    @property
    def count(self) -> int:
        """Step 1 (lines 452-460): "Each tuning world's count is the larger of the ledger's and the
        Meko portal's increase over that run", the polls "subtracted from the ledger's increase in
        the bucket it counted them in, and from the portal's increase only in a bucket in which an
        isolated test before tuning showed that the portal meters that tool, before the larger is
        taken"."""
        return max(self.ledger - self.polls_ledger, self.portal - self.polls_portal)


class UsedReading(_Strict):
    """One bucket's calls already used in the named month at the freeze, by each source."""

    ledger: Count
    portal: Count


class WorldTime(_Strict):
    """The wall-clock parts of one live tuning world (step 4, lines 493-495): arm C's model time
    with the model called one call at a time, its usage-limit pauses and its Meko call time; the
    number of settle waits (one per case update); and arm A's model time and pauses."""

    arm_c_model_seconds: PositiveSeconds  # a live world always calls the model
    arm_c_pause_seconds: Seconds = 0
    arm_c_meko_seconds: Seconds = 0
    settle_waits: Count
    arm_a_model_seconds: PositiveSeconds
    arm_a_pause_seconds: Seconds = 0

    def arm_c(self, settle_seconds: float) -> float:
        return (
            self.arm_c_model_seconds
            + self.arm_c_pause_seconds
            + self.arm_c_meko_seconds
            + self.settle_waits * settle_seconds
        )

    @property
    def arm_a(self) -> float:
        return self.arm_a_model_seconds + self.arm_a_pause_seconds


class ModelUse(_Strict):
    """One arm's model usage on one tuning world (step 4, lines 490-492)."""

    calls: Count
    input_tokens: Count
    output_tokens: Count
    usage_limit_pauses: Count = 0


class Settle(_Strict):
    seconds: Annotated[int, Field(ge=1)]  # the frozen settle time
    assumption_held: bool


class Readings(_Strict):
    """What the owner measures before the freeze. Keys of ``tuning``, ``time`` and ``model_usage``
    are the tuning seeds (as strings, ``"0"`` and ``"1"``); bucket keys are :data:`BUCKETS`."""

    start: datetime  # when the first live run of a reported world can start
    end_date: datetime
    settle: Settle
    # Default: the ledger's monthly caps. Only lower caps are taken: the ledger, `rta live reserve`
    # and `rta run` enforce MONTHLY_CAPS, so a plan on a higher cap could not be carried out.
    caps: dict[str, Count] = Field(default_factory=dict)
    used_at_freeze: dict[str, UsedReading]
    tuning: dict[str, dict[str, TuningReading]]
    time: dict[str, WorldTime]
    model_usage: dict[str, dict[str, ModelUse]] = Field(default_factory=dict)


def parse_readings(data: Mapping[str, Any]) -> Readings:
    """Validate the readings (refused with :class:`BudgetRefused`, naming every problem). They go
    through JSON and strict validation, so a boolean, a fraction or a quoted number is never taken
    for a count; a TOML date-time becomes its ISO text first."""
    try:
        text = json.dumps(dict(data), default=_iso)
    except (TypeError, ValueError) as exc:
        raise BudgetRefused(f"the readings are not valid: {exc}") from None
    try:
        readings = Readings.model_validate_json(text, strict=True)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in error['loc']) or 'readings'}: {error['msg']}"
            for error in exc.errors()
        )
        raise BudgetRefused(f"the readings are not valid: {problems}") from None
    _check(readings)
    return readings


def _iso(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"not a JSON value: {type(value).__name__}")


def _check(readings: Readings) -> None:
    seeds = {str(seed) for seed in TUNING_SEEDS}
    problems: list[str] = []
    for name, per_world in (("tuning", readings.tuning), ("time", readings.time)):
        if set(per_world) != seeds:
            problems.append(f"{name} needs exactly the tuning worlds {', '.join(sorted(seeds))}")
    if readings.model_usage and set(readings.model_usage) != seeds:
        problems.append(f"model_usage needs exactly the tuning worlds {', '.join(sorted(seeds))}")
    for seed, arms in readings.model_usage.items():
        if set(arms) != {"A", "C"}:
            problems.append(f"model_usage.{seed} needs exactly arms A and C, the arms of a live world")
    for seed, buckets in readings.tuning.items():
        if set(buckets) != set(BUCKETS):
            problems.append(f"tuning.{seed} needs exactly the buckets {', '.join(BUCKETS)}")
    if set(readings.used_at_freeze) != set(BUCKETS):
        problems.append(f"used_at_freeze needs exactly the buckets {', '.join(BUCKETS)}")
    unknown = sorted(set(readings.caps) - set(BUCKETS))
    if unknown:
        problems.append(f"caps names buckets that no arm's cost has: {', '.join(unknown)}")
    higher = sorted(b for b, cap in readings.caps.items() if b in MONTHLY_CAPS and cap > MONTHLY_CAPS[b])
    if higher:
        problems.append(
            f"caps above the ledger's MONTHLY_CAPS ({', '.join(higher)}): the ledger and rta run "
            "enforce those, so raise MONTHLY_CAPS in rta/memory/ledger.py first (a change of its own, "
            "before the freeze)"
        )
    for name, moment in (("start", readings.start), ("end_date", readings.end_date)):
        if moment.tzinfo is None or moment.utcoffset() != timedelta(0):
            problems.append(f"{name} is a UTC time (with a Z or +00:00 offset)")
    if not problems:
        first, last = month_bounds(NAMED_MONTH)
        # Step 3 (lines 466-470): all live runs of reported worlds run in the named month, January
        # 2027. Step 4 (lines 496-498): the end date is "no later than the end of the named month".
        if not first <= readings.start < readings.end_date:
            problems.append(f"start must lie in the named month {NAMED_MONTH} and before the end date")
        if not first < readings.end_date <= last:
            problems.append(f"the end date must lie in the named month {NAMED_MONTH}")
    if problems:
        raise BudgetRefused("the readings are not valid: " + "; ".join(problems))


def month_bounds(month: str) -> tuple[datetime, datetime]:
    """The first moment of ``month`` (``YYYY-MM``) and its last minute, 23:59 UTC on its last day
    (step 8, lines 562-563: "never later than 23:59 UTC on the last day of the named month")."""
    year, number = (int(part) for part in month.split("-"))
    days = calendar.monthrange(year, number)[1]
    return datetime(year, number, 1, tzinfo=UTC), datetime(year, number, days, 23, 59, tzinfo=UTC)


def costs(readings: Readings) -> dict[str, dict[int, int]]:
    """B1, step 1 (lines 448-453): arm C's "cost per world in each metered bucket ... is the
    **larger** of the two tuning worlds' counts". Per bucket, each tuning world's count
    (:attr:`TuningReading.count`); the cost is their maximum."""
    return {
        b: {int(seed): readings.tuning[seed][b].count for seed in sorted(readings.tuning)} for b in BUCKETS
    }


def allocation(cost: Mapping[str, int]) -> dict[str, int]:
    """B3, step 2 (line 463): each live world gets, in every bucket, 1.25 times that cost, rounded up,
    by the ledger's own :func:`allocation_for`, the function that sets the per-run caps."""
    full = allocation_for(cost)
    return {b: full[b] for b in BUCKETS}


def available(readings: Readings, alloc: Mapping[str, int]) -> dict[str, dict[str, int]]:
    """B5, step 3 (lines 470-474): "Per bucket, the available budget is that month's budgeted cap,
    minus the calls already used in that month at the freeze (the larger of the ledger's count and
    the Meko portal's), minus a reserve of 500 calls for development, minus **two** extra
    allocations held for repeats". It may be negative: then no world fits."""
    out: dict[str, dict[str, int]] = {}
    for b in BUCKETS:
        cap = readings.caps.get(b, MONTHLY_CAPS[b])
        used = max(readings.used_at_freeze[b].ledger, readings.used_at_freeze[b].portal)
        out[b] = {
            "cap": cap,
            "used_at_freeze": used,
            "reserve": DEVELOPMENT_RESERVE,
            "available": cap - used - DEVELOPMENT_RESERVE - REPEAT_ALLOCATIONS * alloc[b],
        }
    return out


def fits_budget(worlds: int, alloc: Mapping[str, int], budget: Mapping[str, Mapping[str, int]]) -> bool:
    """Step 4 (lines 486-487): ``worlds`` allocations "fit in the available budget in every
    bucket"; step 6 (lines 512-513) uses the same test "at the same allocation"."""
    return all(worlds * alloc[b] <= budget[b]["available"] for b in BUCKETS)


def world_seconds(readings: Readings, settle_seconds: float) -> tuple[float, float]:
    """Step 4 (lines 493-495): each live world's wall-clock time "from the tuning runs (model time
    with the model called one call at a time, ..., usage-limit pauses and the settle waits the
    frozen settle time adds)". The protocol does not say how the two tuning worlds combine; like
    the cost (step 1), the estimate takes the larger. Returns (arm C's live run, arm A's run)."""
    worlds = readings.time.values()
    return max(w.arm_c(settle_seconds) for w in worlds), max(w.arm_a for w in worlds)


def n_live_seconds(worlds: int, arm_c: float, arm_a: float) -> float:
    """Step 4 (lines 495-497): "all live runs, with arm A's run of each of those worlds and both
    repeat allocations" (each a repeat of arm C's live run). One live world runs at a time
    (``docs/live-runs.md``, the run lock), so the times add up."""
    return worlds * (arm_c + arm_a) + REPEAT_ALLOCATIONS * arm_c


def replication_seconds(worlds: int, arm_c: float, arm_a: float) -> float:
    """Step 6 (lines 517-519): "all its live runs, with arm A's run of each of those worlds and one
    repeat for each of them (at most two in all, as the repeat allocations allow)"."""
    return worlds * (arm_c + arm_a) + min(worlds, REPEAT_ALLOCATIONS) * arm_c


def plan(readings: Readings) -> dict[str, Any]:
    """B1, B3, B5-B7 and B9 from the readings. ``freeze_record`` holds the freeze record's fields
    (``docs/freeze-record.md``) in its own shape, checked by its own models; ``reservation`` is
    what ``QuotaLedger.reserve_pool`` takes; ``details`` shows the working."""
    per_world = costs(readings)
    cost = {b: max(per_world[b].values()) for b in BUCKETS}
    alloc = allocation(cost)
    budget = available(readings, alloc)
    window = (readings.end_date - readings.start).total_seconds()

    # B7 and B9, step 4 (lines 486-498): N_live is the largest of 20, 15, 10 and 8 that fits the
    # budget in every bucket and finishes by the end date with the frozen settle time; "if even 8
    # do not, N_live is reported as none" (0 in the record).
    frozen_c, arm_a = world_seconds(readings, readings.settle.seconds)
    n_live = 0
    for n in sorted(N_LIVE_CHOICES - {0}, reverse=True):
        if fits_budget(n, alloc, budget) and n_live_seconds(n, frozen_c, arm_a) <= window:
            n_live = n
            break

    # B7 and B9, step 6 (lines 512-521): the replication, "starting at seed 3" (the first reported
    # seed), as many worlds as the budget allows and as finish by the end date, with the frozen
    # settle time or, if the assumption failed in tuning, 20 minutes.
    settle = readings.settle.seconds if readings.settle.assumption_held else FALLBACK_SETTLE_SECONDS
    replication_c, _ = world_seconds(readings, settle)
    reported = sorted(REPORTED_SEEDS)
    by_budget = max((k for k in range(1, len(reported) + 1) if fits_budget(k, alloc, budget)), default=0)
    by_time = max(
        k for k in range(len(reported) + 1) if replication_seconds(k, replication_c, arm_a) <= window
    )
    worlds = min(by_budget, by_time)
    seeds = reported[:worlds]

    # B6, step 3 (lines 480-485): the ledger "holds the allocations of the reported runs' live worlds
    # (the worlds of the descriptive replication, step 6) and the two repeat allocations as a
    # reservation that only the reported runs may draw on". With no live world there is nothing to
    # repeat, and nothing is reserved.
    held = worlds + REPEAT_ALLOCATIONS if worlds else 0
    reservation = {b: held * alloc[b] for b in BUCKETS}

    record = {
        "costs": {b: {f"world_{s}": n for s, n in per_world[b].items()} for b in BUCKETS},
        "allocation": alloc,
        "budget": budget,
        "n_live": n_live,
        "named_month": NAMED_MONTH,
        "end_date": readings.end_date.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_replication": {"backend": "live", "seeds": seeds} if seeds else None,
        "live_world_hours": round((replication_c + arm_a) / 3600, 2) if seeds else None,
    }
    _check_record_shape(record)
    return {
        "freeze_record": record,
        "reservation": {"pool": STUDY_POOL, "month": NAMED_MONTH, "allocations": reservation},
        # The commands that apply the plan: the reservation (``docs/live-runs.md``, B6) and the
        # costs every live world's ``rta run`` takes (its allocation, B3).
        "commands": {
            "reserve": (
                f"rta live reserve --month {NAMED_MONTH} --worlds {worlds} --repeats {REPEAT_ALLOCATIONS} "
                + " ".join(f"--cost {b}={cost[b]}" for b in BUCKETS)
            )
            if worlds
            else None,
            "run_costs": " ".join(f"--cost {b}={cost[b]}" for b in RUN_BUCKETS),
        },
        "details": {
            "cost": cost,
            "start": readings.start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "window_hours": round(window / 3600, 2),
            "settle_seconds": {"frozen": readings.settle.seconds, "replication": settle},
            "world_hours": {
                "arm_c_frozen_settle": round(frozen_c / 3600, 2),
                "arm_c_replication_settle": round(replication_c / 3600, 2),
                "arm_a": round(arm_a / 3600, 2),
            },
            "n_live_hours": {
                str(n): round(n_live_seconds(n, frozen_c, arm_a) / 3600, 2)
                for n in sorted(N_LIVE_CHOICES - {0})
            },
            "n_live_fits_budget": {
                str(n): fits_budget(n, alloc, budget) for n in sorted(N_LIVE_CHOICES - {0})
            },
            "replication_worlds_by_budget": by_budget,
            "replication_worlds_by_time": by_time,
            "replication_hours": round(replication_seconds(worlds, replication_c, arm_a) / 3600, 2),
            "fits_by_end_date": replication_seconds(worlds, replication_c, arm_a) <= window,
            "model_usage": _model_usage(readings, worlds),
        },
    }


def _model_usage(readings: Readings, worlds: int) -> dict[str, Any] | None:
    """Step 4 (lines 490-492): each model-using arm's usage per world from its tuning runs, the
    larger of the two worlds per field, and the total of the planned live runs (arm A and arm C on
    each replication world, and one repeat of arm C for each, at most two). Whether it fits the
    subscription's limits (B8) is for the owner to confirm: the limit is not known."""
    if not readings.model_usage:
        return None
    fields = ("calls", "input_tokens", "output_tokens", "usage_limit_pauses")
    per_world = {
        arm: {f: max(getattr(readings.model_usage[s][arm], f) for s in readings.model_usage) for f in fields}
        for arm in ("A", "C")
    }
    repeats = min(worlds, REPEAT_ALLOCATIONS)
    total = {f: worlds * per_world["A"][f] + (worlds + repeats) * per_world["C"][f] for f in fields}
    return {"per_world": per_world, "planned_live_runs": total}


def _check_record_shape(record: Mapping[str, Any]) -> None:
    """The fields must be what the freeze record's own models take; a mismatch is a bug here."""
    for fields in record["costs"].values():
        TuningCost.model_validate(fields)
    for fields in record["budget"].values():
        Budget.model_validate(fields)
    if record["live_replication"] is not None:
        WorldList.model_validate(record["live_replication"])
    hours = record["live_world_hours"]
    if hours is not None and not hours > 0:  # FreezeRecord.live_world_hours is above 0
        raise BudgetRefused("a live world's wall-clock estimate rounds to 0 hours; check the time readings")


def reconcile(
    *,
    ledger: Mapping[str, int],
    portal: Mapping[str, int],
    alloc: Mapping[str, int],
    caps: Mapping[str, int],
    end_date: datetime,
    at: datetime,
    still_needed: int = 1,
    exhausted: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """B11, step 7 (lines 550-556): "Before each live world, the ledger's and the portal's counts
    are reconciled (the ledger takes the larger) and both are logged."

    The protocol allows no tolerance: any difference is reported, and the ledger takes the larger
    (``rta run --portal`` records it). The world may start only when, after that, every run bucket
    still holds its full allocation under the cap (step 2, line 463, and ``docs/live-runs.md``,
    "The month's balance"), and ``at`` lies in the named month (step 3) by the end date (step 6:
    "The replication does not run past the end date"). ``still_needed`` counts the allocations the
    study may still draw on (this world, the replication's later worlds and unused repeats); a
    balance below them is reported as a warning: traffic outside the gateway has eaten into the
    reservation, so a later world may be refused. ``exhausted`` names the buckets that Meko has
    reported used up this month (the ledger's ``exhausted`` records): ``rta run`` refuses a world
    in them (``docs/live-runs.md``, "The month's balance"), and so does this check."""
    problems = [
        f"{name} has no reading for {b}"
        for name, counts in (("ledger", ledger), ("portal", portal))
        for b in RUN_BUCKETS
        if b not in counts
    ]
    for name, counts in (("ledger", ledger), ("portal", portal), ("allocation", alloc), ("caps", caps)):
        for b, value in counts.items():
            if b in RUN_BUCKETS and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                problems.append(f"{name} of {b} must be a whole number of calls, 0 or more")
    if still_needed < 1:
        problems.append("still_needed counts this world, so it is at least 1")
    if at.tzinfo is None or end_date.tzinfo is None:
        problems.append("times are UTC")
    if problems:
        raise BudgetRefused("cannot reconcile: " + "; ".join(problems))

    buckets: dict[str, dict[str, Any]] = {}
    refusals: list[str] = []
    warnings: list[str] = []
    for b in RUN_BUCKETS:
        reconciled = max(ledger[b], portal[b])
        balance = caps[b] - reconciled
        buckets[b] = {
            "ledger": ledger[b],
            "portal": portal[b],
            "difference": portal[b] - ledger[b],
            "reconciled": reconciled,
            "cap": caps[b],
            "balance": balance,
            "allocation": alloc[b],
        }
        if b in exhausted:
            refusals.append(f"{b}: Meko has reported this bucket used up this month")
        elif balance < alloc[b]:
            refusals.append(
                f"{b}: the balance {balance} after reconciling is below the allocation {alloc[b]}"
            )
        elif balance < still_needed * alloc[b]:
            warnings.append(
                f"{b}: the balance {balance} holds fewer than the {still_needed} allocations "
                "the study may still need"
            )
    first, last = month_bounds(NAMED_MONTH)
    if not first <= at <= min(last, end_date):
        refusals.append(
            f"a live world of the study starts in {NAMED_MONTH} and by the end date "
            f"{end_date.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        )
    return {
        "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "agree": all(entry["difference"] == 0 for entry in buckets.values()),
        "start": not refusals,
        "buckets": buckets,
        "refusals": refusals,
        "warnings": warnings,
    }
