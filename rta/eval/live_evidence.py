"""What the two live tuning runs of arm C show, next to the same worlds on FakeMeko (docs/live-evidence.md).

It reads four saved runs (worlds 0 and 1, each on live Meko and on FakeMeko) and counts. It makes no Meko
call and no model call, and it runs no arm. The tuning worlds were used to fit the cutoffs, so nothing here
is a result of the study.

**The runs are checked first** (``read_pair``). ``rta.eval.agreement.check_pair`` checks each pair at the
cutoff that the runs recorded. Two things differ from ``rta agreement``, which refuses these pairs:

- The tuning runs recorded the default cutoff, because τ was fitted from them afterwards. Nothing in a run
  depends on the cutoff but the action (protocol, "One replay serves every cutoff"), so ``actions`` reads
  every action again at τ, from the saved scores and guards.
- The FakeMeko runs are replays from their own stored model answers.

**The questions are rebuilt, not guessed** (``retrace``). A trace holds what a search returned, but not what
was asked, nor what the stored memories say. So the arm's own memory code (``SharedMemory``) goes over the
world's events again, with a gateway that calls nothing (``_Tape``): it notes the text of every question and
memory, and answers with the hits in the trace. The verdicts that the code then gives must be the ones in
the trace, for every recalled memory of every case update; otherwise the run is refused.

**Agreement** (``agreement``): the share of events with the same action, and of case updates that accepted
the same recalled patterns. The model answered afresh in each run, so a different action may come from the
model or from Meko. ``_swapped`` separates them: FakeMeko's run keeps its own model answers and gets live
Meko's evidence (the recalled patterns and signals that code accepted), and the other way round. An action
that changes then is Meko's doing. What the model was asked is the same in both runs when the case's matched
patterns are, for the rest of it comes from the world's events; ``updates_same_input`` counts that.

**Repeated questions**, for yugabyte/meko#588. A question is the text of a search. It is repeated when an
earlier case update of the run searched with the same text.

- ``questions``, ``new_pattern``: the repeated questions for which a pattern was stored since the question was
  last asked, and those of them whose pattern search returned it.
- ``questions``, ``new_signal``: the repeated questions for which a signal of another case was stored since
  then, and those whose signals search returned at least one such signal. Not every new signal should come
  back: most fit the question less well than older ones. (A trace leaves out the hits of the case's own
  signals.) ``fresh`` is the strict count.
- ``fresh``: live Meko gives the same question and the same memory text the same score in every search
  (``score_spread`` is the largest difference). So the score that a stored signal would get is known when
  *another* search with the same question returned a signal with the same text. A signal **belongs in the
  answer** when that score is above the lowest score in the answer (by more than ``MARGIN``, so a tie decides
  nothing), and every place of the answer is taken by another case's signal. ``every_search`` counts every
  such case (one search, one stored signal) and those in which the signal was returned, ``new_signal`` the
  cases in which it was stored since the question was last asked. A new signal whose text no other search
  with that question returned cannot be judged, and is not counted. The minutes are the real time between
  the two askings, from the run's log of its calls.
- ``questions``, ``every_word``: the questions for which a signal of another case was stored that holds every
  word of the question, and those whose search returned at least one of these; apart for questions asked for
  the first time in the run. ``newer_in_answer`` counts those whose answer left out such a signal and held one
  that was stored after it, ``full_answers`` those whose places are all taken by other cases' signals.
  ``pairs`` counts the single (question, signal) pairs, and ``nearly_pairs`` those in which the signal holds
  at least 90% of the words but not all.
- ``pattern_scores``: the search scores of the patterns, for each different pair of a question and a pattern:
  the pairs in which the pattern holds every word of the question, and the others. The patterns datapack
  holds at most as many patterns as a search returns, so here nothing is left out by its rank.

A word is a run of letters and digits (with inner hyphens, dots and underscores), as in FakeMeko's ranking.

**What the points did** (``points``): the live runs' case updates that would have had another action at τ
without some of the points for memory, with the model's answers held. ``recalled`` takes away the points for
recalled memories only, ``identifier`` those for exact identifiers only, each from the full score. ``either``
lists the updates that change only without both, so where one kind alone is enough. The attacks of wave 3 are
left out, as everywhere on a tuning world.

**One trace** (``shown_case``): two updates of one case, with the memories that live Meko returned. Meko's
memory ids are replaced by labels; the ids of the account, the datapacks, the conversation and the turn are
left out. ``report`` refuses to hold any of these ids, or anything of the shapes in ``PRIVATE``.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

from rta.detect.agents import Observation
from rta.detect.behaviour import MIN_CHANNELS, MIN_STEPS, Step, match, steps
from rta.detect.features import PHRASES, Features, epoch
from rta.detect.feed import feed_from_campaigns
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pipeline import action_for
from rta.eval.agreement import ACTIONS, AgreementError, Run, check_pair, decision_agreement, read_run
from rta.eval.arms import arm_by_name
from rta.eval.evidence import _score
from rta.eval.live_retrieval import live_retrieval
from rta.memory.gateway import MemoryHit, Recall
from rta.world import TUNING_SEEDS, WorldData, generate

# The two live runs that count (docs/tuning-results.md), under live-runs/.
LIVE_RUNS = {
    0: "seed-0-memory-patterns-model-20261216T040459Z-924c45",
    1: "seed-1-memory-patterns-model-20261216T082353Z-223249",
}
NEARLY = 0.9  # of the question's words, but not all
MARGIN = 0.005  # two scores closer than this are a tie (one text's scores differ by less than 0.001)
SOON = 5  # minutes
WORD = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")
# Nothing of these shapes may be in the published file: Meko's ids, account ids, addresses, home paths.
PRIVATE = {
    "a Meko id": re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I),
    "an account id": re.compile(r"\bC\d{4}\b"),
    "an email address": re.compile(r"[\w.+-]+@[\w-]+\.\w+"),
    "a path": re.compile(r"/(?:home|work|Users|root|tmp)/|[A-Za-z]:\\\\"),
    "a datapack, conversation, agent or turn": re.compile(
        r"datapack_id|conversation_id|turn_message|rta-(?:decider|login|device|transaction|support)|memory_id"
    ),
}


class LiveEvidenceError(ValueError):
    """The runs cannot be counted: they are not a checked pair, or a trace is not what the code gives."""


@dataclass(frozen=True)
class Shown:
    """The case whose trace is published, and its updates."""

    seed: int
    case_id: str
    events: tuple[str, ...]


# Chosen by hand from the cases of waves 1 and 2 in which code accepted a recalled pattern and no exact
# identifier matched: the update before the first acceptance, and that one.
SHOWN = Shown(0, "case-0038", ("ev-01364", "ev-01368"))


@dataclass(frozen=True)
class Signal:
    """One signal memory that the run stored."""

    memory_id: str
    case_id: str
    text: str


@dataclass(frozen=True)
class Asked:
    """One case update's search: the question, and what was stored when it was asked."""

    trace: Mapping[str, Any]
    question: str | None  # None: no signal name in the window, so nothing was asked
    limit: int
    signals: int  # how many of the run's signals were stored by then
    patterns: int  # and how many of its patterns
    steps: tuple[Step, ...]  # the case's steps


