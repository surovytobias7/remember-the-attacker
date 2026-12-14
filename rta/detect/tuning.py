"""Guided live tuning: the time-to-searchable measurement wired into a live run's replay (items L3,
L5-L7 and L10-L12 of docs/tuning-freeze.md; the evaluation protocol's "Measuring
time-to-searchable" and "Poll budget"; docs/live-tuning.md).

A live run of a tuning world (seeds 0 and 1), and a live development run (seeds 100-119) asked to
measure, goes through this module. ``rta.detect.live`` calls it through short hooks:

1. **Before the world** (:func:`check_ready`): a tuning run needs M, so a development run must
   have measured at least one logged turn first (L5); both logs must be readable.
2. **Before the replay** (:func:`open_measurement`): the run's sample size (L6). The first live
   tuning run fits S with :func:`~rta.detect.searchable.fit_sample_size` for both tuning worlds,
   and that S is frozen; every later one checks it with :func:`~rta.detect.searchable.fits` for its
   own world, and makes no polls if it no longer fits. M is the largest number of memories one
   turn produced in development, at least 10, frozen with S. A measurement gateway of its own
   (run id ``<run id>-searchable``) is opened on the run's datapacks.
3. **During the replay** (:class:`HeldGateway`, :meth:`Measured.before_call`): every agent's gateway
   is wrapped. The first S explicit writes to each datapack the arm reads, and the first S logged
   turns, in replay order, are measured while the replay waits inside the write or turn, so the arm
   makes no other call meanwhile. Before each sampled turn the signals datapack is listed; after
   the S-th turn (or at the end) the final listing comes 600 seconds after its measurement ended
   (late memories). Before each model call or memory read, a tuning run takes its wait (L7).
4. **After the replay** (:meth:`Measured.finish`): the final listing if it is still due, and the
   measurement gateway is closed.

Everything is logged in the time-to-searchable log (L10): ``meko-searchable.jsonl`` next to the
quota ledger for tuning runs (superseded ones included), ``meko-searchable-development.jsonl`` for
development runs, which only give M. :func:`derive` reads what the freeze needs from them: the
settle time (L3, L11), the waits, S and M, and the inputs of ``rta budget`` for the descriptive
replication's settle time and size (L12).
"""

from __future__ import annotations

import asyncio
import math
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from rta.detect.memory import RECALL_LIMIT
from rta.detect.searchable import (
    FINAL_LISTING_AFTER,
    MIN_M,
    Measurement,
    Pack,
    SearchableLog,
    Waits,
    WorldShape,
    fit_sample_size,
    fits,
    late_memories,
    measure_turn,
    measure_write,
    take_listing,
    worst_case,
)
from rta.memory.gateway import MemoryGateway
from rta.memory.ledger import POLL_BUCKETS, TOOL_BUCKETS, QuotaLedger
from rta.world import TUNING_SEEDS

DEVELOPMENT_LOG = "meko-searchable-development.jsonl"  # next to the ledger: M's source (L5)
POLL_RUN_SUFFIX = "-searchable"  # the measurement gateway's run id: the run id and this
# The top-k of every poll's search: the arm reads both datapacks with RECALL_LIMIT (the signals
# search asks for more only when a case can be corroborated), the stricter of its two.
TOP_K = RECALL_LIMIT
# Step 6 of "How many worlds run live": if the settle-time assumption failed in tuning, the
# descriptive replication waits "20 minutes, twice the measurement's limit".
FALLBACK_SETTLE_SECONDS = 20 * 60


class TuningRefused(RuntimeError):
    """A guided run cannot start (fixed text, safe to show); nothing was spent."""


class VirtualClock:
    """The dry run's clock: real time since ``start`` plus every wait it was asked to take, which it
    skips. So a dry run takes the whole guided path, waits and the 600-second final listing
    included, in the time its calls take."""

    def __init__(self, start: datetime | None = None) -> None:
        self.start = (start or datetime.now(UTC)).astimezone(UTC)
        self._origin = time.monotonic()
        self.skipped = 0.0

    def __call__(self) -> datetime:
        return self.start + timedelta(seconds=time.monotonic() - self._origin + self.skipped)

    async def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self.skipped += seconds
        await asyncio.sleep(0)


