"""The model runs on worlds whose returning attackers reuse no exact identifier (``rta noreusemodel``;
docs/no-reuse-model.md holds the rule, written before the first model call).

The worlds are ``rta.detect.noreuse``'s: the stress study's variant ``reuse-0-shown-ring-0``, development
seeds 100-119 only, up to the first second of wave 3, which is held out there and never reaches a replay.
Each world runs once without memory (arm A) and once with arm C's memory (signals and patterns), with the
study's model agents, at the cutoffs that the freeze record holds for these two arms. The memory is a new
FakeMeko per run, built here without settings, so nothing can reach live Meko.

- **One run per world and arm.** A run has a fixed id, and its answers are kept under that id, so no run
  gets another run's answers. A complete run is never run again.
- **No fallback.** The client must be strict: a call whose retries ran out fails the run, and a failed run
  writes nothing.
- **Resuming.** A run that failed or was killed is started again under its id. It gets every answer it
  already had from the answer cache and asks only the rest. The attempt log (``rta.detect.model_client``)
  goes on in the same file, so the run's record counts the calls of all its starts (:func:`log_counts`).
- **No score.** A run writes its decisions, its traces and a record of how it was made.
  ``rta.eval.noreuse_model`` counts, and only once all 40 runs are complete.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from rta.detect import noreuse
from rta.detect.agents import make_agents, model_stats
from rta.detect.feed import feed_from_campaigns
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.model_client import DEFAULT_LOG_DIR, ModelClient
from rta.detect.model_launch import (
    SUMMARY,
    RunRefused,
    check_client,
    code_version,
    digest,
    log_counts,
    states,
    write_summary,
)
from rta.detect.model_launch import one_at_a_time as one_at_a_time  # the command takes it from here
from rta.detect.model_pin import load as load_pin
from rta.detect.pipeline import Pipeline, RunResult, write_jsonl
from rta.detect.run import AGENT_NAMES
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.world.generator import dumps_json

SCHEMA = "rta-noreuse-model-run-v1"
SEEDS = noreuse.SEEDS
ARMS = {"A": MemoryMode.OFF.value, "C": MemoryMode.PATTERNS.value}
# The two arms' frozen cutoffs (rta/tuning-freeze.json; a test compares them).
CUTOFFS = {"A": 88, "C": 89}
DEFAULT_OUT = Path("data/generated/noreuse-model")


def run_id_for(seed: int, arm: str) -> str:
    if type(seed) is not int or seed not in SEEDS:
        raise RunRefused(f"development worlds only, a seed from 100 to 119, not {seed!r}")
    if arm not in ARMS:
        raise RunRefused(f"arms A and C only, not {arm!r}")
    return f"noreuse-model-seed-{seed}-arm-{arm}"


def pairs() -> list[tuple[int, str]]:
    """Every run, in the order they are made: world by world, A before C."""
    return [(seed, arm) for seed in SEEDS for arm in ARMS]


async def replay(world: noreuse.World, arm: str, client: Any) -> RunResult:
    """One arm on one world with ``client``'s answers. Nothing is written."""
    run_id = run_id_for(world.seed, arm)
    mode = MemoryMode(ARMS[arm])
    gateways: dict[str, MemoryGateway] = {}
    if mode is not MemoryMode.OFF:
        fake = FakeMeko()  # one new store per run, shared by its agents
        gateways = {
            name: MemoryGateway(fake, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
            for name in AGENT_NAMES
        }
    try:
        agents = make_agents("model", client, run_id=run_id)  # restores and checks the pin
        accounts, events = json.loads(json.dumps([world.accounts, world.events]))
        feed = feed_from_campaigns(world.truth.campaigns)  # confirmed wave-1 campaigns only
        pipeline = Pipeline(
            accounts, agents, SharedMemory(mode, gateways), feed, run_id=run_id, cutoff=CUTOFFS[arm]
        )
        result = await pipeline.run(events)
    finally:
        for gateway in gateways.values():
            await gateway.aclose()
    result.stats["model"] = model_stats(agents)
    return result


async def run(seed: int, arm: str, client: Any, out: Path) -> dict[str, Any]:
    """One run, its calls in parallel first (``ModelClient.prefetch``), then written. The summary is
    written last and in one step: without it a run is not complete."""
    run_id = run_id_for(seed, arm)
    check_client(client)
    directory = out / run_id
    if (directory / SUMMARY).exists():
        raise RunRefused(f"{run_id} is complete; a complete run is never run again")
    code = code_version()
    world = noreuse.read_world(seed)
    start = time.perf_counter()
    await client.prefetch(lambda: replay(world, arm, client))
    result = await replay(world, arm, client)
    seconds = time.perf_counter() - start
    record = result.stats["model"] or {}
    if record.get("fallbacks") != 0:  # a strict client fails first, so this only guards it
        raise RunRefused(f"{run_id}: {record.get('fallbacks')} calls fell back to the rules; not written")
    write_jsonl(directory / "decisions.jsonl", result.decisions)
    write_jsonl(directory / "trace.jsonl", result.traces)
    log = getattr(client, "log", None)
    summary = {
        **identity(world, arm),
        "decisions_sha256": digest(directory / "decisions.jsonl"),
        "trace_sha256": digest(directory / "trace.jsonl"),
        "code": code,
        "seconds_of_the_last_start": round(seconds, 1),
        "model": record,
        "all_starts": log_counts(log.path(run_id)) if log is not None else None,
    }
    write_summary(directory, summary)
    return summary


def identity(world: noreuse.World, arm: str) -> dict[str, Any]:
    """What a run's summary says it is, compared again when it is counted."""
    return {
        "schema": SCHEMA,
        "run_id": run_id_for(world.seed, arm),
        "seed": world.seed,
        "arm": arm,
        "memory": ARMS[arm],
        "cutoff": CUTOFFS[arm],
        "agents": "model",
        "meko": "fake",
        "variant": noreuse.VARIANT.record(),
        "generator_version": world.truth.manifest["generator_version"],
        "events": len(world.events),
        "events_sha256": hashlib.sha256(dumps_json(world.events)).hexdigest(),
    }


async def plan() -> list[dict[str, Any]]:
    """What each run would ask, with no call: its case views and its distinct inputs, one call each."""
    pin = load_pin()
    rows = []
    for seed in SEEDS:
        world = noreuse.read_world(seed)
        for arm in ARMS:
            planner = ModelClient(None, cache_mode="off", pin=pin)
            await planner.prefetch(lambda w=world, a=arm, p=planner: replay(w, a, p))
            views = planner.collected_asks
            calls = len(planner.take_collected())
            rows.append({"run_id": run_id_for(seed, arm), "arm": arm, "views": views, "calls": calls})
    return rows


def status(out: Path, logs: Path | None = None) -> list[dict[str, Any]]:
    """Which runs are complete, and how far the others are. No outcome of a run is read."""
    logs = DEFAULT_LOG_DIR if logs is None else logs
    return states(out, logs, [run_id_for(seed, arm) for seed, arm in pairs()])
