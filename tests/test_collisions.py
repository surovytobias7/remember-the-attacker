"""Genuine customers who meet a remembered attacker identifier (rta.world.collisions, rta.detect.collisions,
docs/shared-identifier-stress.md): the changed worlds, the count, and the page's numbers. Rules agents and
FakeMeko only."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.detect import collisions as study
from rta.detect.agents import Observation, PatternMatch
from rta.detect.features import WEIGHTS, entities, epoch, risk_of_weight
from rta.detect.pipeline import score_case
from rta.world import WorldData, generate
from rta.world.collisions import INDICATOR, KINDS, LOOKALIKE, _first_payments, collide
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
    copied = set(_first_payments(worlds[101]))
    for c in collisions:
        add, pay = (events[i] for i in c.event_ids)
        assert (add["event_type"], add["payload"]["payee_is_new"]) == ("payee_add", True)
        assert pay["event_type"] in ("sepa_transfer", "instant_transfer")
        assert not pay["payload"]["payee_is_new"]
        assert add["payload"]["payee_id"] == pay["payload"]["payee_id"] == c.value
        assert {label[i]["benign_lookalike_type"] for i in c.event_ids} == {LOOKALIKE}
        assert not any(label[i]["is_attack"] for i in c.event_ids)
        own = [e for e in changed.events if e["account_id"] == c.account_id]
        logins = [e for e in own if e["event_type"] == "login" and e["session_id"] == add["session_id"]]
        added, paid = epoch(add["ts"]), epoch(pay["ts"])
        assert any(60 <= added - epoch(e["ts"]) < 15 * 60 for e in logins)
        assert 60 <= paid - added < 20 * 60
        # The sum is a copied one, or the customer's transfer limit when that is lower.
        changes = [e for e in own if e["event_type"] == "limit_change" and e["ts"] <= pay["ts"]]
        limit = changes[-1]["payload"]["amount_eur"] if changes else None
        kind, eur = pay["event_type"], pay["payload"]["amount_eur"]
        if limit is not None and eur == limit:
            assert any(k == kind and e >= limit for k, e in copied)
        else:
            assert (kind, eur) in copied
            assert limit is None or eur < limit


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


# ----- the count and the page ---------------------------------------------------------------------

DOCS = Path(__file__).parents[1] / "docs"
TEXT = (DOCS / "shared-identifier-stress.md").read_text("utf-8")
PAGE = " ".join(TEXT.split())
REPORT = json.loads((DOCS / "results" / "shared-identifier-stress.json").read_text("utf-8"))
ROWS = {row["name"]: row for row in REPORT["settings"]}
SHARE = {
    "none": "0%",
    "1%": "1%",
    "5%": "5%",
    "5% payee": "5%, payees only",
    "5% exit": "5%, exits only",
    "5% device": "5%, devices only",
}
OFF, MEMORY, BLOCKLIST = study.DETECTORS
WORDS = {OFF: "without memory", MEMORY: "with memory", BLOCKLIST: "with a blocklist"}


def of(share: str, detector: str) -> dict[str, Any]:
    return ROWS[share]["detectors"][detector]


@pytest.fixture(scope="module")
def replayed() -> dict[str, study.Replayed]:
    settings = {s.name: s for s in study.SETTINGS}
    return {
        name: asyncio.run(study.replay_world(100, settings[name])) for name in ("none", "5%", "5% device")
    }


def test_the_count_comes_out_again_for_one_world(replayed):
    for name, world in replayed.items():
        (saved,) = [row for row in ROWS[name]["worlds"] if row["seed"] == 100]
        assert study.count([world], [replayed["none"]])["worlds"] == [saved]


def test_the_counts_of_one_world_by_hand(replayed):
    world, plain = replayed["5%"], replayed["none"]
    row = study.count([world], [plain])
    assert row["colliding"]["customers"] == len(world.collisions) == 9
    events = {e["event_id"]: e for e in world.runs[MEMORY].world.events}
    top: dict[str, int] = {}
    blocked = set()
    for d in world.memory.decisions:
        if d["event_id"] in events:  # world 100: no bot tries a colliding customer's password
            top[d["account_id"]] = max(top.get(d["account_id"], 0), d["score"])
            if d["action"] == "block":
                blocked.add(d["account_id"])
    accounts = [c.account_id for c in world.collisions]
    own = row["detectors"][MEMORY]["colliding"]
    assert own["flagged"] == sum(top[a] >= 72 for a in accounts) == 5
    assert own["blocked"] == len(blocked & set(accounts)) == 5
    assert own["stepped_up_only"] == sum(50 <= top[a] < 72 for a in accounts) == 4
    assert row["reasons"]["customers"] == row["reasons"]["evidence"]["indicator"] == 5
    assert row["detectors"][BLOCKLIST]["colliding"]["flagged"] == 9


def test_the_example_is_the_trace_s_own(replayed):
    world = replayed["5%"]
    quoted = " ".join(
        re.search(r"^> (login risk .*?)\n\n", TEXT, re.M | re.S)[1].replace("\n> ", " ").split()
    )
    same = {t["event_id"] for t in world.memory.traces if t["reasoning"] == quoted}
    top = world.runs[MEMORY].customer_max
    (d,) = [d for d in world.memory.decisions if d["event_id"] in same and top[d["account_id"]] == 76]
    assert (d["score"], d["action"]) == (76, "block")
    assert "Score 76, action: block." in PAGE
    (collision,) = [c for c in world.collisions if c.account_id == d["account_id"]]
    assert collision.kind == "device"
    assert d["event_id"] in collision.event_ids
    assert world.runs[OFF].customer_max[d["account_id"]] == 46
    assert "the customer's highest score is 46" in PAGE


def test_a_flag_on_an_attack_event_is_no_false_alarm():
    """In world 103 a colliding customer reaches the cutoff only on a bot's failed login."""
    settings = {s.name: s for s in study.SETTINGS}
    world, plain = (asyncio.run(study.replay_world(103, settings[name])) for name in ("5% exit", "none"))
    attack = {r["event_id"] for r in world.runs[MEMORY].world.labels if r["is_attack"]}
    flagged: dict[str, set[bool]] = {c.account_id: set() for c in world.collisions}
    for d in world.memory.decisions:
        if d["account_id"] in flagged and d["score"] >= 72:
            flagged[d["account_id"]].add(d["event_id"] in attack)
    assert list(flagged.values()).count({True}) == 1
    row = study.count([world], [plain])
    own = row["detectors"][MEMORY]["colliding"]
    assert own["flagged"] == sum(False in on for on in flagged.values())
    assert own["blocked"] + own["held_only"] == own["flagged"]
    assert row["reasons"]["customers"] == own["flagged"] - own["flagged_anyway"]
    assert row["reasons"]["customers"] == sum(row["reasons"]["evidence"].values())