@dataclass
class Retraced:
    asked: list[Asked] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)  # in the order they were stored
    patterns: list[tuple[str, str]] = field(default_factory=list)  # (pattern id, text), in that order
    steps: dict[str, tuple[Step, ...]] = field(default_factory=dict)  # each pattern's steps


@dataclass(frozen=True)
class Pair:
    """One world's checked runs."""

    seed: int
    world: WorldData
    fake: Run
    live: Run
    fake_retraced: Retraced
    live_retraced: Retraced
    asked_at: tuple[datetime, ...] | None  # when live Meko was asked, for each of the live run's questions


def words(text: str) -> frozenset[str]:
    return frozenset(WORD.findall(text.lower()))


# ----- reading -------------------------------------------------------------------------------------


class _Tape:
    """Stands in for the gateway while ``SharedMemory`` goes over the events again: it calls nothing, notes
    every text, and answers each search with the hits of the trace in hand."""

    def __init__(self, found: Retraced) -> None:
        self.found = found
        self.by_id: dict[str, Signal] = {}
        self.events: dict[str, str] = {}  # memory id -> the event it was written for
        self.trace: Mapping[str, Any] = {}
        self.to_write: list[str] = []
        self.question: str | None = None
        self.limit = 0

    def turn_to(self, trace: Mapping[str, Any]) -> None:
        self.trace, self.to_write = trace, list(trace["memories_written"])
        self.question, self.limit = None, 0

    async def write_pattern(self, key: str, text: str, metadata: Mapping[str, Any]) -> None:
        self.found.patterns.append((metadata["pattern_id"], text))

    async def write_signal(self, key: str, text: str, metadata: Mapping[str, Any]) -> str:
        if not self.to_write:
            raise LiveEvidenceError(f"{metadata['event_id']}: the trace lacks a memory that the code writes")
        memory_id = self.to_write.pop(0)
        self.by_id[memory_id] = signal = Signal(memory_id, metadata["case_id"], text)
        self.events[memory_id] = metadata["event_id"]
        self.found.signals.append(signal)
        return memory_id

    async def recall_behavior(self, query: str, limit: int) -> Recall:
        self.question, self.limit = query, limit
        hits = []
        for row in self._rows("signals"):
            signal = self.by_id.get(row["memory_id"])
            if signal is None:
                raise LiveEvidenceError(f"{self.trace['event_id']}: it recalled a signal the run never wrote")
            pointer = {"case_id": signal.case_id, "event_id": self.events[signal.memory_id]}
            hits.append(MemoryHit(signal.memory_id, signal.text, row["score"], pointer, "memory"))
        return Recall(tuple(hits))

    async def recall_pattern_candidates(self, query: str, limit: int) -> Recall:
        texts = dict(self.found.patterns)
        rows = [(row, row.get("pattern_id")) for row in self._rows("patterns")]
        return Recall(
            tuple(
                MemoryHit(row["memory_id"], texts.get(p, ""), row["score"], {"pattern_id": p}, "memory")
                for row, p in rows
            )
        )

    def _rows(self, pack: str) -> list[Mapping[str, Any]]:
        rows = [m for m in self.trace["memories_used"] if m["pack"] == pack]
        if len(rows) > self.limit:
            raise LiveEvidenceError(f"{self.trace['event_id']}: more hits than its search asked for")
        return rows


