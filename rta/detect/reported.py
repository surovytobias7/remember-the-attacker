"""The reported runs on FakeMeko, after the tuning freeze: every arm once on every reported world.

The primary test and H2-H6 run on FakeMeko over the reported worlds 3-22 (the freeze record's
confirmatory lists; owner's decision 2 of 13 Dec 2026). ``run_reported`` makes those runs and
``rta eval --frozen`` (``rta.eval.frozen``) then scores them, replaying nothing. Items W5, F8, R6,
G6 and B12 of ``docs/tuning-freeze.md``; see ``docs/reported-runs.md``.

**Refused before any world is built:** no freeze record, or one that is not valid; a ``tuning-freeze``
tag whose record is not the record in use; the burned seed 2; a seed that the record's primary list
does not name; an arm that is not one of the six; two arms that share a run but not a τ; a model
client that is not strict or shares answers between runs.

**State per run (W5).** Each run, and each repeat, gets a new run id (``new_run_id``: the arm's
fixed id, ``rta.detect.run.run_id_for``, then the UTC start and a random suffix), a new FakeMeko
instance, new datapacks made in it with ``datapack_create`` and probed empty
(``datapack_describe``'s memory count), a new, empty write index in every gateway, and no cached
model answers: the model client keys its answers by the run id, so a new run id finds none.

**Where a run is written.** ``<runs>/<slot>/`` holds an arm's run of a world, where ``<slot>`` is
the arm's fixed id (``run_id_for``); its one repeat is ``<runs>/repeat/<slot>/``. A run first writes
``run.json`` (its run id and how it is run), then on success ``summary.json`` and its outputs, as
``run_world`` writes them, plus the run id, the freeze commit, the datapacks, the degradations and,
for a repeat, the run it replaces (``repeat_of``) and why. A failed run writes ``failure.json`` with
its run id and the reason. ``<runs>/reported-runs.jsonl`` logs every start, failure, completion
and skip, so the failed run, its reason and the repeat are kept next to the result (F8, R5).

**Failures and repeats (F8).** A run fails on a crash (any exception: a model call whose retries
ran out, a pin or CLI mismatch, a failed probe), a rules-only fallback or a write in doubt (the
summary lists it in ``in_doubt``). It is then repeated once, at once, before anything else, with
all of the state above new. A repeat that fails too leaves the pair missing: no second repeat is
made, and the call stops there, so a fault in the set-up cannot use up every pair's repeat. Before
any run, a model client restores its isolated configuration and checks the pin once (no call). A
run whose process stopped (its ``run.json`` without ``summary.json`` or ``failure.json``) is a
failed run: the next call repeats it before anything else, and refuses a selection of worlds and
arms that leaves it out. A completed run or repeat is never run again. Every run already in the
runs directory must have been made under this freeze (run id, freeze commit, τ), or the call is
refused. One process at a time per runs directory.

**Degraded gateways (B12)** are kept as they ran (protocol, "How many worlds run live", step 7) and
listed in each summary's ``degradations``; the frozen report counts the degraded worlds.
"""

from __future__ import annotations

import json
import re
import secrets
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rta import freeze
from rta.detect.memory import MemoryMode
from rta.detect.pipeline import write_jsonl
from rta.detect.poisoning import Poisoning
from rta.detect.run import AGENT_NAMES, check_runnable, replay_world, run_id_for
from rta.detect.run_meta import run_fields
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.pack_names import pack_prefix
from rta.seeds import BURNED_SEEDS
from rta.world import SeedNotAllowedError
from rta.world.generator import dumps_json

REPEAT_DIR = "repeat"  # rta.eval.frozen reads a repeat from <runs>/repeat/<slot>
RUN_LOG = "reported-runs.jsonl"
STARTED = "run.json"
FAILURE = "failure.json"
SUMMARY = "summary.json"
BACKEND = "fake"
_RUN_ID_TAIL = re.compile(r"-\d{8}T\d{6}Z-[0-9a-f]{6}")
_REASON_LIMIT = 500
PREFLIGHT_SCOPE = "rta-reported-preflight"  # the model client's check before any run; no call


