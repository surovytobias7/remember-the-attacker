"""Why Meko? A second detector that starts empty: what the first one learned reaches it through Meko only.

Pure Python, like ``rta.ui.data``: no Streamlit or Plotly import. ``rta.ui.two_detectors_app`` lays it out.

**Real replays with the study's code.** Detector A and detector B are ``detector-1`` and ``detector-2`` of
``rta.detect.second`` (docs/second-detector.md): A replays the world up to its last analyst confirmation, B
starts empty and replays everything after it. :func:`meet` runs B without Meko, on the same Meko without
taking patterns (the detector as it works in the frozen study), and with the signed patterns; a test compares
the last one with the count's own row, line by line. :func:`forge` runs both detectors again, with one more
memory written to the patterns datapack between them. All of it is rules agents on FakeMeko, in memory only,
up to wave 3.

**The rule for the example** (:func:`pick`), written before the view was built. An attack counts if B blocks
or holds it before the harm with a pattern of A in force, and neither of the other two does before the harm.
The demo's own chosen example (the tab "One attack, step by step") is taken if it is one of them, else the
first such attack by its number, else none, and the page says so.

**The rule for the forgery** (:func:`target`). It has the steps of a genuine customer's own case: of the
genuine customers whom B does not flag and whose case is long enough to be matched, the one with the highest
score. So believing it would raise that customer's score. The control writes the same memory signed with our
key: what differs is the signature alone.
"""

from __future__ import annotations

import dataclasses
import json
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import groupby
from typing import Any

from rta.detect import second as S
from rta.detect.behaviour import MIN_CHANNELS, MIN_STEPS, Step, describe, match, verified
from rta.detect.features import PHRASES, behaviour
from rta.detect.memory import SharedMemory
from rta.detect.pipeline import RunResult
from rta.detect.recall_report import evidence_at
from rta.detect.run import AGENT_NAMES
from rta.detect.score import score_run
from rta.detect.shared_patterns import (
    BAD_SIGNATURE,
    TOO_FEW_STEPS,
    UNSIGNED,
    SharedPatterns,
    canonical,
)
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.gateway import MemoryHit
from rta.ui import data as D
from rta.ui import lesson as L
from rta.ui import verdict as V
from rta.ui.verdict import DONE

TAB = "Why Meko?"
START, PLANT, AGAIN = "Start detector B", "Plant a forged pattern", "Back to detector A"
WITHOUT, WITH = "B without Meko", "B with Meko"
A, B = "detector-1", "detector-2"  # their run ids, as in the study
PACK = str(FAKE_DATAPACKS.patterns)

# What somebody can write to the patterns datapack: a memory nobody signed, one of A's with other steps under
# its old signature, and, for the control only, one signed with our own key.
NOBODY, CHANGED, OUR_KEY = "nobody", "changed", "our-key"
FORGERIES = {NOBODY: "Unsigned", CHANGED: "Copied signature"}

# The detector's signals in a few words, for the list of a pattern's steps.
SHORT = {
    "new_device": "new device",
    "password_only_new_device": "only a password on a new device",
    "hosting_ip": "hosting network",
    "foreign_geo": "abroad",
    "failed_login_burst": "many failed passwords",
    "mfa_burst": "many push prompts",
    "session_anomaly": "session moved to another device",
    "credential_change": "password or second factor changed",
    "credential_after_support": "after a support contact",
    "contact_change": "phone or email changed",
    "sensitive_support": "about second factor, phone or email",
    "unregistered_caller": "unknown number",
    "new_payee": "new payee",
    "large_transfer_new_payee": "large transfer to a new payee",
    "limit_change": "transfer limit changed",
}

# The study's totals over the 20 development worlds (docs/results/second-detector.json; a test compares).
COUNTS = (
    "**Counted the same way on 20 development worlds,** "
    "B caught 71 of 120 later attacks with A's patterns, 49 with Meko but without them, 41 without Meko. "
    "**Against it:** a plain shared list does as well (72), nearly all that the patterns add is one attack "
    "type, and more genuine customers were flagged: 42, 40 and 38."
)
BESIDE_A_LIST = (  # on the screen, in place of the counts, which are in the fold
    "**What Meko is for:** it keeps each pattern, the decisions it led to and its withdrawal. From "
    "these a bank can list the cases that a mistake touched: see the tab Two banks. For catching attacks "
    "alone, a plain shared list does as well."
)
LIMITS = (
    "**It need not be Meko.** A plain list that both detectors can read caught 72, in the same count. What "
    "helps is a shared store, and here Meko is that store.",
    "**It is nearly all one attack.** On the same Meko without taking patterns B caught 49. Of the 22 "
    "attacks that the patterns add, 19 are a help-desk reset.",
    "**Much of what A knew is lost.** One detector that ran all the time caught 110. The exact devices, "
    "payees and phone numbers of confirmed attacks never go to Meko, so B does not get them.",
    "**A signature says only that a holder of the key wrote the pattern.** Our detectors share one key. "
    "Somebody who can write to the account can still delete A's patterns, overwrite them, which B rejects "
    "too, or crowd them out of the search.",
    "**This demo runs on FakeMeko,** which finds a memory the moment it is written, and never fails.",
)