async def retrace(world: WorldData, traces: Sequence[Mapping[str, Any]]) -> Retraced:
    """What each case update of a run of arm C asked, and what was stored by then (module docstring)."""
    found = Retraced()
    tape = _Tape(found)
    memory = SharedMemory(MemoryMode.PATTERNS, {"decider": tape})  # type: ignore[dict-item]
    features, events = Features(world.accounts), {}
    feed = feed_from_campaigns(world.campaigns)
    by_event = {t["event_id"]: t for t in traces}
    others: dict[str, Any] = {}  # case id -> the strongest corroboration so far, as the pipeline keeps it
    for event in world.events:
        t, event_id = epoch(event["ts"]), event["event_id"]
        while feed and feed[0].confirmed_at < t:  # as Pipeline._deliver_feed
            await memory.learn(feed.pop(0), features, events)
        events[event_id] = event
        features.observe(event)
        trace = by_event.get(event_id)
        if trace is None:
            continue
        window = features.window(event["account_id"], t)
        case_id, case_steps = trace["case_id"], steps(window)
        memory.ledger.record(case_id, event["account_id"], case_steps)
        tape.turn_to(trace)
        stored = len(found.signals), len(found.patterns)
        names = {s.name for s in window}
        used, _, other = await memory.recall(case_id, event["account_id"], names, case_steps, t)
        if used != trace["memories_used"]:
            raise LiveEvidenceError(f"{event_id}: the code gives other verdicts on its recalled memories")
        if other is not None and (
            case_id not in others or other.other_steps > others[case_id]["matched_steps"]
        ):
            others[case_id] = {"evidence_ids": list(other.evidence_ids), "matched_steps": other.other_steps}
        if trace["corroboration"] != others.get(case_id):
            raise LiveEvidenceError(f"{event_id}: the code gives another corroboration")
        found.asked.append(Asked(trace, tape.question, tape.limit, *stored, case_steps))
        for raw in trace["observations"]:
            observation = Observation.model_validate(raw)
            if observation.channel == event["channel"] and event_id in observation.evidence_ids:
                await memory.write_signal(case_id, event_id, observation)
        if tape.to_write:
            raise LiveEvidenceError(f"{event_id}: the trace has a memory that the code does not write")
    if len(found.asked) != len(traces):
        raise LiveEvidenceError("a case update is not on an event of the world")
    found.steps = {p.pattern_id: p.steps for p in memory.patterns.values()}
    return found


