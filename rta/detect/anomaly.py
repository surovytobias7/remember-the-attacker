"""Model-free local sequence and anomaly scorer (v2, opt-in; docs/v2-novel-detection.md).

The scorer reads only the day-0 account snapshot and the events before and including the one it
scores, in replay order (timestamp, then event id). It never reads labels, campaigns, waves,
decisions of other arms or later events. It changes no frozen detector state: the frozen pipeline
never imports this module.

Every event can raise **evidence** of three stages of an account takeover:

- *access*: a device the account did not have on day 0, a foreign non-VPN country, a hosting
  network, a session continued on another fingerprint, authentication pressure (failed-password
  or denied-push bursts, a success after many prompts) and a support call from an unregistered
  number.
- *change*: a sensitive support request (second factor, phone or email), a credential change, a
  contact change and a limit change.
- *money*: adding a payee the account did not have on day 0, and a transfer to a payee added
  during the window.

An account's score over the window is the weight of its distinct evidence kinds, plus a bonus for
each ordered pair of stages (access before change, access before money, change before money)
seen on distinct events, plus a velocity bonus for suspicious events on several channels in a
short burst. A **direct hold** needs the current event to raise change or money evidence that
completes an ordered pair, evidence from at least two channels on at least two events, and a score
at or above ``hold_at``.

The weights are fixed priors on the scale of ``rta.detect.features.WEIGHTS``, set before
calibration. The window and both thresholds were chosen on the development worlds 100-119 and
checked on the tuning worlds 0-1 with rules-only (B0) replays only, then frozen
(docs/v2-novel-detection.md, "Calibration"). No direct-hold threshold kept the benign budget there,
so direct holds are off in ``FROZEN`` and the scorer feeds the step-up reassessment only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rta.detect.features import (
    CONTACT_ACTIONS,
    CREDENTIAL_ACTIONS,
    DENIAL_BURST,
    DENIAL_BURST_SECONDS,
    FAILED_BURST,
    FAILED_BURST_SECONDS,
    MFA_PROMPTS_BURST,
    SENSITIVE_INTENTS,
    TRANSFERS,
    epoch,
)
from rta.detect.profiles import Profiles

Event = Mapping[str, Any]

ACCESS = frozenset({"device", "country", "hosting", "session", "pressure", "caller"})
CHANGE = frozenset({"support", "credential", "contact", "limit"})
MONEY = frozenset({"payee", "transfer_new"})
STAGE = {
    **dict.fromkeys(ACCESS, "access"),
    **dict.fromkeys(CHANGE, "change"),
    **dict.fromkeys(MONEY, "money"),
}
PAIRS = (("access", "change"), ("access", "money"), ("change", "money"))


@dataclass(frozen=True)
class AnomalyParams:
    weights: Mapping[str, int]
    pair_bonus: int
    velocity_bonus: int
    window_seconds: int
    burst_seconds: int
    hold_at: int
    reassess_at: int
    min_pairs: int = 1  # stage pairs a direct hold needs in the window
    reassess_stages: frozenset[str] = frozenset({"access", "change", "money"})


# Frozen after calibration on worlds 100-119 and 0-1 (docs/v2-novel-detection.md). Do not tune on
# reported worlds. ``rta novel --calibrate`` reruns the grid and checks this choice.
FROZEN = AnomalyParams(
    weights={
        "device": 2,
        "country": 1,
        "hosting": 2,
        "session": 3,
        "pressure": 2,
        "caller": 2,
        "support": 1,
        "credential": 2,
        "contact": 2,
        "limit": 1,
        "payee": 1,
        "transfer_new": 1,
    },
    pair_bonus=2,
    velocity_bonus=1,
    window_seconds=6 * 3600,
    burst_seconds=3600,
    hold_at=99,  # direct holds off: no threshold kept the benign budget on worlds 100-119
    reassess_at=14,
)


@dataclass(frozen=True)
class Evidence:
    kind: str
    channel: str
    event_id: str
    t: int


@dataclass(frozen=True)
class Assessment:
    """What the scorer knows at one event, including the event itself."""

    event_id: str
    score: int
    current: frozenset[str]  # evidence kinds this event raised
    kinds: frozenset[str]  # distinct evidence kinds active in the window
    channels: frozenset[str]  # channels of the active evidence
    events: int  # distinct events carrying active evidence
    completed: frozenset[tuple[str, str]]  # stage pairs this event completes, not satisfied before
    pairs: frozenset[tuple[str, str]]  # stage pairs satisfied in the window
    direct_hold: bool


@dataclass
class _State:
    evidence: list[Evidence] = field(default_factory=list)
    sessions: dict[str, str] = field(default_factory=dict)
    fails: list[int] = field(default_factory=list)
    denials: list[int] = field(default_factory=list)
    added: dict[str, int] = field(default_factory=dict)  # unfamiliar payee -> time added


def _pairs(evidence: Sequence[Evidence]) -> frozenset[tuple[str, str]]:
    """Ordered stage pairs on distinct events: the first's earliest evidence precedes the second."""
    first: dict[str, tuple[int, str]] = {}
    last: dict[str, tuple[int, str]] = {}
    for e in evidence:
        key = (e.t, e.event_id)
        stage = STAGE[e.kind]
        first[stage] = min(first.get(stage, key), key)
        last[stage] = max(last.get(stage, key), key)
    return frozenset((a, b) for a, b in PAIRS if a in first and b in last and first[a] < last[b])


