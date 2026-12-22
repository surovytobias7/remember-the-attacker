"""View models for the demo's "Meko context" tab: what each case read from and wrote to Meko, and
how the run used each Meko feature.

Pure Python, like ``rta.ui.data``: nothing here imports Streamlit or Plotly. The trace parsing is
``rta.detect.walkthrough``'s (``load_run``, ``derive``, the verdict wording), so the demo and
``rta walkthrough`` tell the same story from the same files.

**FakeMeko replays.** The demo's replays run on FakeMeko, an in-process stand-in that answers the
same tools as Meko. Every count here is what the gateway sent to FakeMeko in a replay, never a
live Meko result; the app says so above the tab.

**Two views, kept apart.** A case's Meko context is the detector's view (``trace.jsonl``,
``decisions.jsonl``, the events and the analyst feed). The evaluator's verdict on a case stays in
``rta.ui.data.queue_truth``, which the app shows under its own heading.

**Wave 3 is held out.** ``rta.detect.walkthrough.load_run`` drops wave 3 as ``rta.ui.data`` does,
and every count is taken from the shown traces, except these from ``summary.json``: the confirmed
patterns, one per item of its analyst-feed log (``stats.feed_items``, wave-1 confirmations, read
by ``load_run`` as the pattern-to-feed map), the uploads: the playbooks, made once before the
first event, and the pattern cards, one per confirmation (``rta.ui.learning``), and the checks of the
open retrieval gaps, made at each confirmation (``rta.ui.gaps``). Its whole-month counts (writes,
recalls, turns, explained updates) reach into wave 3, so they are never shown.
"""

from __future__ import annotations

import dataclasses
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from rta.detect import walkthrough as W
from rta.detect.features import behaviour
from rta.detect.pattern_cards import CURATOR
from rta.ui.data import (
    ARMS,
    CHANNELS,
    OFF,
    ON,
    DemoDataError,
    PlaybookView,
    parse_ts,
    playbook_view,
    plural,
    run_directory,
    stale_reason,
)
from rta.ui.gaps import GapsView, load_gaps, update_text
from rta.ui.learning import CardRef, CardView, card_refs, load_cards

DECIDER = "rta-decider"
SIGNALS, PATTERNS = "signals", "patterns"
FAKE_MEKO_NOTE = (
    "FakeMeko replay: every figure on this tab is what the Meko gateway sent to FakeMeko, an "
    "in-process stand-in that answers the same tools as Meko, in a replay of a development world "
    "(waves 1 and 2). No live Meko call was made, so none of this is a live result."
)
NO_ARTIFACT = (
    "none: memory is off in this arm, so no Meko call stores the case file; its sha256 is kept in "
    "the trace line only"
)
WALKTHROUGH_NOTE = (
    "> **Development-world illustration from `rta demo`.** Rules agents on FakeMeko (no live Meko "
    "call) at the default cutoff. Development worlds are the pilot's; nothing here is a reported "
    "result."
)


def agent_of(channel: str) -> str:
    """The Meko agent id of a channel agent's gateway (``rta.detect.run`` names them so)."""
    return f"rta-{channel}"


# ----- loading -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class MekoRun:
    """One arm's replay as ``rta.detect.walkthrough`` reads it, with its re-derived features."""

    arm: str
    run: W.Run
    derived: W.Derived
    uploads: tuple[tuple[str, str], ...]  # (playbook id, upload state), made before the first event
    sections: int  # playbook sections uploaded
    cards: tuple[CardView, ...] = ()  # the pattern cards, with memory on
    gaps: GapsView = dataclasses.field(default_factory=GapsView)  # the retrieval gaps, with memory on

    @property
    def last(self) -> datetime:
        """The time of the last shown event."""
        return parse_ts(max(e["ts"] for e in self.run.event_by_id.values()))


def _shown_only(run: W.Run) -> W.Run:
    """``run`` without the events that come after its last shown event. Features are derived in
    replay order, so no later event changes what is derived for a shown one; leaving them out keeps
    held-out events (wave 3) from being read at all."""
    if not run.event_by_id:
        return run
    last = max((e["ts"], e["event_id"]) for e in run.event_by_id.values())
    kept = [e for e in run.all_events if (e["ts"], e["event_id"]) <= last]
    return dataclasses.replace(run, all_events=kept)


