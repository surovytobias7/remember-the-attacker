from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

import pytest

from rta.world import REPORTED_SEEDS, SeedNotAllowedError, WorldData, generate, write_world
from rta.world.attacks import CONTACT_ACTIONS, CREDENTIAL_ACTIONS
from rta.world.config import WorldConfig, load_config
from rta.world.oracle import rule_scores
from rta.world.transcripts import TRANSCRIPTS

# Only the tuning seeds are generated here: the reported seeds 2-21 stay unseen until the tuning
# freeze commit.
SEEDS = (0, 1)

# Pinned output. A change here means the generated world changed: update the digests on purpose,
# in the same commit as the change, and say why in the commit message. The same digests on
# Linux and Windows CI prove the output does not depend on the platform.
GOLDEN = {
    0: "839379ee94730f431706d5aa680ef8ed641e986e06c4185b13600412767827d4",
    1: "799c4318421f0ecaa5d04daab395927c10e477c7e81e4dccf2beb9a25ef193c0",
}

ENVELOPE = (
    "event_id",
    "ts",
    "channel",
    "event_type",
    "account_id",
    "session_id",
    "device_fp",
    "ip",
    "asn",
    "asn_type",
    "geo_country",
    "geo_city",
    "ua_family",
    "os",
    "payload",
)
PAYLOAD_KEYS = {
    "login": {"result", "auth_method", "mfa_prompts_count", "failed_attempts_last_hour", "rtt_ms"},
    "device": {"action", "old_value_hash", "new_value_hash", "initiated_via"},
    "transaction": {"type", "amount_eur", "payee_id", "payee_is_new", "merchant_category", "country"},
    "support": {"medium", "intent", "kba_passed", "caller_number_hash", "agent_id", "transcript"},
}
# Bots really do announce themselves; every other event shape an attack uses must also occur in
# benign traffic, or a detector could learn the label from the shape alone.
ALLOWED_ATTACK_ONLY = {("ua", "HeadlessChrome", "Linux")}
# Payload fields that are identifiers, free text or continuous measurements, not categories.
NOT_CATEGORICAL = {
    "agent_id",
    "amount_eur",
    "caller_number_hash",
    "new_value_hash",
    "old_value_hash",
    "payee_id",
    "rtt_ms",
    "transcript",
}
# Counts above the cap are one shape. A push burst longer than genuine retries reach (push
# bombing sends 5-15 prompts) is how banks detect push bombing, and the rules use it too.
COUNTS = {"mfa_prompts_count", "failed_attempts_last_hour"}
COUNT_CAP = 5
# Time of day (UTC) and the age of a session when it is resumed, as a detector would bucket them.
HOUR_BANDS = (("night", 5), ("morning", 9), ("day", 18), ("evening", 24))
SESSION_AGE = (("minutes", timedelta(hours=1)), ("hours", timedelta(days=1)), ("days", timedelta.max))


@cache
def world(seed: int) -> WorldData:
    return generate(seed)


def digest(w: WorldData) -> str:
    return hashlib.sha256(json.dumps(w.manifest["sha256"], sort_keys=True).encode()).hexdigest()


@pytest.mark.parametrize("seed", SEEDS)
def test_same_seed_gives_identical_output(seed: int) -> None:
    assert generate(seed).manifest == world(seed).manifest


def test_seeds_differ() -> None:
    assert world(0).manifest["sha256"] != world(1).manifest["sha256"]


@pytest.mark.parametrize("seed", SEEDS)
def test_golden_digest(seed: int) -> None:
    assert digest(world(seed)) == GOLDEN[seed]


@pytest.mark.parametrize("seed", REPORTED_SEEDS)
def test_reported_seeds_are_refused(seed: int) -> None:
    with pytest.raises(SeedNotAllowedError, match="tuning freeze"):
        generate(seed)


def test_negative_seed_is_refused() -> None:
    with pytest.raises(SeedNotAllowedError):
        generate(-1)


@pytest.mark.parametrize("seed", SEEDS)
def test_events_have_the_envelope_and_no_label(seed: int) -> None:
    w = world(seed)
    for event in w.events:
        assert tuple(event) == ENVELOPE
        assert set(event["payload"]) == PAYLOAD_KEYS[event["channel"]]
    ids = [e["event_id"] for e in w.events]
    assert len(set(ids)) == len(ids)
    assert [e["ts"] for e in w.events] == sorted(e["ts"] for e in w.events)
    assert [label["event_id"] for label in w.labels] == ids
    assert all(set(a) >= {"account_id", "known_devices"} and "persona" not in a for a in w.accounts)


@pytest.mark.parametrize("seed", SEEDS)
def test_volume_and_attack_share(seed: int) -> None:
    w = world(seed)
    config = load_config()
    assert 1500 <= len(w.events) <= 2100
    share = w.manifest["attack_events"] / len(w.events)
    assert 0.10 <= share <= 0.20
    assert set(w.manifest["events_by_channel"]) == {"login", "device", "transaction", "support"}
    waves = Counter(c["wave"] for c in w.campaigns)
    assert waves == Counter({wave.wave: len(wave.campaigns) for wave in config.attacks.waves})
    assert all(e["ts"] < "2026-12-02T00:00:00Z" for e in w.events)


