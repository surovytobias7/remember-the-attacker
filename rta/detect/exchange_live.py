"""The exchange's story on live Meko once, and the same path as a dry run on FakeMeko (``rta exchange --memory
live``; docs/exchange.md, "The live run").

Two banks on world 101 without reused identifiers, up to the attack that the story is about, with everything
that the story does before it: the lesson, the wrong confirmation, its withdrawal, and a kept copy that
somebody plants again. It is a run outside the study in the frame of ``rta.detect.showcase``: its refusals, a
traffic pool of its own, new datapacks, a dry run that counts the calls, its log lines.

**Two processes.** Each bank's detector is an operating-system process with a key, a run id, gateways and a
connection to Meko of its own (:func:`seated`). They share the Meko account and one datapack, for the signed
patterns and withdrawals; each bank has another of its own for the rest (:func:`open_packs`). The parent
process hands each its customers' events and its analyst's words, one at a time, as it does offline, so one
detector works while the other waits. It also exchanges the public keys, watches when a memory shows up
(:class:`Watch`), and is the somebody who plants the copy. In the dry run the detectors reach the parent's
FakeMeko over a pipe.

**A failure in the middle.** After every event the parent has written down what the detectors decided, in
files whose names end with ``.partial.jsonl``. Only a whole run gets files without that word and a
``live.json`` that says ``completed``. A failed one's ``live.json`` says ``failed``, and why.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import datetime
from hashlib import sha256
from multiprocessing.connection import Connection
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from rta.config import Settings
from rta.detect import live, replication, tuning
from rta.detect.exchange import new_key
from rta.detect.exchange_count import ALONE, EXCHANGE, WITHDRAWN, replay
from rta.detect.exchange_process import (
    DONE,
    EVENT,
    FAILED,
    FINISH,
    PUBLIC,
    TICK,
    PipeTransport,
    Remote,
    Stopped,
    introduce,
)
from rta.detect.exchange_record import stored
from rta.detect.exchange_story import CAMPAIGN, KIND, SEED, caught
from rta.detect.exchange_world import A, B, Plan, Wrong, bank, lockstep, open_local, plan, wrong_confirmation
from rta.detect.extra_word import WORD
from rta.detect.features import epoch
from rta.detect.live import LiveRunFailed
from rta.detect.noreuse import CUTOFF, World
from rta.detect.noreuse_live import _incomplete
from rta.detect.pipeline import RunResult, write_jsonl
from rta.detect.recall_report import evidence_at
from rta.detect.run import AGENT_NAMES
from rta.detect.second import read
from rta.detect.showcase import Body, Kind, Run, ShowcaseOptions, Window, check_live, guarded, rehearse_kind
from rta.freeze import REPEAT_ALLOCATIONS
from rta.memory import Datapacks, MekoError, MemoryHit, WritesInDoubt
from rta.memory.gateway import InDoubt, MekoAttempt, in_doubt_of
from rta.memory.ledger import MONTHLY_CAPS, allocation_for
from rta.memory.pack_names import pack_prefix
from rta.world.generator import dumps_json

NAME = "exchange"
WORLD = f"{NAME}/seed-{SEED}/no-reuse/live"
BANKS = (A, B)
SHARED_PACK = "patterns"  # the datapack of both; each bank's own has the bank's name
LIVE = Kind(
    NAME, f"{NAME}-{SEED}", WORLD, (*BANKS, SHARED_PACK),
    {"seed": SEED, "variant": KIND, "memory": "exchange", "agents": "rules"},
    series=(WORLD,),  # a complete run is never run again
)  # fmt: skip
PARENT = "run"  # in the counts: what the parent process itself asks Meko
PROBER, WATCHER, SOMEBODY = "prober", "watcher", "somebody"  # its agents

# Of January, each run of the live replication (docs/live-january.md) and how many worlds it has.
JANUARY = {"turns": 273, "memory_search": 273, "context_search": 273, "memory_add": 275}
JANUARY_WORLDS = 3


def january(allocation: Mapping[str, int]) -> list[dict[str, Any]]:
    """Whether the run fits beside all that January reserves: three worlds and two repeats, each with its
    whole allocation. By the project's monthly caps alone: what the ledger holds, ``--check`` says."""
    each = allocation_for(JANUARY)
    rows = []
    for bucket, needed in allocation.items():
        if needed or each[bucket]:
            kept = each[bucket] * (JANUARY_WORLDS + REPEAT_ALLOCATIONS)
            left = MONTHLY_CAPS[bucket] - kept
            rows.append({"bucket": bucket, "most": needed, "cap": MONTHLY_CAPS[bucket], "january": kept,
                         "left": left, "fits": needed <= left})  # fmt: skip
    return rows