def _real_now() -> datetime:
    return datetime.now(UTC)


# ----- the sample (L5, L6) ------------------------------------------------------------------------


@dataclass(frozen=True)
class SamplePlan:
    s: int  # this run's sample size: 0 makes no polls (the run only takes the waits)
    m: int  # M, frozen before the first live tuning run
    frozen_s: int  # S, set once by the first live tuning run's check
    fits: bool  # whether this run's worst case fits the month's unreserved balance
    m_from: str | None  # the development run M came from
    worst_case: Mapping[str, int]  # this run's worst case per bucket, with S and the M checked


def shape_from_costs(costs: Mapping[str, int], packs: Iterable[str]) -> WorldShape:
    """A tuning world's shape for the poll budget, from the run's cost per bucket (step 1: the
    larger tuning world's count): each explicit write is one ``memory_add`` and each logged turn
    one ``turns`` call, so neither datapack the arm reads holds more writes than the cost of
    ``memory_add``, and the world logs no more turns than the cost of ``turns``."""
    return WorldShape({pack: costs["memory_add"] for pack in packs}, costs["turns"])


def unreserved_balance(ledger: QuotaLedger) -> dict[str, int]:
    """The month's unreserved balance per bucket: the cap, less what the ledger counted, less what
    the pools' reservations still hold (``ledger`` has no pool, like a tuning run's)."""
    return {b: cap - ledger.used(b) - ledger.held(b) for b, cap in ledger.monthly_caps.items()}


def development_m(log: SearchableLog) -> tuple[int, str]:
    """M (L5): the largest number of memories one logged turn produced in the development
    measurement, and at least 10, with the run of that turn. Every count the log holds counts:
    a turn's ``measured`` line and each ``listed`` line, so a measurement that failed or stopped
    after its listing found memories still raises M. Refused until a development run has
    measured a turn to its end (a measurement that stopped does not count)."""
    if not any(m.kind == "turn" and m.status != "stopped" for m in log.measurements()):
        raise TuningRefused(
            "M needs a live development measurement first: no development run measured a logged turn"
            " (rta run --seed 100-119 --measure-searchable)"
        )
    run, _, memories = max(log.turn_memories(), key=lambda turn: turn[2])  # the first, on a tie
    return max(MIN_M, memories), run


def plan_tuning(
    log: SearchableLog,
    development: SearchableLog,
    packs: Iterable[str],
    costs: Mapping[str, int],
    balance: Mapping[str, int],
    *,
    unmetered: Iterable[str] = (),
) -> SamplePlan:
    """A live tuning run's sample (L6). The first run (no ``sample`` line yet) sets S once: lowered
    from 20 until the worst case of both tuning worlds, plus their own cost, fits the month's
    unreserved balance; M is frozen with it. A later run (a repeat, a rerun, a run after a change)
    checks that S for its own world, on the balance left now, with the largest turn of live tuning
    in place of M when it is larger; if it no longer fits, it makes no polls."""
    skip = frozenset(unmetered)
    shape = shape_from_costs(costs, packs)
    samples = log.samples()
    m_dev, m_from = development_m(development)
    if not samples:
        own = {bucket: 2 * calls for bucket, calls in costs.items()}  # both tuning worlds
        s = fit_sample_size([shape] * len(TUNING_SEEDS), m_dev, balance, own, unmetered=skip)
        return SamplePlan(s, m_dev, s, True, m_from, worst_case(shape, s, m_dev, unmetered=skip))
    frozen = samples[0]
    m = max(frozen["m"], log.largest_turn())
    ok = fits([shape], frozen["s"], m, balance, costs, unmetered=skip)
    s = frozen["s"] if ok else 0
    return SamplePlan(
        s, frozen["m"], frozen["s"], ok, None, worst_case(shape, frozen["s"], m, unmetered=skip)
    )


