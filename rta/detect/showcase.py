"""The live showcase: one development world on live Meko with the opt-in extras on (``rta showcase``,
docs/live-showcase.md).

The study's live runs store signals, patterns and decision turns only. The playbooks, the pattern
cards, the case files, the token-usage calls and the retrieval gaps had run on FakeMeko only before. This
module sends all of them to live Meko once, in arm C's shape (signals and confirmed patterns), with
rules agents, so that they can be seen in the Meko portal. It is a demonstration on one development
world, never a run of the study, and no result.

It goes the way of a live run (``rta.detect.live``) and uses its parts: the gateways, the quota ledger,
the live-run log and its lock, the new datapacks, the probes, the preflight, the freeze record's settle
wait before each memory read, and the failure's log line. What differs:

- **Its cost is counted first.** The same run on FakeMeko counts the calls per quota bucket
  (:func:`rehearse`), and the live run's allocation is ``allocation_for`` of those counts.
- **It cannot disturb the live replication of January** (:class:`Checks`): it is refused while another
  live run goes on or a reported world waits for its repeat, and from six hours before the named month
  until the replication's end date unless the replication's worlds are complete. A showcase started in
  December stops itself 30 minutes before the month ends. It meters into a pool of its own, so the
  ledger keeps the study's reservation from it, and it leaves the replication's datapack slots free.
- **It is never repeated on its own.** A failed run is logged and stays failed. Another one needs a
  reason (``--again``).
- **What an extra loses does not fail it.** A document that is not indexed, a case file Meko did not take,
  a gap's lookup without an answer or a gateway that stopped is listed under ``incomplete``, and the run
  then claims less. So is a database that stopped, with ``--store postgres``.

``--store postgres`` (off by default) sends the same run's exact joins, cases, decisions and pattern
registry through the event store (``rta.detect.showcase_store``), so that one run shows Meko's PostgreSQL
and Meko's memory together. The calls to Meko, the decisions and the traces are the same.

Without ``confirmed`` everything runs on FakeMeko, with a virtual clock, a ledger and a log in a
temporary folder. No model is ever called.

The refusals, the dry run and the frame of the run (:class:`Kind`, :func:`rehearse_kind`,
:func:`guarded`) know nothing of the showcase itself: ``rta.detect.library_live``,
``rta.detect.noreuse_live``, ``rta.detect.second_live`` and ``rta.detect.searchprobe_live`` run their own work
in them.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import tempfile
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from rta.config import MekoMode, Settings
from rta.detect import live, preflight, replication, tuning
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveLog, LiveRunRefused, Slot
from rta.detect.pattern_cards import CURATOR, STORED
from rta.detect.pipeline import write_jsonl
from rta.detect.run import AGENT_NAMES, DEVELOPMENT_SEEDS, replay_world
from rta.detect.score import PRE_FREEZE_WAVES
from rta.freeze import REPEAT_ALLOCATIONS, FreezeRecord, FreezeRecordError, load_record
from rta.memory import MekoError, MemoryGateway, WritesInDoubt, fail_if_in_doubt
from rta.memory.errors import LedgerCorrupt
from rta.memory.factory import WRITE_INDEX
from rta.memory.ledger import MONTHLY_CAPS, allocation_for
from rta.memory.pack_names import pack_prefix
from rta.playbooks import STATUS_POLLS
from rta.world.generator import dumps_json

if TYPE_CHECKING:
    from rta.detect.showcase_store import KeptStore

SEED = 105  # the demo's world: its case W2-05 shows a recalled pattern that counted
DATAPACK_SLOTS = 50  # Standard's datapacks, never reset (research report, the quota table)
START_BEFORE = timedelta(hours=6)  # no start this close to the replication's month
STOP_BEFORE = timedelta(minutes=30)  # and a run still going stops itself this long before it
SECONDS_PER_CALL = 1.2  # for the estimate: Meko's median answers took 0.8 to 1.5 s (research report)


@dataclass(frozen=True)
class Kind:
    """A live run outside the study: what its checks, its log lines and its records call it."""

    name: str  # its pool in the quota ledger, and the start of its world keys and run ids
    label: str  # its run ids start with it: "showcase-105"
    world: str  # its world key in the live-run log: never read as a study world's
    packs: tuple[str, ...]  # the new datapacks it makes
    about: Mapping[str, Any]  # what its start line and its record say of it
    series: tuple[str, ...] = ()  # world keys that run once each, in this order; its own is one of them
    most_datapacks: int = DATAPACK_SLOTS  # the most that the account may hold after it, if that is less


@dataclass(frozen=True)
class ShowcaseOptions:
    confirmed: bool = False  # --live-confirm: live Meko. Without it: the dry run on FakeMeko
    datapacks: int | None = None  # how many datapacks the portal shows now
    portal: Mapping[str, int] | None = None  # the portal's counts, if it shows any
    again: str | None = None  # why the showcase runs once more
    gaps: bool = True  # the retrieval gaps too (about 100 context searches more)
    clock: Any = None  # the dry run's VirtualClock (the tests')
    postgres: bool = False  # --store postgres: joins, cases, decisions and patterns in the event store


def kind_of(seed: int) -> Kind:
    """The showcase of one development world."""
    return Kind(
        "showcase", f"showcase-{seed}", f"showcase/seed-{seed}/rules/live", ("signals", "patterns"),
        {"seed": seed, "memory": "patterns", "agents": "rules", "showcase": True},
    )  # fmt: skip


@dataclass(frozen=True)
class Window:
    """When a run must be over, and its settle wait, as ``replication.SettleWaits`` reads them."""

    settle_seconds: int
    stop: datetime | None
    clock: Callable[[], datetime] = field(compare=False, repr=False)
    sleep: Callable[[float], Awaitable[None]] = field(compare=False, repr=False)

    def check_end(self) -> None:
        if self.stop is not None and self.clock() >= self.stop:
            raise LiveRunFailed(
                f"stopped at {self.stop:%Y-%m-%d %H:%M} UTC, before the live replication's month",
                repeatable=False,
            )


# ----- the refusals -------------------------------------------------------------------------------


def check_options(seed: int, settings: Settings, options: ShowcaseOptions) -> None:
    """Every refusal that reads no file (``LiveRunRefused``, fixed text)."""
    if seed not in DEVELOPMENT_SEEDS:
        raise LiveRunRefused("the showcase runs a development world only: a seed from 100 to 119")
    check_live("showcase", settings, options)


def check_live(name: str, settings: Settings, options: ShowcaseOptions) -> None:
    """Refuse ``--live-confirm`` without live settings, in the tests or with a virtual clock."""
    if not options.confirmed:
        return
    if settings.meko_mode is not MekoMode.LIVE:  # an upload cannot be recorded
        raise LiveRunRefused(f"--live-confirm needs RTA_MEKO_MODE=live (without it, the {name} is a dry run)")
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise LiveRunRefused("live Meko is never called from the tests")
    missing = settings.missing_for_mode()
    if missing:
        raise LiveRunRefused(f"the live {name} needs: {', '.join(missing)}")
    if options.clock is not None:
        raise LiveRunRefused("a live run keeps real time: a clock is for the dry run only")


def _record() -> FreezeRecord:
    try:
        record = load_record()
    except FreezeRecordError:
        record = None
    if record is None:
        raise LiveRunRefused(
            "there is no valid tuning freeze record here, so the live replication's dates are unknown"
        )
    return record


@dataclass
class Checks:
    """What refuses a live run of ``kind`` before anything is made or spent, on top of a live run's own
    refusals. ``--check`` asks each of them (:func:`report`), and a live run passes all of them under the
    live-run log's lock."""

    kind: Kind
    backend: Any  # rta.detect.live._Backend
    options: ShowcaseOptions
    allocation: Mapping[str, int]
    now: datetime
    stop: datetime | None = None  # set by time(): when a run started now stops itself

    @property
    def log(self) -> LiveLog:
        return self.backend.log()

    def _open_worlds(self, record: FreezeRecord) -> list[int]:
        """The live replication's worlds with no complete run yet; none once its end date passed."""
        if record.live_replication is None or self.now >= record.end_date:
            return []
        done = {run.world for run in self.log.runs() if run.status == "completed"}
        return [
            seed
            for seed in record.live_replication.seeds
            if live.world_key(seed, replication.MEMORY, replication.AGENTS) not in done
        ]

    def time(self) -> str:
        record = _record()
        worlds = self._open_worlds(record)
        if not worlds:
            return "the live replication is over"
        opens = datetime.strptime(record.named_month, "%Y-%m").replace(tzinfo=UTC)
        if self.now >= opens - START_BEFORE:
            raise LiveRunRefused(
                f"from {opens - START_BEFORE:%Y-%m-%d %H:%M} to {record.end_date:%Y-%m-%d %H:%M} UTC Meko is"
                f" kept for the live replication, and its worlds {', '.join(map(str, worlds))} have no"
                " complete run yet"
            )
        self.stop = opens - STOP_BEFORE
        return (
            f"it may start before {opens - START_BEFORE:%Y-%m-%d %H:%M} UTC, and stops at {self.stop:%H:%M}"
        )

    def runs(self) -> str:
        name = self.kind.name
        replication.refuse_before_a_waiting_repeat(self.log, self.kind.world, self.now)
        before = [run for run in self.log.runs() if run.world.startswith(f"{name}/")]
        if self.kind.series:
            self._in_order({run.world for run in before if run.status == "completed"})
            before = [run for run in before if run.world == self.kind.world]
        if before and self.options.again is None:
            last = before[-1]
            raise LiveRunRefused(
                f"the {name} ran before ({last.run_id}: {last.status or 'never ended'}); another one costs"
                " as much again: give its reason with --again"
            )
        return f"{len(before)} {name} run{'' if len(before) == 1 else 's'} before this one"

    def _in_order(self, done: set[str]) -> None:
        """A series' world runs after every world before it is complete, and never after its own is."""
        world, series = self.kind.world, self.kind.series
        if world in done:
            raise LiveRunRefused(f"{world} has a complete run, and is not run again")
        waiting = [key for key in series[: series.index(world)] if key not in done]
        if waiting:
            raise LiveRunRefused(f"{waiting[0]} comes first: it has no complete run yet")

    def slots(self) -> str:
        """The new datapacks fit, and so do the pairs of the replication and its repeats after them."""
        if not self.kind.packs:
            return "it makes no new datapack"
        worlds = self._open_worlds(_record())
        new, kept = len(self.kind.packs), 2 * (len(worlds) + REPEAT_ALLOCATIONS) if worlds else 0
        there = self.options.datapacks
        if there is None:
            raise LiveRunRefused("count the datapacks the Meko portal lists now and give --datapacks N")
        if there + new + kept > DATAPACK_SLOTS:
            raise LiveRunRefused(
                f"{there} datapacks, {new} new and {kept} kept for the live replication are more than the"
                f" plan's {DATAPACK_SLOTS}"
            )
        if there + new > self.kind.most_datapacks:
            raise LiveRunRefused(
                f"{there} datapacks and {new} new are more than the {self.kind.most_datapacks} that the"
                " account may hold after this run"
            )
        return f"{there} of {DATAPACK_SLOTS} used, {new} needed, {kept} kept for the live replication"

    def balance(self) -> str:
        """The month's calls that neither the study nor anything else holds cover the allocation."""
        left = live._check_balance(self.backend, self.allocation, self.kind.name)
        ledger = self.backend.ledger()
        for bucket, reading in (self.options.portal or {}).items():
            if bucket not in MONTHLY_CAPS:
                raise LiveRunRefused(f"not a metered bucket: {bucket}")
            if bucket not in left:
                continue  # the run needs nothing of it
            # A live run's ledger has taken a higher portal count before this; --check writes nothing.
            left[bucket] -= max(0, reading - ledger.used(bucket))
            if left[bucket] < self.allocation[bucket]:
                raise LiveRunRefused(
                    f"by the portal's count the month's balance in {bucket} ({max(0, left[bucket])}) is below"
                    f" the run's allocation ({self.allocation[bucket]})"
                )
        return ", ".join(f"{bucket} {n} left, {self.allocation[bucket]} needed" for bucket, n in left.items())

    def event_store(self) -> str:
        """With ``--store postgres``: the database answers and holds nothing of this world yet."""
        from rta.detect.showcase_store import ready

        return ready(self.backend.settings, self.kind.about["seed"])


