from __future__ import annotations

import hashlib
import json
from collections import Counter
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
    0: "672890fcb690e3cb739b68cf9cb0fb013642d9e53dc99f012fcb6b9ec28939a9",
    1: "32da031b6523273dbb26305988943097e144cf3b01012a4c19a077c604da8ad4",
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


def test_no_event_shape_reveals_the_label() -> None:
    """Every shape an attack event has must also occur in benign traffic (pooled over the tuning
    seeds: the check is about shapes benign traffic cannot produce, not about rare draws)."""
    attack: Counter[tuple[object, ...]] = Counter()
    benign: Counter[tuple[object, ...]] = Counter()
    for seed in SEEDS:
        w = world(seed)
        for event, label in zip(w.events, w.labels, strict=True):
            p = event["payload"]
            shapes = [
                ("type", event["channel"], event["event_type"]),
                ("ua", event["ua_family"], event["os"]),
                ("asn_type", event["channel"], event["asn_type"]),
                ("auth", p.get("auth_method"), p.get("result")),
                ("support", p.get("medium"), p.get("intent")),
                ("via", event["event_type"], p.get("initiated_via")),
                ("session", event["channel"], event["event_type"], event["session_id"] is not None),
                ("device", event["channel"], event["event_type"], event["device_fp"] is not None),
                ("kba", p.get("kba_passed")),
            ]
            (attack if label["is_attack"] else benign).update(shapes)
    assert set(attack) - set(benign) <= ALLOWED_ATTACK_ONLY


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
    office = {e["account_id"] for e in w.events if e["asn_type"] == "corporate"}
    assert len(office) >= 8, "colleagues share the corporate NAT addresses"


def test_write_world_matches_the_manifest(tmp_path: Path) -> None:
    w = world(0)
    paths = write_world(w, tmp_path / "seed-0")
    names = {p.name for p in paths}
    assert names == {"accounts.jsonl", "events.jsonl", "labels.jsonl", "campaigns.json", "manifest.json"}
    for name, expected in w.manifest["sha256"].items():
        assert hashlib.sha256((tmp_path / "seed-0" / name).read_bytes()).hexdigest() == expected
    assert b"\r\n" not in (tmp_path / "seed-0" / "events.jsonl").read_bytes()
