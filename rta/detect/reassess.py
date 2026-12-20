"""Step-up reassessment (v2, opt-in; docs/v2-novel-detection.md).

After the baseline first steps up an event in a case, later events of the same case may justify a
hold, but only on **new corroborating evidence**: the later event itself must raise an evidence
kind (``rta.detect.anomaly``) that the case had not shown before, and the local score must reach
``reassess_at`` with evidence from at least two channels.

"Shown before" covers the whole case, not only the scorer's window: every kind raised by an event
of the case, plus the kinds active in the window when the case's first event arrived. Each case
gets at most one reassessment, anchored at its first step-up. It ends for good when it escalates,
when its window ends, or when the baseline holds or blocks; a continuing step-up in the same case
never starts another.

What never escalates:

- the step-up event itself, a repeated or standing step-up, or a later event that raises no
  evidence or only kinds the case already showed;
- elapsed time, or the absence of a challenge outcome: a missing outcome is never read as a
  failed challenge (the world has no outcome events, and silence proves nothing);
- another case, another account, or an event after the reassessment ended.

The baseline's case and action come from its saved decision for the same event, which the
baseline produced from the events up to that one. The reassessment reads no label.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from rta.detect.anomaly import FROZEN, STAGE, AnomalyParams, Assessment
from rta.detect.features import epoch


@dataclass
class CaseState:
    case_id: str
    seen: set[str]  # every evidence kind the case has shown so far
    started: tuple[int, str] | None = None  # the case's first step-up
    closed: bool = False  # the reassessment escalated, expired or met a baseline hold or block


class Reassessor:
    """One instance per world. Call ``observe`` once per event, in replay order."""

    def __init__(self, *, params: AnomalyParams = FROZEN) -> None:
        self.params = params
        self.cases: dict[str, CaseState] = {}
        self.last: tuple[int, str] | None = None

    def observe(self, event: Mapping[str, Any], decision: Mapping[str, Any], assessment: Assessment) -> bool:
        """True when this event justifies a hold on top of the baseline's ``decision``."""
        if decision["event_id"] != event["event_id"] or assessment.event_id != event["event_id"]:
            raise ValueError("reassessment needs the decision and assessment of the same event")
        t = epoch(event["ts"])
        key = (t, event["event_id"])
        if self.last is not None and key <= self.last:
            raise ValueError("reassessment events must follow replay order")
        self.last = key
        account = event["account_id"]
        case, action = decision.get("case_id"), decision["action"]
        if case is None:
            self.cases.pop(account, None)
            return False
        state = self.cases.get(account)
        if state is None or state.case_id != case:
            state = self.cases[account] = CaseState(case, set(assessment.kinds - assessment.current))
        fresh = {k for k in assessment.current - state.seen if STAGE[k] in self.params.reassess_stages}
        state.seen |= assessment.current
        if state.closed:
            return False
        if action in ("hold", "block"):
            state.closed = True
            return False
        if state.started is not None:
            if t - state.started[0] > self.params.window_seconds:
                state.closed = True
                return False
            if fresh and assessment.score >= self.params.reassess_at and len(assessment.channels) >= 2:
                state.closed = True
                return True
            return False
        if action == "step_up":
            state.started = key
        return False