def report(
    kind: Kind, settings: Settings, options: ShowcaseOptions, allocation: Mapping[str, int]
) -> list[preflight.Line]:
    """``--check``: what would refuse the live run now, all at once. Reads the settings and the local
    records; it calls nothing, and records nothing."""
    backend = live._Backend(settings, None)
    checks = Checks(kind, backend, options, allocation, tuning.clock_for(False, None)[0]())
    lines: list[preflight.Line] = []

    def going() -> str:
        if backend.log().is_running():
            raise LiveRunRefused("another live run is going on this ledger; one runs at a time")
        return "none is going"

    def configured() -> str:
        missing = settings.missing_for_mode()
        if settings.meko_mode is not MekoMode.LIVE or missing:
            raise LiveRunRefused(f"needs {', '.join(['RTA_MEKO_MODE=live', *missing])}")
        return "live mode, the key and the development datapacks are set"

    def files() -> str:
        if settings.missing_for_mode():
            raise LiveRunRefused("not looked at: the settings come first")
        preflight.refuse_retired(backend.log(), backend.setup_datapacks())
        preflight._readable(backend.ledger_file.with_name(WRITE_INDEX))
        return "the development datapacks served no run, and the write index can be read"

    steps: dict[str, Callable[[], str]] = {
        "settings": configured, "other live runs": going, "time": checks.time, "live-run log": checks.runs,
        "datapacks": checks.slots, "balance": checks.balance, "files": files,
        **({"event store": checks.event_store} if options.postgres else {}),
    }  # fmt: skip
    for name, step in steps.items():
        try:
            lines.append(preflight.Line("ok", name, step()))
        except (LiveRunRefused, LedgerCorrupt) as exc:  # fixed text both
            lines.append(preflight.Line("NO", name, str(exc)))
    return lines


