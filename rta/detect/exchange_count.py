"""``rta exchange --count``: what two detectors get from each other, by the rule in docs/exchange-record.md.

The rule was committed before this module and before the first count.

Development worlds up to wave 3, rules agents and FakeMeko. It is exploratory: no arm, cutoff, text or rule
depends on it, and the exchange is off in every arm.
"""

from __future__ import annotations

import asyncio
import dataclasses
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from itertools import batched
from multiprocessing import get_context
from typing import Any

from rta.detect import second as S
from rta.detect.exchange import new_key
from rta.detect.exchange_world import (
    BOTH,
    PACKS,
    A,
    B,
    Local,
    Planter,
    Wrong,
    bank,
    ends,
    gateways,
    genuine,
    in_order,
    lockstep,
    open_local,
    plan,
    trusted,
    wrong_confirmation,
)
from rta.detect.features import epoch
from rta.detect.noreuse import CUTOFF, SEEDS, World
from rta.detect.recall_report import CLASSES, classify, evidence_at
from rta.eval.harness import WorldRun
from rta.memory import Datapacks, FakeMeko, MemoryHit
from rta.memory.gateway import ListedMemory, Listing

ALONE, A_TO_B, B_TO_A, EXCHANGE, PLAIN_LIST, ONE = (
    "alone", "a_to_b", "b_to_a", "exchange", "plain_list", "one_detector",
)  # fmt: skip
WRONG, WITHDRAWN = "wrong_confirmation", "withdrawn"
ROWS = (ALONE, A_TO_B, B_TO_A, EXCHANGE, PLAIN_LIST, ONE)
# Whose patterns each detector takes. In the one-way rows the giver takes its own only.
TRUSTS = {
    A_TO_B: {A: (A,), B: (A, B)},
    B_TO_A: {A: (A, B), B: (B,)},
}
ONLY_GIVES = {A: A_TO_B, B: B_TO_A}  # the row in which this bank learns nothing from the other


class SharedList(S.SharedList):
    """The plain list, which can also be listed. Its memories are named by the run that wrote them."""

    async def write_pattern(self, key: str, text: str, metadata: Mapping[str, Any] | None = None) -> str:
        name = f"{self.run_id}:{key}"
        self.patterns.append(MemoryHit(name, text, None, metadata or {}, "memory"))
        return name

    async def list_memories(self, _pack: str) -> Listing:
        listed = tuple(ListedMemory(hit.id, hit.text) for hit in self.patterns)
        return Listing(listed, len(listed), 1)


@dataclass
class Run:
    """One row on one world."""

    sides: dict[str, Local]
    decisions: list[dict[str, Any]]
    store: FakeMeko
    planted: str | None = None
    public: dict[str, str] = field(default_factory=dict)  # each detector's public key


async def replay(
    world: World, row: str, wrong: Wrong | None = None, unsaid: tuple[str, str] | None = None,
    *, whole: bool = False, packs: Mapping[str, Datapacks] = PACKS,
) -> Run:  # fmt: skip
    """One row, with both detectors in this process and nothing leaving the machine. ``unsaid`` is a bank and
    the number of a confirmation that its analyst never gives (the demo's control). ``whole``: the detectors
    keep their whole decisions in Meko (``rta.detect.exchange_record``); no decision changes.
    ``packs``: each detector's datapacks."""
    names = (BOTH,) if row == ONE else (A, B)
    keys = {name: new_key() for name in names}
    public = {name: key for name, (_, key) in keys.items()}
    store = FakeMeko()
    transports: dict[str, Any] = {name: store for name in names}
    if row == ALONE:
        transports = {name: FakeMeko() for name in names}
    if row == PLAIN_LIST:
        first = SharedList("a-1")
        transports = {A: {"decider": first}, B: {"decider": SharedList("b-1", first)}}
    plans = {name: plan(world, name, wrong, row == WITHDRAWN) for name in names}
    if unsaid is not None:
        name, feed_id = unsaid
        feed = tuple(item for item in plans[name].feed if item.feed_id != feed_id)
        plans[name] = dataclasses.replace(plans[name], feed=feed)
    sides = {}
    for name in names:
        opened = transports[name] if row == PLAIN_LIST else gateways(transports[name], name, packs)
        trust = trusted(TRUSTS.get(row, {}).get(name, names), public)
        what = dataclasses.replace(plans[name], whole=whole)
        sides[name] = await open_local(what, opened, keys[name][0], trust)
    planter = Planter(store, wrong) if row == WITHDRAWN and wrong is not None else None
    await lockstep(world, sides, planter)
    return Run(
        sides, in_order(world, [side.result() for side in sides.values()]), store,
        planter.planted if planter else None, public,
    )  # fmt: skip


# ----- one world ----------------------------------------------------------------------------------


def scored(world: World, run: Run) -> WorldRun:
    return WorldRun(world.seed, world.truth, run.decisions, S.RETURNING)


def evidence(run: Run) -> dict[str, Any]:
    """The trace in force at every event. The two detectors number their cases alike, so each for itself."""
    found: dict[str, Any] = {}
    for side in run.sides.values():
        found |= evidence_at(side.pipeline.traces, side.pipeline.decisions)
    return found


