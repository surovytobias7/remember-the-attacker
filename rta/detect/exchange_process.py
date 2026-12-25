"""The two detectors as two operating-system processes that share only Meko's datapacks (``rta exchange``).

Offline there must be one FakeMeko for both, so it lives in the parent process, and each detector reaches it
through a pipe of the standard library (:class:`PipeTransport`). Nothing listens on the network. A detector
gets its customers' events and its analyst's words from the parent, one at a time
(``rta.detect.exchange_world.lockstep``): one detector works while the other waits, so the result is the one
of a single process.

Each detector makes its own key pair and tells the parent the public key only; the parent hands each the
public keys to trust, as two banks would exchange them outside Meko.

Live, each process opens its own connection to Meko (``rta.detect.exchange_live``).
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from multiprocessing import get_context
from multiprocessing.connection import Connection
from typing import Any

from rta.detect.exchange import new_key
from rta.detect.exchange_world import (
    A,
    B,
    Plan,
    Planter,
    Wrong,
    gateways,
    lockstep,
    open_local,
    plan,
    trusted,
)
from rta.detect.noreuse import World
from rta.detect.pipeline import RunResult
from rta.memory import FakeMeko, MekoError, errors

# What the parent and a detector say to each other: (one of these words, a value).
PUBLIC, TRUST, TICK, EVENT, FINISH = "public", "trust", "tick", "event", "finish"
CALL, ANSWER, REFUSED, DONE, FAILED = "call", "answer", "refused", "done", "failed"


class Stopped(RuntimeError):
    """A detector's process failed or died."""


class PipeTransport:
    """Meko's tools, answered by the FakeMeko of the process at the other end."""

    spends_quota = False

    def __init__(self, pipe: Connection) -> None:
        self.pipe = pipe

    async def call(self, tool: str, args: Mapping[str, Any], *, reservation: Any = None) -> Any:
        if reservation is not None:
            reservation.confirm()
        self.pipe.send((CALL, (tool, dict(args))))
        word, value = self.pipe.recv()
        if word == REFUSED:
            kind, message, code = value
            raise getattr(errors, kind, MekoError)(tool, message, code)
        return value

    async def aclose(self) -> None:
        return None


def detector(pipe: Connection, what: Plan) -> None:
    """The whole life of one detector's process."""
    with suppress(EOFError, BrokenPipeError):  # the parent is gone, so nobody waits for an answer
        try:
            asyncio.run(_work(pipe, what))
        except Exception as exc:
            pipe.send((FAILED, f"{type(exc).__name__}: {exc}"))


async def _work(pipe: Connection, what: Plan) -> None:
    key, public = new_key()
    pipe.send((PUBLIC, public))
    _, trust = pipe.recv()
    side = await open_local(what, gateways(PipeTransport(pipe), what.name), key, trust)
    while True:
        word, value = pipe.recv()
        if word == TICK:
            await side.tick(value)
        elif word == EVENT:
            await side.handle(value)
        else:
            pipe.send((DONE, (side.result(), os.getpid())))
            return
        pipe.send((DONE, None))


class Remote:
    """A detector in a process of its own, as the parent sees it."""

    def __init__(self, what: Plan, store: Any, target: Callable[..., None] = detector, *more: Any) -> None:
        self.plan, self.store = what, store
        context = get_context("spawn")
        self.pipe, theirs = context.Pipe()
        self.process = context.Process(target=target, args=(theirs, what, *more), daemon=True)
        self.process.start()
        theirs.close()  # so that a detector that died is the end of the pipe, and not silence

    async def ask(self, word: str, value: Any = None) -> Any:
        """Say something and answer the detector's calls to Meko until it is done."""
        self.pipe.send((word, value))
        return await self._until(DONE)

    async def _until(self, last: str) -> Any:
        while True:
            try:
                word, value = self.pipe.recv()
                if word == CALL:
                    self.pipe.send(await self._answer(*value))
            except (EOFError, ConnectionError):
                raise Stopped(f"the detector of {self.plan.name} stopped without a word") from None
            if word == FAILED:
                raise Stopped(f"the detector of {self.plan.name} failed: {self._why(value)}")
            elif word == last:
                return value

    def _why(self, value: Any) -> str:
        """The reason in what a detector said last."""
        return str(value)

    async def _answer(self, tool: str, args: Mapping[str, Any]) -> tuple[str, Any]:
        try:
            return ANSWER, await self.store.call(tool, args)
        except MekoError as exc:
            message = str(exc).removeprefix(f"{tool} failed: ")
            return REFUSED, (type(exc).__name__, message, exc.code)

    async def meet(self) -> str:
        """The public key that the detector made."""
        return str(await self._until(PUBLIC))

    async def tick(self, before: int | None) -> None:
        await self.ask(TICK, before)

    async def handle(self, event: Mapping[str, Any]) -> None:
        await self.ask(EVENT, dict(event))

    async def finish(self) -> tuple[RunResult, int]:
        """What the detector decided, and its process id."""
        found: tuple[RunResult, int] = await self.ask(FINISH)
        self.process.join(10)
        return found

    def close(self) -> None:
        self.pipe.close()
        self.process.join(5)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(5)


async def introduce(
    sides: Mapping[str, Remote], trusts: Mapping[str, tuple[str, ...]] | None = None
) -> dict[str, str]:
    """The banks exchange their public keys, outside Meko. ``trusts`` says whose each takes; default: all.
    Returns the public keys."""
    public = {name: await side.meet() for name, side in sides.items()}
    for name, side in sides.items():
        side.pipe.send((TRUST, trusted((trusts or {}).get(name, tuple(sides)), public)))
    return public


@dataclass
class Together:
    """What two processes did on one world."""

    results: dict[str, RunResult]
    processes: dict[str, int]  # their process ids
    store: FakeMeko
    planted: str | None  # the id of the memory that somebody planted again
    public: dict[str, str]  # each detector's public key


async def together(world: World, wrong: Wrong | None = None, *, whole: bool = False) -> Together:
    """The exchange on one world, each bank's detector in a process of its own. A ``wrong`` confirmation is
    also withdrawn, and a kept copy of its pattern planted again. ``whole``: both keep complete decision turns
    and case files."""
    store = FakeMeko()
    planter = Planter(store, wrong) if wrong is not None else None
    sides: dict[str, Remote] = {}
    try:
        for name in (A, B):
            what = plan(world, name, wrong, wrong is not None)
            sides[name] = Remote(replace(what, whole=whole), store)
        public = await introduce(sides)
        await lockstep(world, sides, planter)
        found = {name: await side.finish() for name, side in sides.items()}
    finally:
        for side in sides.values():
            side.close()
    results = {name: result for name, (result, _) in found.items()}
    processes = {name: process for name, (_, process) in found.items()}
    return Together(results, processes, store, planter.planted if planter else None, public)