# ----- the run ------------------------------------------------------------------------------------


@dataclass
class Run:
    """One run under way: what its body works with, and the record it fills."""

    kind: Kind
    run_id: str
    directory: Path
    backend: Any  # rta.detect.live._Backend
    allocation: Mapping[str, int]
    window: Window
    record: dict[str, Any]
    datapacks: Any = None
    # Where each datapack of the kind is, for a kind that has others than the signals and the patterns: the
    # datapacks of a gateway that reaches it, and which of the gateway's two it is.
    places: Mapping[str, tuple[Any, Literal["signals", "patterns"]]] | None = None
    gateways: dict[str, MemoryGateway] = field(default_factory=dict)
    handed: bool = False  # set when the body hands the gateways to a replay, which closes them

    async def open(self, agents: Iterable[str], prober: str) -> None:
        """The new datapacks, one gateway on them per agent, and the probes of a live run."""
        log, prefix, packs = self.backend.log(), pack_prefix(self.run_id), self.kind.packs
        self.datapacks = await live._new_datapacks(self.backend, self.run_id, prefix, log, packs, self.record)
        for agent in agents:
            self.gateways[agent] = self.backend.open(
                f"rta-{agent}", self.run_id, self.datapacks, run_caps=self.allocation, pool=self.kind.name
            )
        await live.probe(
            self.gateways[prober], packs, self.record["probes"],
            keep=lambda found: log.probes(self.run_id, found),
        )  # fmt: skip

    async def counted(self) -> Counter[str]:
        """After the body's calls: no write may be in doubt, and the record gets what the datapacks hold,
        what degraded and what was spent. How many calls of each tool Meko answered."""
        fail_if_in_doubt(self.gateways.values())
        self.record["memories"] = await self._memory_counts()
        self.record["degradations"] = live._degradations(self.gateways)
        ledger, calls = self.backend.ledger(run_id=self.run_id), self.backend.attempts.records()
        self.record["used"] = {bucket: ledger.used_in_run(bucket) for bucket in MONTHLY_CAPS}
        self.record["calls"] = dict(sorted(Counter(a["tool"] for a in calls).items()))
        self.record["status"], self.record["reason"] = live.UNCONFIRMED, None
        return Counter(a["tool"] for a in calls if a["outcome"] == "answered")

    async def _memory_counts(self) -> dict[str, int | None]:
        """How many memories Meko says each datapack holds after the run (None if it does not say): the
        run's own writes and what Meko extracted from the logged turns by then."""
        counts: dict[str, int | None] = dict.fromkeys(self.kind.packs)
        places = self.places or {pack: (self.datapacks, pack) for pack in self.kind.packs}
        reached: dict[Any, list[str]] = {} if self.places else {self.datapacks: []}
        for pack, (datapacks, _) in places.items():
            reached.setdefault(datapacks, []).append(pack)
        with contextlib.suppress(MekoError):
            for datapacks, packs in reached.items():
                async with self.backend.open(
                    "rta-setup", self.run_id, datapacks, run_caps=self.allocation, pool=self.kind.name
                ) as gateway:
                    for pack in packs:
                        counts[pack] = await gateway.count_memories(places[pack][1])
        return counts


