"""The detector on the event store: exact joins and results in PostgreSQL (``rta run --store postgres``).

The in-process backend (the default) keeps the prefilter's cross-account joins and the confirmed
indicators in dictionaries. This one keeps them in the event store (``rta/store``), locally, in CI
or on Meko AMP (``RTA_DATABASE``), and gives the same answers, so every score, action and trace is
identical (a test compares the files byte for byte):

- The world's accounts and events are loaded into the store first (``rta.store.load_world``;
  loading the same files again is a no-op), under ``seed-<n>-<first 12 hex digits of the events'
  SHA-256>``, so a world from another generator version never collides with it.
- **Cross-account reuse** (``StoreReuse``): a device, payee or caller number another account used
  before the event, from ``rta.store.queries.reuse_as_of``.
- **Confirmed indicators** (``StoreRegistry``): each pattern the analyst feed confirms is written
  to ``pattern_registry`` with its provenance (who confirmed it, when, from which feed item, its
  signals, indicators and events), and every event's identifiers are matched against the
  registry in SQL (``rta.store.queries.indicator_hits``). Meko keeps the behaviour text only.
- **Results**: the run is stored as ``<run id>.<first 12 hex digits of the events' SHA-256>``
  (``store_run_id``), so a run over another world, a new generator version say, never replaces
  it. While it runs it lives under a staging id (``rta.store.results.begin_run``); at the end one
  transaction replaces the finished run of the same id, moves the patterns over and copies the
  cases, the events in them and one decision per event (with the evidence ids) into ``cases``,
  ``case_events`` and ``decisions``. A run that fails leaves the previous finished run as it was
  and deletes its staging run.

Time: a lookup for an event sees only the day-0 snapshot and events before it in replay order
(timestamp, then event id), and a confirmed indicator only from its confirmation on, as in
process. Queries answer a batch of upcoming events at once (each event still gets only its own
past) so a world needs a handful of round trips rather than thousands: Meko AMP is remote and has
at most one vCPU. A new confirmation empties the indicator batch, so later events are matched
against the registry as it is then.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

from rta.config import Settings
from rta.detect.agents import PatternMatch
from rta.detect.features import WINDOW_SECONDS, behaviour
from rta.detect.feed import FeedItem
from rta.detect.memory import MemoryMode, Pattern, SharedMemory
from rta.detect.pipeline import RunResult
from rta.detect.poisoning import Poisoning
from rta.detect.run import RUNNABLE_SEEDS
from rta.store import StoreError, connect, load_world, migrate, read_world
from rta.store.queries import indicator_hits, reuse_as_of
from rta.store.results import CaseRow, DecisionRow, abandon_run, begin_run, confirm_pattern, finish_run
from rta.world import WorldData

# Events answered per query. A seed-0 world (about 2,200 events) takes five reuse queries and a
# few indicator queries per confirmation.
BATCH = 512
INDICATOR_KINDS = ("device", "payee", "caller", "ip")  # the order of rta.detect.features.entities
CONFIRMED_BY = "analyst feed"


def _ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def check_store_seed(seed: int) -> None:
    """A run on the event store is one of a tuning world (0, 1) or a development world (100-119). The
    burned seed 2, the reported worlds (3-22), whatever the freeze record unlocks, and the scenarios of
    v2 (negative seeds) are refused: none of them runs on a database."""
    if seed not in RUNNABLE_SEEDS:
        raise StoreError(
            "The event store takes runs of the tuning worlds 0 and 1 and of the development worlds 100-119"
            " only."
        )


def world_id_for(world: WorldData) -> str:
    return f"seed-{world.seed}-{_digest(world)}"


def store_run_id(run_id: str, world: WorldData) -> str:
    """The run's id in the store: the run id of the output directory plus the world's digest."""
    return f"{run_id}.{_digest(world)}"


def _digest(world: WorldData) -> str:
    return world.manifest["sha256"]["events.jsonl"][:12]


class _Batches:
    """Answers per event, fetched a batch of upcoming events at a time, used once each."""

    def __init__(self) -> None:
        self.cache: dict[str, Any] = {}
        self.queries = 0

    def take(self, event: Mapping[str, Any], fetch: Any) -> Any:
        event_id = event["event_id"]
        if event_id not in self.cache:
            self.cache = fetch((_ts(event["ts"]), event_id))
            self.queries += 1
        if event_id not in self.cache:
            raise StoreError("An event of the replay is not in the event store's world.")
        return self.cache.pop(event_id)


class StoreReuse:
    """``rta.detect.features.ReuseLookup`` answered by the event store."""

    def __init__(self, conn: psycopg.Connection, world_id: str, *, batch: int = BATCH) -> None:
        self.conn, self.world_id, self.batch = conn, world_id, batch
        self._batches = _Batches()

    @property
    def queries(self) -> int:
        return self._batches.queries

    def reused(self, event: Mapping[str, Any]) -> tuple[str, ...]:
        return self._batches.take(event, self._fetch)

    def _fetch(self, start: tuple[datetime, str]) -> dict[str, tuple[str, ...]]:
        rows = reuse_as_of(self.conn, self.world_id, start=start, limit=self.batch)
        return {
            r.event_id: tuple(kind for kind, hit in (("device", r.device), ("payee", r.payee),
                                                     ("caller", r.caller)) if hit)
            for r in rows
        }  # fmt: skip


class StoreRegistry:
    """The run's confirmed patterns in ``pattern_registry``, and the exact indicator matches."""

    def __init__(self, conn: psycopg.Connection, world_id: str, run_id: str, *, batch: int = BATCH) -> None:
        self.conn, self.world_id, self.run_id, self.batch = conn, world_id, run_id, batch
        self.confirmed = 0
        self._batches = _Batches()

    @property
    def queries(self) -> int:
        return self._batches.queries

    def confirm(self, pattern: Pattern, item: FeedItem) -> None:
        self.confirmed += 1
        confirm_pattern(
            self.conn,
            self.run_id,
            pattern.pattern_id,
            summary=f"confirmed account takeover pattern: {behaviour(pattern.signals)}",
            confirmed_at=datetime.fromtimestamp(item.confirmed_at, UTC),
            evidence={
                "learned": self.confirmed,
                "confirmed_by": CONFIRMED_BY,
                "feed_id": item.feed_id,
                "signals": sorted(pattern.signals),
                "indicators": sorted([kind, value] for kind, value in pattern.indicators),
                "event_ids": list(pattern.event_ids),
            },
        )
        self._batches.cache = {}  # answered against the old registry

    def matches(self, event: Mapping[str, Any]) -> list[PatternMatch]:
        if not self.confirmed:
            return []
        return self._batches.take(event, self._fetch)

    def _fetch(self, start: tuple[datetime, str]) -> dict[str, list[PatternMatch]]:
        ids, hits = indicator_hits(self.conn, self.world_id, self.run_id, start=start, limit=self.batch)
        # Per identifier kind, the first pattern confirmed with it counts (as in process); the
        # matches follow the kinds' order, one per pattern.
        first: dict[str, dict[str, str]] = {event_id: {} for event_id in ids}
        for hit in sorted(hits, key=lambda h: h.learned):
            first[hit.event_id].setdefault(hit.kind, hit.pattern_id)
        answers: dict[str, list[PatternMatch]] = {}
        for event_id, by_kind in first.items():
            patterns = dict.fromkeys(by_kind[kind] for kind in INDICATOR_KINDS if kind in by_kind)
            answers[event_id] = [PatternMatch(p, "indicator", (event_id,)) for p in patterns]
        return answers


