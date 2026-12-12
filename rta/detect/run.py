"""Run the pipeline on one generated tuning or development world and write its outputs.

The detector reads ``accounts.jsonl`` and ``events.jsonl`` from disk, the analyst feed from the
confirmed campaigns (``rta.detect.feed``), and nothing else. Scoring against the labels happens
afterwards, from the in-memory world, and never feeds back into the run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from rta.config import MekoMode, Settings
from rta.detect.agents import Runner, make_agents
from rta.detect.feed import read_feed
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pipeline import DEFAULT_CUTOFF, Pipeline, write_jsonl
from rta.detect.poisoning import Poisoning, injected_events, summarize
from rta.detect.score import pooled_cutoff, score_run, smallest_cutoff_within
from rta.memory import FakeMeko, MemoryGateway, open_gateway
from rta.replay import read_events
from rta.world import TUNING_SEEDS, generate, write_world
from rta.world.generator import dumps_json

# The development worlds of the protocol's pilot ("Pilot on development worlds"). Seeds 2-21 are
# the reported worlds and must not be generated before the tuning freeze, so no run accepts them.
DEVELOPMENT_SEEDS = tuple(range(100, 120))
RUNNABLE_SEEDS = (*TUNING_SEEDS, *DEVELOPMENT_SEEDS)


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
) -> dict[str, Any]:
    """Replay one world and write its outputs. ``poisoning`` selects the poisoning arms of H6
    (``rta.detect.poisoning``): ``governed`` is arm D and ``naive`` arm D-naive, both on arm C's
    memory (``patterns``) with the scripted injections and FakeMeko's simulated verbatim extraction.
    ``none`` (the default) replays exactly as before."""
    if seed not in RUNNABLE_SEEDS:
        raise ValueError(
            "only the tuning seeds 0-1 and the development seeds 100-119 may be run before the tuning freeze"
        )
    mode = MemoryMode(memory)
    arm = Poisoning(poisoning)
    if arm is not Poisoning.NONE and mode is not MemoryMode.PATTERNS:
        raise ValueError("the poisoning arms are arm C's memory (patterns) plus the injections")
    cutoff = DEFAULT_CUTOFF if cutoff is None else cutoff
    run_id = f"seed-{seed}-memory-{mode.value}-{agents}"
    if arm is not Poisoning.NONE:
        run_id += f"-poisoning-{arm.value}"
    directory = out / run_id
    world = generate(seed)
    world_dir = directory / "world"
    write_world(world, world_dir)

    accounts = [
        json.loads(line) for line in (world_dir / "accounts.jsonl").read_text("utf-8").splitlines() if line
    ]
    events = read_events(world_dir / "events.jsonl")
    feed = read_feed(world_dir / "campaigns.json")
    start = world.config.world.start
    injected = injected_events(start) if arm is not Poisoning.NONE else []
    if {e["event_id"] for e in injected} & {e["event_id"] for e in events}:
        raise ValueError("an injected contact's id is taken by an event of the world")  # pragma: no cover

    gateways: dict[str, MemoryGateway] = {}
    if mode is not MemoryMode.OFF:
        settings = settings or Settings()
        if settings.meko_mode is not MekoMode.FAKE:
            # This slice has no per-run Meko budget yet, so it never spends quota.
            raise ValueError("rta run uses FakeMeko only for now; set RTA_MEKO_MODE=fake (the default)")
        # One store shared by every agent of the run; the poisoning arms' simulated extraction.
        fake = FakeMeko(verbatim_extraction=arm is not Poisoning.NONE)
        for name in ("decider", "login", "device", "transaction", "support"):
            gateways[name] = open_gateway(settings, agent_id=f"rta-{name}", run_id=run_id, fake=fake)
    shared = SharedMemory(mode, gateways, poisoning=arm)
    pipeline = Pipeline(accounts, make_agents(agents, runner), shared, feed, run_id=run_id, cutoff=cutoff)
    try:
        result = await pipeline.run([*events, *injected])
    finally:
        for gateway in gateways.values():
            await gateway.aclose()

    if arm is not Poisoning.NONE:
        # The injected contacts are not the world's events and no customer sent them: their
        # decisions are kept apart, so decisions.jsonl stays one line per world event.
        ids = {e["event_id"] for e in injected}
        write_jsonl(directory / "injections.jsonl", injected)
        mine = [d for d in result.decisions if d["event_id"] in ids]
        write_jsonl(directory / "injected_decisions.jsonl", mine)
        result.decisions = [d for d in result.decisions if d["event_id"] not in ids]
        result.stats["poisoning"] = {
            **summarize(result.traces, result.decisions, start, arm),
            "contact_turns_logged": shared.contact_turns,
        }
    write_jsonl(directory / "decisions.jsonl", result.decisions)
    write_jsonl(directory / "trace.jsonl", result.traces)
    score = score_run(world, result.decisions)
    within = smallest_cutoff_within(world, result.decisions)
    summary = {
        "run_id": run_id,
        "seed": seed,
        "agents": agents,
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
) -> dict[str, Any]:
    """Run both tuning worlds and fit the cutoff on their pooled benign cohorts, as the evaluation
    protocol fits τ ("Operating point"). The runs' own actions use the default cutoff; the fit reads
    their scores, which do not depend on it."""
    runs = []
    for seed in TUNING_SEEDS:
        result = await run_world(seed, out, memory=memory, agents=agents, settings=settings, runner=runner)
        lines = (Path(result["directory"]) / "decisions.jsonl").read_text("utf-8").splitlines()
        runs.append((generate(seed), [json.loads(line) for line in lines if line]))
    return pooled_cutoff(runs, budget)
