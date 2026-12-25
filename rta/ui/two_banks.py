"""Two banks teach each other: the exchange (docs/exchange.md) as a story that the viewer clicks through.

Pure Python, like ``rta.ui.data``: no Streamlit or Plotly import. ``rta.ui.two_banks_app`` lays it out.

**Real replays with the study's code.** The world and the attack are those of ``rta exchange``
(``rta.detect.exchange_story``), chosen by the rule on the page. The viewer is the analyst of both banks, in
the order of the world's own clock: withdraw a wrong confirmation, then confirm an attack. Both choices are
compared with a replay in which they were not made: the wrong confirmation never withdrawn, and the attack
never confirmed. All of it is rules agents on FakeMeko, in memory only, up to wave 3. Here both detectors run
in one process; ``rta exchange`` gives each its own, and a test compares the two line by line.

**Whom the mistake touched** is the review list of ``rta exchange --review`` (``rta.detect.exchange_review``):
each bank reads its own complete decision turns, which the replay with the withdrawal keeps on FakeMeko.

**The person's decision** about one case of that list is ``rta exchange --review --decide``
(``rta.detect.exchange_decision``): signed with the bank's key at the viewer's press, kept in a copy of the
replay's FakeMeko and read back from there.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import Any

from rta.detect import exchange_decision as D
from rta.detect import exchange_story as S
from rta.detect.exchange_count import ALONE, EXCHANGE, WITHDRAWN, WRONG, Run, replay
from rta.detect.exchange_decision_run import ADVICE as ADVISED
from rta.detect.exchange_decision_run import KEEP as KEPT
from rta.detect.exchange_decision_run import RELEASE, Finished, chosen, finish
from rta.detect.exchange_review import ADVICE, CONFIRMED, KEEP, LOOK, Review, Row
from rta.detect.exchange_review_run import CHANGES, Reviewed, beside, said
from rta.detect.exchange_review_run import of as review_of
from rta.detect.exchange_story import BANKS, called, parents, when
from rta.detect.exchange_world import wrong_confirmation
from rta.detect.noreuse import CUTOFF
from rta.detect.second import read
from rta.ui.verdict import RESULTS

TAB = "Two banks"
START, WITHDRAW, CONFIRM, AGAIN = (
    "Let both detectors run", "Withdraw the mistake", "Confirm Bank A's attack", "Back to the start",
)  # fmt: skip
STATUS = (  # the line under the page's title
    f"**One chosen example, not a result**: two synthetic banks (development world {S.SEED}, no reused device"
    " or payee), rule-based agents, and FakeMeko, a stand-in for Meko. Wave 3 of the attacks is not shown."
)
WORLD = f"This tab always shows development world {S.SEED}."  # in the sidebar, in place of its picker
VIEW = (
    "Who is a genuine customer and when the harm is done is the evaluator's view: the detectors never see it."
)


@dataclass(frozen=True)
class Told:
    story: S.Story
    silent: Mapping[str, Any]  # the stopped attack's event if bank A's attack is not confirmed
    silent_result: str  # what then became of the attack
    feed: Mapping[str, Mapping[str, set[str]]]  # bank -> confirmation -> its events
    reviewed: Reviewed  # both banks' lists after the withdrawal
    done: Run = field(repr=False)  # with the withdrawal; its banks' keys sign what a person decides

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
    done = await replay(world, WITHDRAWN, wrong, whole=True)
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
        await review_of(world, done.store, done.public, results),
        done,
    )


@cache
def decided(choice: str) -> Finished:
    """What the viewer decides about the case of the story, signed, kept and read back."""
    told = tell()
    return asyncio.run(finish(told.done, *chosen(told.reviewed), choice))


# ----- the picture --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Box:
    """A signed pattern in the picture, or a case that nobody has confirmed yet."""

    name: str
    bank: str
    lines: tuple[str, ...]
    state: str  # "valid", "mistake" (it still counts), "withdrawn" or "open"
    parents: tuple[str, ...]


MARKS = {"valid": "signed", "mistake": "signed", "withdrawn": "withdrawn", "open": "not confirmed yet"}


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
            lines = ("a genuine customer,", f"by mistake, {day}")
            state = "mistake" if step == 2 else "withdrawn"
        elif name == lesson and step < 4:
            lines, state = (f"blocked {_day(story.earlier.decision['ts'])}",), "open"
        elif name not in {called(p) for p in story.lesson["derived_from"]} | {lesson}:
            if step < 4:
                continue
            lines = ("the attack stopped", f"on {_day(story.stopped.decision['ts'])}")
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
        "**Two banks teach each other. They share only signed lessons.** Each has its own fraud"
        " detector, its own analyst and its own signing key. You are the analyst of both."
    )


_OWN = "its signals, decisions and case files, and what its analyst decided"
KEEPS = (  # what lies where in Meko, for the first screen; tests/test_exchange_packs.py shows it on a replay
    ("Bank A keeps for itself", _OWN),
    ("Both share", "only signed patterns of confirmed attacks, and signed withdrawals"),
    ("Bank B keeps for itself", _OWN),
)
PARTS = "Three separate datapacks in Meko. No program of one bank opens the other bank's own."

HOW = (
    "**An analyst confirms an attack.** The bank's detector signs its steps and writes them to the shared"
    " part. The other bank can use them.",
    "**The shared part holds how an attack went,** step by step. It never holds whose account it was.",
    "**An analyst can be wrong.** Then the bank withdraws its pattern, and nobody uses it any more.",
)


def ran(told: Told) -> str:
    anyway = len(harmed(told) & {row.customer for row in _listed(told) if row.advice == KEEP})
    later = f", and {_number(anyway)} of these blocks would have come later anyway" if anyway else ""
    return (
        f"**{BANKS[told.story.learner]}'s analyst confirmed a genuine customer as an attack.** Both detectors"
        f" trust the wrong pattern. It has turned the holds of {_number(len(harmed(told)))} genuine customers"
        f" into blocks (evaluator's view){later}. Withdraw it."
    )


def taken_back(told: Told) -> str:
    bank, row = chosen(told.reviewed)
    touched = {one.customer for one in _listed(told)}
    return (
        f"**{BANKS[told.story.withdrawn['signed_by']]} has withdrawn the pattern.** Both detectors now reject"
        f" it, but no earlier decision is undone. Of the {_number(len(touched))} customers whom the mistake"
        f" touched, one is left to {BANKS[bank]}'s analyst, that is, to you: without it, {row.customer} would"
        " have been held, not blocked. Decide."
    )


def choices(told: Told) -> dict[str, str]:
    """What the viewer can press, by what it means."""
    _, row = chosen(told.reviewed)
    return {
        RELEASE: f"Release {row.customer}",
        ADVISED: f"As advised: {row.advice}",
        KEPT: "Keep the block",
    }


def finished(told: Told, one: Finished) -> str:
    what = {
        D.RELEASE: f"release {one.customer}",
        D.HOLD: f"lower the block of {one.customer} to a hold",
        D.KEEP: f"keep the block of {one.customer}",
    }  # fmt: skip
    return (
        f"**{BANKS[one.bank]}'s analyst has decided to {what[one.decided.decision]}.** The bank signed"
        f" the decision and keeps it in its own part of Meko. Next: {BANKS[told.story.teacher]}'s detector"
        " has blocked a real attack (evaluator's view). Confirm it."
    )


LIFE = "The whole life of this case"
LISTED = "The list: whom the mistake touched, and what the rule advises"


def life_note(one: Finished) -> str:
    return (
        "**A person decided, not the rule.** The bank's key signs, not the person's, and the signature was"
        " checked when the decision was read back. No score and no later decision of a detector changes, and"
        f" no bank system carries it out here. We chose {one.customer} because the customer is genuine. That"
        " is the evaluator's view: a real analyst does not have it, and could also release an attacker."
    )


def stopped(told: Told) -> str:
    story, attack = told.story, told.story.stopped
    return (
        f"**{BANKS[story.learner]}'s detector stopped an attack with {BANKS[story.teacher]}'s pattern,**"
        f" {attack.minutes_before_the_harm} minutes before the harm. Its analyst confirmed that one too, so"
        f" each bank has now built on the other's patterns. {BANKS[story.teacher]} would have blocked its own"
        " attack alone."
    )


# ----- whom the mistake touched -------------------------------------------------------------------


def _number(n: int) -> str:
    return ("no", "one", "two", "three", "four", "five")[n] if n < 6 else str(n)


def _whole(text: str) -> str:
    """Kept on one line in a narrow cell."""
    return text.replace(" ", "\u00a0")


def _listed(told: Told) -> list[Row]:
    return [row for one in told.reviewed.banks.values() for row in one.rows]


def harmed(told: Told) -> set[str]:
    """The genuine customers with a decision that the wrong pattern turned from a hold into a block."""
    return {
        row.customer for row in _listed(told) for look in row.looks
        if row.customer in told.reviewed.genuine and look.then and look.without
        and (look.then.action, look.without.action) == ("block", "hold")
    }  # fmt: skip


TOUCHED = "Whom did the mistake touch, and what now?"


def review_rows(told: Told) -> list[dict[str, str]]:
    """Both banks' lists in one table, what has to be done first."""
    rows = []
    for name, one in told.reviewed.banks.items():
        for row in one.rows:
            then, without = said(row.shown)
            more = beside(row)
            if row.other is not None and row.advice not in (LOOK, CONFIRMED):
                more.insert(0, f"without it: {said(row.other)[1]} on {_whole(when(row.other.ts))}")
            rows.append(
                (ADVICE.index(row.advice), row.shown.ts, {
                    "Bank": _whole(BANKS[name]), "Customer": row.customer, "When": _whole(when(row.shown.ts)),
                    "The detector did": then, "Without the mistake": without,
                    "What to do": (f"**{row.advice}**" if row.advice in CHANGES else row.advice)
                    + (f" ({'; '.join(more)})" if more else ""),
                    "Evaluator's view": "genuine" if row.customer in told.reviewed.genuine else "attacked",
                })
            )  # fmt: skip
    return [row for *_, row in sorted(rows, key=lambda x: x[:2])]


