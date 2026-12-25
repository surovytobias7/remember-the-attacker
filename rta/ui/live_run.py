"""Why Meko?, recorded on live Meko: three decisions of the run of 24 December 2026, without Streamlit.

The numbers come from two committed files, docs/results/three-decisions.json (the run's own trace of these
decisions, the simulated events and the evaluator's labels) and docs/results/second-live.json (the run's
results). ``rta.eval.three_decisions.check`` refuses data under which a sentence of docs/three-decisions.md
would be untrue, and ``tests/test_ui_live_run.py`` compares every number on the screens with the files. The
limits without a number are those of docs/live-second-detector.md and docs/second-detector.md. What only the
evaluator knows is marked as the evaluator's view, as everywhere in the demo. Nothing here calls Meko or a
model. ``rta.ui.live_run_app`` lays it out.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from rta.detect.decision_record import from_trace
from rta.detect.decision_record import render as record_text
from rta.detect.walkthrough import PLAYBOOKS
from rta.eval import three_decisions as P
from rta.ui import data as D
from rta.ui.verdict import RESULTS

TRY, LIVE = "Try it yourself", "Recorded on live Meko"
SOURCES = (TRY, LIVE)
CATCH, FORGED, MISS = STEPS = ("catch", "forged", "miss")
NEXT = {
    CATCH: "Next: a forged pattern",
    FORGED: "Next: an attack it missed",
    MISS: "Back to the block",
}
ON_LIVE = "on live Meko"  # beside the detector's name
RECORD = "The whole record of this decision"
RECORD_NOTE = "The text that the detector stored on Meko, made again from the published trace of the run."
WHOLE_RUN = "The whole run, and what speaks against it"
WHOLE_RUN_NOTE = (
    "These three decisions in words: docs/three-decisions.md. The run: docs/live-second-detector.md."
)

# The events of ``P.STORY`` in words. ``P.check`` holds their kinds, the calls and the chat, and who called.
WORDS = {
    "ev-01530": "a call from an unknown number asks support to reset the second login factor",
    "ev-01539": "the same request by chat",
    "ev-01542": "a second factor is set up on a new device",
    "ev-01545": "a new payee is added",
    "ev-01546": "a transfer of {amount}",
    "ev-01407": "a call asks support to reset the second login factor",
    "ev-01409": "the password is reset on a new device",
    "ev-01411": "a second factor is set up",
    "ev-01483": "a new payee is added",
    "ev-01490": "a transfer of {amount}",
    "ev-01274": "a call from an unknown number asks support to change the phone number",
    "ev-01278": "the phone number is changed",
    "ev-01281": "the password is reset on a new device",
    "ev-01285": "the email address is changed (evaluator's view: a lockout, the harm)",
    "ev-01286": "a new payee is added",
    "ev-01287": "a transfer of {amount}",
}
WHY = {
    "follows_its_steps": "accepted: the case shows {steps} of its steps in {channels} channels",
    "too_few": "rejected: only {steps} steps in {channels} channels",
    "first_step_missing": "rejected: its first step is missing",
    "unsigned": "rejected: none of our detectors signed it",
}
# What to show of the portal's pictures in docs/images/, in rows of pixels from one torn edge to another:
# Meko's logo with the datapack, the decision, and what came back from the search for patterns.
PICTURES: Mapping[str, tuple[str, tuple[tuple[int, int], ...]]] = {
    CATCH: ("meko-portal-catch.png", ((0, 193), (330, 583), (949, 1577))),
    FORGED: ("meko-portal-forgery.png", ((0, 193), (330, 583), (963, 1642))),
}
PICTURED = (
    "Meko's own portal, opened after the run on the same day. Cropped at the torn edges, account details "
    "hidden; the orange outline is ours."
)


@dataclass(frozen=True)
class Moment:
    """One event of the customer, and what the detector made of it if that is what the screen is about."""

    at: str
    what: str
    decided: str  # "" if the trace of this event is not among the published ones
    main: bool  # the decision that the screen shows

    @property
    def line(self) -> str:
        return f"{self.at} · {self.what}" + (f" → {self.decided}" if self.decided else "")


@dataclass(frozen=True)
class Answer:
    """One pattern that Meko returned, in its order, and what our code made of it."""

    name: str
    memory_id: str
    score: float
    verdict: str
    accepted: bool


@dataclass(frozen=True)
class Decision:
    """One screen."""

    step: str
    detector: str
    says: str  # what happened, in a sentence or two
    result: str
    label: str  # what only the evaluator knows
    story: tuple[Moment, ...]
    evidence: str
    answers: tuple[Answer, ...]
    signals: str
    record: str  # the text that the detector stored on Meko, made again from the trace

    @property
    def view(self) -> str:
        """The line under the result."""
        return f"Evaluator's view: {self.label}"


@dataclass(frozen=True)
class Recording:
    status: str  # what the recording is and is not, under the page's title
    world: str  # for the sidebar, in place of the picker
    who: str
    decisions: Mapping[str, Decision]
    limits: tuple[str, ...]


def load(data: Path = P.DATA, run: Path = P.RUN) -> Recording:
    """The three decisions. Raises OSError, ValueError or KeyError if the files do not carry them."""
    return recording(*(json.loads(path.read_text("utf-8")) for path in (data, run)))


def recording(data: Mapping[str, Any], run: Mapping[str, Any]) -> Recording:
    P.check(data, run)
    line = {x["event_id"]: x for x in data["trace"]}
    ran = datetime.fromisoformat(run["started"])
    world = run["run_id"].split("-")[1]
    confirmed = run["returned"]["patterns_confirmed"]
    return Recording(
        status=(
            f"**Recorded on live Meko, {ran.day} {ran:%B %Y}. Not a result**: fixed rules, a "
            f"synthetic bank (development world {world}). The detectors ran in turn, in one process."
        ),
        world=(
            f"This recording is from world {world}, in a variant whose attackers reuse no device, payee or "
            "phone number."
        ),
        who=(
            f"**Detector 1** wrote the steps of {D.plural(confirmed, 'confirmed attack')} to Meko, signed, "
            "and stopped. **Detector 2** started with nothing learned. Then we planted a forged pattern, and "
            "**detector 3**, new again, met it."
        ),
        decisions={
            CATCH: _catch(data, run, line),
            FORGED: _forged(data, run, line),
            MISS: _miss(data, run, line),
        },
        limits=_limits(run),
    )


def after(step: str) -> str:
    """The screen to which a screen's button goes."""
    return STEPS[(STEPS.index(step) + 1) % len(STEPS)]


