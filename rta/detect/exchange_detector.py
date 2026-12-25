"""One detector in the exchange (``rta.detect.exchange``, docs/exchange.md): its memory and its pipeline.

Off in every arm: nothing but :func:`exchange_memory` makes this memory, and ``Pipeline`` stays as it is.

**When the withdrawals are read.** Before anything recalled from Meko can count: before every search for
patterns, and before a decision on a case in which a pattern already counts. That is one listing of the
patterns datapack (two if it has more than one page); a second event in the same second of the world's clock
uses the last one, if it succeeded.

**When they cannot be read** (an error, a quota, an incomplete listing), no pattern that came back from Meko
counts until they can. The detector then decides as it would without the patterns: it may miss an attack that
one would have caught, and it never blocks a customer on a pattern that may have been taken back.

**A withdrawal reaches open cases too.** The pattern is taken out of an open case at the case's next event.
The agents then look at the case again without it, and it is scored by the same rule
(:class:`ExchangePipeline`). What was decided before stays as it was. The exact identifiers of a withdrawn
confirmation are forgotten. If that event says nothing new, its decision has no trace line of its own and says
``agent_called: false``, as for every quiet event; :attr:`ExchangePipeline.revisions` names it.

**What cannot count takes no place in a search.** A search returns three memories. If withdrawn patterns,
planted copies of them, the withdrawals themselves or patterns of a signer that is not trusted are among them,
the detector asks for as many more (:data:`MAX_MORE` at most) and goes on with the first three others.

**A withdrawal can come too early.** A detector can withdraw a pattern of its earlier run only once a search
has returned it. Until then the withdrawal waits, and the summary names it. It is made as soon as a search
returns the pattern, before the pattern can count.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rta.detect.agents import CaseView, Observation, safe_facts
from rta.detect.behaviour import Corroboration, Step
from rta.detect.exchange import (
    MAX_PARENTS,
    UNKNOWN_SIGNER,
    WITHDRAWAL,
    WITHDRAWN,
    Exchange,
    Ref,
    identity,
)
from rta.detect.exchange_record import ExchangeRecords
from rta.detect.features import CHANNELS, WINDOW_SECONDS, Features, Signal, epoch
from rta.detect.feed import FeedItem
from rta.detect.memory import MemoryMode, Pattern, SharedMemory
from rta.detect.pipeline import Case, PatternMatch, Pipeline, RunResult, score_case
from rta.memory import MekoError, MemoryGateway, MemoryHit, Recall

MAX_MORE = 20  # how many memories that cannot count a search can look past


@dataclass(frozen=True)
class Withdrawal:
    """An analyst takes a confirmation of this detector back."""

    feed_id: str
    at: int  # epoch seconds
    reason: str = "genuine_customer"  # one of ``rta.detect.exchange.REASONS``
    run: str | None = None  # an earlier run of this detector, if the confirmation was given there


@dataclass
class ExchangeMemory(SharedMemory):
    """Arm C's memory with the exchange in it. Made by :func:`exchange_memory` only."""

    counted: dict[str, tuple[Ref, ...]] = field(default_factory=dict)  # case id -> what counted in it
    listings: int = 0
    unread: int = 0  # how many of them failed
    more: int = 0  # how many more results than usual a search for patterns asks for
    unpublished: dict[Ref, str] = field(default_factory=dict)  # own withdrawals not known to be in Meko
    waiting: list[Withdrawal] = field(default_factory=list)  # of an earlier run's pattern, not read yet
    _read_at: int | None = None
    _attempts: int = 0

    @property
    def exchange(self) -> Exchange:
        assert isinstance(self.shared, Exchange)  # noqa: S101 - exchange_memory set it
        return self.shared

    async def refresh(self, t: int) -> None:
        """Read the withdrawals, unless they were read for this second already. An own withdrawal that did not
        reach Meko is sent again first."""
        if self._read_at == t:
            return
        for ref in list(self.unpublished):
            await self._publish(ref)
        texts = await self._texts()
        self.listings += 1
        self.unread += texts is None
        self._read_at = None if texts is None else t
        before = len(self.exchange.withdrawn)
        self.exchange.read(texts)
        if len(self.exchange.withdrawn) > before:
            self._forget()

    async def _texts(self) -> list[str] | None:
        """Every text of the patterns datapack, or None. Pages that change while they are read can hide a
        memory, so a listing of several pages counts only if the next one is the same."""
        try:
            first = again = await self.gateways["decider"].list_memories("patterns")
            if first is not None and first.pages > 1:
                again = await self.gateways["decider"].list_memories("patterns")
        except MekoError:
            return None
        if first is None or again is None or set(first.memories) != set(again.memories):
            return None
        return (
            [m.text for m in again.memories] if len({m.id for m in again.memories}) == again.total else None
        )

    def _forget(self) -> None:
        """The exact identifiers of the confirmations that still stand."""
        self._indicators.clear()
        for name, pattern in self.patterns.items():
            if self.exchange.standing(name, "indicator") is None:
                for pair in pattern.indicators:
                    self._indicators.setdefault(pair, name)

    async def _ask(
        self, search: Callable[[str, int], Awaitable[Recall]], question: str, limit: int
    ) -> Recall:
        """A search for patterns in which those that cannot count take no place: it asks for as many
        more as it finds, up to :data:`MAX_MORE`. They stay in the answer, so the trace names them."""
        if search != self.gateways["decider"].recall_pattern_candidates:
            return await super()._ask(search, question, limit)
        while True:
            recall = await super()._ask(search, question, limit + self.more)
            back = [self._cannot_count(hit) for hit in recall.hits]
            if await self._withdraw_what_waited():
                back = [self._cannot_count(hit) for hit in recall.hits]
            if sum(back) <= self.more or self.more == MAX_MORE:
                break
            self.more = min(sum(back), MAX_MORE)
            self.recalls += 1
        if not self.more:
            return recall
        kept, places = [], Counter[str]()
        for hit, withdrawn in zip(recall.hits, back, strict=True):
            places[hit.source] += not withdrawn
            if withdrawn or places[hit.source] <= limit:
                kept.append(hit)
        return Recall(tuple(kept), recall.degraded)

    async def _withdraw_what_waited(self) -> bool:
        """Make the withdrawals whose pattern the last search returned, before that pattern can count."""
        due = [i for i in self.waiting if self.exchange.signed_for(i.feed_id, i.run) is not None]
        for item in due:
            self.waiting.remove(item)
            await self.withdraw(item)
        return bool(due)

    def _cannot_count(self, hit: MemoryHit) -> bool:
        """Whether a memory is a withdrawal, a withdrawn pattern or a copy of one, or signed by somebody whom
        this detector does not trust."""
        if hit.text.startswith(WITHDRAWAL):
            return True
        return self.exchange.rebuild(hit, {})[1].get("rejected") in (WITHDRAWN, UNKNOWN_SIGNER)

    async def recall(
        self, case_id: str, account_id: str, names: set[str], case_steps: tuple[Step, ...], t: int
    ) -> tuple[list[dict[str, Any]], list[PatternMatch], Corroboration | None]:
        if names:
            await self.refresh(t)
        return await super().recall(case_id, account_id, names, case_steps, t)

    async def learn(
        self, item: FeedItem, features: Features, events: Mapping[str, Mapping[str, Any]]
    ) -> Pattern | None:
        """Sign the confirmation with its parents: the patterns that counted in a case of its events (the
        first ``MAX_PARENTS`` of them)."""
        cases = dict.fromkeys(self.ledger.case_of(i) for i in item.event_ids)
        parents = dict.fromkeys(ref for case in cases if case for ref in self.counted.get(case, ()))
        self.exchange.confirming = (item.confirmed_at, tuple(parents)[:MAX_PARENTS])
        try:
            return await super().learn(item, features, events)
        finally:
            self.exchange.confirming = None

    async def withdraw(self, item: Withdrawal) -> bool:
        """Take a confirmation back, here at once. The answer is whether the statement reached Meko, where the
        other detectors read it. If not, it stays in :attr:`unpublished`, and every :meth:`refresh` sends it
        again."""
        ref, text = self.exchange.withdraw(item.feed_id, item.at, item.reason, item.run)
        self._forget()
        self.unpublished[ref] = text
        return await self._publish(ref)

    async def _publish(self, ref: Ref) -> bool:
        """Every attempt has a key of its own: a write that may have been stored is never sent again under the
        same one, and a second copy of a statement does no harm."""
        self._attempts += 1
        key = f"withdraw:{ref.run}:{ref.pattern_id}:{self._attempts}"
        try:
            written = await self.gateways["decider"].write_pattern(key, self.unpublished[ref])
        except MekoError:
            return False
        if written is None:
            return False
        self.writes += 1
        del self.unpublished[ref]
        return True

    async def log_turn(self, seed: str, turn_input: Mapping[str, Any], output: Mapping[str, Any],
                       reasoning: str, metadata: Mapping[str, Any] | None = None) -> str | None:  # fmt: skip
        """The decision turn with the lineage of the patterns that counted, in its metadata."""
        if names := turn_input.get("pattern_ids"):
            metadata = {**(metadata or {}), "lineage": [self.exchange.explain(name) for name in names]}
        return await super().log_turn(seed, turn_input, output, reasoning, metadata)