@pytest.mark.parametrize("seed", SEEDS)
def test_every_campaign_completes_once(seed: int) -> None:
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    events = {e["event_id"]: e for e in w.events}
    completions = [label for label in w.labels if label["is_completion_event"]]
    assert len(completions) == len(w.campaigns)
    threshold = load_config().attacks.completion_threshold_eur
    for campaign in w.campaigns:
        completion = campaign["completion"]
        assert completion["event_id"] in campaign["event_ids"]
        label = labels[completion["event_id"]]
        assert label["campaign_id"] == campaign["campaign_id"]
        assert label["is_attack"]
        event = events[completion["event_id"]]
        if completion["kind"] == "cash_out":
            assert event["payload"]["payee_id"] in campaign["indicators"]["payee_ids"]
            assert event["payload"]["amount_eur"] >= threshold
        else:
            actions = [
                events[i]["payload"]["action"]
                for i in campaign["event_ids"][: campaign["event_ids"].index(completion["event_id"]) + 1]
                if events[i]["channel"] == "device"
            ]
            assert set(actions) & set(CREDENTIAL_ACTIONS)
            assert set(actions) & set(CONTACT_ACTIONS)


def _ua_class(ua: str | None) -> str | None:
    if ua is None:
        return None
    return "bot" if ua.startswith("Headless") else "app" if ua.startswith("BankApp") else "browser"


def _shapes(w: WorldData) -> list[tuple[bool, list[tuple[object, ...]]]]:
    """Per event: single fields and the joint fields a detector can see on that one event, plus
    whether the device was known on day 0 or since, whether the session's fingerprint changed
    since it was opened, how old a resumed session is, and the time of day. Counts are capped at
    ``COUNT_CAP``: five or more is one shape."""
    accounts = {a["account_id"]: a for a in w.accounts}
    seen: dict[str, set[str]] = {}
    session_fp: dict[str, str] = {}
    session_start: dict[str, datetime] = {}
    rows = []
    for event, label in zip(w.events, w.labels, strict=True):
        p, a = event["payload"], accounts[event["account_id"]]
        known = event["device_fp"] in a["known_devices"] or event["device_fp"] in seen.get(
            a["account_id"], ()
        )
        changed = None
        if event["session_id"] is not None and event["device_fp"] is not None:
            changed = session_fp.setdefault(event["session_id"], event["device_fp"]) != event["device_fp"]
        day0 = event["device_fp"] in a["known_devices"]
        ts = datetime.fromisoformat(event["ts"].replace("Z", "+00:00"))
        age = None
        if event["session_id"] is not None:
            opened = session_start.setdefault(event["session_id"], ts)
            if p.get("auth_method") == "session_cookie":
                age = next(band for band, limit in SESSION_AGE if ts - opened < limit)
        hour = next(band for band, end in HOUR_BANDS if ts.hour < end)
        what = p.get("result") or p.get("action") or p.get("type") or p.get("intent")
        caller = p.get("caller_number_hash")
        ua = _ua_class(event["ua_family"])
        shapes: list[tuple[object, ...]] = [
            ("type", event["channel"], event["event_type"]),
            ("ua", event["ua_family"], event["os"]),
            ("network", event["channel"], event["event_type"], event["asn_type"], ua),
            ("device", event["event_type"], p.get("initiated_via"), event["asn_type"], ua),
            ("auth", p.get("auth_method"), p.get("result"), event["asn_type"], known, day0),
            (
                "support",
                p.get("medium"),
                p.get("intent"),
                p.get("kba_passed"),
                None if caller is None else caller == a["registered_phone_hash"],
            ),
            ("limit", p.get("amount_eur") if event["event_type"] == "limit_change" else None),
            ("session", event["channel"], event["event_type"], event["session_id"] is not None, changed),
            ("resume", p.get("auth_method"), age, event["asn_type"], day0),
            ("hour", event["event_type"], what, hour),
            ("client", event["event_type"], event["asn_type"], event["ua_family"], event["os"], ua),
            ("factor", p.get("auth_method"), p.get("result"), a["mfa_method"]),
            (
                # Against the day-0 home; a hosting provider's city is wherever its data centre is.
                "where",
                event["event_type"],
                p.get("initiated_via"),
                event["asn_type"],
                event["geo_country"] == a["home_country"],
                event["geo_city"] == a["home_city"] if event["asn_type"] != "hosting" else None,
            ),
        ]
        shapes += [
            ("field", event["event_type"], key, min(value, COUNT_CAP) if key in COUNTS else value)
            for key, value in p.items()
            if key not in NOT_CATEGORICAL
        ]
        if event["event_type"] == "new_device_seen":
            seen.setdefault(a["account_id"], set()).add(event["device_fp"])
        rows.append((label["is_attack"], shapes))
    return rows


