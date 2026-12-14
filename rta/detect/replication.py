"""Arm C's descriptive live replication on the reported worlds (the evaluation protocol's "How many
worlds run live", step 6; items L1, B6, B7 and L12 of docs/tuning-freeze.md; docs/live-runs.md).

After the tuning freeze, ``rta run --live-confirm`` (and its dry run, ``--live-dry-run``) takes a
reported seed only as a world of the replication that the freeze record names. ``rta.detect.live``
calls this module through short hooks:

1. **Before anything is made or spent** (:func:`gate`): every refusal of a reported seed, with fixed
   text (``LiveRunRefused``). A reported seed runs live only when all of these hold:

   - a valid freeze record exists (``rta.freeze.load_record``; a record that is not valid refuses);
   - the seed is in the record's live replication list (``live_replication``);
   - the arm is the one step 6 names: arm C, so ``--memory patterns`` and ``--agents model``, with
     no time-to-searchable measurement (reported runs make no such searches) and no declared rerun
     (one run per arm, backend and world; the configuration is frozen, so nothing may change that
     would call for a rerun);
   - the cutoff is τ(C, live) read from the record (never fitted); a ``--cutoff`` that differs is
     refused;
   - the run starts in the record's named month (January 2027) and before its end date, by the
     run's clock (the real one, or a dry run's virtual clock in the tests);
   - the run's allocation, 1.25 times ``--cost`` rounded up per bucket, is the record's;
   - the ``study`` pool holds a reservation for the named month of at least the replication's
     allocations and the two repeat allocations (``rta live reserve``), in every bucket the run
     spends. The run's gateways then meter into that pool (``rta.detect.live.pool_for``).

   The burned seed 2 is refused always, before the record is read. The one-repeat rule, the
   live-run log and the datapack registry hold as for every live run.
2. **Before a repeat** (:meth:`Replication.check_time`): a repeat starts only before the end date
   ("The replication does not run past the end date").
3. **During the replay** (:class:`SettleWaits`): the settle wait. After the arm's memory writes and
   logged turns it waits the replication's settle time, counted from the last of them, before its
   next model call or memory read; consecutive writes and turns do not wait for each other. The
   settle time is the record's frozen one, or 20 minutes if the settle-time assumption failed in
   tuning (L12). The dry run takes the same waits on its virtual clock, which skips them.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from rta.detect.live_log import LiveRunRefused
from rta.detect.tuning import FALLBACK_SETTLE_SECONDS
from rta.freeze import REPEAT_ALLOCATIONS, FreezeRecord, FreezeRecordError, load_record
from rta.memory.errors import LedgerCorrupt
from rta.memory.ledger import QuotaLedger, allocation_for
from rta.seeds import BURNED_SEEDS, REPORTED_SEEDS

ARM = "C"  # step 6: "Arm C also runs live on as many worlds as the available budget allows"
MEMORY = "patterns"  # arm C's memory
AGENTS = "model"  # arm C's agents

Clock = Callable[[], datetime]
Sleep = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class Replication:
    """What a reported world's live run takes from the freeze record."""

    seed: int
    cutoff: int  # τ(C, live)
    allocation: Mapping[str, int]  # per run bucket, the record's
    settle_seconds: int
    settle_why: str
    named_month: str
    end_date: datetime
    worlds: tuple[int, ...]  # the replication's seeds
    clock: Clock = field(compare=False, repr=False)

    def check_time(self) -> None:
        """Refuse a start (the world's run or its repeat) outside the named month or from the end
        date on (``LiveRunRefused``, fixed text)."""
        now = self.clock().astimezone(UTC)
        if now.strftime("%Y-%m") != self.named_month:
            raise LiveRunRefused(
                f"the live replication runs in the named month {self.named_month} only (now"
                f" {now:%Y-%m-%d %H:%M} UTC)"
            )
        if now >= self.end_date:
            raise LiveRunRefused(
                f"the live replication does not run past the end date {self.end_date:%Y-%m-%d %H:%M} UTC"
            )

    def as_record(self) -> dict[str, Any]:
        """What ``live.json`` and the live-run log keep of it."""
        return {
            "arm": ARM, "cutoff": self.cutoff, "cutoff_from": "freeze record: tau(C, live)",
            "settle_seconds": self.settle_seconds, "settle_why": self.settle_why,
            "named_month": self.named_month, "end_date": self.end_date.isoformat(),
            "worlds": list(self.worlds),
        }  # fmt: skip


def settle_of(record: FreezeRecord) -> tuple[int, str]:
    """The replication's settle time and why (L12): the frozen one if the settle-time assumption
    held in tuning, 20 minutes ("twice the measurement's limit") if it failed."""
    if record.settle.assumption_held:
        return record.settle.seconds, "the frozen settle time (the assumption held)"
    return FALLBACK_SETTLE_SECONDS, "the settle-time assumption failed in tuning: 20 minutes"