class AnomalyScorer:
    """One instance per world. Call ``observe`` once per event, in replay order."""

    def __init__(self, accounts: Sequence[Event], *, params: AnomalyParams = FROZEN) -> None:
        self.params = params
        self.profiles = Profiles(accounts).profiles
        self.state: dict[str, _State] = {a["account_id"]: _State() for a in accounts}
        self.last: tuple[int, str] | None = None

    def _raise(self, event: Event, s: _State, t: int) -> set[str]:
        payload, channel = event["payload"], event["channel"]
        kinds = {
            {"device": "device", "country": "country", "payee": "payee", "caller": "caller"}[r]
            for r in self.profiles[event["account_id"]].deviations(event)
        }
        if channel == "transaction" and payload["type"] in TRANSFERS:
            kinds.discard("payee")  # a transfer counts through ``transfer_new`` below
        if event.get("asn_type") == "hosting":
            kinds.add("hosting")
        if channel == "login":
            result = payload["result"]
            if result == "fail_password":
                s.fails = [x for x in s.fails if t - x < FAILED_BURST_SECONDS] + [t]
                if len(s.fails) >= FAILED_BURST:
                    kinds.add("pressure")
            elif result == "fail_mfa":
                s.denials = [x for x in s.denials if t - x < DENIAL_BURST_SECONDS] + [t]
                if len(s.denials) >= DENIAL_BURST:
                    kinds.add("pressure")
            elif result == "success":
                if payload["mfa_prompts_count"] >= MFA_PROMPTS_BURST:
                    kinds.add("pressure")
                if payload["auth_method"] == "session_cookie":
                    origin = s.sessions.get(event["session_id"])
                    if origin is not None and origin != event["device_fp"]:
                        kinds.add("session")
                elif event["session_id"]:
                    s.sessions[event["session_id"]] = event["device_fp"]
        elif channel == "device":
            action = payload["action"]
            if action == "session_seen":
                origin = s.sessions.get(event["session_id"])
                if origin is not None and origin != event["device_fp"]:
                    kinds.add("session")
            elif action in CREDENTIAL_ACTIONS:
                kinds.add("credential")
            elif action in CONTACT_ACTIONS:
                kinds.add("contact")
        elif channel == "transaction":
            kind = payload["type"]
            if kind == "payee_add" and "payee" in kinds:
                s.added[payload["payee_id"]] = t
            elif kind in TRANSFERS:
                added = s.added.get(payload.get("payee_id"))
                if added is not None and t - added <= self.params.window_seconds:
                    kinds.add("transfer_new")
            elif kind == "limit_change":
                kinds.add("limit")
        elif channel == "support":
            if payload["intent"] in SENSITIVE_INTENTS:
                kinds.add("support")
            else:
                kinds.discard("caller")  # an unregistered number matters on a sensitive request
        return kinds

    def observe(self, event: Event) -> Assessment:
        t = epoch(event["ts"])
        key = (t, event["event_id"])
        if self.last is not None and key <= self.last:
            raise ValueError("anomaly events must follow replay order")
        self.last = key
        p = self.params
        s = self.state[event["account_id"]]
        before = [e for e in s.evidence if t - e.t <= p.window_seconds]
        pairs_before = _pairs(before)
        current = frozenset(self._raise(event, s, t))
        now = [Evidence(k, event["channel"], event["event_id"], t) for k in sorted(current)]
        s.evidence = before + now
        active = s.evidence
        kinds = frozenset(e.kind for e in active)
        pairs = _pairs(active)
        burst = [e for e in active if t - e.t <= p.burst_seconds]
        velocity = len({e.event_id for e in burst}) >= 3 and len({e.channel for e in burst}) >= 2
        score = (
            sum(p.weights[k] for k in kinds)
            + p.pair_bonus * len(pairs)
            + (p.velocity_bonus if velocity else 0)
        )
        completed = pairs - pairs_before
        channels = frozenset(e.channel for e in active)
        events = len({e.event_id for e in active})
        direct = (
            bool(current & (CHANGE | MONEY))
            and any(b in ("change", "money") for _, b in completed)
            and len(channels) >= 2
            and events >= 2
            and len(pairs) >= p.min_pairs
            and score >= p.hold_at
        )
        return Assessment(
            event["event_id"], score, current, kinds, channels, events, completed, pairs, direct
        )