def returned_rows(shown: Decision) -> list[dict[str, str]]:
    """The patterns that Meko returned, as a table. Its cells are Markdown."""
    return [
        {
            "Meko returned": a.name,
            "Memory id": f"`{a.memory_id}`",
            "Search score": f"{a.score:.3f}",
            "What our code did": f"{'✓' if a.accepted else '✗'} {a.verdict}",
        }
        for a in shown.answers
    ]


# ----- the three screens ----------------------------------------------------------------------------


def _catch(data: Mapping[str, Any], run: Mapping[str, Any], line: Mapping[str, Any]) -> Decision:
    x = line[P.CATCH]
    caught = next(c for c in run["catches"] if c["event_id"] == P.CATCH)
    harm = P.STORY[CATCH][-1]
    return Decision(
        step=CATCH,
        detector="Detector 2",
        says=(
            "**Detector 2 blocked an attack by its steps, which it knew only from Meko:** detector 1 had "
            f"signed them. An offline replay without Meko scores this moment "
            f"{caught['scores']['without_meko']}, and a block needs {x['decision_record']['cutoff']}."
        ),
        result=_result(x),
        label=f"an attack, blocked {_minutes(data, P.CATCH, harm)} minutes before the first transfer",
        **_seen(data, line, CATCH, P.CATCH),
    )


def _forged(data: Mapping[str, Any], run: Mapping[str, Any], line: Mapping[str, Any]) -> Decision:
    x, planted = line[P.FORGED], run["planted"]
    return Decision(
        step=FORGED,
        detector="Detector 3",
        says=(
            "**Meko returned our forged pattern first, and detector 3 rejected it: nobody signed it.** With "
            f"our signature on it, the score would be {planted['score_if_signed']}: a block (offline replay)."
        ),
        result=_result(x),
        label="a genuine customer, asked for more proof and not blocked",
        **_seen(data, line, FORGED, P.FORGED),
    )


def _miss(data: Mapping[str, Any], run: Mapping[str, Any], line: Mapping[str, Any]) -> Decision:
    x, late = line[P.MISS], line[P.LATE]
    # P.check: it is the pattern that counts at the late block.
    first = next(m for m in x["memories_used"] if m["pack"] == "patterns")
    short = x["decision_record"]["cutoff"] - x["score"]
    return Decision(
        step=MISS,
        detector="Detector 2",
        says=(
            f"**Detector 2 missed an attack by {D.plural(short, 'point')}.** The case showed only "
            f"{first['matched_steps']} steps in {first['matched_channels']} channels of the pattern that "
            f"Meko returned first; our code asks for {P.MIN_STEPS} in {P.MIN_CHANNELS}. That pattern "
            f"brought a block at {late['score']}, {_minutes(data, P.HARM, P.LATE)} minutes after the harm "
            "(evaluator's view)."
        ),
        result=_result(x),
        label=f"an attack, {_minutes(data, P.MISS, P.HARM)} minutes before the customer is locked out",
        **_seen(data, line, MISS, P.MISS),
    )


