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
    score_summary: bool = True,
) -> dict[str, Any]:
    """Replay one world and write its outputs. With ``score_summary`` false, ``summary.json`` holds
    only the run's counts and no outcome against the labels (the evaluation harness scores the
    waves it may show itself, and must not write wave-3 outcomes before the tuning freeze)."""
    if seed not in RUNNABLE_SEEDS:
        raise ValueError(
            "only the tuning seeds 0-1 and the development seeds 100-119 may be run before the tuning freeze"
        )
    mode = MemoryMode(memory)
    cutoff = DEFAULT_CUTOFF if cutoff is None else cutoff
    run_id = f"seed-{seed}-memory-{mode.value}-{agents}"
    directory = out / run_id
    world = generate(seed)
    world_dir = directory / "world"
    write_world(world, world_dir)

    accounts = [
        json.loads(line) for line in (world_dir / "accounts.jsonl").read_text("utf-8").splitlines() if line
    ]
    events = read_events(world_dir / "events.jsonl")
    feed = read_feed(world_dir / "campaigns.json")

    gateways: dict[str, MemoryGateway] = {}
    if mode is not MemoryMode.OFF:
        settings = settings or Settings()
        if settings.meko_mode is not MekoMode.FAKE:
            # This slice has no per-run Meko budget yet, so it never spends quota.
            raise ValueError("rta run uses FakeMeko only for now; set RTA_MEKO_MODE=fake (the default)")
        fake = FakeMeko()  # one store shared by every agent of the run
        for name in ("decider", "login", "device", "transaction", "support"):
            gateways[name] = open_gateway(settings, agent_id=f"rta-{name}", run_id=run_id, fake=fake)
    shared = SharedMemory(mode, gateways)
    pipeline = Pipeline(accounts, make_agents(agents, runner), shared, feed, run_id=run_id, cutoff=cutoff)
    try:
        result = await pipeline.run(events)
    finally:
        for gateway in gateways.values():
            await gateway.aclose()

    write_jsonl(directory / "decisions.jsonl", result.decisions)
    write_jsonl(directory / "trace.jsonl", result.traces)
    summary: dict[str, Any] = {"run_id": run_id, "seed": seed, "agents": agents, "stats": result.stats}
    if score_summary:
        within = smallest_cutoff_within(world, result.decisions)
        summary["score"] = score_run(world, result.decisions)
        summary["at_smallest_cutoff_within_5pct"] = {k: v for k, v in within.items() if k != "outcomes"}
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
    score_summary: bool = True,
) -> dict[str, Any]:
    """Run both tuning worlds and fit the cutoff on their pooled benign cohorts, as the evaluation
    protocol fits τ ("Operating point"). The runs' own actions use the default cutoff; the fit reads
    their scores, which do not depend on it."""
    runs = []
    for seed in TUNING_SEEDS:
        result = await run_world(
            seed,
            out,
            memory=memory,
            agents=agents,
            settings=settings,
            runner=runner,
            score_summary=score_summary,
        )
        lines = (Path(result["directory"]) / "decisions.jsonl").read_text("utf-8").splitlines()
        runs.append((generate(seed), [json.loads(line) for line in lines if line]))
    return pooled_cutoff(runs, budget)