# What a kind of run does between its probes and its end. It writes its own files and returns what its
# caller gets on top of the record.
Body = Callable[[Run], Awaitable[dict[str, Any]]]


async def rehearse_kind(
    kind: Kind,
    body: Callable[[Mapping[str, Any] | None], Body],
    out: Path,
    options: ShowcaseOptions,
    settings: Settings,
) -> dict[str, Any]:
    """The dry run: the run twice on FakeMeko, each time with a ledger and a log of its own. The first
    run counts the calls, the second has the allocation that a live run would have (``body`` gets the
    first one's result, or None). Returns the second one's, with the counts (``costs``) and the time a
    live run would take."""
    counted: dict[str, Any] | None = None
    allocation: Mapping[str, int] = MONTHLY_CAPS
    with tempfile.TemporaryDirectory(prefix=f"rta-{kind.name}-") as folder:
        for part in ("count", "dry-run"):
            backend = live._Backend(settings, Path(folder) / part)
            to = Path(folder) / part / "out" if counted is None else out
            again = await guarded(kind, body(counted), to, backend, allocation, options, refuse=False)
            if counted is None:
                counted = again
                costs = dict(again["used"])
                # Live, a document is polled until Meko has indexed it, at most STATUS_POLLS times.
                costs["kb_search"] = costs["kb_upload"] * STATUS_POLLS
                allocation = allocation_for(costs)
    assert counted is not None  # noqa: S101 - the loop ran
    seconds = counted["waits"]["waited_seconds"] + SECONDS_PER_CALL * sum(counted["calls"].values())
    return {**again, "costs": costs, "allocation": dict(allocation), "live_minutes": round(seconds / 60)}


