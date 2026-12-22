"""View models for the Meko context tab's "What our agents could not find" section: the retrieval gaps
(``rta.detect.retrieval_gaps``) and what later confirmations did with them.

Pure Python, like ``rta.ui.data``: nothing here imports Streamlit or Plotly. Everything here is the
memory arm's own view: the shown trace lines and the run's record of its confirmations. It never says
that a gap is an attack, which only the evaluator knows, and it names no campaign, crew or ring.

**Wave 3 is held out.** The gaps are read from the shown traces only, and a confirmation counts only
when it came no later than the last shown event. The statistics' own number of gap cases reaches into
wave 3, so it is never shown.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from rta.detect import retrieval_gaps as R
from rta.detect import walkthrough as W
from rta.ui import data as D
from rta.ui.learning import StoryStep

NEEDED = f"code needs {R.MIN_STEPS} over {R.MIN_CHANNELS}"
GAP_NOTE = (
    "A gap means that no confirmed pattern explains the case. It does not mean that the case is an "
    "attack: genuine customers get stepped up too, and only the analyst can tell. A confirmation closes a "
    "gap when it names this very case and code then accepts the new pattern for the case's own steps. A new "
    "playbook would tell a reviewer what to check, but it closes no gap, because code recognises confirmed "
    "patterns only. Explanation only: a gap changes no score, action or guard verdict, and no past decision."
)
VERDICT_NOTE = (
    "Meko's verdict is shown, not used. It compares the best scores of two searches and cannot tell "
    "whether the pattern found is the right one: in our hands-on test it called a change from 0.3999 to "
    "0.4 improved. In this demo FakeMeko answers for Meko, modelled on that one recorded reply."
)


@dataclass(frozen=True)
class GapView:
    """One case's retrieval gap: its highest-scoring update that no confirmed pattern explains, or the
    one a confirmation was checked against."""

    case_id: str
    account_id: str
    event_id: str
    ts: datetime
    score: int
    action: str
    gap: Mapping[str, Any]  # the trace line's record
    resolution: Mapping[str, Any] | None  # what a shown confirmation did with it

    @property
    def status(self) -> str:
        return str(self.resolution["status"]) if self.resolution is not None else R.OPEN


@dataclass(frozen=True)
class GapsView:
    gaps: tuple[GapView, ...] = ()  # the most severe first
    recognised_later: tuple[str, ...] = ()  # cases a pattern explained at a later update of their own
    lookups: int = 0  # searches looked up in Meko's search log
    resolutions: tuple[Mapping[str, Any], ...] = ()  # every check of a shown confirmation

    def of(self, status: str) -> tuple[GapView, ...]:
        return tuple(g for g in self.gaps if g.status == status)

    @property
    def unsettled(self) -> tuple[GapView, ...]:
        return tuple(g for g in self.gaps if g.status != R.CLOSED)


def load_gaps(run: W.Run, stats: Mapping[str, Any]) -> GapsView:
    """The shown gaps, one per case. A case that counted a confirmed pattern at a later update is no
    gap any more, unless a confirmation had already been checked against it."""
    if not run.event_by_id:
        return GapsView()
    last = max(e["ts"] for e in run.event_by_id.values())
    checks = tuple(
        r
        for r in (stats.get("retrieval_gaps") or {}).get("resolutions", ())
        if r["confirmed_at"] <= last and r["event_id"] in run.trace_by_event
    )
    resolved = {r["case_id"]: r for r in checks}  # the last check of a case wins
    lines: dict[str, Mapping[str, Any]] = {}
    explained = {t["case_id"] for t in run.traces if t["guard"]["pattern_matches"]}
    lookups = 0
    for t in run.traces:
        gap = t.get("retrieval_gap")
        if gap is None:
            continue
        lookups += gap["log"] is not None
        known = lines.get(t["case_id"])
        if known is None or t["score"] >= known["score"]:
            lines[t["case_id"]] = t
    views = []
    for case_id, line in lines.items():
        check = resolved.get(case_id)
        if check is None and case_id in explained:
            continue
        t = line if check is None else run.trace_by_event[check["event_id"]]
        views.append(
            GapView(
                case_id,
                run.decision_by_event[t["event_id"]]["account_id"],
                t["event_id"],
                D.parse_ts(t["ts"]),
                int(t["score"]),
                t["action"],
                t["retrieval_gap"],
                check,
            )
        )
    views.sort(key=lambda g: (-D.SEVERITY[g.action], -g.score, g.ts, g.case_id))
    later = tuple(c for c in lines if c in explained and c not in resolved)
    return GapsView(tuple(views), later, lookups, checks)


def searched(gap: Mapping[str, Any]) -> str:
    """The words of the update's own search."""
    return "nothing, Meko did not answer" if gap["degraded"] else f'"{gap["query"]}"'