async def read_pair(
    seed: int, fake_dir: Path, live_dir: Path, *, agents: str = "model", stand_in: bool = False
) -> Pair:
    """The two runs of world ``seed``, checked and retraced. ``stand_in`` and ``agents`` are for tests:
    a FakeMeko run in the live run's place."""
    from rta.detect.run import DEVELOPMENT_SEEDS

    if seed not in (DEVELOPMENT_SEEDS if stand_in else TUNING_SEEDS):
        raise LiveEvidenceError(f"world {seed} is refused: only the tuning worlds 0 and 1 are counted")
    fake, live = read_run(fake_dir, "FakeMeko"), read_run(live_dir, "live")
    cutoffs = [run.summary.get("cutoff") for run in (fake, live)]
    if not all(isinstance(c, int) for c in cutoffs):
        raise LiveEvidenceError(f"world {seed}: a run records no cutoff")
    try:
        check_pair(
            fake, live, arm=arm_by_name("C").with_agents(agents), seed=seed, tau_fake=cutoffs[0],
            tau_live=cutoffs[1], stand_in=stand_in, fake_from_stored_answers=True,
        )  # fmt: skip
    except AgreementError as exc:
        raise LiveEvidenceError(str(exc)) from None
    world = generate(seed)
    retraced = [await retrace(world, run.traces) for run in (fake, live)]
    updates = [[(t["event_id"], t["case_id"]) for t in run.traces] for run in (fake, live)]
    if updates[0] != updates[1]:
        raise LiveEvidenceError(f"world {seed}: the runs do not have the same case updates")
    asked_at = None if live.live is None or stand_in else _asked_at(live_dir, retraced[1])
    return Pair(seed, world, fake, live, *retraced, asked_at)


def _calls(live_dir: Path) -> list[tuple[str, datetime]]:
    """The answered calls to the patterns datapack in a live run's log, in order: (tool, sent at)."""
    lines = (live_dir / "meko-attempts.jsonl").read_text("utf-8").splitlines()
    return [
        (a["tool"], datetime.fromisoformat(a["sent_at"]))
        for a in map(json.loads, lines)
        if a["pack"] == "patterns" and a["outcome"] == "answered" and a["sent_at"]
    ]


def _asked_at(live_dir: Path, run: Retraced) -> tuple[datetime, ...]:
    """The time of each question's pattern search. The run's first search is its probe (docs/live-runs.md)."""
    sent = [at for tool, at in _calls(live_dir) if tool == "context_search"][1:]
    if len(sent) != sum(a.question is not None for a in run.asked):
        raise LiveEvidenceError(f"{live_dir.name}: its log does not have one pattern search per question")
    return tuple(sent)


# ----- agreement -----------------------------------------------------------------------------------


def actions(run: Run, tau: int, by_update: Mapping[str, tuple[int, bool]]) -> list[dict[str, Any]]:
    """Every decision's action at ``tau``, given each case update's score and guard. An event of a case that
    is no update takes those of the case's last update, and an event outside a case has its own score and
    never blocks (``check_pair`` has checked both)."""
    standing: dict[str, tuple[int, bool]] = {}
    out = []
    for d in run.decisions:
        case_id = d["case_id"]
        if d["agent_called"]:
            standing[case_id] = by_update[d["event_id"]]
        score, guard = standing[case_id] if case_id is not None else (d["score"], False)
        action = action_for(score, tau, guard_ok=guard, in_case=case_id is not None)
        out.append({"event_id": d["event_id"], "case_id": case_id, "score": score, "action": action})
    return out


def _saved(run: Run) -> dict[str, tuple[int, bool]]:
    return {t["event_id"]: (t["score"], t["guard"]["allows_block"]) for t in run.traces}


def _swapped(own: Run, other: Run) -> dict[str, tuple[int, bool]]:
    """The scores and guards of ``own``'s model answers with ``other``'s memory evidence."""
    return {
        a["event_id"]: _score({**a, "guard": b["guard"], "corroboration": b["corroboration"]})
        for a, b in zip(own.traces, other.traces, strict=True)
    }


def _accepted(trace: Mapping[str, Any]) -> frozenset[str]:
    rows = trace["memories_used"]
    return frozenset(m["pattern_id"] for m in rows if m["pack"] == "patterns" and m["verified"])


def _risks(trace: Mapping[str, Any]) -> list[int]:
    return [o["risk"] for o in trace["observations"]]


