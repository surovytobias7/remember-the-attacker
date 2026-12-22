"""The live showcase on the event store (``rta showcase --store postgres``, docs/live-showcase.md).

With it one run shows both halves: the exact joins, the confirmed patterns' registry, the cases and the
decisions go through PostgreSQL (``rta.detect.store_backend``; ``RTA_DATABASE``: a local server or Meko
AMP), while memory, knowledge, artifacts and self-learning go through the Meko gateways. Decisions and
traces are byte for byte those of the run in process (a test compares them).

The Meko side is paid for and cannot be repeated in the same month, so the database may not cost it:

- **Before anything is spent** the database is looked at (:func:`ready`): it answers, it takes writes, its
  schema is this code's, and it holds no run of this world. Otherwise the live run is refused.
- **Before the run makes anything on Meko** the store is opened, the world loaded and the run begun
  (:meth:`KeptStore.open`). If that fails, the run fails with no datapack made.
- **After that** the first failure ends the store and not the run: the in-process joins, which are kept
  up to date all along, answer the rest. The run then says that its event store is incomplete, and nothing
  of it may be claimed (:func:`incomplete`). What the database holds of the run is then unfinished (its
  confirmed patterns stay, under an unfinished run, if the connection is gone) or, if it failed at the
  very end, unknown: so the run gives no counts.

Both answers are known for every event, so the run also counts the events for which SQL's was another one.
"""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

import psycopg

from rta.config import DatabaseTarget, Settings
from rta.detect.agents import PatternMatch
from rta.detect.features import InProcessReuse
from rta.detect.feed import FeedItem
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.memory import MemoryMode, Pattern, SharedMemory
from rta.detect.pipeline import DEFAULT_CUTOFF, RunResult
from rta.detect.poisoning import Poisoning
from rta.detect.store_backend import StoreBackend, world_id_for
from rta.store import StoreError, describe, schema_version, session
from rta.store.db import migrations
from rta.world import generate

# For the estimate of --check: the round trips of world 105's run (51, counted by a test) and some for
# making the connection.
ROUND_TRIPS = 60
# A statement that takes longer has failed: the slowest one copies the world or the run's results.
STATEMENT_TIMEOUT_S = 60
NAMES = {DatabaseTarget.AMP: "Meko AMP", DatabaseTarget.URL: "the server of RTA_DATABASE_URL"}

T = TypeVar("T")


def _reason(exc: StoreError | psycopg.Error) -> str:
    """Safe to print: a driver's own message can name the host."""
    return str(exc).rstrip(".") if isinstance(exc, StoreError) else f"database: {describe(exc)}"


def _server(conn: psycopg.Connection) -> str:
    major, minor = divmod(conn.info.server_version, 10_000)
    return f"{major}.{minor}"


def ready(settings: Settings, seed: int, *, fresh: bool = True) -> str:
    """What a run needs of its database, read and never written; ``LiveRunRefused`` if something is
    missing. ``fresh``: it may hold no run of this world, not even an unfinished one."""
    world_id = world_id_for(generate(seed))
    try:
        with session(settings) as conn:
            version, needed = schema_version(conn), len(migrations())
            if version != needed:
                raise LiveRunRefused(
                    f"the event store's schema is at version {version} and this code needs {needed}: run"
                    " rta store migrate"
                )
            row = conn.execute("SELECT count(*) FROM runs WHERE world_id = %s", (world_id,)).fetchone()
            runs = row[0] if row else 0
            if fresh and runs:
                raise LiveRunRefused(
                    f"the event store holds {runs} earlier run{'' if runs == 1 else 's'} of this world:"
                    f" remove the world and its runs with rta store drop {world_id}"
                )
            if conn.execute("SHOW transaction_read_only").fetchone() != ("off",):
                raise LiveRunRefused("the event store is read-only: the run could not write to it")
            trip = _round_trip(conn)
            return (
                f"{NAMES[settings.database]} answers (PostgreSQL {_server(conn)}), its schema is up to date,"
                f" it holds {runs} runs of {world_id}, and a round trip takes {trip * 1000:.0f} ms: about"
                f" {max(1, round(ROUND_TRIPS * trip))} s in a run"
            )
    except (StoreError, psycopg.Error) as exc:
        raise LiveRunRefused(f"the event store is not ready: {_reason(exc)}") from None


def _round_trip(conn: psycopg.Connection) -> float:
    """The median of five, in seconds."""
    took = []
    for _ in range(5):
        started = time.perf_counter()
        conn.execute("SELECT 1").fetchone()
        took.append(time.perf_counter() - started)
    return statistics.median(took)


