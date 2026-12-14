"""Oracle check: does the world give memory something to find?

This is the test gate of build sub-problem 2 (research report, "Thirteen sub-problems"): on the
tuning seeds 0 and 1, an oracle that knows the infrastructure of the confirmed wave-1 campaigns
must catch at least 40% more wave-2 campaigns before completion than rules alone.

Two detectors read the same events in time order:

* **rules**: account-local rules with no memory of earlier campaigns. Each event adds signals
  (new device, credential change, new payee, ...) and an account is flagged while the weighted
  signals of its last 48 hours reach a threshold.
* **oracle**: the same rules, plus exact knowledge of the payees, device fingerprints, hosting
  IP addresses and caller numbers of the wave-1 campaigns the analyst confirmed, from the moment
  each confirmation lands. Residential-proxy and mobile exits are not recorded as indicators.

Both use one threshold, calibrated on the days before wave 2 (the calibration slice): the lowest
at which the rules raise a false flag on at most ``fp_budget`` of the customers not attacked in
that slice, with the budget scaled to the slice's length. Nothing after the slice and nothing
about whom later campaigns target affects it. The calibration is retrospective: it reads the
slice's ground truth, so it leaves out every customer attacked in it and every flag on an attack
event, not only those of the campaigns the analyst confirmed. A calibration on confirmed
campaigns alone would count the flags on unconfirmed victims as false alarms, so it would set the
same threshold or a higher one, and the rules would catch fewer campaigns early or as many.

The oracle reads ground truth, so it shows what remembering confirmed attackers *can* add, not
what a detector achieves. Support scripts are left out of its knowledge because benign callers
use the same script pool.

The **benign cohort** is every customer who is never a campaign victim. A false positive is a
cohort customer with at least one flagged event in the evaluated period; flags on the ordinary
activity of victims are reported separately. The gate holds *both* arms to the budget over the
whole world, so an oracle that buys catches with false alarms fails.

A campaign is caught *before completion* when one of its events earlier than the completion
event is flagged. A flag on the completion event itself counts as *at completion*.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from rta.world.config import load_config
from rta.world.generator import WorldData

WINDOW_SECONDS = 48 * 3600
LARGE_TRANSFER_EUR = 500
NEW_PAYEE_DAYS = 7
REQUIRED_LIFT = 0.40

# Signal weights: fixed priors, not fitted. Changing them changes the gate's meaning.
WEIGHTS: dict[str, int] = {
    "new_device": 2,
    "password_only_new_device": 2,
    "hosting_ip": 2,
    "foreign_geo": 1,
    "failed_logins": 1,
    "mfa_burst": 3,
    "session_anomaly": 3,
    "credential_change": 2,
    "contact_change": 2,
    "sensitive_support": 2,
    "unregistered_caller": 1,
    "new_payee": 1,
    "large_transfer_new_payee": 2,
    "limit_change": 1,
}
SENSITIVE_INTENTS = ("mfa_reset", "phone_change", "email_change")
STUFFING = "A1-stuffing"  # playbook label of credential-stuffing noise on non-victims
CREDENTIAL_ACTIONS = ("password_reset", "password_change", "mfa_enroll", "mfa_remove")
CONTACT_ACTIONS = ("phone_change", "email_change")
TRANSFERS = ("sepa_transfer", "instant_transfer")
ORACLE_KINDS = {"payee_ids": "payee", "device_fps": "device", "ips": "ip", "caller_numbers": "caller"}


def epoch_seconds(ts: str) -> int:
    return int(datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp())


@dataclass
class _Account:
    home_country: str
    phone: str
    devices: set[str]
    sessions: dict[str, str] = field(default_factory=dict)  # session id -> fingerprint at login
    payees_added: dict[str, int] = field(default_factory=dict)
    fails: list[int] = field(default_factory=list)
    denials: list[int] = field(default_factory=list)
    recent: dict[str, int] = field(default_factory=dict)  # signal -> last time seen


def rule_scores(world: WorldData) -> list[int]:
    """Rule score of the account at each event (same order as ``world.events``)."""
    accounts = {
        a["account_id"]: _Account(a["home_country"], a["registered_phone_hash"], set(a["known_devices"]))
        for a in world.accounts
    }
    scores = []
    for event in world.events:
        account = accounts[event["account_id"]]
        t = epoch_seconds(event["ts"])
        for signal in _signals(event, account, t):
            account.recent[signal] = t
        scores.append(sum(WEIGHTS[s] for s, seen in account.recent.items() if t - seen <= WINDOW_SECONDS))
    return scores


def _signals(event: dict[str, Any], a: _Account, t: int) -> list[str]:
    signals: list[str] = []
    payload, channel = event["payload"], event["channel"]
    fp = event["device_fp"]
    if event["asn_type"] == "hosting":
        signals.append("hosting_ip")
    country = event["geo_country"]
    if (
        channel in ("login", "device")
        and country
        and country != a.home_country
        and event["asn_type"] != "vpn"
    ):
        signals.append("foreign_geo")

    if channel == "login":
        result = payload["result"]
        if result == "fail_password":
            a.fails = [x for x in a.fails if t - x < 3600] + [t]
            if len(a.fails) >= 3:
                signals.append("failed_logins")
        elif result == "fail_mfa":
            a.denials = [x for x in a.denials if t - x < 600] + [t]
            if len(a.denials) >= 3:
                signals.append("mfa_burst")
        elif result == "success":
            if payload["mfa_prompts_count"] >= 5:
                signals.append("mfa_burst")
            if payload["auth_method"] == "session_cookie":
                origin = a.sessions.get(event["session_id"])
                if origin is not None and origin != fp:
                    signals.append("session_anomaly")
            else:
                if fp not in a.devices:
                    signals.append("new_device")
                    if payload["auth_method"] == "password":
                        signals.append("password_only_new_device")
                a.sessions[event["session_id"]] = fp
                a.devices.add(fp)
    elif channel == "device":
        action = payload["action"]
        if action == "session_seen":
            origin = a.sessions.get(event["session_id"])
            if origin is not None and origin != fp:
                signals.append("session_anomaly")
        elif action == "new_device_seen":
            if fp not in a.devices:
                signals.append("new_device")
            a.devices.add(fp)
        elif action in CREDENTIAL_ACTIONS:
            signals.append("credential_change")
            if fp is not None and fp not in a.devices:
                signals.append("new_device")
                a.devices.add(fp)
        elif action in CONTACT_ACTIONS:
            signals.append("contact_change")
            if action == "phone_change":
                # Later calls are checked against the number registered now, not on day 0.
                a.phone = payload["new_value_hash"]
    elif channel == "transaction":
        kind = payload["type"]
        if kind == "payee_add":
            signals.append("new_payee")
            a.payees_added[payload["payee_id"]] = t
        elif kind in TRANSFERS:
            added = a.payees_added.get(payload["payee_id"])
            recent = added is not None and t - added <= NEW_PAYEE_DAYS * 86400
            if recent and payload["amount_eur"] >= LARGE_TRANSFER_EUR:
                signals.append("large_transfer_new_payee")
        elif kind == "limit_change":
            signals.append("limit_change")
    elif channel == "support" and payload["intent"] in SENSITIVE_INTENTS:
        signals.append("sensitive_support")
        if payload["medium"] == "phone" and payload["caller_number_hash"] != a.phone:
            signals.append("unregistered_caller")
    return signals


def oracle_hits(world: WorldData) -> list[bool]:
    """True where an event touches infrastructure of a campaign confirmed before that event."""
    known: dict[tuple[str, str], int] = {}
    for campaign in world.campaigns:
        if not campaign["analyst_confirmed"]:
            continue
        since = epoch_seconds(campaign["confirmed_at"])
        for kind, values in campaign["indicators"].items():
            if kind in ORACLE_KINDS:
                for value in values:
                    key = (ORACLE_KINDS[kind], value)
                    known[key] = min(since, known.get(key, since))
    hits = []
    for event in world.events:
        t = epoch_seconds(event["ts"])
        payload = event["payload"]
        keys = [
            ("payee", payload.get("payee_id")),
            ("device", event["device_fp"]),
            ("ip", event["ip"]),
            ("caller", payload.get("caller_number_hash")),
        ]
        hits.append(
            any(value is not None and known.get((kind, value), math.inf) <= t for kind, value in keys)
        )
    return hits


@dataclass
class ArmResult:
    outcomes: dict[str, str]  # campaign id -> before / at / missed
    cohort: int  # benign-cohort customers
    fp_customers: int  # cohort customers with a flagged event
    fp_events: int  # flagged events of cohort customers
    victim_flags: int  # victims with a flag on an ordinary (benign) event
    flagged_victims: frozenset[str] = frozenset()  # those victims' account ids

    @property
    def fp_rate(self) -> float:
        return self.fp_customers / self.cohort if self.cohort else 0.0

    def caught_before(self, world: WorldData, wave: int) -> int:
        return sum(
            1 for c in world.campaigns if c["wave"] == wave and self.outcomes[c["campaign_id"]] == "before"
        )


def calibration_false_positives(world: WorldData, flags: list[bool], until: int) -> tuple[int, int]:
    """False positives before ``until`` (epoch seconds), retrospectively: from the ground truth of
    the events before ``until``, not from what the analyst had confirmed by then.

    Returns ``(flagged, cohort)``: the cohort is every customer who has not been the victim of a
    campaign with an event before ``until``, confirmed or not, and ``flagged`` counts cohort
    customers with a flagged event before ``until`` that is not part of an attack (a flag on a
    credential-stuffing attempt is not counted). Nothing after ``until``, and so nothing about
    whom later campaigns target, changes either number.
    """
    seen_victims: set[str] = set()
    flagged: set[str] = set()
    for event, label, flag in zip(world.events, world.labels, flags, strict=True):
        if epoch_seconds(event["ts"]) >= until:
            break  # events are in time order
        if label["is_attack"] and label["playbook"] != STUFFING:
            seen_victims.add(event["account_id"])
        elif flag and not label["is_attack"]:
            flagged.add(event["account_id"])
    cohort = len([a for a in world.accounts if a["account_id"] not in seen_victims])
    return len(flagged - seen_victims), cohort


def evaluate(world: WorldData, flags: list[bool]) -> ArmResult:
    """Score ``flags`` over the whole world against the labels."""
    flagged = {e["event_id"] for e, f in zip(world.events, flags, strict=True) if f}
    outcomes = {}
    for campaign in world.campaigns:
        ids = campaign["event_ids"]
        stop = ids.index(campaign["completion"]["event_id"])
        if any(event_id in flagged for event_id in ids[:stop]):
            outcomes[campaign["campaign_id"]] = "before"
        elif ids[stop] in flagged:
            outcomes[campaign["campaign_id"]] = "at"
        else:
            outcomes[campaign["campaign_id"]] = "missed"
    victims = {c["victim_account_id"] for c in world.campaigns}
    cohort = len([a for a in world.accounts if a["account_id"] not in victims])
    benign = [
        e
        for e, label, f in zip(world.events, world.labels, flags, strict=True)
        if f and not label["is_attack"]
    ]
    in_cohort = [e for e in benign if e["account_id"] not in victims]
    return ArmResult(
        outcomes=outcomes,
        cohort=cohort,
        fp_customers=len({e["account_id"] for e in in_cohort}),
        fp_events=len(in_cohort),
        victim_flags=len(flagged_victims := {e["account_id"] for e in benign if e["account_id"] in victims}),
        flagged_victims=frozenset(flagged_victims),
    )


@dataclass
class SeedReport:
    seed: int
    threshold: int
    rules: ArmResult
    oracle: ArmResult
    world: WorldData

    def as_dict(self, shown: frozenset[int] | None = None) -> dict[str, Any]:
        """The report as a dictionary. With ``shown``, only the campaigns of those waves are
        reported: their counts, outcomes and flagged victims (a victim of another wave who is also
        a victim of a shown wave still counts). The cohort and false positives do not depend on it."""
        campaigns = [c for c in self.world.campaigns if shown is None or c["wave"] in shown]
        waves = sorted({c["wave"] for c in campaigns})
        totals = {w: sum(1 for c in campaigns if c["wave"] == w) for w in waves}
        ids = {c["campaign_id"] for c in campaigns}
        victims = {c["victim_account_id"] for c in campaigns}

        def arm(result: ArmResult) -> dict[str, Any]:
            flagged = result.victim_flags if shown is None else len(result.flagged_victims & victims)
            return {
                "caught_before_by_wave": {str(w): result.caught_before(self.world, w) for w in waves},
                "benign_cohort": result.cohort,
                "benign_fp_customers": result.fp_customers,
                "benign_fp_rate": round(result.fp_rate, 4),
                "benign_fp_events": result.fp_events,
                "victims_flagged_on_ordinary_activity": flagged,
                "outcomes": {cid: o for cid, o in result.outcomes.items() if cid in ids},
            }

        return {
            "seed": self.seed,
            "threshold": self.threshold,
            "campaigns_by_wave": {str(w): n for w, n in totals.items()},
            "rules": arm(self.rules),
            "oracle": arm(self.oracle),
        }


@dataclass
class Prepared:
    """Rule scores and oracle hits of one world; independent of the false-positive budget."""

    world: WorldData
    scores: list[int]
    hits: list[bool]
    calibration_end: int  # epoch seconds: the first day of wave 2
    calibration_share: float  # calibration slice length / world length


def prepare(world: WorldData) -> Prepared:
    config = world.config or load_config()
    start = int(config.world.start.timestamp())
    first_day = config.attacks.waves[1].days[0] if len(config.attacks.waves) > 1 else config.world.days
    return Prepared(
        world,
        rule_scores(world),
        oracle_hits(world),
        calibration_end=start + first_day * 86400,
        calibration_share=first_day / config.world.days,
    )


def check_seed(world: WorldData | Prepared, fp_budget: float) -> SeedReport:
    prepared = world if isinstance(world, Prepared) else prepare(world)
    world, scores, hits = prepared.world, prepared.scores, prepared.hits
    # Calibrate on the days before wave 2 only, with the monthly budget scaled to that slice.
    allowed = fp_budget * prepared.calibration_share
    for threshold in range(1, sum(WEIGHTS.values()) + 2):
        flagged, cohort = calibration_false_positives(
            world, [s >= threshold for s in scores], prepared.calibration_end
        )
        if flagged <= allowed * cohort:
            break
    rules = evaluate(world, [s >= threshold for s in scores])
    oracle = evaluate(world, [s >= threshold or h for s, h in zip(scores, hits, strict=True)])
    return SeedReport(world.seed, threshold, rules, oracle, world)


def gate(reports: list[SeedReport], fp_budget: float, wave: int = 2) -> dict[str, Any]:
    rules = sum(r.rules.caught_before(r.world, wave) for r in reports)
    oracle = sum(r.oracle.caught_before(r.world, wave) for r in reports)
    total = sum(1 for r in reports for c in r.world.campaigns if c["wave"] == wave)
    needed = max(rules + 1, math.ceil(rules * (1 + REQUIRED_LIFT)))
    rules_ok = all(r.rules.fp_rate <= fp_budget for r in reports)
    oracle_ok = all(r.oracle.fp_rate <= fp_budget for r in reports)
    return {
        "wave": wave,
        "campaigns": total,
        "fp_budget": fp_budget,
        "rules_caught_before": rules,
        "oracle_caught_before": oracle,
        "required_oracle": needed,
        "lift": round((oracle - rules) / rules, 4) if rules else None,
        "rules_within_budget": rules_ok,
        "oracle_within_budget": oracle_ok,
        "passed": oracle >= needed and rules_ok and oracle_ok,
    }


BUDGET_SWEEP = tuple(i / 100 for i in range(1, 21))


def sweep(
    prepared: list[Prepared], budgets: tuple[float, ...] = BUDGET_SWEEP, wave: int = 2
) -> list[dict[str, Any]]:
    """Wave-``wave`` campaigns caught before completion by both arms at each calibration budget,
    with the false positives the arms actually reach over the whole world at that setting."""
    rows = []
    for budget in budgets:
        reports = [check_seed(p, budget) for p in prepared]
        result = gate(reports, budget, wave)
        rows.append(
            {
                "fp_budget": budget,
                "rules_caught_before": result["rules_caught_before"],
                "oracle_caught_before": result["oracle_caught_before"],
                "rules_fp_customers": sum(r.rules.fp_customers for r in reports),
                "oracle_fp_customers": sum(r.oracle.fp_customers for r in reports),
                "cohort": sum(r.rules.cohort for r in reports),
            }
        )
    return rows


def rules_budget_to_match(rows: list[dict[str, Any]], target: int) -> float | None:
    """The first budget on the sweep at which rules catch ``target`` campaigns early, if any."""
    return next((row["fp_budget"] for row in rows if row["rules_caught_before"] >= target), None)
