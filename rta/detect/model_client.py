"""The model agents' calls as the evaluation protocol defines them: a pinned configuration checked at
the start of every run, a retry schedule, usage-limit pauses, an answer cache for resuming, and
bounded parallel calls that cannot change a decision.

- **Pin.** ``begin_run`` restores the isolated configuration (``rta.detect.claude_cli``), reads the
  installed CLI's version and compares the code and that version with ``model_pin.json``
  (``rta.detect.model_pin``); any difference refuses the run. Every call's init message is
  checked against the pin as well.
- **Retries.** A call that fails (transport error, timeout, CLI or server error) or returns an
  answer that fails validation is retried with the same input after 10, 60 and 300 seconds. A
  refusal or an answer from another model is not retried. A call whose retries ran out is a
  *fallback*: the agent uses its rules observation, marked ``rules-fallback``, and the run's
  record counts it by reason. With ``strict`` the run fails instead (``ModelRunFailed``).
- **Usage limit.** When the subscription's usage limit stops a call, every call waits until the
  window resets (the CLI reports when), then the same call runs again. A stop is not a retry and
  not a fallback. Each pause is logged with its reason, start and planned end.
- **One answer per case input.** Within a run, the same agent with the same case input gets the
  answer it got the first time (an agent whose channel saw nothing new since the last case update
  makes no second call). With the disk cache (``rta.detect.answer_cache``), a stopped run that is
  started again gets every answer it already had and only asks the rest.
- **Parallel calls.** With ``parallel`` above 1, ``prefetch`` first replays the run without calling
  (each agent records its case input and returns its rules observation), asks all recorded inputs
  with at most ``parallel`` calls at a time, and then the real replay runs in event order, served
  from those answers. An agent's case input never depends on an earlier answer (cases, windows,
  signals and verified patterns come from rules and the feed; recalled memories are not passed to
  the agents), so the decisions are those of a sequential run with the same answers, whatever
  order the calls finished in. If a later change made an input depend on an answer, the real
  replay would ask that input itself, in order (counted as ``prefetch.misses``), so the result
  would still not depend on completion order.
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from rta.detect import model_pin
from rta.detect.agents import MODEL, Observation
from rta.detect.answer_cache import DEFAULT_CACHE_DIR, AnswerCache, cache_key
from rta.detect.claude_cli import (
    ClaudeCliSettings,
    CliReply,
    IsolatedCli,
    ModelRunFailed,
    PinMismatch,
    canonical,
)

CacheMode = Literal["run", "shared", "off"]
Validate = Callable[[Mapping[str, Any]], Observation | None]


class Cli(Protocol):
    """What the client needs of the CLI (``IsolatedCli``; tests pass a fake)."""

    @property
    def login(self) -> str: ...

    def restore(self) -> Any: ...

    def version(self) -> str: ...

    def call(self, system: str, prompt: str, schema: Mapping[str, Any]) -> CliReply: ...

    def login_wait(self, now: float) -> float: ...

    def after_call(self) -> None: ...


@dataclass(frozen=True)
class Answer:
    observation: Observation | None
    status: Literal["model", "cached", "collected", "failed"]
    reason: str = ""


@dataclass
class _Request:
    scope: str
    channel: str
    system: str
    prompt: str
    schema: Mapping[str, Any]
    determinants: dict[str, Any]
    validate: Validate

    @property
    def key(self) -> str:
        return cache_key(self.determinants)


@dataclass
class _Stats:
    restores: int = 0
    views: int = 0
    from_cache: int = 0  # answered from the disk cache (a resumed run)
    from_run: int = 0  # answered earlier in this run (the same input, or prefetched)
    fresh_answers: int = 0
    cli_calls: int = 0
    retries: int = 0
    retry_reasons: Counter[str] = field(default_factory=Counter)
    fallbacks: int = 0
    fallback_reasons: Counter[str] = field(default_factory=Counter)
    pauses: list[dict[str, Any]] = field(default_factory=list)
    tokens: dict[str, Counter[str]] = field(default_factory=dict)
    call_seconds: float = 0.0
    calling_seconds: float = 0.0  # wall time spent asking (sequential calls and prefetches)
    prefetched: int = 0
    prefetch_seconds: float = 0.0
    prefetch_misses: int = 0
    prefetched_keys: set[str] = field(default_factory=set)
    asked_keys: set[str] = field(default_factory=set)
    init: Mapping[str, Any] = field(default_factory=dict)


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


class ModelClient:
    """Model calls for any number of runs, one at a time; ``scope`` names the run (its run id)."""

    def __init__(
        self,
        cli: Cli | None,
        *,
        cache: AnswerCache | None = None,
        cache_mode: CacheMode = "run",
        strict: bool = False,
        parallel: int = 1,
        pin: dict[str, Any] | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        clock: Callable[[], float] = time.time,
        notify: Callable[[str], None] = _stderr,
    ) -> None:
        if parallel < 1:
            raise ValueError("parallel must be at least 1")
        self.cli = cli
        self.cache = cache if cache_mode != "off" else None
        self.cache_mode: CacheMode = cache_mode
        self.strict = strict
        self.parallel = parallel
        self.pin = pin if pin is not None else model_pin.load()
        self.sleep = sleep
        self.clock = clock
        self.notify = notify
        self._stats: dict[str, _Stats] = {}
        self._memo: dict[str, Mapping[str, Any]] = {}
        self._failed: dict[str, str] = {}
        self._collecting = False
        self._collected: dict[str, _Request] = {}
        self.collected_asks = 0  # case views seen while collecting (a planning client counts them)
        self._current: str | None = None
        self._inflight = 0
        self._paused_until = 0.0

    @classmethod
    def from_settings(
        cls,
        *,
        strict: bool = False,
        parallel: int = 1,
        cache_mode: CacheMode = "run",
        cache_dir: Path = DEFAULT_CACHE_DIR,
    ) -> ModelClient:
        from rta.config import load

        pin = model_pin.load()
        cli = IsolatedCli(load(ClaudeCliSettings), cli_version=pin["cli_version"])
        return cls(cli, cache=AnswerCache(cache_dir), cache_mode=cache_mode, strict=strict,
                   parallel=parallel, pin=pin)  # fmt: skip

    # ----- runs ---------------------------------------------------------------------------------

    def begin_run(self, scope: str) -> None:
        """Before a run's first call: restore the isolated configuration and check the pin. A
        client without a CLI only plans (``prefetch`` collects, nothing is called)."""
        if self._inflight:
            raise RuntimeError("a run started while model calls were in flight")
        stats = self._stats.setdefault(scope, _Stats())
        if self.cli is None or scope == self._current:
            return
        self.cli.restore()
        version = self.cli.version()
        problems = model_pin.mismatches(self.pin, version)
        if problems:
            raise PinMismatch(
                f"the model configuration differs from rta/detect/model_pin.json in: {', '.join(problems)}"
                " (after a deliberate change, run `rta model pin` and commit the file)"
            )
        self._current = scope
        stats.restores += 1

    def _determinants(self, scope: str, channel: str, system: str, prompt: str,
                      schema: Mapping[str, Any]) -> dict[str, Any]:  # fmt: skip
        system_sha = model_pin.sha256(system)
        schema_sha = model_pin.sha256(canonical(schema))
        if (
            self.pin["system_prompt_sha256"].get(channel) != system_sha
            or self.pin["schema_sha256"] != schema_sha
        ):
            raise PinMismatch(f"the {channel} agent's system prompt or schema differs from the pin")
        return {
            "scope": "shared" if self.cache_mode == "shared" else scope,
            "model": MODEL,
            "cli_version": self.pin["cli_version"],
            "effort": self.pin["effort"],
            "config_sha256": self.pin["config_sha256"][channel],
            "system_sha256": system_sha,
            "schema_sha256": schema_sha,
            "prompt": prompt,
        }

    # ----- asking -------------------------------------------------------------------------------

    async def ask(self, scope: str, channel: str, system: str, prompt: str, schema: Mapping[str, Any],
                  validate: Validate) -> Answer:  # fmt: skip
        """One agent's answer for one case input (see the module docstring)."""
        request = _Request(scope, channel, system, prompt, schema,
                           self._determinants(scope, channel, system, prompt, schema), validate)  # fmt: skip
        key = request.key
        stats = self._stats.setdefault(scope, _Stats())
        counted = not self._collecting
        if counted:
            stats.views += 1
            stats.asked_keys.add(key)
        else:
            self.collected_asks += 1
        reply, origin = self._memo.get(key), "run"
        if reply is None and self.cache is not None:
            reply, origin = self.cache.get(request.determinants), "cache"
        if reply is not None:
            observation = validate(reply)
            if observation is not None:
                self._memo[key] = reply
                if counted:
                    if origin == "cache":
                        stats.from_cache += 1
                    else:
                        stats.from_run += 1
                return Answer(observation, "cached")
        if self._collecting:
            self._collected.setdefault(key, request)
            return Answer(None, "collected")
        if key in self._failed:  # its retries ran out in the prefetch
            return self._fallback(request, self._failed[key])
        if self.cli is None:
            raise RuntimeError("this client only plans calls; it has no CLI")
        if stats.prefetched_keys:
            stats.prefetch_misses += 1
        start = self.clock()
        try:
            return await self._call(request)
        finally:
            stats.calling_seconds += self.clock() - start

    async def prefetch(self, replay: Callable[[], Awaitable[Any]]) -> int:
        """Replay once without calling to collect the run's case inputs, then ask them with at most
        ``parallel`` calls at a time. Returns the number asked. Nothing happens with ``parallel`` 1
        unless the client only plans (no CLI): then it only collects (see ``collected``)."""
        if self.parallel <= 1 and self.cli is not None:
            return 0
        self._collecting = True
        try:
            await replay()
        finally:
            self._collecting = False
        if self.cli is None:
            return 0
        pending = list(self._collected.values())
        self._collected = {}
        if not pending:
            return 0
        stats = self._stats.setdefault(pending[0].scope, _Stats())
        semaphore = asyncio.Semaphore(self.parallel)

        async def one(request: _Request) -> None:
            async with semaphore:
                await self._call(request, prefetch=True)

        start = self.clock()
        try:
            async with asyncio.TaskGroup() as group:
                for request in pending:
                    group.create_task(one(request))
        except BaseExceptionGroup as failed:
            raise failed.exceptions[0] from None
        finally:
            elapsed = self.clock() - start
            stats.prefetch_seconds += elapsed
            stats.calling_seconds += elapsed
        stats.prefetched += len(pending)
        stats.prefetched_keys.update(r.key for r in pending)
        return len(pending)

    def take_collected(self) -> list[_Request]:
        """The distinct case inputs a planning client collected, in replay order; then forgets them."""
        out = list(self._collected.values())
        self._collected = {}
        self.collected_asks = 0
        return out

    async def _call(self, request: _Request, *, prefetch: bool = False) -> Answer:
        if self.cli is None:
            raise RuntimeError("this client only plans calls; it has no CLI")
        stats = self._stats[request.scope]
        failures = 0
        stops = 0
        while True:
            await self._wait_for_pause()
            wait = self.cli.login_wait(self.clock())
            if wait > 0:
                self._pause(request.scope, self.clock() + wait, "login: waiting for a fresh login")
                continue
            stats.cli_calls += 1
            self._inflight += 1
            try:
                reply = await asyncio.to_thread(self.cli.call, request.system, request.prompt, request.schema)
            finally:
                self._inflight -= 1
            self.cli.after_call()
            self._account(stats, reply)
            if reply.kind == "mismatch":
                raise PinMismatch(f"a model call's configuration differs from the pin: {reply.detail}")
            if reply.kind == "login":
                raise ModelRunFailed(f"the isolated CLI could not log in: {reply.detail}")
            if reply.kind == "usage_limit":
                stops += 1
                if stops > model_pin.MAX_USAGE_LIMIT_STOPS:
                    return self._give_up(request, "usage_limit_unresolved", prefetch)
                now = self.clock()
                until = (
                    reply.resets_at + model_pin.USAGE_LIMIT_MARGIN_SECONDS
                    if reply.resets_at
                    else now + model_pin.USAGE_LIMIT_UNKNOWN_RESET_SECONDS
                )
                self._pause(
                    request.scope, max(until, now + model_pin.USAGE_LIMIT_MARGIN_SECONDS), "usage limit"
                )
                continue
            if reply.kind == "refusal":
                return self._give_up(request, "refusal", prefetch)
            if reply.kind == "ok":
                if reply.model != MODEL:
                    return self._give_up(request, "wrong_model", prefetch)
                payload = {"answer": reply.answer, "model": reply.model}
                observation = request.validate(payload)
                if observation is not None:
                    self._remember(request, payload, attempts=failures + 1, reply=reply)
                    stats.fresh_answers += 1
                    return Answer(observation, "model")
                reason = "invalid_answer"
            else:
                reason = reply.detail or "transient"
            if failures >= len(model_pin.RETRY_WAITS_SECONDS):
                return self._give_up(request, reason, prefetch)
            stats.retries += 1
            stats.retry_reasons[reason] += 1
            await self.sleep(model_pin.RETRY_WAITS_SECONDS[failures])
            failures += 1

    def _account(self, stats: _Stats, reply: CliReply) -> None:
        stats.call_seconds += reply.seconds
        if reply.init and not stats.init:
            stats.init = dict(reply.init)
        for model, counts in reply.usage.items():
            stats.tokens.setdefault(model, Counter()).update(counts)

    def _remember(
        self, request: _Request, payload: Mapping[str, Any], *, attempts: int, reply: CliReply
    ) -> None:
        self._memo[request.key] = payload
        if self.cache is not None:
            meta = {
                "answered_at": _iso(self.clock()),
                "attempts": attempts,
                "seconds": round(reply.seconds, 2),
                "usage": reply.usage,
            }
            self.cache.put(request.determinants, payload, meta)

    def _give_up(self, request: _Request, reason: str, prefetch: bool) -> Answer:
        """A call whose retries ran out. In a prefetch it is counted when the run asks for it."""
        self._failed[request.key] = reason
        if self.strict:
            raise ModelRunFailed(
                f"a {request.channel} agent call failed after its retries ({reason}); the run fails"
                " (no rules fallback). Start it again to resume from the cached answers."
            )
        if prefetch:
            return Answer(None, "failed", reason)
        return self._fallback(request, reason)

    def _fallback(self, request: _Request, reason: str) -> Answer:
        if self.strict:
            raise ModelRunFailed(f"a {request.channel} agent call failed ({reason}); the run fails")
        stats = self._stats[request.scope]
        stats.fallbacks += 1
        stats.fallback_reasons[reason] += 1
        return Answer(None, "failed", reason)

    # ----- pauses -------------------------------------------------------------------------------

    def _pause(self, scope: str, until: float, reason: str) -> None:
        if until <= self._paused_until:
            return
        now = self.clock()
        pauses = self._stats[scope].pauses
        if pauses and pauses[-1]["reason"] == reason and pauses[-1]["_until"] >= now - 1:
            pauses[-1].update(resume_at=_iso(until), _until=until)  # one pause, extended
        else:
            pauses.append({"reason": reason, "started": _iso(now), "resume_at": _iso(until), "_start": now,
                           "_until": until})  # fmt: skip
            self.notify(f"model calls paused ({reason}) until {_iso(until)}; the run resumes by itself")
        self._paused_until = until

    async def _wait_for_pause(self) -> None:
        while (delay := self._paused_until - self.clock()) > 0:
            await self.sleep(delay)

    # ----- record -------------------------------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        """Every run's record (by scope), for a report that spans runs (``rta eval``)."""
        runs = {scope: self.record(scope) for scope in self._stats}
        return {
            "cli_calls": sum(r["cli_calls"] for r in runs.values()),
            "fallbacks": sum(r["fallbacks"] for r in runs.values()),
            "pauses": sum(len(r["pauses"]) for r in runs.values()),
            "runs": runs,
        }

    def record(self, scope: str) -> dict[str, Any]:
        """The run's model record for its summary: the pin it ran under and what its calls did."""
        stats = self._stats.get(scope, _Stats())
        minutes = stats.calling_seconds / 60
        pin = self.pin
        return {
            "pin": {
                "file": "rta/detect/model_pin.json",
                "model": pin["model"],
                "cli_version": pin["cli_version"],
                "effort": pin["effort"],
                "config_sha256": pin["config_sha256"],
                "system_prompt_sha256": pin["system_prompt_sha256"],
                "schema_sha256": pin["schema_sha256"],
            },
            "init_seen": stats.init,
            "login": self.cli.login if self.cli is not None else None,
            "strict": self.strict,
            "parallel": self.parallel,
            "cache": self.cache_mode,
            "restores": stats.restores,
            "views": stats.views,
            "answers": {
                "fresh": stats.fresh_answers,
                "from_run": stats.from_run,
                "from_cache": stats.from_cache,
            },
            "cli_calls": stats.cli_calls,
            "retries": stats.retries,
            "retry_reasons": dict(stats.retry_reasons),
            "fallbacks": stats.fallbacks,
            "fallback_reasons": dict(stats.fallback_reasons),
            "pauses": [
                {k: v for k, v in p.items() if not k.startswith("_")}
                | {"seconds": round(p["_until"] - p["_start"])}
                for p in stats.pauses
            ],
            "tokens": {model: dict(counts) for model, counts in stats.tokens.items()},
            "call_seconds": round(stats.call_seconds, 1),
            "calling_seconds": round(stats.calling_seconds, 1),
            "calls_per_minute": round(stats.cli_calls / minutes, 2) if minutes > 0 else None,
            "prefetch": {
                "asked": stats.prefetched,
                "seconds": round(stats.prefetch_seconds, 1),
                "misses": stats.prefetch_misses,
                "unused": len(stats.prefetched_keys - stats.asked_keys),
            },
        }
