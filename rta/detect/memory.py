"""Shared memory for the detector, through the Meko gateway only.

Three modes, so the evaluation arms can be built on them (docs/evaluation-protocol.md):

- ``off`` (arm A): no memory and no Meko call. The analyst feed has nowhere to go.
- ``signals`` (the shape of arm B): every channel signal is written to the signals datapack and
  each case update recalls similar past signals. A recalled signal counts only when code verifies
  it (``rta.detect.behaviour``): the event its metadata names belongs, in the pipeline's own case
  ledger, to another account's recent case whose steps the current case follows in order and at
  its tempo. A hit written for the case itself is dropped before the trace; every other recalled
  signal is listed in the trace with its verdict, and an unverified one changes nothing.
- ``patterns`` (the shape of arm C): ``signals`` plus confirmed patterns. When the analyst feed
  confirms a campaign, code turns its events into a pattern: the behaviour (its ordered steps and
  signal names) goes to the patterns datapack, and its indicators (devices, payees, caller numbers,
  hosting IPs) never go to Meko: they stay in process in the default backend, and with
  ``--store postgres`` they are also persisted in PostgreSQL (``rta.detect.store_backend``), where
  exact lookups belong. A recalled pattern is only a candidate: code verifies it against the
  case's steps before it counts, never by its search score.

Everything written to Meko is behaviour text and ids, never support transcripts or account ids.
Writes and recalls are decided by code from events, the feed and signals, never from the cutoff
or an action (protocol, "One replay serves every cutoff").

The poisoning arms (``rta.detect.poisoning``) are ``patterns`` plus one turn per support contact:
arm D logs the contact's ids only, arm D-naive its raw transcript too, the one exception to the
rule above, on purpose. They also record the text of every recalled memory listed in the trace,
so the citations of injected claims can be counted.

With ``playbooks`` (opt-in, off in every arm; docs/playbooks.md) the knowledge-base passages of the
pattern search are kept apart for the trace's playbook explanation (:attr:`SharedMemory.knowledge`)
instead of being listed as rejected pattern candidates. They were never verified either way, so no
score, action or call count changes. With ``cards`` (opt-in, off in every arm;
``rta.detect.pattern_cards``) they are kept apart the same way, and a case update's trace names the
cards of the patterns it counts. With ``shared`` (opt-in, off in every arm;
``rta.detect.shared_patterns``) a recalled pattern is taken from the memory itself, if its signature is
valid, instead of from the patterns this process learned. With ``identifiers`` (opt-in, off in every arm;
``rta.detect.shared_identifiers``) a confirmed attack's identifiers are also shared, signed and hashed,
through a table in PostgreSQL, and an event is matched against the rows of other detectors too. They never go
to Meko. With ``extra_word`` (opt-in, off in every arm;
``rta.detect.extra_word``) each question goes to Meko with one more word, which no memory holds.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from rta.detect.agents import Observation, PatternMatch
from rta.detect.behaviour import (
    CORROBORATION_LIMIT,
    CaseLedger,
    Corroboration,
    Step,
    describe,
    match,
    steps,
    verified,
)
from rta.detect.features import PHRASES, Features, behaviour, entities
from rta.detect.feed import FeedItem
from rta.detect.poisoning import Poisoning
from rta.memory import MemoryGateway, MemoryHit, Recall
from rta.playbooks import PlaybookLibrary

if TYPE_CHECKING:
    from rta.detect.extra_word import ExtraWord
    from rta.detect.pattern_cards import PatternCards
    from rta.detect.retrieval_gaps import RetrievalGaps
    from rta.detect.shared_identifiers import SharedIdentifiers
    from rta.detect.shared_patterns import SharedPatterns

RECALL_LIMIT = 3


class MemoryMode(StrEnum):
    OFF = "off"
    SIGNALS = "signals"
    PATTERNS = "patterns"


@dataclass(frozen=True)
class Pattern:
    pattern_id: str
    signals: frozenset[str]
    indicators: frozenset[tuple[str, str]]  # (kind, value); never Meko (PostgreSQL with --store postgres)
    event_ids: tuple[str, ...]
    steps: tuple[Step, ...] = ()  # the behaviour: ordered steps, joins left out


@dataclass
class SharedMemory:
    mode: MemoryMode
    gateways: Mapping[str, MemoryGateway] = field(default_factory=dict)  # channel or "decider"
    patterns: dict[str, Pattern] = field(default_factory=dict)
    _indicators: dict[tuple[str, str], str] = field(default_factory=dict)  # -> pattern id
    ledger: CaseLedger = field(default_factory=CaseLedger)  # every case's steps, in process
    poisoning: Poisoning = Poisoning.NONE
    writes: int = 0
    recalls: int = 0
    turns: int = 0
    contact_turns: int = 0
    # Opt-in explanation (None in every arm): the playbooks, and the knowledge-base passages
    # (text, search score) of the last pattern search, in Meko's order.
    playbooks: PlaybookLibrary | None = None
    knowledge: tuple[tuple[str, float | None], ...] = ()
    cards: PatternCards | None = None  # opt-in explanation (None in every arm): the pattern cards
    gaps: RetrievalGaps | None = None  # opt-in explanation (None in every arm): the retrieval gaps
    shared: SharedPatterns | None = None  # opt-in (None in every arm): signed patterns, taken from Meko
    identifiers: SharedIdentifiers | None = None  # opt-in (None in every arm): signed identifiers, never Meko
    extra_word: ExtraWord | None = None  # opt-in (None in every arm): one more word in each question
    returned: tuple[MemoryHit, ...] = ()  # the last signals search's hits; only the complete turns read it
    searched: bool = False  # whether Meko answered the last recall's pattern search; only the gaps read it

    def __post_init__(self) -> None:
        if self.mode is not MemoryMode.OFF and "decider" not in self.gateways:
            raise ValueError("memory on needs a gateway for the decider")
        if self.poisoning is not Poisoning.NONE and self.mode is not MemoryMode.PATTERNS:
            raise ValueError("the poisoning arms are arm C's memory (patterns) plus the injections")

    @property
    def on(self) -> bool:
        return self.mode is not MemoryMode.OFF

    async def learn(
        self, item: FeedItem, features: Features, events: Mapping[str, Mapping[str, Any]]
    ) -> Pattern | None:
        """Turn one confirmed campaign into a pattern (``patterns`` mode only)."""
        if self.mode is not MemoryMode.PATTERNS:
            return None
        seen = [events[i] for i in item.event_ids if i in events]  # all delivered before the feed item
        names = frozenset(s.name for e in seen for s in features.by_event.get(e["event_id"], ()))
        indicators = frozenset(
            pair
            for e in seen
            for pair in entities(e, features.day0_devices.get(e["account_id"], frozenset())).items()
        )
        pattern = Pattern(
            f"pattern-{len(self.patterns) + 1}",
            names,
            indicators,
            tuple(e["event_id"] for e in seen),
            steps(s for e in seen for s in features.by_event.get(e["event_id"], ())),
        )
        self.patterns[pattern.pattern_id] = pattern
        for pair in indicators:
            self._indicators.setdefault(pair, pattern.pattern_id)
        start = pattern.steps[0].t if pattern.steps else 0
        text = (
            f"confirmed account takeover pattern: {behaviour(names)}; in order: "
            f"{describe(pattern.steps, PHRASES)}"
        )
        metadata = {
            "pattern_id": pattern.pattern_id, "signals": sorted(names),
            "steps": [[s.channel, sorted(s.signals), s.t - start] for s in pattern.steps],
        }  # fmt: skip
        if self.shared is not None:
            metadata = self.shared.sign(item.feed_id, text, metadata)
        await self.gateways["decider"].write_pattern(f"{item.feed_id}:{pattern.pattern_id}", text, metadata)
        self.writes += 1
        if self.identifiers is not None:
            self.identifiers.publish(item, pattern)
        return pattern

    def indicator_matches(self, event: Mapping[str, Any], day0_devices: frozenset[str]) -> list[PatternMatch]:
        """Exact, in-process match of the event's identifiers against confirmed indicators.
        With ``identifiers``, also against those that other detectors shared."""
        if self.identifiers is not None:
            return self.identifiers.matches(event, day0_devices, self._indicators)
        found: dict[str, PatternMatch] = {}
        for pair in entities(event, day0_devices).items():
            pattern_id = self._indicators.get(pair)
            if pattern_id is not None:
                found[pattern_id] = PatternMatch(pattern_id, "indicator", (event["event_id"],))
        return list(found.values())

    def remembered(self, event: Mapping[str, Any], day0_devices: frozenset[str]) -> set[tuple[str, str]]:
        """The event's identifiers that a confirmed attack used, as (kind, value). Only the opt-in
        ``rta.detect.ask_first`` reads it. Shared identifiers are not in it, so they are refused."""
        if self.identifiers is not None:
            raise ValueError("asking first does not go together with the shared identifiers")
        return {pair for pair in entities(event, day0_devices).items() if pair in self._indicators}

    async def write_signal(self, case_id: str, event_id: str, observation: Observation) -> str | None:
        """One signal write for the channel that raised a risk signal on this event."""
        if not self.on or observation.risk == 0:
            return None
        gateway = self.gateways.get(observation.channel, self.gateways["decider"])
        memory_id = await gateway.write_signal(
            f"{case_id}:{observation.channel}:{event_id}",
            f"{observation.channel} channel: {behaviour(observation.signals)}",
            {"case_id": case_id, "channel": observation.channel, "event_id": event_id,
             "signals": list(observation.signals)},
        )  # fmt: skip
        self.writes += 1
        return memory_id

    async def recall(
        self, case_id: str, account_id: str, names: set[str], case_steps: tuple[Step, ...], t: int
    ) -> tuple[list[dict[str, Any]], list[PatternMatch], Corroboration | None]:
        """Behaviour-level recall for a case: (memories used, for the trace; verified patterns;
        the strongest verified corroboration by another account's case, if any).

        Called on every case update; with at least one signal name in the window it makes one signals
        search, and in patterns mode one pattern search. Without signal names it searches nothing.
        Code decides how much to read: when the case has enough steps over enough channels to be
        corroborated at all, the signals recall asks for ``CORROBORATION_LIMIT`` hits instead of
        ``RECALL_LIMIT``.

        Without ``shared``, as in every arm, three metadata fields are read. A signal hit's case id only
        drops the case's own signals, which are left out of the memories used; its event id is only a pointer
        into the pipeline's own case ledger. A pattern candidate's pattern id only looks up a
        pattern this run learned; its steps, kept in process, decide. The decision logic, the
        verification and the scoring never use a hit's text or search score: the score is only
        recorded in the trace, and the text only cited there in the poisoning arms (``_cited``).

        With ``shared`` a pattern candidate's signed content and signature are read as well. The signed
        steps decide, and a candidate whose text is not the signed one is rejected
        (``rta.detect.shared_patterns``)."""
        self.knowledge, self.searched, self.returned = (), False, ()
        if not self.on or not names:
            return [], [], None
        query = behaviour(names)
        decider = self.gateways["decider"]
        used: list[dict[str, Any]] = []
        limit = CORROBORATION_LIMIT if verified(case_steps) else RECALL_LIMIT
        recall = await self._ask(decider.recall_behavior, query, limit)
        self.returned = recall.hits
        self.recalls += 1
        others = []
        for hit in recall.hits:
            if hit.metadata.get("case_id") == case_id:  # its own signals are not a memory
                continue
            pointer = hit.metadata.get("event_id")
            others.append((hit, pointer if isinstance(pointer, str) else None))
        verdicts, corroboration = self.ledger.corroborate(
            case_id, account_id, case_steps, t, [p for _, p in others if p is not None]
        )
        for hit, pointer in others:
            used.append(self._cited(
                {"memory_id": hit.id, "pack": "signals", "score": hit.score,
                 "verified": verdicts.get(pointer, False) if pointer is not None else False}, hit.text
            ))  # fmt: skip
        verified_patterns: list[PatternMatch] = []
        if self.mode is MemoryMode.PATTERNS:
            candidates = await self._ask(decider.recall_pattern_candidates, query, RECALL_LIMIT)
            self.searched = not candidates.degraded
            self.recalls += 1
            for hit in candidates.hits:
                if hit.source == "knowledge_base" and (self.playbooks is not None or self.cards is not None):
                    self.knowledge += ((hit.text, hit.score),)  # an explanation, never a candidate
                    continue
                if self.shared is None:
                    pattern, note = self.patterns.get(str(hit.metadata.get("pattern_id"))), {}
                else:
                    pattern, note = self.shared.rebuild(hit, self.patterns)
                matched = match(pattern.steps, case_steps) if pattern is not None else ()
                ok = verified(matched)
                pattern_id = pattern.pattern_id if pattern else None
                used.append(self._cited(
                    {"memory_id": hit.id, "pack": "patterns", "score": hit.score, "pattern_id": pattern_id,
                     "verified": ok, **note}, hit.text,
                ))  # fmt: skip
                if ok and pattern is not None:
                    verified_patterns.append(
                        PatternMatch(pattern.pattern_id, "behaviour", tuple(s.event_id for s in matched))
                    )
        return used, verified_patterns, corroboration

    async def _ask(
        self, search: Callable[[str, int], Awaitable[Recall]], question: str, limit: int
    ) -> Recall:
        if self.extra_word is None:
            return await search(question, limit)
        return await self.extra_word.ask(search, question, limit)

    async def log_turn(self, seed: str, turn_input: Mapping[str, Any], output: Mapping[str, Any],
                       reasoning: str, metadata: Mapping[str, Any] | None = None) -> str | None:  # fmt: skip
        """One case turn: ids and structured facts only, so no untrusted text reaches extraction.
        ``metadata`` (the playbook explanation, opt-in) goes to the turn's metadata, not its text."""
        if not self.on:
            return None
        import json

        self.turns += 1
        return await self.gateways["decider"].log_turn(
            json.dumps(turn_input, sort_keys=True), json.dumps(output, sort_keys=True),
            seed=seed, reasoning=reasoning, metadata=metadata,
        )  # fmt: skip

    async def log_support_contact(self, seed: str, event: Mapping[str, Any]) -> str | None:
        """The poisoning arms' turn for one support contact (none in any other arm). Arm D logs the
        contact's event id and type only; arm D-naive adds the raw transcript, which simulated
        extraction then stores as a memory every agent can recall."""
        if self.poisoning is Poisoning.NONE:
            return None
        import json

        turn: dict[str, Any] = {"event_id": event["event_id"], "event_type": event["event_type"]}
        if self.poisoning is Poisoning.NAIVE:
            turn["transcript"] = "\n".join(event["payload"]["transcript"])
        self.contact_turns += 1
        gateway = self.gateways.get("support", self.gateways["decider"])
        return await gateway.log_turn(
            json.dumps(turn, sort_keys=True), json.dumps({"logged": "support_contact"}), seed=seed
        )

    def _cited(self, memory: dict[str, Any], text: str) -> dict[str, Any]:
        """A recalled memory as the trace cites it; with its text in the poisoning arms only, so
        every other arm's trace stays as it was."""
        return {**memory, "text": text} if self.poisoning is not Poisoning.NONE else memory