def flagged_genuine(world: World, run: Run, after: int = -1) -> int:
    """Genuine customers with a flagged event later than ``after``."""
    kept, at = genuine(world), {e["event_id"]: epoch(e["ts"]) for e in world.truth.events}
    return len({
        d["account_id"] for d in run.decisions
        if d["score"] >= CUTOFF and d["account_id"] in kept and at[d["event_id"]] > after
    })  # fmt: skip


def taught(run: Run, trace: Mapping[str, Any] | None, victim: str) -> list[dict[str, Any]]:
    """The patterns of the other bank that count in this trace."""
    if trace is None:
        return []
    return [p for p in trace["lineage"] if p["signed_by"] != bank(victim)]


def _began_with(
    world: World, run: Run, scores: WorldRun, traces: Mapping[str, Any], lesson: Mapping[str, Any], name: str
) -> bool:
    """Whether the attack behind a lesson was itself caught with a pattern of the bank called ``name``
    counting at its first flag."""
    feed = run.sides[lesson["signed_by"]].plan.feed
    events = next(i.event_ids for i in feed if i.feed_id == lesson["confirmed_by"]["feed_id"])
    source = next((c for c in world.truth.campaigns if set(c["event_ids"]) == set(events)), None)
    position = None if source is None else scores.first_flag(source, CUTOFF)
    if source is None or position is None:
        return False
    return any(p["signed_by"] == name for p in traces[source["event_ids"][position]]["lineage"])


def compare(world: World, runs: Mapping[str, Run], wrong: Wrong | None) -> dict[str, Any]:
    """All rows of one world side by side."""
    by_row = {row: scored(world, run) for row, run in runs.items()}
    traces = {row: evidence(runs[row]) for row in ROWS}
    campaigns = []
    for campaign in world.truth.campaigns:
        if campaign["wave"] not in S.RETURNING:
            continue
        victim = campaign["victim_account_id"]
        found: dict[str, Any] = {
            "campaign_id": campaign["campaign_id"], "playbook": campaign["playbook"], "bank": bank(victim),
        }  # fmt: skip
        for row, run in by_row.items():
            position = run.first_flag(campaign, CUTOFF)
            event_id = None if position is None else campaign["event_ids"][position]
            if row in ROWS:
                found[row] = None if event_id is None else classify(traces[row][event_id])
            else:  # a withdrawal changes a case between two traces, so only whether it was caught
                found[row] = event_id is not None
            if row == EXCHANGE and event_id is not None:
                lessons = taught(runs[row], traces[row][event_id], victim)
                found["first_flag"] = event_id
                found["taught_by_the_other"] = bool(lessons)
                found["derived_from_its_own"] = any(
                    parent["signed_by"] == bank(victim) for p in lessons for parent in p["derived_from"]
                )
                found["lesson_began_with_its_own"] = any(
                    _began_with(world, runs[row], by_row[row], traces[row], p, bank(victim)) for p in lessons
                )
        campaigns.append(found)
    after = None if wrong is None else wrong.withdrawn_at
    return {
        "seed": world.seed,
        "campaigns": campaigns,
        "genuine_customers": by_row[EXCHANGE].cohort,
        "genuine_flagged": {row: run.fp_customers(CUTOFF) for row, run in by_row.items()},
        "confirmed_later": {
            row: sum(
                item["pattern_id"] is not None and item["feed_id"] in side.plan.if_flagged
                for side in runs[row].sides.values()
                for item in side.pipeline.feed_log
            )
            for row in ROWS
        },
        "wrong": None if wrong is None or after is None else {
            "account_id": wrong.account_id, "bank": bank(wrong.account_id),
            "withdrawn_before_the_end": after < ends(world),
            "genuine_flagged_after": {
                row: flagged_genuine(world, runs[row], after) for row in (EXCHANGE, WRONG, WITHDRAWN)
            },
            "counted_after": {row: _counted_after(runs[row], wrong) for row in (WRONG, WITHDRAWN)},
        },
    }  # fmt: skip


def _counted_after(run: Run, wrong: Wrong) -> int:
    """How many case updates after the withdrawal still count the wrong pattern."""
    owner = run.sides[bank(wrong.account_id)]
    mine = owner.memory.exchange.known.values()
    ref = next(
        k.ref for k in mine if (k.ref.signer, k.feed_id) == (owner.memory.exchange.signer, owner.plan.wrong)
    )
    found = 0
    for side in run.sides.values():
        known = side.memory.exchange.known.get(ref)
        found += known is not None and sum(
            known.name in {p["pattern_id"] for p in line["guard"]["pattern_matches"]}
            for line in side.pipeline.traces
            if epoch(line["ts"]) > wrong.withdrawn_at
        )
    return found