def plan_development(
    packs: Iterable[str],
    costs: Mapping[str, int],
    balance: Mapping[str, int],
    *,
    unmetered: Iterable[str] = (),
) -> SamplePlan:
    """A development measurement's sample, only to find M: the largest S (20 at most) whose worst
    case for this world, with M at its floor of 10, plus the run's own cost, fits the balance."""
    skip = frozenset(unmetered)
    shape = shape_from_costs(costs, packs)
    s = fit_sample_size([shape], MIN_M, balance, costs, unmetered=skip)
    return SamplePlan(s, MIN_M, s, True, None, worst_case(shape, s, MIN_M, unmetered=skip))


# ----- the run's measurement ----------------------------------------------------------------------


@dataclass
class Measured:
    """One run's measurement: the sample in replay order, the listings, the final listing and, in a
    tuning run, its waits. The replay is held while a sampled write or turn is measured, because the
    measurement runs inside the arm's own write or turn call (the replay asks one call at a time)."""

    run: str
    log: SearchableLog
    gateway: MemoryGateway  # the measurement gateway (its own run id, the run's datapacks)
    plan: SamplePlan
    packs: tuple[str, ...]
    waits: Waits | None  # a tuning run's waits; None in a development measurement
    clock: Callable[[], datetime]
    sleep: Callable[[float], Awaitable[None]]
    record: dict[str, Any] = field(default_factory=dict)  # live.json's "searchable", kept current
    active: bool = True  # False once a measurement stopped (cutoff, clock): no poll after it
    _taken: dict[str, int] = field(default_factory=dict)
    _turns: int = 0
    _previous: frozenset[str] | None = None  # the last listing of the previous sampled turn
    _written: list[str] = field(default_factory=list)  # signals writes' memory ids since it
    _last_end: datetime | None = None  # when the last sampled turn's measurement ended
    _final_due: bool = False

    def __post_init__(self) -> None:
        self.active = self.plan.s > 0
        self._taken = dict.fromkeys(self.packs, 0)
        self.record.update({
            "log": self.log.path.name, "measurement_run_id": self.gateway.run_id,
            "s": self.plan.s, "frozen_s": self.plan.frozen_s, "m": self.plan.m, "m_from": self.plan.m_from,
            "fits": self.plan.fits, "worst_case": dict(self.plan.worst_case), "waits": self.waits is not None,
            "measured": {**dict.fromkeys(self.packs, 0), "turns": 0},
            "stopped": False, "final_listing": False,
        })  # fmt: skip

    # the hooks

    async def before_call(self) -> None:
        """Before each model call or memory read: a tuning run's wait (L7)."""
        if self.waits is not None:
            await self.waits.before_read()

    async def after_write(self, pack: Pack, key: str, text: str, memory_id: str | None, at: datetime) -> None:
        """A new explicit write, just made at ``at``: measured if it is among the first S of its
        datapack, otherwise it needs a wait. A write Meko did not store (None) needs a wait too."""
        if memory_id is None:
            self._needs_wait(at)
            return
        if pack == "signals":
            self._written.append(memory_id)
        if not (self.active and pack in self._taken and self._taken[pack] < self.plan.s):
            self._needs_wait(at)
            return
        self._taken[pack] += 1
        item = await measure_write(
            self.gateway, self.log, self.run, pack, key, text, at,
            top_k=TOP_K, clock=self.clock, sleep=self.sleep,
        )  # fmt: skip
        self._measured(item, at, pack)

    async def turn(self, call: Callable[[], Awaitable[str | None]], key: str, pack: str) -> str | None:
        """A logged turn: if it is among the first S, the signals datapack is listed just before it
        and the turn is measured once it is stored; otherwise it needs a wait."""
        sampled = self.active and pack == "signals" and self._turns < self.plan.s
        before: frozenset[str] | None = None
        if sampled:
            self._turns += 1
            before = await take_listing(self.gateway, self.log, self.run, key, self.clock)
            if before is None:  # the cutoff: no poll from here on
                self._stop()
                sampled = False
            else:
                if self._previous is not None:  # late memories since the previous turn's last listing
                    late_memories(self.log, self.run, self._previous, before, self._written)
                self._previous, self._written = before, []
        message_id = await call()
        at = self.clock()
        if message_id is None or not sampled or before is None:
            self._needs_wait(at)  # unmeasured, or never stored
            return message_id
        result = await measure_turn(
            self.gateway, self.log, self.run, key, before, at,
            top_k=TOP_K, clock=self.clock, sleep=self.sleep,
        )  # fmt: skip
        self._measured(result.measurement, at, "turns")
        if result.measurement.status == "stopped":
            return message_id  # no poll from here on; its partial listing is no baseline
        self._previous, self._written = result.listing, []
        self._last_end = self.clock()
        self._final_due = True
        if self._turns >= self.plan.s:
            await self._final_listing()
        return message_id

    async def finish(self) -> None:
        """After the replay: the final listing, if the run sampled fewer than S turns."""
        await self._final_listing()

    # inside

    async def _final_listing(self) -> None:
        """The final listing, 600 seconds after the last sampled turn's measurement ended, while
        the replay is held: an id that appeared since that turn's last listing and is not the
        memory id of an explicit write made in between is a late memory."""
        if not (self._final_due and self.active and self._last_end and self._previous is not None):
            return
        self._final_due = False
        remaining = (self._last_end + timedelta(seconds=FINAL_LISTING_AFTER) - self.clock()).total_seconds()
        if remaining > 0:
            await self.sleep(remaining)
        listing = await take_listing(self.gateway, self.log, self.run, "final", self.clock)
        if listing is None:
            self._stop()
            return
        late_memories(self.log, self.run, self._previous, listing, self._written)
        self._previous, self._written = listing, []
        self.record["final_listing"] = True

    def _measured(self, item: Measurement, at: datetime, where: str) -> None:
        if item.status == "stopped":
            self._stop()
        else:
            self.record["measured"][where] += 1
        if self.waits is not None:
            self.waits.mark(item, at)

    def _needs_wait(self, at: datetime) -> None:
        if self.waits is not None:
            self.waits.needs_wait(at)

    def _stop(self) -> None:
        self.active = False
        self.record["stopped"] = True


