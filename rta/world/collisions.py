"""Genuine customers who meet a remembered attacker identifier (docs/shared-identifier-stress.md).

In the main world no genuine customer ever touches an identifier of a confirmed attack, so an exact match
cannot be a false alarm there. :func:`collide` changes a finished world so that a share of its genuine
customers does, once each and after the analyst's confirmation: they pay the mule account (``payee``), come
from the attacker's rented server (``exit``) or use the attacker's device (``device``). The page holds the
rule and its reasons.

It is an overlay like ``rta.world.stress.hide_callers``: nothing in the generator knows it, and share 0 gives
back the very world it was given. Every customer has random streams of their own, one that says whether and
in which way they collide and one per kind. So a customer who collides at a smaller share does the same at a
larger one, and a collision of one kind is the same however many kinds are allowed.

Only the tuning seeds 0-1 and the development seeds 100-119 can be changed (``check_stress_seed``).
"""

from __future__ import annotations

import copy
import random
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from rta.world.generator import DAY, MINUTE, WorldData, _sha, dumps_json, dumps_jsonl, mfa_auth
from rta.world.stress import check_stress_seed

KINDS = ("payee", "exit", "device")
INDICATOR = {"payee": "payee_ids", "exit": "ips", "device": "device_fps"}  # as campaigns.json names them
TRANSFERS = ("sepa_transfer", "instant_transfer")
SECOND_FACTORS = ("password+sms", "password+push", "passkey")
LOOKALIKE = "shared_identifier"  # the label of the events that a collision adds
LONGEST = 15 * MINUTE + 20 * MINUTE  # from the login to the payment, at most


@dataclass(frozen=True)
class Collision:
    account_id: str
    kind: str
    value: str  # the remembered identifier
    event_ids: tuple[str, ...]  # the customer's events that carry it


@dataclass
class _Row:
    ts: str
    event: dict[str, Any]
    label: dict[str, Any]


def collide(
    world: WorldData, share: float, kinds: Sequence[str] = KINDS
) -> tuple[WorldData, list[Collision]]:
    """``world`` with collisions of ``kinds`` for about ``share`` of its genuine customers, and the list of
    them. At share 0 it is ``world`` itself."""
    check_stress_seed(world.seed)
    if not 0 <= share <= 1:
        raise ValueError(f"the share must lie between 0 and 1, not {share!r}")
    if not kinds or len(set(kinds)) != len(kinds) or not set(kinds) <= set(KINDS):
        raise ValueError(f"the kinds are some of {', '.join(KINDS)}, not {list(kinds)}")
    if share == 0:
        return world, []
    remembered = _remembered(world)
    payments = _first_payments(world)
    victims = {c["victim_account_id"] for c in world.campaigns}
    rows = [
        _Row(e["ts"], e, label)
        for e, label in zip(copy.deepcopy(world.events), copy.deepcopy(world.labels), strict=True)
    ]
    by_account: dict[str, list[_Row]] = {}
    for row in rows:
        by_account.setdefault(row.event["account_id"], []).append(row)
    added: list[_Row] = []
    touched: list[tuple[str, str, str, list[_Row]]] = []
    for account in world.accounts:
        account_id = account["account_id"]
        rng = random.Random(f"rta-world-collisions:{world.seed}:{account_id}")
        if account_id in victims or rng.random() >= share:
            continue
        own = by_account.get(account_id, [])
        possible = {}
        for kind in KINDS:
            if kind in kinds:
                stream = random.Random(f"rta-world-collisions:{world.seed}:{account_id}:{kind}")
                found = _choose(stream, kind, remembered[kind], own, account, _end(world))
                if found is not None:
                    possible[kind] = (stream, *found)
        if not possible:
            continue
        kind = rng.choice(list(possible))
        stream, known, login = possible[kind]
        if kind == "payee":
            changed = new = _pay(stream, known, login, own, account, payments)
        elif kind == "exit":
            changed, new = _come_from(known, login, own), []
        else:
            changed, new = _use_device(stream, known, login, own, account)
        added += new
        touched.append((account_id, kind, known.value, changed))
    return _rebuilt(world, rows + added, touched, share, kinds)


# ----- what is remembered, and when ----------------------------------------------------------------


@dataclass(frozen=True)
class _Known:
    value: str
    since: str  # the first confirmation of a campaign that used it
    event: Mapping[str, Any]  # an attack event with it: what a lookup says about the address or the device


