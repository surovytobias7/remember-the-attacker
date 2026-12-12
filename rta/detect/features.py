"""Features and the rules prefilter: account-local signals in process, cross-account joins via a seam.

Every signal belongs to one channel (the channel whose agent explains it) and cites the event that
raised it. Exact entity lookups (a device, payee or caller number seen on another account) are
exact joins, never Meko: Meko ranks identifier queries badly (research phase 2, section 1). They go
through one seam, ``ReuseLookup``: ``InProcessReuse`` (dictionaries, the default) or the event
store's (``rta.detect.store_backend.StoreReuse``, SQL over ``rta/store``). Both answer the same.

The rules are fixed priors written before any run; the weights are not fitted. The prefilter
only decides whether an event opens or updates a case. It reads the day-0 snapshot and the events
before the one it handles, never labels.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction
from typing import Any, Protocol

CHANNELS = ("login", "device", "transaction", "support")
WINDOW_SECONDS = 48 * 3600
FAILED_BURST = 3  # failed password logins within an hour
FAILED_BURST_SECONDS = 3600
DENIAL_BURST = 3  # denied push prompts within ten minutes
DENIAL_BURST_SECONDS = 600
MFA_PROMPTS_BURST = 5  # the world's documented burst shape (docs/world.md)
SUPPORT_THEN_CREDENTIAL_SECONDS = 72 * 3600
NEW_PAYEE_SECONDS = 7 * 86400
LARGE_TRANSFER_EUR = 500
# A case opens when the account's signals of the last 48 hours weigh this much.
OPEN_CASE_AT = 4
# Risk from evidence weight, noisy-OR style: each weight point leaves 9/10 of the remaining doubt.
# Risk then grows with every signal without saturating after a few (the first slice's linear 15 per
# point reached 100 at weight 7), and independent channels combine by the same rule (see
# rta.detect.pipeline.score_case). Exact fractions, so every platform gives the same integers.
KEEP_PER_WEIGHT = Fraction(9, 10)

# Fixed priors, the same scale as the oracle's rules (rta/world/oracle.py).
WEIGHTS: dict[str, int] = {
    "new_device": 2,
    "password_only_new_device": 2,
    "hosting_ip": 2,
    "foreign_geo": 1,
    "failed_login_burst": 2,
    "mfa_burst": 3,
    "session_anomaly": 3,
    "credential_change": 2,
    "credential_after_support": 3,
    "contact_change": 2,
    "sensitive_support": 2,
    "unregistered_caller": 1,
    "new_payee": 1,
    "large_transfer_new_payee": 2,
    "limit_change": 1,
    "device_reuse": 2,
    "payee_reuse": 1,
    "caller_reuse": 3,
}
# Plain-language behaviour for each signal: what goes to Meko instead of identifiers.
PHRASES: dict[str, str] = {
    "new_device": "login or setup on a device new to the account",
    "password_only_new_device": "password-only login on a new device",
    "hosting_ip": "activity from a hosting provider network",
    "foreign_geo": "activity outside the home country",
    "failed_login_burst": "burst of failed password logins",
    "mfa_burst": "burst of push prompts (MFA fatigue)",
    "session_anomaly": "session continued on a different device fingerprint",
    "credential_change": "credential reset or second factor enrolment",
    "credential_after_support": "credential change after a support contact",
    "contact_change": "phone or email change",
    "sensitive_support": "support contact about second factor, phone or email",
    "unregistered_caller": "support call from an unregistered number",
    "new_payee": "new payee added",
    "large_transfer_new_payee": "large transfer to a recently added payee",
    "limit_change": "transfer limit changed",
    "device_reuse": "device already used by another account",
    "payee_reuse": "payee already added by another account",
    "caller_reuse": "caller number already heard about another account",
}
SENSITIVE_INTENTS = ("mfa_reset", "phone_change", "email_change")
CREDENTIAL_ACTIONS = ("password_reset", "password_change", "mfa_enroll", "mfa_remove")
CONTACT_ACTIONS = ("phone_change", "email_change")
TRANSFERS = ("sepa_transfer", "instant_transfer")


def risk_of_weight(weight: int) -> int:
    """Risk 0-100 of evidence with this total weight: 100 * (1 - (9/10) ** weight), rounded down.
    Weight 4 gives 34, 8 gives 56, 12 gives 71, 16 gives 81, 22 gives 90."""
    return math.floor(100 * (1 - KEEP_PER_WEIGHT**weight))


def epoch(ts: str) -> int:
    return int(datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp())


@dataclass(frozen=True)
class Signal:
    name: str
    channel: str
    event_id: str
    t: int

    @property
    def weight(self) -> int:
        return WEIGHTS[self.name]


@dataclass
class _Account:
    home_country: str
    phone: str
    devices: set[str]
    sessions: dict[str, str] = field(default_factory=dict)  # session id -> fingerprint at login
    payees_added: dict[str, int] = field(default_factory=dict)
    fails: list[int] = field(default_factory=list)
    denials: list[int] = field(default_factory=list)
    last_sensitive_support: int | None = None
    recent: list[Signal] = field(default_factory=list)  # the last 48 hours


class Features:
    """Per-account state and cross-account indexes, updated one event at a time in replay order."""

    def __init__(self, accounts: list[Mapping[str, Any]], *, reuse: ReuseLookup | None = None) -> None:
        self.accounts = {
            a["account_id"]: _Account(a["home_country"], a["registered_phone_hash"], set(a["known_devices"]))
            for a in accounts
        }
        self.day0_devices = {a["account_id"]: frozenset(a["known_devices"]) for a in accounts}
        self.reuse = reuse if reuse is not None else InProcessReuse(accounts)
        self.by_event: dict[str, list[Signal]] = {}

    def observe(self, event: Mapping[str, Any]) -> list[Signal]:
        """The signals ``event`` raises; updates the state. Call in replay order."""
        account_id = event["account_id"]
        a = self.accounts[account_id]
        t = epoch(event["ts"])
        names = _local(event, a, t) + [REUSE_SIGNALS[kind] for kind in self.reuse.reused(event)]
        signals = [Signal(name, event["channel"], event["event_id"], t) for name in dict.fromkeys(names)]
        a.recent = [s for s in a.recent if t - s.t <= WINDOW_SECONDS] + signals
        self.by_event[event["event_id"]] = signals
        return signals

    def window(self, account_id: str, t: int) -> list[Signal]:
        """The account's signals of the 48 hours up to ``t``."""
        return [s for s in self.accounts[account_id].recent if t - s.t <= WINDOW_SECONDS]

    @staticmethod
    def window_score(signals: list[Signal]) -> int:
        """Weight of the distinct signal names in a window (a repeat adds nothing)."""
        return sum(WEIGHTS[name] for name in {s.name for s in signals})