class ReportedRunRefused(ValueError):
    """The reported runs cannot start; nothing was built or run."""


def new_run_id(seed: int, memory: str, agents: str, poisoning: str = "none", *, clock: Any = None) -> str:
    """A run id no run had (W5): the arm's fixed id, the UTC start and a random suffix."""
    now = (clock or (lambda: datetime.now(UTC)))()
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{run_id_for(seed, memory, agents, poisoning)}-{stamp}-{secrets.token_hex(3)}"


def is_run_id_of(run_id: Any, slot: str) -> bool:
    """Whether ``run_id`` is a run id ``new_run_id`` makes for the arm and world ``slot`` names."""
    return (
        isinstance(run_id, str)
        and run_id.startswith(slot)
        and _RUN_ID_TAIL.fullmatch(run_id[len(slot) :]) is not None
    )


def reported_worlds(record: freeze.FreezeRecord) -> list[int]:
    """The worlds the reported runs use: the primary test's list, which every confirmatory list
    equals (FakeMeko over seeds 3-22, checked by ``rta.freeze``). Tests replace this function to
    stand development worlds in for the reported ones, as they do ``rta.eval.frozen``'s."""
    return list(record.confirmatory["primary"].seeds)


def plan(
    arms: Iterable[str], seeds: Sequence[int] | None, agents: str | None
) -> tuple[freeze.FreezeRecord, str, list[int], list[tuple[Any, list[str], int]]]:
    """Every check that can refuse, before any world is built: the record, the tag, the seeds and
    the arms. Returns the record, the freeze commit, the seeds and one (arm, arms served, τ) per
    run, in arm order."""
    from rta.eval import frozen
    from rta.eval.arms import arm_by_name

    try:
        record = freeze.load_record()
    except freeze.FreezeRecordError as exc:
        raise ReportedRunRefused(f"the tuning freeze record is not valid: {exc}") from None
    if record is None:
        raise ReportedRunRefused(
            "no tuning freeze record (rta/tuning-freeze.json): the reported runs start only after the freeze"
        )
    allowed = reported_worlds(record)
    chosen = list(allowed) if seeds is None else list(dict.fromkeys(seeds))
    if not chosen:
        raise ReportedRunRefused("no worlds")
    for seed in chosen:
        if seed in BURNED_SEEDS:
            raise ReportedRunRefused(f"seed {seed} is burned: it is never run, before or after the freeze")
        if seed not in allowed:
            raise ReportedRunRefused(
                f"seed {seed} is not a reported world of the freeze record's primary test"
            )
        try:
            check_runnable(seed)
        except (SeedNotAllowedError, ValueError) as exc:
            raise ReportedRunRefused(str(exc)) from None
    try:
        wanted = [arm_by_name(name).with_agents(agents) for name in dict.fromkeys(arms)]  # type: ignore[arg-type]
    except ValueError as exc:
        raise ReportedRunRefused(str(exc)) from None
    if not wanted:
        raise ReportedRunRefused("no arms")
    try:
        commit = frozen.freeze_commit(record)
    except frozen.FrozenEvalError as exc:
        raise ReportedRunRefused(str(exc)) from None
    runs: dict[tuple[str, str, str], tuple[Any, list[str], int]] = {}
    for arm in wanted:
        tau = record.tau(arm.name, BACKEND)
        if arm.run_key in runs:
            _first, served, other = runs[arm.run_key]
            if other != tau:
                raise ReportedRunRefused(
                    f"arms {served[0]} and {arm.name} share one run but not a τ ({other}, {tau})"
                )
            served.append(arm.name)
            continue
        runs[arm.run_key] = (arm, [arm.name], tau)
    return record, commit, chosen, list(runs.values())