def _remembered(world: WorldData) -> dict[str, list[_Known]]:
    """The identifiers that the confirmed campaigns left, by kind, in the order of their confirmation."""
    events = {e["event_id"]: e for e in world.events}
    found: dict[str, dict[str, _Known]] = {kind: {} for kind in KINDS}
    confirmed = [c for c in world.campaigns if c["analyst_confirmed"]]
    for campaign in sorted(confirmed, key=lambda c: (c["confirmed_at"], c["campaign_id"])):
        for kind, name in INDICATOR.items():
            for value in campaign["indicators"][name]:
                event = next(
                    e for e in map(events.__getitem__, campaign["event_ids"]) if _carried(e, kind) == value
                )
                found[kind].setdefault(value, _Known(value, campaign["confirmed_at"], event))
    return {kind: list(known.values()) for kind, known in found.items()}


def _carried(event: Mapping[str, Any], kind: str) -> str | None:
    if kind == "payee":
        return event["payload"].get("payee_id")
    return event["ip"] if kind == "exit" else event["device_fp"]


def _first_payments(world: WorldData) -> list[tuple[str, float]]:
    """Every genuine customer's first payment to each payee they added during the month: (type, euros)."""
    victims = {c["victim_account_id"] for c in world.campaigns}
    waiting: set[tuple[str, str]] = set()
    payments = []
    for event in world.events:
        if event["account_id"] in victims or event["channel"] != "transaction":
            continue
        pair = (event["account_id"], event["payload"]["payee_id"])
        if event["event_type"] == "payee_add":
            waiting.add(pair)
        elif event["event_type"] in TRANSFERS and pair in waiting:
            waiting.discard(pair)
            payments.append((event["event_type"], event["payload"]["amount_eur"]))
    return payments


def _end(world: WorldData) -> str:
    """The last second at which a session can begin, so that a payment still fits into the month."""
    start = datetime.strptime(world.manifest["start"], "%Y-%m-%dT%H:%M:%SZ")
    return _format(start + timedelta(seconds=world.manifest["days"] * DAY - LONGEST))


# ----- the three kinds -----------------------------------------------------------------------------


def _choose(
    rng: random.Random,
    kind: str,
    remembered: list[_Known],
    own: list[_Row],
    account: Mapping[str, Any],
    end: str,
) -> tuple[_Known, _Row] | None:
    """One remembered identifier and one of the customer's sessions after its confirmation, or None when there
    is none. A device collision needs a fresh login on a device that the customer had on day 0."""
    logins = [
        row
        for row in own
        if row.event["event_type"] == "login" and row.event["payload"]["result"] == "success" and row.ts < end
    ]
    if kind == "device":
        logins = [
            row
            for row in logins
            if row.event["payload"]["auth_method"] != "session_cookie"
            and row.event["device_fp"] in account["known_devices"]
        ]
    possible = [
        (known, after) for known in remembered if (after := [r for r in logins if r.ts > known.since])
    ]
    if not possible:
        return None
    known, after = rng.choice(possible)
    return known, rng.choice(after)


def _pay(
    rng: random.Random,
    known: _Known,
    login: _Row,
    own: list[_Row],
    account: Mapping[str, Any],
    payments: list[tuple[str, float]],
) -> list[_Row]:
    """The customer adds the mule account in the session and pays it."""
    at = _later(login.ts, rng.randrange(MINUTE, 15 * MINUTE))
    paid = _later(at, rng.randrange(MINUTE, 20 * MINUTE))
    kind, eur = rng.choice(payments)
    limits = [
        r.event["payload"]["amount_eur"]
        for r in own
        if r.event["event_type"] == "limit_change" and r.ts <= paid
    ]
    if limits:
        eur = min(eur, limits[-1])

    def transaction(ts: str, event_type: str, amount_eur: float | None) -> _Row:
        payload = {
            "type": event_type,
            "amount_eur": amount_eur,
            "payee_id": known.value,
            "payee_is_new": event_type == "payee_add",
            "merchant_category": None,
            "country": account["home_country"],
        }
        return _beside(login, ts, "transaction", event_type, payload)

    return [transaction(at, "payee_add", None), transaction(paid, kind, eur)]


def _come_from(known: _Known, login: _Row, own: list[_Row]) -> list[_Row]:
    """The login, and what follows it at its address up to the next login, come from the attacker's server."""
    visit = [row for row in _visit(login, own) if row.event["ip"] == login.event["ip"]]
    for row in visit:
        for key in ("ip", "asn", "asn_type", "geo_country", "geo_city"):
            row.event[key] = known.event[key]
    return visit


