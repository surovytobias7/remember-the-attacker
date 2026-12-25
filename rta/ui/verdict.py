"""The top of the tab "One attack, step by step": what happened to one attack with and without memory, in
one line each, and one sentence on why.

Pure Python like ``rta.ui.data``: no Streamlit or Plotly import. The lines work for every campaign the
viewer can pick, not only for the one the demo chose. They are the evaluator's view: which events are
the attack, and when its harm falls, come from the labels; the page says so under the chart. The
sentence on why gives what memory on itself had: the analyst's confirmation, what matched and the scores.
"""

from __future__ import annotations

from datetime import UTC, datetime

from rta.detect.pipeline import STEP_UP_AT
from rta.detect.recall_report import classify, evidence_at
from rta.ui import data as D

DONE = {"hold": "Held", "block": "Blocked"}
RESULTS = {"allow": "Allowed", "step_up": "Step-up", "hold": "Held", "block": "Blocked"}
MARK = "evaluator's view"  # beside what only the evaluator knows


def harm(campaign: D.Campaign) -> str:
    """The name of the harm's line in a chart."""
    return f"{campaign.completion_name} ({MARK})"


def levels(cutoff: int) -> dict[int, str]:
    """The scores that a chart names on its axis."""
    return {
        0: "0",
        STEP_UP_AT: f"step-up from {STEP_UP_AT}",
        cutoff: f"hold or block from {cutoff}",
        100: "100",
    }


def outcome_line(demo: D.Demo, arm: str, campaign: D.Campaign) -> str:
    """One run's result on an attack: ``Blocked 13 min before the cash-out``, ``Never flagged``."""
    side = D.arm_on_campaign(demo.runs[arm], campaign)
    flag, harm = side.first_flag, campaign.completion_name
    if flag is None:
        return "Never flagged"
    if side.outcome == "before":
        harm_ts = D.parse_ts(demo.world.event_by_id[campaign.completion_event_id]["ts"])
        return f"{DONE[flag.action]} {D.fmt_minutes(D.minutes_between(flag.ts, harm_ts))} before the {harm}"
    return f"{DONE[flag.action]} only {'at' if side.outcome == 'at' else 'after'} the {harm}"


def step_ups(demo: D.Demo, arm: str, campaign: D.Campaign) -> str:
    """The step-ups an attack got: all of them if it was never held or blocked, else those before the first
    hold or block. A step-up asks for one more proof; whether that stops an attacker is not counted."""
    side = D.arm_on_campaign(demo.runs[arm], campaign)
    actions = [str(demo.runs[arm].decision_by_event[e]["action"]) for e in campaign.event_ids]
    if side.first_flag is None:
        asked = actions.count("step_up")
        return f"{asked or 'None'} of its {len(actions)} events got a step-up (one more proof asked)"
    earlier = actions[: side.first_flag.index - 1].count("step_up")
    return f"{D.plural(earlier, 'step-up') if earlier else 'No step-up'} before that"


def reason(demo: D.Demo, campaign: D.Campaign) -> str:
    """Why memory on did what it did with this attack, and how the two scores compare there."""
    on, off = demo.runs[D.ON], demo.runs[D.OFF]
    flag = D.arm_on_campaign(on, campaign).first_flag
    needs = f"a hold or block needs {demo.cutoff}"
    if flag is None:
        peaks = [D.arm_on_campaign(run, campaign).peak.score for run in (on, off)]
        without = "without" if peaks[0] == peaks[1] else f"at {peaks[1]} without"
        return f"The score peaks at {peaks[0]} with memory and {without}; {needs}."
    other = int(off.decision_by_event[flag.event_id]["score"])
    scores = (
        f"At step {flag.index} of {len(campaign.event_ids)} the score is {flag.score} with memory"
        + (f" and {other} without" if other != flag.score else " and without")
        + f"; {needs}."
    )
    return f"{_memory(demo, campaign, flag)} {scores}"


def _memory(demo: D.Demo, campaign: D.Campaign, flag: D.Step) -> str:
    """The strongest memory evidence in force at memory on's first flag (``rta recall``'s classes)."""
    run = demo.runs[D.ON]
    trace = evidence_at(run.traces, run.decisions).get(flag.event_id)
    kind = classify(trace)
    if trace is None or kind == "none":
        return "Memory added nothing here: the agents' own signals were enough."
    if kind == "corroboration":
        return "Memory recalled a signal from another customer's case, and code accepted it."
    match = next(m for m in trace["guard"]["pattern_matches"] if m["how"] == kind)
    feed_id = run.pattern_feed[match["pattern_id"]]
    confirmed = next(f.confirmed_at for f in demo.world.feed if f.feed_id == feed_id)
    earlier = ago(datetime.fromtimestamp(confirmed, UTC), flag.ts)
    if kind == "behaviour":
        what = "that went through the same steps"
    else:
        kinds = dict.fromkeys(
            D.ENTITY_NAMES[k] for k, _ in D.matched_identifiers(demo, feed_id, tuple(match["evidence_ids"]))
        )
        what = f"that used the same {' and '.join(kinds) or 'identifier'}"
    return (
        f"{earlier} earlier an analyst had confirmed an attack {what} ({feed_id}), and memory kept it as "
        f"{match['pattern_id']}."
    )


def ago(earlier: datetime, later: datetime) -> str:
    """``11 days``; under two days, the exact time."""
    days = (later - earlier).total_seconds() / 86400
    return f"{round(days)} days" if days >= 2 else D.fmt_minutes(D.minutes_between(earlier, later))