async def rehearse(seed: int, out: Path, options: ShowcaseOptions, settings: Settings) -> dict[str, Any]:
    """The showcase's dry run (:func:`rehearse_kind`)."""
    return await rehearse_kind(
        kind_of(seed), lambda offline: _body(seed, options, offline), out, options, settings
    )


async def run_showcase(seed: int, out: Path, options: ShowcaseOptions, settings: Settings) -> dict[str, Any]:
    """The showcase: on live Meko with ``options.confirmed``, else its dry run. Raises
    ``LiveRunRefused`` before anything is made or spent, or ``LiveRunFailed`` for a run that failed
    (it is in the live-run log, and is not repeated)."""
    check_options(seed, settings, options)
    if not options.confirmed:
        if options.postgres:
            from rta.detect.showcase_store import ready

            ready(settings, seed, fresh=False)  # a dry run may follow another one
        return await rehearse(seed, out, options, settings)
    with tempfile.TemporaryDirectory(prefix="rta-showcase-") as folder:
        offline = await rehearse(seed, Path(folder), replace(options, postgres=False), settings)
    backend = live._Backend(settings, None)
    body = _body(seed, options, offline)
    return await guarded(kind_of(seed), body, out, backend, offline["allocation"], options, refuse=True)


async def guarded(
    kind: Kind,
    body: Body,
    out: Path,
    backend: Any,
    allocation: Mapping[str, int],
    options: ShowcaseOptions,
    *,
    refuse: bool,
) -> dict[str, Any]:
    """One run under the live-run log's lock. ``refuse``: with every check of a live run (the tests ask
    for them on FakeMeko too). A dry run needs none of them: it has a ledger and a log of its own."""
    clock, sleep = tuning.clock_for(backend.dry_dir is not None, options.clock)
    log = backend.log()
    with log.running():
        checks = Checks(kind, backend, options, allocation, clock())
        if refuse:
            for check in (checks.time, checks.runs, checks.slots):
                check()
        slot = log.slot(kind.world, rerun=options.again)
        try:
            reconciliation = live.reconcile(backend, options.portal if refuse else None)
        except LedgerCorrupt as exc:  # fixed text
            raise LiveRunRefused(f"the quota ledger cannot be reconciled: {exc}") from None
        if refuse:
            checks.balance()
            if options.postgres:
                checks.event_store()
        run_id = f"{kind.label}-{clock().astimezone(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"
        setup = backend.setup_datapacks()
        scope = f"{run_id}-preflight"
        await preflight.check(
            scope=scope, out=out, log=log, write_index=backend.ledger_file.with_name(WRITE_INDEX),
            setup_packs=setup, open_setup=lambda: backend.open("rta-setup", scope, setup), runner=None,
        )  # fmt: skip
        window = Window(replication.settle_of(_record())[0], checks.stop, clock, sleep)
        return await _logged(
            kind, body, run_id, out / run_id, backend, allocation, slot, window, reconciliation
        )


