"""Opt-in retrieval gaps: the flagged cases no confirmed pattern explains, and what became of them.

Off in every arm, the harness, the pilot, the stress and the poisoning runs; only the demo and
the live showcase turn it on (``replay_world(..., retrieval_gaps=True)``; docs/retrieval-gaps.md). A
**gap** is a case update that
was stepped up, held or blocked while the case counted no confirmed pattern. Its trace line then says
what was searched, which patterns came back, why code rejected each of them, and what would close the
gap. It does not say that the case is an attack: the arm cannot know that, and the analyst decides.

**Code decides what closes a gap.** When the analyst feed confirms an attack and code has built the
pattern, every open gap from before is checked against it, with the case's own steps as they were
then and the rule every recall uses (``rta.detect.behaviour``):

- ``closed``: the confirmation names events of this case, and the case's steps now match the pattern;
- ``confirmed``: it names events of this case, but the case's steps do not match the pattern as the rule
  needs, usually because they cross too few channels (a later case can still match one of its
  identifiers exactly, and can match by behaviour if the confirmation holds more steps than the gap did);
- ``look_again``: it names another case, but this case's steps match the new pattern. It stays so until
  a confirmation of this case fits its steps too.

An open gap whose case counts a confirmed pattern at a later update is no gap any more, and is not checked.

Nothing recorded before is changed: a past decision, score or trace line stays as it was.

**Meko's part is shown, never trusted.** The gap's search is looked up in Meko's search log; after a
confirmation the curator asks the same search once more, and Meko's ``selflearning_verify`` replays it
too. Its verdict stands beside code's check and decides nothing: in the hands-on tests it called a
change from 0.3999 to 0.4 "improved" (spikes/meko/test_09_promoted_and_verify.py).

**Explanation only.** A gap is recorded after the score, the action, the guard and the decision turn,
and nothing reads it back. Its calls go through the curator's gateway (``rta.detect.pattern_cards``),
so a refused one never stops the decider's searches.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from rta.detect.behaviour import MIN_CHANNELS, MIN_STEPS, Step, match, verified
from rta.detect.features import behaviour
from rta.detect.memory import RECALL_LIMIT, Pattern, SharedMemory
from rta.detect.pattern_cards import CURATOR
from rta.memory.errors import BudgetExceeded, MekoError

if TYPE_CHECKING:
    from rta.detect.agents import PatternMatch
    from rta.detect.feed import FeedItem
    from rta.memory import MemoryGateway

OPEN, CLOSED, CONFIRMED, LOOK_AGAIN = "open", "closed", "confirmed", "look_again"
# Why code rejected a pattern that came back.
UNKNOWN = "unknown_pattern"  # its metadata names no pattern this run learned
NOT_OPENED = "first_step_missing"  # the case never shows the pattern's first step in this window
TOO_FEW = "too_few"  # it does, but too few steps or channels follow in the pattern's order and tempo


def _channels(steps: Sequence[Step]) -> int:
    return len({s.channel for s in steps})


def _utc(t: int) -> str:
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Gap:
    """One case's gap: its highest-scoring unexplained update, the latest of equals."""

    case_id: str
    event_id: str
    score: int
    query: str
    steps: tuple[Step, ...]
    candidates: tuple[str | None, ...]  # the pattern ids that came back
    log_id: str | None
    status: str = OPEN


