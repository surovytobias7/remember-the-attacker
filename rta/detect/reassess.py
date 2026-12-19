"""Step-up reassessment (v2, opt-in; docs/v2-novel-detection.md).

After the baseline steps up an event in a case, later events of the same case may justify a hold,
but only on **new corroborating evidence**: the later event itself must raise an evidence kind
(``rta.detect.anomaly``) that the case had not shown up to and including the step-up, and the local
score must reach ``reassess_at`` with evidence from at least two channels.

What never escalates:

- the step-up event itself, a repeated or standing step-up, or a later event that raises no
  evidence or only kinds already seen while the step-up was pending;
- elapsed time, or the absence of a challenge outcome: a missing outcome is never read as a
  failed challenge (the world has no outcome events, and silence proves nothing);
- another case, another account, or an event after the pending step-up expired.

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
class PendingStepUp:
    case_id: str
    started: tuple[int, str]
    seen: set[str]  # kinds active at the step-up, plus kinds already seen since


class Reassessor:
    """One instance per world. Call ``observe`` once per event, in replay order."""

    def __init__(self, *, params: AnomalyParams = FROZEN) -> None:
        self.params = params
        self.pending: dict[str, PendingStepUp] = {}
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
        pending = self.pending.get(account)
        if pending is not None and (
            case != pending.case_id
            or action in ("hold", "block")
            or t - pending.started[0] > self.params.window_seconds
        ):
            del self.pending[account]
            pending = None
        if pending is not None:
            fresh = {k for k in assessment.current - pending.seen if STAGE[k] in self.params.reassess_stages}
            pending.seen |= assessment.current
            if fresh and assessment.score >= self.params.reassess_at and len(assessment.channels) >= 2:
                del self.pending[account]
                return True
            return False
        if action == "step_up" and case is not None:
            self.pending[account] = PendingStepUp(case, key, set(assessment.kinds))
        return False