def test_the_exceptions_of_a_device_collision_are_the_page_s():
    password_only = changing = customers = 0
    for seed in range(100, 120):
        world = generate(seed)
        changed, collisions = collide(world, 0.05, ("device",))
        events = {e["event_id"]: e for e in changed.events}
        for c in collisions:
            login = events[c.event_ids[0]]
            session = [
                e for e in changed.events if e["session_id"] == login["session_id"] and e["ts"] >= login["ts"]
            ]
            customers += 1
            password_only += login["payload"]["auth_method"] == "password"
            changing += any(e["device_fp"] != c.value for e in session)
    assert f"no second factor ({password_only} of the {customers} in the count with devices only)" in PAGE
    assert f"a later change of fingerprint stays ({changing} of the {customers})" in PAGE


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 22, 99, 120, True])
def test_only_development_worlds_are_counted(seed):
    with pytest.raises(ValueError, match="a seed from 100 to 119"):
        asyncio.run(study.replay_world(seed, study.SETTINGS[0]))


def test_the_published_count_is_complete_and_starts_from_the_published_numbers():
    assert REPORT["seeds"] == list(range(100, 120))
    assert REPORT["cutoff"] == 72
    assert [row["name"] for row in REPORT["settings"]] == [s.name for s in study.SETTINGS] == list(SHARE)
    for row in REPORT["settings"]:
        assert (row["genuine_customers"], row["wave2_campaigns"], row["wave1_campaigns"]) == (2680, 120, 100)
        for name in study.DETECTORS:
            assert (
                sum(w["genuine_flagged"][name] for w in row["worlds"])
                == row["detectors"][name]["genuine_flagged"]
            )
            others = row["detectors"][name]["others"]
            assert others["flagged"] == others["flagged_without_collisions"]
            assert row["detectors"][name]["wave1_caught"] == {OFF: 49, MEMORY: 53, BLOCKLIST: 51}[name]
    stress = " ".join((DOCS / "stress-worlds.md").read_text("utf-8").split())
    none = [of("none", name) for name in (OFF, MEMORY)]
    assert [r["wave2_caught"] for r in none] == [80, 110]
    assert "**80 → 110 of 120** (+25.0 points)" in stress
    assert [r["genuine_flagged"] for r in none] == [93, 102]
    assert "3.5% / 3.8% (93 and 102 of 2,680)" in stress
    assert "(22 by an exact indicator, 7 by behaviour, 1 by corroboration)" in stress  # 22 of 30


