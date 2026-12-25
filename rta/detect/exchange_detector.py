"""One detector in the exchange (``rta.detect.exchange``, docs/exchange.md): its memory and its pipeline.

Off in every arm: nothing but :func:`exchange_memory` makes this memory, and ``Pipeline`` stays as it is.

**When the withdrawals are read.** Before anything recalled from Meko can count: before every search for
patterns, and before a decision on a case in which a pattern already counts. One listing of the patterns
datapack, at most once per second of the world's clock.

**When they cannot be read** (an error, a quota, an incomplete listing), nothing that came back from Meko
counts until they can. The detector then decides as it would without Meko: it may miss an attack that a
pattern would have caught, and it never blocks a customer on a pattern that may have been taken back.

**A withdrawal reaches open cases too.** The pattern is taken out of an open case at the case's next event,
and the case is scored again from the agents' last observations, by the same rule (:class:`ExchangePipeline`).
What was decided before stays as it was. The exact identifiers of a withdrawn confirmation are forgotten.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rta.detect.agents import Observation
from rta.detect.behaviour import Corroboration, Step
from rta.detect.exchange import MAX_PARENTS, Exchange, Ref, identity
from rta.detect.features import WINDOW_SECONDS, Features, epoch
from rta.detect.feed import FeedItem
from rta.detect.memory import MemoryMode, Pattern, SharedMemory
from rta.detect.pipeline import Case, PatternMatch, Pipeline, RunResult, score_case
from rta.memory import MekoError, MemoryGateway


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
    _read_at: int | None = None

    @property
    def exchange(self) -> Exchange:
        assert isinstance(self.shared, Exchange)  # noqa: S101 - exchange_memory set it
        return self.shared

    async def refresh(self, t: int) -> None:
        """Read the withdrawals, unless they were read for this second already."""
        if self._read_at == t:
            return
        try:
            listing = await self.gateways["decider"].list_memories("patterns")
        except MekoError:
            listing = None
        self.listings += 1
        # A page that changed while the pages were read can hide a memory: then nothing was read.
        if listing is not None and len({memory.id for memory in listing.memories}) < listing.total:
            listing = None
        self.unread += listing is None
        self._read_at = t if listing is not None else None
        before = len(self.exchange.withdrawn)
        self.exchange.read(None if listing is None else [memory.text for memory in listing.memories])
        if len(self.exchange.withdrawn) > before:
            self._forget()

    def _forget(self) -> None:
        """The exact identifiers of the confirmations that still stand."""
        self._indicators.clear()
        for name, pattern in self.patterns.items():
            if self.exchange.standing(name, "indicator") is None:
                for pair in pattern.indicators:
                    self._indicators.setdefault(pair, name)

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
        """Take a confirmation back, here at once. Whether the statement is in Meko, where the other detectors
        read it: if not, call this again."""
        ref, text = self.exchange.withdraw(item.feed_id, item.at, item.reason, item.run)
        self._forget()
        written = await self.gateways["decider"].write_pattern(f"withdraw:{ref.run}:{ref.pattern_id}", text)
        self.writes += written is not None
        return written is not None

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
        if options.get("records") is not None or options.get("ask") is not None:
            raise ValueError("the exchange does not go together with complete decision turns or asking first")
        if memory.identifiers is not None:  # a withdrawal would not reach the shared identifiers
            raise ValueError("the exchange does not go together with the shared identifiers")
        super().__init__(accounts, agents, memory, feed, run_id=run_id, **options)
        self.withdrawals = sorted(withdrawals, key=lambda item: item.at)
        self.revisions: list[dict[str, Any]] = []  # the open cases that lost a pattern
        self._observed: dict[str, list[Observation]] = {}  # case id -> the agents' last observations

    async def run(self, events: list[Mapping[str, Any]]) -> RunResult:
        result = await super().run(events)
        result.stats["exchange"] = self.summary()
        return result

    def summary(self) -> dict[str, Any]:
        return {
            **self.memory.exchange.summary(),
            "listings": self.memory.listings,
            "listings_unread": self.memory.unread,
            "revisions": self.revisions,
        }

    async def _deliver_feed(self, before: int | None) -> None:
        """The analyst's confirmations and withdrawals in the order of time, a confirmation first."""
        while self.withdrawals and (before is None or self.withdrawals[0].at < before):
            item = self.withdrawals.pop(0)
            await super()._deliver_feed(item.at + 1)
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
            self._revise(case, event)
        await super()._handle(event)

    def _revise(self, case: Case, event: Mapping[str, Any]) -> None:
        """Take out the patterns that must not count any more, and score the case without them."""
        exchange = self.memory.exchange
        lost = {name: why for name, match in case.patterns.items()
                if (why := exchange.standing(name, match.how)) is not None}  # fmt: skip
        if not lost:
            return
        case.patterns = {name: match for name, match in case.patterns.items() if name not in lost}
        patterns, before = list(case.patterns.values()), case.score
        observations = self._observed[case.case_id]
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

    async def _update(
        self, case: Case, event: Mapping[str, Any], window: list, hits: list[PatternMatch]
    ) -> None:
        await super()._update(case, event, window, hits)
        line, exchange, memory = self.traces[-1], self.memory.exchange, self.memory
        self._observed[case.case_id] = [Observation.model_validate(o) for o in line["observations"]]
        line["lineage"] = [exchange.explain(name) for name in case.patterns]
        counted = (*memory.counted.get(case.case_id, ()), *(exchange.ref(name) for name in case.patterns))
        memory.counted[case.case_id] = tuple(dict.fromkeys(counted))
