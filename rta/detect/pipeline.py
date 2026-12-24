"""Events in, explained decisions out: the end-to-end detection slice.

For every event, in replay order, the pipeline outputs an integer risk score from 0 to 100 and an
action (allow, step-up, hold or block), as the evaluation protocol's "Decisions and flags" asks.
Most events raise no signal outside a case and are allowed with no agent call. An event that
raises signals on an account whose recent signals weigh enough opens a case (or updates the open
one); then the four channel agents each return an observation, memory is consulted, and code
scores the case and decides.

The **state never depends on the cutoff**: cases, memory writes, recalls and turns are driven by
events, the analyst feed and signals. The cutoff only maps a score to an action, so the scores of
one replay serve every cutoff.

**Score**: channel risks and confirmed-pattern matches combine noisy-OR style: each leaves a share
of the remaining doubt (``100 - risk`` percent for a channel, ``KEEP_PER_WEIGHT`` to the power of
the match's weight for a pattern), and the score is what doubt is left over, rounded down. Several
moderate channels therefore add up, and a score reaches 100 only when one channel is certain.

A verified **corroboration** (another account's recent case whose steps this case follows, see
``rta.detect.behaviour``) leaves ``KEEP_PER_WEIGHT`` to the power of ``CORROBORATION_WEIGHT``
on top. It is unconfirmed evidence, so it never allows a block by itself.

**Guard**: a block needs a verified confirmed-pattern match or two independent channels (each
with risk of at least ``INDEPENDENT_RISK``). Without either, a score at or above the cutoff is a
hold, never a block. The guard never changes the score: the protocol makes every score at or
above the cutoff a hold or block, so the guard only decides which (a high score without the
guard's evidence is held, never blocked; a hold is temporary and goes to an analyst).

**Playbook explanation** (opt-in, off in every arm): with ``memory.playbooks`` set, each case update's
trace line and decision turn also name the best-matching fraud-playbook section (``rta.playbooks``),
from the knowledge-base passages of the update's own pattern search, else ranked in process. It is
recorded after the score, the action and the guard are set, and nothing reads it back.

**Pattern cards** (opt-in, off in every arm): with ``memory.cards`` (``rta.detect.pattern_cards``), a
confirmed pattern is also written down as a knowledge-base card, and each case update's trace line and
decision turn name the cards of the patterns it counts. Explanation only, as above.

**Retrieval gaps** (opt-in, off in every arm): with ``memory.gaps`` (``rta.detect.retrieval_gaps``), the
trace line of a flagged or stepped-up update without a confirmed pattern says what was searched, what
came back, why code rejected it and what would close the gap, and each confirmation is checked against
the open gaps. Recorded last; nothing reads it back.

**Case files and token usage** (opt-in, off in every arm): with a ``trace`` (``rta.detect.meko_trace``),
each case update also stores a case file as a Meko artifact and names its sha256 in the decision
turn's metadata and trace line, and model agents' token counts go to ``track_token_usage``. It
runs after the score, the action and the guard are set, and nothing reads it back.

**Shared identifiers** (opt-in, off in every arm): with ``memory.identifiers``
(``rta.detect.shared_identifiers``), an event is also matched against the signed identifiers that other
detectors shared, and the trace line says where each identifier match came from and which rows were rejected.

**The extra word** (opt-in, off in every arm): with ``memory.extra_word`` (``rta.detect.extra_word``), each
case update's trace line and decision turn also say what was asked, as the detector meant it.

**Complete decision turns** (opt-in, off in every arm): with ``records`` (``rta.detect.decision_record``),
the decision turn holds the whole decision, with the reason for each recalled memory, and the trace line
gets these reasons too. It runs after the score, the action and the guard are set, as above.

**Ask first** (opt-in, off in every arm): with ``ask`` (``rta.detect.ask_first``), a hold or block that an
exact match alone carries becomes a step-up. It changes actions only, never a score or the state.
"""

from __future__ import annotations

import asyncio
import json
import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rta.detect.agents import CaseView, ChannelAgent, Observation, PatternMatch, safe_facts
from rta.detect.behaviour import Corroboration, steps
from rta.detect.features import (
    CHANNELS,
    KEEP_PER_WEIGHT,
    OPEN_CASE_AT,
    WINDOW_SECONDS,
    Features,
    ReuseLookup,
    behaviour,
    epoch,
    risk_of_weight,
)
from rta.detect.feed import FeedItem
from rta.detect.meko_trace import MekoTrace, build_case_file
from rta.detect.memory import SharedMemory
from rta.replay import END, Bus, Replayer

