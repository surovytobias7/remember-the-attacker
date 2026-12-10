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
from rta.world.config import load_config
from rta.world.transcripts import TRANSCRIPTS

# Only the tuning seeds are generated here: the reported seeds 2-6 stay unseen until the tuning
# freeze commit.
SEEDS = (0, 1)

# Pinned output. A change here means the generated world changed: update the digests on purpose,
# in the same commit as the change, and say why in the commit message. The same digests on
# Linux and Windows CI prove the output does not depend on the platform.
GOLDEN = {
    0: "b03ff7f9084c543185a580d650119a28edfdfc6055786db0c9ab4c44f1dc8d07",
    1: "21dc6a731edc1096314806c396c7b9abf409960b57a4fd4e212dfcc93fc83fb9",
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
    whether the device was known on day 0 or since, and whether the session's fingerprint changed
    since it was opened. Counts are capped at ``COUNT_CAP``: five or more is one shape."""
    accounts = {a["account_id"]: a for a in w.accounts}
    seen: dict[str, set[str]] = {}
    session_fp: dict[str, str] = {}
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


@pytest.mark.parametrize("seed", SEEDS)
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