def tables() -> list[str]:
    lines = []
    for name, share in SHARE.items():
        row = ROWS[name]
        found = [row["detectors"][d] for d in study.DETECTORS]
        caught = " / ".join(str(f["wave2_caught"]) for f in found)
        flagged = " / ".join(f"{n} ({n / 2680:.1%})" for n in (f["genuine_flagged"] for f in found))
        colliding = row["colliding"]["customers"]
        lines.append(f"| {share} | {colliding} | {caught} | {flagged} |")
        if colliding:
            own = [f["colliding"] for f in found]
            cells = [*(o["flagged"] for o in own), *(o["stepped_up_only"] for o in own[:2])]
            lines.append(f"| {share} | {colliding} | " + " | ".join(map(str, cells)) + " |")
        for detector in study.DETECTORS if name in ("none", "1%", "5%") else (MEMORY,):
            cells = [
                f"{s['wave2_caught']} (cutoff {s['cutoff']})" if s["possible"] else "not possible"
                for s in of(name, detector)["stricter"].values()
            ]
            lines.append(f"| {share} | {WORDS[detector]} | " + " | ".join(cells) + " |")
    return lines


def test_the_tables_of_the_page_are_the_count_s():
    rows = [line for line in TEXT.splitlines() if re.match(r"\| \d%", line)]
    assert sorted(rows) == sorted(tables())


def test_the_statements_of_the_page_are_the_count_s():
    five = ROWS["5%"]
    memory, off = of("5%", MEMORY), of("5%", OFF)
    own, plain, n = memory["colliding"], off["colliding"], five["colliding"]["customers"]
    alone = {k: of(f"5% {k}", MEMORY)["colliding"] for k in KINDS}
    share = {k: alone[k]["flagged"] / ROWS[f"5% {k}"]["colliding"]["customers"] for k in KINDS}
    reasons, device = five["reasons"], ROWS["5% device"]["reasons"]
    payee_tops = {int(k): v for k, v in alone["payee"]["highest_scores"].items()}
    fitted, before = memory["stricter"]["5%"], of("none", MEMORY)["stricter"]["5%"]
    strict = {d: [s["wave2_caught"] for s in of("5%", d)["stricter"].values()] for d in (OFF, MEMORY)}
    more = {name: row["margin"]["extra_customers"] for name, row in ROWS.items()}
    few, exits = (ROWS[name]["colliding"]["customers"] for name in ("1%", "5% exit"))
    from_71 = sum(v for k, v in payee_tops.items() if k >= 71)
    statements = [
        f"memory flags {memory['genuine_flagged']} of 2,680 genuine customers instead of"
        f" {of('none', MEMORY)['genuine_flagged']}.",
        f"go from {of('none', OFF)['genuine_flagged']} to {off['genuine_flagged']}.",
        f"At 1% it is {of('1%', MEMORY)['genuine_flagged']} against {of('1%', OFF)['genuine_flagged']}.",
        f"flags {own['flagged']} of the {n} colliding customers",
        f"asks the other {own['stepped_up_only']} for more proof",
        f"{share['exit']:.0%} of those who come through a remembered exit",
        f"{share['payee']:.0%} of those who pay a remembered mule account",
        f"{memory['wave2_caught']} of 120, against {off['wave2_caught']} without memory.",
        f"it catches {strict[MEMORY][0]}, against {strict[OFF][0]} without memory.",
        f"({more['1%']} customers more, {more['1%'] / 26.8:.1f} points)",
        f"({more['5%']} more, {more['5%'] / 26.8:.1f} points)",
        f"Without memory {n - plain['flagged'] - plain['stepped_up_only']} of the {n} at 5% get neither.",
        f"Of the {own['flagged']}, memory blocks {own['blocked']} and holds {own['held_only']}.",
        f"{own['flagged_anyway']} of the {own['flagged']} are flagged in the world without collisions too."
        f" The other {reasons['customers']} are",
        f"exact match for all {reasons['evidence']['indicator']}, and",
        f"For {device['signals']['device_reuse + new_device']} of the {device['customers']} customers",
        f"{payee_tops[71]} of the {sum(payee_tops.values())} customers stop at a score of exactly 71.",
        f"would flag {from_71} of them, not {alone['payee']['flagged']}.",
        f"needs a cutoff of {fitted['cutoff']} instead of {before['cutoff']} to flag at most 5%",
        f"still catches {fitted['wave2_caught']} instead of {before['wave2_caught']}.",
        f"{strict[MEMORY][0]} against {strict[OFF][0]} with at most 1% flagged",
        f"{strict[MEMORY][1]} against {strict[OFF][1]} with at most 2%",
        f"{strict[MEMORY][2]} against {strict[OFF][2]} with at most 5%.",
        f"{few} customers are {few / 2680:.1%}",
        f"{n} are {n / 2680:.1%}, and the {exits} with exits, from 13 worlds only, are {exits / 2680:.1%}.",
    ]
    for text, name, detector in (
        ("memory then catches {}, {} and {}.", "5% device", MEMORY),
        ("catch without any collision: {}, {} and {}.", "none", OFF),
    ):
        statements.append(text.format(*(s["wave2_caught"] for s in of(name, detector)["stricter"].values())))
    for statement in statements:
        assert statement in PAGE, statement
    assert share["device"] == 1  # "every customer on a remembered device"
    assert n == own["flagged"] + own["stepped_up_only"]  # "nobody passes unnoticed"
    assert reasons["customers"] == own["flagged"] - own["flagged_anyway"]
    assert [row["reasons"]["reaches_the_cutoff_without_memory_points"] for row in ROWS.values()] == [0] * 6
    assert [row["margin"]["kept"] for row in ROWS.values()] == [True, True, False, False, False, False]
    assert not any(of("5%", BLOCKLIST)["stricter"][b]["possible"] for b in ("1%", "2%"))


