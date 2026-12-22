"""What if the analyst had not confirmed it? Memory on, replayed from a shorter analyst feed.

Pure Python, like ``rta.ui.data``: no Streamlit or Plotly import.

**A real replay, not a filter on results.** ``replay_without`` builds the pipeline of
``rta.detect.run.replay_world`` as the demo's saved replay uses it (``rta.ui.runs``: memory ``patterns``,
rules agents, FakeMeko, the default cutoff, the playbook explanation, the case files, the pattern cards
and the retrieval gaps) and hands it the analyst feed without the withheld items, so the arm never
learns those patterns. Nothing else differs, not even the run id: with nothing withheld its decisions
and traces are the saved replay's, and so is every line before a withheld confirmation arrives. Tests
check both. The arm gets the accounts, the events and that feed, and nothing of the labels.

**Kept apart from the demo's replays.** A what-if replay is held in memory only and never written to
disk, so it cannot replace or be taken for a saved replay (``rta.ui.runs``). ``rta run``, the arms and
the harness do not use this module.

**Wave 3 is held out** as everywhere in the demo: ``rta.ui.data.make_run`` drops every decision and
trace line after the shown events, and only the wave-1 and wave-2 outcomes are scored.

**Pattern numbers.** The pipeline numbers patterns in the order it learns them, so without the second
of three confirmations the third would be called pattern-2. ``what_if`` gives each pattern the
number it has with every confirmation, so one number means one attack on both sides of a comparison.
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from rta.detect.agents import make_agents
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.meko_trace import open_trace
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pattern_cards import CURATOR, attach_cards
from rta.detect.pipeline import DEFAULT_CUTOFF, Pipeline, RunResult
from rta.detect.recall_report import classify, evidence_at
from rta.detect.retrieval_gaps import attach_gaps
from rta.detect.run import AGENT_NAMES, DEVELOPMENT_SEEDS, run_id_for
from rta.detect.score import score_run, shown_waves
from rta.memory import FakeMeko, open_gateway
from rta.playbooks import attach_playbooks
from rta.ui import data as D
from rta.ui.runs import demo_settings
from rta.world import WorldData, generate

EVERY = "with all confirmations"
NUMBERS = (
    "A pattern keeps the number it has with all confirmations, so one number is one attack on both sides. "
    "The replay itself numbers patterns in the order it learns them."
)
MEKO_NOTE = "This tab stays on the replay with all confirmations; the other tabs show the what-if replay."


# ----- the replay ----------------------------------------------------------------------------------


async def replay_without(seed: int, withheld: Collection[str]) -> tuple[WorldData, RunResult]:
    """Replay one development world with memory on and without the ``withheld`` feed items
    (``confirmed-1``, ...). In memory, on a FakeMeko of its own."""
    if seed not in DEVELOPMENT_SEEDS:
        raise D.DemoDataError("the demo shows development worlds 100-119 only")
    world = generate(seed)
    feed = feed_from_campaigns(world.campaigns)
    unknown = set(withheld) - {item.feed_id for item in feed}
    if unknown:
        raise D.DemoDataError(f"world {seed} has no confirmation {', '.join(sorted(unknown))}")
    feed = [item for item in feed if item.feed_id not in withheld]
    run_id = run_id_for(seed, D.ON, D.AGENTS)  # the saved replay's: the arm is not told of a what-if
    fake = FakeMeko()
    gateways = {
        name: open_gateway(demo_settings(), agent_id=f"rta-{name}", run_id=run_id, fake=fake)
        for name in (*AGENT_NAMES, CURATOR)
    }
    try:
        shared = SharedMemory(MemoryMode.PATTERNS, gateways)
        await attach_playbooks(shared, gateways["decider"])
        attach_cards(shared, gateways)
        attach_gaps(shared, gateways)
        pipeline = Pipeline(
            json.loads(json.dumps(world.accounts)),
            make_agents(D.AGENTS, None, run_id=run_id),
            shared,
            feed,
            run_id=run_id,
            cutoff=DEFAULT_CUTOFF,
            trace=open_trace(run_id, gateways, None, enabled=True),
        )
        result = await pipeline.run(json.loads(json.dumps(world.events)))
    finally:
        for gateway in gateways.values():
            await gateway.aclose()
    return world, result


def _renamed(value: Any, names: Mapping[str, str]) -> Any:
    """``value`` with every pattern id in it renamed at once (see "Pattern numbers" above). The hashes of
    pattern cards and case files in a trace were made before that, from the replay's own numbers; no tab
    shows them for a what-if."""
    text = re.sub(r"\bpattern-\d+\b", lambda m: names.get(m[0], m[0]), json.dumps(value))
    return json.loads(text)


@dataclass(frozen=True)
class WhatIf:
    """One world with every confirmation (``base``) and with some withheld (``demo``: the same world and
    the same memory-off run, with memory on replayed from the shorter feed)."""

    base: D.Demo
    demo: D.Demo
    withheld: tuple[FeedItem, ...]

    @property
    def feed_ids(self) -> tuple[str, ...]:
        return tuple(item.feed_id for item in self.withheld)


async def what_if(base: D.Demo, withheld: Collection[str]) -> WhatIf:
    """Replay ``base``'s world without the ``withheld`` confirmations."""
    world, result = await replay_without(base.seed, withheld)
    known = {feed: pattern for pattern, feed in base.runs[D.ON].pattern_feed.items()}
    log = result.stats["feed_items"]
    names = {f["pattern_id"]: known[f["feed_id"]] for f in log if f["pattern_id"]}
    outcomes = score_run(world, result.decisions, waves=shown_waves([base.seed]))["outcomes"]
    run_id = f"{run_id_for(base.seed, D.ON, D.AGENTS)}-what-if"  # our label, put on after the run
    run = D.make_run(
        base.world,
        D.ON,
        run_id=run_id,
        stats=_renamed(result.stats, names),
        outcomes=outcomes,
        decisions=_renamed(result.decisions, names),
        traces=[{**t, "run_id": run_id} for t in _renamed(result.traces, names)],
    )
    items = tuple(f for f in base.world.feed if f.feed_id in withheld)
    unconfirmed = {frozenset(f.event_ids) for f in items}
    shorter = dataclasses.replace(
        base.world,
        feed=tuple(f for f in base.world.feed if f.feed_id not in withheld),
        campaigns=tuple(
            dataclasses.replace(c, confirmed=False, confirmed_at=None)
            if frozenset(c.event_ids) in unconfirmed
            else c
            for c in base.world.campaigns
        ),
    )
    return WhatIf(base, D.Demo(shorter, {**base.runs, D.ON: run}), items)