# The cross-account reuse signal of each identifier kind, in the order a lookup reports them.
REUSE_SIGNALS = {"device": "device_reuse", "payee": "payee_reuse", "caller": "caller_reuse"}


class ReuseLookup(Protocol):
    """The prefilter's cross-account exact joins.

    ``reused(event)`` names the kinds (``device``, ``payee``, ``caller``, in that order) of the
    event's identifiers that another account used before it in replay order: a device registered
    to another account on day 0 or used in an earlier event of another account, a payee another
    account added (``payee_add``) earlier, a caller number heard earlier about another account.
    "Earlier" is replay order (timestamp, then event id): an event never sees itself or anything
    after it. It is called once per event, in replay order."""

    def reused(self, event: Mapping[str, Any]) -> tuple[str, ...]: ...


class InProcessReuse:
    """``ReuseLookup`` from dictionaries in process: entity -> accounts seen with it so far,
    updated by each call. The default, used by the tests and the evaluation harness."""

    def __init__(self, accounts: list[Mapping[str, Any]]) -> None:
        self._devices: dict[str, set[str]] = {}
        for a in accounts:
            for fp in a["known_devices"]:
                self._devices.setdefault(fp, set()).add(a["account_id"])
        self._payees: dict[str, set[str]] = {}
        self._callers: dict[str, set[str]] = {}

    def reused(self, event: Mapping[str, Any]) -> tuple[str, ...]:
        kinds = []
        account_id = event["account_id"]
        payload = event["payload"]
        fp = event["device_fp"]
        if fp is not None:
            others = self._devices.setdefault(fp, set())
            if others - {account_id}:
                kinds.append("device")
            others.add(account_id)
        if event["channel"] == "transaction" and payload.get("type") == "payee_add":
            others = self._payees.setdefault(payload["payee_id"], set())
            if others - {account_id}:
                kinds.append("payee")
            others.add(account_id)
        caller = payload.get("caller_number_hash") if event["channel"] == "support" else None
        if caller:
            others = self._callers.setdefault(caller, set())
            if others - {account_id}:
                kinds.append("caller")
            others.add(account_id)
        return tuple(kinds)


