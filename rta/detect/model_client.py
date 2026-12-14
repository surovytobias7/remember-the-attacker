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
  not a fallback. Each pause is logged with its reason, start, planned end and actual end (also
  when the run ends during it).
- **One answer per case input.** Within a run, the same agent with the same case input gets the
  answer it got the first time (an agent whose channel saw nothing new since the last case update
  makes no second call). With the disk cache (``rta.detect.answer_cache``), a stopped run that is
  started again gets every answer it already had and only asks the rest.
- **Parallel calls.** With ``parallel`` above 1, ``prefetch`` first replays the run without calling
  (each agent records its case input and returns its rules observation), asks all recorded inputs
  with at most ``parallel`` calls at a time, and then the real replay runs in event order, served
  from those answers. An agent's case input never depends on an earlier answer (cases, windows
  and signals come from rules; the verified patterns are recalled candidates that code checked
  against the patterns learned from the feed and the case's signals, and the raw recall is never
  passed to the agents), so the decisions are those of a sequential run with the same answers, whatever
  order the calls finished in. If a later change made an input depend on an answer, the real
  replay would ask that input itself, in order (counted as ``prefetch.misses``), so the result
  would still not depend on completion order.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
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
DEFAULT_LOG_DIR = Path("data/generated/model-calls")