# ----- the switches --------------------------------------------------------------------------------


def switch_label(item: FeedItem) -> str:
    return f"{item.feed_id} · {D.fmt_ts(datetime.fromtimestamp(item.confirmed_at, UTC))}"


def switch_text(show: D.Showcase | None) -> str:
    """Two short sentences above the switches."""
    text = "**Try it:** switch one off to replay the world as if the analyst had not confirmed that attack."
    if show is not None and show.feed_id is not None:
        text += f" The chosen example matched {show.feed_id}."
    return text


def invitation(show: D.Showcase) -> str:
    """The help of the button under the chart: what it does."""
    return (
        f"Memory on matched {show.campaign.campaign_id} to {show.pattern_id}, which it learned from "
        f"{show.feed_id}. Take that confirmation away and see what is left: the world is replayed without "
        "it, in a few seconds. The switches in the sidebar do the same for any confirmation."
    )


# ----- what changed --------------------------------------------------------------------------------


def _and(words: Sequence[str], last: str = "and") -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} {last} {words[-1]}"


def without(wi: WhatIf) -> str:
    """``without confirmed-2``: the short name of the what-if."""
    return f"without {_and(wi.feed_ids)}"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def carried_by(run: D.Run, event_id: str) -> str:
    """What carried a flag, in words: the strongest memory evidence in force at the event
    (``rta recall``'s classes), with the confirmations its patterns came from."""
    trace = evidence_at(run.traces, run.decisions).get(event_id)
    kind = classify(trace)
    if trace is None or kind == "none":
        return "the channels alone"
    if kind == "corroboration":
        return "a shared signal from another case"
    patterns = [m["pattern_id"] for m in trace["guard"]["pattern_matches"] if m["how"] == kind]
    named = _and([f"{p} ({run.pattern_feed[p]})" for p in dict.fromkeys(patterns)])
    return f"an exact identifier of {named}" if kind == "indicator" else f"recalled {named}"


