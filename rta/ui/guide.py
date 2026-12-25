"""Words that help a first-time viewer read the demo: the intro, the "memory recognised" highlight
and clearer labels for a case's Meko context.

Pure Python like ``rta.ui.data``: no Streamlit or Plotly import. What the arms saw (pattern ids,
feed items, matched identifiers, case ids, scores and actions) and the evaluator's view (campaigns,
crews, rings) are built by separate functions, so a text that the arm could have written never
names a campaign, crew or ring.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rta.ui import data as D

INTRO_TITLE = "What am I looking at?"
RECOGNISED = "🧠"  # marks memory on recognising a confirmed pattern, everywhere in the app
HOW_NAMES = {"indicator": "exact indicator", "behaviour": "behaviour"}
# Where memory's extra catches come from: docs/detection.md, "Pilot on the development worlds" (a test
# compares the two). It is shown wherever the demo shows the case it chose.
PILOT_SPLIT = (
    "in the pilot on the 20 development worlds, 22 of memory's 30 extra wave-2 catches came from exact "
    "identifiers, 7 from recalled patterns and 1 from a shared signal"
)
PILOT_RECALLED = (  # the same, for a place with one line
    "7 of memory's 30 extra wave-2 catches in the pilot on the 20 development worlds"
)
PILOT_GAIN = 1.5  # extra wave-2 catches per development world: 30 over 20 worlds, in the same place
PILOT_LINK = "the generator links the ring's later campaigns to wave 1 by construction"
PILOT_PRICE = "In the pilot memory on flagged 102 of 2,680 genuine customers, memory off 93."


OPENING = (
    "Four fraud agents share a memory built for **Meko**: an attack confirmed once can be recognised again."
)
# How to read the page, in the sidebar.
HOW_TO_READ = "How to read the page"
SIGNS = "○ allow · ◆ step-up: one more proof  \n■ hold · × block: these two are flags"
VIEWS = (
    "The detector saw events, the analyst's confirmations and its own memory. The evaluator's view "
    "(campaigns, outcomes, verdicts) comes from the labels, read only after the run, and is always marked as "
    "such."
)
# The line under the title of the tab "Ask why", whose sessions say themselves when they were recorded.
RECORDED = (
    "**Recorded examples, not a result**: an agent answers questions about synthetic banks. Wave 3 of the "
    "attacks is not shown."
)


def status_line(demo: D.Demo) -> str:
    """What the page is, always in sight under the title: a chosen example and no result, synthetic data,
    two runs, a stand-in for Meko, and wave 3 held out."""
    return (
        f"**One chosen example, not a result**: a synthetic bank (development world {demo.seed}). The same "
        "detector runs twice on the same events, without and with memory, with rule-based agents and with "
        "FakeMeko, a stand-in for Meko. Wave 3 of the attacks is not shown."
    )


def holdout_line(demo: D.Demo) -> str:
    return (
        "**Wave 3 is held out of the demo**: every view ends when it begins, "
        f"{D.fmt_ts(demo.world.holdout_start)}."
    )


def intro(demo: D.Demo) -> list[str]:
    """Six short lines for a judge who opens the demo cold, in a folded box."""
    return [
        f"**A replay of a synthetic bank**: development world {demo.seed} ({demo.world.generator_version}), "
        f"{len(demo.world.accounts)} customers and {len(demo.world.events):,} events, waves 1 and 2 of three "
        "attack waves. A development world, not a result: the frozen study ran on other worlds, and its "
        "results are in docs/results.md.",
        f"**Two runs of one detector**: {D.ARM_NAMES[D.OFF].lower()} ({D.ARM_SHAPES[D.OFF]}, arm A's setting "
        f"in the study) and {D.ARM_NAMES[D.ON].lower()} ({D.ARM_SHAPES[D.ON]}, arm C's), both at the cutoff "
        f"{demo.cutoff} fitted on the tuning worlds. Every event gets a risk score and an action: ○ allow, "
        "◆ step-up, ■ hold or × block. An event with new signals in an open case calls the four agents "
        "(login, device, transaction, support), and the decider scores the case; other events in a case keep "
        "its score, and events outside a case get a low score with no agent call. Rules agents on FakeMeko: "
        "no API key, no Meko quota.",
        "**What memory adds**: in wave 1 the analyst confirms some attacks. Memory on keeps each one "
        "as a confirmed pattern, and in wave 2 it can recognise a case that reuses a confirmed "
        f"identifier or follows the confirmed steps. {RECOGNISED} marks a recognition in the "
        "highlights, the *Why?* panels, the analyst queue and the Meko context.",
        "**Two views, kept apart**: everything marked *evaluator's view* (campaigns, crews, rings, "
        "victims, outcomes) comes from the labels, read after the run. The agents never saw it.",
        holdout_line(demo),
        "**Where to start**: *One attack, step by step* follows one attack; *Why?* explains any decision; "
        "*Meko context*, inside *More*, shows what each case read from memory, what code accepted and "
        "what it wrote. **Try it**: teach the detector yourself with the button near the title, or switch "
        "off any analyst confirmation in the sidebar, and the world is replayed without it.",
    ]


@dataclass(frozen=True)
class Recognition:
    """Memory on recognising a confirmed pattern, as the arm saw it."""

    pattern_id: str
    how: str  # indicator or behaviour
    feed_id: str | None
    evidence_ids: tuple[str, ...]


def recognitions(view: D.WhyView) -> tuple[Recognition, ...]:
    """The confirmed patterns that the update behind ``view`` counted, from its trace."""
    return tuple(Recognition(m.pattern_id, m.how, m.feed_id, m.evidence_ids) for m in view.pattern_matches)


def recognition_text(found: Sequence[Recognition]) -> str:
    """One sentence for a Why panel: which confirmed patterns memory recognised and how. Arm view
    only: it names pattern ids, feed items and evidence ids, never a campaign, crew or ring."""
    parts = []
    for r in found:
        source = f", learned from analyst feed item {r.feed_id}" if r.feed_id else ""
        if r.how == "indicator":
            how = f"an identifier on {', '.join(r.evidence_ids)} belongs to it (exact indicator match)"
        else:
            how = "the case follows its ordered steps (behaviour match verified by code)"
        parts.append(f"**{r.pattern_id}**{source}: {how}")
    return f"{RECOGNISED} **Memory recognised a confirmed attack pattern.** " + "; ".join(parts) + "."


def gain_text(demo: D.Demo) -> str:
    """This world's extra wave-2 catches against the pilot's average, so that one world is not read as
    typical (evaluator's view)."""
    extra = len(D.extra_catches(D.campaign_rows(demo)))
    return (
        f"Memory's gain on this world is {D.plural(extra, 'extra catch', 'extra catches')}; the pilot's "
        f"average is {PILOT_GAIN} per world"
    )


def choice(demo: D.Demo, show: D.Showcase) -> str:
    """Why the demo shows this world and this case, and how rare such a catch is (evaluator's view)."""
    c = show.campaign.campaign_id
    if show.carried:
        chosen = (
            f"World {demo.seed}, the demo's default, and its case {c} were chosen because"
            if demo.seed == D.DEFAULT_SEED
            else f"{c} was chosen because"
        )
        why = f"{chosen} a recalled pattern carried the catch, with no exact identifier of a confirmed attack"
        if show.corroborated:
            why += "; a shared signal from another case added to the score too"
        often = f"That is the rarer kind: {PILOT_SPLIT}; {PILOT_LINK}. {gain_text(demo)}"
    else:
        by = (
            "an exact identifier, looked up in process, carried it"
            if show.evidence == "indicator"
            else "a recalled pattern moved the flag forward"
        )
        reason = (
            "because memory on caught it before the harm and memory off did not"
            if show.decisive
            else "for its lead, although the outcome is the same without memory"
        )
        why = (
            f"{c} was chosen {reason}: {by}. On this world a recalled pattern carried none of memory's "
            f"extra wave-2 catches (world {D.DEFAULT_SEED} has such a case)"
        )
        often = f"{PILOT_SPLIT[0].upper()}{PILOT_SPLIT[1:]}; {PILOT_LINK}. {gain_text(demo)}"
    return f"{why}. {often}. Rules agents on FakeMeko, a development world: an illustration, not a result."


def choice_title(demo: D.Demo) -> str:
    """The fold's title says what memory cost on this world, so that folding does not hide it."""
    extra = len(D.extra_false_alarms(demo))
    cost = D.plural(extra, "more genuine customer") if extra else "no more genuine customers"
    return f"Why this case? And what memory cost here: {cost} flagged"


def choice_note(demo: D.Demo, show: D.Showcase | None, arm: str, case_id: str) -> str | None:
    """The same, in one line for the Meko context, while it shows the chosen example's case with memory
    on. Nothing for any other case: only this one was chosen."""
    if show is None or not show.carried or arm != D.ON:
        return None
    if case_id != demo.runs[D.ON].decision_by_event[show.flag.event_id]["case_id"]:
        return None
    return f"Chosen because a recalled pattern counted in it, the rarer kind: {PILOT_RECALLED}."


# What memory added at a flag, for the sentence about a false alarm.
ADDED = {
    "indicator": "an exact identifier of a confirmed attack matched",
    "behaviour": "code accepted a recalled pattern",
    "corroboration": "code accepted a shared signal from another case",
}


def added(alarm: D.FalseAlarm) -> str:
    """Everything that memory added to the score at a false alarm, or nothing."""
    if alarm.evidence not in ADDED:
        return ""
    too = " and a shared signal from another case"
    if alarm.evidence == "indicator":
        too = ", and code accepted a shared signal from another case"
    also = alarm.corroborated and alarm.evidence != "corroboration"
    return f", because {ADDED[alarm.evidence]}{too if also else ''}"


def price(demo: D.Demo) -> str:
    """Evaluator's view: the genuine customers memory on flagged and memory off did not, and why."""
    alarms = D.extra_false_alarms(demo)
    if not alarms:
        return (
            f"**What memory cost here:** no genuine customer was flagged with memory on only. {PILOT_PRICE}"
        )
    each = "; ".join(
        f"{a.account_id} got a {D.ACTION_NAMES[a.flag.action]} at score {a.flag.score}, where memory off "
        f"gave a {D.ACTION_NAMES[a.off_action]} at {a.off_score}" + added(a)
        for a in alarms
    )
    more = D.plural(len(alarms), "more genuine customer")
    return f"**What memory cost here:** {more} flagged. {each}. {PILOT_PRICE}"


def recall_text(show: D.Showcase) -> str:
    """The arm's view of the search behind a behaviour match: what came back and what code made of it."""
    r = show.recalled
    if r is None:
        return ""
    ranked = "ranked first" if r.rank == 1 else f"ranked {r.rank} of {r.returned}"
    rest = r.returned - r.accepted
    others = r.accepted - 1
    verdict = f"Code accepted {show.pattern_id}" + (
        f" and {D.plural(others, 'other pattern')}" if others else ""
    )
    if rest:
        verdict += f" and rejected {'the other' if rest == 1 else f'the other {rest}'}"
    none = (
        "" if show.evidence == "indicator" else " No exact identifier of a confirmed attack matched by then."
    )
    if show.corroborated:
        none += " Code had also accepted a shared signal from another case, which added to the score."
    return (
        f" The patterns datapack returned {D.plural(r.returned, 'pattern')} for this case's behaviour, with "
        f"{show.pattern_id} {ranked} (search score {r.score:.3f}). {verdict}.{none}"
    )


def showcase_highlight(demo: D.Demo, show: D.Showcase) -> str:
    """The journey tab's highlight, in the arm's view: the case, the pattern, how and when it was
    recognised and what memory on did. The campaign and the ring are the evaluator's (see
    :func:`showcase_link`)."""
    run = demo.runs[D.ON]
    case_id = run.decision_by_event[show.flag.event_id]["case_id"]
    account = run.decision_by_event[show.flag.event_id]["account_id"]
    if show.how != "indicator":
        how = "the case follows its ordered steps (a behaviour match verified by code)"
    elif show.matched:
        how = "it reuses the " + " and ".join(f"{D.ENTITY_NAMES[k]} {v}" for k, v in show.matched)
        how += " (an exact indicator match)"
    else:
        how = "it reuses a confirmed identifier (an exact indicator match)"
    learned = (
        f", which memory on learned from analyst feed item {show.feed_id} on {D.fmt_ts(show.learned_at)}"
        if show.feed_id and show.learned_at
        else ""
    )
    return (
        f"{RECOGNISED} **Attack pattern remembered.** Memory on recognised {case_id} on {account} as "
        f"confirmed {show.pattern_id}{learned}: {how}. It counted the pattern at {D.fmt_ts(show.recall.ts)} "
        f"and gave a {D.ACTION_NAMES[show.flag.action]} at {D.fmt_ts(show.flag.ts)}.{recall_text(show)}"
    )


def showcase_link(show: D.Showcase) -> str | None:
    """Evaluator's view of the same recognition: which confirmed campaign the pattern came from and
    how the two campaigns' crews and ring relate. A shared ring is not the same attacker. Only an
    indicator match across two crews of one ring is said to be infrastructure the crews share."""
    if show.source is None:
        return None
    src, c = show.source, show.campaign
    shared_ring = c.ring_id is not None and c.ring_id == src.ring_id and c.crew != src.crew
    ring = (
        " The matched identifier is infrastructure that the ring's crews share."
        if shared_ring and show.how == "indicator"
        else ""
    )
    return (
        f"Evaluator's view (labels, after the run): {show.pattern_id} came from {src.campaign_id} "
        f"({src.playbook_name}, wave 1); the recognised case belongs to {c.campaign_id} "
        f"({c.playbook_name}, wave {c.wave}). {D.crew_relation(c, src)}.{ring}"
    )


def recognised_cases(run: D.Run) -> dict[str, tuple[tuple[str, str], ...]]:
    """Case id -> the (pattern id, how) pairs its updates counted, in first-counted order."""
    found: dict[str, dict[tuple[str, str], None]] = {}
    for t in run.traces:
        for m in t["guard"]["pattern_matches"]:
            found.setdefault(t["case_id"], {})[(m["pattern_id"], m["how"])] = None
    return {case: tuple(pairs) for case, pairs in found.items()}


def recognised_label(pairs: Sequence[tuple[str, str]]) -> str:
    """The queue's cell: ``🧠 pattern-1 (exact indicator)``, or empty when nothing was recognised."""
    if not pairs:
        return ""
    by_pattern: dict[str, list[str]] = {}
    for pattern_id, how in pairs:
        by_pattern.setdefault(pattern_id, []).append(HOW_NAMES.get(how, how))
    return f"{RECOGNISED} " + ", ".join(f"{p} ({', '.join(h)})" for p, h in by_pattern.items())


def pattern_sources(demo: D.Demo, pairs: Sequence[tuple[str, str]]) -> str:
    """Evaluator's view of the queue: the confirmed wave-1 campaign behind each recognised pattern,
    with its crew and ring."""
    out = []
    for pattern_id in dict.fromkeys(p for p, _ in pairs):
        source = D.source_campaign(demo, pattern_id)
        if source is None:
            continue
        ring = f", ring {source.ring_id}" if source.ring_id else ""
        out.append(f"{pattern_id} ← {source.campaign_id} (crew {source.crew}{ring})")
    return "; ".join(out)


def case_label(case_id: str, item: D.QueueItem | None, pairs: Sequence[tuple[str, str]]) -> str:
    """A case in the Meko context picker: id, account, most severe action and any recognition."""
    if item is None:
        return case_id
    label = f"{case_id} · {item.account_id} · {D.ACTION_NAMES[item.status]}"
    patterns = ", ".join(dict.fromkeys(p for p, _ in pairs))
    return f"{label} · {RECOGNISED} {patterns}" if patterns else label


def short_signals(signals: Sequence[str], keep: int = 2) -> str:
    """A case's signals for a table cell: the first ``keep`` in words, and how many more there are."""
    words = "; ".join(D.signal_phrase(s) for s in signals[:keep])
    return f"{words}; and {len(signals) - keep} more" if len(signals) > keep else words


def all_signals(item: D.QueueItem) -> str:
    """Every signal of the case opened from the queue, whose table names only the first few."""
    if not item.signals:
        return f"{item.case_id} has no signals."
    words = "; ".join(D.signal_phrase(s) for s in item.signals)
    return f"**{D.plural(len(item.signals), 'signal')} in {item.case_id}:** {words}."


def accepted_text(accepted: int, recalled: int) -> str:
    """The first line under "Memories used": how much of what came back counted."""
    if not accepted and recalled == 1:
        return "Code did not accept the one recalled memory."
    if not accepted:
        return f"Code accepted none of the {D.plural(recalled, 'recalled memory', 'recalled memories')}."
    return f"Code accepted {accepted} of {D.plural(recalled, 'recalled memory', 'recalled memories')}."


def in_process_text(pairs: Sequence[tuple[str, str]]) -> str:
    """Why a case can count a pattern although no recalled memory was accepted in it."""
    exact = ", ".join(dict.fromkeys(p for p, how in pairs if how == "indicator"))
    return (
        f" ({exact} matched by an exact identifier, looked up in process, not by a recall)" if exact else ""
    )


def listed_text(count: int, best: float | None) -> str:
    """The title of the fold with the recalled signals that code did not verify."""
    score = "" if best is None else f" (best search score {best:.3f})"
    return f"{D.plural(count, 'recalled signal')} listed only{score}: not verified, no effect on the score"


def verification_text(learned: D.Learning) -> str:
    """How much of what the searches returned counted, for both kinds of memory."""
    signals, accepted = sum(learned.recalls_by_writer.values()), sum(learned.accepted_by_writer.values())
    patterns = learned.candidates_verified + learned.candidates_rejected
    return (
        f"Code accepted {accepted} of {signals} signal recalls as a corroboration and "
        f"{learned.candidates_verified} of {patterns} pattern candidates. Memory is checked before it is "
        "trusted: most of what a search returns changes nothing."
    )


def update_counts(reads: int, accepted: int, written: int) -> str:
    """The fold title's summary of one case update's memory traffic."""
    wrote = f"{D.plural(written, 'memory', 'memories')} written"
    return f"{D.plural(reads, 'memory read')}, {accepted} accepted by code, {wrote}"


def playbook_origin(source: str, arm: str, score: float | None) -> str:
    """Where a case update's playbook section came from, true to what the arm does. Only a passage that
    a search returned has a search score; a section ranked in process has a ranking score."""
    if source == "meko":
        found = "" if score is None else f", search score {score:.3f}"
        return f"A passage of Meko's knowledge base returned by this update's own pattern search{found}."
    ranked = "" if score is None else f" (ranking score {score:.3f})"
    why = (
        "memory off makes no pattern search"
        if arm == D.OFF
        else "this update's own pattern search returned no playbook passage"
    )
    return f"The best-ranked section of the local playbook files{ranked}: {why}."


def queue_index(run: D.Run) -> Mapping[str, D.QueueItem]:
    return {item.case_id: item for item in D.analyst_queue(run)}


def case_section_note(arm: str) -> str:
    """The legend over a case's updates in the Meko context, true to what the chosen arm does."""
    if arm == D.OFF:
        return (
            "Memory off makes no Meko call: its case updates read no memory, write none and log no "
            "conversation turn."
        )
    return (
        "Each case update is logged as one conversation turn. An update with signals in its window "
        "also reads memory (searches in Meko, then verification by code), and an update whose event "
        "raised signals writes them as memories."
    )
