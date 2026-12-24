"""Genuine customers who meet a remembered attacker identifier (rta.world.collisions, rta.detect.collisions,
docs/shared-identifier-stress.md): the changed worlds, the count, and the page's numbers. Rules agents and
FakeMeko only."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from rta.detect.features import entities
from rta.world import WorldData, generate
from rta.world.collisions import INDICATOR, KINDS, LOOKALIKE, collide
from rta.world.generator import _sha, dumps_json, dumps_jsonl
from rta.world.oracle import oracle_hits

SEEDS = (101, 109, 116)  # the last one remembers no server
ENVELOPE = ("ip", "asn", "asn_type", "geo_country", "geo_city")
DEVICE = ("device_fp", "ua_family", "os")


@pytest.fixture(scope="module")
def worlds() -> dict[int, WorldData]:
    return {seed: generate(seed) for seed in SEEDS}


def files(world: WorldData) -> list[bytes]:
    rows = (world.accounts, world.events, world.labels)
    return [*map(dumps_jsonl, rows), dumps_json(world.campaigns), dumps_json(world.manifest)]


def by_account(world: WorldData, account_id: str) -> list[dict[str, Any]]:
    return [
        {k: v for k, v in e.items() if k != "event_id"} for e in world.events if e["account_id"] == account_id
    ]


# ----- the worlds ---------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 100, 119])
def test_at_share_0_the_world_is_the_main_world_byte_for_byte(seed):
    world = generate(seed)
    before = files(world)
    changed, collisions = collide(world, 0.0)
    assert collisions == []
    assert files(changed) == before == files(generate(seed))


def test_a_world_with_collisions_leaves_the_given_world_alone(worlds):
    world = worlds[101]
    before = files(world)
    collide(world, 0.5)
    assert files(world) == before


@pytest.mark.parametrize("kinds", [KINDS, *((kind,) for kind in KINDS)])
def test_only_the_colliding_customers_events_change(worlds, kinds):
    for world in worlds.values():
        changed, collisions = collide(world, 0.3, kinds)
        accounts = {c.account_id for c in collisions}
        assert len(accounts) == len(collisions)  # once each
        assert not accounts & {c["victim_account_id"] for c in world.campaigns}
        assert {c.kind for c in collisions} <= set(kinds)
        assert changed.accounts == world.accounts
        for account in world.accounts:
            same = by_account(changed, account["account_id"]) == by_account(world, account["account_id"])
            assert same == (account["account_id"] not in accounts)
        # The campaigns are the same events under their new ids.
        old, new = ({e["event_id"]: e for e in w.events} for w in (world, changed))
        for before, after in zip(world.campaigns, changed.campaigns, strict=True):
            ids = ("event_ids", "completion")
            assert {k: v for k, v in before.items() if k not in ids} == {
                k: v for k, v in after.items() if k not in ids
            }
            pairs = [
                *zip(before["event_ids"], after["event_ids"], strict=True),
                (before["completion"]["event_id"], after["completion"]["event_id"]),
            ]
            assert all({**old[a], "event_id": b} == new[b] for a, b in pairs)
        # The file format: ids in time order, labels beside their events, and a manifest that fits.
        ids = [e["event_id"] for e in changed.events]
        assert (
            ids == [f"ev-{i:05d}" for i in range(1, len(ids) + 1)] == [r["event_id"] for r in changed.labels]
        )
        assert [e["ts"] for e in changed.events] == sorted(e["ts"] for e in changed.events)
        assert changed.manifest["events"] == len(ids) == sum(changed.manifest["events_by_channel"].values())
        assert changed.manifest["sha256"]["events.jsonl"] == _sha(dumps_jsonl(changed.events))
        assert changed.manifest["attack_events"] == sum(r["is_attack"] for r in changed.labels)


def test_a_collision_uses_a_confirmed_identifier_after_its_confirmation(worlds):
    for world in worlds.values():
        changed, collisions = collide(world, 1.0)
        assert not [i for i, hit in enumerate(oracle_hits(world)) if hit and not world.labels[i]["is_attack"]]
        day0 = {a["account_id"]: frozenset(a["known_devices"]) for a in changed.accounts}
        events = {e["event_id"]: e for e in changed.events}
        found = set()
        for c in collisions:
            since = min(
                k["confirmed_at"]
                for k in changed.campaigns
                if k["analyst_confirmed"] and c.value in k["indicators"][INDICATOR[c.kind]]
            )
            assert c.event_ids
            for i in c.event_ids:
                assert events[i]["ts"] > since
                assert events[i]["account_id"] == c.account_id
                assert c.value in entities(events[i], day0[c.account_id]).values()  # the detector sees it
            found |= set(c.event_ids)
        # The blocklist hits these events and no other genuine one.
        pairs = zip(changed.labels, oracle_hits(changed), strict=True)
        assert {label["event_id"] for label, hit in pairs if hit and not label["is_attack"]} == found


def test_a_customer_collides_in_the_same_way_at_every_share_and_with_every_kind(worlds):
    def ways(world: WorldData, share: float, kinds: tuple[str, ...] = KINDS) -> dict[str, Any]:
        changed, collisions = collide(world, share, kinds)
        return {c.account_id: (c.kind, c.value, by_account(changed, c.account_id)) for c in collisions}

    for world in worlds.values():
        few, many, all_of_them = (ways(world, share) for share in (0.01, 0.05, 1.0))
        assert few.items() <= many.items() <= all_of_them.items()
        for kind in KINDS:
            alone = ways(world, 1.0, (kind,))
            assert {a: w for a, w in all_of_them.items() if w[0] == kind}.items() <= alone.items()
    assert not ways(worlds[116], 1.0, ("exit",))  # it remembers no server
    assert {kind for kind, _, _ in ways(worlds[116], 1.0).values()} == {"payee", "device"}


def test_a_payee_collision_adds_a_payee_and_one_payment(worlds):
    changed, collisions = collide(worlds[101], 1.0, ("payee",))
    events = {e["event_id"]: e for e in changed.events}
    label = {r["event_id"]: r for r in changed.labels}
    assert len(changed.events) == len(worlds[101].events) + 2 * len(collisions)
    limits: dict[str, float] = {}
    for c in collisions:
        add, pay = (events[i] for i in c.event_ids)
        assert (add["event_type"], add["payload"]["payee_is_new"]) == ("payee_add", True)
        assert pay["event_type"] in ("sepa_transfer", "instant_transfer")
        assert not pay["payload"]["payee_is_new"]
        assert add["payload"]["payee_id"] == pay["payload"]["payee_id"] == c.value
        assert {label[i]["benign_lookalike_type"] for i in c.event_ids} == {LOOKALIKE}
        assert not any(label[i]["is_attack"] for i in c.event_ids)
        login = next(
            e for e in changed.events if e["event_type"] == "login" and e["session_id"] == add["session_id"]
        )
        assert login["account_id"] == c.account_id
        limits = {
            e["account_id"]: e["payload"]["amount_eur"]
            for e in changed.events
            if e["event_type"] == "limit_change" and e["ts"] <= pay["ts"]
        }
        assert 0 < pay["payload"]["amount_eur"] <= limits.get(c.account_id, 5000)


def test_an_exit_collision_moves_a_visit_to_the_attackers_address(worlds):
    world = worlds[101]
    changed, collisions = collide(world, 1.0, ("exit",))
    assert len(changed.events) == len(world.events)
    attack = {e["ip"]: e for e, r in zip(world.events, world.labels, strict=True) if r["is_attack"]}
    for c in collisions:
        rows = zip(by_account(world, c.account_id), by_account(changed, c.account_id), strict=True)
        moved = [(a, b) for a, b in rows if a != b]
        assert len(moved) == len(c.event_ids)
        assert [b["event_type"] for _, b in moved].count("login") == 1
        for before, after in moved:
            assert {k: after[k] for k in ENVELOPE} == {k: attack[c.value][k] for k in ENVELOPE}
            assert after["asn_type"] == "hosting"
            assert {k: v for k, v in before.items() if k not in ENVELOPE} == {
                k: v for k, v in after.items() if k not in ENVELOPE
            }


def test_a_device_collision_runs_a_session_on_the_attackers_device(worlds):
    world = worlds[101]
    changed, collisions = collide(world, 1.0, ("device",))
    assert len(changed.events) == len(world.events) + len(collisions)  # the bank records the new device
    attack = {e["device_fp"]: e for e, r in zip(world.events, world.labels, strict=True) if r["is_attack"]}
    accounts = {a["account_id"]: a for a in world.accounts}
    events = {e["event_id"]: e for e in changed.events}
    for c in collisions:
        rows = [events[i] for i in c.event_ids]
        login = rows[0]
        assert login["event_type"] == "login"
        assert Counter(e["event_type"] for e in rows)["new_device_seen"] == 1
        for event in rows:
            assert {k: event[k] for k in DEVICE} == {k: attack[c.value][k] for k in DEVICE}
        # No password alone on a new device where the customer has a second factor.
        password_only = login["payload"]["auth_method"] == "password"
        if accounts[c.account_id]["mfa_method"] != "none":
            assert not password_only
        assert login["payload"]["mfa_prompts_count"] >= (login["payload"]["auth_method"] == "password+push")
        # No event of the session is left on the old device by the change.
        before = [e for e in by_account(world, c.account_id) if e["session_id"] == login["session_id"]]
        old = next(e for e in before if e["ts"] == login["ts"])["device_fp"]
        assert old in accounts[c.account_id]["known_devices"]
        after = [e for e in by_account(changed, c.account_id) if e["session_id"] == login["session_id"]]
        assert old not in {e["device_fp"] for e in after}


@pytest.mark.parametrize("seed", [100, 119])
def test_other_worlds_and_other_settings_are_refused(seed):
    world = generate(seed)
    for bad in (-0.1, 1.5):
        with pytest.raises(ValueError, match="between 0 and 1"):
            collide(world, bad)
    for kinds in ((), ("caller",), ("payee", "payee")):
        with pytest.raises(ValueError, match="the kinds are some of"):
            collide(world, 0.05, kinds)
    world.seed = 120
    with pytest.raises(ValueError, match="stress variants are generated on those only"):
        collide(world, 0.05)
