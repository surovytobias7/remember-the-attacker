"""Run the pipeline on one generated world and write its outputs: a tuning or development world,
or, after the tuning freeze, a reported world its record names.

The detector reads the accounts and the events, the analyst feed from the confirmed campaigns
(``rta.detect.feed``), and nothing else. ``replay_world`` runs in memory; ``run_world`` also writes
the outputs. Scoring against the labels happens
afterwards, from the in-memory world, and never feeds back into the run.

``store`` picks where the exact joins and results live: ``memory`` (the default) keeps them in
process, ``postgres`` in the event store (``rta.detect.store_backend``), with identical decisions.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from rta.config import MekoMode, Settings
from rta.detect.agents import Runner, make_agents, model_stats
from rta.detect.decision_record import open_records
from rta.detect.feed import feed_from_campaigns
from rta.detect.meko_trace import open_trace
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pattern_cards import CURATOR, attach_cards, check_cards
from rta.detect.pipeline import DEFAULT_CUTOFF, Pipeline, RunResult, write_jsonl
from rta.detect.poisoning import Poisoning, injected_events, summarize
from rta.detect.retrieval_gaps import attach_gaps, check_gaps
from rta.detect.run_meta import run_fields
from rta.detect.score import pooled_cutoff, score_run, shown_waves, smallest_cutoff_within
from rta.memory import FakeMeko, MemoryGateway, open_gateway
from rta.playbooks import attach_playbooks
from rta.world import (
    BURNED_SEEDS,
    REPORTED_SEEDS,
    TUNING_SEEDS,
    SeedNotAllowedError,
    WorldData,
    check_seed,
    generate,
    write_world,
)
from rta.world.generator import dumps_json

if TYPE_CHECKING:
    from rta.detect.showcase_store import KeptStore

# The development worlds of the protocol's pilot ("Pilot on development worlds"). Seeds 3-22 are
# the reported worlds and must not be generated before the tuning freeze, so no run accepts them
# until the freeze record unlocks them (check_runnable).
DEVELOPMENT_SEEDS = tuple(range(100, 120))
# The agents of a run, each with its own Meko gateway when memory is on.
AGENT_NAMES = ("decider", "login", "device", "transaction", "support")
RUNNABLE_SEEDS = (*TUNING_SEEDS, *DEVELOPMENT_SEEDS)


def check_runnable(seed: int) -> None:
    """Refuse a seed no run may use: every run accepts the tuning seeds 0-1 and the development
    seeds 100-119, and a reported seed (3-22) only once the valid tuning freeze record names it
    (``rta.world.check_seed`` asks the record). Raises ``ValueError``, or its subclass
    ``SeedNotAllowedError`` for a reported seed."""
    if seed in RUNNABLE_SEEDS:
        return
    if seed in REPORTED_SEEDS or seed in BURNED_SEEDS:  # check_seed refuses the burned seed 2 always
        try:
            check_seed(seed)
        except SeedNotAllowedError as exc:
            tail = "Runs" if seed in BURNED_SEEDS else "Until then, runs"  # seed 2: never, not "until"
            raise SeedNotAllowedError(
                f"{exc} {tail} accept the tuning seeds 0-1 and the development seeds 100-119."
            ) from None
        return
    raise ValueError(
        "only the tuning seeds 0-1, the development seeds 100-119 and, after the tuning freeze, the "
        "reported seeds its record names may be run"
    )


def require_strict(runner: Any, seed: int) -> None:
    """Refuse, before any call, a tuning run whose model client could fall back to the rules (the
    protocol's "No rules-only fallback"). A client without a CLI only plans and calls nothing; a
    bare runner (tests) has no fallback setting; a development world may fall back."""
    if seed not in TUNING_SEEDS or callable(runner) or getattr(runner, "cli", None) is None:
        return
    if not runner.strict:
        raise ValueError(
            f"tuning world {seed} runs with no rules-only fallback: the model client must be strict"
        )


def checked_record(seed: int, record: dict[str, Any] | None) -> dict[str, Any] | None:
    """A tuning run's model record from a client, after checking that it ran strict and no call
    fell back to the rules (a strict client fails the run first, so this only guards it)."""
    if record is None or seed not in TUNING_SEEDS:
        return record
    from rta.detect.claude_cli import ModelRunFailed

    if record.get("fallbacks", 0) or not record.get("no_fallback"):
        raise ModelRunFailed(
            f"tuning world {seed}: {record.get('fallbacks', 0)} model calls fell back to the rules or"
            " could have; a tuning run never falls back (an infrastructure failure: run it again)"
        )
    return record


class Store(StrEnum):
    """Where the prefilter's exact joins, the confirmed indicators and the results live."""

    MEMORY = "memory"  # dictionaries in process; nothing is written to a database
    POSTGRES = "postgres"  # the event store (RTA_DATABASE: a URL or Meko AMP)


async def replay_world(
    seed: int,
    *,
    memory: str = "patterns",
    agents: Literal["rules", "model"] = "rules",
    cutoff: int | None = None,
    settings: Settings | None = None,
    runner: Runner | None = None,
    poisoning: str = "none",
    store: str = "memory",
    run_id: str | None = None,
    gateways: Mapping[str, MemoryGateway] | None = None,
    playbooks: bool = False,
    meko_trace: bool = False,
    pattern_cards: bool = False,
    retrieval_gaps: bool = False,
    on_agents: Callable[[Mapping[str, Any]], None] | None = None,
    extras_on_own_gateways: bool = False,
    event_store: KeptStore | None = None,
    complete_turns: bool = False,
) -> tuple[WorldData, RunResult]:
    """Replay one world in memory and write no file (with the default ``store="memory"``, nothing
    at all; ``store="postgres"`` writes the run to the event store, see below). The detector gets
    the accounts, the events (both as they would be read back from their files) and the analyst
    feed, and nothing else; the world is returned for scoring afterwards.

    ``poisoning`` selects the poisoning arms of H6 (``rta.detect.poisoning``): ``governed`` is arm
    D and ``naive`` arm D-naive, both on arm C's memory (``patterns``) with the scripted injections
    and FakeMeko's simulated verbatim extraction. Their injected contacts' decisions are kept apart
    in ``result.injected_decisions``, so ``result.decisions`` stays one per world event, and
    ``result.stats["poisoning"]`` summarises the run. ``none`` (the default) replays as before.

    ``store="postgres"`` runs the exact joins and the confirmed indicators on the event store and
    writes the run's cases, decisions and pattern registry there (``rta.detect.store_backend``);
    ``result.stats["store"]`` says what it wrote. Decisions and traces are the same as in
    process. The poisoning arms' injected contacts are not world events, so they run in process
    only.

    With model agents on a tuning world, the client must be strict (``require_strict``, checked
    before any call) and the run's record must show no fallback (``checked_record``): the
    protocol allows no rules-only fallback in tuning runs. This holds for every entry point that
    replays a world (``run_world``, ``fit_world_pair``, the model runs and the harness).

    ``run_id`` and ``gateways`` are the live path's hook (``rta.detect.live``): a run's own run id
    and its agents' gateways, already opened on the run's new datapacks (live Meko, or FakeMeko in
    a dry run). They are closed here, as the run's own are. Without them the run id is
    ``run_id_for``'s and memory is a new FakeMeko. ``on_agents`` is the guided live tuning run's
    hook (``rta.detect.tuning``): it is called once with the channel agents, before any call.

    ``playbooks`` (opt-in, off in every arm; docs/playbooks.md) adds the fraud-playbook
    explanation to each case update's trace line and decision turn. With memory ``patterns`` the
    playbooks are first uploaded to FakeMeko's knowledge base through the decider's gateway, so
    the explanation comes from the knowledge-base passages of each update's own pattern search;
    otherwise it is ranked in process and no Meko call is added. Decisions are the same either
    way; the traces, the run statistics and, with the upload, the run's Meko calls are not.

    ``meko_trace`` (opt-in, off in every arm; ``rta.detect.meko_trace``) stores a case file per
    case update as a Meko artifact, names its sha256 in the decision turn and the trace line, and
    sends model agents' token counts with ``track_token_usage``. Decisions are the same either way.

    ``pattern_cards`` (opt-in, off in every arm; ``rta.detect.pattern_cards``) writes each confirmed
    pattern down as a card in FakeMeko's knowledge base, through a gateway of its own, and names the
    cards of the patterns a case update counts in its trace line and decision turn. It needs memory
    ``patterns`` and, without ``extras_on_own_gateways``, the replay's own FakeMeko. Decisions are the
    same either way.

    ``retrieval_gaps`` (opt-in, off in every arm; ``rta.detect.retrieval_gaps``) records, for each
    flagged or stepped-up case update without a confirmed pattern, what was searched, what came back
    and what would close the gap, and checks each later confirmation against the open gaps. The same
    needs as ``pattern_cards``. Decisions are the same either way.

    ``extras_on_own_gateways`` lets a run that brings its own ``gateways`` use the two extras above;
    ``gateways`` then holds the curator's too. Only the live showcase asks for it
    (``rta.detect.showcase``, docs/live-showcase.md): no arm, and not ``rta run``.

    ``event_store`` is the live showcase's too (``rta.detect.showcase_store``): an event store opened for
    this run before its datapacks were made, used and closed as ``store="postgres"``'s own.

    ``complete_turns`` (opt-in, off in every arm; ``rta.detect.decision_record``) logs the whole decision
    in each decision turn, in conversations of 40 turns. Only the live showcase asks for it.
    Decisions and metered calls are the same either way."""
    check_runnable(seed)
    mode = MemoryMode(memory)
    arm = Poisoning(poisoning)
    backend_kind = Store(store)
    if arm is not Poisoning.NONE and mode is not MemoryMode.PATTERNS:
        raise ValueError("the poisoning arms are arm C's memory (patterns) plus the injections")
    if pattern_cards:
        check_cards(mode.value, gateways is not None and not extras_on_own_gateways)
    if retrieval_gaps:
        check_gaps(mode.value, gateways is not None and not extras_on_own_gateways)
    if arm is not Poisoning.NONE and backend_kind is not Store.MEMORY:
        raise ValueError(
            "the poisoning arms run in process only: their injected contacts are not in the world"
        )
    cutoff = DEFAULT_CUTOFF if cutoff is None else cutoff
    run_id = run_id or run_id_for(seed, memory, agents, poisoning)
    world = generate(seed)
    accounts = json.loads(json.dumps(world.accounts))
    events = json.loads(json.dumps(world.events))
    feed = feed_from_campaigns(world.campaigns)
    start = world.config.world.start
    injected = injected_events(start) if arm is not Poisoning.NONE else []
    if {e["event_id"] for e in injected} & {e["event_id"] for e in events}:
        raise ValueError("an injected contact's id is taken by an event of the world")  # pragma: no cover

    given, gateways = gateways, {}
    if given is not None:
        curated = extras_on_own_gateways and (pattern_cards or retrieval_gaps)
        if mode is MemoryMode.OFF or set(given) != {*AGENT_NAMES, *([CURATOR] if curated else [])}:
            raise ValueError("a run's own gateways are one per agent, and only with memory on")
        gateways = dict(given)
    elif mode is not MemoryMode.OFF:
        settings = settings or Settings()
        if settings.meko_mode is not MekoMode.FAKE:
            # This slice has no per-run Meko budget yet, so it never spends quota.
            raise ValueError("rta run uses FakeMeko only for now; set RTA_MEKO_MODE=fake (the default)")
        # One store shared by every agent of the run; the poisoning arms' simulated extraction.
        fake = FakeMeko(verbatim_extraction=arm is not Poisoning.NONE)
        for name in (*AGENT_NAMES, CURATOR) if pattern_cards or retrieval_gaps else AGENT_NAMES:
            gateways[name] = open_gateway(settings, agent_id=f"rta-{name}", run_id=run_id, fake=fake)
    backend: Any = event_store
    if backend is None and backend_kind is Store.POSTGRES:
        from rta.detect.store_backend import StoreBackend

        try:
            settings = settings or Settings()
            backend = StoreBackend.open(
                settings, world, run_id, arm=mode.value,
                meko_mode=settings.meko_mode.value if mode is not MemoryMode.OFF else "none",
                config={"memory": mode.value, "agents": agents, "cutoff": cutoff, "store": "postgres"},
            )  # fmt: skip
        except BaseException:
            for gateway in gateways.values():
                await gateway.aclose()
            raise
    shared = (backend.memory if backend else SharedMemory)(mode, gateways, poisoning=arm)
    try:
        uploads = await attach_playbooks(shared, gateways.get("decider")) if playbooks else []
        if pattern_cards:
            attach_cards(shared, gateways)
        if retrieval_gaps:
            attach_gaps(shared, gateways)
        records = await open_records(run_id, shared, gateways, enabled=complete_turns)
        channel_agents = make_agents(agents, runner, run_id=run_id)  # model: restores and checks the pin
        if on_agents is not None:
            on_agents(channel_agents)
        client = _client(channel_agents)
        if client is not None:
            require_strict(client, seed)
    except BaseException:
        for gateway in gateways.values():
            await gateway.aclose()
        if backend is not None:
            backend.close()
        raise
    trace = open_trace(run_id, gateways, client, enabled=meko_trace)
    pipeline = Pipeline(
        accounts, channel_agents, shared, feed, run_id=run_id, cutoff=cutoff,
        reuse=backend.reuse if backend else None, trace=trace, records=records,
    )  # fmt: skip
    try:
        result = await pipeline.run([*events, *injected])
        if backend is not None:
            result.stats["store"] = backend.finish(result)
    finally:
        for gateway in gateways.values():
            await gateway.aclose()
        if backend is not None:
            backend.close()
    if playbooks:
        result.stats["playbooks"]["uploaded"] = [u.as_stat() for u in uploads]
    if agents == "model":
        result.stats["model"] = model_stats(channel_agents)
        if client is not None and client.cli is not None:
            checked_record(seed, result.stats["model"])
    if arm is not Poisoning.NONE:
        # The injected contacts are not the world's events and no customer sent them: their
        # decisions are kept apart, so the run's decisions stay one per world event.
        ids = {e["event_id"] for e in injected}
        result.injected_decisions = [d for d in result.decisions if d["event_id"] in ids]
        result.decisions = [d for d in result.decisions if d["event_id"] not in ids]
        result.stats["poisoning"] = {
            **summarize(result.traces, result.decisions, start, arm),
            "contact_turns_logged": shared.contact_turns,
        }
    return world, result


def _client(channel_agents: dict[str, Any]) -> Any:
    """The run's model client (``ModelClient``), or None for rules agents or a bare runner."""
    runner = getattr(next(iter(channel_agents.values())), "runner", None)
    return None if runner is None or callable(runner) else runner


def run_id_for(seed: int, memory: str, agents: str, poisoning: str = "none") -> str:
    run_id = f"seed-{seed}-memory-{MemoryMode(memory).value}-{agents}"
    arm = Poisoning(poisoning)
    return run_id if arm is Poisoning.NONE else f"{run_id}-poisoning-{arm.value}"


async def run_world(
    seed: int,
    out: Path,
    *,
    memory: str = "patterns",
    agents: Literal["rules", "model"] = "rules",
    cutoff: int | None = None,
    settings: Settings | None = None,
    runner: Runner | None = None,
    poisoning: str = "none",
    store: str = "memory",
    playbooks: bool = False,
    meko_trace: bool = False,
    pattern_cards: bool = False,
    retrieval_gaps: bool = False,
) -> dict[str, Any]:
    """Replay one world (``replay_world``) and write the world, the decisions, the traces and a
    scored summary under ``out``; a poisoning arm also writes its injected contacts
    (``injections.jsonl``) and their decisions (``injected_decisions.jsonl``); with ``meko_trace``
    also the case files (``case_files.jsonl``)."""
    start = time.perf_counter()
    world, result = await replay_world(
        seed, memory=memory, agents=agents, cutoff=cutoff, settings=settings, runner=runner,
        poisoning=poisoning, store=store, playbooks=playbooks, meko_trace=meko_trace,
        pattern_cards=pattern_cards, retrieval_gaps=retrieval_gaps,
    )  # fmt: skip
    seconds, cut = time.perf_counter() - start, DEFAULT_CUTOFF if cutoff is None else cutoff
    run_id = run_id_for(seed, memory, agents, poisoning)
    directory = out / run_id
    write_world(world, directory / "world")
    if Poisoning(poisoning) is not Poisoning.NONE:
        write_jsonl(directory / "injections.jsonl", injected_events(world.config.world.start))
        write_jsonl(directory / "injected_decisions.jsonl", result.injected_decisions)
    write_jsonl(directory / "decisions.jsonl", result.decisions)
    write_jsonl(directory / "trace.jsonl", result.traces)
    if meko_trace:
        write_jsonl(directory / "case_files.jsonl", result.case_files)
    else:  # never leave an earlier run's case files beside this run's traces
        (directory / "case_files.jsonl").unlink(missing_ok=True)
    waves = shown_waves([seed])  # wave 3 only for a reported world, after the freeze
    score = score_run(world, result.decisions, waves=waves)
    within = smallest_cutoff_within(world, result.decisions, waves=waves)
    meta = run_fields(memory=memory, poisoning=poisoning, cutoff=cut, seconds=seconds,
                      decisions=directory / "decisions.jsonl")  # fmt: skip
    summary = {
        "run_id": run_id,
        "seed": seed,
        "agents": agents,
        **meta,
        "stats": result.stats,
        "score": score,
        "at_smallest_cutoff_within_5pct": {k: v for k, v in within.items() if k != "outcomes"},
    }
    (directory / "summary.json").write_bytes(dumps_json(summary))
    return {**summary, "directory": str(directory)}


async def fit_world_pair(
    out: Path,
    *,
    memory: str = "patterns",
    agents: Literal["rules", "model"] = "rules",
    settings: Settings | None = None,
    runner: Runner | None = None,
    budget: float = 0.05,
    store: str = "memory",
    poisoning: str = "none",
) -> dict[str, Any]:
    """Run both tuning worlds and fit the cutoff on their pooled benign cohorts, as the evaluation
    protocol fits τ ("Operating point"). The runs' own actions use the default cutoff; the fit reads
    their scores, which do not depend on it. With ``poisoning`` the runs are arm D's or D-naive's,
    and the fit reads their world events' decisions only: the injected contacts are not customers'
    events and are kept apart (``replay_world``), so they never enter the benign cohort."""
    runs = []
    for seed in TUNING_SEEDS:
        result = await run_world(
            seed, out, memory=memory, agents=agents, settings=settings, runner=runner, store=store,
            poisoning=poisoning,
        )  # fmt: skip
        lines = (Path(result["directory"]) / "decisions.jsonl").read_text("utf-8").splitlines()
        runs.append((generate(seed), [json.loads(line) for line in lines if line]))
    return pooled_cutoff(runs, budget)
