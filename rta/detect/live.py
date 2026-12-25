"""Memory-on arms on live Meko, and the same path as a dry run on FakeMeko (docs/live-runs.md).

Items L1, L2, W5, F4, F8, F9, B3, B6, B11 and G11 of docs/tuning-freeze.md, under the evaluation
protocol's "What each arm sees" (State), "Live runs call the model one call at a time", "Runs and
reruns" and "How many worlds run live" (steps 2, 3 and 7). One world goes like this:

1. **Refusals first** (nothing is created or spent): the live-run log says what this run is (the
   first run of the world, its one repeat, or a declared rerun; ``rta.detect.live_log``); the
   month's balance must hold the run's full allocation in every bucket (a repeat gets a full
   allocation or none); and, right before the run and before its repeat, the model and Meko must
   answer (``rta.detect.preflight``), so a fault that was there all along costs no run.
2. **Reconciliation** (B11): the ledger's and the owner's portal counts, per bucket, before the
   world; the ledger takes the larger. Both are logged.
3. **A new run id** and **a new datapack pair** (W5, decision 6 (a)): ``datapack_create``, routed
   through a set-up gateway on the configured development datapacks, named after the run id, and
   recorded in the live-run log at once. If they cannot be made, the run is not started and is
   not repeated.
4. **The run's gateways**, one per agent, on the new pair, each with the run's allocation as its
   per-run caps (B3, ``allocation_for``) and the run's traffic pool (B6: ``study`` for a reported
   world's run, which may draw on the study's reservation; none for tuning and development).
5. **Probes** (L2): the fixed probe searches must return no hit and each datapack's memory count
   must be zero; they are metered against the run's allocation. Anything else fails the run.
6. **The replay**, with the model called one call at a time and no prefetch (G11), and no cached
   answer (the answer cache is keyed by the new run id; the shared cache is refused).
7. **The end**: a write in doubt fails the run and its pending keys are logged (F4); a refusal by
   Meko's account cap before the run used its allocation in that bucket fails it too; every
   datapack of the run is retired whatever happened (F9). An infrastructure failure is repeated
   once, at once, with a new run id, new datapacks and no cached answer (F8, decision 7 (a)).

The dry run (``dry_run=True``) takes every step above through the same code against one FakeMeko
that meters into its own ledger, write index and live-run log in a folder of the caller's: it
spends no Meko quota and needs no Meko key (model agents, if asked for, still call the model).
Real Meko (``record`` or ``live`` mode) needs ``confirmed=True`` (``rta run --live-confirm``) and
is refused inside a test run.

A live run of a tuning world, and a development run asked to measure, is a guided run
(``rta.detect.tuning``, docs/live-tuning.md): the time-to-searchable measurement holds the replay
while it measures the run's sample, and a tuning run takes its waits before each model call or
memory read. A reported world runs live only as a world of arm C's descriptive replication after
the freeze (``rta.detect.replication``: its refusals, τ(C, live) from the record, and its settle
wait before each model call or memory read).
"""

from __future__ import annotations

import json
import os
import secrets
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from rta.config import MekoMode, Settings
from rta.detect import preflight, replication, tuning
from rta.detect.live_log import LiveLog, LiveRunRefused, Slot
from rta.detect.memory import MemoryMode
from rta.detect.pipeline import DEFAULT_CUTOFF, write_jsonl
from rta.detect.run import AGENT_NAMES, DEVELOPMENT_SEEDS, RUNNABLE_SEEDS, replay_world, run_id_for
from rta.detect.run_meta import run_fields
from rta.detect.searchable import PollRefused, SearchableLogUnreadable
from rta.memory import (
    AttemptLog,
    BudgetExceeded,
    Datapacks,
    FakeMeko,
    MekoError,
    MemoryGateway,
    QuotaLedger,
    WriteIndex,
    WritesInDoubt,
    fail_if_in_doubt,
    open_gateway,
)
from rta.memory.errors import LedgerCorrupt, StorageFailed
from rta.memory.factory import FAKE_DATAPACKS, WRITE_INDEX, datapacks_from
from rta.memory.gateway import in_doubt_of, retired_datapacks
from rta.memory.ledger import MONTHLY_CAPS, allocation_for
from rta.memory.metering import MeteringSettings
from rta.memory.pack_names import pack_prefix
from rta.seeds import BURNED_SEEDS, REPORTED_SEEDS
from rta.world import TUNING_SEEDS
from rta.world.generator import dumps_json

# live.json's status between the run's outputs and the live-run log's end line: the log decides,
# so a run whose end never reached the log is never shown completed in its folder.
UNCONFIRMED = "unconfirmed: see the live-run log"

# The buckets an arm's run meters, each with a cost (step 1) and an owner's portal reading (B11).
RUN_BUCKETS = ("turns", "memory_search", "context_search", "memory_add")
# A tool metered in each bucket, to ask the ledger whether the bucket can be spent at all.
BUCKET_TOOLS = {
    "turns": "conversation_add_message",
    "memory_search": "memory_search",
    "context_search": "context_search",
    "memory_add": "memory_add",
    "kb_search": "knowledgebase_search",
    "kb_upload": "knowledgebase_upload_document",
}
STUDY_POOL = "study"  # the traffic pool of the reported runs (step 3)
# The fixed probes (L2), frozen in the tuning freeze commit: one search per datapack the arm reads,
# with the tool and top-k the arm uses there, and the memory count of both datapacks. A fresh
# datapack must answer every search with no hit and count zero memories.
PROBE_TOP_K = 10
PROBE_QUERIES: Mapping[str, str] = {
    "signals": "account takeover signal: new device, password reset, payee added, large transfer",
    "patterns": "confirmed attack pattern: shared device, shared payee, ring of accounts",
}


