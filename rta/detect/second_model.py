"""The second detector with the study's model agents (``rta secondmodel``; docs/second-detector-model.md holds
the rule, committed before this module and before the first model call).

The worlds, the handover and the six rows are ``rta.detect.second``'s; the agents are the study's pinned
model agents, at the frozen cutoffs of arm A (without memory) and arm C (with it). Development seeds 100-119
only, up to the first second of wave 3, on a new FakeMeko per row, built here without settings, so nothing can
reach live Meko.

- **One run per world**, with both kinds of world and every row. A run has a fixed id, and a complete run is
  never run again.
- **One answer per question.** All rows of a run share the run's answers: the same agent with the same case
  input is asked once.
- **The finished runs** of ``rta noreusemodel`` with memory answer what they were already asked
  (:class:`FinishedAnswers`): all that the one detector without reuse and detector 1 ask. They are only read.
  :func:`check_finished` replays them before the first call.
- **No fallback, and resuming**, as in ``rta.detect.noreuse_model``: a strict client, and a run that failed or
  was killed keeps its answers and asks only the rest.
- **No score.** ``rta.eval.second_model`` counts, and only once all 20 runs are complete.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from rta.detect import noreuse, noreuse_model, second
from rta.detect.agents import ChannelAgent, make_agents, model_stats
from rta.detect.answer_cache import DEFAULT_CACHE_DIR, AnswerCache, cache_key
from rta.detect.claude_cli import PinMismatch
from rta.detect.features import epoch
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.memory import SharedMemory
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
from rta.detect.model_pin import load as load_pin
from rta.detect.pipeline import Pipeline, RunResult, write_jsonl
from rta.detect.run import AGENT_NAMES
from rta.detect.second import IDENTIFIERS, KINDS, NO_REUSE, ONE, PLAIN_LIST, REBUILD, ROWS, WITHOUT
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.world.generator import dumps_json

SCHEMA = "rta-second-model-run-v1"
SEEDS = second.SEEDS
# The frozen cutoffs of the arm each row is built like: A without memory, C with it.
CUTOFFS = {row: noreuse_model.CUTOFFS["A" if row == WITHOUT else "C"] for row in ROWS}
SIGNED = (REBUILD, IDENTIFIERS, PLAIN_LIST)
DEFAULT_OUT = Path("data/generated/second-model")
FINISHED = DEFAULT_CACHE_DIR.parent  # where the finished runs and their answers are, by default


def run_id_for(seed: int) -> str:
    if type(seed) is not int or seed not in SEEDS:
        raise RunRefused(f"development worlds only, a seed from 100 to 119, not {seed!r}")
    return f"second-model-seed-{seed}"


# ----- the finished runs --------------------------------------------------------------------------


class FinishedAnswers(AnswerCache):
    """A run's own answers, then those of the finished run on the same world for the same question: the same
    model, CLI, configuration, prompt and case input, all of which are part of an answer's key. The finished
    run's folder is never written to."""

    def __init__(self, own: AnswerCache, finished: Path, seed: int) -> None:
        self.own = own
        self.finished = AnswerCache(finished / DEFAULT_CACHE_DIR.name)
        self.scope = noreuse_model.run_id_for(seed, "C")
        self.used: set[str] = set()  # the questions that the finished run answered

    def get(self, determinants: Mapping[str, Any]) -> Mapping[str, Any] | None:
        reply = self.own.get(determinants)
        if reply is None:
            reply = self.finished.get({**determinants, "scope": self.scope})
            if reply is not None:
                self.used.add(cache_key(determinants))
        return reply

    def put(self, determinants: Mapping[str, Any], reply: Mapping[str, Any], meta: Mapping[str, Any]) -> None:
        self.own.put(determinants, reply, meta)