# ----- the replays ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Second:
    """Detector B after its replay, and the Meko that it and A wrote to."""

    result: RunResult
    memory: SharedMemory
    store: FakeMeko
    planted: str | None = None  # the id of the forged memory


Forgery = Callable[[FakeMeko, bytes], tuple[str, dict[str, Any]]]  # the text and metadata to write


async def second_detector(world: S.World, forgery: Forgery | None = None) -> Second:
    """Detector A and then detector B on one FakeMeko, as in the study's row "rebuild". What ``forgery``
    returns is written to the patterns datapack after A has stopped and before B starts, by an agent that is
    none of ours."""
    store, key = FakeMeko(), secrets.token_bytes(32)  # nothing depends on the key's value
    opened: list[MemoryGateway] = []

    def gateway(agent: str, run_id: str) -> MemoryGateway:
        opened.append(MemoryGateway(store, FAKE_DATAPACKS, agent_id=agent, run_id=run_id))
        return opened[-1]

    def detector(run_id: str) -> SharedMemory:
        return S.new_detector({name: gateway(f"rta-{name}", run_id) for name in AGENT_NAMES}, key)

    try:
        await S.replay_first(world, detector(A), A)
        planted = None
        if forgery is not None:
            planted = await gateway("somebody", "planted").write_pattern("planted:1", *forgery(store, key))
        memory = detector(B)
        return Second(await S.replay_second(world, memory, B), memory, store, planted)
    finally:
        for one in opened:
            await one.aclose()


# ----- detector B meets the attack -----------------------------------------------------------------


@dataclass(frozen=True)
class Returned:
    """One memory that a search for patterns brought back, and what B made of it."""

    memory_id: str
    name: str  # the confirmation it names, or what it is
    signature: str
    verdict: str
    accepted: bool
    trace: str  # the reason in the decision trace, or ""


@dataclass(frozen=True)
class PatternStep:
    """One step of the pattern that B accepted, and whether the case shows it."""

    channel: str
    what: str
    followed: bool


@dataclass(frozen=True)
class Example:
    """The attack that B stopped with one of A's patterns (evaluator's view), and what it had from Meko."""

    campaign: D.Campaign
    is_the_demos: bool  # it is the attack of the tab "One attack, step by step"
    flag: D.Step  # B's first hold or block, with Meko
    without_meko: int  # the score of the same event without Meko
    no_patterns: int  # and on the same Meko without taking patterns
    returned: tuple[Returned, ...]
    steps: tuple[PatternStep, ...]
    signed: str  # the accepted memory's signed content, word for word

    @property
    def accepted(self) -> Returned:
        return next(r for r in self.returned if r.accepted)


@dataclass(frozen=True)
class Meeting:
    """What B does after A has stopped, without Meko and with it."""

    world: S.World
    demo: D.Demo  # memory off is B without Meko, memory on is B with the signed patterns
    b: Second
    example: Example | None  # None if no attack fits the rule


def pick(world: S.World, runs: Mapping[str, RunResult], preferred: str | None) -> str | None:
    """The example's number, by the rule at the top of this module."""
    rows = S.compare(world, runs)["campaigns"]
    fit = [
        row["campaign_id"]
        for row in rows
        if row[S.REBUILD] == "behaviour" and row[S.TODAY] is None and row[S.WITHOUT] is None
    ]
    return preferred if preferred in fit else min(fit, default=None)