def test_what_the_page_says_about_the_worlds():
    worlds = [generate(seed) for seed in range(100, 120)]
    servers = [any(c["indicators"]["ips"] for c in w.campaigns if c["analyst_confirmed"]) for w in worlds]
    assert sum(servers) == 13
    assert "Of the 20 worlds, 13 remember a server. The other seven" in PAGE
    payments = [eur for w in worlds for _, eur in _first_payments(w)]
    large = sum(eur >= 500 for eur in payments) / len(payments)
    assert f"{large:.0%} of the genuine first payments to someone new are 500 euros or more" in PAGE


def test_the_scores_worked_out_by_hand_are_the_detectors():
    def score(*channels: tuple[str, ...]) -> int:
        observations = [
            Observation(channel="login", risk=risk_of_weight(sum(WEIGHTS[n] for n in names)))
            for names in channels
        ]
        return score_case(observations, [PatternMatch("pattern-1", "indicator", ("ev-1",))])[0]

    assert score() == 56
    assert score(("new_payee", "payee_reuse", "large_transfer_new_payee")) == 71
    device = ("new_device", "device_reuse")
    assert (score(device), score(device, ("device_reuse",))) == (71, 76)
    assert (score(("hosting_ip",)), score(("hosting_ip", "foreign_geo"))) == (65, 68)


def test_the_command_writes_the_report(monkeypatch, tmp_path, capsys):
    async def saved() -> dict[str, Any]:
        return REPORT

    monkeypatch.setattr(study, "study", saved)
    assert main(["collisions", "--out", str(tmp_path)]) == 0
    assert json.loads((tmp_path / "collisions.json").read_text("utf-8")) == REPORT
    out = capsys.readouterr().out
    assert "exploratory, not a result of the study" in out
    assert re.search(
        r"^5% +with memory +110 +53 +170 +122 +74 +73 +48 +6  97 \(85\) / 100 \(83\) / 108 \(77\)$", out, re.M
    )


def test_other_pages_link_to_this_one():
    for name in ("stress-worlds.md", "world.md", "results.md"):
        assert "](shared-identifier-stress.md)" in (DOCS / name).read_text("utf-8")
