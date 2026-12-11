"""Small synthetic worlds in the published file format, for store tests.

They follow the envelope of `rta world generate` (docs/world.md) but are built here, so the
store tests do not depend on the generator. Times sit on a coarse grid, so many events share a
second: that exercises the rule that windows see only strictly earlier events.
"""

from __future__ import annotations

import hashlib
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

START = datetime(2026, 11, 2, tzinfo=UTC)
CHANNEL_TYPES = {
    "login": ["login"],
    "device": [
        "session_seen",
        "new_device_seen",
        "phone_change",
        "email_change",
        "password_reset",
        "mfa_enroll",
    ],
    "transaction": ["card_purchase", "sepa_transfer", "instant_transfer", "payee_add", "limit_change"],
    "support": ["support_contact"],
}


PAYEE_TYPES = ("sepa_transfer", "instant_transfer", "payee_add")


def dumps_jsonl(rows: list[dict[str, Any]]) -> bytes:
    return "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows).encode()


def write_world(
    directory: Path,
    accounts: list[dict[str, Any]],
    events: list[dict[str, Any]],
    *,
    seed: int = 0,
    extra_files: dict[str, bytes] | None = None,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    files = {"accounts.jsonl": dumps_jsonl(accounts), "events.jsonl": dumps_jsonl(events)}
    for name, data in files.items():
        (directory / name).write_bytes(data)
    manifest = {
        "generator_version": "test-v0",
        "seed": seed,
        "start": START.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "days": 30,
        "events": len(events),
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    }
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    for name, data in (extra_files or {}).items():
        (directory / name).write_bytes(data)
    return directory


def account(account_id: str, *, devices: list[str] | None = None, payees: list[str] | None = None) -> dict:
    return {
        "account_id": account_id,
        "home_country": "AT",
        "home_city": "Vienna",
        "mfa_method": "sms",
        "registered_phone_hash": f"ph-{account_id}",
        "email_hash": f"em-{account_id}",
        "known_devices": devices if devices is not None else [f"fp-{account_id}"],
        "payees": payees if payees is not None else [],
    }


# A complete payload per channel (the published shape); tests override single fields.
DEFAULT_PAYLOADS: dict[str, dict[str, Any]] = {
    "login": {
        "result": "success",
        "auth_method": "password+sms",
        "mfa_prompts_count": 0,
        "failed_attempts_last_hour": 0,
        "rtt_ms": 80,
    },
    "device": {
        "action": "session_seen",
        "old_value_hash": None,
        "new_value_hash": None,
        "initiated_via": "app",
    },
    "transaction": {
        "type": "card_purchase",
        "amount_eur": None,
        "payee_id": None,
        "payee_is_new": False,
        "merchant_category": None,
        "country": "AT",
    },
    "support": {
        "medium": "phone",
        "intent": "general",
        "kba_passed": True,
        "caller_number_hash": None,
        "agent_id": "agent-01",
        "transcript": [],
    },
}


def event(
    event_id: str,
    minutes: int,
    account_id: str,
    channel: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    **envelope: Any,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "event_id": event_id,
        "ts": (START + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "channel": channel,
        "event_type": event_type,
        "account_id": account_id,
        "session_id": None,
        "device_fp": None,
        "ip": None,
        "asn": None,
        "asn_type": None,
        "geo_country": "AT",
        "geo_city": "Vienna",
        "ua_family": None,
        "os": None,
        # Unknown channels get the payload as given, so tests can build invalid rows.
        "payload": {**DEFAULT_PAYLOADS.get(channel, {}), **(payload or {})},
    }
    row.update(envelope)
    return row


def _payload(rng: random.Random, channel: str, event_type: str, payees: list[str]) -> dict[str, Any]:
    if channel == "login":
        return {
            "result": rng.choice(["success", "success", "success", "wrong_password", "mfa_failed"]),
            "auth_method": rng.choice(["password", "password+sms", "password+push"]),
            "mfa_prompts_count": rng.randint(0, 3),
            "failed_attempts_last_hour": 0,
            "rtt_ms": rng.randint(15, 260),
        }
    if channel == "device":
        return {"action": event_type, "old_value_hash": None, "new_value_hash": None, "initiated_via": "app"}
    if channel == "transaction":
        moves = event_type in ("card_purchase", "sepa_transfer", "instant_transfer")
        return {
            "type": event_type,
            "amount_eur": round(rng.uniform(5, 3000), 2) if moves else None,
            "payee_id": rng.choice(payees)
            if event_type in ("sepa_transfer", "instant_transfer", "payee_add")
            else None,
            "payee_is_new": event_type == "payee_add",
            "merchant_category": "groceries" if event_type == "card_purchase" else None,
            "country": "AT",
        }
    return {
        "medium": "phone",
        "intent": "password_reset",
        "kba_passed": rng.random() < 0.8,
        "caller_number_hash": rng.choice(["cn-1", "cn-2", "cn-3", None]),
        "agent_id": "agent-01",
        "transcript": ["Customer: hello", "Agent: hi"],
    }


def _devices(rng: random.Random, i: int) -> list[str]:
    return [f"fp-{i:04d}", f"fp-{i:04d}b"][: rng.randint(1, 2)]


def synthetic(n_events: int, *, accounts: int = 150, seed: int = 0) -> tuple[list[dict], list[dict]]:
    """A deterministic world: ``accounts`` customers and ``n_events`` events over 30 days."""
    rng = random.Random(f"store-test:{seed}")
    rows = [
        account(
            f"C{i:04d}", devices=[f"fp-{i:04d}", f"fp-{i:04d}b"][: rng.randint(1, 2)], payees=[f"py-{i:04d}"]
        )
        for i in range(1, accounts + 1)
    ]
    shared_devices = [f"fp-shared-{k}" for k in range(5)]
    payees = [f"py-{i:04d}" for i in range(1, accounts + 1)] + [f"py-mule-{k}" for k in range(3)]
    drafts = []
    for _ in range(n_events):
        owner = rng.choice(rows)
        channel = rng.choices(list(CHANNEL_TYPES), weights=[45, 15, 32, 8])[0]
        event_type = rng.choice(CHANNEL_TYPES[channel])
        minutes = rng.randrange(0, 30 * 24 * 6) * 10  # a 10-minute grid: many events share a second
        device = None
        if channel in ("login", "device"):
            device = rng.choice(
                [*owner["known_devices"], rng.choice(shared_devices), f"fp-new-{rng.randrange(50)}"]
            )
        drafts.append(
            (
                minutes,
                rng.random(),
                owner["account_id"],
                channel,
                event_type,
                _payload(rng, channel, event_type, payees),
                device,
            )
        )
    drafts.sort()
    events = [
        event(
            f"ev-{index:05d}",
            minutes,
            account_id,
            channel,
            event_type,
            payload,
            device_fp=device,
            session_id=f"s-{index}" if device else None,
            ip=f"2001:db8::{index % 300:x}" if device else None,
            asn=64500 + index % 7 if device else None,
            asn_type="isp" if device else None,
        )
        for index, (minutes, _, account_id, channel, event_type, payload, device) in enumerate(
            drafts, start=1
        )
    ]
    return rows, events
