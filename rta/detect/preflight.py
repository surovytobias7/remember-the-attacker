"""Whether a live run could run now, checked right before it starts (docs/live-runs.md, "Ready to
start").

Once a live run is in the live-run log, a fault that was there all along costs it: a run whose new
datapacks cannot be made is never repeated, and a run that fails at its first model call is repeated
at once, into the same fault. A reported world has one run and one repeat, so such a fault would lose
the world although nothing is wrong with it. :func:`check` therefore meets those faults first, before
a run is logged and before anything is spent:

- the write index can be read, and the run's folder can be written;
- the development datapacks that route ``datapack_create`` served no run;
- the model client is ready: its isolated configuration is restored, the installed CLI and the code
  match the pin, and the pinned model answers one small call with no case in it, under the retry
  schedule every model call has. The call is no part of the run: it goes past the client's answer
  cache and its run records, and only the model-call log keeps it (scope :data:`SCOPE`);
- Meko answers and takes the key: a set-up gateway opens a conversation in the signals development
  datapack, as the run's own set-up will. It is not metered and stores nothing in a datapack.

Any of them failing refuses the start (``LiveRunRefused``, fixed text). The live path calls it before
a world's run and again before its repeat; a repeat refused here has not started, so the next start
of the world, before any other live run, is still that repeat.

``rta live check`` (:func:`report`) goes through the other refusals of a replication world ahead of
time, from files and settings alone.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rta.config import Settings
from rta.detect import model_pin
from rta.detect.agents import MODEL, SCHEMA, CaseView, case_prompt, system_prompt
from rta.detect.claude_cli import ModelRunFailed
from rta.detect.features import CHANNELS
from rta.detect.live_log import LiveLog, LiveRunRefused
from rta.freeze import REPEAT_ALLOCATIONS, FreezeRecordError, load_record
from rta.memory import Datapacks, MekoError, MemoryGateway, WriteIndex
from rta.memory.errors import LedgerCorrupt, StorageFailed
from rta.memory.factory import WRITE_INDEX

SCOPE = "rta-live-preflight"  # the model client's scope and log for the check's call
RETIRED = "the configured development datapacks served a run; they are never used again"


async def check(
    *,
    out: Path,
    log: LiveLog,
    write_index: Path,
    setup_packs: Datapacks,
    open_setup: Callable[[], MemoryGateway],
    runner: Any,
    sleep: Callable[[float], Awaitable[None]],
) -> None:
    """Refuse the start (``LiveRunRefused``) if the run would meet one of the faults above."""
    _files(out, write_index)
    refuse_retired(log, setup_packs)
    if getattr(runner, "cli", None) is not None:  # rules agents and the tests' bare runners have none
        await _model(runner, sleep)
    await _meko(open_setup)


def refuse_retired(log: LiveLog, setup_packs: Datapacks) -> None:
    if {str(setup_packs.signals), str(setup_packs.patterns)} & log.retired():
        raise LiveRunRefused(RETIRED)


def _readable(write_index: Path) -> None:
    try:
        WriteIndex(write_index).unresolved()
    except StorageFailed:
        raise LiveRunRefused("the write index cannot be read; repair it first") from None


def _files(out: Path, write_index: Path) -> None:
    _readable(write_index)
    try:
        out.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=out) as handle:
            handle.write(b"x")
    except OSError:  # its message names the path
        raise LiveRunRefused("the output folder (--out) cannot be written") from None


async def _model(client: Any, sleep: Callable[[float], Awaitable[None]]) -> None:
    try:
        client.begin_run(SCOPE)  # restores the isolated configuration and checks the pin: no call
        channel = CHANNELS[0]
        prompt = case_prompt(CaseView("preflight", channel, ()))
        for wait in (*model_pin.RETRY_WAITS_SECONDS, None):
            reply = await asyncio.to_thread(client.cli.call, system_prompt(channel), prompt, SCHEMA)
            if client.log is not None:
                at = datetime.now(UTC).isoformat(timespec="seconds")
                client.log.write(SCOPE, {"event": "preflight", "at": at, "kind": reply.kind,
                                         "detail": reply.detail, "usage": reply.usage})  # fmt: skip
            if reply.kind == "ok" and reply.model == MODEL:
                return
            if reply.kind != "transient" or wait is None:
                break
            await sleep(wait)
    except ModelRunFailed as exc:  # the pin, the isolated configuration, a CLI that does not start
        raise LiveRunRefused(f"the model client is not ready: {exc}") from None
    except OSError as exc:
        raise LiveRunRefused(f"the model client is not ready: {type(exc).__name__}") from None
    why = "wrong_model" if reply.kind == "ok" else reply.kind
    if reply.resets_at:
        why += f", resets at {datetime.fromtimestamp(reply.resets_at, UTC):%Y-%m-%d %H:%M} UTC"
    raise LiveRunRefused(
        f"the pinned model does not answer ({why}{f': {reply.detail}' if reply.detail else ''})"
    )


async def _meko(open_setup: Callable[[], MemoryGateway]) -> None:
    try:
        gateway = open_setup()
        try:
            reached = await gateway.reach()
        finally:
            await gateway.aclose()
    except MekoError as exc:
        raise LiveRunRefused(f"Meko does not answer: {exc.code or type(exc).__name__}") from None
    except (OSError, ValueError) as exc:  # the gateway could not be opened
        raise LiveRunRefused(f"the set-up gateway cannot be opened: {type(exc).__name__}") from None
    if not reached:
        raise LiveRunRefused("Meko is not called: the set-up gateway degraded")


# ----- rta live check: a replication world's other refusals, ahead of time ------------------------


@dataclass(frozen=True)
class Line:
    """One thing ``rta live check`` looked at."""

    state: str  # "ok", "later" (only the time is missing), "note" or "NO" (rta run would refuse)
    name: str
    detail: str


def report(seed: int, settings: Settings, now: datetime) -> list[Line]:
    """What ``rta run --live-confirm`` would refuse a world of the live replication for, asked of the
    same code, all at once and at any time before the run. Files and settings only: no Meko or model
    call, no record written, and safe while a live run goes on. The portal's reading, the model and
    Meko itself are left to ``rta budget reconcile`` and to :func:`check`."""
    from rta.detect import live, replication

    lines: list[Line] = []

    def look(name: str, step: Callable[[], str]) -> bool:
        try:
            lines.append(Line("ok", name, step()))
        except (LiveRunRefused, LedgerCorrupt) as exc:  # fixed text both
            lines.append(Line("NO", name, str(exc)))
        return lines[-1].state == "ok"

    try:
        record = load_record()
    except FreezeRecordError as exc:
        return [Line("NO", "freeze record", str(exc))]
    costs = {b: record.costs[b].cost if record else 0 for b in live.RUN_BUCKETS}
    options = live.LiveOptions(costs=costs, portal=dict.fromkeys(live.RUN_BUCKETS, 0), confirmed=True)
    backend = live._Backend(settings, None)
    log, world = backend.log(), live.world_key(seed, replication.MEMORY, replication.AGENTS)
    plans: list[replication.Replication] = []

    def allowed() -> str:
        live.check_live_allowed(seed, replication.MEMORY, settings, options, None)
        return f"Meko mode {settings.meko_mode.value}, the key and the development datapacks are set"

    def gate() -> str:
        first = replication.opens(record.named_month) if record else now
        plan = replication.gate(
            seed, memory=replication.MEMORY, agents=replication.AGENTS, cutoff=None, costs=costs,
            buckets=live.RUN_BUCKETS, rerun=None, measure=False, clock=lambda: first, sleep=asyncio.sleep,
            ledger=lambda: backend.ledger(pool=live.STUDY_POOL),
        )  # fmt: skip
        if plan is None:
            raise LiveRunRefused(f"seed {seed} is not a reported world")
        plans.append(plan)
        return f"τ {plan.cutoff}, settle time {plan.settle_seconds} s, and the study's reservation is held"

    def slot() -> str:
        if log.is_running():
            raise LiveRunRefused("another live run is going on this ledger; one runs at a time")
        replication.refuse_before_a_waiting_repeat(log, world, now)
        found = log.slot(world)
        if found.repeat_of is not None and len(replication.repeats(log.runs())) >= REPEAT_ALLOCATIONS:
            raise LiveRunRefused("the reported runs had their two repeats: this world's is not run")
        return "its first run" if found.repeat_of is None else f"the one repeat of {found.repeat_of}"

    def files() -> str:
        packs = backend.setup_datapacks()
        refuse_retired(log, packs)
        _readable(backend.ledger_file.with_name(WRITE_INDEX))
        return "the development datapacks served no run, and the write index can be read"

    ready = look("settings", allowed)
    look("freeze record", gate)
    look("live-run log", slot)
    if ready:
        look("files", files)
    if record is not None:
        unmetered = {tool for tool, metered in record.poll.portal_meters.items() if not metered}
        if live.load_metering().unmetered() != unmetered:
            lines.append(Line("note", "metering", "RTA_MEKO_METER_* differ from the freeze record"))
    if plans:
        plan = replace(plans[0], clock=lambda: now)
        first = replication.opens(plan.named_month)

        def balance() -> str:
            plan.check_time()
            left = live._check_balance(backend, plan.allocation, live.STUDY_POOL)
            return ", ".join(f"{b} {n} left, {plan.allocation[b]} needed" for b, n in left.items())

        if now < first:
            lines.append(
                Line("later", "time and balance", f"it may start from {first:%Y-%m-%d %H:%M} UTC on")
            )
        else:
            look("time and balance", balance)
    return lines
