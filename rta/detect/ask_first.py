"""Ask for more proof when an exact match is all the detector has (docs/ask-on-exact-match.md holds the rule,
committed before this module and before any count).

An opt-in variant, off in every arm, the demo and the showcase. An exact match of a remembered identifier
allows a block by itself (``rta.detect.pipeline.score_case``). With :class:`AskFirst` it does not: a hold or
block becomes a step-up while all of these hold for the case:

1. it has an exact match, and without the points for it the score is below the cutoff;
2. its steps have not followed a confirmed attack (no verified behaviour match);
3. fewer than two channels reach ``INDEPENDENT_RISK`` from the customer's **own** signals, those that the
   matched identifier does not already say (``IMPLIED``);
4. since its first question, no event raised an own signal that the case did not show then;
5. it has matched one remembered identifier only.

Once one of 1-5 fails, the case is **released**: its actions are today's until it ends. Scores, cases and
memory never change, and an action is never raised. The decision turn has no action, except with the opt-in
complete decision turns, which then name the step-up. The own signals are weighed by the fixed rules, so the
variant is for rules agents only, and it reads the identifiers kept in process: the opt-in shared identifiers
(``rta.detect.shared_identifiers``) are refused beside it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rta.detect.features import CHANNELS, OPEN_CASE_AT, WEIGHTS, Features, Signal, entities, risk_of_weight

if TYPE_CHECKING:
    from rta.detect.agents import Observation, PatternMatch
    from rta.detect.memory import SharedMemory
    from rta.detect.pipeline import Case

# What a remembered identifier already says, by its kind (``rta.detect.features.entities``): a signal on an
# event that uses the identifier is not the customer's own when it is listed here.
IMPLIED: dict[str, frozenset[str]] = {
    "device": frozenset({"new_device", "device_reuse"}),
    "payee": frozenset({"new_payee", "payee_reuse"}),
    "ip": frozenset({"hosting_ip", "foreign_geo"}),
    "caller": frozenset({"unregistered_caller", "caller_reuse"}),
}


@dataclass(frozen=True)
class AskRule:
    """The main variant by default; the page names the two others."""

    name: str = "variant"
    watch: bool = True  # point 4
    weight_4: bool = False  # point 3 with OPEN_CASE_AT in any channels instead of two channels


VARIANT = AskRule()
NO_WATCH = AskRule("without point 4", watch=False)
WEIGHT_4 = AskRule("own weight 4 is enough", weight_4=True)


@dataclass
class _State:
    matched: set[tuple[str, str]] = field(default_factory=set)  # the remembered identifiers of the case
    behaviour: bool = False
    asked: str | None = None  # the event of the first question
    shown: frozenset[str] = frozenset()  # the own signals at that question
    released: str | None = None  # why the case is treated as today


class AskFirst:
    """One instance per run, given to ``Pipeline``. ``review`` runs once per case update, after the score."""

    def __init__(self, rule: AskRule = VARIANT) -> None:
        self.rule = rule
        self._states: dict[str, _State] = {}

    def review(
        self,
        case: Case,
        event: Mapping[str, Any],
        window: Sequence[Signal],
        verified: Sequence[PatternMatch],
        observations: Sequence[Observation],
        *,
        cutoff: int,
        memory: SharedMemory,
        features: Features,
        events: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Update the case's state; returns what the trace shows of it."""
        from rta.detect.pipeline import score_case

        state = self._states.setdefault(case.case_id, _State())
        day0 = features.day0_devices.get(case.account_id, frozenset())
        state.matched |= memory.remembered(event, day0)
        state.behaviour |= bool(verified)
        own = own_signals(window, events, state.matched, day0)
        names = frozenset(s.name for s in own)
        without = score_case(list(observations), [], case.corroboration)[0]
        if state.released is None and state.matched:
            new = {s.name for s in own if s.event_id == event["event_id"]} - state.shown
            if without >= cutoff:
                state.released = "score without the match"
            elif state.behaviour:
                state.released = "behaviour match"
            elif len(state.matched) > 1:
                state.released = "second identifier"
            elif self._enough(own):
                state.released = "own signs"
            elif self.rule.watch and state.asked is not None and new:
                state.released = "new sign after the question"
            elif state.asked is None and case.score >= cutoff:
                state.asked, state.shown = event["event_id"], names
        return {
            "rule": self.rule.name,
            "identifiers": sorted({kind for kind, _ in state.matched}),
            "own_signals": sorted(names),
            "score_without_the_match": without,
            "asked_at": state.asked,
            "as_today_because": state.released,
        }

    def _enough(self, own: Sequence[Signal]) -> bool:
        from rta.detect.pipeline import INDEPENDENT_RISK

        if self.rule.weight_4:
            return Features.window_score(list(own)) >= OPEN_CASE_AT
        risks = (
            risk_of_weight(sum(WEIGHTS[name] for name in {s.name for s in own if s.channel == channel}))
            for channel in CHANNELS
        )
        return sum(risk >= INDEPENDENT_RISK for risk in risks) >= 2

    def action(self, action: str, case: Case | None) -> str:
        """Today's ``action``, or a step-up where the rule asks."""
        if case is None or action not in ("hold", "block"):
            return action
        state = self._states.get(case.case_id)
        return "step_up" if state is not None and state.asked and state.released is None else action


def own_signals(
    window: Sequence[Signal],
    events: Mapping[str, Mapping[str, Any]],
    matched: set[tuple[str, str]],
    day0_devices: frozenset[str],
) -> list[Signal]:
    """The signals of the window that no identifier the case has matched already says on the same event."""
    own = []
    for s in window:
        kinds = {pair[0] for pair in entities(events[s.event_id], day0_devices).items() if pair in matched}
        if not any(s.name in IMPLIED[kind] for kind in kinds):
            own.append(s)
    return own