def _check_client(runner: Any, model: bool) -> None:
    if not model:
        return
    if runner is None:
        raise ReportedRunRefused("the model arms need a model client")
    if callable(runner):  # a bare runner (tests) has no CLI, no cache and no fallback setting
        return
    if not getattr(runner, "strict", False):
        raise ReportedRunRefused(
            "a reported run never falls back to the rules: the model client must be strict"
        )
    if getattr(runner, "cache_mode", "run") == "shared":
        raise ReportedRunRefused(
            "a reported run starts with no cached model answers: use --model-cache run or off, not shared"
        )
    if getattr(runner, "cli", None) is not None:
        # Restore the isolated configuration and check the pin once before any run, with no model
        # call: a set-up fault would otherwise fail every model run and its repeat.
        try:
            runner.begin_run(PREFLIGHT_SCOPE)
        except Exception as exc:  # the pin, the CLI version or the isolated configuration
            raise ReportedRunRefused(f"the model client is not ready: {_reason(exc)}") from None


class _Log:
    """``<runs>/reported-runs.jsonl``: one JSON line per event, appended and flushed at once."""

    def __init__(self, runs: Path) -> None:
        self.path = runs / RUN_LOG

    def write(self, event: str, **fields: Any) -> None:
        line = {"event": event, "at": datetime.now(UTC).isoformat(timespec="seconds"), **fields}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, sort_keys=True, ensure_ascii=True) + "\n")
            handle.flush()


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _state(directory: Path) -> str:
    """``new`` (never started), ``done`` (completed, not failed) or ``failed``."""
    if not directory.exists():
        return "new"
    if (directory / FAILURE).exists():
        return "failed"
    summary = _read_json(directory / SUMMARY)
    if summary is None:
        return "failed"  # started, never completed: its process stopped
    return "failed" if summary_failure(summary) else "done"


def summary_failure(summary: Mapping[str, Any]) -> str | None:
    """The failure a completed run's summary shows: a rules-only fallback or memory writes in
    doubt (``in_doubt``). ``rta.eval.frozen`` reads failures the same way."""
    stats = summary.get("stats")
    model = stats.get("model") if isinstance(stats, dict) else None
    fallbacks = model.get("fallbacks") if isinstance(model, dict) else 0
    if fallbacks:
        return f"rules-only fallback in {fallbacks} channel observations"
    doubt = summary.get("in_doubt")
    if doubt:
        return f"memory writes in doubt: {', '.join(map(str, doubt))}"
    return None


def _degradations(gateways: Mapping[str, MemoryGateway]) -> list[dict[str, Any]]:
    """Every refusal that degraded a gateway of the run, with its bucket and time (B12)."""
    return [
        {"agent": name, "reason": d.reason, "tool": d.tool, "bucket": d.bucket, "at": d.at.isoformat()}
        for name, gateway in gateways.items()
        for d in gateway.degradations
    ]


# The model client's advice to start a failed run again from its cached answers does not hold here:
# a repeat gets a new run id and no cached answer (as on the live path, rta.detect.live).
_RESUME_ADVICE = (
    " Start it again to resume from the cached answers.",
    " (an infrastructure failure: run it again)",
)


def _reason(exc: BaseException) -> str:
    message = str(exc)
    for advice in _RESUME_ADVICE:
        message = message.replace(advice, "")
    text = f"crash: {type(exc).__name__}: {message}"
    return text if len(text) <= _REASON_LIMIT else text[: _REASON_LIMIT - 3] + "..."