class HeldGateway:
    """An agent's gateway during a guided run: every call goes to the gateway it wraps, and its
    writes, turns and reads go through the run's :class:`Measured` first or after. Anything else
    (the attempt log, the degradations, closing) is the wrapped gateway's own."""

    def __init__(self, inner: MemoryGateway, measured: Measured) -> None:
        self._inner = inner
        self._measured = measured

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def write_signal(
        self, key: str, text: str, metadata: Mapping[str, Any] | None = None
    ) -> str | None:
        return await self._write("signals", key, text, metadata)

    async def write_pattern(
        self, key: str, text: str, metadata: Mapping[str, Any] | None = None
    ) -> str | None:
        return await self._write("patterns", key, text, metadata)

    async def _write(self, pack: Pack, key: str, text: str, metadata: Mapping[str, Any] | None) -> str | None:
        inner = self._inner
        # A key this run wrote before is not written again (the write index answers): no new write.
        # The index holds each key scoped by the gateway's run id, as the gateway's own write does.
        scoped = f"{inner.run_id or 'session'}/{key}"
        new = inner.writes.get(inner.datapacks.id(pack), scoped) is None
        write = inner.write_signal if pack == "signals" else inner.write_pattern
        memory_id = await write(key, text, metadata)
        if new:
            await self._measured.after_write(pack, key, text, memory_id, self._measured.clock())
        return memory_id

    async def log_turn(
        self, input: str, output: str, *, seed: str, pack: Pack = "signals", **kwargs: Any
    ) -> str | None:
        inner = self._inner
        return await self._measured.turn(
            lambda: inner.log_turn(input, output, seed=seed, pack=pack, **kwargs), seed, pack
        )

    async def recall_behavior(self, query: str, limit: int = 5) -> Any:
        await self._measured.before_call()
        return await self._inner.recall_behavior(query, limit)

    async def recall_pattern_candidates(self, query: str, limit: int = 5) -> Any:
        await self._measured.before_call()
        return await self._inner.recall_pattern_candidates(query, limit)

    async def search_knowledge(self, query: str, limit: int = 5) -> Any:
        await self._measured.before_call()
        return await self._inner.search_knowledge(query, limit)

    async def count_memories(self, pack: Pack = "signals") -> int | None:
        await self._measured.before_call()
        return await self._inner.count_memories(pack)

    async def list_memories(self, pack: Pack = "signals", *, page_size: int = 100) -> Any:
        await self._measured.before_call()
        return await self._inner.list_memories(pack, page_size=page_size)