def review_note() -> str:
    return (
        "**A fixed rule gives the advice, and it releases nobody: a person does.** What a bank's own analyst"
        " has confirmed as an attack stays. Each bank reads its own decisions in its own part of Meko. The"
        " score without the mistake is computed again from them. No detector signs them, so it is no proof."
    )


INDIRECT = "Five more customers: a pattern counted that was derived from the mistake"


def indirect(told: Told) -> list[str]:
    def who(one: Review, advice: str) -> str:
        return ", ".join(dict.fromkeys(row.customer for row in one.indirect if row.advice == advice))

    lines = [
        f"**{BANKS[name]}:** for a look: {who(one, LOOK) or 'nobody'}"
        + (f". Its analyst has already confirmed: {known}" if (known := who(one, CONFIRMED)) else "")
        for name, one in told.reviewed.banks.items() if one.indirect
    ]  # fmt: skip
    return [*lines, "Such a pattern stands on its own confirmation, so it still counts."]


# ----- the two results ----------------------------------------------------------------------------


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
    whose = "the customer confirmed by mistake" if own else "another genuine customer"
    return (
        Side("If the mistake stood", _scored(most.with_it),
             f"{when(most.ts)}: {whose} {MEANS[most.with_it['action']]}"),
        Side("Withdrawn", _scored(most.without_it),
             f"the same moment: the customer {MEANS[most.without_it['action']]}"),
    )  # fmt: skip


