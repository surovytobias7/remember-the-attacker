from __future__ import annotations

import hashlib
import json
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from functools import cache
from itertools import combinations
from pathlib import Path

import pytest

from rta.world import BURNED_SEEDS, REPORTED_SEEDS, SeedNotAllowedError, WorldData, generate, write_world
from rta.world.attacks import CONTACT_ACTIONS, CREDENTIAL_ACTIONS
from rta.world.config import TRANSFER_LIMITS_EUR, WorldConfig, load_config
from rta.world.oracle import rule_scores
from rta.world.transcripts import IDENTITY_VERIFIED_NOTE, KBA_PASSED_NOTE, TRANSCRIPTS

# Only the tuning seeds and development seeds are generated here: the reported seeds 3-22 stay
# unseen until the tuning freeze commit, and the burned seed 2 is never generated.
SEEDS = (0, 1)
DEVELOPMENT_SEEDS = tuple(range(100, 120))
# Pooled with the tuning seeds for the check of every triple of event attributes (see
# test_no_triple_of_event_attributes_reveals_the_label).
TRIPLE_SEEDS = tuple(range(100, 160))

# Pinned output. A change here means the generated world changed: update the digests on purpose,
# in the same commit as the change, and say why in the commit message. The same digests on
# Linux and Windows CI prove the output does not depend on the platform.
GOLDEN = {
    0: "5bfbf3f0e5a6cc13924c4b232f9d661f545fc12df912b3aafcb98f17982c08e4",
    1: "8c8d18d216522cac715d7e1a42385e516716cada37e49f2504fd06b68698a7a6",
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
# Bots really do announce themselves: the stuffing bots' client (browser and operating system) may
# be attack-only, and so may any shape only their events have, since the client already gives
# those events away. Every other event shape an attack uses must also occur in benign traffic, or
# a detector could learn the label from the shape alone.
ALLOWED_ATTACK_ONLY = frozenset({("HeadlessChrome", "Linux")})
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
# bombing sends 5-15 denied prompts, then the approved one) is how banks detect push bombing,
# and the rules use it too.
COUNTS = {"mfa_prompts_count", "failed_attempts_last_hour"}
COUNT_CAP = 5
# Time of day (UTC) and the age of a session when it is resumed, as a detector would bucket them.
HOUR_BANDS = (("night", 5), ("morning", 9), ("day", 18), ("evening", 24))
SESSION_AGE = (("minutes", timedelta(hours=1)), ("hours", timedelta(days=1)), ("days", timedelta.max))
# Numeric payload fields (eleventh review: no genuine instant transfer of 4,356-4,950 euros, where
# cash-outs fall), each with the attribute that shapes its values: an amount with the transaction
# type, a login's round-trip time with the client class. A value becomes a band on a log scale,
# each band a fixed factor wider than the one below (see _band): 1.5 on the two tuning seeds, where
# large amounts are few, and 1.1 (about 10%) pooled with TRIPLE_SEEDS. A limit change's new limit is
# one of four values (limit_eur) and the counts are capped categories (COUNTS), so neither is here.
NUMERIC = {"amount_eur": "event_type", "rtt_ms": "ua_class"}
TUNING_BAND = 1.5
POOLED_BAND = 1.1
# The same numbers joined with every other attribute (twelfth review: an instant transfer of
# 4,000-4,800 euros from a device and to a payee both missing from the day-0 snapshot was
# attack-only, though the amount alone was not). Each takes part in every pair and every triple
# like any other attribute, with its context in its value ("instant_transfer", "browser"), so a pair
# of it and one other attribute is a join of three. Joined, a number is compared within a window
# centred on the attack value rather than in fixed bands: the attack value counts as matched by a
# genuine event with the same context and the same other values whose number lies within a factor
# of the window of it, either way. A band of a factor F also matches values up to F apart, but it
# puts a value just inside an edge next to a sliver of genuine values (the browser band of 8-16 ms
# holds only 15 ms), which a join of rare values then misses by chance. Values are compared on a
# grid of eighth-octaves (each step a factor 2^(1/8), about 9%), so a window reaches its factor
# plus at most one step: 4 on the two tuning seeds, 2 pooled with TRIPLE_SEEDS. Coarser than the
# bands checked alone, since a join of three holds far fewer genuine events than a transaction type.
JOIN_STEP = 2 ** (1 / 8)
TUNING_JOIN_WINDOW = 16  # steps of JOIN_STEP: a factor 4 either way
POOLED_JOIN_WINDOW = 8  # a factor 2 either way
# Wider joins of attributes on one event, checked on top of every pair (on the tuning seeds) and
# every triple (pooled with TRIPLE_SEEDS): the joins of four or five attributes earlier reviews
# found attack-only, kept so that the check never covers less than the hand-listed one it replaced,
# and each numeric band with the attribute that shapes it.
WIDER_JOINS = {
    "limit": ("limit_eur",),  # the new limit: an amount, so only checked alone
    **{f"{field} band": (context, f"{field}_band") for field, context in NUMERIC.items()},
    "network": ("channel", "event_type", "asn_type", "ua_class"),
    "device": ("event_type", "initiated_via", "asn_type", "ua_class"),
    "auth": ("auth_method", "result", "asn_type", "known", "day0"),
    "auth client": ("auth_method", "result", "asn_type", "ua_family", "os"),  # tenth review
    "support": ("medium", "intent", "kba_passed", "caller_matches"),
    "session": ("channel", "event_type", "session", "changed"),
    "resume": ("auth_method", "resume_age", "asn_type", "day0"),
    "hour": ("event_type", "result", "intent", "hour"),
    "client": ("event_type", "asn_type", "ua_family", "os", "ua_class"),
    "factor": ("auth_method", "result", "mfa_method"),
    "where": ("event_type", "initiated_via", "asn_type", "home_country", "home_city"),
}
# Attributes checked only in their joins above, never combined with the rest.
JOIN_ONLY = frozenset({"limit_eur", *(f"{field}_band" for field in NUMERIC)})
# The numbers joined with the rest, each compared within a window (see JOIN_STEP).
WINDOWED = frozenset(f"{field}_join" for field in NUMERIC)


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


@pytest.mark.parametrize("seed", [*BURNED_SEEDS, *REPORTED_SEEDS])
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
    assert 1500 <= len(w.events) <= 2250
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


Shape = tuple[tuple[str, object], ...]  # (attribute, value) pairs, sorted by attribute name


@cache
def _band_edges(factor: float) -> tuple[float, ...]:
    """1, factor, factor², ... up to past any amount: by repeated multiplication, so the edges are
    the same on every platform."""
    edges = [1.0]
    while edges[-1] < 1e7:
        edges.append(edges[-1] * factor)
    return tuple(edges)


def _band_index(value: float, factor: float) -> int:
    """The number of the band on a log scale that ``value`` falls in (-1 below 1): from one edge to
    the next, each ``factor`` times the one below (1-1.1, 1.1-1.21, ... for a factor of 1.1)."""
    return bisect_right(_band_edges(factor), value) - 1


def _band(value: float, factor: float) -> str:
    """The band ``value`` falls in, as its range."""
    edges, index = _band_edges(factor), _band_index(value, factor)
    return "below 1" if index < 0 else f"{edges[index]:.2f}-{edges[index + 1]:.2f}"


def _attributes(
    w: WorldData, exempt: frozenset[tuple[str, str]], factor: float
) -> Iterator[tuple[bool, str, Shape]]:
    """Per event: whether it is an attack, where it is (``seed:event_id``) and every categorical
    attribute a detector can read off that one event, given the day-0 snapshot and the events
    before it:

    - envelope: channel, event type, network type, browser or app, operating system, client class
      (bot, app or browser), and whether the event is in the account's home country and home city
      (a hosting provider's city is left out: it is wherever its data centre is). Raw places
      (country and city names, addresses, AS numbers) are not attributes: who the victim is says
      where they live, so a rare country next to a rare value would be a draw, not a shape;
    - payload: every categorical field, with counts capped at ``COUNT_CAP`` (identifiers, hashes
      and free text are left out; a limit change's new limit is kept for its own listed shape in
      ``WIDER_JOINS``, not combined with the rest);
    - numeric: each field in ``NUMERIC`` as its band on a log scale (``_band`` with ``factor``),
      kept only for its listed join in ``WIDER_JOINS``, and as its context and step on the grid
      of ``JOIN_STEP`` (``amount_eur_join``, ``rtt_ms_join``), combined with everything else;
    - derived: whether the device was known on day 0 or since (``day0``, ``known``), whether the
      payee was on the account's day-0 list (``payee_day0``; whether it was known by then needs no
      attribute: a transfer only goes to a payee added before it), whether a transaction's country
      is the home country, whether the session has a fingerprint other than the one it was opened
      with, how old a resumed session is, the time of day, whether a caller rang from the number
      registered on day 0, and the account's day-0 second factor.

    An event without a device or a location (a support contact, a change made by support) has
    None for what depends on them.

    Events from a client in ``exempt`` (browser and operating system) are left out: the client
    gives them away already, so a shape only they have tells a detector nothing more. A shape they
    share with other attack events is still checked on those.
    """
    accounts = {a["account_id"]: a for a in w.accounts}
    seen: dict[str, set[str]] = {}
    session_fp: dict[str, str] = {}
    session_start: dict[str, datetime] = {}
    for event, label in zip(w.events, w.labels, strict=True):
        p, a, fp = event["payload"], accounts[event["account_id"]], event["device_fp"]
        changed = None
        if event["session_id"] is not None and fp is not None:
            changed = session_fp.setdefault(event["session_id"], fp) != fp
        ts = datetime.fromisoformat(event["ts"].replace("Z", "+00:00"))
        age = None
        if event["session_id"] is not None:
            opened = session_start.setdefault(event["session_id"], ts)
            if p.get("auth_method") == "session_cookie":
                age = next(band for band, limit in SESSION_AGE if ts - opened < limit)
        caller = p.get("caller_number_hash")
        attributes: dict[str, object] = {
            key: event[key] for key in ("channel", "event_type", "asn_type", "ua_family", "os")
        }
        country, city = event["geo_country"], event["geo_city"]
        day0 = None if fp is None else fp in a["known_devices"]
        attributes.update(
            ua_class=_ua_class(event["ua_family"]),
            home_country=None if country is None else country == a["home_country"],
            home_city=None if city is None or event["asn_type"] == "hosting" else city == a["home_city"],
            day0=day0,
            known=None if fp is None else day0 or fp in seen.get(a["account_id"], ()),
            session=event["session_id"] is not None,
            changed=changed,
            resume_age=age,
            hour=next(band for band, end in HOUR_BANDS if ts.hour < end),
            caller_matches=None if caller is None else caller == a["registered_phone_hash"],
            mfa_method=a["mfa_method"],
        )
        attributes.update(
            (key, min(value, COUNT_CAP) if key in COUNTS else value)
            for key, value in p.items()
            if key not in NOT_CATEGORICAL
        )
        if p.get("country") is not None:
            # A raw place like the event's location: compared with the home country, not named
            # (twelfth review: a transfer's country is the account's own, so its name says who the
            # victim is, not how the attack runs).
            attributes["country"] = p["country"] == a["home_country"]
        payee = p.get("payee_id")
        attributes["payee_day0"] = None if payee is None else payee in a["payees"]
        if event["event_type"] == "limit_change":
            attributes["limit_eur"] = p["amount_eur"]
        else:
            for field, context in NUMERIC.items():
                if p.get(field) is not None:
                    attributes[f"{field}_band"] = _band(p[field], factor)
                    attributes[f"{field}_join"] = (attributes[context], _band_index(p[field], JOIN_STEP))
        if event["event_type"] == "new_device_seen":
            seen.setdefault(a["account_id"], set()).add(fp)
        if (event["ua_family"], event["os"]) not in exempt:
            yield label["is_attack"], f"{w.seed}:{event['event_id']}", tuple(sorted(attributes.items()))


def _unwitnessed(masks: list[int], size: int) -> list[tuple[int, ...]]:
    """The combinations of up to ``size`` of the attributes whose genuine bitsets are ``masks``
    that no genuine attribute set has together, found depth first with the bitset of the genuine
    sets having the combination so far. A combination is not extended past the first attribute
    that empties it, so supersets of a reported combination are only reported via another path."""
    found: list[tuple[int, ...]] = []
    stack: list[tuple[int, int, tuple[int, ...]]] = [(0, -1, ())]  # start, common bits, chosen
    while stack:
        start, common, chosen = stack.pop()
        for index in range(start, len(masks)):
            both = common & masks[index]
            if not both:
                found.append((*chosen, index))
            elif len(chosen) + 1 < size:
                stack.append((index + 1, both, (*chosen, index)))
    return found


def _attack_only(
    worlds: Iterable[WorldData],
    size: int,
    factor: float,
    window: int,
    exempt: frozenset[tuple[str, str]] = ALLOWED_ATTACK_ONLY,
) -> dict[Shape, list[str]]:
    """Attack-only shapes, exhaustively: every combination of up to ``size`` attributes of an attack
    event (see ``_attributes``; numeric bands ``factor`` wide for ``WIDER_JOINS``, and joined
    numbers matched within ``window`` steps of ``JOIN_STEP``), and its projection on each of
    ``WIDER_JOINS``, that no genuine event in ``worlds`` has with all those values together.
    Returns each with the attack events that have it; only minimal ones (a shape is not reported
    again inside a larger one)."""
    genuine: dict[Shape, int] = {}  # distinct genuine attribute sets -> bit number
    attacks: dict[Shape, list[str]] = {}
    for w in worlds:
        for is_attack, where, shape in _attributes(w, exempt, factor):
            if is_attack:
                attacks.setdefault(shape, []).append(where)
            else:
                genuine.setdefault(shape, len(genuine))
    # For each (attribute, value): the bitset of the genuine attribute sets that have it. A join
    # reads a payload field another channel lacks as None, on both sides.
    joined = {key for keys in WIDER_JOINS.values() for key in keys}
    having: dict[tuple[str, object], int] = {}
    for shape, bit in genuine.items():
        absent = joined - dict(shape).keys()
        for item in (*shape, *((key, None) for key in absent)):
            having[item] = having.get(item, 0) | 1 << bit

    # A joined number (see JOIN_STEP) is matched by the genuine sets whose value in the same
    # context lies within ``window`` steps of it.
    masks: dict[tuple[str, object], int] = {}

    def mask(item: tuple[str, object]) -> int:
        if item not in masks:
            key, value = item
            bits = having.get(item, 0)
            if key in WINDOWED:
                context, step = value  # type: ignore[misc]
                for near in range(step - window, step + window + 1):
                    bits |= having.get((key, (context, near)), 0)
            masks[item] = bits
        return masks[item]

    leaks: dict[Shape, list[str]] = {}
    combined: dict[Shape, list[Shape]] = {}  # attack attributes without JOIN_ONLY -> their leaks
    for shape, where in attacks.items():
        items = tuple(item for item in shape if item[0] not in JOIN_ONLY)
        if items not in combined:
            unwitnessed = _unwitnessed([mask(item) for item in items], size)
            minimal = [c for c in unwitnessed if not any(o != c and set(o) < set(c) for o in unwitnessed)]
            combined[items] = [tuple(items[i] for i in combo) for combo in minimal]
        parts = list(combined[items])
        values = dict(shape)
        for keys in WIDER_JOINS.values():
            part = tuple(sorted((key, values.get(key)) for key in keys))
            common = -1
            for item in part:
                common &= having.get(item, 0)
            if not common and not any(set(smaller) <= set(part) for smaller in parts):
                parts.append(part)
        for part in parts:
            leaks.setdefault(part, []).extend(where)
    return leaks


def _readable(shape: Shape) -> dict[str, object]:
    """``shape`` with each joined number as its context and the grid step of the attack value."""
    edges = _band_edges(JOIN_STEP)
    return {
        key: f"{value[0]} {edges[value[1]]:.2f}-{edges[value[1] + 1]:.2f}" if key in WINDOWED else value  # type: ignore[index]
        for key, value in shape
    }


def _describe(leaks: dict[Shape, list[str]]) -> str:
    rows = sorted(leaks.items(), key=lambda item: (len(item[0]), -len(item[1])))
    return "\n".join(
        f"{_readable(shape)}: {len(where)} attack events, e.g. {where[:3]}" for shape, where in rows[:40]
    )


def test_no_event_shape_reveals_the_label() -> None:
    """Pooled over the tuning seeds, every single attribute and every pair of attributes of an
    attack event (see ``_attributes``), and its projection on each of ``WIDER_JOINS`` (with numeric
    bands a factor 1.5 wide), also occurs together on some genuine event; an amount or round-trip
    time joined with another attribute is matched within a factor 4 either way. The check is
    exhaustive within that scope, so it does not depend on which joins a review happened to list
    (tenth and twelfth reviews)."""
    leaks = _attack_only((world(seed) for seed in SEEDS), 2, TUNING_BAND, TUNING_JOIN_WINDOW)
    assert not leaks, _describe(leaks)


# The joins of a large instant transfer with day-0 facts the twelfth review found attack-only
# (pooled over seeds 0-1 and 100-159: 283 attack events in 263 campaigns and 34 attack events,
# none genuine), narrower than the joined check above resolves.
REVIEWED_DEVICE_AND_PAYEE = "instant 4,000-4,799.99 euros, device and payee both missing on day 0"
REVIEWED_NO_SECOND_FACTOR = "instant 4,400-4,799.99 euros, no second factor on day 0"


def _reviewed_joins(w: WorldData) -> Iterator[tuple[str, bool]]:
    """For each event of ``w`` with one of the twelfth review's joins: the join, and whether the
    event is an attack."""
    accounts = {a["account_id"]: a for a in w.accounts}
    for event, label in zip(w.events, w.labels, strict=True):
        if event["event_type"] != "instant_transfer":
            continue
        a, p = accounts[event["account_id"]], event["payload"]
        if (
            4000 <= p["amount_eur"] < 4800
            and event["device_fp"] not in a["known_devices"]
            and p["payee_id"] not in a["payees"]
        ):
            yield REVIEWED_DEVICE_AND_PAYEE, label["is_attack"]
        if 4400 <= p["amount_eur"] < 4800 and a["mfa_method"] == "none":
            yield REVIEWED_NO_SECOND_FACTOR, label["is_attack"]


# Narrow bands of transfer amounts (thirteenth review: pooled over seeds 0-1 and 100-159, an instant
# transfer of 2,900-2,999.99 euros from a device and to a payee both missing on day 0 was 40 attack
# events in 40 campaigns and no genuine one, and of 4,500-4,599.99 euros 34 and none, though the
# window of a factor 2 above matched both). A transfer is put in its band of NARROW_BAND_EUR euros
# (0-99.99, 100-199.99, ...) with its type, joined with every subset of NARROW_BAND_FACTS: whether
# its device and its payee were on the account's day-0 snapshot, and the account's day-0 second
# factor. Every band with at least NARROW_BAND_MIN_ATTACKS attack transfers must hold a genuine one.
NARROW_BAND_EUR = 100
NARROW_BAND_MIN_ATTACKS = 5
NARROW_BAND_FACTS = ("device_day0", "payee_day0", "mfa_method")
NarrowBand = tuple[object, ...]  # (type, (fact, value), ..., band number)
REVIEWED_NARROW_BANDS = tuple(
    ("instant_transfer", ("device_day0", False), ("payee_day0", False), low // NARROW_BAND_EUR)
    for low in (2900, 4500)
)


def _narrow_bands(w: WorldData) -> Iterator[tuple[bool, str, NarrowBand]]:
    """Per transfer of ``w`` and per subset of ``NARROW_BAND_FACTS``: whether it is an attack,
    where it is (``seed:event_id``) and its narrow band with that subset of facts."""
    accounts = {a["account_id"]: a for a in w.accounts}
    for event, label in zip(w.events, w.labels, strict=True):
        if event["event_type"] not in ("sepa_transfer", "instant_transfer"):
            continue
        a, p = accounts[event["account_id"]], event["payload"]
        facts = {
            "device_day0": event["device_fp"] in a["known_devices"],
            "payee_day0": p["payee_id"] in a["payees"],
            "mfa_method": a["mfa_method"],
        }
        band = int(p["amount_eur"] // NARROW_BAND_EUR)
        for size in range(len(NARROW_BAND_FACTS) + 1):
            for keys in combinations(NARROW_BAND_FACTS, size):
                key = (event["event_type"], *((fact, facts[fact]) for fact in keys), band)
                yield label["is_attack"], f"{w.seed}:{event['event_id']}", key


def _count_narrow_bands(w: WorldData, bands: dict[NarrowBand, tuple[list[str], int]]) -> None:
    """Add the transfers of ``w`` to ``bands``: per narrow band, its attack transfers and the
    number of its genuine ones."""
    for is_attack, where, key in _narrow_bands(w):
        attacks, genuine = bands.get(key, ([], 0))
        if is_attack:
            attacks.append(where)
        bands[key] = (attacks, genuine + (not is_attack))


def _empty_narrow_bands(
    bands: dict[NarrowBand, tuple[list[str], int]], min_attacks: int = NARROW_BAND_MIN_ATTACKS
) -> dict[NarrowBand, list[str]]:
    """The bands with at least ``min_attacks`` attack transfers and no genuine one."""
    return {
        key: where for key, (where, genuine) in bands.items() if len(where) >= min_attacks and not genuine
    }


def _readable_band(key: NarrowBand) -> str:
    low = int(str(key[-1])) * NARROW_BAND_EUR
    return f"{key[0]} {dict(key[1:-1])} {low}-{low + NARROW_BAND_EUR - 0.01:.2f}"


@cache
def _pooled() -> tuple[
    dict[Shape, list[str]], Counter[tuple[str, bool]], dict[NarrowBand, tuple[list[str], int]]
]:
    """The triple check over the tuning seeds and TRIPLE_SEEDS, with the twelfth review's joins and
    the narrow bands of transfer amounts counted on the way, so the development worlds are
    generated once for all three."""
    joins: Counter[tuple[str, bool]] = Counter()
    narrow: dict[NarrowBand, tuple[list[str], int]] = {}

    def worlds() -> Iterator[WorldData]:
        for seed in (*SEEDS, *TRIPLE_SEEDS):
            w = world(seed) if seed in SEEDS else generate(seed)
            joins.update(_reviewed_joins(w))
            _count_narrow_bands(w, narrow)
            yield w

    leaks = _attack_only(worlds(), 3, POOLED_BAND, POOLED_JOIN_WINDOW)
    return leaks, joins, narrow


def test_no_triple_of_event_attributes_reveals_the_label() -> None:
    """Every combination of up to three attributes of an attack event, and every wider join (with
    numeric bands a factor 1.1 wide), also occurs on a genuine event, pooled over the tuning seeds
    and the development seeds 100-159; an amount or round-trip time joined with up to two other
    attributes is matched within a factor 2 either way. Two seeds alone are too few for triples and
    narrow bands: a triple of rare values (a browser, a country and a time of day, say), or an
    instant transfer of 2,048-2,253 euros, is often missing there by chance. Pooled over enough
    worlds, a shape benign traffic cannot produce stands out from one it merely did not draw (on
    seeds 0-1 and 100-119 alone, 5 triples of stolen-cookie events on Safari or macOS are missing
    by chance)."""
    leaks, _, _ = _pooled()
    assert not leaks, _describe(leaks)


def test_reviewed_large_instant_transfers_occur_in_genuine_traffic() -> None:
    """Pooled over the tuning seeds and TRIPLE_SEEDS, genuine customers also make the instant
    transfers the twelfth review found only attackers making: 4,000-4,799.99 euros from a device
    and to a payee that are both missing from the account's day-0 snapshot, and 4,400-4,799.99
    euros from an account without a second factor on day 0. Attacks still make both, so the check
    keeps its meaning."""
    _, joins, _ = _pooled()
    for join in (REVIEWED_DEVICE_AND_PAYEE, REVIEWED_NO_SECOND_FACTOR):
        assert joins[(join, True)] > 0, joins
        assert joins[(join, False)] > 0, joins


def test_narrow_bands_of_cash_out_sums_hold_genuine_transfers() -> None:
    """Pooled over the tuning seeds and TRIPLE_SEEDS, every band of 100 euros with at least five
    attack transfers of one type, joined with any of whether the device and the payee were on the
    account's day-0 snapshot and the account's day-0 second factor, also holds a genuine transfer
    (thirteenth review). Cash-outs and genuine payments to someone new draw their sums from one
    sampler (``generator.cash_out_sum``), so a band can only be empty when genuine transfers of a
    join are too few; the check is not vacuous: hundreds of bands have five attack transfers or
    more, the review's two among them."""
    _, _, bands = _pooled()
    empty = _empty_narrow_bands(bands)
    assert not empty, "\n".join(
        f"{_readable_band(key)}: {len(where)} attack transfers, e.g. {where[:3]}"
        for key, where in sorted(empty.items(), key=lambda item: -len(item[1]))[:40]
    )
    checked = [key for key, (where, _) in bands.items() if len(where) >= NARROW_BAND_MIN_ATTACKS]
    assert len(checked) >= 200, len(checked)
    assert set(REVIEWED_NARROW_BANDS) <= set(checked)


def test_the_narrow_band_check_finds_a_band_without_genuine_transfers() -> None:
    """The narrow-band check reports a band of cash-outs that genuine transfers avoid: on the
    tuning seeds, with every genuine transfer moved out of the band of a cash-out, that band is
    reported with its type and day-0 facts (thirteenth review: genuine transfers skipped the
    band of 2,900-2,999.99 euros that 40 cash-outs fell in)."""
    worlds = [world(seed) for seed in SEEDS]
    cash_out = next(
        e
        for e, label in zip(worlds[0].events, worlds[0].labels, strict=True)
        if label["is_attack"] and e["event_type"] == "instant_transfer" and e["payload"]["amount_eur"] >= 900
    )
    band = int(cash_out["payload"]["amount_eur"] // NARROW_BAND_EUR)
    moved = []
    for w in worlds:
        events = [{**event, "payload": dict(event["payload"])} for event in w.events]
        for event, label in zip(events, w.labels, strict=True):
            p = event["payload"]
            transfer = event["event_type"] in ("sepa_transfer", "instant_transfer")
            if transfer and not label["is_attack"] and p["amount_eur"] // NARROW_BAND_EUR == band:
                p["amount_eur"] += NARROW_BAND_EUR * 2
        moved.append(replace(w, events=events))
    bands: dict[NarrowBand, tuple[list[str], int]] = {}
    for w in moved:
        _count_narrow_bands(w, bands)
    empty = _empty_narrow_bands(bands, min_attacks=1)
    assert ("instant_transfer", ("device_day0", False), ("payee_day0", False), band) in empty
    assert f"0:{cash_out['event_id']}" in empty[("instant_transfer", band)]


def test_the_shape_check_finds_attack_only_shapes() -> None:
    """The check is not vacuous: without the bot exemption it reports the stuffing bots' client."""
    leaks = _attack_only(
        (world(seed) for seed in SEEDS), 1, TUNING_BAND, TUNING_JOIN_WINDOW, exempt=frozenset()
    )
    assert {(("ua_family", "HeadlessChrome"),), (("ua_class", "bot"),)} <= set(leaks)


def test_the_shape_check_joins_amounts_with_other_attributes() -> None:
    """Amounts are joined with the other attributes: when no genuine instant transfer from an
    account without a second factor exceeds 100 euros, the cash-outs of credential stuffing (which
    targets only such accounts) are reported with that join, though other accounts make instant
    transfers of their size (twelfth review)."""
    worlds = []
    for seed in SEEDS:
        w = world(seed)
        mfa = {a["account_id"]: a["mfa_method"] for a in w.accounts}
        events = [{**event, "payload": dict(event["payload"])} for event in w.events]
        for event, label in zip(events, w.labels, strict=True):
            if (
                not label["is_attack"]
                and event["event_type"] == "instant_transfer"
                and mfa[event["account_id"]] == "none"
            ):
                event["payload"]["amount_eur"] = min(event["payload"]["amount_eur"], 100.0)
        worlds.append(replace(w, events=events))
    leaks = _attack_only(worlds, 2, TUNING_BAND, TUNING_JOIN_WINDOW)
    joined = [
        dict(shape) for shape in leaks if {key for key, _ in shape} == {"amount_eur_join", "mfa_method"}
    ]
    assert joined, _describe(leaks)
    assert all(s["mfa_method"] == "none" and s["amount_eur_join"][0] == "instant_transfer" for s in joined)


def test_the_shape_check_finds_an_amount_genuine_traffic_never_has() -> None:
    """The numeric bands are checked too: a cash-out moved into a band no genuine instant transfer
    reaches is reported with its transaction type (eleventh review: genuine instant transfers
    skipped 4,356-4,950 euros)."""
    w = world(0)
    events = [{**event, "payload": dict(event["payload"])} for event in w.events]
    cash_out = next(
        event
        for event, label in zip(events, w.labels, strict=True)
        if label["is_attack"] and event["event_type"] == "instant_transfer"
    )
    cash_out["payload"]["amount_eur"] = 99_999.0
    leaks = _attack_only([replace(w, events=events), world(1)], 1, TUNING_BAND, TUNING_JOIN_WINDOW)
    band = _band(99_999.0, TUNING_BAND)
    assert (("amount_eur_band", band), ("event_type", "instant_transfer")) in leaks, _describe(leaks)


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
    """A session is opened by a fresh login before anything else uses it (a cookie resume does not
    open one: nineteenth review), and money goes to a new payee only after that payee was added."""
    w = world(seed)
    opened: set[str] = set()
    payees = {a["account_id"]: set(a["payees"]) for a in w.accounts}
    for event in w.events:
        p, session = event["payload"], event["session_id"]
        if event["channel"] == "login" and p["auth_method"] != "session_cookie":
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
# comes before the attacker's last step; 226 and 219, see test_freezes_at_the_end_of_the_world.
@pytest.mark.parametrize("seed", [*SEEDS, 209, 376, 226, 219])
def test_victims_cannot_log_in_after_their_credentials_are_taken(seed: int) -> None:
    """After an attacker changes a victim's password, the victim's own fresh logins fail; after a
    number change, so do their SMS logins (a password-only login on a trusted device or a push
    still works); after support enrols the attacker's phone, so does every login that needs a
    second factor. After the first failure the victim calls support, and once the bank freezes
    online banking no session activity follows (fifth, sixth and tenth review)."""
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    config = load_config()
    end = (config.world.start + timedelta(days=config.world.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    checked = 0
    for campaign in w.campaigns:
        taken = _taken(w, campaign)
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
        resets = [e["ts"] for e in taken if e["event_type"] in ("password_reset", "password_change")]
        enrolled = [e["ts"] for e in taken if e["event_type"] == "mfa_enroll"]
        for e in fresh:
            if e["payload"]["result"] == "success":
                assert not resets or e["ts"] < min(resets), e["event_id"]
                assert e["payload"]["auth_method"] != "password+sms", e["event_id"]
                assert not enrolled or e["payload"]["auth_method"] == "password", e["event_id"]
        fresh = _caused_failures(taken, fresh)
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
    notes = {KBA_PASSED_NOTE, IDENTITY_VERIFIED_NOTE}
    pool |= {tuple(line for line in lines if line not in notes) for lines in pool}
    texts = [tuple(e["payload"]["transcript"]) for e in world(seed).events if e["channel"] == "support"]
    assert texts
    assert set(texts) <= pool


def test_support_notes_agree_with_the_security_questions() -> None:
    """Review of PR #12: genuine phone contacts said "Passed the security questions" with
    kba_passed false, and chats and emails, where none are asked, said it too; failed calls said
    the agent verified the caller's identity (807 and 42 contacts on seeds 0-1 and 100-399 at
    world-v1). Each note must agree with the fields, and the scripts that carry a note must keep
    it where it agrees, so the test fails if the notes vanish everywhere."""
    with_note = {lines[0]: note for scripts in TRANSCRIPTS.values() for lines in scripts for note in lines
                 if note in (KBA_PASSED_NOTE, IDENTITY_VERIFIED_NOTE)}  # fmt: skip
    kept: Counter[str] = Counter()
    for seed in (*SEEDS, *DEVELOPMENT_SEEDS):
        w = world(seed) if seed in SEEDS else generate(seed)
        for p in (e["payload"] for e in w.events if e["channel"] == "support"):
            passed = p["medium"] == "phone" and p["kba_passed"] is True
            failed = p["medium"] == "phone" and p["kba_passed"] is False
            note = with_note.get(p["transcript"][0])
            if note == KBA_PASSED_NOTE:
                assert (KBA_PASSED_NOTE in p["transcript"]) == passed, p
            elif note == IDENTITY_VERIFIED_NOTE:
                assert (IDENTITY_VERIFIED_NOTE in p["transcript"]) == (not failed), p
            else:
                assert KBA_PASSED_NOTE not in p["transcript"]
                assert IDENTITY_VERIFIED_NOTE not in p["transcript"]
            kept.update(n for n in (KBA_PASSED_NOTE, IDENTITY_VERIFIED_NOTE) if n in p["transcript"])
    assert kept[KBA_PASSED_NOTE] > 0
    assert kept[IDENTITY_VERIFIED_NOTE] > 0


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


@pytest.mark.parametrize("seed", [*SEEDS, *DEVELOPMENT_SEEDS])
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


def test_cross_account_joins_have_genuine_counterparts() -> None:
    """Crews reuse a caller number, a phone and mule payees across victims. Each join a detector can
    make across accounts, in the shape attacks have it, must also match genuine activity (shared
    look-alike episodes), so that a join alone is not attack infrastructure. Pooled over the tuning
    and development seeds; the device join is split by client (the bank's app or a browser) and by
    event, and every key an attack matches must have a genuine match too (first review of PR #24:
    an app device or a second-factor enrolment on a device another account used was attack-only).
    Every join must still match attacks, so the test also checks the joins still describe them."""
    found: Counter[tuple[str, bool]] = Counter()
    for seed in (*SEEDS, *DEVELOPMENT_SEEDS):
        w = world(seed) if seed in SEEDS else generate(seed)
        day0_devices = {fp for a in w.accounts for fp in a["known_devices"]}
        day0_payees = {py for a in w.accounts for py in a["payees"]}
        phones = {a["registered_phone_hash"] for a in w.accounts}
        callers: dict[str, set[str]] = {}
        devices: dict[str, set[str]] = {}
        payees: dict[str, set[str]] = {}
        added_at: dict[tuple[str, str], float] = {}
        for event, label in zip(w.events, w.labels, strict=True):
            account, p, attack = event["account_id"], event["payload"], label["is_attack"]
            kind = event["event_type"]
            if kind == "support_contact" and p["caller_number_hash"]:
                number = p["caller_number_hash"]
                heard = callers.setdefault(number, set())
                if (
                    heard - {account}
                    and number not in phones
                    and p["intent"] in ("mfa_reset", "phone_change")
                ):
                    found[
                        (f"unregistered number already heard about another account, {p['intent']}", attack)
                    ] += 1
                heard.add(account)
            fp = event["device_fp"]
            if fp is not None and fp not in day0_devices:
                used = devices.setdefault(fp, set())
                if used - {account} and kind in ("login", "new_device_seen", "mfa_enroll"):
                    client = "app" if event["ua_family"].startswith("BankApp") else "browser"
                    found[
                        (f"{client} device unknown on day 0, already used by another account: {kind}", attack)
                    ] += 1
                used.add(account)
            if kind == "payee_add" and p["payee_id"] not in day0_payees:
                added = payees.setdefault(p["payee_id"], set())
                if added - {account}:
                    added_at[(account, p["payee_id"])] = _epoch(event["ts"])
                added.add(account)
            elif kind in ("sepa_transfer", "instant_transfer"):
                since = added_at.get((account, p["payee_id"]))
                if since is not None and _epoch(event["ts"]) - since <= 3600 and p["amount_eur"] >= 900:
                    found[
                        (
                            f"900 euros or more within an hour to a new payee another account added: {kind}",
                            attack,
                        )
                    ] += 1
    attack_keys = {name for name, attack in found if attack}
    assert any(k.startswith("unregistered number") for k in attack_keys), found
    assert any(k.startswith("app device") for k in attack_keys), found
    assert any(k.startswith("900 euros") for k in attack_keys), found
    for name in attack_keys:
        assert found[(name, False)] > 0, (name, found)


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


def _taken(w: WorldData, campaign: dict) -> list[dict]:
    """The campaign's events that take a credential from the victim: a number change, a password
    reset or change, or support enrolling the attacker's phone as the second factor."""
    return [
        e
        for e in w.events
        if e["event_id"] in campaign["event_ids"]
        and (
            e["event_type"] in ("phone_change", "password_reset", "password_change")
            or (e["event_type"] == "mfa_enroll" and e["payload"]["initiated_via"] == "support")
        )
    ]


def _caused_failures(taken: list[dict], logins: list[dict]) -> list[dict]:
    """The victim's failed fresh logins that the attack caused: every one after a password reset
    or change, a failed SMS code after a number change, a failed push after support enrolled the
    attacker's phone. A mistyped password before a password-only login that works is not one."""
    first = {}
    for e in taken:
        first.setdefault(e["event_type"], e["ts"])
    reset = min((first[k] for k in ("password_reset", "password_change") if k in first), default=None)

    def after(kind: str, e: dict) -> bool:
        return kind in first and e["ts"] > first[kind]

    return [
        e
        for e in logins
        if e["payload"]["result"] != "success"
        and (
            (reset is not None and e["ts"] > reset)
            or (after("phone_change", e) and e["payload"]["auth_method"] == "password+sms")
            or (after("mfa_enroll", e) and e["payload"]["result"] == "fail_mfa")
        )
    ]


def _late_reactions(w: WorldData) -> set[str]:
    """How takeover victims' reactions end at the world's edge: "no call" when the first failed
    login comes too late for the call, "no freeze" when the call is made but the freeze would land
    after the end."""
    labels = {label["event_id"]: label for label in w.labels}
    cases = set()
    for campaign in w.campaigns:
        taken = _taken(w, campaign)
        if not taken:
            continue
        own = [
            e
            for e in w.events
            if e["account_id"] == campaign["victim_account_id"]
            and e["ts"] > min(x["ts"] for x in taken)
            and not labels[e["event_id"]]["is_attack"]
        ]
        logins = [
            e for e in own if e["channel"] == "login" and e["payload"]["auth_method"] != "session_cookie"
        ]
        failed = _caused_failures(taken, logins)
        called = [e for e in own if e["channel"] == "support" and e["payload"]["intent"] == "account_access"]
        if failed and not called:
            cases.add("no call")
        elif failed and campaign["online_banking_frozen_at"] is None:
            cases.add("no freeze")
    return cases


@pytest.mark.parametrize(("seed", "case"), [(226, "no call"), (219, "no freeze")])
def test_freezes_at_the_end_of_the_world(seed: int, case: str) -> None:
    """The edge cases test_victims_cannot_log_in_after_their_credentials_are_taken checks really
    occur on its development seeds (eighth review: seed 555 had stopped covering one; the tenth
    review's changes moved them from seeds 2351 and 2251; the shared look-alike episodes moved
    "no call" from seed 823)."""
    assert case in _late_reactions(world(seed))


# 832 and 2079: development seeds with a routine login between support's enrolment and the
# customer's first login with the new phone (see test_the_old_factor_ends_at_the_enrolment); 1266:
# see test_no_login_uses_a_factor_support_replaced.
@pytest.mark.parametrize("seed", [*SEEDS, 100, 101, 832, 1266, 2079])
def test_genuine_logins_use_the_factor_the_account_has(seed: int) -> None:
    """A genuine fresh login uses the account's current second factor (the day-0 one, or push from
    the moment support enrolled a push app), or the password alone on a device the bank already
    trusts (known on day 0 or seen since). After support resets the second factor or replaces a
    lost phone, no push or passkey login succeeds until a new device is enrolled. After support
    enrols an attacker's phone, no genuine login that needs a second factor succeeds (eighth to
    tenth review)."""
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
            if e["event_type"] == "mfa_enroll" and e["payload"]["initiated_via"] == "support":
                factor[e["account_id"]] = "the attacker's push app"
            continue
        account, p = e["account_id"], e["payload"]
        if e["event_type"] == "support_contact" and p["intent"] in ("mfa_reset", "phone_change"):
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


# A development seed with a routine login between support's enrolment of a push app and the
# customer's first login with the new phone: 832 (account C0039, a help-desk reset: enrolment
# ev-00494, routine login ev-00497, first use ev-00498; a passkey on day 0). Seed 2079's lost-phone
# case (C0133) was a routine login on the lost phone itself, which no longer happens (eighteenth
# review); no lost-phone episode on seeds 100-3999 has another routine login in that window.
@pytest.mark.parametrize(("seed", "account"), [(832, "C0039")])
def test_the_old_factor_ends_at_the_enrolment(seed: int, account: str) -> None:
    """The old factor is gone from the enrolment on, so a routine login before the customer's first
    login with the new phone asks for a push too. The tenth review found a passkey still used
    there on seed 1266; the episodes of that world have moved since, so these seeds pin the case.
    """
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    own = [e for e in w.events if e["account_id"] == account and not labels[e["event_id"]]["is_attack"]]
    enrolment = next(
        e for e in own if e["event_type"] == "mfa_enroll" and e["payload"]["initiated_via"] == "support"
    )
    episode = labels[enrolment["event_id"]]["benign_lookalike_type"]
    first = next(
        e
        for e in own
        if e["channel"] == "login"
        and e["ts"] > enrolment["ts"]
        and labels[e["event_id"]]["benign_lookalike_type"] == episode
    )
    routine = [
        e["payload"]["auth_method"]
        for e in own
        if e["channel"] == "login"
        and enrolment["ts"] < e["ts"] < first["ts"]
        and labels[e["event_id"]]["benign_lookalike_type"] is None
    ]
    assert routine, "the case this test is about: a routine login between enrolment and first use"
    assert set(routine) <= {"password+push", "password", "session_cookie"}
    later = [
        e["payload"]["auth_method"] for e in own if e["channel"] == "login" and e["ts"] > enrolment["ts"]
    ]
    assert "passkey" not in later


# 1266: the tenth review's development seed, where account C0124 still used its old passkey three
# minutes after support had enrolled a push app (ev-00780, ev-00783).
@pytest.mark.parametrize("seed", [*SEEDS, 1266])
def test_no_login_uses_a_factor_support_replaced(seed: int) -> None:
    """Once support has enrolled a push app on an account, for the customer or for an attacker, no
    login on it, genuine or not, failed or not, uses SMS codes or a passkey: the enrolment replaces
    the old factor at once (tenth review)."""
    w = world(seed)
    replaced: set[str] = set()
    for e in w.events:
        if e["event_type"] == "mfa_enroll" and e["payload"]["initiated_via"] == "support":
            replaced.add(e["account_id"])
        elif e["channel"] == "login" and e["account_id"] in replaced:
            assert e["payload"]["auth_method"] in ("password+push", "password", "session_cookie"), e[
                "event_id"
            ]
    assert replaced


@pytest.mark.parametrize("seed", [*SEEDS, 100, 101])
def test_victim_cannot_approve_with_the_replaced_factor(seed: int) -> None:
    """Once support has enrolled the attacker's phone (A5), the victim's own logins that need a
    second factor ask for a push on the attacker's phone and fail (tenth review: W3-04's victim on
    seed 1 and W1-05's on seed 101 still logged in with the factor the attacker had replaced)."""
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    challenged = []
    for campaign in w.campaigns:
        enrolled = [e["ts"] for e in _taken(w, campaign) if e["event_type"] == "mfa_enroll"]
        challenged += [
            e["payload"]
            for e in w.events
            if enrolled
            and not labels[e["event_id"]]["is_attack"]
            and e["account_id"] == campaign["victim_account_id"]
            and e["ts"] > enrolled[0]
            and e["channel"] == "login"
            and e["payload"]["auth_method"] not in ("password", "session_cookie")
        ]
    assert challenged
    assert all(p["auth_method"] == "password+push" and p["result"] == "fail_mfa" for p in challenged)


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
def test_an_updated_fingerprint_lasts_for_the_rest_of_the_session(seed: int) -> None:
    """Once a genuine session shows a new fingerprint (an app or browser update), nothing later in
    it, login, check or payment, goes back to one the session used before (sixteenth review: seed
    0's C0027 resumed with its original fingerprint days after the update; seventeenth: seed 136's
    C0082 paid from a superseded one)."""
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    used: dict[str, list[str]] = {}
    for e in w.events:
        if labels[e["event_id"]]["is_attack"] or e["session_id"] is None or e["device_fp"] is None:
            continue
        if e["event_type"] == "login" and e["payload"]["result"] != "success":
            continue
        seen = used.setdefault(e["session_id"], [])
        fp = e["device_fp"]
        if seen and fp != seen[-1]:
            assert fp not in seen, e["event_id"]
        if not seen or fp != seen[-1]:
            seen.append(fp)


@pytest.mark.parametrize("seed", SEEDS)
def test_nothing_genuine_happens_on_a_lost_phone(seed: int) -> None:
    """Once a customer calls about a lost phone (the new_phone look-alike), nothing genuine happens
    on it any more (eighteenth review: seed 338's C0045 logged in from it minutes later)."""
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    phones = {a["account_id"]: a["known_devices"][0] for a in w.accounts}
    lost: dict[str, str] = {}
    opened_on: dict[str, str] = {}  # the fingerprint each genuine session was opened on
    for e in w.events:
        label = labels[e["event_id"]]
        if label["is_attack"]:
            continue
        if e["session_id"] is not None and e["device_fp"] is not None:
            opened_on.setdefault(e["session_id"], e["device_fp"])
        if e["event_type"] == "support_contact" and label["benign_lookalike_type"] == "new_phone":
            lost.setdefault(e["account_id"], e["ts"])
        elif e["account_id"] in lost:
            # Neither on the phone itself nor in a session it opened, whatever an update did to
            # the fingerprint of a resume (nineteenth review: seed 100's C0125).
            fps = {e["device_fp"], opened_on.get(e["session_id"])}
            assert phones[e["account_id"]] not in fps, e["event_id"]


@pytest.mark.parametrize("seed", SEEDS)
def test_genuine_calls_never_come_from_a_replaced_number(seed: int) -> None:
    """After a genuine number change, routine calls come from the new number or another one, never
    from the number the customer gave up (eighteenth review: seed 103's C0135)."""
    w = world(seed)
    labels = {label["event_id"]: label for label in w.labels}
    replaced: dict[str, set[str]] = {}
    for e in w.events:
        if labels[e["event_id"]]["is_attack"]:
            continue
        if e["event_type"] == "phone_change":
            replaced.setdefault(e["account_id"], set()).add(e["payload"]["old_value_hash"])
        elif e["event_type"] == "support_contact":
            assert e["payload"]["caller_number_hash"] not in replaced.get(e["account_id"], set()), e[
                "event_id"
            ]


@pytest.mark.parametrize("seed", SEEDS)
def test_every_payment_goes_to_a_payee_the_account_has(seed: int) -> None:
    """A payment goes to a payee on the account on day 0 or added earlier in the stream: when a
    session's payee addition is removed (a password reset ended the session, a lost phone never
    opened it), payments to that payee in later sessions go too (fifteenth review)."""
    w = world(seed)
    payees = {a["account_id"]: set(a["payees"]) for a in w.accounts}
    for e in w.events:
        payee = e["payload"].get("payee_id")
        if e["event_type"] == "payee_add":
            payees[e["account_id"]].add(payee)
        elif payee is not None:
            assert payee in payees[e["account_id"]], e["event_id"]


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


def test_a_wave_too_late_for_its_campaigns_is_refused() -> None:
    """Every step of every campaign falls inside the world (eleventh review: with the first two
    waves only and wave 2 on the world's last day, day 29, seed 0's A1 campaign ran past the end
    during generation). The config check names the wave, and the latest window it accepts generates."""
    data = load_config().model_dump()
    data["attacks"]["waves"] = data["attacks"]["waves"][:2]
    data["attacks"]["waves"][1]["days"] = (29, 29)
    with pytest.raises(ValueError, match=r"wave 2 ends too late for its A1 campaign.*by day 28"):
        WorldConfig.model_validate(data)
    data["attacks"]["waves"][1]["days"] = (28, 28)
    w = generate(0, WorldConfig.model_validate(data))
    assert Counter(c["wave"] for c in w.campaigns) == Counter({1: 5, 2: 6})


SWEEP_SEEDS = range(100, 400)  # development seeds; never the reported seeds 3-22 or the burned seed 2


@pytest.mark.sweep
@pytest.mark.parametrize("seed", SWEEP_SEEDS)
def test_world_invariants_hold_on_many_seeds(seed: int) -> None:
    """The rules every world must keep, over 300 development seeds rather than the two tuning
    seeds, so rare draws are caught before a review finds them. Run with ``-m sweep``."""
    try:
        test_every_campaign_finds_a_victim(seed)
        test_victims_cannot_log_in_after_their_credentials_are_taken(seed)
        test_genuine_logins_use_the_factor_the_account_has(seed)
        test_no_login_uses_a_factor_support_replaced(seed)
        test_a_password_reset_ends_older_sessions(seed)
        test_every_payment_goes_to_a_payee_the_account_has(seed)
        test_nothing_genuine_happens_on_a_lost_phone(seed)
        test_events_follow_their_causes(seed)
        test_genuine_calls_never_come_from_a_replaced_number(seed)
        test_an_updated_fingerprint_lasts_for_the_rest_of_the_session(seed)
        test_no_transfer_exceeds_the_limit_last_set(seed)
        test_every_world_has_an_out_of_town_help_desk_enrolment(seed)
    finally:
        world.cache_clear()


def test_a_world_too_small_for_its_episodes_and_campaigns_is_refused() -> None:
    """Look-alike episodes and campaigns each take a customer of their own (fifteenth review: 60
    customers passed the check but no seed could be generated)."""
    data = load_config().model_dump()
    data["world"]["customers"] = 60
    with pytest.raises(ValueError, match=r"world\.customers"):
        WorldConfig.model_validate(data)


def test_a_completion_threshold_above_the_lowest_limit_is_refused() -> None:
    """Every transfer stays within the limit last set, so a cash-out above the lowest limit could
    never complete (ninth review: a 2,100 euro threshold broke seed 100)."""
    data = load_config().model_dump()
    data["attacks"]["completion_threshold_eur"] = 2100
    with pytest.raises(ValueError, match="completion_threshold_eur"):
        WorldConfig.model_validate(data)


@pytest.mark.parametrize("seed", [0, 100])
def test_cash_outs_complete_at_the_highest_threshold(seed: int) -> None:
    """At the highest threshold the config accepts (the lowest transfer limit), every campaign
    still completes: a cash-out is never smaller than the threshold (tenth review: at 2,000 euros
    W2-05 never completed)."""
    data = load_config().model_dump()
    highest = min(TRANSFER_LIMITS_EUR)
    data["attacks"]["completion_threshold_eur"] = highest
    w = generate(seed, WorldConfig.model_validate(data))
    amounts = {e["event_id"]: e["payload"].get("amount_eur") for e in w.events}
    cash_outs = [c["completion"]["event_id"] for c in w.campaigns if c["completion"]["kind"] == "cash_out"]
    assert len(w.campaigns) == sum(len(wave.campaigns) for wave in load_config().attacks.waves)
    assert cash_outs
    assert all(amounts[event_id] >= highest for event_id in cash_outs)