async def _logged(
    kind: Kind,
    body: Body,
    run_id: str,
    directory: Path,
    backend: Any,
    allocation: Mapping[str, int],
    slot: Slot,
    window: Window,
    reconciliation: Mapping[str, Any],
) -> dict[str, Any]:
    """The run between its start line and its end line in the live-run log, however it ends."""
    log, prefix = backend.log(), pack_prefix(run_id)
    seed = {"seed": kind.about["seed"]} if "seed" in kind.about else {}
    log.start(run_id, kind.world, slot, extra={
        **seed, "datapack_prefix": prefix, "dry_run": backend.dry_dir is not None, "pool": kind.name,
        "allocation": dict(allocation), "reconciliation": dict(reconciliation),
    })  # fmt: skip
    record: dict[str, Any] = {
        "run_id": run_id, **kind.about,
        "backend": "fake-dry-run" if backend.dry_dir is not None else backend.settings.meko_mode.value,
        "again": slot.rerun, "pool": kind.name, "allocation": dict(allocation),
        "reconciliation": dict(reconciliation), "directory": str(directory),
        "datapack_names": {pack: f"{prefix}-{pack}" for pack in kind.packs},
        "started": window.clock().astimezone(UTC).isoformat(timespec="seconds"), "probes": {},
        "waits": {"settle_seconds": window.settle_seconds},
    }  # fmt: skip
    run = Run(kind, run_id, directory, backend, allocation, window, record)

    def failed(reason: str, pending: list[dict[str, str]] | None = None) -> LiveRunFailed:
        ended = live._failed(record, log, run.gateways, backend, reason, False, pending or [], once=True)
        return LiveRunFailed(ended["reason"], repeatable=False, runs=[ended])

    try:
        extra = await body(run)
    except WritesInDoubt as exc:
        raise failed("a memory write in doubt", [asdict(doubt) for doubt in exc.pending]) from None
    except LiveRunFailed as exc:
        raise failed(exc.reason) from None
    except LiveRunRefused as exc:
        raise failed(str(exc)) from None
    except MekoError as exc:
        raise failed(f"a Meko call failed: {exc.code or type(exc).__name__}") from None
    except Exception as exc:
        raise failed(f"crash: {type(exc).__name__}") from None
    except BaseException as exc:  # interrupted: logged, and raised as it is
        failed(f"interrupted: {type(exc).__name__}")
        raise
    finally:
        if not run.handed:
            for gateway in run.gateways.values():
                await gateway.aclose()
    log.end(run_id, "completed")
    record["status"] = "completed"
    with contextlib.suppress(OSError):  # it stays unconfirmed there; the live-run log decides
        (directory / "live.json").write_bytes(dumps_json(record))
    return {**record, **extra}