def attack_sides(told: Told) -> tuple[Side, Side]:
    attack, teacher = told.story.stopped, BANKS[told.story.teacher]
    # Both scores are of the same event: the one at which the taught detector acts.
    then = f"{attack.minutes_before_the_harm} minutes before the harm: score"
    return (
        Side("Without your confirmation", told.silent_result,
             f"{then} {told.silent['score']}, and a block needs {CUTOFF}"),
        Side("With it", f"{RESULTS[attack.decision['action']]} in time",
             f"{then} {attack.decision['score']}, with {teacher}'s pattern"),
    )  # fmt: skip


MEANS = {
    "allow": "is let through",
    "step_up": "must prove who they are",
    "hold": "must wait for the analyst",
    "block": "is blocked",
}


def _scored(decision: Mapping[str, Any]) -> str:
    return f"{RESULTS[decision['action']]}, score {decision['score']}"


REFUSALS = "What each detector did with the withdrawn pattern"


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
CHAIN = "The chain behind that block, from the trace: who signed what, and when"
TRACE = "A withdrawn parent does not undo the bank's own confirmation."


def picture_note(told: Told, step: int) -> str:
    text = "An arrow means: this pattern counted in that case."
    if step < 4:
        text += " The dotted box is not in Meko yet: only a confirmed attack becomes a pattern."
    if step == 4:
        text += f" {later(told)} later patterns build on {called(told.story.lesson)} too; they are not drawn."
    return f"{text} {VIEW}"


CHOSEN = "How this example was chosen, and what speaks against it"
CHOSEN_NOTE = (
    "The count and what is not covered: docs/exchange.md; the rule: docs/exchange-record.md. The same "
    "story in two processes: `uv run rta exchange`."
)
LIMITS = (
    "**The rule:** the first attack that a detector catches with a pattern of the other bank, itself derived"
    " from one of its own, and that it does not catch when the other bank teaches it nothing. The rule was"
    " written before the count. Only 4 of the 240 returning attacks fit, and the detector misses all 4"
    " alone.",
    "**The example rests partly on the mistake:** the withdrawn pattern is one of the two parents of the"
    " pattern that stops the attack.",
    f"**{BANKS['bank-a']} would have blocked the attack of 9 November alone.** The other bank's patterns"
    " counted only after its first alarm. In none of these 4 did they help to stop the earlier attack.",
    "**On all 20 worlds** the exchange catches 58 of 120 returning attacks where attackers reuse nothing,"
    " and each detector alone 46. In the normal worlds it is 100 and 96.",
    "**It is mostly one attack.** Of the 16 attacks that only the exchange catches, 13 are the help-desk"
    " reset, and so is this one.",
    "**It flags more genuine customers:** 54 against 51, and 55 against 51, of 2,680.",
    "**It need not be Meko.** With a plain list that both banks can read it is 59 and 100.",
)
