"""Model runs: prefetched runs and fits, planning, and a smoke test.

- ``run_world_model`` and ``fit_model`` are ``run_world`` and ``fit_world_pair`` with the client's
  parallel prefetch before each world (``ModelClient.prefetch``); with ``parallel`` 1 they replay
  exactly as those do.
- ``plan_runs`` counts what a model run would ask, with no call: it replays each world once in
  planning mode (every agent records its case input and returns its rules observation) and counts
  the case views, the distinct inputs (one call each, before retries) and those the answer cache
  already holds. It scores nothing and prints no per-wave figure.
- ``smoke`` makes a handful of real calls to prove the pinned configuration, the retry schedule
  and the cache: it takes the first case inputs of tuning world 0 (arm C's shape), asks them in
  parallel through a fresh client whose very first attempt is made to fail (so it is retried
  under the real schedule, without spending a call), then asks them again through a second
  client, as a restarted run would, which must answer all of them from the cache with no call.
  It reports call counts and timings only: no risk, score, case or campaign.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from rta.detect import model_pin
from rta.detect.answer_cache import AnswerCache
from rta.detect.claude_cli import CliReply
from rta.detect.model_client import ModelClient
from rta.detect.run import replay_world, run_id_for, run_world
from rta.detect.score import pooled_cutoff
from rta.world import TUNING_SEEDS, generate

SMOKE_SCOPE = "smoke"


async def run_world_model(seed: int, out: Path, client: ModelClient, **kwargs: Any) -> dict[str, Any]:
    """``run_world`` with model agents, after the client's parallel prefetch."""
    memory, poisoning = kwargs.get("memory", "patterns"), kwargs.get("poisoning", "none")
    settings = kwargs.get("settings")
    await client.prefetch(lambda: replay_world(seed, memory=memory, agents="model", settings=settings,
                                               runner=client, poisoning=poisoning))  # fmt: skip
    return await run_world(seed, out, agents="model", runner=client, **kwargs)


async def fit_model(
    out: Path, client: ModelClient, *, memory: str, settings: Any = None, budget: float = 0.05
) -> dict[str, Any]:
    """``fit_world_pair`` with model agents: each tuning world is prefetched and run in turn (so each
    run restores the isolated configuration once), then the pooled cutoff is fitted."""
    runs = []
    for seed in TUNING_SEEDS:
        result = await run_world_model(seed, out, client, memory=memory, settings=settings)
        lines = (Path(result["directory"]) / "decisions.jsonl").read_text("utf-8").splitlines()
        runs.append((generate(seed), [json.loads(line) for line in lines if line]))
    return pooled_cutoff(runs, budget)


async def plan_runs(
    seeds: Sequence[int], memories: Sequence[str], *, cache: AnswerCache | None = None
) -> list[dict[str, Any]]:
    pin = model_pin.load()
    rows = []
    for memory in memories:
        for seed in seeds:
            planner = ModelClient(None, cache_mode="off", pin=pin)
            await planner.prefetch(
                lambda s=seed, m=memory, p=planner: replay_world(s, memory=m, agents="model", runner=p)
            )
            views = planner.collected_asks
            requests = planner.take_collected()
            cached = 0
            if cache is not None:
                for request in requests:
                    reply = cache.get(request.determinants)
                    cached += reply is not None and request.validate(reply) is not None
            rows.append({
                "run_id": run_id_for(seed, memory, "model"), "seed": seed, "memory": memory,
                "views": views, "distinct_inputs": len(requests), "cached": cached,
            })  # fmt: skip
    return rows


class _FailFirst:
    """The CLI, except that the very first attempt fails as a transient error without a call."""

    def __init__(self, cli: Any) -> None:
        self.cli = cli
        self.injected = 0

    @property
    def login(self) -> str:
        return self.cli.login

    def restore(self) -> Any:
        return self.cli.restore()

    def version(self) -> str:
        return self.cli.version()

    def login_wait(self, now: float) -> float:
        return self.cli.login_wait(now)

    def after_call(self) -> None:
        self.cli.after_call()

    def call(self, system: str, prompt: str, schema: Mapping[str, Any]) -> CliReply:
        if not self.injected:
            self.injected = 1
            return CliReply("transient", detail="injected_failure")
        return self.cli.call(system, prompt, schema)


async def smoke(*, calls: int, parallel: int, cache_dir: Path) -> dict[str, Any]:
    planner = ModelClient(None, cache_mode="off")
    await planner.prefetch(lambda: replay_world(0, memory="patterns", agents="model", runner=planner))
    requests = planner.take_collected()[:calls]

    async def ask_all(client: ModelClient) -> tuple[list[Any], float]:
        semaphore = asyncio.Semaphore(parallel)

        async def one(request: Any) -> Any:
            async with semaphore:
                return await client.ask(SMOKE_SCOPE, request.channel, request.system, request.prompt,
                                        request.schema, request.validate)  # fmt: skip

        start = time.monotonic()
        answers = await asyncio.gather(*(one(r) for r in requests))
        return answers, time.monotonic() - start

    first = ModelClient.from_settings(parallel=parallel, cache_dir=cache_dir)
    flaky = _FailFirst(first.cli)
    first.cli = flaky
    first.begin_run(SMOKE_SCOPE)
    answers, seconds = await ask_all(first)
    one = first.record(SMOKE_SCOPE)
    real_calls = one["cli_calls"] - flaky.injected

    second = ModelClient.from_settings(parallel=parallel, cache_dir=cache_dir)
    second.begin_run(SMOKE_SCOPE)
    again, seconds_again = await ask_all(second)
    two = second.record(SMOKE_SCOPE)

    changed = dict(requests[0].determinants, scope=SMOKE_SCOPE, prompt=requests[0].prompt + " ")
    return {
        "pin": one["pin"],
        "init_seen": one["init_seen"],
        "login": one["login"],
        "inputs": len(requests),
        "first": {
            "answers": sum(a.status == "model" for a in answers),
            "fallbacks": one["fallbacks"],
            "fallback_reasons": one["fallback_reasons"],
            "injected_failures": flaky.injected,
            "retries": one["retries"],
            "retry_reasons": one["retry_reasons"],
            "real_cli_calls": real_calls,
            "pauses": one["pauses"],
            "wall_seconds": round(seconds, 1),
            "mean_call_seconds": round(one["call_seconds"] / real_calls, 2) if real_calls else None,
            "calls_per_minute": round(real_calls / seconds * 60, 2) if seconds else None,
            "tokens": one["tokens"],
        },
        "second": {
            "from_cache": two["answers"]["from_cache"],
            "cli_calls": two["cli_calls"],
            "wall_seconds": round(seconds_again, 2),
            "answers": sum(a.status == "cached" for a in again),
        },
        "changed_input_served": second.cache.get(changed) is not None if second.cache else None,
    }