def load_meko(runs: Path, seed: int) -> dict[str, MekoRun]:
    """Both arms' replays, refused unless each is complete and current (as ``load_demo`` does)."""
    out = {}
    for arm in ARMS:
        directory = run_directory(runs, seed, arm)
        reason = stale_reason(directory, seed, arm)
        if reason is not None:
            raise DemoDataError(f"{reason} in {runs}; run `rta demo` (with --refresh if it exists)")
        try:
            run = _shown_only(W.load_run(directory))
            derived = W.derive(run)
        except W.WalkthroughError as exc:
            raise DemoDataError(str(exc)) from exc
        if run.memory != arm:
            raise DemoDataError(f"{directory.name} is not the {arm} run of world {seed}")
        stats = json.loads((directory / "summary.json").read_text("utf-8"))["stats"]
        books = stats.get("playbooks") or {}
        uploads = tuple((str(u["playbook_id"]), str(u["state"])) for u in books.get("uploaded", ()))
        sections = int(books.get("sections", 0)) if uploads else 0
        cards, gaps = load_cards(run, stats), load_gaps(run, stats)
        out[arm] = MekoRun(arm, run, derived, uploads, sections, cards, gaps)
    return out


# ----- one case's Meko context ---------------------------------------------------------------------


@dataclass(frozen=True)
class Hit:
    memory_id: str
    score: float | None  # recorded only: code verification decides, never a score
    accepted: bool
    source: str  # who wrote the signal, or the pattern and the feed item it came from
    verdict: str


@dataclass(frozen=True)
class Read:
    tool: str  # memory_search or context_search
    datapack: str
    agent: str
    query: str
    hits: tuple[Hit, ...]
    empty: str  # what an empty hit list means


@dataclass(frozen=True)
class Written:
    memory_id: str
    agent: str
    channel: str
    datapack: str


@dataclass(frozen=True)
class UpdateContext:
    event_id: str
    ts: str
    score: int
    action: str
    reads: tuple[Read, ...]
    no_read: str | None  # why the update read nothing, if it did not
    playbook: PlaybookView | None
    written: tuple[Written, ...]
    turn_id: str | None
    artifacts: tuple[str, ...]
    case_file_sha256: str | None  # the case file's id, also in the decision turn's metadata
    cards: tuple[CardRef, ...] = ()  # the pattern cards the update's trace and turn name
    gap: str | None = None  # why no confirmed pattern explains it, if it was flagged without one


@dataclass(frozen=True)
class CaseContext:
    arm: str
    run_id: str
    case_id: str
    account_id: str
    updates: tuple[UpdateContext, ...]

    @property
    def turn_ids(self) -> tuple[str, ...]:
        return tuple(u.turn_id for u in self.updates if u.turn_id)

    @property
    def artifacts(self) -> tuple[str, ...]:
        return tuple(a for u in self.updates for a in u.artifacts)

    @property
    def accepted(self) -> tuple[Hit, ...]:
        return tuple(h for u in self.updates for r in u.reads for h in r.hits if h.accepted)


def split_hits(read: Read) -> tuple[tuple[Hit, ...], tuple[Hit, ...]]:
    """What the case section shows of a read: the hits code accepted and then the pattern candidates it
    rejected, and apart from them the recalled signals it only listed."""
    accepted = tuple(h for h in read.hits if h.accepted)
    others = tuple(h for h in read.hits if not h.accepted)
    return (accepted, others) if read.datapack == SIGNALS else ((*accepted, *others), ())


def accepted_first(reads: Sequence[Read]) -> list[Read]:
    """An update's reads with the ones that brought an accepted hit first."""
    return sorted(reads, key=lambda r: not any(h.accepted for h in r.hits))


def accepted_text(context: CaseContext) -> str:
    """How many recalled memories code accepted in the case. A pattern accepted again at a later update is
    one memory, not two."""
    memories = len({h.memory_id for h in context.accepted})
    at = sum(any(h.accepted for r in u.reads for h in r.hits) for u in context.updates)
    text = f"{plural(memories, 'recalled memory', 'recalled memories')} accepted by code verification"
    return f"{text}, at {plural(at, 'update')}" if memories else text


def _pattern_source(run: W.Run, pattern_id: str | None) -> str:
    if pattern_id is None:
        return "no pattern this run learned"
    feed_id = run.pattern_feed.get(pattern_id)
    return f"{pattern_id} (from {feed_id})" if feed_id else pattern_id