class CallLog:
    """The durable log of a run's model calls: one append-only JSON-lines file per run (scope), each
    line written, flushed and synced as it happens, so a run that fails or is killed keeps every
    attempt it made. Lines hold times, the agent, a hash of the case input (never the input, an
    identifier or a credential), the outcome, the answering model and token counts; pauses with
    their actual start and end."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, scope: str) -> Path:
        return self.root / f"{re.sub(r'[^A-Za-z0-9._-]', '_', scope)}.jsonl"

    def write(self, scope: str, event: Mapping[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"scope": scope, **event}, sort_keys=True, ensure_ascii=True) + "\n"
        with self.path(scope).open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())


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
    # Each CLI call's usage, by model, while a run tracks it (``track_usage``); None otherwise.
    usage_pending: list[dict[str, Any]] | None = None


def _answering(reply: CliReply) -> str | None:
    """The model with the most output tokens in a reply's usage, if any (as ``parse_envelope``)."""
    if not reply.usage:
        return None
    return max(reply.usage, key=lambda model: reply.usage[model].get("outputTokens", 0))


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
        log: CallLog | None = None,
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
        self.log = log
        self._memo: dict[str, Mapping[str, Any]] = {}
        self._memo_origin: dict[str, Literal["run", "cache"]] = {}
        self._open_pause: tuple[str, dict[str, Any]] | None = None
        self._closed_pause: tuple[str, dict[str, Any]] | None = None  # just ended, no call since
        # Calls whose retries ran out in a run's prefetch, by (run, input key), so the replay falls
        # back on them. Per run in every cache mode: a failure is never reused by another run.
        self._failed: dict[tuple[str, str], str] = {}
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
        log_dir: Path = DEFAULT_LOG_DIR,
    ) -> ModelClient:
        from rta.config import load

        pin = model_pin.load()
        cli = IsolatedCli(load(ClaudeCliSettings), cli_version=pin["cli_version"])
        return cls(cli, cache=AnswerCache(cache_dir), cache_mode=cache_mode, strict=strict,
                   parallel=parallel, pin=pin, log=CallLog(log_dir))  # fmt: skip

    def _log(self, scope: str, event: str, **fields: Any) -> None:
        if self.log is not None:
            self.log.write(scope, {"event": event, "at": _iso(self.clock()), **fields})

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
            self._log(scope, "run_refused", reason="pin mismatch", fields=problems, cli_version=version)
            raise PinMismatch(
                f"the model configuration differs from rta/detect/model_pin.json in: {', '.join(problems)}"
                " (after a deliberate change, run `rta model pin` and commit the file)"
            )
        self._current = scope
        stats.restores += 1
        self._log(
            scope, "run_start", cli_version=version, model=self.pin["model"], effort=self.pin["effort"],
            config_sha256=self.pin["config_sha256"], login=self.cli.login, strict=self.strict,
            parallel=self.parallel, cache=self.cache_mode,
        )  # fmt: skip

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
        reply, origin = self._memo.get(key), self._memo_origin.get(key, "run")
        if reply is None and self.cache is not None:
            reply, origin = self.cache.get(request.determinants), "cache"
        if reply is not None:
            observation = validate(reply)
            if observation is not None:
                self._memo[key] = reply
                # An answer read from disk (by the prefetch, too) counts as a disk hit when the run
                # first asks for it; a later identical view is answered within the run.
                self._memo_origin.setdefault(key, origin)
                if counted:
                    if origin == "cache":
                        stats.from_cache += 1
                        self._memo_origin[key] = "run"
                    else:
                        stats.from_run += 1
                return Answer(observation, "cached")
        if self._collecting:
            self._collected.setdefault(key, request)
            return Answer(None, "collected")
        if (scope, key) in self._failed:  # its retries ran out in this run's prefetch
            return self._fallback(request, self._failed[scope, key])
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
            self.untrack_usage(pending[0].scope)  # the run fails: its queued usage is dropped
            raise failed.exceptions[0] from None
        except BaseException:
            self.untrack_usage(pending[0].scope)
            raise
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
        try:
            return await self._call_until_done(request, prefetch=prefetch)
        except BaseException:
            # The run ends here (a strict failure, a mismatch, a cancellation by a sibling call that
            # failed): a pause still open is closed at the actual time, not its planned end.
            self._end_pause_early()
            raise

    async def _call_until_done(self, request: _Request, *, prefetch: bool) -> Answer:
        stats = self._stats[request.scope]
        failures = 0
        stops = 0
        attempt = 0
        while True:
            await self._wait_for_pause()
            wait = self.cli.login_wait(self.clock())
            if wait > 0:
                self._pause(request.scope, self.clock() + wait, "login: waiting for a fresh login")
                continue
            stats.cli_calls += 1
            self._closed_pause = None
            attempt += 1
            reply, cancelled = await self._attempt(request, attempt, prefetch)
            self._account(stats, reply)
            if stats.usage_pending is not None and reply.usage:
                usage = {m: dict(c) for m, c in reply.usage.items()}
                stats.usage_pending.append({"channel": request.channel, "usage": usage})
            if cancelled:
                raise asyncio.CancelledError
            if reply.kind == "mismatch":
                self._log(request.scope, "run_failed", reason="configuration mismatch", detail=reply.detail)
                raise PinMismatch(f"a model call's configuration differs from the pin: {reply.detail}")
            if reply.kind == "login":
                self._log(request.scope, "run_failed", reason="login", detail=reply.detail)
                raise ModelRunFailed(f"the isolated CLI could not log in: {reply.detail}")
            if reply.kind == "usage_limit":
                stops += 1
                # The MAX_USAGE_LIMIT_STOPS-th stop of one call ends its retries, with no further pause.
                if stops >= model_pin.MAX_USAGE_LIMIT_STOPS:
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
            if reply.kind == "wrong_model" or (reply.kind == "ok" and reply.model != MODEL):
                return self._give_up(request, "wrong_model", prefetch)
            if reply.kind == "ok":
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

    async def _attempt(self, request: _Request, attempt: int, prefetch: bool) -> tuple[CliReply, bool]:
        """One CLI call, logged before it starts and when it ends. If the task is cancelled (in a
        strict run, another call failed), the CLI process is left to finish, its outcome logged, and
        a valid answer kept in the cache; then the caller re-raises the cancellation."""
        started = self.clock()
        input_sha = model_pin.sha256(request.prompt)
        self._log(request.scope, "attempt_start", started=_iso(started), channel=request.channel,
                  input_sha256=input_sha, attempt=attempt, prefetch=prefetch)  # fmt: skip
        self._inflight += 1
        future = asyncio.ensure_future(
            asyncio.to_thread(self.cli.call, request.system, request.prompt, request.schema)
        )
        cancelled = False
        try:
            while not future.done():
                try:
                    await asyncio.shield(future)
                except asyncio.CancelledError:
                    cancelled = True  # wait for the process anyway, so its outcome is logged
                except Exception:  # noqa: S110 - the outcome is read from the future below
                    pass
        finally:
            self._inflight -= 1
        if future.exception() is not None:
            exc = future.exception()
            self._log(request.scope, "attempt", started=_iso(started), channel=request.channel,
                      input_sha256=input_sha, attempt=attempt, prefetch=prefetch, kind="error",
                      detail=type(exc).__name__, cancelled=cancelled)  # fmt: skip
            raise exc
        reply = future.result()
        valid = None
        if reply.kind == "ok" and reply.model == MODEL:
            valid = request.validate({"answer": reply.answer, "model": reply.model}) is not None
        self._log(
            request.scope, "attempt", started=_iso(started), channel=request.channel,
            input_sha256=input_sha, attempt=attempt, prefetch=prefetch, kind=reply.kind,
            detail=reply.detail, answering_model=reply.model or _answering(reply), valid=valid,
            seconds=round(reply.seconds, 2), usage=reply.usage,
            resets_at=_iso(reply.resets_at) if reply.resets_at else None, cancelled=cancelled,
        )  # fmt: skip
        self.cli.after_call()
        if cancelled and valid:
            self._remember(request, {"answer": reply.answer, "model": reply.model}, attempts=attempt,
                           reply=reply)  # fmt: skip
        return reply, cancelled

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
        self._memo_origin[request.key] = "run"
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
        self._failed[request.scope, request.key] = reason
        self._log(request.scope, "gave_up", channel=request.channel,
                  input_sha256=model_pin.sha256(request.prompt), reason=reason,
                  outcome="run_failed" if self.strict else "rules_fallback")  # fmt: skip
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
        open_pause = self._open_pause
        closed = self._closed_pause
        if open_pause is None and closed is not None and closed[0] == scope and closed[1]["reason"] == reason:
            # The same wait again with no call in between: the pause that just ended goes on.
            closed[1].update(ended=None)
            closed[1].pop("_end", None)
            open_pause = self._open_pause = closed
        self._closed_pause = None
        if open_pause is not None and open_pause[0] == scope and open_pause[1]["reason"] == reason:
            open_pause[1].update(planned_until=_iso(until), _until=until)  # one pause, extended
            self._log(scope, "pause_extended", reason=reason, planned_until=_iso(until))
        else:
            entry = {"reason": reason, "started": _iso(now), "planned_until": _iso(until), "ended": None,
                     "_start": now, "_until": until}  # fmt: skip
            self._stats[scope].pauses.append(entry)
            self._open_pause = (scope, entry)
            self._log(scope, "pause_start", reason=reason, planned_until=_iso(until))
            self.notify(f"model calls paused ({reason}) until {_iso(until)}; the run resumes by itself")
        self._paused_until = until

    def _end_pause_early(self) -> None:
        """Close the open pause, if any, at the current time, marked ``interrupted``; the client
        no longer waits for its planned end (a later call that hits the limit pauses again)."""
        if self._open_pause is None:
            return
        scope, entry = self._open_pause
        self._open_pause = None
        now = self.clock()
        entry.update(ended=_iso(now), _end=now, interrupted=True)
        self._paused_until = min(self._paused_until, now)
        self._log(scope, "pause_end", reason=entry["reason"], started=entry["started"],
                  seconds=round(now - entry["_start"], 1), interrupted=True)  # fmt: skip

    async def _wait_for_pause(self) -> None:
        while (delay := self._paused_until - self.clock()) > 0:
            await self.sleep(delay)
        if self._open_pause is not None:  # the first caller past the end closes the pause
            scope, entry = self._open_pause
            self._closed_pause = self._open_pause
            self._open_pause = None
            now = self.clock()
            entry.update(ended=_iso(now), _end=now)
            self._log(scope, "pause_end", reason=entry["reason"], started=entry["started"],
                      seconds=round(now - entry["_start"], 1))  # fmt: skip

    # ----- token usage, call by call -------------------------------------------------------------

    @property
    def collecting(self) -> bool:
        """Whether a prefetch is replaying to collect case inputs (no call is made meanwhile)."""
        return self._collecting

    def track_usage(self, scope: str) -> None:
        """From now on keep each CLI call's usage for the run ``scope`` until ``take_usage``
        (``rta.detect.meko_trace``). Calls a prefetch makes for the run are kept too."""
        stats = self._stats.setdefault(scope, _Stats())
        if stats.usage_pending is None:
            stats.usage_pending = []

    def take_usage(self, scope: str) -> list[dict[str, Any]]:
        """The calls' usage kept since the last take, oldest first; then forgets them."""
        stats = self._stats.get(scope)
        if stats is None or not stats.usage_pending:
            return []
        out, stats.usage_pending = stats.usage_pending, []
        return out

    def untrack_usage(self, scope: str) -> None:
        """Stop keeping the run's usage and drop what is queued."""
        stats = self._stats.get(scope)
        if stats is not None:
            stats.usage_pending = None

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
            # True only for a strict client, which fails the run instead of falling back.
            "no_fallback": self.strict and not stats.fallbacks,
            "pauses": [
                {k: v for k, v in p.items() if not k.startswith("_")}
                | {"seconds": round(p.get("_end", p["_until"]) - p["_start"])}
                for p in stats.pauses
            ],
            "attempt_log": str(self.log.path(scope)) if self.log is not None else None,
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
