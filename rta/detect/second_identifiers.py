"""The second detector with the first one's exact identifiers from a shared table (``rta identifiers``;
docs/shared-identifiers.md holds the rule, committed before this module and before the first count).

The worlds, the handover, the cutoff and the scoring are those of ``rta.detect.second``, whose rows are
counted again. Two rows are new. In :data:`POSTGRES_ONLY` neither detector has Meko, and detector 2 reads
the identifiers that detector 1 signed into the table (``rta.detect.shared_identifiers``). In :data:`BOTH`
it also gets the signed patterns from Meko's datapacks. Each new row runs with the table in memory and, if
there is a database, once more with the table in PostgreSQL, and every decision and trace line of the two is
compared.

Development worlds up to wave 3, rules agents and FakeMeko. No arm, cutoff, text or rule depends on it.
"""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from itertools import batched
from multiprocessing import get_context
from typing import Any

from psycopg import sql

from rta.config import DatabaseTarget, Settings
from rta.detect import second
from rta.detect.features import epoch
from rta.detect.noreuse import CUTOFF, SEEDS, InProcess, World
from rta.detect.pipeline import RunResult
from rta.detect.run import AGENT_NAMES
from rta.detect.second import KINDS, NORMAL, REBUILD, new_detector, replay_first, replay_second
from rta.detect.shared_identifiers import MemoryShelf, Shelf, attach_identifiers
from rta.detect.store_backend import check_store_seed, load_world_data, world_id_for
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.store import StoreError, migrate, session
from rta.store.identifiers import IdentifierTable
from rta.world import WorldData

POSTGRES_ONLY = "postgres_only"  # (f)
BOTH = "meko_and_postgres"  # (g)
NEW = (POSTGRES_ONLY, BOTH)
ROWS = (*second.ROWS, *NEW)


class NoMeko(InProcess):
    """A detector's gateway with no memory service behind it: nothing that it writes ever comes back."""

    agent_id = "rta-decider"

    def __init__(self, run_id: str) -> None:
        super().__init__(answers=False)
        self.run_id = run_id


def stored(world: World) -> WorldData:
    """What the store gets of a world: the events that the detectors replay, so none of wave 3."""
    from rta.world.generator import dumps_jsonl

    truth = world.truth
    digests = {
        name: hashlib.sha256(dumps_jsonl(rows)).hexdigest()
        for name, rows in (("accounts.jsonl", world.accounts), ("events.jsonl", world.events))
    }
    manifest = {**truth.manifest, "sha256": digests}
    return WorldData(world.seed, world.accounts, world.events, [], [], manifest, truth.config)


async def replay_shared(world: World, row: str, shelf: Shelf, key: bytes) -> RunResult:
    """Detector 2 of one of the :data:`NEW` rows, after detector 1 put its identifiers on ``shelf``. As in a
    real set-up there is one key, for the patterns and the identifiers."""
    if row not in NEW:
        raise ValueError(f"one of {', '.join(NEW)}")
    scope, meko = world_id_for(stored(world)), FakeMeko()
    opened: list[MemoryGateway] = []

    def detector(run_id: str) -> Any:
        if row == POSTGRES_ONLY:
            memory = new_detector({"decider": NoMeko(run_id)})
        else:
            gateways = {
                name: MemoryGateway(meko, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
                for name in AGENT_NAMES
            }
            opened.extend(gateways.values())
            memory = new_detector(gateways, key)
        attach_identifiers(memory, shelf, scope, key)
        return memory

    try:
        await replay_first(world, detector("detector-1"), "detector-1")
        return await replay_second(world, detector("detector-2"), "detector-2")
    finally:
        for gateway in opened:
            await gateway.aclose()


# ----- PostgreSQL ---------------------------------------------------------------------------------


@contextmanager
def scratch_schema(settings: Settings) -> Iterator[tuple[Settings, int]]:
    """The same database with a schema of its own, which is dropped afterwards, and the server's major
    version. The store's own tables are never touched."""
    if settings.database is not DatabaseTarget.URL:
        raise StoreError("This count runs on a PostgreSQL named by RTA_DATABASE_URL, not on Meko AMP.")
    name = f"rta_identifiers_{secrets.token_hex(4)}"
    mine = settings.model_copy(update={"database_schema": name})
    try:
        with session(mine) as conn:
            migrate(conn)
            version = conn.info.server_version // 10_000
        yield mine, version
    finally:
        with session(mine) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(name)))


def replay_on_postgres(world: World, row: str, settings: Settings, key: bytes) -> RunResult:
    check_store_seed(world.seed)
    there = stored(world)
    with session(settings) as conn:
        load_world_data(conn, there, world_id_for(there))
        return asyncio.run(replay_shared(world, row, IdentifierTable(conn, world_id_for(there)), key))