def agreement(pair: Pair, tau: int) -> dict[str, Any]:
    """One world's agreement (module docstring); ``differences`` lists the case updates that differ."""
    fake, live = actions(pair.fake, tau, _saved(pair.fake)), actions(pair.live, tau, _saved(pair.live))
    with_live_recall = actions(pair.fake, tau, _swapped(pair.fake, pair.live))
    with_fake_recall = actions(pair.live, tau, _swapped(pair.live, pair.fake))
    traces = list(zip(pair.fake.traces, pair.live.traces, strict=True))
    updates = {t["event_id"] for t in pair.fake.traces}
    decided = list(zip(fake, live, strict=True))
    same = {a["event_id"] for a, b in decided if a["action"] == b["action"]}
    in_a_case = {a["event_id"] for a in fake if a["case_id"] is not None}
    corroborated = Counter((bool(a["corroboration"]), bool(b["corroboration"])) for a, b in traces)
    return {
        "seed": pair.seed,
        **{k: v for k, v in decision_agreement(fake, live).items() if k != "agreement"},
        "in_a_case": len(in_a_case),
        "in_a_case_same": len(in_a_case & same),
        "updates": len(updates),
        "updates_same": len(updates & same),
        "updates_same_patterns": sum(_accepted(a) == _accepted(b) for a, b in traces),
        "updates_with_a_pattern": sum(bool(_accepted(b)) for _, b in traces),
        "updates_same_risks": sum(_risks(a) == _risks(b) for a, b in traces),
        "updates_same_input": sum(
            a["guard"]["pattern_matches"] == b["guard"]["pattern_matches"] for a, b in traces
        ),
        "fake_same_with_live_recall": decision_agreement(fake, with_live_recall)["same"],
        "live_same_with_fake_recall": decision_agreement(live, with_fake_recall)["same"],
        "corroborated": {
            "both": corroborated[True, True],
            "only_fake": corroborated[True, False],
            "only_live": corroborated[False, True],
            "neither": corroborated[False, False],
        },
        "differences": [
            {"event_id": a["event_id"], "fake": [a["score"], a["action"]], "live": [b["score"], b["action"]]}
            for a, b in decided
            if a["event_id"] in updates - same
        ],
    }


# ----- repeated questions --------------------------------------------------------------------------


def questions(run: Retraced) -> dict[str, Any]:
    """One run's counts on its questions (module docstring)."""
    out: dict[str, Any] = {
        "searches": 0, "different": 0, "repeated": 0, "repeated_with_another_limit": 0,
        "new_pattern": Counter(repeated=0, returned=0),
        "new_signal": Counter(repeated=0, returned=0),
        "every_word": Counter(
            questions=0, returned=0, first=0, first_returned=0, full_answers=0, newer_in_answer=0
        ),
        "pairs": Counter(pairs=0, returned=0),
        "nearly_pairs": Counter(pairs=0, returned=0),
        "every_word_scores": [],  # the scores of the memories that hold every word and came back
    }  # fmt: skip
    last: dict[str, Asked] = {}
    held = [words(s.text) for s in run.signals]
    for asked in run.asked:
        if asked.question is None:
            continue
        rows, case_id = asked.trace["memories_used"], asked.trace["case_id"]
        signals = {m["memory_id"]: m["score"] for m in rows if m["pack"] == "signals"}
        patterns = {m["pattern_id"] for m in rows if m["pack"] == "patterns"}
        before = last.get(asked.question)
        out["searches"] += 1
        if before is not None:
            out["repeated"] += 1
            out["repeated_with_another_limit"] += before.limit != asked.limit
            stored = {p for p, _ in run.patterns[before.patterns : asked.patterns]}
            newer = {s.memory_id for s in run.signals[before.signals : asked.signals] if s.case_id != case_id}
            out["new_pattern"].update(repeated=bool(stored), returned=bool(stored) and stored <= patterns)
            out["new_signal"].update(repeated=bool(newer), returned=bool(newer & signals.keys()))
        asks = words(asked.question)
        full = back = False
        left_out: list[int] = []  # the signals with every word that did not come back, oldest first
        for i, (signal, text) in enumerate(zip(run.signals[: asked.signals], held, strict=False)):
            if signal.case_id == case_id:
                continue
            share = len(asks & text) / len(asks)
            if share < NEARLY:
                continue
            kind = "pairs" if share == 1 else "nearly_pairs"
            out[kind].update(pairs=1, returned=signal.memory_id in signals)
            if share == 1:
                full = True
                if signal.memory_id in signals:
                    back = True
                    out["every_word_scores"].append(round(signals[signal.memory_id], 3))
                else:
                    left_out.append(i)
        if full:
            first = before is None
            later = {s.memory_id for s in run.signals[left_out[0] + 1 : asked.signals]} if left_out else set()
            out["every_word"].update(
                questions=1, returned=back, first=first, first_returned=first and back,
                full_answers=len(signals) == asked.limit, newer_in_answer=bool(later & signals.keys()),
            )  # fmt: skip
        last[asked.question] = asked
    out["different"] = len(last)
    return {k: dict(v) if isinstance(v, Counter) else v for k, v in out.items()}


