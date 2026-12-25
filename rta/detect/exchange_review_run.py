"""``rta exchange --review``: the review list (``rta.detect.exchange_review``) for the story's mistake, and
how often such a mistake changes an action on all development worlds (docs/exchange.md, "The review list").

Rules agents, FakeMeko and development worlds only. Each bank reads Meko through a connection that passes on
nothing but reads (``rta.investigate.lookups.ReadOnly``). As every reader's, it opens an empty conversation of
its own, because Meko wants one before it lists anything.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from multiprocessing import get_context
from typing import Any

from rta.detect import second as S
from rta.detect.exchange import REASONS, Ref
from rta.detect.exchange_count import EXCHANGE, WITHDRAWN, replay
from rta.detect.exchange_process import together
from rta.detect.exchange_review import (
    KEEP,
    LOOK,
    NOTHING,
    Look,
    Outcome,
    Review,
    Row,
    case_list,
    read_meko,
    review,
)
from rta.detect.exchange_story import BANKS, KIND, SEED, when
from rta.detect.exchange_world import RUNS, bank, genuine, wrong_confirmation
from rta.detect.noreuse import SEEDS, World
from rta.investigate.lookups import LISTING, READS, ReadOnly
from rta.memory import MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS

AGENT = "rta-reviewer"
DONE = {"allow": "allowed", "step_up": "asked for proof", "hold": "held", "block": "blocked"}


@dataclass(frozen=True)
class Reviewed:
    """Both banks' lists after one withdrawal."""

    withdrawn: tuple[tuple[str, Mapping[str, Any]], ...]  # a pattern in a few words, and its withdrawal
    banks: Mapping[str, Review]
    genuine: frozenset[str]  # of the customers in the lists: the evaluator's view, no part of the advice


async def of(
    world: World, store: Any, public: Mapping[str, str], decisions: Mapping[str, Sequence[Mapping[str, Any]]]
) -> Reviewed:
    """Each bank asks Meko for itself. ``decisions`` are what its own case list is made from."""
    banks: dict[str, Review] = {}
    withdrawn: Mapping[Ref, Mapping[str, Any]] = {}
    for name, own in decisions.items():
        gateway = MemoryGateway(
            ReadOnly(store, reads=READS | LISTING), FAKE_DATAPACKS, agent_id=AGENT, run_id=f"review-{name}"
        )
        held = await read_meko(gateway, public)
        if held is None:
            raise RuntimeError("Meko lists no withdrawals or no turns now, so there is no review list")
        banks[name], withdrawn = review(name, held, case_list(own), {RUNS[name]}), held.withdrawn
    named = {row.customer for found in banks.values() for row in (*found.rows, *found.indirect)}
    return Reviewed(
        tuple((f"{BANKS[why['by']]}'s {ref.pattern_id}", why) for ref, why in withdrawn.items()),
        banks,
        frozenset(named & genuine(world)),
    )


def run() -> Reviewed:
    """The lists for the story's mistake, each bank's detector in a process of its own."""

    async def go() -> Reviewed:
        world = S.read(KIND, SEED)
        wrong = wrong_confirmation(world, (await replay(world, EXCHANGE)).sides)
        done = await together(world, wrong, whole=True)
        decisions = {name: result.decisions for name, result in done.results.items()}
        return await of(world, done.store, done.public, decisions)

    return asyncio.run(go())


# ----- the words ----------------------------------------------------------------------------------


def said(look: Look) -> tuple[str, str]:
    """What the detector did, and what it is without the pattern."""
    return _said(look.then, "not known"), _said(look.without, "cannot be said")


def _said(outcome: Outcome | None, unknown: str) -> str:
    return unknown if outcome is None else f"{DONE[outcome.action]}, {outcome.score}"


def beside(row: Row) -> list[str]:
    """What a person has to know beside the two actions: a decision of which nothing can be said, and a
    pattern in the same case that was derived from the withdrawn one."""
    found = [f"{look.event_id}: {look.unsaid}" for look in row.looks if look.unsaid][:1]
    return [*found, "a derived pattern counted, too"] if row.derived else found


def note(row: Row) -> str:
    """The same, after the other decision that the advice rests on, if it rests on one."""
    found = beside(row)
    if row.other is not None and row.advice != LOOK:
        kept = _said(row.other.without, "")
        found.insert(0, f"another decision of the case, without the pattern: {kept} on {when(row.other.ts)}")
    return "; ".join(found)


RULE = (
    "The advice is a fixed rule of the two actions. It releases nobody: a person does.",
    "The score without the pattern is computed again from the decision's turn in Meko. A detector's turn is"
    " not signed, so it is no proof.",
)