def test_no_event_shape_reveals_the_label() -> None:
    """Every shape an attack event has, alone or as a joint of the fields on one event, must also
    occur in benign traffic. Pooled over the tuning seeds: the check is about shapes benign traffic
    cannot produce, not rare draws. Multi-event sequences are where the real signal lives and are
    not checked here."""
    attack: Counter[tuple[object, ...]] = Counter()
    benign: Counter[tuple[object, ...]] = Counter()
    for seed in SEEDS:
        for is_attack, shapes in _shapes(world(seed)):
            (attack if is_attack else benign).update(shapes)
    leaks = {
        shape
        for shape in set(attack) - set(benign)
        if "bot" not in shape and shape not in ALLOWED_ATTACK_ONLY
    }
    assert not leaks


@pytest.mark.parametrize("seed", SEEDS)
def test_sim_swap_completes_when_no_recovery_channel_is_left(seed: int) -> None:
    w = world(seed)
    events = {e["event_id"]: e for e in w.events}
    for campaign in (c for c in w.campaigns if c["playbook"] == "A4"):
        completion = events[campaign["completion"]["event_id"]]
        assert campaign["completion"]["kind"] == "lockout"
        assert completion["event_type"] == "email_change"


@pytest.mark.parametrize("seed", [*SEEDS, 115])  # 115: a development seed whose stuffing once started early
def test_no_attack_during_the_warm_up(seed: int) -> None:
    config = load_config()
    warm_up_end = config.world.start + timedelta(days=config.world.warmup_days)
    first = next(
        e["ts"] for e, label in zip(world(seed).events, world(seed).labels, strict=True) if label["is_attack"]
    )
    assert datetime.fromisoformat(first.replace("Z", "+00:00")) >= warm_up_end


# 100, 101, 103: development seeds where a salary burst once paid a payee added later.
@pytest.mark.parametrize("seed", [*SEEDS, 100, 101, 103])
def test_events_follow_their_causes(seed: int) -> None:
    """A session is opened by a login before anything else uses it, and money goes to a new payee
    only after that payee was added."""
    w = world(seed)
    opened: set[str] = set()
    payees = {a["account_id"]: set(a["payees"]) for a in w.accounts}
    for event in w.events:
        p, session = event["payload"], event["session_id"]
        if event["channel"] == "login":
            if p["result"] == "success":
                opened.add(session)
        elif session is not None:
            assert session in opened, event["event_id"]
        if event["event_type"] == "payee_add":
            payees[event["account_id"]].add(p["payee_id"])
        elif event["event_type"] in ("sepa_transfer", "instant_transfer"):
            assert p["payee_id"] in payees[event["account_id"]], event["event_id"]


def _benign_view(w: WorldData, victims: set[str], wave_2: str) -> list[tuple[object, ...]]:
    """Genuine events as a detector sees them, minus what depends on neighbouring attack events:
    the event id (assigned after sorting) and the failed-login count of the last hour. From wave 2
    on, victims are left out: an A3 victim without a session makes an ordinary login shortly
    before the cookie theft, as part of that campaign's story."""
    rows = []
    for event, label in zip(w.events, w.labels, strict=True):
        if label["is_attack"] or (event["account_id"] in victims and event["ts"] >= wave_2):
            continue
        payload = {k: v for k, v in event["payload"].items() if k != "failed_attempts_last_hour"}
        rest = {k: v for k, v in event.items() if k not in ("event_id", "payload")}
        rows.append(
            (
                json.dumps(rest, sort_keys=True),
                json.dumps(payload, sort_keys=True),
                label["benign_lookalike_type"],
            )
        )
    return rows


@pytest.mark.parametrize("seed", SEEDS)
def test_genuine_traffic_does_not_depend_on_the_attacks(seed: int) -> None:
    """Changing the attack plan (here: dropping the first wave-2 campaign, which moves every later
    victim) must leave genuine traffic as it was, so nothing before wave 2 hints at whom later
    campaigns target."""
    config = load_config()
    data = config.model_dump()
    data["attacks"]["waves"][1]["campaigns"] = data["attacks"]["waves"][1]["campaigns"][1:]
    base, other = world(seed), generate(seed, WorldConfig.model_validate(data))
    victims = {c["victim_account_id"] for c in base.campaigns}
    assert victims != {c["victim_account_id"] for c in other.campaigns}
    victims |= {c["victim_account_id"] for c in other.campaigns}
    wave_2 = (config.world.start + timedelta(days=config.attacks.waves[1].days[0])).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    assert _benign_view(other, victims, wave_2) == _benign_view(base, victims, wave_2)