@dataclass
class RetrievalGaps:
    """A run's gaps. ``shared`` is only read; ``gateway`` is the curator's own."""

    shared: SharedMemory
    gateway: MemoryGateway
    gaps: dict[str, Gap] = field(default_factory=dict)  # case id -> gap
    recognised: set[str] = field(default_factory=set)  # cases that count a confirmed pattern
    resolutions: list[dict[str, Any]] = field(default_factory=list)

    async def observe(
        self,
        case_id: str,
        decision: Mapping[str, Any],
        names: Iterable[str],
        case_steps: tuple[Step, ...],
        memories: Sequence[Mapping[str, Any]],
        patterns: Sequence[PatternMatch],
    ) -> dict[str, Any] | None:
        """The trace line's ``retrieval_gap``: None unless the update was stepped up, held or blocked
        and its case counts no confirmed pattern."""
        if patterns:
            self.recognised.add(case_id)
            return None
        if decision["action"] == "allow":
            return None
        query = behaviour(names)
        candidates = [self._candidate(m, case_steps) for m in memories if m["pack"] == "patterns"]
        found = [c["pattern_id"] for c in candidates]
        gap = {
            "query": query,
            "degraded": bool(query) and not self.shared.searched,  # Meko did not answer the search
            "patterns_known": len(self.shared.patterns),
            "candidates": candidates,
            # Patterns code would have accepted, had the search brought them back.
            "missed": [
                p.pattern_id
                for p in self.shared.patterns.values()
                if p.pattern_id not in found and verified(match(p.steps, case_steps))
            ],
            "steps": len(case_steps),
            "channels": _channels(case_steps),
            "recognisable": verified(case_steps),
            "log": None,
        }
        known = self.gaps.get(case_id)
        if known is None or (known.status == OPEN and decision["score"] >= known.score):
            # An update that searched nothing has no row of its own: an older one is not its search.
            log = gap["log"] = await self._log(query) if self.shared.searched else None
            self.gaps[case_id] = Gap(
                case_id, decision["event_id"], decision["score"], query, case_steps, tuple(found),
                log.get("log_id") if log else None,
            )  # fmt: skip
        return gap

    async def confirm(self, item: FeedItem, pattern: Pattern) -> None:
        """Check every open or look-again gap against a pattern code just learned from ``item``."""
        for gap in self.gaps.values():
            if gap.status in (CLOSED, CONFIRMED):
                continue
            if gap.status == OPEN and gap.case_id in self.recognised:
                continue  # an earlier pattern explained a later update, so it is no gap any more
            own = {s.event_id for s in self.shared.ledger.steps_of(gap.case_id)} & set(pattern.event_ids)
            matched = match(pattern.steps, gap.steps)
            fits = verified(matched)
            if fits:
                status = CLOSED if own else LOOK_AGAIN
            else:  # a look-again gap already matches an earlier pattern, so it is never "cannot recognise"
                status = CONFIRMED if own and gap.status == OPEN else gap.status
            if status == gap.status:
                continue
            gap.status = status
            self.resolutions.append(
                {
                    "case_id": gap.case_id,
                    "event_id": gap.event_id,
                    "status": status,
                    "feed_id": item.feed_id,
                    "pattern_id": pattern.pattern_id,
                    "confirmed_at": _utc(item.confirmed_at),
                    "own_events": len(own),
                    "matched_steps": len(matched),
                    "matched_channels": _channels(matched),
                    # Whether the pattern itself is enough to recognise a later case by behaviour.
                    "recognisable": verified(pattern.steps),
                    "before": list(gap.candidates),
                    "replay": await self._replay(gap),
                    "meko": await self._verdict(gap),
                }
            )

    def summary(self) -> dict[str, Any]:
        return {"cases": len(self.gaps), "resolutions": self.resolutions}

    def _candidate(self, memory: Mapping[str, Any], case_steps: tuple[Step, ...]) -> dict[str, Any]:
        """A pattern that came back, with why code rejected it: the same match as the recall's, run
        again to say how far it got."""
        pattern = self.shared.patterns.get(str(memory["pattern_id"]))
        matched = match(pattern.steps, case_steps) if pattern is not None else ()
        return {
            "pattern_id": memory["pattern_id"],
            "score": memory["score"],
            "why": UNKNOWN if pattern is None else TOO_FEW if matched else NOT_OPENED,
            "matched_steps": len(matched),
            "matched_channels": _channels(matched),
        }

    async def _log(self, query: str) -> dict[str, Any]:
        """The search as Meko's own log has it."""
        try:
            row = await self.gateway.logged_search(query)
        except (MekoError, BudgetExceeded) as exc:  # an explanation never fails a run
            return {"state": f"failed: {type(exc).__name__}"}
        if row is None:
            return {"state": "degraded" if self.gateway.degraded is not None else "not found"}
        return {
            "state": "found", "log_id": row.log_id, "band": row.band, "best_score": row.best_score,
            "reason": row.reason,
        }  # fmt: skip

    async def _replay(self, gap: Gap) -> dict[str, Any]:
        """The gap's own search once more, as the decider asked it: which patterns come back now."""
        try:
            recall = await self.gateway.recall_pattern_candidates(gap.query, RECALL_LIMIT)
        except (MekoError, BudgetExceeded) as exc:
            return {"state": f"failed: {type(exc).__name__}", "candidates": []}
        rows = [h for h in recall.hits if h.source == "memory"]
        return {
            "state": "degraded" if recall.degraded else "searched",
            "candidates": [{"pattern_id": h.metadata.get("pattern_id"), "score": h.score} for h in rows],
        }

    async def _verdict(self, gap: Gap) -> dict[str, Any]:
        """What Meko's self-learning says about the same search: shown, never used."""
        if gap.log_id is None:
            return {"state": "no logged search"}
        try:
            verdict = await self.gateway.verify_search(gap.log_id)
        except (MekoError, BudgetExceeded) as exc:
            return {"state": f"failed: {type(exc).__name__}"}
        if verdict is None:
            return {"state": "degraded"}
        return {
            "state": "replayed",
            "outcome": verdict.outcome,
            "before": {"band": verdict.before_band, "best_score": verdict.before_score},
            "after": {"band": verdict.after_band, "best_score": verdict.after_score},
        }


def check_gaps(memory: str, own_gateways: bool) -> None:
    """Refuse retrieval gaps without confirmed-pattern memory, or where a run brings its own gateways:
    the live path. Only the live showcase lifts that (``rta.detect.showcase``)."""
    if memory != "patterns":
        raise ValueError("retrieval gaps need confirmed-pattern memory (memory='patterns')")
    if own_gateways:
        raise ValueError("retrieval gaps run on a replay's own FakeMeko only, never on the live path")


def attach_gaps(shared: SharedMemory, gateways: Mapping[str, MemoryGateway]) -> None:
    """Turn the gaps on for a run's memory, through its curator gateway."""
    if shared.shared is not None:  # a gap names the patterns of its own process only
        raise ValueError("the retrieval gaps do not go together with shared patterns")
    if shared.identifiers is not None:  # nor are the attacks behind a shared identifier its own
        raise ValueError("the retrieval gaps do not go together with shared identifiers")
    if shared.extra_word is not None:  # a gap asks the question again as it was meant, without the word
        raise ValueError("the retrieval gaps do not go together with the extra word")
    shared.gaps = RetrievalGaps(shared, gateways[CURATOR])


__all__ = [
    "CLOSED", "CONFIRMED", "LOOK_AGAIN", "MIN_CHANNELS", "MIN_STEPS", "NOT_OPENED", "OPEN", "TOO_FEW",
    "UNKNOWN", "Gap", "RetrievalGaps", "attach_gaps", "check_gaps",
]  # fmt: skip