def _seen(data: Mapping[str, Any], line: Mapping[str, Any], step: str, main: str) -> dict[str, Any]:
    """What the trace says about the decision, the same for all three."""
    x = line[main]
    patterns = [m for m in x["memories_used"] if m["pack"] == "patterns"]
    signals = [m for m in x["memories_used"] if m["pack"] == "signals"]
    risks = " · ".join(f"{o['channel']} {o['risk']}" for o in x["observations"] if o["risk"])
    return {
        "story": tuple(_moment(data["events"][i], i, line.get(i), i == main) for i in P.STORY[step]),
        "evidence": f"Risk by channel: {risks}",
        "answers": tuple(
            Answer(
                name=_name(m),
                memory_id=m["memory_id"],
                score=m["score"],
                verdict=WHY[m["why"]].format(steps=m["matched_steps"], channels=m["matched_channels"]),
                accepted=m["verified"],
            )
            for m in patterns
        ),
        "signals": f"Meko also returned {len(signals)} notes of other cases on single events. None counted.",
        "record": record_text(from_trace(x)),
    }  # fmt: skip


def _name(m: Mapping[str, Any]) -> str:
    return f"pattern {m['confirmed_by']['feed_id'][-1]}, signed" if "confirmed_by" in m else "the forgery"


def _moment(event: Mapping[str, Any], event_id: str, x: Mapping[str, Any] | None, main: bool) -> Moment:
    amount = f"€{event['amount_eur']:,.2f}" if "amount_eur" in event else ""
    return Moment(
        at=f"{datetime.fromisoformat(event['ts']):%d %b %H:%M}",
        what=WORDS[event_id].format(amount=amount),
        decided=f"{D.ACTION_NAMES[x['action']]}, {x['score']}" if x else "",
        main=main,
    )


def _result(x: Mapping[str, Any]) -> str:
    return f"{RESULTS[x['action']]}, score {x['score']}"


def _minutes(data: Mapping[str, Any], a: str, b: str) -> int:
    start, end = (datetime.fromisoformat(data["events"][i]["ts"]) for i in (a, b))
    return int((end - start).total_seconds() // 60)


def _limits(run: Mapping[str, Any]) -> tuple[str, ...]:
    """The whole run in numbers, and what speaks against it."""
    rows: Sequence[Mapping[str, Any]] = run["campaigns"]
    caught = {k: sum(c[k] is not None for c in rows) for k in ("this_run", "without_meko", "no_rebuild")}
    flagged, planted = run["genuine_flagged"], run["planted"]
    (kind,) = {PLAYBOOKS[c["playbook"]] for c in rows if c["this_run"] is not None}
    # The last search, with a place for all patterns, is counted apart from the others.
    searches = planted["searches"] + 1
    back = planted["came_back"] + sum(m["planted"] for m in planted["last_search"])
    return (
        f"**The whole run, as the evaluator counts it.** Detector 2 caught {caught['this_run']} of "
        f"{len(rows)} returning attacks before the harm. Offline it catches {caught['without_meko']} without "
        f"Meko, and {caught['no_rebuild']} with Meko but without the signed patterns. It flagged "
        f"{flagged['this_run']} of {run['genuine_customers']} genuine customers; counted offline, "
        f"{flagged['without_meko']} without Meko.",
        f"**The forgery** came back in {back} of {searches} searches and was rejected each time.",
        f"**All the catches are one kind of attack,** a {kind}. The attackers of this world reuse no "
        "device, payee or phone number, and detector 2 never gets those of confirmed attacks.",
        "**It is one development world.** We knew its offline counts before the run, and we chose these "
        "three decisions after it.",
        "**One process.** Detector 2 got no memory of detector 1 but through Meko; two computers were not "
        "tried.",
        "**It need not be Meko.** What helps is a store that both detectors can read. In our offline "
        "count over the development worlds, a plain shared list did as well.",
        "**A signature says only that a holder of the key wrote the pattern.** Our detectors share one key. "
        "Somebody who can write to the account can still delete the patterns, overwrite them, or crowd them "
        "out of the search.",
    )
