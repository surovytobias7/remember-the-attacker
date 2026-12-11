"""Run the pipeline on one generated tuning world and write its outputs.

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
from rta.detect.score import score_run, smallest_cutoff_within
from rta.memory import FakeMeko, MemoryGateway, open_gateway
from rta.replay import read_events
from rta.world import TUNING_SEEDS, generate, write_world
from rta.world.generator import dumps_json


async def run_world(
    seed: int,
    out: Path,
    *,
    memory: str = "patterns",
    agents: Literal["rules", "model"] = "rules",
    cutoff: int | None = None,
    settings: Settings | None = None,
    runner: Runner | None = None,
) -> dict[str, Any]:
    if seed not in TUNING_SEEDS:
        raise ValueError("only the tuning seeds 0 and 1 may be run before the tuning freeze")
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