def lines(found: Reviewed) -> list[str]:
    """Both lists for the terminal."""
    told = []
    for name, why in found.withdrawn:
        told.append(f"{name}: withdrawn {when(why['at'])}, because {REASONS[why['reason']]}.")
    for name, one in found.banks.items():
        told += ["", f"{BANKS[name]}: {_customers(one.rows)} in {one.turns} decision turns"]
        for row in one.rows:
            then, without = said(row.shown)
            told.append(
                f"  {row.customer}  {when(row.shown.ts):<13}{then:<21} without it {without:<21} {row.advice}"
            )
            if more := note(row):
                told.append(f"         {more}")
        if one.indirect:
            who = ", ".join(dict.fromkeys(row.customer for row in one.indirect))
            told.append(f"  indirect, only for a look: {who}. A pattern counted that was derived from it.")
        if one.left_out:
            told.append(f"  left out: {one.left_out} turns that do not fit the bank's own case list")
        if one.lineage_cut:
            told.append(f"  {one.lineage_cut} turns left out parents, so an indirect case may be missing")
        if one.unread:
            told.append(f"  {one.unread} conversations could not be read, so an indirect case may be missing")
    listed = {row.customer for one in found.banks.values() for row in one.rows}
    who = ", ".join(sorted(found.genuine & listed)) or "none of them"
    return [*told, "", *RULE, f"Evaluator's view, no part of the advice: genuine are {who}."]


def _customers(rows: Sequence[Row]) -> str:
    n = len({row.customer for row in rows})
    return f"{n} customer{'' if n == 1 else 's'}"


# ----- on all development worlds ------------------------------------------------------------------


def count(world_of: tuple[str, int]) -> dict[str, Any]:
    """The lists after the world's mistake, and whether the scores without the pattern are those of the replay
    in which nobody made it."""
    kind, seed = world_of
    world = S.read(kind, seed)

    async def go() -> dict[str, Any]:
        before = await replay(world, EXCHANGE)
        wrong = wrong_confirmation(world, before.sides)
        if wrong is None:
            return {"seed": seed, "mistake": False}
        done = await replay(world, WITHDRAWN, wrong, whole=True)
        decisions = {name: side.pipeline.decisions for name, side in done.sides.items()}
        found = await of(world, done.store, done.public, decisions)
        never = {d["event_id"]: [d["action"], d["score"]] for d in before.decisions}
        rows = [row for one in found.banks.values() for row in one.rows]
        looks = [look for row in rows for look in row.looks]
        return {
            "seed": seed,
            "mistake": True,
            "bank": bank(wrong.account_id),
            "cases": [
                {"customer": row.customer, "genuine": row.customer in found.genuine, "advice": row.advice}
                for row in rows
            ],
            "decisions": len(looks),
            "unsaid": sum(look.without is None for look in looks),
            "other_than_without_the_mistake": [
                {"event_id": look.event_id, "then": _pair(look.then), "without": _pair(look.without),
                 "never": never[look.event_id]}
                for look in looks
                if look.without is not None and _pair(look.without) != never[look.event_id]
            ],
            "indirect_cases": sum(len(one.indirect) for one in found.banks.values()),
        }  # fmt: skip

    return asyncio.run(go())


def _pair(outcome: Outcome | None) -> list[Any] | None:
    return None if outcome is None else [outcome.action, outcome.score]


def changed(row: Mapping[str, Any]) -> bool:
    """Whether at least one case of a counted world has another action without the pattern."""
    return any(case["advice"] not in (KEEP, NOTHING, LOOK) for case in row.get("cases", ()))


def total(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    cases = [case for row in rows for case in row.get("cases", ())]
    return {
        "worlds": len(rows),
        "with_a_mistake": sum(row["mistake"] for row in rows),
        "with_a_case_touched": sum(bool(row.get("cases")) for row in rows),
        "with_an_action_changed": sum(map(changed, rows)),
        "cases": len(cases),
        "cases_changed": sum(changed({"cases": [case]}) for case in cases),
        "genuine_cases_changed": sum(case["genuine"] and changed({"cases": [case]}) for case in cases),
        "decisions": sum(row.get("decisions", 0) for row in rows),
        "decisions_other_than_without_the_mistake": sum(
            len(row.get("other_than_without_the_mistake", ())) for row in rows
        ),
    }


def study(seeds: Sequence[int] = SEEDS, processes: int = 1) -> dict[str, Any]:
    """Every development world of both kinds, and the totals."""
    worlds = [(kind, seed) for kind in S.KINDS for seed in seeds]
    if processes == 1:
        rows = [count(world) for world in worlds]
    else:
        with ProcessPoolExecutor(processes, get_context("spawn")) as pool:
            rows = list(pool.map(count, worlds))
    split = {kind: rows[n * len(seeds) : (n + 1) * len(seeds)] for n, kind in enumerate(S.KINDS)}
    return {"kinds": {kind: {"total": total(mine), "worlds": mine} for kind, mine in split.items()}}