class LiveRunFailed(RuntimeError):
    """A live run failed (an infrastructure failure when ``repeatable``)."""

    def __init__(self, reason: str, *, repeatable: bool, runs: list[dict[str, Any]] | None = None) -> None:
        super().__init__(reason)
        self.runs = runs or []  # the world's runs in this command: id, reason, folder, files written
        self.reason = reason
        self.repeatable = repeatable


@dataclass(frozen=True)
class LiveOptions:
    """What the owner gives a live run."""

    costs: Mapping[str, int]  # per bucket: the cost of step 1 (or the plan's estimate before it)
    portal: Mapping[str, int] | None  # the owner's portal reading per bucket (None in a dry run)
    confirmed: bool = False  # --live-confirm
    dry_run: bool = False
    rerun: str | None = None  # the reason of a declared rerun
    dry_dir: Path | None = None  # where a dry run keeps its ledger, write index and log
    measure: bool = False  # --measure-searchable: a development run measures time-to-searchable (L5)
    clock: Any = None  # the dry run's VirtualClock (the tests'); a live run keeps real time


@dataclass
class _Backend:
    """Where a run's gateways come from: real Meko through ``open_gateway``, or one FakeMeko
    metering into a private ledger (the dry run). Everything else is the same code."""

    settings: Settings
    dry_dir: Path | None
    fake: FakeMeko | None = None
    attempts: AttemptLog = field(default_factory=AttemptLog)

    @property
    def ledger_file(self) -> Path:
        return self.dry_dir / "ledger.jsonl" if self.dry_dir else self.settings.ledger_file

    def ledger(self, **kwargs: Any) -> QuotaLedger:
        return QuotaLedger(self.ledger_file, unmetered=load_metering().unmetered(), **kwargs)

    def log(self) -> LiveLog:
        return LiveLog.beside(self.ledger_file)

    def setup_datapacks(self) -> Datapacks:
        if self.dry_dir is not None:
            return FAKE_DATAPACKS
        packs = datapacks_from(self.settings)
        if packs is None:  # pragma: no cover - missing_for_mode refuses first
            raise LiveRunRefused("live runs need the development datapacks to make new ones")
        return packs

    def open(
        self,
        agent_id: str,
        run_id: str,
        datapacks: Datapacks,
        *,
        run_caps: Mapping[str, int] | None = None,
        pool: str | None = None,
    ) -> MemoryGateway:
        if self.dry_dir is not None:
            if self.fake is None:
                self.fake = FakeMeko(spends_quota=True)
            gateway = MemoryGateway(
                self.fake, datapacks, agent_id=agent_id, run_id=run_id,
                ledger=self.ledger(run_caps=dict(run_caps or {}), run_id=run_id, pool=pool),
                throttle=_NoWait(), writes=WriteIndex(self.dry_dir / WRITE_INDEX), attempt_log=self.attempts,
            )  # fmt: skip
            return gateway
        settings = self.settings.model_copy(
            update={"datapack_signals": datapacks.signals, "datapack_patterns": datapacks.patterns}
        )
        gateway = open_gateway(
            settings, agent_id=agent_id, run_id=run_id, run_caps=run_caps, pool=pool, metering=load_metering()
        )
        gateway.attempt_log = self.attempts  # one attempt log per run, kept with it
        return gateway


class _NoWait:
    """The dry run's throttle: FakeMeko has no rate limit to keep under."""

    async def acquire(self) -> None:
        return None


def load_metering() -> MeteringSettings:
    from rta.config import load

    return load(MeteringSettings)


def new_run_id(seed: int, memory: str, agents: str, *, clock: Any = None) -> str:
    """A run id no run had (W5): the arm's id, the UTC start and a random suffix."""
    now = (clock or (lambda: datetime.now(UTC)))()
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{run_id_for(seed, memory, agents)}-{stamp}-{secrets.token_hex(3)}"


def world_key(seed: int, memory: str, agents: str) -> str:
    """The arm, backend and world a run belongs to, for the one-repeat rule."""
    return f"seed-{seed}/memory-{MemoryMode(memory).value}/{agents}/live"


def pool_for(seed: int) -> str | None:
    """The study's pool for a reported world, none for tuning and development worlds. Any other
    seed, the burned seed 2 included, is no world a live run may use: ``ValueError``."""
    if seed in RUNNABLE_SEEDS:
        return None
    if seed in REPORTED_SEEDS:
        return STUDY_POOL
    raise ValueError(f"seed {seed} is neither a tuning, a development nor a reported world")