def gate(
    seed: int,
    *,
    memory: str,
    agents: str,
    cutoff: int | None,
    costs: Mapping[str, int],
    buckets: tuple[str, ...],
    rerun: str | None,
    measure: bool,
    clock: Clock,
    ledger: Callable[[], QuotaLedger],
) -> Replication | None:
    """None for a seed that is not reported (the live path's other checks hold); otherwise the
    replication's settings for it, or ``LiveRunRefused`` (fixed text) before anything is made or
    spent. ``ledger`` opens a ledger of the ``study`` pool; it is read last, after every other
    check, so a refusal before it touches no file."""
    if seed in BURNED_SEEDS:
        raise LiveRunRefused(f"seed {seed} is burned: it never runs, before or after the freeze")
    if seed not in REPORTED_SEEDS:
        return None
    try:
        record = load_record()
    except FreezeRecordError as exc:  # its message names fields and values only
        raise LiveRunRefused(f"reported worlds stay refused: {exc}") from None
    if record is None:
        raise LiveRunRefused(
            "a reported world runs live only after the tuning freeze, as a world of its live replication"
        )
    worlds = tuple(record.live_replication.seeds) if record.live_replication else ()
    if seed not in worlds:
        named = ", ".join(map(str, worlds)) or "none"
        raise LiveRunRefused(
            f"seed {seed} is not a world of the live replication (the record names: {named})"
        )
    if memory != MEMORY or agents != AGENTS:
        raise LiveRunRefused("the live replication is arm C's: --memory patterns --agents model")
    if measure:
        raise LiveRunRefused("reported runs make no time-to-searchable searches: no --measure-searchable")
    if rerun is not None:
        raise LiveRunRefused(
            "a reported world has one run per arm and backend (and its one repeat): no --live-rerun"
        )
    tau = record.tau(ARM, "live")
    if cutoff is not None and cutoff != tau:
        raise LiveRunRefused(
            f"the live replication's cutoff is τ(C, live) = {tau} from the record, not {cutoff}"
        )
    settle, why = settle_of(record)
    plan = Replication(
        seed=seed, cutoff=tau, allocation={b: record.allocation[b] for b in buckets},
        settle_seconds=settle, settle_why=why, named_month=record.named_month,
        end_date=record.end_date.astimezone(UTC), worlds=worlds, clock=clock,
    )  # fmt: skip
    plan.check_time()
    given = allocation_for({b: costs[b] for b in buckets})
    if {b: given[b] for b in buckets} != dict(plan.allocation):
        wanted = " ".join(f"{b}={record.costs[b].cost}" for b in buckets)
        raise LiveRunRefused(
            f"the live replication's allocation is the record's: give its costs (--cost {wanted})"
        )
    _check_reservation(ledger, plan)
    return plan


def _check_reservation(ledger: Callable[[], QuotaLedger], plan: Replication) -> None:
    """The ``study`` pool's reservation for the named month holds the replication's allocations and
    the two repeat allocations (step 3) in every bucket the run spends."""
    from rta.detect.live import STUDY_POOL

    needed = len(plan.worlds) + REPEAT_ALLOCATIONS
    try:
        study = ledger()
        short = [
            bucket
            for bucket, calls in plan.allocation.items()
            if calls and study.reserved(STUDY_POOL, bucket, plan.named_month) < needed * calls
        ]
    except LedgerCorrupt as exc:  # fixed text
        raise LiveRunRefused(f"the quota ledger cannot be read: {exc}") from None
    if short:
        raise LiveRunRefused(
            f"the study pool holds no reservation for {plan.named_month} of {len(plan.worlds)} worlds and"
            f" {REPEAT_ALLOCATIONS} repeats in {', '.join(short)}: run rta live reserve first"
        )


class SettleWaits:
    """The settle wait of a reported run, in the shape of the hooks ``rta.detect.tuning.held`` and
    ``hold_agents`` call (``after_write``, ``turn``, ``before_call``, ``clock``). Each wait is
    counted in ``record`` (``live.json``'s ``replication``)."""

    def __init__(self, seconds: int, *, clock: Clock, sleep: Sleep, record: dict[str, Any]) -> None:
        self.seconds, self.clock, self.sleep, self.record = seconds, clock, sleep, record
        self.last: datetime | None = None
        record.update(waits=0, waited_seconds=0.0)

    def _mark(self, at: datetime) -> None:
        if self.last is None or at > self.last:
            self.last = at

    async def after_write(self, pack: str, key: str, text: str, memory_id: str | None, at: datetime) -> None:
        self._mark(at)  # a write Meko did not store waits too: it may still land

    async def turn(self, call: Callable[[], Awaitable[str | None]], key: str, pack: str) -> str | None:
        message_id = await call()
        self._mark(self.clock())
        return message_id

    async def before_call(self) -> None:
        """Before a model call or memory read: the rest of the settle time since the last write or
        turn, if any (never more than the settle time, even if the clock went back)."""
        if self.last is None:
            return
        remaining = (self.last + timedelta(seconds=self.seconds) - self.clock()).total_seconds()
        remaining = min(float(self.seconds), max(0.0, remaining))
        if remaining > 0:
            self.record["waits"] += 1
            self.record["waited_seconds"] = round(self.record["waited_seconds"] + remaining, 3)
            await self.sleep(remaining)