async def meet(base: D.Demo, show: D.Showcase | None) -> Meeting:
    """Replay ``base``'s world with detector A up to the handover and detector B after it, three times."""
    world = S.read(S.NORMAL, base.seed)
    b = await second_detector(world)
    runs = {
        S.WITHOUT: await S.replay_offline(world, S.WITHOUT),
        S.TODAY: await S.replay_offline(world, S.TODAY),
        S.REBUILD: b.result,
    }
    demo = _demo(base, world, {D.OFF: runs[S.WITHOUT], D.ON: b.result})
    first = show.campaign.campaign_id if show is not None else None
    chosen = pick(world, runs, first)
    if chosen is None:
        return Meeting(world, demo, b, None)
    campaign = demo.world.campaign(chosen)
    flag = D.arm_on_campaign(demo.runs[D.ON], campaign).first_flag
    trace = evidence_at(b.result.traces, b.result.decisions)[flag.event_id]
    match_ = next(m for m in trace["guard"]["pattern_matches"] if m["how"] == "behaviour")
    memory_id = next(m["memory_id"] for m in _searched(trace) if m["pattern_id"] == match_["pattern_id"])
    row = b.store.memories[PACK][memory_id]
    pattern, _ = b.memory.shared.rebuild(MemoryHit(row.id, row.text, None, row.metadata, "memory"), {})
    case = [s for s in b.memory.ledger.steps_of(trace["case_id"]) if s.event_id in match_["evidence_ids"]]
    followed = follows(pattern.steps, case)
    example = Example(
        campaign=campaign,
        is_the_demos=chosen == first,
        flag=flag,
        without_meko=_score(runs[S.WITHOUT], flag.event_id)[0],
        no_patterns=_score(runs[S.TODAY], flag.event_id)[0],
        returned=returned(trace),
        steps=tuple(
            PatternStep(s.channel, ", ".join(SHORT[n] for n in SHORT if n in s.signals), n in followed)
            for n, s in enumerate(pattern.steps)
        ),
        signed=str(row.metadata["signed"]),
    )
    return Meeting(world, demo, b, example)


def _score(run: RunResult, event_id: str) -> tuple[int, str]:
    d = next(d for d in run.decisions if d["event_id"] == event_id)
    return int(d["score"]), str(d["action"])


def _demo(base: D.Demo, world: S.World, runs: Mapping[str, RunResult]) -> D.Demo:
    """B's runs as the demo's view models read them: wave 2 only, which begins after the handover."""
    later = {e["event_id"] for e in S.after(world, world.truth.events)}
    kept = [p for p in zip(world.truth.events, world.truth.labels, strict=True) if p[0]["event_id"] in later]
    truth = dataclasses.replace(world.truth, events=[e for e, _ in kept], labels=[r for _, r in kept])
    shown = dataclasses.replace(base.world, campaigns=tuple(c for c in base.world.campaigns if c.wave == 2))
    return D.Demo(
        shown,
        {
            arm: D.make_run(
                shown,
                arm,
                run_id=B,
                stats=run.stats,
                outcomes=score_run(truth, run.decisions, waves=S.RETURNING)["outcomes"],
                decisions=run.decisions,
                traces=run.traces,
            )
            for arm, run in runs.items()
        },
    )


def follows(reference: Sequence[Step], case: Sequence[Step]) -> set[int]:
    """Which steps of the pattern the matched steps of the case show: in order, and in tempo by the
    detector's own check (``rta.detect.behaviour.match``)."""

    def place(j: int, i: int) -> list[int] | None:
        if j == len(case):
            return []
        for n in range(i, len(reference) if j else 1):
            if not case[j].covers(reference[n]):
                continue
            if j and len(match((reference[0], reference[n]), (case[0], case[j]))) < 2:  # too late
                continue
            rest = place(j + 1, n + 1)
            if rest is not None:
                return [n, *rest]
        return None

    return set(place(0, 0) or ())