@dataclass
class StoreMemory(SharedMemory):
    """Shared memory whose confirmed indicators live in the event store's pattern registry.
    Learning, recall and Meko writes are the in-process memory's; a confirmed pattern is also
    recorded in the registry, and indicator matches come from SQL."""

    registry: StoreRegistry | None = None

    async def learn(
        self, item: FeedItem, features: Any, events: Mapping[str, Mapping[str, Any]]
    ) -> Pattern | None:
        pattern = await super().learn(item, features, events)
        if pattern is not None and self.registry is not None:
            self.registry.confirm(pattern, item)
        return pattern

    def indicator_matches(self, event: Mapping[str, Any], day0_devices: frozenset[str]) -> list[PatternMatch]:
        if self.registry is None:
            return super().indicator_matches(event, day0_devices)
        return self.registry.matches(event)  # the store's day-0 devices are the same snapshot


class StoreBackend:
    """One run on the event store: the connection, the world, the lookups and the result writes."""

    def __init__(
        self, conn: psycopg.Connection, world_id: str, run_id: str, staging: str, *, batch: int = BATCH
    ) -> None:
        self.conn, self.world_id, self.run_id, self.staging = conn, world_id, run_id, staging
        self.reuse = StoreReuse(conn, world_id, batch=batch)
        self.registry = StoreRegistry(conn, world_id, staging, batch=batch)  # patterns staged too
        self.loaded = False
        self.finished = False

    @classmethod
    def open(
        cls,
        settings: Settings,
        world: WorldData,
        run_id: str,
        *,
        arm: str,
        meko_mode: str,
        config: Mapping[str, Any],
        batch: int = BATCH,
    ) -> StoreBackend:
        """Connect (``RTA_DATABASE``: a URL or Meko AMP), bring the schema up to date, load the
        world if it is not there yet and start the run under a staging id. ``run_id`` is the
        output directory's; the store keeps it with the world's digest (``store_run_id``)."""
        check_store_seed(world.seed)
        conn = connect(settings)
        try:
            migrate(conn)
            world_id = world_id_for(world)
            loaded = load_world_data(conn, world, world_id)
            final = store_run_id(run_id, world)
            staging = begin_run(conn, final, world_id, arm=arm, meko_mode=meko_mode, config=config)
        except BaseException:
            conn.close()
            raise
        backend = cls(conn, world_id, final, staging, batch=batch)
        backend.loaded = loaded
        return backend

    def memory(self, mode: MemoryMode, gateways: Mapping[str, Any], poisoning: Poisoning) -> StoreMemory:
        """The run's shared memory, with its confirmed indicators in this store."""
        return StoreMemory(mode, gateways, poisoning=poisoning, registry=self.registry)

    def finish(self, result: RunResult) -> dict[str, Any]:
        """Write the run's cases and decisions; returns what was written and how many queries the
        lookups took."""
        cases, decisions = result_rows(result)
        finish_run(self.conn, self.staging, self.run_id, self.world_id, cases, decisions)
        self.finished = True
        return {
            "backend": "postgres",
            "world_id": self.world_id,
            "run_id": self.run_id,
            "world_loaded_now": self.loaded,
            "reuse_queries": self.reuse.queries,
            "indicator_queries": self.registry.queries,
            "patterns_recorded": self.registry.confirmed,
            "cases_written": len(cases),
            "case_events_written": sum(len(dict.fromkeys(c.event_ids)) for c in cases),
            "decisions_written": len(decisions),
        }

    def close(self) -> None:
        """Close the connection. An unfinished run's staging rows are deleted first, best effort:
        the error that stopped the run is the one the caller sees, and the finished run with the
        same id was never touched."""
        try:
            if not self.finished and not self.conn.closed:
                abandon_run(self.conn, self.staging)
        except (StoreError, psycopg.Error):
            pass
        finally:
            self.conn.close()