def exchange_memory(
    gateways: Mapping[str, MemoryGateway], key: bytes | None = None, trust: Mapping[str, str] | None = None
) -> ExchangeMemory:
    """An empty detector's memory in the exchange. ``key`` and ``trust`` replace the settings."""
    if key is None or trust is None:
        key, trust = identity()
    decider = gateways["decider"]
    if not decider.run_id:
        raise ValueError(
            "the exchange names the run that confirmed a pattern, so the detector needs a run id"
        )
    memory = ExchangeMemory(MemoryMode.PATTERNS, gateways)
    memory.shared = Exchange(  # type: ignore[assignment]
        str(decider.datapacks.patterns), decider.run_id, decider.agent_id, key, dict(trust)
    )
    return memory


class ExchangePipeline(Pipeline):
    """The detector's pipeline, which also takes withdrawals from its analyst and from Meko."""

    memory: ExchangeMemory

    def __init__(
        self,
        accounts: list[Mapping[str, Any]],
        agents: Mapping[str, Any],
        memory: ExchangeMemory,
        feed: list[FeedItem],
        *,
        run_id: str,
        withdrawals: Sequence[Withdrawal] = (),
        **options: Any,
    ) -> None:
        records = options.get("records")
        if records is not None and not isinstance(records, ExchangeRecords):  # they would name no signer
            raise ValueError(
                "the exchange needs complete decision turns of its own (rta.detect.exchange_record)"
            )
        if options.get("ask") is not None:
            raise ValueError("the exchange does not go together with asking first")
        if memory.identifiers is not None:  # a withdrawal would not reach the shared identifiers
            raise ValueError("the exchange does not go together with the shared identifiers")
        super().__init__(accounts, agents, memory, feed, run_id=run_id, **options)
        self.withdrawals = sorted(withdrawals, key=lambda item: item.at)
        self.revisions: list[dict[str, Any]] = []  # the open cases that lost a pattern
        if records is not None:
            records.revisions = self.revisions
        self._windows: dict[str, list[Signal]] = {}  # case id -> what the agents last looked at

    async def run(self, events: list[Mapping[str, Any]]) -> RunResult:
        result = await super().run(events)
        result.stats["exchange"] = self.summary()
        return result

    def summary(self) -> dict[str, Any]:
        return {
            **self.memory.exchange.summary(),
            "listings": self.memory.listings,
            "listings_unread": self.memory.unread,
            "withdrawals_not_in_meko": [
                self.memory.exchange.known[ref].name for ref in self.memory.unpublished
            ],
            "withdrawals_waiting": [item.feed_id for item in self.memory.waiting],
            "revisions": self.revisions,
        }

    async def _deliver_feed(self, before: int | None) -> None:
        """The analyst's confirmations and withdrawals in the order of time, a confirmation first."""
        while self.withdrawals and (before is None or self.withdrawals[0].at < before):
            item = self.withdrawals.pop(0)
            await super()._deliver_feed(item.at + 1)
            earlier = item.run not in (None, self.run_id)
            if earlier and self.memory.exchange.signed_for(item.feed_id, item.run) is None:
                self.memory.waiting.append(item)
            else:
                await self.memory.withdraw(item)
        await super()._deliver_feed(before)

    async def _handle(self, event: Mapping[str, Any]) -> None:
        t, account_id = epoch(event["ts"]), event["account_id"]
        await self._deliver_feed(t)
        case = self.cases.get(account_id)
        if case is not None and (not case.patterns or t - case.last_signal_t > WINDOW_SECONDS):
            case = None  # no pattern counts in it, or it is over
        day0 = self.features.day0_devices.get(account_id, frozenset())
        if case is not None or self.memory.indicator_matches(event, day0):
            await self.memory.refresh(t)
        if case is not None:
            await self._revise(case, event)
        await super()._handle(event)

    async def _revise(self, case: Case, event: Mapping[str, Any]) -> None:
        """Take out the patterns that must not count any more, and let the agents look at the case again
        without them: a model agent is told which patterns count."""
        exchange = self.memory.exchange
        lost = {name: why for name, match in case.patterns.items()
                if (why := exchange.standing(name, match.how)) is not None}  # fmt: skip
        if not lost:
            return
        case.patterns = {name: match for name, match in case.patterns.items() if name not in lost}
        patterns, before = list(case.patterns.values()), case.score
        observations = await self._observe(case, tuple(patterns))
        case.score, case.guard_ok = score_case(observations, patterns, case.corroboration)
        case.evidence_ids = tuple(dict.fromkeys(
            [i for part in (observations, patterns) for one in part for i in one.evidence_ids]
            + list(case.corroboration.evidence_ids if case.corroboration else ())
        ))  # fmt: skip
        self.revisions.append(
            {
                "event_id": event["event_id"], "ts": event["ts"], "case_id": case.case_id,
                "patterns": [{**exchange.explain(name), "rejected": why} for name, why in lost.items()],
                "score_before": before, "score": case.score,
            }
        )  # fmt: skip

    async def _observe(self, case: Case, patterns: tuple[PatternMatch, ...]) -> list[Observation]:
        """What the agents say of the case's last update when only ``patterns`` count (as in ``_update``)."""
        found = []
        for channel in CHANNELS:
            own = tuple(s for s in self._windows[case.case_id] if s.channel == channel)
            facts = {i: safe_facts(self.events[i]) for i in dict.fromkeys(s.event_id for s in own)}
            view = CaseView(case.case_id, channel, own, facts, patterns)
            found.append(await self.agents[channel].observe(view))
            self._agent_calls += 1
            if self.trace is not None:
                await self.trace.flush_tokens()  # as in _update
        return found

    async def _update(
        self, case: Case, event: Mapping[str, Any], window: list, hits: list[PatternMatch]
    ) -> None:
        await super()._update(case, event, window, hits)
        line, exchange, memory = self.traces[-1], self.memory.exchange, self.memory
        self._windows[case.case_id] = list(window)
        line["lineage"] = [exchange.explain(name) for name in case.patterns]
        counted = (*memory.counted.get(case.case_id, ()), *(exchange.ref(name) for name in case.patterns))
        memory.counted[case.case_id] = tuple(dict.fromkeys(counted))
