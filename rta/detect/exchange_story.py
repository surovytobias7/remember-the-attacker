"""One world of the exchange as a story of five points (``rta exchange`` and the demo; docs/exchange.md).

Everything in it is read from the detectors' own traces, except what only the evaluator knows: which attack an
event belongs to, when the harm was done, and that a customer is genuine. The other rows of the count say what
would have happened otherwise.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from rta.detect.exchange import WITHDRAWN
from rta.detect.exchange_count import ALONE, EXCHANGE, WRONG, replay
from rta.detect.exchange_process import Together, together
from rta.detect.exchange_record import Stored, stored
from rta.detect.exchange_world import RUNS, A, B, Wrong, bank, genuine, in_order, wrong_confirmation
from rta.detect.features import epoch
from rta.detect.noreuse import CUTOFF, World
from rta.detect.pipeline import RunResult
from rta.detect.recall_report import evidence_at
from rta.detect.second import read
from rta.memory import MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS

# The example of the count (docs/results/exchange.json; a test compares).
KIND, SEED, CAMPAIGN = "no_reuse", 101, "W2-03"
BANKS = {A: "Bank A", B: "Bank B"}

Decisions = list[dict[str, Any]]


@dataclass(frozen=True)
class Caught:
    """An attack that a detector held or blocked before the harm (evaluator's view)."""

    campaign: Mapping[str, Any]
    bank: str
    decision: Mapping[str, Any]  # at the first flag
    lineage: tuple[Mapping[str, Any], ...]  # the patterns that counted there, from the trace
    minutes_before_the_harm: int


@dataclass(frozen=True)
class Refused:
    """What one detector did with the withdrawn pattern after the withdrawal."""

    updates: int  # how many of its case updates got the pattern or a copy back from Meko
    copies: int  # how many of them brought the planted copy back
    counted: int  # how many case updates counted it all the same
    revisions: tuple[Mapping[str, Any], ...]  # the open cases that lost it


@dataclass(frozen=True)
class Changed:
    """A genuine customer's event that the wrong pattern, had it stayed, would have scored higher."""

    account_id: str
    event_id: str
    ts: str
    with_it: Mapping[str, Any]
    without_it: Mapping[str, Any]


@dataclass(frozen=True)
class Story:
    stopped: Caught  # the attack that the learner stops with the teacher's derived pattern
    alone: Mapping[str, Any]  # the decision on the same event with a Meko of its own
    lesson: Mapping[str, Any]  # that pattern, as the trace explains it
    earlier: Caught  # the teacher's attack from which it was learned
    confirmations: dict[str, list[Mapping[str, Any]]]  # each bank's own patterns, explained
    wrong: Wrong
    withdrawn: Mapping[str, Any]  # the wrong pattern, explained by its own detector
    refused: dict[str, Refused]
    changed: tuple[Changed, ...]
    decisions: Decisions

    @property
    def learner(self) -> str:
        return self.stopped.bank

    @property
    def teacher(self) -> str:
        return self.earlier.bank


def caught(world: World, results: Mapping[str, RunResult], campaign: Mapping[str, Any]) -> Caught | None:
    name = bank(campaign["victim_account_id"])
    result = results[name]
    of = {d["event_id"]: d for d in result.decisions}
    at = {e["event_id"]: epoch(e["ts"]) for e in world.events}
    ids, harm = campaign["event_ids"], campaign["completion"]["event_id"]
    first = next((i for i in ids[: ids.index(harm)] if of[i]["score"] >= CUTOFF), None)
    if first is None:
        return None
    trace = evidence_at(result.traces, result.decisions)[first]
    return Caught(campaign, name, of[first], tuple(trace["lineage"]), (at[harm] - at[first]) // 60)


def tell(
    world: World,
    results: Mapping[str, RunResult],
    planted: str | None,
    wrong: Wrong,
    alone: Decisions,
    never_withdrawn: Decisions,
) -> Story:
    """The story of :data:`CAMPAIGN`. ``results`` are the exchange's, with the wrong confirmation withdrawn;
    ``alone`` and ``never_withdrawn`` are the decisions of these two rows of the count."""
    campaigns = {c["campaign_id"]: c for c in world.truth.campaigns}
    stopped = caught(world, results, campaigns[CAMPAIGN])
    if stopped is None:
        raise RuntimeError("the example is not caught")  # pragma: no cover
    learner = stopped.bank
    lesson = next(
        p for p in stopped.lineage
        if p["signed_by"] != learner and any(q["signed_by"] == learner for q in p["derived_from"])
    )  # fmt: skip
    teacher = lesson["signed_by"]
    item = next(
        f for f in results[teacher].stats["feed"] if f["feed_id"] == lesson["confirmed_by"]["feed_id"]
    )
    source = next(c for c in campaigns.values() if set(item["event_ids"]) == set(c["event_ids"]))
    earlier = caught(world, results, source)
    if earlier is None:
        raise RuntimeError("the lesson's attack was not caught")  # pragma: no cover
    decisions = in_order(world, results.values())
    known = {name: result.stats["patterns"] for name, result in results.items()}
    return Story(
        stopped=stopped,
        alone=next(d for d in alone if d["event_id"] == stopped.decision["event_id"]),
        lesson=lesson,
        earlier=earlier,
        confirmations=known,
        wrong=wrong,
        withdrawn=next(p for p in known[bank(wrong.account_id)] if "withdrawn" in p),
        refused={name: refused(result, wrong, planted) for name, result in results.items()},
        changed=changed(world, never_withdrawn, decisions, wrong),
        decisions=decisions,
    )


def refused(result: RunResult, wrong: Wrong, planted: str | None) -> Refused:
    found = [
        [m for m in line["memories_used"] if m.get("rejected") == WITHDRAWN]
        for line in result.traces
        if epoch(line["ts"]) > wrong.withdrawn_at
    ]
    return Refused(
        updates=sum(bool(rejected) for rejected in found),
        copies=sum(any(m["memory_id"] == planted for m in rejected) for rejected in found),
        counted=sum(
            any("withdrawn" in p for p in line["lineage"])
            for line in result.traces
            if epoch(line["ts"]) > wrong.withdrawn_at
        ),
        revisions=tuple(result.stats["exchange"]["revisions"]),
    )


def changed(
    world: World, never_withdrawn: Decisions, decisions: Decisions, wrong: Wrong
) -> tuple[Changed, ...]:
    """The genuine customers' events after the withdrawal that the wrong pattern would have scored higher."""
    kept = genuine(world)
    return tuple(
        Changed(event["account_id"], event["event_id"], event["ts"], p, q)
        for event, p, q in zip(world.events, never_withdrawn, decisions, strict=True)
        if event["account_id"] in kept and epoch(event["ts"]) > wrong.withdrawn_at and p["score"] > q["score"]
    )


async def _rows(world: World) -> tuple[Wrong, Decisions, Decisions]:
    """What the story needs beside the two processes: the wrong confirmation, the detectors alone, and the
    exchange if the wrong confirmation had stood."""
    first = await replay(world, EXCHANGE)
    wrong = wrong_confirmation(world, first.sides)
    if wrong is None:
        raise RuntimeError("the example's world has no wrong confirmation")  # pragma: no cover
    alone, kept = await replay(world, ALONE), await replay(world, WRONG, wrong)
    return wrong, alone.decisions, kept.decisions


def run() -> tuple[Story, dict[str, int]]:
    """The example, with each bank's detector in a process of its own, and the processes' ids."""
    story, done = asyncio.run(_run(whole=False))
    return story, done.processes


def run_whole() -> tuple[Story, dict[str, int], Stored | None]:
    """The same with complete decision turns, and the decision of point 3 as it was read back from Meko, or
    None if Meko holds no complete turn of it."""

    async def go() -> tuple[Story, dict[str, int], Stored | None]:
        story, done = await _run(whole=True)
        reader = MemoryGateway(done.store, FAKE_DATAPACKS, agent_id="rta-reader", run_id="reader")
        found = await stored(reader, RUNS[story.learner], story.stopped.decision["event_id"])
        return story, done.processes, found

    return asyncio.run(go())


async def _run(*, whole: bool) -> tuple[Story, Together]:
    world = read(KIND, SEED)
    wrong, alone, kept = await _rows(world)
    done = await together(world, wrong, whole=whole)
    return tell(world, done.results, done.planted, wrong, alone, kept), done


# ----- the words ----------------------------------------------------------------------------------

DONE = {"block": "blocked", "hold": "held", "step_up": "asked for one more proof", "allow": "allowed"}
ASKED = {
    "block": "blocked", "hold": "held", "step_up": "asked for one more proof", "allow": "left alone",
}  # fmt: skip


def when(ts: str) -> str:
    """``2026-11-16T17:39:18Z`` as ``16 Nov 17:39``."""
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    return f"{int(ts[8:10])} {months[int(ts[5:7]) - 1]} {ts[11:16]}"


def called(pattern: Mapping[str, Any]) -> str:
    """A pattern in a few words: its signer and number."""
    signer = BANKS.get(pattern["signed_by"], "an unknown signer")
    return f"{signer}'s {pattern['pattern_id'].rsplit('/', 1)[-1]}"


def parents(pattern: Mapping[str, Any]) -> str:
    named = [
        called(p) + (f" ({p['status'].replace('_', ' ')})" if p["status"] != "valid" else "")
        for p in pattern["derived_from"]
    ]
    return " and ".join(named) or "nothing earlier"


def point_2(story: Story) -> str:
    """The lesson's attack. Whether the learner's patterns were needed to stop it is said as it was."""
    learner, teacher, earlier = BANKS[story.learner], BANKS[story.teacher], story.earlier
    mistake = called(story.withdrawn)
    done = f"{teacher}'s detector {DONE[earlier.decision['action']]} an attack"
    if helped := [called(p) for p in earlier.lineage if p["signed_by"] == story.learner]:
        done += f" with {' and '.join(helped)}."
    else:
        done += f". Patterns of {learner} counted in the same case, after that first alarm."
    return (
        f"2. {when(earlier.decision['ts'])}: {done} Its analyst confirmed the attack, so {teacher} signed a"
        f" pattern of its own, derived from {parents(story.lesson)}."
        + (
            f" {mistake} is the mistake of point 4."
            if mistake in map(called, story.lesson["derived_from"])
            else ""
        )
    )


def lines(story: Story) -> list[str]:
    """The five points in plain words."""
    learner, stopped, back = BANKS[story.learner], story.stopped, story.withdrawn["withdrawn"]
    owner, lesson = BANKS[bank(story.wrong.account_id)], story.lesson
    signed = sum(len(patterns) for patterns in story.confirmations.values())
    told = [
        f"1. The two banks' analysts confirmed {signed - 1} attacks on their own customers, and one genuine"
        f" customer by mistake. Meko holds {signed} signed patterns: what happened, never to whom.",
        point_2(story),
        f"3. {when(stopped.decision['ts'])}: {learner}'s detector {DONE[stopped.decision['action']]} another"
        f" attack with {called(lesson)}, {stopped.minutes_before_the_harm} minutes before the harm. Score"
        f" {stopped.decision['score']}. Alone it scores {story.alone['score']} there and stops nothing before"
        f" the harm: it needs {CUTOFF}.",
        f"4. {when(back['at'])}: {owner}'s analyst withdrew the mistake. Then somebody planted a kept copy of"
        " its pattern again.",
    ]
    for name, found in story.refused.items():
        told.append(
            f"   {BANKS[name]}'s detector: {found.updates} later case updates got the withdrawn pattern or"
            f" the copy back from Meko. It counted {found.counted} times."
        )
        for revision in found.revisions:
            told.append(
                f"   An open case of {BANKS[name]} lost the pattern at its next event: score"
                f" {revision['score_before']}, then {revision['score']}."
            )
    if story.changed:
        most = max(story.changed, key=lambda c: c.with_it["score"] - c.without_it["score"])
        told.append(
            f"   Had the mistake stood, {len(story.changed)} later events of genuine customers would score"
            f" higher. The largest difference, {when(most.ts)}: {most.without_it['score']}, not"
            f" {most.with_it['score']}, so the customer is {ASKED[most.without_it['action']]} and not"
            f" {ASKED[most.with_it['action']]}."
        )
    told.append(
        f"5. What the trace of the attack in point 3 says: {called(lesson)}, signed by {lesson['signed_by']}"
        f" for {lesson['confirmed_by']['feed_id']} of {when(lesson['confirmed_at'])}, derived from"
        f" {parents(lesson)}. {called(story.withdrawn)}: withdrawn by {back['by']}, {when(back['at'])},"
        f" reason {back['reason']}."
    )
    return told


def kept_lines(kept: Stored | None) -> list[str]:
    """The decision of point 3 as Meko holds it: the turn's own text, and whether its case file is the one
    that the turn names."""
    if kept is None:
        return ["Meko holds no complete turn of the decision of point 3."]
    named = kept.decision["case_file"]["sha256"] if kept.decision["case_file"] else None
    if named is None or kept.case_file is None:
        file = "Its case file is missing in Meko."
    elif sha256(kept.case_file).hexdigest() == named:
        file = f"Its case file, also read back from Meko, has the sha256 that the turn names: {named}."
    else:
        file = "Its case file DOES NOT HAVE the sha256 that the turn names."
    body = [f"   | {line}".rstrip() for line in kept.text.splitlines()]
    head = "The decision of point 3, read back from Meko. A turn is not signed; the patterns are."
    return [head, *body, file]