def check_live_allowed(seed: int, memory: str, settings: Settings, options: LiveOptions, runner: Any) -> None:
    """Every refusal that needs no Meko call and no file (LiveRunRefused, fixed text)."""
    replication.refuse_dry_run(seed, options.dry_run)  # no dry run of seeds 2-22 (14 Dec 2026)
    if MemoryMode(memory) is MemoryMode.OFF:
        raise LiveRunRefused("--memory off makes no Meko call; it needs no live run")
    if options.dry_run:
        if options.dry_dir is None:
            raise LiveRunRefused("a dry run needs its own folder")
    else:
        if settings.meko_mode not in (MekoMode.RECORD, MekoMode.LIVE):
            raise LiveRunRefused("a live run needs RTA_MEKO_MODE=record or live (or use the dry run)")
        if os.environ.get("PYTEST_CURRENT_TEST"):
            raise LiveRunRefused("live Meko is never called from the tests; use the dry run")
        if not options.confirmed:
            raise LiveRunRefused(
                "a live run spends Meko quota: confirm it with --live-confirm, or try it with --live-dry-run"
            )
        missing = settings.missing_for_mode()
        if missing:
            raise LiveRunRefused(f"a live run needs: {', '.join(missing)}")
        if options.clock is not None:
            raise LiveRunRefused("a live run keeps real time: a clock is for the dry run only")
        missing_portal = [b for b in RUN_BUCKETS if options.portal is None or b not in options.portal]
        if missing_portal:
            raise LiveRunRefused(
                f"enter the portal's counts before the world (--portal BUCKET=N): {', '.join(missing_portal)}"
            )
    if seed in BURNED_SEEDS:
        raise LiveRunRefused(f"seed {seed} is burned: it never runs, before or after the freeze")
    if seed not in (*TUNING_SEEDS, *DEVELOPMENT_SEEDS, *REPORTED_SEEDS):
        raise LiveRunRefused(  # a reported seed: rta.detect.replication.gate decides
            "only the tuning seeds 0-1, the development seeds 100-119 and, after the freeze, the live"
            " replication's reported worlds run live"
        )
    missing_costs = [b for b in RUN_BUCKETS if b not in options.costs]
    if missing_costs:
        raise LiveRunRefused(
            f"a live run needs a cost per bucket (--cost BUCKET=N): {', '.join(missing_costs)}"
        )
    if runner is not None and not callable(runner):
        if getattr(runner, "parallel", 1) != 1:
            raise LiveRunRefused("live runs call the model one call at a time: the client needs parallel 1")
        if getattr(runner, "cache_mode", "run") == "shared":
            raise LiveRunRefused(
                "a live run starts with no cached answers: the shared answer cache is refused"
            )


def _check_balance(backend: _Backend, allocation: Mapping[str, int], pool: str | None) -> dict[str, int]:
    """The month's balance this run may spend, per bucket; refused unless it holds the run's full
    allocation in every bucket (a repeat gets a full allocation or none, "Runs and reruns")."""
    ledger = backend.ledger(pool=pool)
    available = {}
    for bucket, calls in allocation.items():
        cap = ledger.monthly_caps.get(bucket)
        if cap is None or not calls:
            continue
        try:
            ledger.check(BUCKET_TOOLS[bucket])  # Meko said it is used up, or the ledger is unreadable
        except BudgetExceeded as exc:
            if exc.scope in ("meko", "corrupt"):
                raise LiveRunRefused(
                    f"{bucket} cannot be spent this month ({exc}): the run is not started"
                ) from None
        available[bucket] = cap - ledger.used(bucket) - ledger.held(bucket)
        if available[bucket] < calls:
            raise LiveRunRefused(
                f"the month's balance in {bucket} ({max(0, available[bucket])}) is below the run's"
                f" allocation ({calls}): the run is not started"
            )
    return available


def reconcile(backend: _Backend, portal: Mapping[str, int] | None) -> dict[str, dict[str, Any]]:
    """B11: the ledger's and the portal's counts per bucket before a live world, both logged; the
    ledger takes the larger. A dry run has no portal: its reading is the ledger's own count."""
    # Every reading is checked before the first is written: a bad one must leave the ledger as it was.
    for bucket, reading in (portal or {}).items():
        if bucket not in MONTHLY_CAPS:
            raise LiveRunRefused(f"not a metered bucket: {bucket}")
        if type(reading) is not int or reading < 0:
            raise LiveRunRefused(f"a portal reading is a whole number of calls, 0 or more: {bucket}")
    ledger = backend.ledger()
    out: dict[str, dict[str, Any]] = {}
    for bucket in RUN_BUCKETS:
        reading = None if portal is None else portal.get(bucket)
        if reading is None:
            out[bucket] = {"ledger": ledger.used(bucket), "portal": None, "added": 0}
        else:
            out[bucket] = dict(ledger.reconcile(bucket, reading))
    for bucket, reading in (portal or {}).items():
        if bucket not in RUN_BUCKETS:
            out[bucket] = dict(ledger.reconcile(bucket, reading))
    return out