# 121: a development seed where removing the wave-2 A1 once changed which customers got look-alike
# episodes (the second-factor reserve counted later campaigns).
@pytest.mark.parametrize("seed", [*SEEDS, 121])
@pytest.mark.parametrize("dropped", range(len(load_config().attacks.waves[1].campaigns)))
def test_nothing_before_wave_2_depends_on_its_plan(seed: int, dropped: int) -> None:
    """Everything a detector or the calibration sees before wave 2 (attack events, stuffing,
    failed-login counts, rule scores, the confirmed wave-1 campaigns) is the same when any one
    wave-2 campaign is removed, whatever its playbook (the fifth review found that removing the
    wave-2 A1 doubled wave-1 stuffing)."""
    config = load_config()
    data = config.model_dump()
    wave_2 = data["attacks"]["waves"][1]
    wave_2["campaigns"] = tuple(c for i, c in enumerate(wave_2["campaigns"]) if i != dropped)
    base, other = world(seed), generate(seed, WorldConfig.model_validate(data))
    boundary = (config.world.start + timedelta(days=config.attacks.waves[1].days[0])).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    def before(w: WorldData) -> list[tuple[str, str]]:
        return [
            (json.dumps(event, sort_keys=True), json.dumps(label, sort_keys=True))
            for event, label in zip(w.events, w.labels, strict=True)
            if event["ts"] < boundary
        ]

    assert before(other) == before(base)
    n = len(before(base))
    assert rule_scores(other)[:n] == rule_scores(base)[:n]
    confirmed = [c["campaign_id"] for c in base.campaigns if c["analyst_confirmed"]]
    assert confirmed == [c["campaign_id"] for c in other.campaigns if c["analyst_confirmed"]]


# Development seeds that once ran out of victims: 121, and 3643 (a look-alike took a reserved customer).
@pytest.mark.parametrize("seed", [*SEEDS, 121, 3643])
def test_every_campaign_finds_a_victim(seed: int) -> None:
    w = world(seed) if seed in SEEDS else generate(seed)
    config = load_config()
    assert len(w.campaigns) == sum(len(wave.campaigns) for wave in config.attacks.waves)