# ----- what the run is about ----------------------------------------------------------------------


@dataclass(frozen=True)
class Tale:
    """What is known before the run, counted offline."""

    world: World
    wrong: Wrong
    until: str  # the last event: the block that the story is about
    alone: int  # its score if each bank has a Meko of its own


async def tale() -> Tale:
    world = read(KIND, SEED)
    wrong = wrong_confirmation(world, (await replay(world, EXCHANGE)).sides)
    if wrong is None:
        raise RuntimeError("the story's world has no wrong confirmation")  # pragma: no cover
    both = await replay(world, WITHDRAWN, wrong)
    results = {name: side.result() for name, side in both.sides.items()}
    block = caught(world, results, next(c for c in world.truth.campaigns if c["campaign_id"] == CAMPAIGN))
    if block is None:
        raise RuntimeError("the story's attack is not caught")  # pragma: no cover
    until = block.decision["event_id"]
    alone = next(d for d in (await replay(world, ALONE)).decisions if d["event_id"] == until)
    return Tale(world, wrong, until, alone["score"])


# ----- one detector's process -----------------------------------------------------------------------


@dataclass(frozen=True)
class Seat:
    """What one detector's process is told beside its plan. No signing key is in it: it makes its own pair.
    The settings are the parent's own, so both reach the same Meko and count in the same ledger, wherever the
    settings came from. They go over the pipe that starts the process, never to a file or a command line."""

    settings: Settings = field(repr=False)
    run_id: str
    datapacks: Datapacks
    caps: Mapping[str, int]
    settle_seconds: int
    stop: datetime | None
    dry_dir: Path | None
    start: datetime | None  # when the dry run's clock starts; a live run has real time


@dataclass(frozen=True)
class Wrote:
    """A memory that a detector stored among the patterns."""

    key: str
    memory_id: str
    text: str
    at: datetime  # when Meko's answer was there


@dataclass(frozen=True)
class Did:
    """What a detector's process says after each thing that it was told."""

    now: datetime
    last: datetime | None  # its last write
    waits: Mapping[str, float]
    wrote: tuple[Wrote, ...]
    decisions: list[dict[str, Any]]  # the new ones, and so on
    traces: list[dict[str, Any]]
    attempts: list[dict[str, Any]]
    doubts: tuple[InDoubt, ...]
    value: Any = None  # its result at the end, or why it failed


class _Settle(replication.SettleWaits):
    """The live runs' wait after the last write, also the other bank's, before anything is read. It keeps what
    was stored among the patterns."""

    def __init__(self, window: Window, record: dict[str, Any]) -> None:
        super().__init__(window, record)  # type: ignore[arg-type]
        self.wrote: list[Wrote] = []

    async def after_write(self, pack: str, key: str, text: str, memory_id: str | None, at: datetime) -> None:
        await super().after_write(pack, key, text, memory_id, at)
        if pack == "patterns" and memory_id is not None:
            self.wrote.append(Wrote(key, memory_id, text, at))


def _catch_up(clock: Any, now: datetime) -> None:
    """The dry run's clock skips its waits, so the two processes tell each other how late it is."""
    if isinstance(clock, tuning.VirtualClock):
        clock.skipped += max(0.0, (now - clock()).total_seconds())


def seated(pipe: Connection, what: Plan, seat: Seat) -> None:
    """The whole life of one detector's process."""
    with suppress(EOFError, BrokenPipeError):  # the parent is gone, so nobody waits for an answer
        try:
            asyncio.run(_work(pipe, what, seat))
        except (EOFError, BrokenPipeError):
            raise
        except Exception as exc:  # before it could do anything that has to be told
            pipe.send((FAILED, _reason(exc)))