async def every_row(world: World) -> tuple[dict[str, Run], Wrong | None]:
    runs = {row: await replay(world, row) for row in ROWS}
    wrong = wrong_confirmation(world, runs[EXCHANGE].sides)
    # A world without a wrong confirmation is the same in all three.
    runs |= {
        row: runs[EXCHANGE] if wrong is None else await replay(world, row, wrong)
        for row in (WRONG, WITHDRAWN)
    }
    return runs, wrong


def count(world_of: tuple[str, int]) -> dict[str, Any]:
    """Every row on one world, given as its kind and seed."""
    world = S.read(*world_of)
    return compare(world, *asyncio.run(every_row(world)))


# ----- all worlds ---------------------------------------------------------------------------------


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The worlds of one kind, added up."""
    campaigns = [c for row in rows for c in row["campaigns"]]
    every = (*ROWS, WRONG, WITHDRAWN)
    gained = [c for c in campaigns if c[EXCHANGE] and not c[ALONE]]
    wrong = [row["wrong"] for row in rows if row["wrong"]]
    return {
        "worlds": len(rows),
        "campaigns": len(campaigns),
        "campaigns_by_bank": {name: sum(c["bank"] == name for c in campaigns) for name in (A, B)},
        "caught": {row: sum(bool(c[row]) for c in campaigns) for row in every},
        "caught_by_bank": {
            row: {name: sum(bool(c[row]) for c in campaigns if c["bank"] == name) for name in (A, B)}
            for row in every
        },
        "evidence": {row: {kind: sum(c[row] == kind for c in campaigns) for kind in CLASSES} for row in ROWS},
        "genuine_customers": sum(row["genuine_customers"] for row in rows),
        "genuine_flagged": {row: sum(r["genuine_flagged"][row] for r in rows) for row in every},
        "confirmed_later": {row: sum(r["confirmed_later"][row] for r in rows) for row in ROWS},
        "by_playbook": {
            playbook: {"campaigns": len(same)} | {row: sum(bool(c[row]) for c in same) for row in ROWS}
            for playbook in sorted({c["playbook"] for c in campaigns})
            if (same := [c for c in campaigns if c["playbook"] == playbook])
        },
        "exchange_against_alone": {
            "only_with_it": len(gained),
            "only_without_it": sum(1 for c in campaigns if c[ALONE] and not c[EXCHANGE]),
            "only_with_it_by_playbook": dict(sorted(Counter(c["playbook"] for c in gained).items())),
        },
        "taught_by_the_other": sum(bool(c.get("taught_by_the_other")) for c in campaigns),
        "derived_from_its_own": sum(bool(c.get("derived_from_its_own")) for c in campaigns),
        "fits_the_example": sum(fits(c) for c in campaigns),
        "fits_but_not_derived": sum(fits(c, derived=False) for c in campaigns),
        "fits_and_missed_alone": sum(fits(c) and not c[ALONE] for c in campaigns),
        "fits_missed_alone_and_lesson_began_with_its_own": sum(
            fits(c) and not c[ALONE] and c["lesson_began_with_its_own"] for c in campaigns
        ),
        "wrong_confirmation": {
            "worlds": len(wrong),
            "withdrawn_before_the_end": sum(w["withdrawn_before_the_end"] for w in wrong),
            "genuine_flagged_after": {
                row: sum(w["genuine_flagged_after"][row] for w in wrong)
                for row in (EXCHANGE, WRONG, WITHDRAWN)
            },
            "counted_after": {row: sum(w["counted_after"][row] for w in wrong) for row in (WRONG, WITHDRAWN)},
        },
    }


def fits(campaign: Mapping[str, Any], derived: bool = True) -> bool:
    """Whether an attack fits the rule for the example."""
    lesson = campaign.get("derived_from_its_own" if derived else "taught_by_the_other")
    return bool(lesson) and not campaign[ONLY_GIVES[campaign["bank"]]]


def example(kinds: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    """The example of the demo: the first attack that fits the rule."""
    for derived in (True, False):
        for kind, counted in kinds.items():
            for row in counted["worlds"]:
                if not row["wrong"] or not row["wrong"]["withdrawn_before_the_end"]:
                    continue
                if able := [c for c in row["campaigns"] if fits(c, derived)]:
                    at = {e["event_id"]: i for i, e in enumerate(S.read(kind, row["seed"]).events)}
                    first = min(able, key=lambda c: at[c["first_flag"]])
                    return {"kind": kind, "seed": row["seed"], "derived": derived, **first}
    return None


def study(seeds: Sequence[int] = SEEDS, processes: int = 1) -> dict[str, Any]:
    """Every row on every world of both kinds: the totals, each world's own counts and the example."""
    worlds = [(kind, seed) for kind in S.KINDS for seed in seeds]
    if processes == 1:
        rows = [count(world) for world in worlds]
    else:
        with ProcessPoolExecutor(processes, get_context("spawn")) as pool:
            rows = list(pool.map(count, worlds))
    kinds = {
        kind: {"total": total(mine), "worlds": list(mine)}
        for kind, mine in zip(S.KINDS, batched(rows, len(seeds), strict=True), strict=True)
    }
    return {
        "cutoff": CUTOFF,
        "kinds": kinds,
        "example": example(kinds),
    }