def _body(seed: int, options: ShowcaseOptions, offline: Mapping[str, Any] | None) -> Body:
    """The showcase's own work: the world's replay with every extra on. ``offline``: the same run on
    FakeMeko and in process, to compare the decisions with. That run itself uses no event store."""

    async def body(run: Run, kept: KeptStore | None = None) -> dict[str, Any]:
        record, backend = run.record, run.backend
        await run.open((*AGENT_NAMES, CURATOR), prober="decider")
        tokens = await _token_records(run.gateways)
        hold = replication.SettleWaits(run.window, record["waits"])  # type: ignore[arg-type]
        run.handed, start = True, time.perf_counter()  # replay_world closes the gateways from here
        world, result = await replay_world(
            seed, settings=backend.settings, run_id=run.run_id,
            gateways=tuning.held(run.gateways, hold),  # type: ignore[arg-type]
            on_agents=tuning.hold_agents(hold),  # type: ignore[arg-type]
            playbooks=True, meko_trace=True, pattern_cards=True, retrieval_gaps=options.gaps,
            extras_on_own_gateways=True, event_store=kept, complete_turns=True,
        )  # fmt: skip
        seconds = time.perf_counter() - start
        answered = await run.counted()
        record.update(_shown(world, result, tokens, answered, record["degradations"]))
        decisions = [(d["event_id"], d["score"], d["action"]) for d in result.decisions]
        if offline is not None:  # how many events this run decided otherwise
            pairs = zip(decisions, offline["decisions"], strict=True)
            record["decided_otherwise"] = sum(ours != theirs for ours, theirs in pairs)
        record["minutes"] = round(seconds / 60)
        live._write_outputs(run.directory, record, world, result, None, backend, seconds)
        write_jsonl(run.directory / "case_files.jsonl", result.case_files)
        return {"decisions": decisions}

    async def on_postgres(run: Run) -> dict[str, Any]:
        from rta.detect.showcase_store import KeptStore

        settings, dry = run.backend.settings, run.backend.dry_dir is not None
        mode = MekoMode.FAKE if dry else settings.meko_mode
        kept = KeptStore.open(settings, seed, run.run_id, meko_mode=mode.value)  # before the datapacks
        try:
            run.record["event_store"] = kept.about(settings)
            return await body(run, kept)
        finally:
            kept.close()

    return on_postgres if options.postgres and offline is not None else body


async def _token_records(gateways: Mapping[str, MemoryGateway]) -> dict[str, int]:
    """One ``track_token_usage`` record per channel agent. Rules agents call no model, so each says
    what is true: no token in, none out. A record Meko does not take fails nothing."""
    sent = Counter(sent=0, failed=0)
    for name in AGENT_NAMES:
        if name != "decider":
            try:
                await gateways[name].track_tokens(f"rta-{name}", 0, 0)
                sent["failed" if gateways[name].degraded else "sent"] += 1
            except MekoError:
                sent["failed"] += 1
    return dict(sent)