def _reason(exc: Exception) -> str:
    if isinstance(exc, LiveRunFailed):
        return exc.reason
    if isinstance(exc, MekoError):
        return f"a Meko call failed: {exc.code or type(exc).__name__}"
    return f"crash: {type(exc).__name__}"  # its words may hold anything


async def _work(pipe: Connection, what: Plan, seat: Seat) -> None:
    dry, waits = seat.dry_dir is not None, dict[str, Any]()
    clock, sleep = tuning.clock_for(dry, tuning.VirtualClock(seat.start) if dry else None)
    hold = _Settle(Window(seat.settle_seconds, seat.stop, clock, sleep), waits)
    meko: Any = PipeTransport(pipe) if dry else None
    if dry:
        meko.spends_quota = True  # metered into the dry run's own ledger
    backend = live._Backend(seat.settings, seat.dry_dir, fake=meko)
    opened = {
        name: backend.open(f"rta-{name}", seat.run_id, seat.datapacks, run_caps=seat.caps, pool=NAME)
        for name in AGENT_NAMES
    }
    side: Any = None
    sent: Counter[str] = Counter()

    def new(name: str, rows: Sequence[Any]) -> list[Any]:
        more = list(rows[sent[name] :])
        sent[name] = len(rows)
        return more

    def did(value: Any = None) -> Did:
        wrote, hold.wrote = tuple(hold.wrote), []
        return Did(
            clock(), hold.last, dict(waits), wrote, new("decisions", side.pipeline.decisions if side else ()),
            new("traces", side.pipeline.traces if side else ()), new("attempts", backend.attempts.records()),
            tuple(in_doubt_of(opened.values())), value,
        )  # fmt: skip

    try:
        key, public = new_key()
        pipe.send((PUBLIC, public))
        _, trust = pipe.recv()
        side = await open_local(what, tuning.held(opened, hold), key, trust)  # type: ignore[arg-type]
        pipe.send((DONE, did()))
        while True:
            word, (now, last, value) = await asyncio.to_thread(pipe.recv)
            _catch_up(clock, now)
            hold.last = max(filter(None, (hold.last, last)), default=None)
            if word == TICK:
                await side.tick(value)
            elif word == EVENT:
                await side.handle(value)
            else:
                memory, result = side.memory, side.result()
                result.stats.update(
                    memory_recalls=memory.recalls,
                    memory_writes=memory.writes,
                    turns_logged=memory.turns,
                    degradations=live._degradations(opened),
                )
                pipe.send((DONE, did(result)))
                return
            pipe.send((DONE, did()))
    except (EOFError, BrokenPipeError):
        raise
    except Exception as exc:  # with its last calls, and the turns in doubt, which only this process knows
        pipe.send((FAILED, did(_reason(exc))))
    finally:
        for gateway in opened.values():
            await gateway.aclose()


# ----- the parent's side ----------------------------------------------------------------------------


@dataclass
class Shared:
    """What the two seats and the parent have in common: the clock, the last write of anybody, and the files
    of what is done so far."""

    run: Run
    after: Callable[[str, Wrote], Awaitable[None]]  # a bank and what it stored
    last: datetime | None = None
    waits: dict[str, Mapping[str, float]] = field(default_factory=dict)

    @property
    def clock(self) -> Any:
        return self.run.window.clock

    def keep(self, name: str, rows: Sequence[Mapping[str, Any]]) -> None:
        if rows:
            self.run.directory.mkdir(parents=True, exist_ok=True)
            with partial(self.run, name).open("a", encoding="utf-8", newline="\n") as file:
                file.writelines(json.dumps(row, sort_keys=True) + "\n" for row in rows)


def partial(run: Run, name: str) -> Path:
    return run.directory / f"{name}.partial.jsonl"