def _local(event: Mapping[str, Any], a: _Account, t: int) -> list[str]:
    names: list[str] = []
    payload, channel, fp = event["payload"], event["channel"], event["device_fp"]
    if event["asn_type"] == "hosting":
        names.append("hosting_ip")
    country = event["geo_country"]
    if (
        channel in ("login", "device")
        and country
        and country != a.home_country
        and event["asn_type"] != "vpn"
    ):
        names.append("foreign_geo")
    if channel == "login":
        result = payload["result"]
        if result == "fail_password":
            a.fails = [x for x in a.fails if t - x < FAILED_BURST_SECONDS] + [t]
            if len(a.fails) >= FAILED_BURST:
                names.append("failed_login_burst")
        elif result == "fail_mfa":
            a.denials = [x for x in a.denials if t - x < DENIAL_BURST_SECONDS] + [t]
            if len(a.denials) >= DENIAL_BURST:
                names.append("mfa_burst")
        elif result == "success":
            if payload["mfa_prompts_count"] >= MFA_PROMPTS_BURST:
                names.append("mfa_burst")
            if payload["auth_method"] == "session_cookie":
                origin = a.sessions.get(event["session_id"])
                if origin is not None and origin != fp:
                    names.append("session_anomaly")
            else:
                if fp not in a.devices:
                    names.append("new_device")
                    if payload["auth_method"] == "password":
                        names.append("password_only_new_device")
                a.sessions[event["session_id"]] = fp
                a.devices.add(fp)
    elif channel == "device":
        action = payload["action"]
        if action == "session_seen":
            origin = a.sessions.get(event["session_id"])
            if origin is not None and origin != fp:
                names.append("session_anomaly")
        elif action == "new_device_seen":
            if fp not in a.devices:
                names.append("new_device")
            a.devices.add(fp)
        elif action in CREDENTIAL_ACTIONS:
            names.append("credential_change")
            support = a.last_sensitive_support
            if support is not None and t - support <= SUPPORT_THEN_CREDENTIAL_SECONDS:
                names.append("credential_after_support")
            if fp is not None and fp not in a.devices:
                names.append("new_device")
                a.devices.add(fp)
        elif action in CONTACT_ACTIONS:
            names.append("contact_change")
            if action == "phone_change":
                a.phone = payload["new_value_hash"]  # later calls are checked against the new number
    elif channel == "transaction":
        kind = payload["type"]
        if kind == "payee_add":
            names.append("new_payee")
            a.payees_added[payload["payee_id"]] = t
        elif kind in TRANSFERS:
            added = a.payees_added.get(payload["payee_id"])
            if (
                added is not None
                and t - added <= NEW_PAYEE_SECONDS
                and payload["amount_eur"] >= LARGE_TRANSFER_EUR
            ):
                names.append("large_transfer_new_payee")
        elif kind == "limit_change":
            names.append("limit_change")
    elif channel == "support" and payload["intent"] in SENSITIVE_INTENTS:
        names.append("sensitive_support")
        a.last_sensitive_support = t
        if payload["medium"] == "phone" and payload["caller_number_hash"] != a.phone:
            names.append("unregistered_caller")
    return names


def entities(event: Mapping[str, Any], day0_devices: frozenset[str]) -> dict[str, str]:
    """Identifiers an event uses that could be attacker infrastructure: a device the account did not
    have on day 0, a payee it adds, a caller number, a hosting IP. Keys are the indicator kinds."""
    found: dict[str, str] = {}
    payload = event["payload"]
    fp = event["device_fp"]
    if fp is not None and fp not in day0_devices:
        found["device"] = fp
    if event["channel"] == "transaction" and payload.get("payee_id"):
        found["payee"] = payload["payee_id"]
    if event["channel"] == "support" and payload.get("caller_number_hash"):
        found["caller"] = payload["caller_number_hash"]
    if event["asn_type"] == "hosting" and event["ip"]:
        found["ip"] = event["ip"]
    return found


def behaviour(names: list[str] | set[str] | tuple[str, ...]) -> str:
    """A behaviour-level description for memory: phrases only, no identifiers."""
    ordered = [n for n in WEIGHTS if n in set(names)]
    return "; ".join(PHRASES[n] for n in ordered)
