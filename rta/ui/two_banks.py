"""Two banks teach each other: the exchange (docs/exchange.md) as a story that the viewer clicks through.

Pure Python, like ``rta.ui.data``: no Streamlit or Plotly import. ``rta.ui.two_banks_app`` lays it out.

**Real replays with the study's code.** The world and the attack are those of ``rta exchange``
(``rta.detect.exchange_story``), chosen by the rule on the page. The viewer is the analyst of both banks, in
the order of the world's own clock: withdraw a wrong confirmation, then confirm an attack. Both choices are
compared with a replay in which they were not made: the wrong confirmation never withdrawn, and the attack
never confirmed. All of it is rules agents on FakeMeko, in memory only, up to wave 3. Here both detectors run
in one process; ``rta exchange`` gives each its own, and a test compares the two line by line.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from rta.detect import exchange_story as S
from rta.detect.exchange_count import ALONE, EXCHANGE, WITHDRAWN, WRONG, replay
from rta.detect.exchange_story import BANKS, called, parents, when
from rta.detect.exchange_world import wrong_confirmation
from rta.detect.noreuse import CUTOFF
from rta.detect.second import read

TAB = "Two banks"
START, WITHDRAW, CONFIRM, AGAIN = (
    "Let both detectors run", "Withdraw the mistake", "Confirm Bank A's attack", "Back to the start",
)  # fmt: skip
RESULTS = {"allow": "Allowed", "step_up": "Step-up", "hold": "Held", "block": "Blocked"}
EXAMPLE = (
    f"**One chosen example, not a result:** always development world {S.SEED}, whatever the sidebar says."
    " Rules agents, FakeMeko."
)
VIEW = (
    "Attackers reuse no device or payee in this world. Who is a genuine customer and when the harm is done is"
    " the evaluator's view."
)


@dataclass(frozen=True)
class Told:
    story: S.Story
    silent: Mapping[str, Any]  # the stopped attack's event if bank A's attack is not confirmed
    silent_result: str  # what then became of the attack
    feed: Mapping[str, Mapping[str, set[str]]]  # bank -> confirmation -> its events

    @property
    def pictured(self) -> dict[str, Mapping[str, Any]]:
        """The patterns in the picture, by :func:`called`: the lesson, its parents, and the pattern that the
        learner signed for the attack that it stopped."""
        own = {called(p): p for patterns in self.story.confirmations.values() for p in patterns}
        names = [*(called(p) for p in self.story.lesson["derived_from"]), called(self.story.lesson)]
        after = next(
            name for name, p in own.items()
            if p["signed_by"] == self.story.learner and p["confirmed_by"]["feed_id"] == self.last
        )  # fmt: skip
        return {name: own[name] for name in (*names, after)}

    @property
    def last(self) -> str:
        """The number of the confirmation of the attack that the learner stopped."""
        ids = set(self.story.stopped.campaign["event_ids"])
        return next(f for f, events in self.feed[self.story.learner].items() if events == ids)


@cache
def tell() -> Told:
    """The replays, about two seconds; kept for the life of the process, as nothing in them can change."""
    return asyncio.run(_tell())


async def _tell() -> Told:
    world = read(S.KIND, S.SEED)
    wrong = wrong_confirmation(world, (await replay(world, EXCHANGE)).sides)
    if wrong is None:
        raise RuntimeError("the example's world has no wrong confirmation")  # pragma: no cover
    done = await replay(world, WITHDRAWN, wrong)
    results = {name: side.result() for name, side in done.sides.items()}
    alone, stood = await replay(world, ALONE), await replay(world, WRONG, wrong)
    story = S.tell(world, results, done.planted, wrong, alone.decisions, stood.decisions)
    unsaid = (story.teacher, story.lesson["confirmed_by"]["feed_id"])
    silent = {d["event_id"]: d for d in (await replay(world, WITHDRAWN, wrong, unsaid)).decisions}
    ids, harm = story.stopped.campaign["event_ids"], story.stopped.campaign["completion"]["event_id"]
    flagged = next((i for i in ids if silent[i]["score"] >= CUTOFF), None)
    if flagged is None:
        result = "Never flagged"
    else:
        result = f"{RESULTS[silent[flagged]['action']]} " + (
            "in time" if ids.index(flagged) < ids.index(harm) else "only at the harm"
        )
    return Told(
        story,
        silent[story.stopped.decision["event_id"]],
        result,
        {name: {f["feed_id"]: set(f["event_ids"]) for f in r.stats["feed"]} for name, r in results.items()},
    )


# ----- the picture --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Box:
    """A signed pattern in the picture, or a case that nobody has confirmed yet."""

    name: str
    bank: str
    lines: tuple[str, ...]
    state: str  # "valid", "withdrawn" or "open"
    parents: tuple[str, ...]


def _day(ts: str) -> str:
    return when(ts)[:-6]


def boxes(told: Told, step: int) -> list[Box]:
    """The lineage as it stands at ``step`` (2: the mistake stands, 3: withdrawn, 4: everything)."""
    story, found = told.story, []
    lesson, mistake = called(story.lesson), called(story.withdrawn)
    for name, pattern in told.pictured.items():
        signed, day = pattern["signed_by"], _day(pattern["confirmed_at"])
        lines, state = (f"confirmed {day}",), "valid"
        if name == mistake:
            lines, state = ("a genuine customer,", f"confirmed {day} by mistake"), "valid"
            if step > 2:
                state = "withdrawn"
        elif name == lesson and step < 4:
            lines, state = (f"blocked {_day(story.earlier.decision['ts'])}",), "open"
        elif name not in {called(p) for p in story.lesson["derived_from"]} | {lesson}:
            if step < 4:
                continue
            lines = (f"for the attack stopped {_day(story.stopped.decision['ts'])}",)
        title = f"{BANKS[signed]}'s attack" if state == "open" else name
        above = tuple(called(p) for p in pattern["derived_from"] if called(p) in told.pictured)
        found.append(Box(title, signed, lines, state, above))
    return found


def later(told: Told) -> int:
    """How many more patterns build on the lesson, beside those in the picture."""
    lesson = called(told.story.lesson)
    return sum(
        lesson in {called(q) for q in p["derived_from"]} and called(p) not in told.pictured
        for patterns in told.story.confirmations.values() for p in patterns
    )  # fmt: skip


# ----- the words ----------------------------------------------------------------------------------


def opening() -> str:
    return (
        "**Two banks teach each other. They share only Meko.** Each detector signs what its own analyst"
        " confirms, and uses what the other has signed. You are the analyst of both."
    )


HOW = (
    "**Each bank has a key of its own.** The trace says who confirmed what, and what it was derived from.",
    "**Meko holds how an attack went,** step by step. It never holds whose account it was.",
    "**An analyst can be wrong.** Then the bank that signed takes it back, and nobody uses it any more.",
)


def ran(told: Told) -> str:
    story = told.story
    learner, teacher = BANKS[story.learner], BANKS[story.teacher]
    return (
        f"**{learner}'s analyst made a mistake:** a genuine customer, confirmed as an attack. On"
        f" {_day(story.earlier.decision['ts'])} {teacher}'s detector blocked an attack. The wrong pattern"
        " counted in that case too, after the block. Take it back."
    )


def taken_back(told: Told) -> str:
    story = told.story
    return (
        f"**Withdrawn, and signed by {BANKS[story.withdrawn['signed_by']]}.** Both detectors reject the"
        " pattern from then on, also the copy that somebody plants again. Now look at the attack that"
        f" {BANKS[story.teacher]}'s detector blocked: it was real."
    )


def stopped(told: Told) -> str:
    story, attack = told.story, told.story.stopped
    return (
        f"**{BANKS[story.learner]}'s detector stopped an attack with what {BANKS[story.teacher]} had"
        f" learned,** {attack.minutes_before_the_harm} minutes before the harm. Its analyst confirmed it, so"
        " each bank has now built on the other's patterns."
    )


@dataclass(frozen=True)
class Side:
    """One of the two results that stand beside each other."""

    name: str
    result: str
    more: str


def mistake_sides(told: Told) -> tuple[Side, Side]:
    """The genuine customer's event on which the mistake would have made the largest difference. In the
    example it is a later event of the customer who was confirmed by mistake."""
    most = max(told.story.changed, key=lambda c: c.with_it["score"] - c.without_it["score"])
    own = most.account_id == told.story.wrong.account_id
    whose = f"{'the customer confirmed by mistake' if own else 'another genuine customer'}, {when(most.ts)}"
    return (
        Side("If the mistake stood", _scored(most.with_it), whose),
        Side("Withdrawn", _scored(most.without_it), "the same event"),
    )


def attack_sides(told: Told) -> tuple[Side, Side]:
    attack, teacher = told.story.stopped, BANKS[told.story.teacher]
    # Both scores are of the same event: the one at which the taught detector acts.
    then = f"{attack.minutes_before_the_harm} minutes before the harm: score"
    return (
        Side("Without your confirmation", told.silent_result, f"{then} {told.silent['score']}, not enough"),
        Side("With it", f"{RESULTS[attack.decision['action']]} in time",
             f"{then} {attack.decision['score']}, with {teacher}'s pattern"),
    )  # fmt: skip


def _scored(decision: Mapping[str, Any]) -> str:
    return f"{RESULTS[decision['action']]}, score {decision['score']}"


def refusals(told: Told) -> list[str]:
    """What both detectors did with the withdrawn pattern until the end of the replay."""
    lines = []
    for name, found in told.story.refused.items():
        lines.append(
            f"**{BANKS[name]}'s detector** met the pattern or its copy in {found.updates} case updates and"
            f" counted it {found.counted} times."
        )
        for revision in found.revisions:
            lines.append(
                f"An open case of {BANKS[name]} lost it at its next event: score {revision['score_before']},"
                f" then {revision['score']}."
            )
    lines.append(
        f"Had it stood, {len(told.story.changed)} later events of genuine customers would score higher."
    )
    return lines


def trace_rows(told: Told) -> list[dict[str, str]]:
    """What the trace says of the pattern that stopped the attack, and of its parents."""
    own = told.pictured
    story, rows = told.story, []
    for pattern in (story.lesson, *story.lesson["derived_from"]):
        full = own[called(pattern)]
        back = full.get("withdrawn")
        rows.append(
            {
                "Pattern": called(full),
                "Signed by": f"`{full['signed_by']}`",
                "Confirmed": when(full["confirmed_at"]),
                "Derived from": parents({**full, "derived_from": [
                    {**p, "status": "valid"} for p in full["derived_from"]
                ]}).replace("nothing earlier", "—"),
                "Withdrawn": (
                    f"{when(back['at'])} by `{back['by']}`: {REASONS[back['reason']]}" if back else "—"
                ),
            }
        )  # fmt: skip
    return rows


REASONS = {"genuine_customer": "genuine customer", "wrong_events": "wrong events"}
TRACE = (
    "**The chain behind that block, from the trace.** A withdrawn parent does not undo the bank's own"
    " confirmation."
)


def picture_note(told: Told, step: int) -> str:
    text = "An arrow leads from a pattern to a case in which it counted."
    if step < 4:
        text += " The dotted box is not in Meko yet: only a confirmed attack becomes a signed pattern."
    if step == 4:
        text += f" {later(told)} later patterns build on {called(told.story.lesson)} too; they are not drawn."
    return text


LIMITS = (
    "**The rule:** the first attack that a detector catches with a pattern of the other bank, itself derived"
    " from one of its own, and that it does not catch when the other bank teaches it nothing. The rule was"
    " written before the count. Only 5 of the 240 returning attacks fit, and 4 of them the detector misses"
    " alone.",
    "**The example rests partly on the mistake:** the withdrawn pattern is one of the two parents of the"
    " pattern that stops the attack.",
    f"**{BANKS['bank-a']} would have blocked the attack of 9 November alone.** The other bank's patterns"
    " counted only after its first alarm. In none of these 4 did they help to stop the earlier attack.",
    "**On all 20 worlds** the exchange catches 58 of 120 returning attacks where attackers reuse nothing,"
    " and each detector alone 46. In the normal worlds it is 99 and 96.",
    "**It is mostly one attack.** Of the 16 attacks that only the exchange catches, 13 are the help-desk"
    " reset, and so is this one.",
    "**It flags more genuine customers:** 53 against 51, and 54 against 51, of 2,680.",
    "**It need not be Meko.** With a plain list that both banks can read it is 59 and 100.",
)