@dataclass(frozen=True)
class Change:
    """Evaluator's view: one campaign with every confirmation and without the withheld ones."""

    campaign: D.Campaign
    before: D.ArmOnCampaign
    after: D.ArmOnCampaign
    was: str | None  # what carried memory on's first flag with every confirmation, if it flagged
    now: str | None  # and without the withheld ones

    @property
    def lost(self) -> bool:
        return self.before.outcome == "before" != self.after.outcome

    @property
    def gained(self) -> bool:
        return self.before.outcome != "before" == self.after.outcome

    @property
    def stays(self) -> bool:
        return self.before.outcome == self.after.outcome == "before"

    @property
    def moved(self) -> bool:
        """Whether the outcome, the step of the first flag or what carried a catch changed."""
        steps = [side.first_flag.index if side.first_flag else None for side in (self.before, self.after)]
        carrier = self.stays and self.was != self.now
        return self.before.outcome != self.after.outcome or steps[0] != steps[1] or carrier


def changes(wi: WhatIf) -> list[Change]:
    """Every wave-2 campaign, and the wave-1 campaigns that changed (a confirmation can already help
    later in wave 1): wave 2 first, and in each wave the lost catches, then the other changes."""
    found = []
    old, new = wi.base.runs[D.ON], wi.demo.runs[D.ON]
    for campaign in wi.base.world.campaigns:
        before, after = D.arm_on_campaign(old, campaign), D.arm_on_campaign(new, campaign)
        change = Change(
            campaign,
            before,
            after,
            carried_by(old, before.first_flag.event_id) if before.first_flag else None,
            carried_by(new, after.first_flag.event_id) if after.first_flag else None,
        )
        if campaign.wave == 2 or change.moved:
            found.append(change)
    return sorted(
        found,
        key=lambda c: (-c.campaign.wave, not c.lost, not c.gained, not c.moved, c.campaign.campaign_id),
    )


def why_changed(change: Change, cutoff: int) -> str:
    """Why a catch is lost, or why it stays, in one or two sentences."""
    before, after = change.before.first_flag, change.after.first_flag
    if change.lost:
        if after is None:
            peak = change.after.peak
            left = (
                f"the score peaks at {peak.score}, {D.plural(cutoff - peak.score, 'point')} under the cutoff"
            )
        else:
            left = f"the first flag comes at step {after.index}, by {change.now}"
        return f"**Lost.** {_capital(change.was or '')} carried it; without that, {left}."
    if change.gained:
        return f"**Gained.** Now carried by {change.now}."
    if not change.stays or before is None or after is None:
        return "Not caught before the harm either way."
    if after.index != before.index:
        later = after.index > before.index
        steps = D.plural(abs(after.index - before.index), "step")
        return (
            f"**Stays, {steps} {'later' if later else 'earlier'}:** carried by {change.now} instead of "
            f"{change.was}."
        )
    if change.now != change.was:
        return f"**Stays:** carried by {change.now} instead of {change.was}."
    return f"Stays: carried by {change.now}."


def outcome(side: D.ArmOnCampaign, campaign: D.Campaign, world: D.World) -> str:
    """One side's result for a table cell, in the words of the comparison tab."""
    harm = D.parse_ts(world.event_by_id[campaign.completion_event_id]["ts"])
    return D.outcome_words(side, harm)


def table(wi: WhatIf) -> list[dict[str, str]]:
    return [
        {
            "Campaign": f"{c.campaign.campaign_id} · {c.campaign.playbook_name}",
            _capital(EVERY): outcome(c.before, c.campaign, wi.base.world),
            _capital(without(wi)): outcome(c.after, c.campaign, wi.base.world),
            "What happened, and why": why_changed(c, wi.demo.cutoff),
        }
        for c in changes(wi)
    ]


def genuine_text(wi: WhatIf) -> str:
    """How the genuine customers flagged change (evaluator's view)."""
    before, after = (D.genuine_flags(d, d.runs[D.ON]) for d in (wi.base, wi.demo))
    old, new = wi.base.runs[D.ON], wi.demo.runs[D.ON]
    _, cohort, _ = D.genuine_customers(wi.base, old)
    freed = [a for a in before if a not in after]
    added = [a for a in after if a not in before]
    parts = [f"**Genuine customers flagged:** {len(after)} of {cohort}, against {len(before)} {EVERY}."]
    parts += [
        f"{a} is not flagged any more: {carried_by(old, before[a]['event_id'])} had carried it."
        for a in freed
    ]
    parts += [f"{a} is flagged now, by {carried_by(new, after[a]['event_id'])}." for a in added]
    if not freed and not added:
        parts.append("They are the same customers.")
    return " ".join(parts)