async def _fresh_gateways(
    run_id: str, poisoning: str, made: list[dict[str, str]]
) -> dict[str, MemoryGateway]:
    """A new FakeMeko, new datapacks made in it with ``datapack_create``, probed empty, and one
    gateway per agent on them, each with a new, empty write index (W5)."""
    fake = FakeMeko(verbatim_extraction=Poisoning(poisoning) is not Poisoning.NONE)
    setup = MemoryGateway(fake, FAKE_DATAPACKS, agent_id="rta-setup", run_id=f"{run_id}-setup")
    try:
        packs = await setup.create_datapacks(pack_prefix(run_id))
    finally:
        await setup.aclose()
    if packs is None:
        raise RuntimeError("new datapacks could not be made: the set-up gateway degraded")
    made.append({"signals": str(packs.signals), "patterns": str(packs.patterns)})
    gateways = {
        name: MemoryGateway(fake, packs, agent_id=f"rta-{name}", run_id=run_id) for name in AGENT_NAMES
    }
    for pack in ("signals", "patterns"):
        count = await gateways["decider"].count_memories(pack)  # type: ignore[arg-type]
        if count != 0:
            for gateway in gateways.values():
                await gateway.aclose()
            raise RuntimeError(f"failed probe: the new {pack} datapack holds {count} memories")
    return gateways


async def _one_run(
    seed: int,
    arm: Any,
    served: list[str],
    tau: int,
    directory: Path,
    log: _Log,
    *,
    commit: str,
    runner: Any,
    repeat_of: str | None = None,
    repeat_reason: str | None = None,
) -> tuple[str, str | None]:
    """One run of ``arm`` on ``seed`` into ``directory``: returns its run id and its failure, or
    ``None`` when it completed."""
    run_id = new_run_id(seed, arm.memory, arm.agents, arm.poisoning)
    directory.mkdir(parents=True)  # never an existing directory: a run is never written twice
    started = {
        "run_id": run_id, "seed": seed, "arms": served, "agents": arm.agents, "memory": arm.memory,
        "poisoning": arm.poisoning, "cutoff": tau, "backend": BACKEND, "tuning_freeze_commit": commit,
        "repeat_of": repeat_of, "started": datetime.now(UTC).isoformat(timespec="seconds"),
    }  # fmt: skip
    (directory / STARTED).write_bytes(dumps_json(started))
    log.write("start", **{k: started[k] for k in ("run_id", "seed", "arms", "repeat_of")},
              directory=str(directory))  # fmt: skip
    made: list[dict[str, str]] = []
    opened: list[dict[str, MemoryGateway]] = []

    async def replay() -> Any:
        gateways = None
        if MemoryMode(arm.memory) is not MemoryMode.OFF:
            gateways = await _fresh_gateways(run_id, arm.poisoning, made)
            opened.append(gateways)
        return await replay_world(
            seed, memory=arm.memory, agents=arm.agents, cutoff=tau, runner=runner, poisoning=arm.poisoning,
            run_id=run_id, gateways=gateways,
        )  # fmt: skip

    start = time.perf_counter()
    failure: str | None = None
    try:
        if arm.agents == "model" and hasattr(runner, "prefetch"):
            # Collects this run's case inputs (on its own new FakeMeko and datapacks) and asks them in
            # parallel under this run's id; the replay below uses those answers, its own.
            await runner.prefetch(replay)
        _world, result = await replay()
    except Exception as exc:  # every crash is an infrastructure failure (F8)
        failure = _reason(exc)
    if failure is None:
        seconds = time.perf_counter() - start
        gateways = opened[-1] if opened else {}
        write_jsonl(directory / "decisions.jsonl", result.decisions)
        write_jsonl(directory / "trace.jsonl", result.traces)
        if Poisoning(arm.poisoning) is not Poisoning.NONE:
            write_jsonl(directory / "injected_decisions.jsonl", result.injected_decisions)
        summary = {
            "run_id": run_id,
            "seed": seed,
            "agents": arm.agents,
            **run_fields(
                memory=arm.memory,
                poisoning=arm.poisoning,
                cutoff=tau,
                seconds=seconds,
                decisions=directory / "decisions.jsonl",
            ),
            "backend": BACKEND,
            "tuning_freeze_commit": commit,
            "datapacks": made[-1:],  # the run's own; a prefetch's are new as well and never used again
            "write_index": "new and empty in every gateway",
            "degradations": _degradations(gateways),
            # Writes whose outcome is unknown: the run failed (F8), and the summary says so itself.
            "in_doubt": [f"{name}: {d.kind} {d.key}" for name, g in gateways.items() for d in g.in_doubt()],
            "repeat_of": repeat_of,
            "repeat_reason": repeat_reason,
            "stats": result.stats,
        }
        (directory / SUMMARY).write_bytes(dumps_json(summary))
        failure = summary_failure(summary)
    if failure is not None:
        (directory / FAILURE).write_bytes(dumps_json({"run_id": run_id, "failure": failure}))
        log.write("failed", run_id=run_id, seed=seed, arms=served, failure=failure, repeat_of=repeat_of)
    else:
        log.write("done", run_id=run_id, seed=seed, arms=served, repeat_of=repeat_of)
    return run_id, failure


