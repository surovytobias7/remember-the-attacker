"""The worlds of :mod:`rta.detect.noreuse` on live Meko, one per run, and the same path as a dry run on
FakeMeko (``rta noreuse``; docs/no-reuse.md holds the rule and says how many worlds run).

A run replays one world in arm C's shape through its own gateways on two new datapacks, with nothing else
on, and sets its decisions beside those of the same world's offline replays (``rta.detect.noreuse.SHAPES``),
which are made before the first Meko call. It is a run outside the study, in the frame of
``rta.detect.showcase``: its refusals, a traffic pool of its own, a dry run that counts the calls, its log
lines. The worlds run in the order of :data:`PLANNED`, each once (``Kind.series``).

Its folder has no ``summary.json``: that file names a run by its seed, and the main world with the same seed
is another world.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rta.config import Settings
from rta.detect import live, replication, tuning
from rta.detect.live_log import LiveRunRefused
from rta.detect.noreuse import (
    FAKE,
    SEEDS,
    SHAPES,
    VARIANT,
    World,
    compare,
    decided_otherwise,
    read_world,
    replay,
    replay_offline,
)
from rta.detect.pipeline import RunResult, write_jsonl
from rta.detect.run import AGENT_NAMES
from rta.detect.showcase import Body, Kind, Run, ShowcaseOptions, check_live, guarded, rehearse_kind
from rta.world.generator import dumps_json

NAME = "noreuse"
# How many worlds the budget holds (docs/no-reuse.md, "What fits"). World 100 runs with two detectors instead
# (rta.detect.second_live).
PLANNED = SEEDS[1:5]
THIS = "this_run"
PROBES = 2  # a new run's searches of its empty datapacks, one per datapack


def kind_of(seed: int) -> Kind:
    return Kind(
        NAME, f"{NAME}-{seed}", _key(seed), ("signals", "patterns"),
        {"seed": seed, "variant": VARIANT.name, "memory": "patterns", "agents": "rules"},
        series=tuple(_key(planned) for planned in PLANNED),
    )  # fmt: skip


def _key(seed: int) -> str:
    return f"{NAME}/seed-{seed}/rules/live"


async def run_world(
    seed: int, out: Path, options: ShowcaseOptions, settings: Settings, *, dry_out: Path
) -> dict[str, Any]:
    """One planned world: on live Meko with ``options.confirmed``, else its dry run. The dry run always goes
    first, into ``dry_out``, and counts the live run's calls. Raises ``LiveRunRefused`` before anything is
    made or spent, or ``LiveRunFailed`` for a run that failed (it is logged, and not repeated)."""
    if seed not in PLANNED:
        raise LiveRunRefused(f"a planned world only: a seed from {PLANNED[0]} to {PLANNED[-1]}")
    check_live(f"{NAME} run", settings, options)
    world = read_world(seed)
    offline = {shape: await replay_offline(world, shape) for shape in SHAPES}
    kind, body = kind_of(seed), _body(world, offline)
    dry = await rehearse_kind(kind, lambda _: body, dry_out, options, settings)
    if not options.confirmed:
        return dry
    backend = live._Backend(settings, None)
    return await guarded(kind, body, out, backend, dry["allocation"], options, refuse=True)


def _body(world: World, offline: Mapping[str, RunResult]) -> Body:
    async def body(run: Run) -> dict[str, Any]:
        record, began = run.record, time.perf_counter()
        await run.open(AGENT_NAMES, prober="decider")
        hold = replication.SettleWaits(run.window, record["waits"])  # type: ignore[arg-type]
        gateways = tuning.held(run.gateways, hold)  # type: ignore[arg-type]
        result = await replay(world, gateways, run.run_id)
        # First of all what was paid for: everything below can be computed again from it.
        write_jsonl(run.directory / "decisions.jsonl", result.decisions)
        write_jsonl(run.directory / "trace.jsonl", result.traces)
        answered = await run.counted()
        record["comparison"] = compare(world, {**offline, THIS: result})
        record["decided_otherwise"] = decided_otherwise(result, offline[FAKE])
        record["events"] = len(result.decisions)
        record["pattern_searches"] = _pattern_searches(result, offline[FAKE])
        record["incomplete"] = _incomplete(result, answered, record["degradations"])
        record["minutes"] = round((time.perf_counter() - began) / 60)
        run.backend.attempts.write_jsonl(run.directory / "meko-attempts.jsonl")
        (run.directory / "live.json").write_bytes(dumps_json(record))
        return {}

    return body


def _pattern_searches(result: RunResult, fake: RunResult) -> dict[str, int]:
    """After how many case updates the pattern search could return a confirmed pattern, and how often it
    returned every one there was. FakeMeko returns all of them (at most three, and the limit is three)."""

    def returned(line: Mapping[str, Any]) -> set[str]:
        return {m["pattern_id"] for m in line["memories_used"] if m["pack"] == "patterns" and m["pattern_id"]}

    there = {line["event_id"]: returned(line) for line in fake.traces if returned(line)}
    ours = {line["event_id"]: returned(line) for line in result.traces}
    return {"with_a_pattern": len(there), "returned_all": sum(ours[i] == found for i, found in there.items())}


def _incomplete(
    result: RunResult, answered: Mapping[str, int], degradations: list[dict[str, Any]]
) -> list[str]:
    lines = [f"{d['agent']} stopped calling Meko ({d['reason']})" for d in degradations]
    stats, searches = result.stats, answered["memory_search"] + answered["context_search"] - PROBES
    lost = {
        "searches without an answer": (stats["memory_recalls"] - searches, stats["memory_recalls"]),
        "memories not stored": (stats["memory_writes"] - answered["memory_add"], stats["memory_writes"]),
        "decision turns not stored": (
            stats["turns_logged"] - answered["conversation_add_message"], stats["turns_logged"],
        ),
    }  # fmt: skip
    return lines + [f"{what}: {n} of {of}" for what, (n, of) in lost.items() if n]