def _epoch(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def test_attack_joins_have_genuine_counterparts() -> None:
    """Simple joins over events that once matched attacks only (fourth and fifth reviews of
    PR #12). Each must also match genuine activity on the tuning seeds."""
    found: Counter[str] = Counter()
    for seed in SEEDS:
        w = world(seed)
        accounts = {a["account_id"]: a for a in w.accounts}
        opened: dict[str, tuple[float, str]] = {}
        opened_on: dict[str, tuple[str, bool]] = {}  # session -> (network type, device known on day 0)
        resumed_on_new_device: set[str] = set()
        denied: dict[tuple[str, str | None], list[float]] = {}
        recent: dict[str, list[dict]] = {}  # account -> its genuine events, oldest first
        added_in: dict[tuple[str, str], str] = {}  # (account, payee) -> session it was added in
        paid: dict[tuple[str, str, str], list[float]] = {}
        for event, label in zip(w.events, w.labels, strict=True):
            if label["is_attack"]:
                continue
            a, p, t = accounts[event["account_id"]], event["payload"], _epoch(event["ts"])
            history = recent.setdefault(event["account_id"], [])
            last_hour = [e for e in history if t - _epoch(e["ts"]) <= 3600]
            if (
                event["asn_type"] == "residential"
                and event["geo_country"] == a["home_country"]
                and event["geo_city"] != a["home_city"]
            ):
                found["residential exit elsewhere in the home country"] += 1
                if event["event_type"] == "mfa_enroll" and p["initiated_via"] == "support":
                    found["help-desk enrolment on a residential exit elsewhere in the country"] += 1
            if event["channel"] == "login":
                if p["result"] == "success" and p["auth_method"] != "session_cookie":
                    opened.setdefault(event["session_id"], (t, event["device_fp"]))
                    opened_on.setdefault(
                        event["session_id"], (event["asn_type"], event["device_fp"] in a["known_devices"])
                    )
                if p["auth_method"] == "session_cookie" and event["device_fp"] not in a["known_devices"]:
                    resumed_on_new_device.add(event["session_id"])
                if p["result"] == "fail_mfa":
                    denied.setdefault((event["account_id"], event["device_fp"]), []).append(t)
            elif event["event_type"] == "payee_add":
                if event["session_id"] in resumed_on_new_device:
                    found["payee added after a cookie resume on a new device"] += 1
                fails = denied.get((event["account_id"], event["device_fp"]), [])
                if any(0 <= t - f <= 3600 for f in fails):
                    found["payee added within an hour of a denied push"] += 1
                if any(
                    e["event_type"] == "mfa_enroll" and e["device_fp"] == event["device_fp"]
                    for e in last_hour
                ):
                    found["payee added within an hour of an enrolment on the same device"] += 1
                if any(e["event_type"] == "email_change" for e in last_hour):
                    found["payee added within an hour of an email change"] += 1
                if any(
                    e["event_type"] == "card_purchase"
                    and e["payload"]["merchant_category"] == "online_retail"
                    and e["payload"]["amount_eur"] < 5
                    for e in last_hour
                ):
                    found["payee added within an hour of an online card purchase under 5 euros"] += 1
                session_start = opened.get(event["session_id"], (None,))[0]
                if session_start is not None and any(
                    e["event_type"] == "card_purchase"
                    and e["payload"]["merchant_category"] == "online_retail"
                    and e["payload"]["amount_eur"] < 5
                    and _epoch(e["ts"]) >= session_start
                    for e in last_hour
                ):
                    found["payee added after an online card purchase under 5 euros in the open session"] += 1
                    if not opened_on[event["session_id"]][1]:
                        found[
                            "payee added after an online card purchase under 5 euros in a session opened "
                            "on a device unknown on day 0"
                        ] += 1
                added_in[(event["account_id"], p["payee_id"])] = event["session_id"]
            elif event["event_type"] in ("sepa_transfer", "instant_transfer"):
                if (
                    event["event_type"] == "instant_transfer"
                    and event["asn_type"] == "residential"
                    and opened_on.get(event["session_id"], ("",))[0] == "hosting"
                ):
                    found[
                        "instant transfer on a residential address in a session opened on a hosting one"
                    ] += 1
                if added_in.get((event["account_id"], p["payee_id"])) == event["session_id"]:
                    key = (event["account_id"], p["payee_id"], event["session_id"])
                    if any(t - x <= 3600 for x in paid.get(key, [])):
                        found["second payment within an hour to a payee added in the session"] += 1
                    paid.setdefault(key, []).append(t)
            elif event["event_type"] == "session_seen" and event["session_id"] in opened:
                start, fp = opened[event["session_id"]]
                if event["device_fp"] != fp and t - start > 6 * 3600:
                    found["fingerprint change in a session older than six hours"] += 1
            history.append(event)
    assert set(found) == {
        "residential exit elsewhere in the home country",
        "help-desk enrolment on a residential exit elsewhere in the country",
        "payee added after a cookie resume on a new device",
        "payee added within an hour of a denied push",
        "payee added within an hour of an enrolment on the same device",
        "payee added within an hour of an email change",
        "payee added within an hour of an online card purchase under 5 euros",
        "payee added after an online card purchase under 5 euros in the open session",
        "payee added after an online card purchase under 5 euros in a session opened on a device unknown "
        "on day 0",
        "instant transfer on a residential address in a session opened on a hosting one",
        "second payment within an hour to a payee added in the session",
        "fingerprint change in a session older than six hours",
    }, found


# Development seeds: 209, where the attacker once went on after the freeze; 376, where the call
# comes before the attacker's last step; 2351 and 2251, see test_freezes_at_the_end_of_the_world.
@pytest.mark.parametrize("seed", [*SEEDS, 209, 376, 2351, 2251])
def test_victims_cannot_log_in_after_their_credentials_are_taken(seed: int) -> None:
    """After an attacker changes a victim's password, the victim's own fresh logins fail; after a
    number change, so do their SMS logins (a password-only login on a trusted device or a push
    still works). After the first failure the victim calls support, and once the bank freezes
    online banking no session activity follows (fifth and sixth review)."""
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    config = load_config()
    end = (config.world.start + timedelta(days=config.world.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    checked = 0
    for campaign in w.campaigns:
        taken = [
            e
            for e in w.events
            if e["event_id"] in campaign["event_ids"]
            and e["event_type"] in ("phone_change", "password_reset", "password_change")
        ]
        if not taken:
            continue
        since = min(e["ts"] for e in taken)
        own = [
            e
            for e in w.events
            if e["account_id"] == campaign["victim_account_id"]
            and e["ts"] > since
            and not labels[e["event_id"]]["is_attack"]
        ]
        fresh = [
            e for e in own if e["channel"] == "login" and e["payload"]["auth_method"] != "session_cookie"
        ]
        resets = [e["ts"] for e in taken if e["event_type"] != "phone_change"]
        for e in fresh:
            if e["payload"]["result"] == "success":
                assert not resets or e["ts"] < min(resets), e["event_id"]
                assert e["payload"]["auth_method"] != "password+sms", e["event_id"]
        fresh = [e for e in fresh if e["payload"]["result"] != "success"]  # the failures
        if resets:  # a password reset ends every open session
            assert not [
                e
                for e in own
                if e["ts"] > min(resets) and e["payload"].get("auth_method") == "session_cookie"
            ]
        calls = [e for e in own if e["channel"] == "support" and e["payload"]["intent"] == "account_access"]
        frozen = campaign["online_banking_frozen_at"]
        if fresh and not calls:
            # The first failure came so late that the call falls after the world's end (seed 555):
            # then no freeze is published either (seventh review).
            assert frozen is None, campaign["campaign_id"]
            assert _epoch(end) - _epoch(fresh[0]["ts"]) <= 3600
        elif fresh and frozen is None:  # the freeze would land after the world's end
            last = max(e["ts"] for e in w.events if e["event_id"] in campaign["event_ids"])
            assert _epoch(end) - max(_epoch(calls[0]["ts"]), _epoch(last)) <= 4 * 3600
        elif fresh:
            # The freeze follows the call and the attacker's last step; from then on nobody's
            # session activity follows on the account (sixth review: the attacker went on after it).
            assert frozen < end
            assert frozen > calls[0]["ts"]
            assert frozen > max(e["ts"] for e in w.events if e["event_id"] in campaign["event_ids"])
            assert not [
                e
                for e in w.events
                if e["account_id"] == campaign["victim_account_id"]
                and e["session_id"] is not None
                and e["ts"] >= frozen
            ], campaign["campaign_id"]
        else:
            assert frozen is None
        checked += 1
    assert checked > 0


@pytest.mark.parametrize("seed", SEEDS)
def test_phone_and_email_changes_follow_the_account(seed: int) -> None:
    w = world(seed)
    phone = {a["account_id"]: a["registered_phone_hash"] for a in w.accounts}
    email = {a["account_id"]: a["email_hash"] for a in w.accounts}
    changes = 0
    for event in w.events:
        p = event["payload"]
        current = {"phone_change": phone, "email_change": email}.get(event["event_type"])
        if current is not None:
            assert p["old_value_hash"] == current[event["account_id"]], event["event_id"]
            current[event["account_id"]] = p["new_value_hash"]
            changes += 1
    assert changes > 0


@pytest.mark.parametrize("seed", SEEDS)
def test_social_engineers_retry_with_another_agent(seed: int) -> None:
    w = world(seed)
    agents: dict[str, list[str]] = {}
    for event, label in zip(w.events, w.labels, strict=True):
        if label["is_attack"] and event["channel"] == "support":
            agents.setdefault(label["campaign_id"], []).append(event["payload"]["agent_id"])
    assert agents
    assert all(len(set(names)) == len(names) for names in agents.values()), agents


@pytest.mark.parametrize("seed", SEEDS)
def test_every_ring_member_links_to_wave_1(seed: int) -> None:
    ring = [c for c in world(seed).campaigns if c["ring_id"]]
    wave1 = [c for c in ring if c["wave"] == 1]
    assert len(wave1) == 2
    mule, device = wave1[0]["indicators"]["payee_ids"], wave1[0]["indicators"]["device_fps"]
    assert wave1[1]["indicators"]["payee_ids"] == mule
    assert wave1[1]["indicators"]["device_fps"] == device
    wave2 = [c for c in ring if c["wave"] == 2]
    assert len(wave2) == 3
    for campaign in wave2:
        links = set(campaign["indicators"]["payee_ids"]) & set(mule)
        links |= set(campaign["indicators"]["device_fps"]) & set(device)
        assert links, f"{campaign['campaign_id']} has no exact link to the wave-1 ring"
    mules = {m for c in ring for m in c["indicators"]["payee_ids"]}
    assert len(mules) == 2, "the ring uses both of its mule accounts"


@pytest.mark.parametrize("seed", SEEDS)
def test_support_text_comes_from_the_shared_pool(seed: int) -> None:
    pool = {tuple(lines) for scripts in TRANSCRIPTS.values() for lines in scripts}
    texts = [tuple(e["payload"]["transcript"]) for e in world(seed).events if e["channel"] == "support"]
    assert texts
    assert set(texts) <= pool


@pytest.mark.parametrize("seed", SEEDS)
def test_infrastructure_reuse_follows_the_waves(seed: int) -> None:
    w = world(seed)
    for campaign in w.campaigns:
        reused = campaign["reused_indicators"]
        if campaign["wave"] == 1:
            assert not any(reused.values())
        if campaign["wave"] == 3:
            # Fresh infrastructure; a support script can match an earlier one only by chance.
            assert not any(values for kind, values in reused.items() if kind != "scripts")
    ring_mules = {
        m for c in w.campaigns if c["ring_id"] and c["wave"] < 3 for m in c["indicators"]["payee_ids"]
    }
    assert 1 <= len(ring_mules) <= 2
    assert sum(c["analyst_confirmed"] for c in w.campaigns) == load_config().attacks.confirmed_in_wave1
    assert all(c["wave"] == 1 for c in w.campaigns if c["analyst_confirmed"])


@pytest.mark.parametrize("seed", SEEDS)
def test_benign_traffic_has_hard_negatives(seed: int) -> None:
    w = world(seed)
    lookalikes = Counter(
        label["benign_lookalike_type"] for label in w.labels if label["benign_lookalike_type"]
    )
    assert set(lookalikes) == set(load_config().lookalikes)
    devices = Counter(fp for a in w.accounts for fp in a["known_devices"])
    assert any(count == 2 for count in devices.values()), "family members share a device"
    office: dict[str, set[str]] = {}
    for e in w.events:
        if e["asn_type"] == "corporate":
            office.setdefault(e["ip"], set()).add(e["account_id"])
    assert any(len(colleagues) >= 2 for colleagues in office.values()), "colleagues share an office NAT"


def test_write_world_matches_the_manifest(tmp_path: Path) -> None:
    w = world(0)
    paths = write_world(w, tmp_path / "seed-0")
    names = {p.name for p in paths}
    assert names == {"accounts.jsonl", "events.jsonl", "labels.jsonl", "campaigns.json", "manifest.json"}
    for name, expected in w.manifest["sha256"].items():
        assert hashlib.sha256((tmp_path / "seed-0" / name).read_bytes()).hexdigest() == expected
    assert b"\r\n" not in (tmp_path / "seed-0" / "events.jsonl").read_bytes()


def test_a_reserve_smaller_than_the_campaigns_need_is_refused() -> None:
    data = load_config().model_dump()
    data["attacks"]["victim_reserve"] = {"none": 1, "sms": 2, "push": 1}  # two A1 campaigns need two
    with pytest.raises(ValueError, match="victim_reserve keeps 1 customers with second factor 'none'"):
        generate(0, WorldConfig.model_validate(data))


@pytest.mark.parametrize("seed", [*SEEDS, *range(100, 120)])  # 100-119: development seeds
def test_every_world_has_an_out_of_town_help_desk_enrolment(seed: int) -> None:
    """The third help-desk episode enrols the new phone on a residential address in another city of
    the home country, in every world (sixth review: it sometimes landed in the home city)."""
    w = world(seed)
    accounts = {a["account_id"]: a for a in w.accounts}
    labels = {label["event_id"]: label for label in w.labels}
    assert any(
        e["event_type"] == "mfa_enroll"
        and e["payload"]["initiated_via"] == "support"
        and labels[e["event_id"]]["benign_lookalike_type"] == "helpdesk_mfa_reset"
        and e["asn_type"] == "residential"
        and e["geo_country"] == accounts[e["account_id"]]["home_country"]
        and e["geo_city"] != accounts[e["account_id"]]["home_city"]
        for e in w.events
    )


def test_a_payee_several_accounts_add_can_be_genuine() -> None:
    """Genuine customers share recipients (a letting agency, a school), so a payee that another
    account added earlier is not attack infrastructure by itself (seventh review)."""
    shared = 0
    for seed in SEEDS:
        w = world(seed)
        labels = {label["event_id"]: label for label in w.labels}
        added_by: dict[str, str] = {}
        for event in w.events:
            if event["event_type"] != "payee_add":
                continue
            payee, account = event["payload"]["payee_id"], event["account_id"]
            first = added_by.setdefault(payee, account)
            if first != account and not labels[event["event_id"]]["is_attack"]:
                shared += 1
    assert shared > 0


@pytest.mark.parametrize("seed", SEEDS)
def test_attacker_factors_match_what_the_attacker_holds(seed: int) -> None:
    """A phishing proxy keeps relaying SMS codes but holds no factor after relaying a push
    approval (seventh review: a push victim's campaign advertised sms_otp)."""
    w = world(seed)
    mfa = {a["account_id"]: a["mfa_method"] for a in w.accounts}
    for campaign in w.campaigns:
        if campaign["playbook"] in ("A2", "A2-reordered"):
            expected = ["sms_otp"] if mfa[campaign["victim_account_id"]] == "sms" else []
            assert campaign["attacker_factors"] == expected, campaign["campaign_id"]


def _late_reactions(w: WorldData) -> set[str]:
    """How takeover victims' reactions end at the world's edge: "no call" when the first failed
    login comes too late for the call, "no freeze" when the call is made but the freeze would land
    after the end."""
    labels = {label["event_id"]: label for label in w.labels}
    cases = set()
    for campaign in w.campaigns:
        taken = [
            e["ts"]
            for e in w.events
            if e["event_id"] in campaign["event_ids"]
            and e["event_type"] in ("phone_change", "password_reset", "password_change")
        ]
        if not taken:
            continue
        own = [
            e
            for e in w.events
            if e["account_id"] == campaign["victim_account_id"]
            and e["ts"] > min(taken)
            and not labels[e["event_id"]]["is_attack"]
        ]
        failed = [
            e
            for e in own
            if e["channel"] == "login"
            and e["payload"]["auth_method"] != "session_cookie"
            and e["payload"]["result"] != "success"
        ]
        called = [e for e in own if e["channel"] == "support" and e["payload"]["intent"] == "account_access"]
        if failed and not called:
            cases.add("no call")
        elif failed and campaign["online_banking_frozen_at"] is None:
            cases.add("no freeze")
    return cases


@pytest.mark.parametrize(("seed", "case"), [(2351, "no call"), (2251, "no freeze")])
def test_freezes_at_the_end_of_the_world(seed: int, case: str) -> None:
    """The edge cases test_victims_cannot_log_in_after_their_credentials_are_taken checks really
    occur on its development seeds (eighth review: seed 555 had stopped covering one)."""
    assert case in _late_reactions(world(seed))


@pytest.mark.parametrize("seed", [*SEEDS, 100, 101])
def test_genuine_logins_use_the_factor_the_account_has(seed: int) -> None:
    """A genuine fresh login uses the account's current second factor (the day-0 one, or push after
    support enrolled a push app), or the password alone on a device the bank already trusts (known
    on day 0 or seen since). After support resets the second factor, no push or passkey login
    succeeds until a new device is enrolled (eighth and ninth review)."""
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    accounts = {a["account_id"]: a for a in w.accounts}
    expected = {"sms": "password+sms", "push": "password+push", "passkey": "passkey", "none": "password"}
    factor = {account: expected[a["mfa_method"]] for account, a in accounts.items()}
    trusted = {account: set(a["known_devices"]) for account, a in accounts.items()}
    waiting: set[str] = set()  # accounts whose factor support reset and nothing is enrolled yet
    enrolled = {}  # account -> times of genuine enrolments: a reset call is one if one follows
    for e in w.events:
        if e["event_type"] == "mfa_enroll" and not labels[e["event_id"]]["is_attack"]:
            enrolled.setdefault(e["account_id"], []).append(_epoch(e["ts"]))
    for e in w.events:
        if labels[e["event_id"]]["is_attack"]:
            continue
        account, p = e["account_id"], e["payload"]
        if e["event_type"] == "support_contact" and p["intent"] == "mfa_reset":
            t = _epoch(e["ts"])
            if any(0 <= x - t <= 86400 for x in enrolled.get(account, [])):
                waiting.add(account)  # a real reset, not a question about one
        elif e["event_type"] == "mfa_enroll":
            waiting.discard(account)
            if p["initiated_via"] == "support":
                factor[account] = "password+push"  # support enrols the push app
        elif e["event_type"] == "new_device_seen":
            trusted[account].add(e["device_fp"])
        elif e["channel"] == "login" and p["result"] == "success":
            auth = p["auth_method"]
            if auth == "password":
                assert factor[account] == "password" or e["device_fp"] in trusted[account], e["event_id"]
            elif auth != "session_cookie":
                assert auth == factor[account], e["event_id"]
                assert not (auth in ("password+push", "passkey") and account in waiting), e["event_id"]


@pytest.mark.parametrize("seed", SEEDS)
def test_a_password_reset_ends_older_sessions(seed: int) -> None:
    """After a genuine password reset or change, nothing more happens in the account's sessions
    opened before it, other than the one it was made in (eighth review)."""
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    opened: dict[str, str] = {}
    resets: dict[str, list[tuple[str, str | None]]] = {}
    for e in w.events:
        if labels[e["event_id"]]["is_attack"]:
            continue
        if e["session_id"] is not None:
            opened.setdefault(e["session_id"], e["ts"])
            for t, session in resets.get(e["account_id"], []):
                assert session == e["session_id"] or opened[e["session_id"]] >= t, e["event_id"]
        if e["event_type"] in ("password_reset", "password_change"):
            resets.setdefault(e["account_id"], []).append((e["ts"], e["session_id"]))


@pytest.mark.parametrize("seed", SEEDS)
def test_no_transfer_exceeds_the_limit_last_set(seed: int) -> None:
    limit: dict[str, float] = {}
    for e in world(seed).events:
        if e["event_type"] == "limit_change":
            limit[e["account_id"]] = e["payload"]["amount_eur"]
        elif e["event_type"] in ("sepa_transfer", "instant_transfer") and e["account_id"] in limit:
            assert e["payload"]["amount_eur"] <= limit[e["account_id"]], e["event_id"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda waves: waves[2].update(days=(4, 10)), "must start after wave 2 ends"),
        (lambda waves: waves[2].update(days=(22, 25)), "too short for the five-day A5-slow"),
        (
            lambda waves: waves[2].update(
                days=(29, 29), campaigns=[c for c in waves[2]["campaigns"] if c["playbook"] == "A3"]
            ),
            "too short for A3",
        ),
    ],
)
def test_wave_windows_are_checked(change, message: str) -> None:
    """Waves run in order without overlap, and a slow campaign fits its wave (eighth review: wave 3
    could be moved into the calibration days before wave 2)."""
    data = load_config().model_dump()
    change(data["attacks"]["waves"])
    with pytest.raises(ValueError, match=message):
        WorldConfig.model_validate(data)


SWEEP_SEEDS = range(100, 400)  # development seeds; never the reported seeds 2-21


@pytest.mark.sweep
@pytest.mark.parametrize("seed", SWEEP_SEEDS)
def test_world_invariants_hold_on_many_seeds(seed: int) -> None:
    """The rules every world must keep, over 300 development seeds rather than the two tuning
    seeds, so rare draws are caught before a review finds them. Run with ``-m sweep``."""
    try:
        test_every_campaign_finds_a_victim(seed)
        test_victims_cannot_log_in_after_their_credentials_are_taken(seed)
        test_genuine_logins_use_the_factor_the_account_has(seed)
        test_a_password_reset_ends_older_sessions(seed)
        test_no_transfer_exceeds_the_limit_last_set(seed)
        test_every_world_has_an_out_of_town_help_desk_enrolment(seed)
    finally:
        world.cache_clear()


def test_a_completion_threshold_above_the_lowest_limit_is_refused() -> None:
    """Every transfer stays within the limit last set, so a cash-out above the lowest limit could
    never complete (ninth review: a 2,100 euro threshold broke seed 100)."""
    data = load_config().model_dump()
    data["attacks"]["completion_threshold_eur"] = 2100
    with pytest.raises(ValueError, match="completion_threshold_eur"):
        WorldConfig.model_validate(data)