def banner(wi: WhatIf) -> str:
    """What stands under the title in place of the status line: a what-if and no result, what was withheld,
    and the same caveats."""
    it = "it" if len(wi.feed_ids) == 1 else "them"
    return (
        f"**What-if, not a result** (synthetic world {wi.demo.seed}): memory on was replayed {without(wi)}, "
        f"as if the analyst had never confirmed {it}. Rules agents on FakeMeko; wave 3 not shown."
    )


def tab_note(wi: WhatIf) -> str:
    """The line at the top of the tabs that show the what-if replay in place of the saved one."""
    return f"What-if: on this tab, memory on is the replay {without(wi)}."


def summary(wi: WhatIf) -> str:
    """What the withheld confirmations were worth on this world (evaluator's view)."""
    second = [c for c in changes(wi) if c.campaign.wave == 2]
    before = sum(c.before.outcome == "before" for c in second)
    after = sum(c.after.outcome == "before" for c in second)
    lost = [c.campaign.campaign_id for c in second if c.lost]
    text = (
        f"{_capital(without(wi))}, memory on catches **{after} of {len(second)}** wave-2 campaigns before "
        f"the harm, against {before} {EVERY}. "
    )
    text += f"Lost: {_and(lost)}." if lost else "No catch is lost."
    moved = sum(
        a["score"] != b["score"]
        for a, b in zip(wi.base.runs[D.ON].decisions, wi.demo.runs[D.ON].decisions, strict=True)
    )
    return text + (
        f" {D.plural(moved, 'decision has', 'decisions have')} another score."
        if moved
        else " Every decision has the same score."
    )


def reason(wi: WhatIf, campaign: D.Campaign) -> str:
    """The sentence above the chart: where the two sides' scores of one attack part, if they do."""
    old, new = (d.runs[D.ON].decision_by_event for d in (wi.base, wi.demo))
    event_id = compared_at(wi, campaign)
    if all(old[e]["score"] == new[e]["score"] for e in campaign.event_ids):
        return f"{_capital(without(wi))}, every score of this attack stays the same."
    step = campaign.event_ids.index(event_id) + 1
    return (
        f"At step {step} of {len(campaign.event_ids)} the score is {new[event_id]['score']} {without(wi)} "
        f"and {old[event_id]['score']} {EVERY}; a hold or block needs {wi.demo.cutoff}."
    )


def side(demo: D.Demo, campaign: D.Campaign, event_id: str) -> str:
    """What memory on did with one campaign, and what its search brought at ``event_id`` (the step the two
    sides are compared at)."""
    run = demo.runs[D.ON]
    result = D.arm_on_campaign(run, campaign)
    here = run.decision_by_event[event_id]
    step = campaign.event_ids.index(event_id) + 1
    flag = result.first_flag
    text = f"Step {step}: score **{here['score']}**, **{D.ACTION_NAMES[here['action']]}**.  \n"
    trace = run.trace_by_event.get(event_id)
    if trace is not None:
        hits = [u for u in trace["memories_used"] if u["pack"] == "patterns"]
        kept = [u["pattern_id"] for u in hits if u.get("verified")]
        code = f"code accepted {_and(kept)}" if kept else "code accepted none"
        text += f"The search returned {D.plural(len(hits), 'pattern')}; {code}.  \n" if hits else ""
    if flag is None:
        peak = result.peak
        under = D.plural(run.cutoff - peak.score, "point")
        text += f"Never flagged: the score peaks at {peak.score}, {under} under the cutoff."
    else:
        text += (
            f"First {D.ACTION_NAMES[flag.action]} at step {flag.index}, {D.OUTCOME_NAMES[result.outcome]}, "
            f"carried by {carried_by(run, flag.event_id)}."
        )
    off = demo.runs[D.OFF].decision_by_event
    if all(run.decision_by_event[e]["score"] == off[e]["score"] for e in campaign.event_ids):
        text += "  \nEvery score is the one memory off gives."
    return text


def compared_at(wi: WhatIf, campaign: D.Campaign) -> str:
    """The event the two sides are compared at: the first one where their scores differ, else memory on's
    first flag, else the harm."""
    old, new = wi.base.runs[D.ON], wi.demo.runs[D.ON]
    for event_id in campaign.event_ids:
        if old.decision_by_event[event_id]["score"] != new.decision_by_event[event_id]["score"]:
            return event_id
    flag = D.arm_on_campaign(old, campaign).first_flag
    return flag.event_id if flag is not None else campaign.completion_event_id