if TYPE_CHECKING:
    from rta.detect.ask_first import AskFirst
    from rta.detect.decision_record import DecisionRecords

# The smallest cutoff at which arms A and C (rules agents, FakeMeko) each flag at most 5% of the
# pooled benign cohort of the tuning worlds (docs/detection.md). Provisional: the evaluation
# harness fits τ per arm and backend, and the model agents' scale differs.
DEFAULT_CUTOFF = 72
# The step-up rule: an open case scoring this much (below the cutoff) steps up. 50 is a case with
# more than the evidence that opens one (weight 4 scores 34); on the tuning worlds it steps up 53
# of the 268 benign customers at least once in the month (30 would step up 101).
STEP_UP_AT = 50
INDEPENDENT_RISK = 30
# Evidence weight of a verified confirmed-pattern match, on the signal weights' scale: an exact
# indicator of a confirmed attack weighs 8, about 2.7 of the strongest signals (weight 3), a
# behaviour match half of it. A sweep on the tuning worlds under the earlier behaviour rule
# (docs/detection.md) changed no outcome between 6 and 12 for indicators and between 0 and 6 for
# behaviour; the weights were not swept again for the step-based rule.
INDICATOR_WEIGHT = 8
BEHAVIOUR_WEIGHT = 4
# A verified corroboration by another account's unconfirmed case: half a confirmed behaviour match,
# a prior set before any run (docs/detection.md).
CORROBORATION_WEIGHT = 2
# Outside a case an event is never stepped up, and its score stays below every cutoff above 29.
NO_CASE_CAP = 29


@dataclass
class Case:
    case_id: str
    account_id: str
    opened_t: int
    last_signal_t: int
    score: int = 0
    evidence_ids: tuple[str, ...] = ()
    guard_ok: bool = False
    patterns: dict[str, PatternMatch] = field(default_factory=dict)
    corroboration: Corroboration | None = None


@dataclass
class RunResult:
    decisions: list[dict[str, Any]]
    traces: list[dict[str, Any]]
    stats: dict[str, Any]
    # The poisoning arms' decisions on their injected contacts, kept out of ``decisions``
    # (``rta.detect.run.replay_world``); empty for every other arm.
    injected_decisions: list[dict[str, Any]] = field(default_factory=list)
    # The opt-in case files (``rta.detect.meko_trace``), in replay order; empty without them.
    case_files: list[dict[str, Any]] = field(default_factory=list)


def score_case(
    observations: list[Observation], patterns: list[PatternMatch], corroboration: Corroboration | None = None
) -> tuple[int, bool]:
    """(score, whether the guard allows a block). See the module docstring."""
    keep = Fraction(1)
    for o in observations:
        keep *= Fraction(100 - o.risk, 100)
    if any(p.how == "indicator" for p in patterns):
        keep *= KEEP_PER_WEIGHT**INDICATOR_WEIGHT
    elif patterns:
        keep *= KEEP_PER_WEIGHT**BEHAVIOUR_WEIGHT
    if corroboration is not None:
        keep *= KEEP_PER_WEIGHT**CORROBORATION_WEIGHT
    independent = sum(1 for o in observations if o.risk >= INDEPENDENT_RISK)
    return math.floor(100 * (1 - keep)), independent >= 2 or bool(patterns)


def keep_stronger(patterns: dict[str, PatternMatch], match: PatternMatch) -> None:
    """Record a verified match of a confirmed pattern in a case. An exact indicator match is
    stronger than a behaviour match: it replaces a behaviour match of the same pattern (weight 8
    instead of 4, with its own evidence). An earlier match of equal strength is kept."""
    known = patterns.get(match.pattern_id)
    if known is None or (known.how == "behaviour" and match.how == "indicator"):
        patterns[match.pattern_id] = match


def action_for(score: int, cutoff: int, *, guard_ok: bool, in_case: bool) -> str:
    """The action policy: one cutoff, then the step-up rule below it."""
    if score >= cutoff:
        return "block" if guard_ok else "hold"
    if in_case and score >= STEP_UP_AT:
        return "step_up"
    return "allow"