def _shown(
    world: Any,
    result: Any,
    tokens: Mapping[str, int],
    answered: Mapping[str, int],
    degradations: list[dict[str, Any]],
) -> dict[str, Any]:
    """What the run stored on Meko (only what it acknowledged: ``answered`` calls per tool), what the run
    did with it, what is missing, and where to look."""
    stats = result.stats
    books = Counter(book["state"] for book in stats["playbooks"]["uploaded"])
    cards = Counter(card["state"] for card in stats["pattern_cards"]["cards"])
    trace = stats["meko_trace"]
    stored = {
        "decision_turns": answered["conversation_add_message"],
        "memories_written": answered["memory_add"],
        "playbooks_indexed": books[STORED],
        "pattern_cards_indexed": cards[STORED],
        "case_files": trace["artifacts_stored"],
        "token_records": tokens["sent"],
    }
    seen = {
        "updates_with_a_playbook_from_meko": stats["playbooks"]["explained_updates"].get("meko", 0),
        "updates_naming_a_card": stats["pattern_cards"]["updates_citing"],
        "updates_whose_search_returned_the_card": stats["pattern_cards"]["updates_returned"],
    }
    seen["decision_turns_shortened_for_length"] = stats["decision_records"]["turns_shortened"]
    incomplete = [f"{d['agent']} stopped calling Meko ({d['reason']})" for d in degradations]
    incomplete += [f"playbooks not indexed: {n} ({state})" for state, n in books.items() if state != STORED]
    incomplete += [f"cards not indexed: {n} ({state})" for state, n in cards.items() if state != STORED]
    lost = {
        "decision turns": stats["case_updates"] - stored["decision_turns"],
        "complete decision turns": stats["decision_records"]["turns_not_complete"],
        "case files": trace["case_files"] - trace["artifacts_stored"],
        "token records": tokens["failed"],
    }
    incomplete += [f"{what} not stored: {n}" for what, n in lost.items() if n]
    if n := stats["decision_records"]["conversations_not_opened"]:
        incomplete.append(f"new conversations not opened: {n} (their turns are in the one before)")
    if "retrieval_gaps" in stats:
        changed = stats["retrieval_gaps"]["resolutions"]
        logs = [gap["log"] for line in result.traces if (gap := line["retrieval_gap"]) and gap["log"]]
        asked = {  # what each question to Meko about a gap ended with, and how it ends when answered
            "gap searches not found in the search log": (Counter(row["state"] for row in logs), "found"),
            "gap searches not asked again": (Counter(r["replay"]["state"] for r in changed), "searched"),
            "gap searches not verified by Meko": (Counter(r["meko"]["state"] for r in changed), "replayed"),
        }
        seen["retrieval_gaps_in_the_local_trace"] = stats["retrieval_gaps"]["cases"]
        seen["gap_searches_found_in_the_search_log"] = sum(row["state"] == "found" for row in logs)
        seen["gaps_a_confirmation_changed"] = len(changed)
        incomplete += [
            f"{what}: {n} ({state})"
            for what, (states, answer) in asked.items()
            for state, n in states.items()
            if state != answer
        ]
    if "store" in stats:
        from rta.detect import showcase_store

        incomplete += showcase_store.incomplete(stats["store"])
    return {"stored": stored, "seen": seen, "incomplete": incomplete, "look_at": _look_at(world, result)}


def _look_at(world: Any, result: Any) -> list[dict[str, Any]]:
    """The first held or blocked update of each case that counted a recalled pattern by behaviour and by
    nothing else, to look up in the portal. Labels are read after the run, to say which are attacks. Wave
    3 is held out on development worlds: nothing from its first day on is listed."""
    label = {row["event_id"]: row for row in world.labels}
    first_day = min(w.days[0] for w in world.config.attacks.waves if w.wave not in PRE_FREEZE_WAVES)
    cut = f"{world.config.world.start + timedelta(days=first_day):%Y-%m-%dT%H:%M:%SZ}"
    found: dict[str, dict[str, Any]] = {}
    for turn, line in enumerate(result.traces, 1):
        matches = line["guard"]["pattern_matches"]
        counted = {m["pattern_id"] for m in matches}
        recalled = {
            m["pattern_id"] for m in line["memories_used"] if m["pack"] == "patterns" and m["verified"]
        }
        if (
            line["action"] in ("hold", "block")
            and matches
            and all(m["how"] == "behaviour" for m in matches)
            and counted <= recalled
            and line["corroboration"] is None
            and line["case_id"] not in found
            and line["ts"] < cut
            and label[line["event_id"]].get("wave") in (None, *PRE_FREEZE_WAVES)
        ):
            found[line["case_id"]] = {
                "case_id": line["case_id"],
                "event_id": line["event_id"],
                "turn": turn,  # one decision turn per case update, in this order
                "conversation": line["decision_record"]["conversation"],  # the one that holds it
                "attack": label[line["event_id"]].get("campaign_id"),
                "action": line["action"],
                "score": line["score"],
                "patterns": sorted(counted),
                "cards": [card["filename"] for card in line["pattern_cards"]],
                "playbook": (line["playbook"] or {}).get("playbook_id"),
                "case_file": line["case_file"]["filename"],
                "sha256": line["case_file"]["sha256"],
            }
    return list(found.values())