def _failed_run(directory: Path) -> tuple[str | None, str]:
    """A failed first run's id and reason; one whose process stopped is marked failed here."""
    failure = _read_json(directory / FAILURE)
    started = _read_json(directory / STARTED) or {}
    if failure is not None:
        return failure.get("run_id") or started.get("run_id"), str(failure.get("failure"))
    summary = _read_json(directory / SUMMARY)
    reason = summary_failure(summary) if summary else None
    reason = reason or "the run did not finish (its process stopped)"
    run_id = started.get("run_id")
    (directory / FAILURE).write_bytes(dumps_json({"run_id": run_id, "failure": reason}))
    return run_id, reason


def _existing(
    runs: Path, record: freeze.FreezeRecord, commit: str, agents: str | None
) -> list[tuple[int, str]]:
    """Check every run already under ``runs`` against this freeze, before anything runs: each one
    started (``run.json``) for any arm on any of the record's worlds must have a run id of its arm
    and world, this freeze commit and the arm's frozen τ, or the call is refused (a runs directory
    serves one freeze). Returns the (seed, arm id) whose first run failed and has no repeat yet:
    their repeats come before anything else."""
    from rta.eval.arms import ARMS

    slots: dict[tuple[int, str], set[int]] = {}
    for seed in reported_worlds(record):
        for arm in ARMS:
            arm = arm.with_agents(agents)  # type: ignore[arg-type]
            slot = run_id_for(seed, arm.memory, arm.agents, arm.poisoning)
            slots.setdefault((seed, slot), set()).add(record.tau(arm.name, BACKEND))
    pending = []
    for (seed, slot), taus in slots.items():
        for directory in (runs / slot, runs / REPEAT_DIR / slot):
            if not directory.exists():
                continue
            started = _read_json(directory / STARTED) or {}
            problems = []
            if not is_run_id_of(started.get("run_id"), slot):
                problems.append(f"run id {started.get('run_id')!r}")
            if started.get("tuning_freeze_commit") != commit:
                problems.append(f"freeze commit {started.get('tuning_freeze_commit')!r}")
            if started.get("cutoff") not in taus:
                problems.append(f"cutoff {started.get('cutoff')!r}")
            if problems:
                raise ReportedRunRefused(
                    f"{directory} was not made by rta reported under this freeze ({', '.join(problems)});"
                    " a runs directory serves one freeze: use a new one"
                )
        if _state(runs / slot) == "failed" and _state(runs / REPEAT_DIR / slot) == "new":
            pending.append((seed, slot))
    return pending