def held(gateways: Mapping[str, MemoryGateway], measured: Measured | None) -> dict[str, Any]:
    """The agents' gateways for the replay: each wrapped in a guided run, as they are otherwise."""
    if measured is None:
        return dict(gateways)
    return {name: HeldGateway(gateway, measured) for name, gateway in gateways.items()}


def hold_agents(measured: Measured) -> Callable[[Mapping[str, Any]], None]:
    """The hook ``replay_world`` calls with the run's channel agents: each model call (``observe``)
    first takes the run's wait. The agents stay what they are (the model statistics see them)."""

    def hold(agents: Mapping[str, Any]) -> None:
        for agent in agents.values():
            inner = agent.observe

            async def observe(view: Any, inner: Callable[[Any], Awaitable[Any]] = inner) -> Any:
                await measured.before_call()
                return await inner(view)

            agent.observe = observe

    return hold


# ----- live.py's hooks ----------------------------------------------------------------------------


def logs_beside(ledger_file: Path) -> tuple[SearchableLog, SearchableLog]:
    """The tuning log and the development log next to a ledger."""
    return SearchableLog.beside(ledger_file), SearchableLog(ledger_file.with_name(DEVELOPMENT_LOG))


def measures(seed: int, measure: bool) -> bool:
    """Whether a live run measures: every tuning run, and a development run asked to."""
    return seed in TUNING_SEEDS or measure


def check_ready(seed: int, measure: bool, ledger_file: Path) -> None:
    """Before the world: both logs readable, and for a tuning run M from a development run.
    Raises TuningRefused (or SearchableLogUnreadable) before anything is spent."""
    if not measures(seed, measure):
        return
    log, development = logs_beside(ledger_file)
    log.samples()  # readable, or SearchableLogUnreadable
    if seed in TUNING_SEEDS:
        development_m(development)
    else:
        development.samples()


async def open_measurement(
    seed: int,
    run_id: str,
    world: str,
    *,
    ledger: QuotaLedger,
    open_gateway: Callable[[str], MemoryGateway],
    packs: tuple[str, ...],
    costs: Mapping[str, int],
    clock: Callable[[], datetime],
    sleep: Callable[[float], Awaitable[None]],
    record: dict[str, Any],
) -> Measured:
    """The run's measurement, before its replay: its sample (logged as a ``sample`` line before any
    poll), and the measurement gateway, opened by ``open_gateway`` with the measurement's run id."""
    tuning_log, development = logs_beside(ledger.path)
    unmetered = ledger.unmetered & set(POLL_BUCKETS)
    balance = unreserved_balance(ledger)
    if seed in TUNING_SEEDS:
        plan = plan_tuning(tuning_log, development, packs, costs, balance, unmetered=unmetered)
        log, waits = tuning_log, Waits(tuning_log, run_id, clock=clock, sleep=sleep)
    else:
        plan = plan_development(packs, costs, balance, unmetered=unmetered)
        log, waits = development, None
    log.sample(run_id, world, plan.s, plan.m)
    gateway = open_gateway(run_id + POLL_RUN_SUFFIX)
    return Measured(run_id, log, gateway, plan, packs, waits, clock, sleep, record)


def clock_for(
    dry_run: bool, given: VirtualClock | None
) -> tuple[Callable[[], datetime], Callable[[float], Awaitable[None]]]:
    """Real time for a live run; the dry run's virtual clock otherwise (``given`` in the tests)."""
    if not dry_run:
        return _real_now, asyncio.sleep
    virtual = given or VirtualClock()
    return virtual, virtual.sleep