def came_back(gap: Mapping[str, Any]) -> str:
    """Which patterns the search brought back, with their scores."""
    if gap["degraded"]:
        return "nothing"
    if not gap["candidates"]:
        return "nothing" if gap["patterns_known"] else "nothing, because no attack was confirmed yet"
    return ", ".join(
        f"{c['pattern_id'] or 'an unknown pattern'}"
        + (f" ({c['score']:.2f})" if c["score"] is not None else "")
        for c in gap["candidates"]
    )


def _follows(steps: int, channels: int) -> str:
    return f"{D.plural(steps, 'step')} over {D.plural(channels, 'channel')}"


def why_rejected(gap: Mapping[str, Any]) -> str:
    """Why code accepted none of the patterns that came back."""
    if gap["degraded"]:
        return "Meko did not answer the decider's search, so there was nothing to check"
    if not gap["candidates"]:
        return "nothing to check"
    by_why: dict[str, list[Mapping[str, Any]]] = {}
    for c in gap["candidates"]:
        by_why.setdefault(c["why"], []).append(c)
    parts = []
    if few := by_why.get(R.TOO_FEW):
        reached = ", ".join(
            f"{_follows(c['matched_steps'], c['matched_channels'])} of {c['pattern_id']}" for c in few
        )
        parts.append(f"in order and tempo the case matches only {reached} ({NEEDED})")
    if missing := by_why.get(R.NOT_OPENED):
        names = ", ".join(str(c["pattern_id"]) for c in missing)
        parts.append(f"the case never shows the first step of {names}")
    if by_why.get(R.UNKNOWN):
        parts.append("a result names no pattern this run learned")
    return "; ".join(parts)


def what_closes(gap: Mapping[str, Any], check: Mapping[str, Any] | None = None) -> str:
    """What would close the gap, by the rule code recognises a case with, after a confirmation's
    ``check`` if there was one."""
    if check is not None and check["status"] == R.CONFIRMED:
        if check["recognisable"]:
            return (
                f"nothing for this update, but {check['pattern_id']} can recognise a later case by behaviour"
            )
        return "nothing by behaviour: only an exact identifier can link a later case to it"
    if check is not None and check["status"] == R.LOOK_AGAIN:
        return "a confirmation of this very case that fits its steps"
    shown = _follows(gap["steps"], gap["channels"])
    if gap["missed"]:
        return f"a search that finds {', '.join(gap['missed'])}: code would have accepted it"
    if gap["recognisable"]:
        return f"an analyst's confirmation: {shown} are enough to recognise a later case like it"
    return (
        f"no confirmation can: {shown} are not enough for code to accept a pattern by behaviour ({NEEDED}). "
        "A pattern built from these steps alone could be matched by an exact identifier only"
    )


def status_text(view: GapView) -> str:
    check = view.resolution
    if check is None:
        return "open"
    if check["status"] == R.CLOSED:
        return f"closed by {check['feed_id']}"
    if check["status"] == R.CONFIRMED:
        why = f"its steps then do not match {check['pattern_id']}"
        return f"confirmed by {check['feed_id']}, but " + (
            why if check["recognisable"] else "code cannot recognise it by behaviour"
        )
    return f"look again: its steps match {check['pattern_id']}, confirmed later on another case"


def log_text(gap: Mapping[str, Any]) -> str:
    """How Meko's search log rated the same search. The rating covers playbook passages too, so a good one
    does not mean that a pattern was found."""
    log = gap["log"]
    if log is None:
        return "not looked up"
    if log["state"] != "found":
        return str(log["state"])
    score = "no result" if log["best_score"] is None else f"best score {log['best_score']:.2f}"
    return f"{log['band']} ({score})"


def update_text(gap: Mapping[str, Any]) -> str:
    """One paragraph for a case update that no confirmed pattern explains."""
    return (
        f"No confirmed pattern explains this update. Came back: {came_back(gap)}. Why code accepted none: "
        f"{why_rejected(gap)}. What would close the gap: {what_closes(gap)}. The search's rating in "
        f"Meko's search log: {log_text(gap)}."
    )