class Seated(Remote):
    """A bank's detector in a process of its own, as the parent sees it."""

    def __init__(self, what: Plan, seat: Seat, shared: Shared) -> None:
        super().__init__(what, shared.run.backend.fake, seated, seat)
        self.shared = shared

    async def _until(self, last: str) -> Any:
        try:
            return await super()._until(last)
        except Stopped as exc:
            raise LiveRunFailed(str(exc), repeatable=False) from None

    async def ready(self) -> None:
        await self._took(await self._until(DONE))

    async def ask(self, word: str, value: Any = None) -> Any:
        shared = self.shared
        try:
            self.pipe.send((word, (shared.clock(), shared.last, value)))
        except OSError:  # it died while the other one worked
            raise LiveRunFailed(
                f"the detector of {self.plan.name} stopped without a word", repeatable=False
            ) from None
        return await self._took(await self._until(DONE))

    def _why(self, value: Any) -> str:
        if not isinstance(value, Did):
            return str(value)
        self._keep(value)
        return str(value.value)

    async def _took(self, did: Did) -> Any:
        self._keep(did)
        if did.doubts:  # the run would fail at its end: no more quota for it
            raise WritesInDoubt(did.doubts)
        for wrote in did.wrote:
            await self.shared.after(self.plan.name, wrote)
        return did.value

    def _keep(self, did: Did) -> None:
        """What has to be known of it, also if it failed."""
        shared, name = self.shared, self.plan.name
        _catch_up(shared.clock, did.now)
        shared.last = max(filter(None, (shared.last, did.last)), default=None)
        shared.waits[name] = did.waits
        shared.keep(f"{name}.decisions", did.decisions)
        shared.keep(f"{name}.trace", did.traces)
        shared.keep("meko-attempts", did.attempts)
        for attempt in did.attempts:
            shared.run.backend.attempts.add(MekoAttempt(**attempt))
        # A memory write in doubt is in the write index, which the run shares. A turn in doubt is not: the
        # parent's gateway for this bank's writes takes it over, and the run's end names it from there.
        stands_in = shared.run.gateways[f"writes of {name}"]
        stands_in._turns_in_doubt.update(
            {(doubt.datapack_id, doubt.key): doubt for doubt in did.doubts if doubt.kind == "turn"}
        )

    async def result(self) -> tuple[RunResult, int]:
        found = await self.ask(FINISH)
        self.process.join(10)
        return found, int(self.process.pid or 0)


@dataclass
class Watch:
    """How long after its write a pattern or a withdrawal shows up in a listing, which every detector reads,
    and in a search. The time runs from Meko's answer to the write to the first answer that holds the memory.
    A listing is asked for each of them, a search for :attr:`searched` only, because searches are metered."""

    LOOKS = (0, 2, 5, 10, 20, 30)  # seconds after the write
    MOST_SEARCHED = 2  # the wrong confirmation's pattern and its withdrawal: each has at most len(LOOKS)

    gateway: Any
    clock: Callable[[], datetime]
    sleep: Callable[[float], Awaitable[None]]
    rows: list[dict[str, Any]] = field(default_factory=list)
    searches: int = 0
    listings: int = 0

    async def follow(self, name: str, wrote: Wrote, search: bool) -> MemoryHit | None:
        """Look until it is seen both ways. The hit, if a search returned it."""
        row: dict[str, Any] = {"what": name, "memory_id": wrote.memory_id, "listed": _seen()}
        if search:
            row["found"] = _seen()
        self.rows.append(row)
        hit = None
        try:
            for look in self.LOOKS:
                await self.sleep(max(0.0, look - self._since(wrote)))
                if row["listed"]["by"] is None:
                    self.listings += 1
                    asked, listing = self._since(wrote), await self.gateway.list_memories("patterns")
                    there = listing is not None and wrote.memory_id in {m.id for m in listing.memories}
                    row["listed"]["by" if there else "not_by"] = self._since(wrote) if there else asked
                if search and hit is None:
                    self.searches += 1
                    asked = self._since(wrote)
                    found = await self.gateway.recall_pattern_candidates(f"{wrote.text}; {WORD}", 10)
                    hit = next((h for h in found.hits if h.id == wrote.memory_id), None)
                    row["found"]["by" if hit else "not_by"] = self._since(wrote) if hit else asked
                if row["listed"]["by"] is not None and (hit is not None or not search):
                    break
        except MekoError:  # a measurement fails no run
            row["ended"] = True
        return hit

    def _since(self, wrote: Wrote) -> float:
        return round(max(0.0, (self.clock() - wrote.at).total_seconds()), 1)

    def spared(self) -> dict[str, int]:
        """The calls that it did not need because a memory showed up early. A live run may need them all."""
        listed = "memory_get_all" not in live.load_metering().unmetered()
        return {
            "context_search": len(self.LOOKS) * self.MOST_SEARCHED - self.searches,
            "memory_search": len(self.LOOKS) * len(self.rows) - self.listings if listed else 0,
        }