def update_context(meko: MekoRun, trace: Mapping[str, Any]) -> UpdateContext:
    run, event_id = meko.run, trace["event_id"]
    reads: list[Read] = []
    no_read = None
    window = meko.derived.window[event_id]
    if run.memory == OFF:
        no_read = "memory is off in this arm, so no Meko call is made"
    elif not window:
        no_read = "no signal name in the case window, so no search (an exact indicator alone)"
    else:
        query = behaviour(window)
        used = trace["memories_used"]
        reads.append(
            Read(
                "memory_search", SIGNALS, DECIDER, query,
                tuple(
                    Hit(u["memory_id"], u.get("score"), bool(u.get("verified")),
                        W._who_wrote(run, u["memory_id"]), W._signal_verdict(u))
                    for u in used if u["pack"] == SIGNALS
                ),
                "no hit from another case (the case's own signals are dropped before the trace)",
            )
        )  # fmt: skip
        if run.memory == PATTERNS:
            reads.append(
                Read(
                    "context_search", PATTERNS, DECIDER, query,
                    tuple(
                        Hit(u["memory_id"], u.get("score"), bool(u.get("verified")),
                            _pattern_source(run, u.get("pattern_id")), W._pattern_verdict(u))
                        for u in used if u["pack"] == PATTERNS
                    ),
                    "no pattern candidate returned",
                )
            )  # fmt: skip
    channel = run.event_by_id[event_id]["channel"]
    return UpdateContext(
        event_id=event_id,
        ts=trace["ts"],
        score=int(trace["score"]),
        action=trace["action"],
        reads=tuple(reads),
        no_read=no_read,
        playbook=playbook_view(trace.get("playbook")),
        written=tuple(Written(m, agent_of(channel), channel, SIGNALS) for m in trace["memories_written"]),
        turn_id=trace.get("turn_message_id"),
        artifacts=_artifacts(trace),
        case_file_sha256=(trace.get("case_file") or {}).get("sha256"),
        cards=card_refs(trace),
        gap=update_text(trace["retrieval_gap"]) if trace.get("retrieval_gap") else None,
    )


def _artifacts(trace: Mapping[str, Any]) -> tuple[str, ...]:
    """The case-file artifact an update stored (``rta.detect.meko_trace``), if any."""
    artifact_id = (trace.get("case_file") or {}).get("artifact_id")
    return (str(artifact_id),) if artifact_id else ()


def case_context(meko: MekoRun, case_id: str) -> CaseContext:
    """Every update of one case with its Meko reads and writes, in replay order."""
    run = meko.run
    rows = run.case_decisions(case_id)
    if not rows:
        raise KeyError(case_id)
    updates = tuple(
        update_context(meko, run.trace_by_event[d["event_id"]])
        for d in rows
        if d["event_id"] in run.trace_by_event
    )
    return CaseContext(meko.arm, run.run_id, case_id, rows[0]["account_id"], updates)


def case_ids(meko: MekoRun) -> list[str]:
    """The arm's cases with at least one update, in the order they opened."""
    return list(dict.fromkeys(t["case_id"] for t in meko.run.traces))


def first_flag_case(meko: MekoRun, event_ids: Sequence[str]) -> str | None:
    """The case of the arm's first hold or block among ``event_ids`` (the showcase's flag)."""
    for event_id in event_ids:
        d = meko.run.decision_by_event.get(event_id)
        if d is not None and d["case_id"] and d["action"] in W.FLAGS:
            return str(d["case_id"])
    return None


# ----- how the run used Meko -----------------------------------------------------------------------


@dataclass(frozen=True)
class FeatureUse:
    """One Meko feature and what one arm did with it in the shown period."""

    feature: str
    tools: str
    datapack: str
    count: int
    unit: str
    detail: str


@dataclass(frozen=True)
class Access:
    """What one Meko agent read from or wrote to one datapack (or its knowledge base)."""

    agent: str
    datapack: str
    operation: str
    tool: str
    count: int


@dataclass(frozen=True)
class MekoUsage:
    arm: str
    run_id: str
    features: tuple[FeatureUse, ...]
    access: tuple[Access, ...]

    def calls(self) -> dict[str, int]:
        """Meko calls per tool (summed over agents and datapacks)."""
        out: Counter[str] = Counter()
        for a in self.access:
            out[a.tool] += a.count
        return dict(out)