def unknown_step(view: GapsView, last: datetime) -> StoryStep:
    """The story's fourth box: what the system still does not know."""
    title, when = "4 · What it still does not know", f"until {D.fmt_ts(last)}"
    if not view.gaps:
        return StoryStep(title, when, "Every stepped-up, held or blocked case had a confirmed pattern.")
    flagged = sum(g.action in D.FLAGS for g in view.gaps)
    closed, left = len(view.of(R.CLOSED)), len(view.unsettled)
    text = (
        f"{D.plural(len(view.gaps), 'case')} {'was' if len(view.gaps) == 1 else 'were'} stepped up, held or "
        f"blocked ({flagged} held or blocked) with no confirmed pattern behind "
        f"{'it' if len(view.gaps) == 1 else 'them'}. Later confirmations closed {closed or 'none'}."
    )
    if left:
        text += f" The list below has the other {left}, with what would close each."
    return StoryStep(title, when, text)


def settled(view: GapsView) -> tuple[GapView, ...]:
    """The gaps a confirmation was checked against: closed ones first, then the ones code still cannot
    recognise, then the ones worth another look."""
    return tuple(g for status in (R.CLOSED, R.CONFIRMED, R.LOOK_AGAIN) for g in view.of(status))


def _score(value: float | None) -> str:
    return "none" if value is None else f"{value:.3f}"


def resolution_story(view: GapView) -> list[str]:
    """What the case looked like then, what the confirmation changed, and what Meko says, as short
    paragraphs."""
    check = view.resolution
    if check is None:
        return []
    pattern, when = check["pattern_id"], D.fmt_ts(D.parse_ts(check["confirmed_at"]))
    lines = [
        f"**Then ({D.fmt_ts(view.ts)}).** {view.case_id} on {view.account_id} got a "
        f"{D.ACTION_NAMES[view.action]} at score {view.score}, with no confirmed pattern behind it. "
        f"Searched: {searched(view.gap)}. Came back: {came_back(view.gap)}.",
    ]
    if check["own_events"]:
        named = f"names {D.plural(check['own_events'], 'event')} of this case"
    else:
        named = "confirms another case"
    lines.append(
        f"**Confirmed ({when}).** Feed item {check['feed_id']} {named}. Code built {pattern} from it."
    )
    replay = check["replay"]
    rank = next((i for i, c in enumerate(replay["candidates"], 1) if c["pattern_id"] == pattern), None)
    if replay["state"] != "searched":
        found = f"was not made ({replay['state']})"
    elif rank is None:
        found = f"still does not find {pattern}"
    else:
        found = f"finds {pattern} at place {rank} (score {_score(replay['candidates'][rank - 1]['score'])})"
    follows = _follows(check["matched_steps"], check["matched_channels"])
    verdict = {
        R.CLOSED: f"code accepts it: the case matches {follows} in order and tempo, so the gap is closed",
        R.CONFIRMED: (
            f"code does not accept it for the steps the case had then: they match {follows} ({NEEDED})"
            if check["recognisable"]
            else f"code still cannot recognise the case by behaviour: it matches {follows} ({NEEDED})"
        ),
        R.LOOK_AGAIN: f"code accepts it for this case too ({follows}), so it is worth another look",
    }[check["status"]]
    lines.append(f"**The same search after it** {found}, and {verdict}.")
    meko = check["meko"]
    if meko["state"] == "replayed":
        before, after = meko["before"], meko["after"]
        lines.append(
            f"**Meko's self-learning verdict:** {meko['outcome'].replace('_', ' ')}, best score "
            f"{_score(before['best_score'])} ({before['band']}) before and {_score(after['best_score'])} "
            f"({after['band']}) after. {VERDICT_NOTE}"
        )
    else:
        lines.append(f"**Meko's self-learning verdict:** none ({meko['state']}).")
    if check["own_events"]:
        lines.append(
            "The pattern was built from this very case, so this says nothing about a later one. Which later "
            "cases matched it is in the table of cards above."
        )
    lines.append("The decision made then was not changed.")
    return lines


IN_SIGHT = 5  # gaps not closed that the section shows; the others are folded


def table(gaps: Sequence[GapView]) -> list[dict[str, Any]]:
    """Each gap with what came back and what would close it."""
    return [
        {
            "Case (when, action, score)": (
                f"{g.case_id} · {g.account_id}, {D.fmt_ts(g.ts)}, {D.ACTION_NAMES[g.action]} ({g.score})"
            ),
            "What came back": came_back(g.gap),
            "Why code accepted none": why_rejected(g.gap),
            "What would close it": what_closes(g.gap, g.resolution),
            "Status": status_text(g),
        }
        for g in gaps
    ]


def search_table(gaps: Sequence[GapView]) -> list[dict[str, Any]]:
    """What each gap's case searched for, and how Meko's search log rated that search."""
    return [
        {
            "Case": f"{g.case_id} · {g.account_id}",
            "What was searched": searched(g.gap),
            "Rating in the search log": log_text(g.gap),
        }
        for g in gaps
    ]