def _seen() -> dict[str, float | None]:
    """``by``: the seconds after which it was there. ``not_by``: the last look at which it was not."""
    return {"by": None, "not_by": None}


@dataclass
class Copier:
    """Somebody with access to the account who keeps the wrong pattern's memory, as a search returned it, and
    plants it again once it is withdrawn. It has no signing key."""

    gateway: Any
    wrong: Wrong
    shared: Shared
    kept: MemoryHit | None = None
    planted: str | None = None

    async def __call__(self, t: int) -> None:
        if self.kept is None or self.planted is not None or t <= self.wrong.withdrawn_at:
            return
        metadata = {k: self.kept.metadata[k] for k in ("pattern_id", "signed", "signature", "signer")
                    if k in self.kept.metadata}  # fmt: skip
        self.planted = await self.gateway.write_pattern("planted:1", self.kept.text, metadata)
        self.shared.last = self.shared.clock()


def shares(
    allocation: Mapping[str, int], needs: Mapping[str, Mapping[str, int]]
) -> dict[str, dict[str, int]]:
    """The run's allocation split over its three run ids: each gets what it can need and a part of the
    rest that is as large as its part of the needs. Together they never get more than the run may use."""
    split: dict[str, dict[str, int]] = {name: {} for name in needs}
    for bucket, most in allocation.items():
        counted = {name: row[bucket] for name, row in needs.items()}
        total = sum(counted.values())
        spare = max(0, most - total)
        for name, n in counted.items():
            split[name][bucket] = n + (spare * n // total if total else 0)
        split[PARENT][bucket] += most - sum(row[bucket] for row in split.values()) if most >= total else 0
    return split


# ----- the run --------------------------------------------------------------------------------------


async def run_exchange(
    out: Path, options: ShowcaseOptions, settings: Settings, *, dry_out: Path
) -> dict[str, Any]:
    """The run: on live Meko with ``options.confirmed``, else its dry run. The dry run always goes first, into
    ``dry_out``, and counts the live run's calls. Raises ``LiveRunRefused`` before anything is made or spent,
    or ``LiveRunFailed`` for a run that failed (it is logged, and not repeated on its own)."""
    check_live("exchange", settings, options)
    told = await tale()
    dry = await rehearse_kind(LIVE, lambda counted: body_of(told, counted), dry_out, options, settings)
    dry["january"] = january(dry["allocation"])
    if not options.confirmed:
        return dry
    backend = live._Backend(settings, None)
    return await guarded(LIVE, body_of(told, dry), out, backend, dry["allocation"], options, refuse=True)


async def open_packs(run: Run) -> tuple[dict[str, Datapacks], Datapacks]:
    """The run's three new datapacks, probed: what each bank's gateways reach, and what somebody reaches who
    has only the shared one."""
    log, probes = run.backend.log(), run.record["probes"]
    made = await live.make_datapacks(
        run.backend, run.run_id, pack_prefix(run.run_id), log, run.kind.packs, run.record
    )
    packs = {name: Datapacks(made[name], made[SHARED_PACK]) for name in BANKS}
    run.places = {**{name: (packs[name], "signals") for name in BANKS}, SHARED_PACK: (packs[A], "patterns")}
    for name in BANKS:
        gateway = run.gateways[f"{PROBER} of {name}"] = run.backend.open(
            f"rta-{PROBER}", run.run_id, packs[name], run_caps=run.allocation, pool=NAME
        )
        probes[name] = {}
        await live.probe(
            gateway, ("signals", "patterns") if name == A else ("signals",), probes[name],
            keep=lambda _: log.probes(run.run_id, probes),
        )  # fmt: skip
    # A gateway names two datapacks. Its second one here was never made, and nothing calls it.
    never_made = uuid.uuid5(uuid.NAMESPACE_URL, f"rta-unused-signals/{run.run_id}")
    return packs, Datapacks(never_made, made[SHARED_PACK])


def body_of(told: Tale, dry: Mapping[str, Any] | None) -> Body:
    """``dry``: the same run on FakeMeko, whose counts split the allocation, and to compare with."""

    async def body(run: Run) -> dict[str, Any]:
        record, began = run.record, time.perf_counter()
        ids = {PARENT: run.run_id, **{name: f"{run.run_id}-{name}" for name in BANKS}}
        caps = shares(run.allocation, dry["needs"]) if dry else {key: dict(run.allocation) for key in ids}
        run.allocation, whole = caps[PARENT], run.allocation  # the parent's own gateways
        record["run_ids"], record["until"] = ids, told.until
        packs, shared_only = await open_packs(run)
        for name in BANKS:  # no call goes through these: they find a dead process's writes in doubt
            run.gateways[f"writes of {name}"] = run.backend.open(
                f"rta-{SOMEBODY}", ids[name], packs[name], run_caps=whole, pool=NAME
            )
        for agent, called in ((WATCHER, f"rta-{WATCHER}"), (SOMEBODY, SOMEBODY)):
            run.gateways[agent] = run.backend.open(
                called, run.run_id, shared_only, run_caps=caps[PARENT], pool=NAME
            )
        watch = Watch(run.gateways[WATCHER], run.window.clock, run.window.sleep)
        plans = {name: replace(plan(told.world, name, told.wrong, True), whole=True) for name in BANKS}
        owner = bank(told.wrong.account_id)

        async def after(name: str, wrote: Wrote) -> None:
            back = wrote.key.startswith("withdraw:")
            mistake = name == owner and wrote.key.startswith(f"{plans[name].wrong}:")
            what = "withdrawal" if back else wrote.key.rpartition(":")[2]
            again = back and any(row["what"] == f"{name} {what}" for row in watch.rows)
            hit = await watch.follow(f"{name} {what}", wrote, (back or mistake) and not again)
            if mistake:
                copier.kept = hit

        shared = Shared(run, after)
        copier = Copier(run.gateways[SOMEBODY], told.wrong, shared)
        sides: dict[str, Seated] = {}
        try:
            for name in BANKS:
                window, backend = run.window, run.backend
                seat = Seat(
                    backend.settings, ids[name], packs[name], caps[name], window.settle_seconds,
                    window.stop, backend.dry_dir, window.clock() if backend.dry_dir else None,
                )  # fmt: skip
                sides[name] = Seated(plans[name], seat, shared)
            record["public_keys"] = await introduce(sides)
            for side in sides.values():
                await side.ready()
            await lockstep(told.world, sides, copier, told.until)
            found = {name: await side.result() for name, side in sides.items()}
        finally:
            for side in sides.values():
                side.close()
            _sum_waits(record, shared)
            record["used_by"] = _used(run, ids)
        results = {name: result for name, (result, _) in found.items()}
        record["processes"] = len({pid for _, pid in found.values()})

        record["read_back"] = await _read_back(run, packs[bank_of(told)], ids[bank_of(told)], told.until)
        answered = await run.counted()
        record["degradations"] += [
            {**d, "agent": f"{d['agent']} of {name}"}
            for name, result in results.items() for d in result.stats["degradations"]
        ]  # fmt: skip
        record["used_by"] = _used(run, ids)
        spared = watch.spared()  # what a live run can need besides: every look at a memory
        needs = {**record["used_by"], PARENT: {b: n + spared.get(b, 0)
                                               for b, n in record["used_by"][PARENT].items()}}  # fmt: skip
        counted = needs if dry is None else record["used_by"]  # the first dry run sets the allocation
        record["used"] = {b: sum(row[b] for row in counted.values()) for b in MONTHLY_CAPS}
        record.update(_told(told, results, watch, copier))
        decisions = {
            name: [(d["event_id"], d["score"], d["action"]) for d in result.decisions]
            for name, result in results.items()
        }
        record["events"] = {name: len(rows) for name, rows in decisions.items()}
        if dry is not None:
            record["decided_otherwise"] = {
                name: sum(a != b for a, b in zip(rows, dry["decisions"][name], strict=True))
                for name, rows in decisions.items()
            }
            record["block"]["on_fakemeko"] = dry["block"]["score"]
        record["incomplete"] = _missing(record, results, answered, watch, copier)
        record["minutes"] = round((time.perf_counter() - began) / 60)
        for name, result in results.items():
            write_jsonl(run.directory / f"{name}.decisions.jsonl", result.decisions)
            write_jsonl(run.directory / f"{name}.trace.jsonl", result.traces)
        run.backend.attempts.write_jsonl(run.directory / "meko-attempts.jsonl")
        (run.directory / "live.json").write_bytes(dumps_json(record))
        for path in run.directory.glob("*.partial.jsonl"):
            path.unlink()
        return {"decisions": decisions, "needs": needs}

    return body


def bank_of(told: Tale) -> str:
    """The bank whose customer the story's last event is about."""
    return bank(next(e["account_id"] for e in told.world.events if e["event_id"] == told.until))


def _used(run: Run, ids: Mapping[str, str]) -> dict[str, dict[str, int]]:
    ledgers = {name: run.backend.ledger(run_id=run_id) for name, run_id in ids.items()}
    return {name: {b: ledger.used_in_run(b) for b in MONTHLY_CAPS} for name, ledger in ledgers.items()}


def _sum_waits(record: dict[str, Any], shared: Shared) -> None:
    for name in ("waits", "waited_seconds"):
        record["waits"][name] = round(sum(w.get(name, 0) for w in shared.waits.values()), 3)


async def _read_back(run: Run, packs: Datapacks, run_id: str, event_id: str) -> dict[str, Any]:
    """Whether Meko gives back the decision of the story, whole, and its case file with the right bytes."""
    try:
        run.gateways["reader"] = run.backend.open(  # one that no used-up budget has stopped
            f"rta-{WATCHER}", run.run_id, packs, run_caps=run.allocation, pool=NAME
        )
        found = await stored(run.gateways["reader"], run_id, event_id)
    except MekoError:
        found = None
    if found is None:
        return {"turn": False, "names_the_signers": False, "case_file": "missing"}
    named = found.decision["case_file"]
    file = (
        "missing" if named is None or found.case_file is None
        else "matches" if sha256(found.case_file).hexdigest() == named["sha256"]
        else "differs"
    )  # fmt: skip
    return {"turn": True, "names_the_signers": found.exchange is not None, "case_file": file}


# ----- what it says ---------------------------------------------------------------------------------


def _told(told: Tale, results: Mapping[str, RunResult], watch: Watch, copier: Copier) -> dict[str, Any]:
    """The story's facts, from the detectors' own traces."""
    ids = {row["what"]: row["memory_id"] for row in watch.rows}
    patterns = [
        {
            "pattern": _called(p), "signed_by": p["signed_by"],
            "confirmation": p["confirmed_by"]["feed_id"], "confirmed_at": p["confirmed_at"],
            "derived_from": [_called(q) for q in p["derived_from"]],
            "withdrawn": "withdrawn" in p,
            "memory_id": ids.get(_called(p)),
        }
        for result in results.values() for p in result.stats["patterns"]
    ]  # fmt: skip
    owner = bank(told.wrong.account_id)
    mistake = next((p for p in results[owner].stats["patterns"] if "withdrawn" in p), None)
    taken, wrong = mistake and mistake["withdrawn"], mistake and _called(mistake)
    result = results[bank_of(told)]
    decision = next(d for d in result.decisions if d["event_id"] == told.until)
    line = evidence_at(result.traces, result.decisions)[told.until]
    return {
        "patterns": patterns,
        "withdrawal": taken and {
            **{k: taken[k] for k in ("by", "at", "reason")}, "memory_id": ids.get(f"{owner} withdrawal"),
        },
        "after": {
            name: _after(result, told.wrong, wrong, {ids.get(str(wrong)), copier.planted})
            for name, result in results.items()
        },
        "planted": copier.planted,
        "delays": watch.rows,
        "block": {
            "event_id": told.until, "case_id": decision["case_id"], "score": decision["score"],
            "action": decision["action"], "alone": told.alone, "caught": decision["score"] >= CUTOFF,
            "brought_by": _brought(line),
        },
    }  # fmt: skip


def _called(pattern: Mapping[str, Any]) -> str:
    """A pattern's short name: its signer and its number."""
    return f"{pattern['signed_by']} {pattern['pattern_id'].rpartition('/')[2]}"


def _after(result: RunResult, wrong: Wrong, pattern: str | None, memories: set[str | None]) -> dict[str, Any]:
    """What one detector did with the wrong ``pattern`` after it was withdrawn. Until a listing holds the
    withdrawal, the detector's trace knows of none, so the pattern is found by its name and its memories: its
    own and the planted copy."""
    later = [line for line in result.traces if epoch(line["ts"]) > wrong.withdrawn_at]
    came = [{m["memory_id"] for m in line["memories_used"]} & memories - {None} for line in later]
    return {
        "updates": sum(map(bool, came)),
        "counted": sum(pattern in map(_called, line["lineage"]) for line in later),
        "lost": [{k: one[k] for k in ("event_id", "score_before", "score")}
                 for one in result.stats["exchange"]["revisions"]],
    }  # fmt: skip


def _brought(line: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The patterns that count in the decision, and the memory that brought each."""
    if line is None:
        return []
    memory = {m["pattern_id"]: m["memory_id"] for m in line["memories_used"]
              if m["verified"] and m.get("pattern_id")}  # fmt: skip
    return [
        {"pattern": _called(p), "signed_by": p["signed_by"],
         "memory_id": memory.get(p["pattern_id"])}
        for p in line["lineage"]
    ]  # fmt: skip


def _missing(
    record: Mapping[str, Any], results: Mapping[str, RunResult], answered: Mapping[str, int], watch: Watch,
    copier: Copier,
) -> list[str]:  # fmt: skip
    """What Meko did not store or answer, and what the run therefore does not show."""
    asked: Counter[str] = Counter(memory_recalls=watch.searches, memory_writes=copier.planted is not None)
    turns: Counter[str] = Counter()
    listings: Counter[str] = Counter()
    for result in results.values():
        asked.update({k: result.stats[k] for k in ("memory_recalls", "memory_writes", "turns_logged")})
        turns.update(result.stats["decision_records"])
        turns["case_files"] += result.stats["case_files"]["made"] - result.stats["case_files"]["stored"]
        listings.update({k: result.stats["exchange"][k] for k in ("listings", "listings_unread")})
        listings["withdrawals"] += len(result.stats["exchange"]["withdrawals_not_in_meko"])
    # The frame takes one probe search off for the signals; here each bank's own datapack had one.
    answered = {**answered, "memory_search": answered["memory_search"] - (len(BANKS) - 1)}
    lines = _incomplete(SimpleNamespace(stats=asked), answered, record["degradations"])  # type: ignore[arg-type]
    for n, words in (
        (listings["listings_unread"], f"of {listings['listings']} listings of the withdrawals not read"),
        (listings["withdrawals"], "withdrawals that did not reach Meko"),
        (turns["turns_not_complete"], "decision turns logged without the whole decision"),
        (turns["turns_without_the_signers"], "decision turns that name no signer"),
        (turns["conversations_not_opened"], "new conversations not opened"),
        (turns["case_files"], "case files not stored"),
        (sum(row["listed"]["by"] is None for row in watch.rows), "memories never seen in a listing"),
        (sum("found" in row and row["found"]["by"] is None for row in watch.rows),
         "memories never found by a search"),
    ):  # fmt: skip
        if n:
            lines.append(f"{n} {words}")
    if copier.planted is None:
        lines.append("no copy of the withdrawn pattern was planted")
    if not record["read_back"]["turn"]:
        lines.append("the decision of the story was not read back from Meko")
    elif record["read_back"]["case_file"] != "matches":
        lines.append(f"the case file of the story's decision: {record['read_back']['case_file']}")
    return lines