def fresh(pairs: Sequence[Pair]) -> dict[str, Any]:
    """The live runs' strict count of what was new and belonged in the answer (module docstring)."""
    scores: dict[tuple[str, str], list[tuple[float, tuple[int, str]]]] = defaultdict(list)
    for pair in pairs:
        texts = {s.memory_id: s.text for s in pair.live_retraced.signals}
        for asked in pair.live_retraced.asked:
            search = (pair.seed, asked.trace["event_id"])
            for m in asked.trace["memories_used"]:
                if m["pack"] == "signals" and asked.question is not None:
                    scores[asked.question, texts[m["memory_id"]]].append((m["score"], search))
    every, new = Counter(signals=0, returned=0), Counter(signals=0, returned=0)
    minutes: dict[str, list[float]] = {"new_pattern": [], "new_signal": []}
    for pair in pairs:
        run, last = pair.live_retraced, {}
        questions_asked = [a for a in run.asked if a.question is not None]
        for i, asked in enumerate(questions_asked):
            search = (pair.seed, asked.trace["event_id"])
            answer = {
                m["memory_id"]: m["score"] for m in asked.trace["memories_used"] if m["pack"] == "signals"
            }
            before = last.get(asked.question)
            since = None
            if before is not None and pair.asked_at is not None:
                since = (pair.asked_at[i] - pair.asked_at[before]).total_seconds() / 60
            if before is not None and questions_asked[before].patterns < asked.patterns and since is not None:
                minutes["new_pattern"].append(since)
            last[asked.question] = i
            if len(answer) < asked.limit:  # a place may be taken by a signal of the case itself
                continue
            lowest = min(answer.values())
            for at, signal in enumerate(run.signals[: asked.signals]):
                known = [s for s, other in scores.get((asked.question, signal.text), []) if other != search]
                if signal.case_id == asked.trace["case_id"] or not known or median(known) <= lowest + MARGIN:
                    continue
                back = signal.memory_id in answer
                every.update(signals=1, returned=back)
                if before is not None and at >= questions_asked[before].signals:
                    new.update(signals=1, returned=back)
                    if since is not None:
                        minutes["new_signal"].append(since)
    spread = [max(s for s, _ in v) - min(s for s, _ in v) for v in scores.values()]
    return {
        "score_spread": round(max(spread, default=0.0), 4),
        "every_search": dict(every),
        "new_signal": dict(new),
        "minutes": {
            k: {"count": len(v), "median": round(median(v)), "within_5": sum(m <= SOON for m in v)}
            for k, v in minutes.items()
            if v
        },
    }


def pattern_scores(runs: Sequence[tuple[int, Retraced]]) -> dict[str, Any]:
    """The search scores of the different (question, pattern) pairs of these runs (world, run)."""
    scores: dict[tuple[int, str, str], float] = {}
    whole: dict[tuple[int, str, str], bool] = {}
    for seed, run in runs:
        texts = {p: words(text) for p, text in run.patterns}
        for asked in run.asked:
            for m in asked.trace["memories_used"]:
                if m["pack"] != "patterns" or m["pattern_id"] is None or asked.question is None:
                    continue
                key = (seed, m["pattern_id"], asked.question)
                scores.setdefault(key, m["score"])
                whole[key] = words(asked.question) <= texts[m["pattern_id"]]
    by_length: dict[int, dict[bool, list[float]]] = defaultdict(lambda: {True: [], False: []})
    for key, score in scores.items():
        by_length[len(key[2].split("; "))][whole[key]].append(score)
    both = [g for g in by_length.values() if g[True] and g[False]]
    return {
        "every_word": _spread([s for k, s in scores.items() if whole[k]]),
        "not_every_word": _spread([s for k, s in scores.items() if not whole[k]]),
        # Questions of the same number of signals: the median of the first group against the second's.
        "lengths": len(both),
        "lengths_where_every_word_is_lower": sum(median(g[True]) < median(g[False]) for g in both),
        "lengths_where_every_word_is_higher": sum(median(g[True]) > median(g[False]) for g in both),
    }


def _spread(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"pairs": 0}
    numbers = {"lowest": min(values), "median": median(values), "highest": max(values)}
    return {"pairs": len(values), **{k: round(v, 3) for k, v in numbers.items()}}


def seconds_to_next_search(live_dir: Path) -> list[float]:
    """For each pattern that the run stored: the seconds until its next search of the patterns datapack,
    from the run's log of its calls."""
    sent = _calls(live_dir)
    return [
        round((next(t for tool, t in sent[i:] if tool == "context_search") - at).total_seconds(), 1)
        for i, (tool, at) in enumerate(sent)
        if tool == "memory_add"
    ]


# ----- what the points did -------------------------------------------------------------------------