def differences(one: RunResult, two: RunResult) -> dict[str, int]:
    """How many decisions and trace lines there are, and how many are not the same in both runs."""
    found = {}
    for name in ("decisions", "traces"):
        a, b = getattr(one, name), getattr(two, name)
        found[name] = max(len(a), len(b))
        found[f"{name}_that_differ"] = abs(len(a) - len(b)) + sum(x != y for x, y in zip(a, b, strict=False))
    return found


# ----- the count ----------------------------------------------------------------------------------


def count(job: tuple[str, int, Settings | None]) -> dict[str, Any]:
    """Every row on one world, given as its kind, its seed and the database, if there is one."""
    kind, seed, settings = job
    world = second.read(kind, seed)
    runs = {row: asyncio.run(second.replay_offline(world, row)) for row in second.ROWS}
    compared = {}
    for row in NEW:
        key = secrets.token_bytes(32)  # its own for each row, so no row can read what another one wrote
        runs[row] = asyncio.run(replay_shared(world, row, MemoryShelf(), key))
        if settings is not None:
            compared[row] = differences(runs[row], replay_on_postgres(world, row, settings, key))
    shared = {row: runs[row].stats["shared_identifiers"] for row in NEW}
    return second.compare(world, runs) | {
        "matched_in_the_shared_store": {row: s["matched_in_the_shared_store"] for row, s in shared.items()},
        "rows_rejected": {row: sum(r["rows"] for r in s["rejected"]) for row, s in shared.items()},
        "postgres_against_memory": compared or None,
    }


def study(
    seeds: Sequence[int] = SEEDS, processes: int = 1, settings: Settings | None = None
) -> dict[str, Any]:
    """Every row on every world of both kinds. With ``settings`` the new rows run on its PostgreSQL too."""
    if settings is None:
        return _study(seeds, processes, None, None)
    with scratch_schema(settings) as (mine, version):
        return _study(seeds, processes, mine, version)


def _study(
    seeds: Sequence[int], processes: int, settings: Settings | None, version: int | None
) -> dict[str, Any]:
    jobs = [(kind, seed, settings) for kind in KINDS for seed in seeds]
    if processes == 1:
        rows = [count(job) for job in jobs]
    else:
        with ProcessPoolExecutor(processes, get_context("spawn")) as pool:
            rows = list(pool.map(count, jobs))
    kinds = {
        kind: {"variant": variant.record(), "total": total(mine), "worlds": list(mine)}
        for (kind, variant), mine in zip(KINDS.items(), batched(rows, len(seeds), strict=True), strict=True)
    }
    return {"cutoff": CUTOFF, "postgres_version": version, "kinds": kinds, "example": example(seeds)}


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    found = second.total(rows)
    for name in ("matched_in_the_shared_store", "rows_rejected"):
        found[name] = {row: sum(world[name][row] for world in rows) for row in NEW}
    compared = [world["postgres_against_memory"] for world in rows]
    found["postgres_against_memory"] = (
        {row: {k: sum(c[row][k] for c in compared) for k in compared[0][row]} for row in NEW}
        if all(compared)
        else None
    )
    return found


def example(seeds: Sequence[int] = SEEDS) -> dict[str, Any] | None:
    """The first returning campaign of the normal worlds that detector 2 catches with (g) and not with (b):
    its first flag, and the identifier match in force there as the trace gives it."""
    for seed in seeds:
        world = second.read(NORMAL, seed)
        runs = {
            REBUILD: asyncio.run(second.replay_offline(world, REBUILD)),
            BOTH: asyncio.run(replay_shared(world, BOTH, MemoryShelf(), secrets.token_bytes(32))),
        }
        caught = _caught(world, runs)
        for campaign in world.truth.campaigns:
            row = caught.get(campaign["campaign_id"])
            if row is None or row[BOTH] != "indicator" or row[REBUILD] is not None:
                continue
            score = {name: {d["event_id"]: d for d in run.decisions} for name, run in runs.items()}
            ids = campaign["event_ids"]
            done = campaign["completion"]["event_id"]
            event_id = next(i for i in ids if score[BOTH][i]["score"] >= CUTOFF)
            line = next((t for t in runs[BOTH].traces if t["event_id"] == event_id), None)
            if line is None:  # the case's standing score flagged it: no line of its own
                continue
            at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
            return {
                "seed": seed,
                "campaign_id": campaign["campaign_id"],
                "playbook": campaign["playbook"],
                "event_id": event_id,
                "identifiers": line["identifiers"],
                "action": line["action"],
                "scores": {name: found[event_id]["score"] for name, found in score.items()},
                "minutes_before_the_harm": (at[done] - at[event_id]) // 60,
            }
    return None


def _caught(world: World, runs: Mapping[str, RunResult]) -> dict[str, dict[str, Any]]:
    return {c["campaign_id"]: c for c in second.compare(world, runs)["campaigns"]}