# ----- what the freeze reads (L3, L5, L6, L7, L10, L11, L12) -------------------------------------


def derive(ledger_file: Path, *, final: bool = False) -> dict[str, Any]:
    """What the freeze commit needs from the time-to-searchable logs next to ``ledger_file``:

    - the tuning log's report (S per run, writes and turns measured per datapack and run, polls,
      the longest time, the last wait, the settle time, late memories, the assumption);
    - S and M as frozen by the first live tuning run, and M's development run (L5, L6);
    - the settle time to freeze (L3, L11): twice the longest time-to-searchable, at least the last
      tuning wait, whole seconds (rounded up), with whether the assumption held: ``rta budget``'s
      ``settle`` reading;
    - the descriptive replication's settle time and why (L12): the frozen one if the assumption
      held, 20 minutes if it failed; ``rta budget`` then sizes the replication by the end date;
    - every run's polls per bucket as the ledger counted them (its measurement run id), to take
      out of the run's cost (``rta budget``'s ``polls_ledger``).

    ``final`` (for the freeze commit): no live tuning run can be measured any more, so no time
    measured at all means the assumption failed."""
    log, development = logs_beside(ledger_file)
    report = log.report(final=final)
    polls = _polls_ledger(ledger_file, (log, development))
    samples = log.samples()
    failed = report["assumption_failed"]
    settle = report["settle_seconds"]
    frozen_settle = None if settle is None else max(1, math.ceil(settle))
    try:
        m_dev: dict[str, Any] | None = dict(zip(("m", "run"), development_m(development), strict=True))
    except TuningRefused:
        m_dev = None
    if failed:
        replication = {
            "seconds": FALLBACK_SETTLE_SECONDS,
            "why": "the settle-time assumption failed in tuning",
        }
    elif frozen_settle is None:
        replication = {"seconds": None, "why": "nothing measured or waited yet"}
    else:
        replication = {"seconds": frozen_settle, "why": "the frozen settle time (the assumption held)"}
    return {
        "tuning": report,
        "frozen": {"s": samples[0]["s"], "m": samples[0]["m"], "run": samples[0]["run"]} if samples else None,
        "development_m": m_dev,
        "settle": None
        if frozen_settle is None
        else {"seconds": frozen_settle, "assumption_held": not failed},
        "replication_settle": replication,
        "polls_ledger": polls,
    }


def _polls_ledger(ledger_file: Path, logs: Iterable[SearchableLog]) -> dict[str, dict[str, int]]:
    """Every run's polls per bucket as the ledger counted them (its measurement run id). The
    ledger is read from a copy, so reading it writes nothing next to it (no lock file, and a
    torn last line is never cut off in the original). Refused when the ledger holds fewer polls
    in a bucket than the log shows were sent and metered: the ledger is missing, or not the one
    the runs used, and its counts would understate the polls."""
    with tempfile.TemporaryDirectory(prefix="rta-searchable-") as folder:
        copy = Path(folder) / ledger_file.name
        if ledger_file.exists():
            shutil.copyfile(ledger_file, copy)
        polls: dict[str, dict[str, int]] = {}
        for log in logs:
            sent: dict[str, dict[str, int]] = {}
            for (run, tool), n in log.sent_metered().items():
                bucket = TOOL_BUCKETS[tool]
                sent.setdefault(run, {}).setdefault(bucket, 0)
                sent[run][bucket] += n
            for sample in log.samples():
                run = sample["run"]
                counted = QuotaLedger(copy, run_id=run + POLL_RUN_SUFFIX)
                polls[run] = {b: n for b in counted.monthly_caps if (n := counted.used_in_run(b))}
                short = [b for b, n in sent.get(run, {}).items() if polls[run].get(b, 0) < n]
                if short:
                    raise TuningRefused(
                        f"the quota ledger holds fewer polls of {run} than its log shows were sent and"
                        f" metered ({', '.join(sorted(short))}): read the ledger the runs used"
                    )
    return polls