class Pipeline:
    def __init__(
        self,
        accounts: list[Mapping[str, Any]],
        agents: Mapping[str, ChannelAgent],
        memory: SharedMemory,
        feed: list[FeedItem],
        *,
        run_id: str,
        cutoff: int = DEFAULT_CUTOFF,
        reuse: ReuseLookup | None = None,  # the cross-account joins; None = in process
        trace: MekoTrace | None = None,  # the opt-in case files and token usage; None in every arm
        records: DecisionRecords | None = None,  # the opt-in complete decision turns; None in every arm
        ask: AskFirst | None = None,  # opt-in: ask when only an exact match speaks; None in every arm
    ) -> None:
        if records is not None and memory.extra_word is not None:  # they have no place for the question
            raise ValueError("complete decision turns do not go together with the extra word")
        if ask is not None and memory.identifiers is not None:  # it knows this process's identifiers only
            raise ValueError("asking first does not go together with the shared identifiers")
        self.features = Features(accounts, reuse=reuse)
        self.agents = agents
        self.memory = memory
        self.feed = sorted(feed, key=lambda item: item.confirmed_at)
        self.run_id = run_id
        self.cutoff = cutoff
        self.cases: dict[str, Case] = {}  # account -> open case
        self.events: dict[str, Mapping[str, Any]] = {}
        self.decisions: list[dict[str, Any]] = []
        self.traces: list[dict[str, Any]] = []
        self.feed_log: list[dict[str, Any]] = []
        self._case_count = 0
        self._agent_calls = 0
        self._playbook_sources: Counter[str] = Counter()
        self.trace = trace
        self.records = records
        self.ask = ask

    async def run(self, events: list[Mapping[str, Any]]) -> RunResult:
        bus = Bus()
        stream = bus.subscribe("pipeline")
        replay = asyncio.create_task(Replayer(events).run(bus))
        try:
            while (delivery := await stream.get()) is not END:
                await self.handle(delivery.event)  # type: ignore[union-attr]
        except BaseException:
            # The replayer may be waiting for room in a stream nobody reads any more: end the
            # bus, so it stops and the failure is what the caller sees.
            bus.abort()
            raise
        finally:
            await replay
        await self._deliver_feed(None)
        stats = {
            "events": len(self.decisions),
            "cases": self._case_count,
            "case_updates": len(self.traces),
            "agent_observations": self._agent_calls,
            "memory_mode": self.memory.mode.value,
            "memory_writes": self.memory.writes,
            "memory_recalls": self.memory.recalls,
            "turns_logged": self.memory.turns,
            "feed_items": self.feed_log,
            "cutoff": self.cutoff,
        }
        if self.memory.playbooks is not None:  # every arm's statistics stay as they were
            explained = dict(sorted(self._playbook_sources.items()))
            stats["playbooks"] = {**self.memory.playbooks.summary(), "explained_updates": explained}
        if self.memory.cards is not None:  # every arm's statistics stay as they were
            stats["pattern_cards"] = self.memory.cards.summary()
        if self.memory.gaps is not None:  # every arm's statistics stay as they were
            stats["retrieval_gaps"] = self.memory.gaps.summary()
        if self.memory.identifiers is not None:  # every arm's statistics stay as they were
            stats["shared_identifiers"] = self.memory.identifiers.summary()
        if self.memory.extra_word is not None:  # every arm's statistics stay as they were
            stats["extra_word"] = self.memory.extra_word.summary()
        if self.records is not None:  # every arm's statistics stay as they were
            stats["decision_records"] = self.records.summary()
        if self.trace is not None:  # every arm's statistics stay as they were
            stats["meko_trace"] = await self.trace.finish()
            return RunResult(self.decisions, self.traces, stats, case_files=self.trace.files)
        return RunResult(self.decisions, self.traces, stats)

    async def _deliver_feed(self, before: int | None) -> None:
        """Feed items confirmed before ``before`` (all of them for None): an item is delivered
        after every event with a timestamp up to and including its ``confirmed_at``."""
        while self.feed and (before is None or self.feed[0].confirmed_at < before):
            item = self.feed.pop(0)
            pattern = await self.memory.learn(item, self.features, self.events)
            self.feed_log.append({"feed_id": item.feed_id, "events": len(item.event_ids),
                                  "pattern_id": pattern.pattern_id if pattern else None})  # fmt: skip
            if self.memory.cards is not None and pattern is not None:
                await self.memory.cards.write(pattern, item)
            if self.memory.gaps is not None and pattern is not None:
                await self.memory.gaps.confirm(item, pattern)

    async def handle(self, event: Mapping[str, Any]) -> None:
        await self._handle(event)
        if event["channel"] == "support":  # the poisoning arms' contact turn, after the decision
            await self.memory.log_support_contact(f"{self.run_id}:{event['event_id']}:contact", event)

    async def _handle(self, event: Mapping[str, Any]) -> None:
        t = epoch(event["ts"])
        await self._deliver_feed(t)
        account_id, event_id = event["account_id"], event["event_id"]
        self.events[event_id] = event
        signals = self.features.observe(event)
        day0 = self.features.day0_devices.get(account_id, frozenset())
        hits = self.memory.indicator_matches(event, day0) if self.memory.on else []
        case = self.cases.get(account_id)
        if case is not None and t - case.last_signal_t > WINDOW_SECONDS:
            del self.cases[account_id]
            case = None
        window = self.features.window(account_id, t)
        if case is None and (signals or hits) and (Features.window_score(window) >= OPEN_CASE_AT or hits):
            self._case_count += 1
            case = Case(f"case-{self._case_count:04d}", account_id, t, t)
            self.cases[account_id] = case
        if case is None:
            score = min(NO_CASE_CAP, risk_of_weight(Features.window_score(window)))
            evidence = tuple(dict.fromkeys((*(s.event_id for s in window), event_id)))
            self._decide(event, score, None, evidence, guard_ok=False, agent_called=False)
            return
        if not (signals or hits):  # nothing new: the case's standing score applies
            self._decide(event, case.score, case, (*case.evidence_ids, event_id), case.guard_ok, False)
            return
        await self._update(case, event, window, hits)

    async def _update(
        self, case: Case, event: Mapping[str, Any], window: list, hits: list[PatternMatch]
    ) -> None:
        t, event_id = epoch(event["ts"]), event["event_id"]
        case.last_signal_t = t
        for hit in hits:
            keep_stronger(case.patterns, hit)
        names = {s.name for s in window}
        case_steps = steps(window)
        self.memory.ledger.record(case.case_id, case.account_id, case_steps)
        # Every case update with a signal in the window recalls (memory on): one signals search
        # and, in patterns mode, one pattern search, so the Meko searches scale with case updates,
        # not with cases. An update with no signal names (an exact indicator alone) searches nothing.
        memories, verified, corroboration = await self.memory.recall(
            case.case_id, case.account_id, names, case_steps, t
        )
        for match in verified:
            keep_stronger(case.patterns, match)
        if corroboration is not None and (
            case.corroboration is None or corroboration.other_steps > case.corroboration.other_steps
        ):
            case.corroboration = corroboration
        patterns = tuple(case.patterns.values())
        observations = []
        for channel in CHANNELS:
            own = tuple(s for s in window if s.channel == channel)
            facts = {i: safe_facts(self.events[i]) for i in dict.fromkeys(s.event_id for s in own)}
            view = CaseView(case.case_id, channel, own, facts, patterns)
            observations.append(await self.agents[channel].observe(view))
            self._agent_calls += 1
            if self.trace is not None:
                await self.trace.flush_tokens()  # the model call's token counts, if any
        score, guard_ok = score_case(observations, list(patterns), case.corroboration)
        corroborating = case.corroboration.evidence_ids if case.corroboration else ()
        evidence = tuple(dict.fromkeys(
            [i for o in observations for i in o.evidence_ids] + [i for p in patterns for i in p.evidence_ids]
            + list(corroborating)
        ))  # fmt: skip
        case.score, case.guard_ok, case.evidence_ids = score, guard_ok, evidence
        proof = None
        if self.ask is not None:  # the opt-in variant: actions only, after the score
            proof = self.ask.review(
                case, event, window, verified, observations,
                cutoff=self.cutoff, memory=self.memory, features=self.features, events=self.events,
            )  # fmt: skip
        written = []
        for observation in observations:
            if observation.channel == event["channel"] and event_id in observation.evidence_ids:
                memory_id = await self.memory.write_signal(case.case_id, event_id, observation)
                if memory_id:
                    written.append(memory_id)
        decision = self._decide(event, score, case, evidence, guard_ok, True)
        reasoning = "; ".join(
            f"{o.channel} risk {o.risk}: {behaviour(o.signals) or 'nothing'}" for o in observations if o.risk
        )
        if patterns:
            reasoning += "; confirmed patterns: " + ", ".join(f"{p.pattern_id} by {p.how}" for p in patterns)
        if case.corroboration:
            reasoning += (
                f"; another account's case went through the same {case.corroboration.other_steps} steps"
            )
        turn = {"case_id": case.case_id, "event_id": event_id, "evidence_ids": list(evidence),
                "signals": sorted(names), "pattern_ids": [p.pattern_id for p in patterns]}  # fmt: skip
        if case.corroboration:
            turn["corroborated_steps"] = case.corroboration.other_steps
        playbook = self._playbook(names)
        independent = [o.channel for o in observations if o.risk >= INDEPENDENT_RISK]
        metadata: dict[str, Any] = {}
        if self.memory.playbooks is not None:
            metadata["playbook"] = playbook
        if self.memory.cards is not None:
            cited = metadata["pattern_cards"] = self.memory.cards.cite(patterns, self.memory.knowledge)
        if self.memory.extra_word is not None:
            question, asked = self.memory.extra_word.explain()
            metadata |= asked
        case_file = None
        if self.trace is not None:
            case_file = await self.trace.case_file(build_case_file(
                run_id=self.run_id, case_id=case.case_id, event_id=event_id, ts=event["ts"],
                signals=sorted(names), observations=observations, memories=memories,
                patterns=patterns, corroboration=case.corroboration, evidence_ids=evidence,
                score=score, action=decision["action"], guard_ok=guard_ok, independent=independent,
            ))  # fmt: skip
            metadata["case_file"] = case_file
        log_turn = self.memory.log_turn
        if self.records is not None:  # every arm's turn stays as it was
            memories, log_turn = self.records.turn(
                self.memory, case, case_steps, t, self.cutoff, decision, memories, observations, patterns,
                independent,
            )  # fmt: skip
        message_id = await log_turn(
            f"{self.run_id}:{event_id}",
            turn,
            {"score": score, "guard_allows_block": guard_ok},
            reasoning,
            **({"metadata": metadata} if metadata else {}),
        )  # fmt: skip
        self.traces.append(
            {
                "run_id": self.run_id,
                "case_id": case.case_id,
                "event_id": event_id,
                "ts": event["ts"],
                "score": score,
                "action": decision["action"],
                "guard": {
                    "allows_block": guard_ok,
                    "independent_channels": independent,
                    "pattern_matches": [
                        {"pattern_id": p.pattern_id, "how": p.how, "evidence_ids": list(p.evidence_ids)}
                        for p in patterns
                    ],
                },
                "observations": [o.model_dump(mode="json") for o in observations],
                "reasoning": reasoning,
                "evidence_ids": list(evidence),
                "memories_used": memories,
                "memories_written": written,
                "turn_message_id": message_id,
            }
        )
        if self.memory.on:  # arm A's trace stays as it was
            self.traces[-1]["corroboration"] = (
                {"evidence_ids": list(case.corroboration.evidence_ids),
                 "matched_steps": case.corroboration.other_steps}
                if case.corroboration else None
            )  # fmt: skip
        if self.memory.playbooks is not None:  # every arm's trace stays as it was
            self.traces[-1]["playbook"] = playbook
        if self.memory.cards is not None:  # every arm's trace stays as it was
            self.traces[-1]["pattern_cards"] = cited
        if self.memory.gaps is not None:  # every arm's trace stays as it was
            self.traces[-1]["retrieval_gap"] = await self.memory.gaps.observe(
                case.case_id, decision, names, case_steps, memories, patterns
            )
        if self.memory.identifiers is not None:  # every arm's trace stays as it was
            self.traces[-1]["identifiers"] = self.memory.identifiers.explain(event_id, patterns)
        if self.memory.extra_word is not None:  # every arm's trace stays as it was
            self.traces[-1]["question"] = question
        if self.trace is not None:  # every arm's trace stays as it was
            self.traces[-1]["case_file"] = case_file
            self.traces[-1]["token_records"] = self.trace.update_tokens()
        if self.ask is not None:  # every arm's trace stays as it was
            self.traces[-1]["ask_first"] = proof
        if self.records is not None:  # every arm's trace stays as it was
            self.traces[-1]["decision_record"] = self.records.lines[event_id]

    def _playbook(self, names: set[str]) -> dict[str, Any] | None:
        """The playbook explanation of this update (see the module docstring), or None."""
        library = self.memory.playbooks
        if library is None:
            return None
        found = library.explain(self.memory.knowledge, behaviour(names))
        if found is not None:
            self._playbook_sources[found.source] += 1
        return found.as_trace() if found is not None else None

    def _decide(self, event: Mapping[str, Any], score: int, case: Case | None, evidence: tuple[str, ...],
                guard_ok: bool, agent_called: bool) -> dict[str, Any]:  # fmt: skip
        decision = {
            "event_id": event["event_id"],
            "ts": event["ts"],
            "account_id": event["account_id"],
            "score": score,
            "action": action_for(score, self.cutoff, guard_ok=guard_ok, in_case=case is not None),
            "case_id": case.case_id if case else None,
            "agent_called": agent_called,
            "evidence_ids": list(evidence),
        }
        if self.ask is not None:
            decision["action"] = self.ask.action(decision["action"], case)
        self.decisions.append(decision)
        return decision


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, sort_keys=True, ensure_ascii=True) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8", newline="\n")