TOOLS = (
    "memory_add",
    "memory_search",
    "context_search",
    "conversation_create",
    "conversation_add_message",
    "knowledgebase_upload_document",
    "knowledgebase_document_status",
    "selflearning_query_log",
    "selflearning_verify",
    "artifact_put",
    "track_token_usage",
)


def usage(meko: MekoRun) -> MekoUsage:
    """Counts per Meko feature and per agent and datapack, from the shown traces (waves 1-2)."""
    run, traces = meko.run, meko.run.traces
    on = run.memory != OFF
    searches = sum(1 for t in traces if on and meko.derived.window[t["event_id"]])
    writes = Counter(run.event_by_id[t["event_id"]]["channel"] for t in traces for _ in t["memories_written"])
    used = [u for t in traces for u in t["memories_used"]]
    signal_hits = [u for u in used if u["pack"] == SIGNALS]
    candidates = [u for u in used if u["pack"] == PATTERNS]
    corroborated = sum(1 for t in traces if t.get("corroboration"))
    counted = sum(1 for t in traces if t["guard"]["pattern_matches"])
    patterns = len(run.pattern_feed) if run.memory == PATTERNS else 0
    context = searches if run.memory == PATTERNS else 0
    explained = Counter(str((t.get("playbook") or {}).get("source", "none")) for t in traces)
    uploaded = sum(1 for _, state in meko.uploads if state == "completed")
    cards = [c for c in meko.cards if c.stored]
    named = sum(1 for t in traces if t.get("pattern_cards"))
    turns = sum(1 for t in traces if t.get("turn_message_id"))
    artifacts = sum(len(_artifacts(t)) for t in traces)
    hashed = sum(1 for t in traces if (t.get("case_file") or {}).get("sha256"))
    tokens = Counter[str]()
    for t in traces:
        tokens.update(t.get("token_records") or {})
    access: list[Access] = []
    kb = f"{PATTERNS} (knowledge base)"
    if on:
        access += [
            Access(agent_of(c), SIGNALS, "write", "memory_add", writes[c]) for c in CHANNELS
        ]  # fmt: skip
        access.append(Access(DECIDER, SIGNALS, "read", "memory_search", searches))
        access.append(Access(DECIDER, SIGNALS, "write", "conversation_add_message", turns))
        access.append(Access(DECIDER, SIGNALS, "write", "artifact_put", artifacts))
        access += [
            Access(agent_of(c), SIGNALS, "write", "track_token_usage", tokens[c])
            for c in CHANNELS
            if tokens[c]
        ]
        if run.memory == PATTERNS:
            access.append(Access(DECIDER, PATTERNS, "write", "memory_add", patterns))
            access.append(Access(DECIDER, PATTERNS, "read", "context_search", context))
        if uploaded:
            access.append(Access(DECIDER, kb, "write", "knowledgebase_upload_document", uploaded))
            # One indexing check per upload: FakeMeko reports a document indexed at the first poll.
            access.append(Access(DECIDER, kb, "read", "knowledgebase_document_status", uploaded))
        if cards:  # a gateway of their own, and one indexing check each too
            curator = agent_of(CURATOR)
            access.append(Access(curator, kb, "write", "knowledgebase_upload_document", len(cards)))
            access.append(Access(curator, kb, "read", "knowledgebase_document_status", len(cards)))
        if meko.gaps.lookups:  # the curator's too: each gap's search in the log, and each check's replays
            curator, checks = agent_of(CURATOR), meko.gaps.resolutions
            verdicts = sum(1 for r in checks if r["meko"]["state"] == "replayed")
            access.append(Access(curator, PATTERNS, "read", "selflearning_query_log", meko.gaps.lookups))
            access.append(Access(curator, PATTERNS, "read", "context_search", len(checks)))
            access.append(Access(curator, PATTERNS, "read", "selflearning_verify", verdicts))
    # The gateway opens one conversation per agent and datapack, at that agent's first call there
    # (the knowledge base belongs to the patterns datapack). FakeMeko, whose calls these are, never
    # loses a conversation, so none is opened in place of another.
    opened = sorted({(a.agent, a.datapack.removesuffix(" (knowledge base)")) for a in access if a.count})
    access += [Access(agent, pack, "open", "conversation_create", 1) for agent, pack in opened]
    off = "memory is off in this arm: no Meko call"
    features = (
        FeatureUse(
            "Shared memory (signals datapack)", "memory_add, memory_search", SIGNALS,
            sum(writes.values()), "signals written",
            f"{searches} behaviour searches by the decider; {len(signal_hits)} hits from other cases "
            f"listed, {sum(1 for u in signal_hits if u.get('verified'))} accepted by code as a "
            f"corroboration; {corroborated} case updates kept a corroboration" if on else off,
        ),
        FeatureUse(
            "Confirmed-pattern memory (patterns datapack)", "memory_add, context_search", PATTERNS,
            patterns, "patterns written from the analyst feed",
            f"{context} pattern searches; {len(candidates)} candidates returned, "
            f"{sum(1 for u in candidates if u.get('verified'))} verified by code against the case's "
            f"steps; {counted} case updates counted a confirmed pattern (by indicator or behaviour)"
            if run.memory == PATTERNS else off,
        ),
        FeatureUse(
            "Knowledge base (fraud playbooks)", "knowledgebase_upload_document, context_search",
            f"{PATTERNS} (knowledge base)", uploaded, "playbooks uploaded",
            f"{meko.sections} sections, each upload checked once for its indexing state; "
            f"{explained['meko']} case updates explained by a passage of "
            "their own pattern search (explanation only, changes no decision)"
            + (f"; {explained['local']} by a section ranked on this machine, where that search returned "
               "no playbook passage" if explained["local"] else "")
            if uploaded else
            f"no upload in this arm; {explained['local']} case updates explained by a playbook "
            "section ranked on this machine (no Meko call)",
        ),
        FeatureUse(
            "Knowledge base (pattern cards)", "knowledgebase_upload_document", f"{PATTERNS} (knowledge base)",
            len(cards), "pattern cards written",
            "one card per confirmed pattern, written by code and uploaded by the curator when the "
            f"analyst confirms an attack; {named} case updates name the card of a pattern they counted "
            "(explanation only, changes no decision)" if run.memory == PATTERNS else off,
        ),
        FeatureUse(
            "Self-learning (retrieval gaps)", "selflearning_query_log, selflearning_verify", PATTERNS,
            len(meko.gaps.gaps), "retrieval gaps",
            "cases stepped up, held or blocked with no confirmed pattern behind them; "
            f"{meko.gaps.lookups} unexplained searches looked up in Meko's search log, "
            f"{len(meko.gaps.resolutions)} asked again and replayed by Meko after a confirmation. Code "
            "decides what closes a gap; Meko's verdict is shown, not used (explanation only, changes no "
            "decision)" if run.memory == PATTERNS else off,
        ),
        FeatureUse(
            "Conversations as decision traces", "conversation_add_message", SIGNALS, turns,
            "decision turns",
            "one turn per case update in the decider's conversation: ids, signal names, score and "
            f"guard verdict, never customer text; {len(opened)} conversations opened, one per agent "
            "and datapack" if on else off,
        ),
        FeatureUse(
            "Artifacts (case files)", "artifact_put", SIGNALS, artifacts, "case files stored",
            "one content-addressed case file per case update (ids, signal names, score, action and "
            "guard verdict, never customer text), stored by the decider; its sha256 is in the "
            "decision turn's metadata, so the turn and the artifact link up"
            if on else f"{NO_ARTIFACT} ({hashed} case files hashed)",
        ),
        FeatureUse(
            "Token-usage tracking", "track_token_usage", SIGNALS, sum(tokens.values()), "token records",
            "each model call's input and output tokens, sent by the calling agent and kept in the "
            "run's statistics"
            if sum(tokens.values()) else
            "rules agents call no model, so there are no tokens to track; with model agents each "
            "call's counts go to track_token_usage" + ("" if on else " (memory off: kept locally only)"),
        ),
    )  # fmt: skip
    return MekoUsage(meko.arm, run.run_id, features, tuple(access))


# ----- the showcase walkthroughs -------------------------------------------------------------------


def showcase_walkthroughs(runs: Mapping[str, MekoRun]) -> str:
    """``rta walkthrough --pick showcase`` over both replays (memory on is the primary run, memory
    off its comparison), as Markdown. Each walkthrough starts with the evaluator's short table and
    ends with the evaluator's view, both under headings of their own."""
    loaded = [runs[ON].run, runs[OFF].run]
    return W.render(loaded, W.pick_showcase(loaded), note=WALKTHROUGH_NOTE)


def walkthrough_filename(seed: int) -> str:
    return f"walkthroughs-demo-seed-{seed}.md"