async def check_finished(seed: int, finished: Path) -> dict[str, Any]:
    """The finished run with memory on this world, after replaying it from its saved answers: every question
    must have one, and every decision and trace must come out as saved. No call is made. Returns what the
    run's record says of it."""
    from rta.eval.noreuse_model import load  # the checks of the published count

    run_id = noreuse_model.run_id_for(seed, "C")
    world, pin = noreuse.read_world(seed), load_pin()
    decisions, traces, summary = load(finished / noreuse_model.DEFAULT_OUT.name, world, "C", pin)
    reader = ModelClient(None, cache=AnswerCache(finished / DEFAULT_CACHE_DIR.name), strict=True, pin=pin)
    try:
        again = await noreuse_model.replay(world, "C", reader)
    except PinMismatch:  # another prompt or schema than the pinned one
        raise
    except RuntimeError as exc:  # a client without a CLI: a question without a saved answer
        raise RunRefused(f"{run_id}: not every answer is in {finished}") from exc
    if json.loads(json.dumps([again.decisions, again.traces])) != [decisions, traces]:
        raise RunRefused(f"{run_id}: its saved answers do not give its saved decisions")
    log = summary["all_starts"] or {}
    return {
        "run_id": run_id,
        **{key: summary[key] for key in ("code", "decisions_sha256", "trace_sha256")},
        "first": log.get("first"),
        "last": log.get("last"),
    }


# ----- a run --------------------------------------------------------------------------------------