class KeptStore:
    """One run's event store that the run outlives. ``replay_world`` uses it as it uses a
    ``StoreBackend``: ``memory``, ``reuse``, ``finish`` and ``close``."""

    def __init__(self, backend: StoreBackend, accounts: list[dict[str, Any]]) -> None:
        self.backend = backend
        self.lost: str | None = None  # why the store stopped answering
        self.events = 0  # how many events asked for their joins
        self.answered = 0  # and how many of them SQL answered
        self.different: set[str] = set()  # the events for which SQL gave another answer than in process
        self.seconds = 0.0  # spent waiting for the database
        self._in_process = InProcessReuse(accounts)

    @classmethod
    def open(cls, settings: Settings, seed: int, run_id: str, *, meko_mode: str) -> KeptStore:
        """Connect, load the world and begin the run; ``LiveRunFailed`` (never repeated) if it fails."""
        world, started = generate(seed), time.perf_counter()
        try:
            backend = StoreBackend.open(
                settings, world, run_id, arm=MemoryMode.PATTERNS.value, meko_mode=meko_mode,
                config={"memory": MemoryMode.PATTERNS.value, "agents": "rules", "cutoff": DEFAULT_CUTOFF,
                        "store": "postgres", "showcase": True},
            )  # fmt: skip
            try:
                backend.conn.execute(f"SET statement_timeout = '{STATEMENT_TIMEOUT_S}s'")
            except BaseException:
                backend.close()
                raise
        except (StoreError, psycopg.Error) as exc:
            raise LiveRunFailed(
                f"the event store could not be opened, before anything was made on Meko: {_reason(exc)}",
                repeatable=False,
            ) from None
        kept = cls(backend, world.accounts)
        kept.seconds = time.perf_counter() - started
        return kept

    def about(self, settings: Settings) -> dict[str, Any]:
        """For the run's record: which database this is. Never its address."""
        return {"database": settings.database.value, "server_version": _server(self.backend.conn)}

    def ask(self, question: Callable[[], T], otherwise: T) -> T:
        """The store's answer, or ``otherwise`` from its first failure on."""
        if self.lost is None:
            started = time.perf_counter()
            try:
                return question()
            except (StoreError, psycopg.Error) as exc:
                self.lost = _reason(exc)
            finally:
                self.seconds += time.perf_counter() - started
        return otherwise

    # ----- what replay_world uses ------------------------------------------------------------------

    @property
    def reuse(self) -> KeptStore:
        return self

    def reused(self, event: Mapping[str, Any]) -> tuple[str, ...]:
        """``rta.detect.features.ReuseLookup``: once per event, in replay order."""
        known = self._in_process.reused(event)
        answer = self.ask(lambda: self.backend.reuse.reused(event), known)
        self.events += 1
        self.answered += self.lost is None
        self.compare(event, answer, known)
        return answer

    def compare(self, event: Mapping[str, Any], answer: Any, known: Any) -> None:
        if answer != known:
            self.different.add(event["event_id"])

    def memory(self, mode: MemoryMode, gateways: Mapping[str, Any], poisoning: Poisoning) -> SharedMemory:
        return KeptMemory(mode, gateways, poisoning=poisoning, kept=self)

    def finish(self, result: RunResult) -> dict[str, Any]:
        """Write the cases and the decisions; what was written, or None for each count of rows once the
        store has stopped."""
        backend = self.backend
        unknown = {
            "backend": "postgres", "world_id": backend.world_id, "run_id": backend.run_id,
            "world_loaded_now": backend.loaded, "reuse_queries": backend.reuse.queries,
            "indicator_queries": backend.registry.queries, "patterns_recorded": None, "cases_written": None,
            "case_events_written": None, "decisions_written": None,
        }  # fmt: skip
        written = self.ask(lambda: backend.finish(result), unknown)
        return {
            **written, "events": self.events, "events_answered": self.answered,
            "answered_otherwise": len(self.different), "seconds": round(self.seconds, 1),
            "stopped": self.lost,
        }  # fmt: skip

    def close(self) -> None:
        self.backend.close()


@dataclass
class KeptMemory(SharedMemory):
    """Shared memory whose confirmed patterns are also in the store's registry, and whose indicator
    matches come from SQL, for as long as the store answers."""

    kept: KeptStore | None = None

    async def learn(
        self, item: FeedItem, features: Any, events: Mapping[str, Mapping[str, Any]]
    ) -> Pattern | None:
        pattern = await super().learn(item, features, events)
        if pattern is not None and self.kept is not None:
            self.kept.ask(lambda: self.kept.backend.registry.confirm(pattern, item), None)
        return pattern

    def indicator_matches(self, event: Mapping[str, Any], day0_devices: frozenset[str]) -> list[PatternMatch]:
        known = super().indicator_matches(event, day0_devices)
        if self.kept is None:
            return known
        answer = self.kept.ask(lambda: self.kept.backend.registry.matches(event), known)
        self.kept.compare(event, answer, known)
        return answer


def incomplete(stats: Mapping[str, Any]) -> list[str]:
    """What the event store's part of a run lacks, for the run's list (``stats``: ``finish``'s)."""
    lines = []
    if stats["stopped"] is not None:
        lines.append(
            f"the event store stopped answering after {stats['events_answered']} of {stats['events']}"
            f" events ({stats['stopped']}): what it holds of this run is unfinished or unknown"
        )
    if stats["answered_otherwise"]:
        lines.append(
            "events whose exact joins SQL answered otherwise than the code in process:"
            f" {stats['answered_otherwise']}"
        )
    return lines