def points(pair: Pair, tau: int) -> dict[str, Any]:
    """The live run's case updates whose action needed the points for memory (module docstring)."""
    from rta.detect.score import shown_waves, shown_world

    shown = shown_world(pair.world, shown_waves([pair.seed]))
    attack = {
        e["event_id"]: bool(label["is_attack"]) for e, label in zip(shown.events, shown.labels, strict=True)
    }
    out: dict[str, Any] = {"updates": 0, "recalled": [], "identifier": [], "either": []}
    recalled: dict[str, set[str]] = defaultdict(set)  # case id -> its accepted recalled patterns so far
    for trace in pair.live.traces:
        recalled[trace["case_id"]] |= _accepted(trace)
        if trace["event_id"] not in attack:
            continue
        out["updates"] += 1
        # An exact match replaces the recalled match of the same pattern (keep_stronger), so without the
        # identifiers the recalled ones come back.
        behaviour = [
            {"pattern_id": p, "how": "behaviour", "evidence_ids": []}
            for p in sorted(recalled[trace["case_id"]])
        ]
        scored = {
            "all": _score(trace),
            "recalled": _score(trace, points="identifier"),
            "identifier": _score({**trace, "guard": {**trace["guard"], "pattern_matches": behaviour}}),
            "either": _score(trace, points="none"),
        }
        action = {k: action_for(s, tau, guard_ok=g, in_case=True) for k, (s, g) in scored.items()}
        needed = [k for k in ("recalled", "identifier") if action[k] != action["all"]]
        if not needed and action["either"] != action["all"]:
            needed = ["either"]
        for kind in needed:
            out[kind].append(
                {
                    "event_id": trace["event_id"],
                    "attack": attack[trace["event_id"]],
                    "scores": [scored[kind][0], scored["all"][0]],  # without them, and as it was
                    "actions": [action[kind], action["all"]],
                }
            )
    return out


# ----- one trace -----------------------------------------------------------------------------------


def shown_case(pair: Pair, tau: int, shown: Shown) -> dict[str, Any]:
    """The published updates of one case of the live run, with labels for Meko's memory ids."""
    run = pair.live_retraced
    texts = {s.memory_id: s.text for s in run.signals}
    patterns = dict(run.patterns)
    asked = {a.trace["event_id"]: a for a in run.asked if a.trace["case_id"] == shown.case_id}
    if not set(shown.events) <= set(asked):
        raise LiveEvidenceError(f"{shown.case_id} has no updates on {shown.events}")
    fake = {t["event_id"]: t for t in pair.fake.traces}
    types = {e["event_id"]: e["event_type"] for e in pair.world.events}
    labels: dict[str, str] = {}
    updates = []
    for event_id in shown.events:
        update, trace = asked[event_id], asked[event_id].trace
        memories = []
        for m in trace["memories_used"]:
            label = labels.setdefault(m["memory_id"], f"M{len(labels) + 1}")
            row = {
                "memory": label, "datapack": m["pack"], "score": round(m["score"], 3),
                "accepted": m["verified"],
            }  # fmt: skip
            if m["pack"] == "patterns":
                p = m["pattern_id"]
                chain = match(run.steps[p], update.steps)
                row |= {
                    "pattern": p,
                    "steps_matched": len(chain),
                    "channels_matched": len({s.channel for s in chain}),
                    "holds_every_word": words(update.question or "") <= words(patterns[p]),
                }
            else:
                row["text"] = texts[m["memory_id"]]
            memories.append(row)
        score, guard = _score(trace)
        bare, bare_guard = _score(trace, points="none")
        other = trace["corroboration"]
        updates.append(
            {
                "event_id": event_id,
                "event_type": types[event_id],
                "ts": trace["ts"],
                "question": update.question,
                "limit": update.limit,
                "memories": memories,
                "exact_identifier": any(p["how"] == "indicator" for p in trace["guard"]["pattern_matches"]),
                "same_steps_in_another_case": other["matched_steps"] if other else None,
                "agents": [
                    {"channel": o["channel"], "risk": o["risk"], "rationale": o["rationale"]}
                    for o in trace["observations"]
                    if o["risk"]
                ],
                "score": score,
                "action": action_for(score, tau, guard_ok=guard, in_case=True),
                "without_points": [bare, action_for(bare, tau, guard_ok=bare_guard, in_case=True)],
                "fake": {
                    "accepted_patterns": sorted(_accepted(fake[event_id])),
                    "score": fake[event_id]["score"],
                    "action": action_for(
                        fake[event_id]["score"], tau, in_case=True,
                        guard_ok=fake[event_id]["guard"]["allows_block"],
                    ),
                },
            }
        )  # fmt: skip
    last = asked[shown.events[-1]]
    return {
        "seed": pair.seed,
        "case_id": shown.case_id,
        "steps": [_step(s) for s in last.steps],
        "patterns": [{"pattern": p, "steps": [_step(s) for s in run.steps[p]]} for p in sorted(run.steps)],
        "needed": {"steps": MIN_STEPS, "channels": MIN_CHANNELS},
        "updates": updates,
        "outcome": _outcome(pair.world, shown.events[-1]),
    }