def load_world_data(conn: psycopg.Connection, world: WorldData, world_id: str) -> bool:
    """Load the world's detector files (accounts and events) through the store's checked loader.
    Only those two files and a manifest naming their digests are written, to a temporary
    directory: the labels and campaigns stay out. Returns whether anything was loaded now."""
    from rta.world.generator import dumps_jsonl

    files = {"accounts.jsonl": dumps_jsonl(world.accounts), "events.jsonl": dumps_jsonl(world.events)}
    digests = world.manifest["sha256"]
    manifest = {
        "seed": world.seed,
        "generator_version": world.manifest["generator_version"],
        "start": world.manifest["start"],
        "days": world.manifest["days"],
        "sha256": {name: digests[name] for name in files},
    }
    with tempfile.TemporaryDirectory(prefix="rta-world-") as tmp:
        directory = Path(tmp)
        for name, data in files.items():
            (directory / name).write_bytes(data)
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return load_world(conn, read_world(directory), world_id=world_id).loaded


def result_rows(result: RunResult) -> tuple[list[CaseRow], list[DecisionRow]]:
    """The cases and decisions of a finished run as store rows.

    A case opens at its first update (its trigger event) and closes 48 hours after its last
    signal, if the replay went on past that; otherwise it is still open. Its events are the
    events it decided and every evidence id its decisions cite."""
    rationale = {t["event_id"]: t["reasoning"] for t in result.traces}
    end = max((_ts(d["ts"]) for d in result.decisions), default=None)
    first: dict[str, Mapping[str, Any]] = {}
    last_update: dict[str, datetime] = {}
    for trace in result.traces:
        first.setdefault(trace["case_id"], trace)
        last_update[trace["case_id"]] = _ts(trace["ts"])
    members: dict[str, list[str]] = {case_id: [] for case_id in first}
    accounts: dict[str, str] = {}
    decisions = []
    for d in result.decisions:
        case_id = d["case_id"]
        if case_id is not None:
            members[case_id].extend((d["event_id"], *d["evidence_ids"]))
            accounts.setdefault(case_id, d["account_id"])
        decisions.append(
            DecisionRow(
                decision_id=d["event_id"],
                event_id=d["event_id"],
                case_id=case_id,
                decided_at=_ts(d["ts"]),
                action=d["action"],
                risk_score=d["score"] / 100,
                rationale=rationale.get(d["event_id"]) if d["agent_called"] else None,
                evidence={
                    "score": d["score"],
                    "evidence_ids": list(d["evidence_ids"]),
                    "agent_called": d["agent_called"],
                },
            )
        )
    window = timedelta(seconds=WINDOW_SECONDS)
    cases = []
    for case_id, trace in first.items():
        closes = last_update[case_id] + window
        cases.append(
            CaseRow(
                case_id=case_id,
                account_id=accounts[case_id],
                trigger_event_id=trace["event_id"],
                opened_at=_ts(trace["ts"]),
                closed_at=closes if end is not None and end > closes else None,
                event_ids=tuple(dict.fromkeys(members[case_id])),
            )
        )
    return cases, decisions