async def probe(
    gateway: MemoryGateway,
    packs: tuple[str, ...] = ("signals", "patterns"),
    results: dict[str, Any] | None = None,
    keep: Callable[[Mapping[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """L2: the fixed probe searches (no hit allowed) and the memory counts (zero required) of each
    of the run's datapacks (``packs``: both for arm C's shape, the signals datapack alone for arm
    B's), through the run's own gateway, so they count against its allocation. Every result is
    put into ``results`` as it comes, and handed to ``keep`` (the live-run log) at once, so a failed
    probe's results are kept with the run, and a process that dies does not lose them. Raises
    LiveRunFailed (repeatable) when a probe fails; returns the results otherwise."""
    results = {} if results is None else results
    keep = keep or (lambda _: None)
    recalls = []
    counts: dict[str, int | None] = {}
    try:
        for pack in packs:
            if pack == "signals":
                tool, found = (
                    "memory_search",
                    await gateway.recall_behavior(PROBE_QUERIES["signals"], limit=PROBE_TOP_K),
                )
            else:
                tool, found = (
                    "context_search",
                    await gateway.recall_pattern_candidates(PROBE_QUERIES["patterns"], limit=PROBE_TOP_K),
                )
            recalls.append(found)
            results[tool] = {"datapack": pack, "top_k": PROBE_TOP_K, "hits": len(found.hits),
                             "degraded": found.degraded}  # fmt: skip
            keep(results)
        results["memory_count"] = counts
        for pack in packs:
            counts[pack] = await gateway.count_memories(pack)  # type: ignore[arg-type]
            keep(results)
    except MekoError as exc:
        results["error"] = exc.code or type(exc).__name__
        keep(results)
        raise LiveRunFailed(
            f"failed probe: Meko error {exc.code or type(exc).__name__}", repeatable=True
        ) from None
    if any(found.degraded for found in recalls) or None in counts.values():
        raise LiveRunFailed("failed probe: the gateway degraded", repeatable=True)
    if any(found.hits for found in recalls):
        raise LiveRunFailed("failed probe: a search of a new datapack returned a hit", repeatable=True)
    if any(counts.values()):
        raise LiveRunFailed("failed probe: a new datapack holds memories", repeatable=True)
    return results


def _account_cap_refusals(gateways: Mapping[str, MemoryGateway], ledger: QuotaLedger,
                          allocation: Mapping[str, int]) -> list[dict[str, Any]]:  # fmt: skip
    """Refusals by Meko's own quota (account cap) before the run used its allocation in that
    bucket: an infrastructure failure, not a quota degradation (step 7)."""
    found = []
    for name, gateway in gateways.items():
        for refusal in gateway.degradations:
            # Meko's own refusal, or the ledger refusing a bucket Meko already reported used up.
            by_meko = refusal.reason.startswith(("meko:", "ledger: meko budget"))
            if not by_meko or refusal.bucket is None:
                continue
            used = ledger.used_in_run(refusal.bucket)
            if used < allocation.get(refusal.bucket, 0):
                found.append({"agent": name, "bucket": refusal.bucket, "used_in_run": used})
    return found


def _degradations(gateways: Mapping[str, MemoryGateway]) -> list[dict[str, Any]]:
    return [
        {"agent": name, "reason": d.reason, "tool": d.tool, "bucket": d.bucket, "at": d.at.isoformat()}
        for name, gateway in gateways.items()
        for d in gateway.degradations
    ]


async def run_live_world(
    seed: int,
    out: Path,
    options: LiveOptions,
    *,
    memory: str = "patterns",
    agents: Literal["rules", "model"] = "rules",
    cutoff: int | None = None,
    settings: Settings | None = None,
    runner: Any = None,
) -> dict[str, Any]:
    """One world on live Meko (or the dry run), with at most one repeat at once after an
    infrastructure failure. Returns the last run's summary, with ``"runs"`` listing every run of
    this call (the failed one and its repeat). Raises LiveRunRefused before anything is spent, or
    LiveRunFailed when the world has no complete run (its runs are logged)."""
    settings = settings or Settings()
    check_live_allowed(seed, memory, settings, options, runner)
    backend = _Backend(settings, options.dry_dir if options.dry_run else None)
    clock, sleep = tuning.clock_for(options.dry_run, options.clock)  # one clock for every check
    reported = replication.gate(  # None unless a reported seed: the replication's checks (step 6)
        seed, memory=memory, agents=agents, cutoff=cutoff, costs=options.costs, buckets=RUN_BUCKETS,
        rerun=options.rerun, measure=options.measure, ledger=lambda: backend.ledger(pool=STUDY_POOL),
        clock=clock, sleep=sleep,
    )  # fmt: skip
    cutoff = reported.cutoff if reported else cutoff
    try:  # a guided run (docs/live-tuning.md): its logs readable, and M for a tuning run
        tuning.check_ready(seed, options.measure, backend.ledger_file)
    except (tuning.TuningRefused, SearchableLogUnreadable) as exc:  # fixed text, safe to show
        raise LiveRunRefused(str(exc)) from None
    allocation = allocation_for({b: options.costs[b] for b in RUN_BUCKETS})
    pool = pool_for(seed)
    world = world_key(seed, memory, agents)
    log = backend.log()
    # One live world at a time per ledger, its repeat included (see LiveLog.running).
    with log.running():
        replication.refuse_before_a_waiting_repeat(log, world, clock())
        slot = log.slot(world, rerun=options.rerun)
        # Reconciled first, so the balance check sees what the portal says was spent.
        try:
            reconciliation = reconcile(backend, options.portal)
        except LedgerCorrupt as exc:  # its message is fixed text, safe to show
            raise LiveRunRefused(f"the quota ledger cannot be reconciled: {exc}") from None
        if slot.repeat_of is not None:
            _check_repeat_allocation(log, slot.repeat_of, allocation)
            if reported is not None:  # at most two repeats of reported runs in all
                reported.check_repeat(log, slot.repeat_of)
        try:
            _check_balance(backend, allocation, pool)
        except LiveRunRefused as exc:
            if slot.repeat_of is not None:  # the protocol: no full allocation, no repeat, ever
                log.no_repeat(slot.repeat_of, str(exc))
            raise

        async def ready() -> None:  # before the run, and again before its repeat
            await _ready(seed, memory, agents, out, backend, log, runner)

        await ready()
        if reported is not None:  # the model's retries and waits can take long
            reported.check_time()
        return await _world(seed, out, backend, log, slot, world, allocation, pool, reconciliation,
                            ready, memory=memory, agents=agents, cutoff=cutoff, runner=runner,
                            options=options, reported=reported)  # fmt: skip


async def _ready(seed: int, memory: str, agents: str, out: Path, backend: _Backend, log: LiveLog,
                 runner: Any) -> None:  # fmt: skip
    """Refuse a start (nothing is logged) unless the model and Meko answer (``rta.detect.preflight``)."""
    packs = backend.setup_datapacks()
    run_id = f"{new_run_id(seed, memory, agents)}-preflight"  # its own: the run's id is not made yet
    await preflight.check(
        scope=run_id, out=out, log=log, write_index=backend.ledger_file.with_name(WRITE_INDEX),
        setup_packs=packs, open_setup=lambda: backend.open("rta-setup", run_id, packs), runner=runner,
    )  # fmt: skip


async def connect(seed: int, out: Path, settings: Settings, runner: Any) -> None:
    """``rta live check --connect``: the checks made right before arm C's live run of ``seed``, made
    for real with no run after them (``LiveRunRefused`` if one fails). Not while a live run goes on:
    restoring the model client's configuration would pull it from under that run."""
    portal = dict.fromkeys(RUN_BUCKETS, 0)  # no reading is needed: nothing metered is called
    options = LiveOptions(costs=portal, portal=portal, confirmed=True)
    check_live_allowed(seed, replication.MEMORY, settings, options, runner)
    backend = _Backend(settings, None)
    log = backend.log()
    with log.running():
        await _ready(seed, replication.MEMORY, replication.AGENTS, out, backend, log, runner)


def _check_repeat_allocation(log: LiveLog, failed: str, allocation: Mapping[str, int]) -> None:
    """A repeat has the failed run's allocation ("How many worlds run live", step 2: fixed per
    world), so a later command that starts it must give the same costs. A different one is refused
    before the balance check, and logs nothing: the repeat is still there for the right costs."""
    logged = next((run.allocation for run in log.runs() if run.run_id == failed), None)
    if logged is None:
        raise LiveRunRefused(f"the live-run log holds no allocation for {failed}, so its repeat cannot start")
    if dict(logged) != dict(allocation):
        given = ", ".join(f"{b} {allocation.get(b)}" for b in sorted(logged))
        wanted = ", ".join(f"{b} {logged[b]}" for b in sorted(logged))
        raise LiveRunRefused(
            f"the repeat of {failed} needs its allocation ({wanted}), not {given}:"
            " give the failed run's --cost"
        )


async def _world(
    seed: int,
    out: Path,
    backend: _Backend,
    log: LiveLog,
    slot: Slot,
    world: str,
    allocation: Mapping[str, int],
    pool: str | None,
    reconciliation: Mapping[str, Any],
    ready: Callable[[], Awaitable[None]],
    **run: Any,
) -> dict[str, Any]:
    """A world's run and, after an infrastructure failure, its one repeat at once."""
    runs: list[dict[str, Any]] = []
    while True:
        record = await _one_run(seed, out, backend, slot, world, allocation, pool, reconciliation, **run)
        runs.append({
            **{k: record[k] for k in ("run_id", "status", "reason", "repeat_of", "directory")},
            "outputs_written": record.get("outputs_written", True),
        })  # fmt: skip
        if record["status"] == "completed":
            return {**record, "runs": runs}
        if not record["repeatable"] or slot.repeat_of is not None:
            raise LiveRunFailed(f"{record['reason']} (runs: {', '.join(r['run_id'] for r in runs)})",
                                repeatable=False, runs=runs)  # fmt: skip
        # The one repeat, at once: the log must agree (it checks under its lock again), and the
        # month must still hold a full allocation; the reconciliation before the world stands.
        try:
            if run["reported"] is not None:  # no repeat starts from the end date on (step 6)
                run["reported"].check_time()
            slot = log.slot(world)
            if run["reported"] is not None:  # at most two repeats of reported runs in all
                run["reported"].check_repeat(log, record["run_id"])
        except LiveRunRefused as exc:
            raise LiveRunFailed(
                f"{record['reason']}; not repeated: {exc}", repeatable=False, runs=runs
            ) from None
        try:
            _check_balance(backend, allocation, pool)
        except LiveRunRefused as exc:
            # The protocol: without a full allocation the run is not repeated and its pair is
            # missing. Logged, so no later command runs the repeat when the balance recovers.
            log.no_repeat(record["run_id"], str(exc))
            raise LiveRunFailed(
                f"{record['reason']}; not repeated: {exc}", repeatable=False, runs=runs
            ) from None
        try:
            await ready()
        except LiveRunRefused as exc:  # nothing is logged, so the world's next start is the repeat
            raise LiveRunFailed(
                f"{record['reason']}; its repeat has not started and is still to run: {exc}. Once that is"
                " fixed, start the world again, before any other live run",
                repeatable=False, runs=runs,
            ) from None  # fmt: skip
        try:
            if run["reported"] is not None:  # again: the checks can wait for the model
                run["reported"].check_time()
        except LiveRunRefused as exc:
            raise LiveRunFailed(
                f"{record['reason']}; not repeated: {exc}", repeatable=False, runs=runs
            ) from None


async def _one_run(
    seed: int,
    out: Path,
    backend: _Backend,
    slot: Slot,
    world: str,
    allocation: Mapping[str, int],
    pool: str | None,
    reconciliation: Mapping[str, Any],
    *,
    memory: str,
    agents: Literal["rules", "model"],
    cutoff: int | None,
    runner: Any,
    options: LiveOptions,
    reported: replication.Replication | None = None,
) -> dict[str, Any]:
    run_id = new_run_id(seed, memory, agents)
    prefix = pack_prefix(run_id)
    log = backend.log()
    backend.attempts = AttemptLog()
    # B11: the reconciliation (both counts per bucket) is in the start line, on disk before
    # anything is made or spent, so a process that dies later cannot lose it.
    log.start(run_id, world, slot, extra={
        "seed": seed, "datapack_prefix": prefix, "dry_run": backend.dry_dir is not None,
        "pool": pool, "allocation": dict(allocation), "reconciliation": dict(reconciliation),
        **({"replication": reported.as_record()} if reported else {}),
    })  # fmt: skip
    directory = out / run_id
    record: dict[str, Any] = {
        "run_id": run_id, "seed": seed, "memory": memory, "agents": agents,
        "backend": "fake-dry-run" if backend.dry_dir is not None else backend.settings.meko_mode.value,
        "repeat_of": slot.repeat_of, "rerun": slot.rerun, "pool": pool, "allocation": dict(allocation),
        "reconciliation": dict(reconciliation), "directory": str(directory),
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
    }  # fmt: skip
    hold = _settle(reported, record)  # a reported run's settle wait, else None
    gateways: dict[str, MemoryGateway] = {}
    datapacks: Datapacks | None = None
    handed = False
    measured: tuning.Measured | None = None
    try:
        packs = _packs_of(memory)
        datapacks = await _new_datapacks(backend, run_id, prefix, log, packs, record)
        for name in AGENT_NAMES:
            gateways[name] = backend.open(f"rta-{name}", run_id, datapacks, run_caps=allocation, pool=pool)
        record["probes"] = {}
        await probe(gateways["decider"], packs, record["probes"], keep=lambda r: log.probes(run_id, r))
        # The model is called one call at a time and nothing is prefetched (G11): replay_world
        # asks each agent in turn, and check_live_allowed refused a parallel client. From here
        # replay_world owns the gateways and closes them.
        if tuning.measures(seed, options.measure):  # a guided run (docs/live-tuning.md)
            measured = await _measurement(seed, run_id, world, backend, datapacks, packs, options, record)
        hold = measured or hold
        handed = True
        replay_start = time.perf_counter()
        world_data, result = await replay_world(
            seed, memory=memory, agents=agents, cutoff=cutoff, settings=backend.settings, runner=runner,
            run_id=run_id, gateways=tuning.held(gateways, hold),  # type: ignore[arg-type]
            on_agents=tuning.hold_agents(hold) if hold else None,  # type: ignore[arg-type]
        )  # fmt: skip
        seconds = time.perf_counter() - replay_start
        if measured is not None:
            await measured.finish()
        fail_if_in_doubt(gateways.values())
        if reported is not None:  # a replication run that reached the end date is incomplete
            reported.check_end()
        refused = _account_cap_refusals(gateways, backend.ledger(run_id=run_id), allocation)
        if refused:
            record["account_cap_refusals"] = refused
            raise LiveRunFailed("refused by Meko's account cap before the run's allocation was used",
                                repeatable=True)  # fmt: skip
        # Writing the run's outputs is part of the run: if it fails, the run failed (and is
        # repeated at once like any other crash).
        record["degradations"] = _degradations(gateways)
        record["used_in_run"] = _used(backend, run_id)
        # Provisional until the live-run log, which decides, holds the run's end (below).
        record["status"], record["reason"], record["repeatable"] = UNCONFIRMED, None, False
        _write_outputs(directory, record, world_data, result, cutoff, backend, seconds)
    except WritesInDoubt as exc:
        pending = [asdict(doubt) for doubt in exc.pending]
        return _failed(record, log, gateways, backend, "a memory write in doubt", True, pending)
    except LiveRunFailed as exc:
        return _failed(record, log, gateways, backend, exc.reason, exc.repeatable, [])
    except PollRefused:  # before the cutoff: an infrastructure failure, repeated like the others
        reason = "a time-to-searchable poll was refused or degraded the gateway"
        return _failed(record, log, gateways, backend, reason, True, [])
    except LiveRunRefused as exc:  # datapacks that could not be made, or not new: never repeated
        return _failed(record, log, gateways, backend, str(exc), False, [])
    except MekoError as exc:  # a call whose retries ran out
        reason = f"a Meko call failed: {exc.code or type(exc).__name__}"
        return _failed(record, log, gateways, backend, reason, True, [])
    except Exception as exc:
        from rta.detect.claude_cli import ModelRunFailed

        if isinstance(exc, ModelRunFailed):
            return _failed(
                record, log, gateways, backend, f"model run failed: {_model_reason(exc)}", True, []
            )
        # A crash inside the process: an infrastructure failure, repeated at once like the others.
        return _failed(record, log, gateways, backend, f"crash: {type(exc).__name__}", True, [])
    except BaseException as exc:
        # Interrupted (Ctrl-C, a cancellation): logged as failed and raised; nothing runs on, and
        # the world's next start is its repeat, as after a process that died.
        _failed(record, log, gateways, backend, f"interrupted: {type(exc).__name__}", True, [])
        raise
    finally:
        if not handed:
            for gateway in gateways.values():
                await gateway.aclose()
        if measured is not None:
            await measured.gateway.aclose()
    # Outside the run's handlers: if the log cannot be written, the run stays unfinished in it, and
    # the world's next start is its repeat (the log fails closed rather than record two ends).
    log.end(run_id, "completed")
    record["status"] = "completed"
    try:  # live.json says completed only once the log does; if this fails it stays unconfirmed
        (directory / "live.json").write_bytes(dumps_json(record))
    except OSError:
        record["live_json_confirmed"] = False
    return record


async def _measurement(
    seed: int,
    run_id: str,
    world: str,
    backend: _Backend,
    datapacks: Datapacks,
    packs: tuple[str, ...],
    options: LiveOptions,
    record: dict[str, Any],
) -> tuning.Measured:
    """A guided run's measurement (docs/live-tuning.md), with a measurement gateway of its own on
    the run's datapacks: its own run id and attempt log, and no allocation of the run."""

    def open_polls(poll_run_id: str) -> MemoryGateway:
        gateway = backend.open("rta-searchable", poll_run_id, datapacks)
        gateway.attempt_log = AttemptLog()  # its polls are in the time-to-searchable log
        return gateway

    clock, sleep = tuning.clock_for(backend.dry_dir is not None, options.clock)
    record["searchable"] = {}
    return await tuning.open_measurement(
        seed, run_id, world, ledger=backend.ledger(), open_gateway=open_polls, packs=packs,
        costs={b: options.costs[b] for b in RUN_BUCKETS}, clock=clock, sleep=sleep,
        record=record["searchable"],
    )  # fmt: skip


def _settle(
    reported: replication.Replication | None, record: dict[str, Any]
) -> replication.SettleWaits | None:
    """A reported run's settle wait (``rta.detect.replication``), kept in ``live.json``."""
    if reported is None:
        return None
    record["replication"] = reported.as_record()
    return replication.SettleWaits(reported, record["replication"])


def _packs_of(memory: str) -> tuple[str, ...]:
    """The datapacks an arm uses ("State": one new datapack for each): arm C's shape both, arm B's
    the signals datapack only, since signals memory never calls the patterns datapack."""
    return ("signals", "patterns") if MemoryMode(memory) is MemoryMode.PATTERNS else ("signals",)


async def _new_datapacks(
    backend: _Backend, run_id: str, prefix: str, log: LiveLog, packs: tuple[str, ...], record: dict[str, Any]
) -> Datapacks:
    """New datapacks, one for each that the arm uses (``packs``; :func:`make_datapacks`). A datapack that is
    not in ``packs`` (the patterns one of signals memory, which never calls it) gets a placeholder id in its
    slot, derived from the run id and never created."""
    slots = ("signals", "patterns")
    made = await make_datapacks(backend, run_id, prefix, log, packs, record, slots)
    for pack in slots:
        made.setdefault(pack, uuid.uuid5(uuid.NAMESPACE_URL, f"rta-unused-{pack}/{run_id}"))
    return Datapacks(made["signals"], made["patterns"])


async def make_datapacks(
    backend: _Backend, run_id: str, prefix: str, log: LiveLog, packs: tuple[str, ...], record: dict[str, Any],
    slots: tuple[str, ...] = (),
) -> dict[str, UUID]:  # fmt: skip
    """One new datapack for each of ``packs``, made with ``datapack_create`` through a set-up gateway on the
    development datapacks. Each is checked and logged as soon as Meko returns it, in one locked step (so it
    is retired even if the next one fails or the run dies), and shown in ``record`` at once, which also names
    the ``slots`` that stay empty."""
    setup_packs = backend.setup_datapacks()
    setup_ids = {str(setup_packs.signals), str(setup_packs.patterns)}
    preflight.refuse_retired(log, setup_packs)
    record["datapacks"] = dict.fromkeys(slots or packs)
    made: dict[str, UUID] = {}
    # Its own run id: a recording keeps one manifest of datapacks per run id, and the set-up
    # gateway's datapacks are not the run's.
    setup = backend.open("rta-setup", f"{run_id}-setup", setup_packs)
    try:
        for pack in packs:
            try:
                new = await setup.create_datapack(f"{prefix}-{pack}")
            except MekoError as exc:
                raise LiveRunRefused(
                    f"new datapacks could not be made: {exc.code or type(exc).__name__}"
                ) from None
            if new is None:
                raise LiveRunRefused("new datapacks could not be made: the set-up gateway degraded")
            record["datapacks"][pack] = str(new)
            log.add_datapack(run_id, str(new), forbidden=setup_ids)
            made[pack] = new
    finally:
        await setup.aclose()
    return made


def _used(backend: _Backend, run_id: str) -> dict[str, int]:
    ledger = backend.ledger(run_id=run_id)
    return {bucket: ledger.used_in_run(bucket) for bucket in RUN_BUCKETS}


def _failed(
    record: dict[str, Any],
    log: LiveLog,
    gateways: Mapping[str, MemoryGateway],
    backend: _Backend,
    reason: str,
    repeatable: bool,
    pending: list[dict[str, str]],
    *,
    once: bool = False,
) -> dict[str, Any]:
    """Log a failed run (F4: with its pending writes) and keep its record; its datapacks stay
    retired, those its writes in doubt touched named as such. ``once``: a run outside the study, which
    is never repeated, not even after a write in doubt."""
    try:
        if not pending:  # a failure of any kind may have left writes in doubt (F4): logged too
            pending = [asdict(doubt) for doubt in in_doubt_of(gateways.values())]
        doubt = retired_datapacks(gateways.values())
    except StorageFailed:
        # The write index cannot be read, so the run's pending writes are unknown (F4). Its end is
        # not written: the run stays unfinished, and the next live run logs it with its pending
        # writes once the index is repaired (it refuses to start until then).
        raise LiveRunFailed(
            f"{reason}; the write index cannot be read, so the run's pending writes are unknown: the"
            " run is left unfinished, and no live run starts until the write index is repaired",
            repeatable=False,
        ) from None
    if pending and "in doubt" not in reason:
        reason, repeatable = f"{reason}, with a memory write in doubt", not once
    record.update(status="failed", reason=reason, repeatable=repeatable, writes_in_doubt=pending,
                  retired_by_doubt=sorted(doubt), degradations=_degradations(gateways))  # fmt: skip
    try:
        # A run of several detectors (rta.detect.second_live) has a run id for each: their calls together.
        ids = record.get("run_ids", {"run": record["run_id"]}).values()
        used = [_used(backend, run_id) for run_id in ids]
        record["used_in_run"] = {bucket: sum(row[bucket] for row in used) for bucket in RUN_BUCKETS}
    except Exception:
        record["used_in_run"] = None
    log.end(record["run_id"], "failed", reason=reason, repeatable=repeatable, pending=pending,
            retired_by_doubt=doubt)  # fmt: skip
    # The failure, its reason and its pending keys are in the live-run log now; the run's own
    # files are kept if they can be written, and a folder that cannot be written (perhaps why
    # the run failed) must not stop its repeat.
    directory = Path(record["directory"])
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if pending:
            (directory / "writes-in-doubt.json").write_bytes(dumps_json(pending))
        (directory / "live.json").write_bytes(dumps_json(record))
        backend.attempts.write_jsonl(directory / "meko-attempts.jsonl")
    except OSError:  # StorageFailed included; its message is fixed, the path is not repeated
        record["outputs_written"] = False
    return record


# The model client's advice to start a failed run again from its cached answers is for FakeMeko
# runs; a live run's repeat gets a new run id and no cached answer, so the reason drops it.
_RESUME_ADVICE = (
    " Start it again to resume from the cached answers.",
    " (an infrastructure failure: run it again)",
)


def _model_reason(exc: BaseException) -> str:
    text = str(exc)
    for advice in _RESUME_ADVICE:
        text = text.replace(advice, "")
    return text


def _write_outputs(directory: Path, record: dict[str, Any], world: Any, result: Any, cutoff: int | None,
                   backend: _Backend, seconds: float) -> None:  # fmt: skip
    from rta.detect.model_runs import shown_score

    cut = DEFAULT_CUTOFF if cutoff is None else cutoff
    decisions = json.loads(json.dumps(result.decisions))
    write_jsonl(directory / "decisions.jsonl", decisions)
    write_jsonl(directory / "trace.jsonl", result.traces)
    backend.attempts.write_jsonl(directory / "meko-attempts.jsonl")
    # The run's identity, as run_world writes it, so rta agreement can check that it reads the run
    # it meant to (the live path runs no poisoning arm).
    meta = run_fields(memory=record["memory"], poisoning="none", cutoff=cut, seconds=seconds,
                      decisions=directory / "decisions.jsonl")  # fmt: skip
    summary = {
        "run_id": record["run_id"],
        "seed": record["seed"],
        "agents": record["agents"],
        **meta,
        "stats": result.stats,
        "score": shown_score(record["seed"], world, decisions, cut),
    }
    (directory / "summary.json").write_bytes(dumps_json(summary))
    (directory / "live.json").write_bytes(dumps_json(record))
    record["score"] = summary["score"]
    record["stats"] = result.stats