async def run_reported(
    runs: Path,
    *,
    arms: Iterable[str] = ("B0", "A", "B", "C", "D", "D-naive"),
    seeds: Sequence[int] | None = None,
    runner: Any = None,
    agents: str | None = None,
    on_run: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run ``arms`` once on each reported world (``seeds``: a subset of the record's, default all)
    into ``runs``, repeating a failed run once at once (module docstring). ``runner`` is the model
    client for the model arms. ``agents="rules"`` is the rules shape, for tests and development
    only. ``on_run`` receives each run's entry as it ends. A repeat that fails leaves its pair
    missing and ends the call, so a fault in the set-up cannot use up the other pairs' repeats.
    Returns every entry and the missing pairs; raises ``ReportedRunRefused`` before anything is
    built or written."""
    record, commit, chosen, runs_plan = plan(arms, seeds, agents)
    _check_client(runner, any(arm.agents == "model" for arm, _, _ in runs_plan))
    pending = _existing(runs, record, commit, agents) if runs.exists() else []
    wanted = {(seed, run_id_for(seed, arm.memory, arm.agents, arm.poisoning)) for seed in chosen
              for arm, _, _ in runs_plan}  # fmt: skip
    outside = [slot for seed, slot in pending if (seed, slot) not in wanted]
    if outside:
        raise ReportedRunRefused(
            f"{outside[0]} failed and has no repeat yet; its repeat comes before anything else:"
            " include its world and arm (--seeds, --arms)"
        )
    runs.mkdir(parents=True, exist_ok=True)
    log = _Log(runs)
    entries: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []

    def note(entry: dict[str, Any]) -> None:
        entries.append(entry)
        if on_run is not None:
            on_run(entry)

    async def one(seed: int, arm: Any, served: list[str], tau: int) -> bool:
        """The arm's run of the world and, if it fails, its repeat; False when the pair is missing."""
        slot = run_id_for(seed, arm.memory, arm.agents, arm.poisoning)
        first, repeat = runs / slot, runs / REPEAT_DIR / slot
        base = {"seed": seed, "arms": served, "slot": slot}
        state = _state(first)
        if state == "done":
            log.write("skipped", seed=seed, arms=served, directory=str(first), why="completed earlier")
            note({**base, "status": "completed earlier", "directory": str(first)})
            return True
        if state == "new":
            run_id, failure = await _one_run(seed, arm, served, tau, first, log, commit=commit, runner=runner)
            note({**base, "status": "failed" if failure else "done", "run_id": run_id,
                  "failure": failure, "directory": str(first)})  # fmt: skip
            if failure is None:
                return True
            failed_id, reason = run_id, failure
        else:
            failed_id, reason = _failed_run(first)
        repeat_state = _state(repeat)
        if repeat_state == "done":
            log.write("skipped", seed=seed, arms=served, directory=str(repeat), why="repeated earlier")
            note({**base, "status": "repeated earlier", "directory": str(repeat)})
            return True
        if repeat_state == "failed":
            missing.append({**base, "failure": "the repeat failed too; no second repeat"})
            log.write("missing", seed=seed, arms=served, why="the repeat failed too")
            return True  # missing since an earlier call, which stopped then
        run_id, failure = await _one_run(
            seed, arm, served, tau, repeat, log, commit=commit, runner=runner,
            repeat_of=failed_id, repeat_reason=reason,
        )  # fmt: skip
        note({**base, "status": "repeat failed" if failure else "repeat done", "run_id": run_id,
              "repeat_of": failed_id, "failure": failure, "directory": str(repeat)})  # fmt: skip
        if failure is None:
            return True
        missing.append({**base, "failure": f"the repeat failed too: {failure}"})
        log.write("missing", seed=seed, arms=served, why="the repeat failed too")
        return False

    order = [(seed, arm, served, tau) for seed in chosen for arm, served, tau in runs_plan]
    slot_of = {id(item): (item[0], run_id_for(item[0], item[1].memory, item[1].agents, item[1].poisoning))
               for item in order}  # fmt: skip
    first = [item for item in order if slot_of[id(item)] in pending]  # repeats owed by an earlier call
    rest = [item for item in order if slot_of[id(item)] not in pending]
    for item in [*first, *rest]:
        if not await one(*item):
            log.write("stopped", why="a repeat failed: check the set-up before the next call")
            break
    return {"tuning_freeze_commit": commit, "seeds": chosen, "runs": entries, "missing": missing}