def _searched(trace: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [m for m in trace["memories_used"] if m["pack"] == "patterns"]


# Why B cannot use a genuine pattern (``rta.detect.behaviour.verified``). The list of confirmed attacks counts
# every event as a step; a pattern has only the events that raised a signal.
TOO_LITTLE = (
    f"genuine, but it has fewer than {MIN_STEPS} risky steps or fewer than {MIN_CHANNELS} channels, so no "
    "case can match it"
)


def returned(trace: Mapping[str, Any], planted: str | None = None) -> tuple[Returned, ...]:
    """What the update's search for patterns brought back, in Meko's order."""
    found = []
    for m in _searched(trace):
        why, by = m.get("rejected"), m.get("confirmed_by")
        name = "the forged pattern" if m["memory_id"] == planted else by["feed_id"] if by else "a memory"
        if m["verified"]:
            verdict = "the case follows its steps"
        elif why == UNSIGNED:
            verdict = "nobody signed it"
        elif why == BAD_SIGNATURE:
            verdict = "the signature does not fit what it says"
        elif why == TOO_FEW_STEPS:
            verdict = TOO_LITTLE
        else:
            verdict = f"rejected: {why}" if why else "the case does not follow it"
        signature = "signed by A" if by else "no signature" if why == UNSIGNED else "signature not valid"
        found.append(Returned(m["memory_id"], name, signature, verdict, bool(m["verified"]), why or ""))
    return tuple(found)


# ----- the words -----------------------------------------------------------------------------------


def handed_over(base: D.Demo) -> datetime:
    """When detector A stops: at the last analyst confirmation."""
    return datetime.fromtimestamp(max(f.confirmed_at for f in base.world.feed), UTC)


def players(base: D.Demo, forged: bool = False) -> tuple[tuple[str, str], ...]:
    """Who is who, in sight at every step: detector A, Meko and detector B, each in a sentence or two."""
    count = len(base.world.feed)
    planted = " **Somebody has added one more.**" if forged else ""
    return (
        (
            "Detector A",
            f"Wrote the steps of {D.plural(count, 'confirmed attack')} to Meko, signed. Off since "
            f"{D.fmt_ts(handed_over(base))}.",
        ),
        (
            "Meko",
            f"Keeps A's {D.plural(count, 'signed pattern')}. No device, payee, phone number or customer is "
            f"in them.{planted}",
        ),
        (
            "Detector B",
            "Starts with nothing learned. With A it shares Meko and the signing key.",
        ),
    )


def status_line(seed: int) -> str:
    """What this tab is and is not, under the page's title."""
    return (
        f"**One chosen example, not a result**: a synthetic bank (development world {seed}), rule-based "
        "agents, and FakeMeko, a stand-in for Meko. Wave 3 of the attacks is not shown."
    )


def opening() -> str:
    return (
        "**Detector A is off. Can a new detector use what it learned?** Start detector B on everything that "
        "comes after, once without Meko and once with it."
    )


LEARNED = "What the analyst confirmed while detector A was running"


def learned(base: D.Demo) -> list[str]:
    """What A knows: the confirmed attacks."""
    return [f"{item.feed_id}: {L.earlier_attack(base.world, item)}." for item in base.world.feed]


def met(meeting: Meeting) -> str:
    """What happened, and what comes next."""
    if meeting.example is None:
        return (
            f"**On world {meeting.world.seed} A's patterns stop no attack that B would have missed without "
            "them.** The count has such worlds too. World 105, in the sidebar, has an attack to see."
        )
    example = meeting.example
    attack = "the demo's main attack" if example.is_the_demos else "an attack"
    return (
        f"**Detector B {DONE[example.flag.action].lower()} {attack} with a pattern that it got from Meko.** "
        "But others can write to Meko too. Would B believe any pattern?"
    )


def moment(meeting: Meeting, arm: str, example: Example) -> str:
    """Under a result: the event at which the action changes, and what the run made of it."""
    d = meeting.demo.runs[arm].decision_by_event[example.flag.event_id]
    needs = f"; a hold or block needs {meeting.demo.cutoff}" if arm == D.ON else ""
    return f"At step {example.flag.index}: score {d['score']}, {D.ACTION_NAMES[d['action']]}{needs}"


def taken(example: Example) -> str:
    """In the chart, where B got the pattern."""
    return f"B takes {example.accepted.name} from Meko"


def got(example: Example) -> tuple[str, ...]:
    """What B had from Meko at its first flag: a heading and three checks."""
    shown = sum(s.followed for s in example.steps)
    return (
        f"**What B got from Meko at step {example.flag.index}**",
        f"✓ **{example.accepted.name}**, an attack that A learned",
        "✓ **Signature checked:** signed by A",
        f"✓ **Steps matched:** {shown} of its {len(example.steps)}, in order",
    )


def step_lines(example: Example) -> list[tuple[bool, str]]:
    """The accepted pattern's steps, equal ones in a row as one: whether the case shows it, and the words."""
    lines = []
    for (channel, what, followed), same in groupby((s.channel, s.what, s.followed) for s in example.steps):
        times = len(list(same))
        notes = [f"{times} times"] * (times > 1) + ["not seen yet"] * (not followed)
        lines.append((followed, f"{channel}: {what}" + (f" ({', '.join(notes)})" if notes else "")))
    return lines


def others(example: Example) -> str:
    """The other memories that the same search brought back."""
    rest = [r for r in example.returned if r is not example.accepted]
    if not rest:
        return "Nothing else came back."
    return f"Came back too: {'; '.join(f'{r.name} ({r.signature}, {r.verdict})' for r in rest)}."


def rejected(forged: Forged) -> str:
    """What B did with the forged pattern, and what that saved."""
    why = {
        UNSIGNED: "nobody signed it",
        BAD_SIGNATURE: "the signature is A's, but not for these steps",
    }[forged.rejected]
    return f"**Detector B rejected the forged pattern: {why}.** The search brought it back; it did not count."


# ----- somebody plants a pattern -------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """Evaluator's view: the genuine customer whose steps the forged pattern has."""

    customer: str
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class Forged:
    """One forged pattern in A's datapack, and what B did."""

    kind: str
    target: Target
    score: int  # the customer's, at the update that brought the forged pattern back
    action: str
    before: int  # at the same event, without the forged pattern
    believed: int  # and if it had been signed with our key
    believed_action: str
    returned: tuple[Returned, ...]
    rejected: str  # the reason, as the trace names it
    decisions: int
    changed: int  # how many of them differ from the ones without the forged pattern
    outcome: str | None  # the example attack's result, if there is one


def target(meeting: Meeting) -> Target | None:
    """The customer of the forged pattern, by the rule at the top of this module."""
    b, truth = meeting.b, meeting.world.truth
    genuine = {a["account_id"] for a in truth.accounts} - {c["victim_account_id"] for c in truth.campaigns}
    top: dict[str, int] = {}
    cases: dict[str, str] = {}
    for d in b.result.decisions:
        top[d["account_id"]] = max(top.get(d["account_id"], 0), int(d["score"]))
        if d["case_id"]:
            cases[d["case_id"]] = d["account_id"]
    able = [
        (-top[customer], case_id)
        for case_id, customer in cases.items()
        if customer in genuine and top[customer] < S.CUTOFF and verified(b.memory.ledger.steps_of(case_id))
    ]
    if not able:
        return None
    _, case_id = min(able)
    return Target(cases[case_id], b.memory.ledger.steps_of(case_id))


def forgery(whose: Target, kind: str) -> Forgery:
    """A memory that says it is a confirmed attack, with a genuine customer's steps."""
    steps = whose.steps
    names = {n for s in steps for n in s.signals}
    text = f"confirmed account takeover pattern: {behaviour(names)}; in order: {describe(steps, PHRASES)}"
    content: dict[str, Any] = {
        "signals": sorted(names),
        "steps": [[s.channel, sorted(s.signals), s.t - steps[0].t] for s in steps],
    }

    def write(store: FakeMeko, key: bytes) -> tuple[str, dict[str, Any]]:
        if kind == NOBODY:
            return text, {"pattern_id": "pattern-4", **content}
        if kind == OUR_KEY:
            ours = SharedPatterns(PACK, "planted", "rta-decider", key)
            return text, ours.sign("confirmed-4", text, {"pattern_id": "pattern-4", **content})
        genuine = next(iter(store.memories[PACK].values())).metadata  # the first that A wrote
        changed = {**json.loads(genuine["signed"]), **content}
        return text, {
            "pattern_id": genuine["pattern_id"],
            "signed": canonical(changed),
            "signature": genuine["signature"],
        }

    return write


async def forge(meeting: Meeting, whose: Target, kind: str) -> Forged | None:
    """Replay both detectors with a forged pattern of this ``kind``, and once more with the control. None if
    no search of the customer's case brings the forged pattern back."""
    b = await second_detector(meeting.world, forgery(whose, kind))
    control = await second_detector(meeting.world, forgery(whose, OUR_KEY))
    traces = [
        t
        for t in b.result.traces
        if meeting.demo.world.event_by_id[t["event_id"]]["account_id"] == whose.customer
        and any(m["memory_id"] == b.planted for m in _searched(t))
    ]
    if not traces:
        return None
    trace = max(traces, key=lambda t: _score(control.result, t["event_id"])[0])  # the first of equals
    event_id = trace["event_id"]
    (score, action), (believed, believed_action) = (
        _score(b.result, event_id),
        _score(control.result, event_id),
    )
    pairs = zip(b.result.decisions, meeting.b.result.decisions, strict=True)
    outcome = None
    if meeting.example is not None:
        demo = _demo(meeting.demo, meeting.world, {D.ON: b.result})
        outcome = V.outcome_line(demo, D.ON, meeting.example.campaign)
    return Forged(
        kind=kind,
        target=whose,
        score=score,
        action=action,
        before=_score(meeting.b.result, event_id)[0],
        believed=believed,
        believed_action=believed_action,
        returned=returned(trace, b.planted),
        rejected=next(m["rejected"] for m in _searched(trace) if m["memory_id"] == b.planted),
        decisions=len(b.result.decisions),
        changed=sum((p["score"], p["action"]) != (q["score"], q["action"]) for p, q in pairs),
        outcome=outcome,
    )


NEVER_BACK = "**No search of detector B brought the forged pattern back**, so there was nothing to reject."
PLANTED = "The forged pattern"
BELIEVED = "If B had believed it"
CONTROL = "a control replay: the same memory, but signed with our key"
SIGNED = (
    "One string in the memory's metadata; the signature covers its exact characters. In the replay detector "
    "A is called detector-1 and detector B detector-2, as in the count. The steps' times are seconds after "
    "the first one."
)


def trick(forged: Forged) -> str:
    """What was planted, and what for."""
    how = (
        "Somebody wrote a memory that says “confirmed account takeover”."
        if forged.kind == NOBODY
        else "Somebody took the signature of one of A's patterns and put other steps under it."
    )
    harm = (
        "B would take this customer for an attacker"
        if forged.believed_action in D.FLAGS
        else "this customer's score would rise"
    )
    return (
        f"{how} The steps are those of a **genuine customer, {forged.target.customer}** (evaluator's view): "
        f"if B believed it, {harm}."
    )


def forged_sides(forged: Forged) -> tuple[tuple[str, str, str], tuple[str, str, str]]:
    """What B did beside the control: a name, the result and a line on it."""
    return (
        (WITH, f"{V.RESULTS[forged.action]}, score {forged.score}", same(forged)),
        (BELIEVED, f"{V.RESULTS[forged.believed_action]}, score {forged.believed}", CONTROL),
    )


def returned_rows(forged: Forged) -> list[dict[str, str]]:
    """What the customer's search brought back, as a table. Its cells are Markdown."""
    return [
        {
            "Came back from Meko": r.name,
            "Signature": r.signature,
            "What B did": f"{'✓ accepted' if r.accepted else '✗ rejected'}: {r.verdict}",
            "In the trace": f"`{r.trace}`" if r.trace else "",
        }
        for r in forged.returned
    ]


def same(forged: Forged) -> str:
    was = "the same score as before" if forged.score == forged.before else f"was {forged.before}"
    return f"genuine customer {forged.target.customer} (evaluator's view): {was}"


def unchanged(forged: Forged) -> str:
    if forged.changed:
        text = (
            f"Of B's {forged.decisions:,} decisions, {forged.changed} changed: a forged memory "
            "cannot count, but it can take the place of another one in a search."
        )
    else:
        text = f"All {forged.decisions:,} decisions of B are the same as before."
    if forged.outcome is not None:
        text += f" The attack: {forged.outcome[:1].lower()}{forged.outcome[1:]} (evaluator's view)."
    return text


CHOSEN = "How this example was chosen, and what speaks against it"
CHOSEN_NOTE = (
    "The count and its rule: docs/second-detector.md. How a pattern is signed: docs/shared-memory.md."
)


def chosen(meeting: Meeting | None) -> str:
    """The rule for the example, and what it chose."""
    rule = (
        "**The rule.** An attack fits if detector B holds or blocks it before the harm with one of A's "
        "patterns, and does not without Meko, nor on the same Meko without taking patterns. The attack of "
        "the tab One attack, step by step is shown if it fits, else the first one that does."
    )
    if meeting is None:
        return rule
    if meeting.example is None:
        return f"{rule} On this world none fits."
    example = meeting.example
    which = "is the demo's main attack" if example.is_the_demos else "is the first one on this world"
    same = (
        f"On the same Meko, but without taking A's patterns, its score at that step is {example.no_patterns}."
    )
    kind = (
        "a help-desk reset, the type that nearly all of the patterns' extra catches are"
        if example.campaign.playbook == "A5"
        else "not of the type that nearly all of the patterns' extra catches are, the help-desk reset"
    )
    return f"{rule} This one, {example.campaign.title}, {which}. {same} It is {kind} (evaluator's view)."