def _step(step: Step) -> dict[str, Any]:
    names = [name for name in PHRASES if name in step.signals]
    return {
        "event_id": step.event_id,
        "ts": datetime.fromtimestamp(step.t, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "channel": step.channel,
        "signals": [PHRASES[n] for n in names],
    }


def _outcome(world: WorldData, event_id: str) -> dict[str, Any] | None:
    """The evaluator's view of the case's last shown event; None when it is no attack."""
    from rta.detect.score import shown_waves

    campaign = next((c for c in world.campaigns if event_id in c["event_ids"]), None)
    if campaign is None:
        return None
    if campaign["wave"] not in shown_waves([world.seed]):
        raise LiveEvidenceError(f"{event_id} belongs to a wave that is not shown")
    done = next(e for e in world.events if e["event_id"] == campaign["completion"]["event_id"])
    return {
        "wave": campaign["wave"],
        "playbook": campaign["playbook"],
        "completed_at": done["ts"],
        "completed_by": done["event_type"],
    }


# ----- the report ----------------------------------------------------------------------------------


def report(pairs: Sequence[Pair], tau: int, shown: Shown = SHOWN) -> dict[str, Any]:
    """Everything that docs/live-evidence.md says, as the committed docs/results/live-evidence.json."""
    fake = [(p.seed, p.fake_retraced) for p in pairs]
    live = [(p.seed, p.live_retraced) for p in pairs]
    out = {
        "arm": "C",
        "cutoff": tau,
        "runs": [
            {
                "seed": p.seed,
                "live": p.live.summary["run_id"],
                "fake": p.fake.summary["run_id"],
                "recorded_cutoff": p.live.summary["cutoff"],
                "live_decisions_sha256": p.live.decisions_sha256,
                "fake_decisions_sha256": p.fake.decisions_sha256,
            }
            for p in pairs
        ],
        "agreement": [agreement(p, tau) for p in pairs],
        "retrieval": [
            {"seed": p.seed, **live_retrieval(p.fake.traces, p.live.traces)} for p in pairs
        ],
        "questions": {
            "live": [{"seed": seed, **questions(run)} for seed, run in live],
            "fake": [{"seed": seed, **questions(run)} for seed, run in fake],
        },
        "fresh": fresh(pairs),
        "pattern_scores": {"live": pattern_scores(live), "fake": pattern_scores(fake)},
        "seconds_to_next_search": [
            s for p in pairs if p.live.live is not None for s in seconds_to_next_search(p.live.directory)
        ],
        "points": [{"seed": p.seed, **points(p, tau)} for p in pairs],
        "trace": next(shown_case(p, tau, shown) for p in pairs if p.seed == shown.seed),
    }  # fmt: skip
    text = json.dumps(out, ensure_ascii=False)
    if any(i in text for pair in pairs for i in _ids(pair)):
        raise LiveEvidenceError("the report holds an id of a memory, turn, datapack or account")
    if found := private(text):
        raise LiveEvidenceError(f"the report holds {', '.join(found)}: nothing is written")
    return out


def _ids(pair: Pair) -> set[str]:
    """Every id of the two runs that is not published."""
    out = {a["account_id"] for a in pair.world.accounts}
    for run in (pair.fake, pair.live):
        out.update(str(i) for i in ((run.live or {}).get("datapacks") or {}).values())
        for t in run.traces:
            out.update((*(m["memory_id"] for m in t["memories_used"]), *t["memories_written"]))
            out.add(t["turn_message_id"] or "")
    return out - {""}


def private(text: str) -> list[str]:
    """What of ``PRIVATE`` a text holds."""
    return [name for name, shape in PRIVATE.items() if shape.search(text)]


def total(rows: Sequence[Mapping[str, Any]], *path: str) -> int:
    """One count over the worlds."""
    out = 0
    for row in rows:
        value: Any = row
        for key in path:
            value = value[key]
        out += value
    return out


def pairs_of_actions(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The action pairs that differ, over the worlds ("FakeMeko/live")."""
    count: Counter[str] = Counter()
    for row in rows:
        count.update(row["pairs"])
    same = {f"{a}/{a}" for a in ACTIONS}
    return {k: n for k, n in sorted(count.items()) if k not in same}