async def replay(world: second.World, row: str, agents: Mapping[str, ChannelAgent]) -> RunResult:
    """One row on one world, as ``rta.detect.second.replay_offline`` with other agents and the row's cutoff.
    Nothing leaves the machine but the agents' calls."""
    store = FakeMeko()  # its own for each row; the two detectors share it and nothing else
    key = secrets.token_bytes(32) if row in SIGNED else None  # nothing depends on its value
    opened: list[MemoryGateway] = []
    feed = feed_from_campaigns(world.truth.campaigns)

    def detector(run_id: str, before: SharedMemory | None = None) -> SharedMemory:
        if row == PLAIN_LIST:
            shared = before.gateways["decider"] if before else None
            return second.new_detector({"decider": second.SharedList(run_id, shared)}, key)  # type: ignore[arg-type]
        gateways = {
            name: MemoryGateway(store, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
            for name in AGENT_NAMES
        }
        opened.extend(gateways.values())
        return second.new_detector(gateways, key)

    async def play(
        memory: SharedMemory, run_id: str, events: Sequence[Mapping[str, Any]], items: list[FeedItem]
    ) -> RunResult:
        accounts, events = json.loads(json.dumps([world.accounts, events]))
        pipeline = Pipeline(accounts, agents, memory, items, run_id=run_id, cutoff=CUTOFFS[row])
        return await pipeline.run(events)

    try:
        if row == ONE:
            return await play(detector(ONE), ONE, world.events, feed)
        later = second.after(world, world.events)
        if row == WITHOUT:
            return await play(second.new_detector({}), "detector-2", later, [])
        first = detector("detector-1")
        until = second.handover(world)
        await play(first, "detector-1", [e for e in world.events if epoch(e["ts"]) <= until], feed)
        other = detector("detector-2", first)
        if row == IDENTIFIERS:
            second.hand_over_identifiers(first, other, "detector-1")
        return await play(other, "detector-2", later, [])
    finally:
        for gateway in opened:
            await gateway.aclose()


async def replay_all(
    worlds: Mapping[str, second.World], agents: Mapping[str, ChannelAgent]
) -> dict[tuple[str, str], RunResult]:
    return {(kind, row): await replay(world, row, agents) for kind, world in worlds.items() for row in ROWS}


def read(seed: int) -> dict[str, second.World]:
    return {kind: second.read(kind, seed) for kind in KINDS}


def files(directory: Path, kind: str, row: str) -> dict[str, Path]:
    return {what: directory / f"{kind}.{row}.{what}.jsonl" for what in ("decisions", "trace")}


async def run(seed: int, client: Any, out: Path, finished: Path) -> dict[str, Any]:
    """One world: every row in both kinds, its calls in parallel first (``ModelClient.prefetch``), then
    written. The summary is written last and in one step: without it a run is not complete."""
    run_id = run_id_for(seed)
    check_client(client)
    directory = out / run_id
    if (directory / SUMMARY).exists():
        raise RunRefused(f"{run_id} is complete; a complete run is never run again")
    code = code_version()
    source = await check_finished(seed, finished)
    worlds = read(seed)
    own = client.cache
    client.cache = answers = FinishedAnswers(own, finished, seed)
    start = time.perf_counter()
    try:
        agents = make_agents("model", client, run_id=run_id)  # restores and checks the pin
        await client.prefetch(lambda: replay_all(worlds, agents))
        agents = make_agents("model", client, run_id=run_id)  # counts the views of the replay alone
        results = await replay_all(worlds, agents)
    finally:
        client.cache = own
    seconds = time.perf_counter() - start
    record = model_stats(agents) or {}
    if record.get("fallbacks") != 0:  # a strict client fails first, so this only guards it
        raise RunRefused(f"{run_id}: {record.get('fallbacks')} calls fell back to the rules; not written")
    for (kind, row), result in results.items():
        paths = files(directory, kind, row)
        write_jsonl(paths["decisions"], result.decisions)
        write_jsonl(paths["trace"], result.traces)
    log = getattr(client, "log", None)
    summary = {
        **identity(worlds, seed),
        "sha256": digests(directory),
        "finished_run": {**source, "answers_used": len(answers.used)},
        "code": code,
        "seconds_of_the_last_start": round(seconds, 1),
        "model": record,
        "all_starts": log_counts(log.path(run_id)) if log is not None else None,
    }
    write_summary(directory, summary)
    return summary


def identity(worlds: Mapping[str, second.World], seed: int) -> dict[str, Any]:
    """What a run's summary says it is, compared again when it is counted."""
    return {
        "schema": SCHEMA,
        "run_id": run_id_for(seed),
        "seed": seed,
        "cutoffs": CUTOFFS,
        "agents": "model",
        "meko": "fake",
        "worlds": {
            kind: {
                "variant": KINDS[kind].record(),
                "generator_version": world.truth.manifest["generator_version"],
                "events": len(world.events),
                "events_sha256": hashlib.sha256(dumps_json(world.events)).hexdigest(),
                "handover": second.handover(world),
            }
            for kind, world in worlds.items()
        },
    }


def digests(directory: Path) -> dict[str, str]:
    """The hash of every file of a run, by its name."""
    paths = [path for kind in KINDS for row in ROWS for path in files(directory, kind, row).values()]
    return {path.name: digest(path) for path in paths}


# ----- without a call -----------------------------------------------------------------------------


async def plan() -> list[dict[str, Any]]:
    """What each run would ask, with no call: its different questions, how many of them the finished run on
    its world was asked, and the rest, one call each."""
    rows = []
    for seed in SEEDS:
        run_id = run_id_for(seed)
        worlds = read(seed)
        planner = ModelClient(None, cache_mode="off", pin=load_pin())
        agents = make_agents("model", planner, run_id=run_id)
        await planner.prefetch(lambda w=worlds, a=agents: replay_all(w, a))
        questions = {(q.channel, q.prompt) for q in planner.take_collected()}
        # The finished run is the one detector without reuse, so its world is among these.
        await planner.prefetch(lambda w=worlds[NO_REUSE], p=planner: noreuse_model.replay(w, "C", p))
        known = questions & {(q.channel, q.prompt) for q in planner.take_collected()}
        rows.append({
            "run_id": run_id, "questions": len(questions), "finished": len(known),
            "calls": len(questions) - len(known),
        })  # fmt: skip
    return rows


def status(out: Path, logs: Path | None = None) -> list[dict[str, Any]]:
    """Which runs are complete, and how far the others are. No outcome of a run is read."""
    return states(out, DEFAULT_LOG_DIR if logs is None else logs, [run_id_for(seed) for seed in SEEDS])