def _use_device(
    rng: random.Random, known: _Known, login: _Row, own: list[_Row], account: Mapping[str, Any]
) -> tuple[list[_Row], list[_Row]]:
    """The session runs on the attacker's device, also when it is resumed: (its events, the added one). Events
    after a change of its fingerprint, such as a browser update, keep that other fingerprint. As the generator
    does for a new device, the login needs the second factor of a customer who has one, and the bank records
    the device."""
    old, session = login.event["device_fp"], login.event["session_id"]
    visit = [id(row) for row in _visit(login, own)]
    changed = [
        row
        for row in own
        if row.event["device_fp"] == old
        and (row.event["session_id"] == session or (id(row) in visit and row.event["session_id"] is None))
    ]
    via = "app" if known.event["ua_family"].startswith("BankApp") else "web"
    for row in changed:
        for key in ("device_fp", "ua_family", "os"):
            row.event[key] = known.event[key]
        if row.event["payload"].get("initiated_via") in ("app", "web"):
            row.event["payload"]["initiated_via"] = via
    if login.event["payload"]["auth_method"] == "password":  # a device the bank trusted
        factor = _second_factor(login, own, account)
        login.event["payload"]["auth_method"] = factor
        login.event["payload"]["mfa_prompts_count"] = 1 if factor == "password+push" else 0
    payload = {
        "action": "new_device_seen",
        "old_value_hash": None,
        "new_value_hash": None,
        "initiated_via": via,
    }
    seen = _beside(
        login, _later(login.ts, rng.randrange(5, 60)), "device", "new_device_seen", payload, session_id=None
    )
    return [*changed, seen], [seen]


def _second_factor(login: _Row, own: list[_Row], account: Mapping[str, Any]) -> str:
    """How the customer confirms a login: as they last did before this one, else with the factor of day 0."""
    methods = [
        r.event["payload"]["auth_method"]
        for r in own
        if r.event["event_type"] == "login" and r.event["payload"]["result"] == "success" and r.ts < login.ts
    ]
    used = [m for m in methods if m in SECOND_FACTORS]
    return used[-1] if used else mfa_auth(account["mfa_method"])


def _visit(login: _Row, own: list[_Row]) -> Iterator[_Row]:
    """The login and the customer's events after it, up to their next login."""
    start = next(i for i, row in enumerate(own) if row is login)
    yield login
    for row in own[start + 1 :]:
        if row.event["event_type"] == "login":
            return
        yield row


def _beside(
    login: _Row, ts: str, channel: str, event_type: str, payload: dict[str, Any], **envelope: Any
) -> _Row:
    """A new event from the login's session, device and address."""
    event = {
        **login.event,
        "ts": ts,
        "channel": channel,
        "event_type": event_type,
        "payload": payload,
        **envelope,
    }
    return _Row(ts, event, {**login.label, "benign_lookalike_type": LOOKALIKE})


def _later(ts: str, seconds: int) -> str:
    return _format(datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ") + timedelta(seconds=seconds))


def _format(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# ----- the changed world ---------------------------------------------------------------------------


def _rebuilt(
    world: WorldData,
    rows: list[_Row],
    touched: list[tuple[str, str, str, list[_Row]]],
    share: float,
    kinds: Sequence[str],
) -> tuple[WorldData, list[Collision]]:
    """The world from ``rows``, with the event ids given again in time order, as the generator gives them, so
    an id says nothing about how its event was made. An added event comes after the others of its second."""
    rows = sorted(rows, key=lambda row: row.ts)  # stable: the old order within a second, the added ones last
    new_id: dict[str, str] = {}
    for index, row in enumerate(rows, start=1):
        event_id = f"ev-{index:05d}"
        if row.label["benign_lookalike_type"] != LOOKALIKE:
            new_id[row.event["event_id"]] = event_id
        row.event["event_id"] = row.label["event_id"] = event_id
    campaigns = copy.deepcopy(world.campaigns)
    for campaign in campaigns:
        campaign["event_ids"] = [new_id[i] for i in campaign["event_ids"]]
        campaign["completion"]["event_id"] = new_id[campaign["completion"]["event_id"]]
    events, labels = [row.event for row in rows], [row.label for row in rows]
    collisions = [
        Collision(account_id, kind, value, tuple(sorted(row.event["event_id"] for row in changed)))
        for account_id, kind, value, changed in touched
    ]
    manifest = copy.deepcopy(world.manifest)
    channels: dict[str, int] = {}
    for event in events:
        channels[event["channel"]] = channels.get(event["channel"], 0) + 1
    manifest |= {"events": len(events), "events_by_channel": dict(sorted(channels.items()))}
    manifest["sha256"] |= {
        "events.jsonl": _sha(dumps_jsonl(events)),
        "labels.jsonl": _sha(dumps_jsonl(labels)),
        "campaigns.json": _sha(dumps_json(campaigns)),
    }
    manifest["shared_identifiers"] = {"share": share, "kinds": list(kinds), "customers": len(collisions)}
    return WorldData(
        world.seed, world.accounts, events, labels, campaigns, manifest, world.config
    ), collisions
