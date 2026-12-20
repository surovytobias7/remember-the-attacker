"""Gated step-up reassessment (v2, opt-in; docs/v2-novel-detection.md, "Gated reassessment").

Version ``reassess-gated-v1``. It is the frozen step-up reassessment (``rta.detect.reassess``, with
the frozen scorer ``rta.detect.anomaly``) plus three optional precision gates:

- **session gate** (``same_agent``): a session continued on another fingerprint raises ``session``
  evidence only when the user agent family or the operating system changed too. A browser or app
  update changes the fingerprint and keeps both.
- **trigger gate**: only the evidence kinds in ``triggers`` can be the new evidence that escalates a
  case. The others still count in the score.
- **cross-channel gate**: the new evidence must arrive on a channel other than the channel of the
  case's first step-up.

A trigger a gate rejects does not end the reassessment; a later event in the window may still
escalate. As in the frozen reassessment, every kind an event raises counts as shown for the rest
of the case, rejected or not, so a rejected kind is never new again in that case. With every gate
off, the gated reassessment holds exactly the events the frozen one holds (a test checks this).
Neither module of the frozen policy is changed, and the frozen pipeline imports neither.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rta.detect.anomaly import FROZEN, STAGE, AnomalyParams, AnomalyScorer, Assessment
from rta.detect.features import epoch

VERSION = "reassess-gated-v1"
ALL_KINDS = frozenset(STAGE)
NO_TRANSFER_NEW = ALL_KINDS - {"transfer_new"}
SESSION_GATES = ("off", "same_agent")


@dataclass(frozen=True)
class GatedParams:
    base: AnomalyParams = FROZEN  # scorer weights, window and reassess_at
    session_gate: str = "off"
    triggers: frozenset[str] = ALL_KINDS
    cross_channel: bool = False
    version: str = VERSION

    def __post_init__(self) -> None:
        if self.session_gate not in SESSION_GATES:
            raise ValueError(f"unknown session gate {self.session_gate!r}")
        if not self.triggers <= ALL_KINDS:
            raise ValueError(f"unknown trigger kinds {sorted(self.triggers - ALL_KINDS)}")

    @property
    def gates_on(self) -> int:
        return (self.session_gate != "off") + (self.triggers != ALL_KINDS) + self.cross_channel


# Every gate off: the frozen reassessment (a test checks they hold the same events).
UNGATED = GatedParams()


class GatedScorer(AnomalyScorer):
    """The frozen scorer, with the optional session gate."""

    def __init__(self, accounts: Sequence[Mapping[str, Any]], *, params: GatedParams = UNGATED) -> None:
        super().__init__(accounts, params=params.base)
        self.gated = params
        self.agents: dict[str, tuple[Any, Any]] = {}  # session id -> (user agent family, OS) at sign-in

    def _raise(self, event: Mapping[str, Any], s: Any, t: int) -> set[str]:
        kinds = super()._raise(event, s, t)
        session = event.get("session_id")
        agent = (event.get("ua_family"), event.get("os"))
        payload = event["payload"]
        if (
            event["channel"] == "login"
            and payload["result"] == "success"
            and payload["auth_method"] != "session_cookie"
            and session
        ):
            self.agents[session] = agent  # the same sessions the frozen scorer records
        same_agent = self.agents.get(session) == agent
        if self.gated.session_gate == "same_agent" and "session" in kinds and same_agent:
            kinds.discard("session")
        return kinds


@dataclass
class _Case:
    case_id: str
    seen: set[str]
    started: tuple[int, str] | None = None
    channel: str | None = None  # the channel of the case's first step-up
    closed: bool = False
    rejected: list[str] = field(default_factory=list)  # gates that rejected a trigger (diagnostics)


class GatedReassessor:
    """The frozen ``rta.detect.reassess.Reassessor`` with the trigger and cross-channel gates. One
    instance per world; call ``observe`` once per event, in replay order."""

    def __init__(self, *, params: GatedParams = UNGATED) -> None:
        self.params = params
        self.cases: dict[str, _Case] = {}
        self.last: tuple[int, str] | None = None

    def observe(self, event: Mapping[str, Any], decision: Mapping[str, Any], assessment: Assessment) -> bool:
        """True when this event justifies a hold on top of the baseline's ``decision``."""
        if decision["event_id"] != event["event_id"] or assessment.event_id != event["event_id"]:
            raise ValueError("reassessment needs the decision and assessment of the same event")
        base = self.params.base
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
            state = self.cases[account] = _Case(case, set(assessment.kinds - assessment.current))
        fresh = {k for k in assessment.current - state.seen if STAGE[k] in base.reassess_stages}
        state.seen |= assessment.current
        if state.closed:
            return False
        if action in ("hold", "block"):
            state.closed = True
            return False
        if state.started is not None:
            if t - state.started[0] > base.window_seconds:
                state.closed = True
                return False
            if fresh and assessment.score >= base.reassess_at and len(assessment.channels) >= 2:
                if not fresh & self.params.triggers:
                    state.rejected.append("trigger")
                    return False
                if self.params.cross_channel and event["channel"] == state.channel:
                    state.rejected.append("cross_channel")
                    return False
                state.closed = True
                return True
            return False
        if action == "step_up":
            state.started = key
            state.channel = event["channel"]
        return False


def gated_holds(
    accounts: Sequence[Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    baseline: Sequence[Mapping[str, Any]],
    *,
    params: GatedParams = UNGATED,
) -> set[str]:
    """Event ids the gated reassessment of ``baseline``'s cases would hold. ``baseline`` has one
    decision per event, in the order of ``events``. Reads no label; the holds never feed back into
    the baseline's decisions."""
    if len(baseline) != len(events):
        raise ValueError("one baseline decision per event is required")
    scorer = GatedScorer(accounts, params=params)
    reassessor = GatedReassessor(params=params)
    holds: set[str] = set()
    for event, decision in zip(events, baseline, strict=True):
        if decision["event_id"] != event["event_id"]:
            raise ValueError(f"baseline decision {decision['event_id']} is out of event order")
        if reassessor.observe(event, decision, scorer.observe(event)):
            holds.add(event["event_id"])
    return holds
