"""The ``world-v2`` generator, its scenario manifests, the overlap check and the test-world gate.

**No v2 test world is ever built here.** Only calibration worlds (v2/cal/01-08) are generated. The
test-world refusals are checked to happen before any builder exists, and the guard of
tests/reported_guard.py (installed by conftest) raises for every v2 test seed in any case. The test
families' code is exercised once on a v1 development seed (110) in memory, never as a v2 scenario
and never written. Nothing here tunes anything: the only detector run is a rules-only B0 smoke check
on one calibration world that looks at no score or metric. No model, no Meko, no network.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

import pytest

import rta.world.generator as v1
from rta.cli import main
from rta.world import SeedNotAllowedError, WorldData, check_seed, write_world
from rta.world.attacks import CONTACT_ACTIONS, CREDENTIAL_ACTIONS, _completion
from rta.world.config import PLAYBOOKS
from rta.world.v2 import gate
from rta.world.v2.families import FAMILIES, KNOWN_PLAYBOOKS, emit_wave3, plan_wave3
from rta.world.v2.generator import bank_config, generate
from rta.world.v2.infra import namespace, pool_of_identifier
from rta.world.v2.scenarios import (
    V1_RESERVED_SEEDS,
    ManifestError,
    UnknownScenarioError,
    check_manifests,
    held_out_seeds,
    load_scenarios,
    parse_id,
    read_manifest,
    resolve,
)
from tests.reported_guard import NEVER_BUILT, ReportedWorldBuilt

CAL_IDS = [f"v2/cal/{i:02d}" for i in range(1, 9)]
TEST_IDS = [f"v2/test/{i:02d}" for i in range(1, 21)]
CAL_FAMILIES = {"cal-mfa-downgrade", "cal-chat-recovery"}
TEST_FAMILIES = {"test-remote-access", "test-sleeper-enrol", "test-mule-fanout"}


@cache
def world(sid: str) -> WorldData:
    assert sid.startswith("v2/cal/"), "only calibration worlds are ever built in tests"
    return generate(sid)


def manifests() -> dict[str, dict]:
    return {"cal": read_manifest("cal"), "test": read_manifest("test")}


# ----- scenarios, seeds and the overlap check ------------------------------------------------------


def test_scenario_ids_seeds_and_pools() -> None:
    scenarios = load_scenarios()
    assert [s.id for s in scenarios] == CAL_IDS + TEST_IDS
    for s in scenarios:
        index = int(s.id[-2:])
        base, pool = (20_000, 0) if s.split == "cal" else (21_000, 100)
        assert s.seed == -(base + index)
        assert s.pool == pool + index
    assert held_out_seeds() == {s.seed for s in scenarios if s.split == "test"}


def test_v2_seeds_never_collide_with_v1() -> None:
    seeds = [s.seed for s in load_scenarios()]
    assert len(set(seeds)) == len(seeds)
    assert all(seed < 0 for seed in seeds)
    assert not set(seeds) & V1_RESERVED_SEEDS
    assert {0, 1, 2, *range(3, 23), *range(100, 400)} <= V1_RESERVED_SEEDS
    for seed in seeds:  # the v1 generator refuses every one of them
        with pytest.raises(SeedNotAllowedError):
            check_seed(seed)


def test_v1_command_refuses_a_v2_seed(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["world", "generate", "--seeds=-21001", "--out", str(tmp_path)])
    assert exc.value.code == 2
    assert not any(tmp_path.iterdir())


def test_families_are_disjoint_and_novel() -> None:
    m = manifests()
    cal, test = set(m["cal"]["novel_families"]), set(m["test"]["novel_families"])
    assert cal == CAL_FAMILIES
    assert test == TEST_FAMILIES
    assert len(cal) >= 2
    assert len(test) >= 3
    assert not cal & test
    assert not (cal | test) & {*PLAYBOOKS, *KNOWN_PLAYBOOKS, "A1-stuffing"}
    for s in load_scenarios():
        assert set(s.wave3_families) <= (cal if s.split == "cal" else test)
        assert len(s.wave3_families) == 5


def test_the_waves_1_and_2_repertoire_is_known() -> None:
    config = bank_config()
    assert [len(w.campaigns) for w in config.attacks.waves] == [5, 6, 0]
    assert {spec.playbook for w in config.attacks.waves for spec in w.campaigns} <= set(KNOWN_PLAYBOOKS)


def _mutate(edit) -> dict[str, dict]:
    m = copy.deepcopy(manifests())
    edit(m)
    return m


MUTATIONS = {
    "shared world": lambda m: m["test"]["scenarios"].__setitem__(
        0, {**m["test"]["scenarios"][0], "id": "v2/cal/01"}
    ),
    "shared seed": lambda m: m["test"]["scenarios"][0].__setitem__("seed", -20001),
    "v1 seed": lambda m: m["cal"]["scenarios"][0].__setitem__("seed", 1),
    "shared pool": lambda m: m["test"]["scenarios"][0].__setitem__("infrastructure_pool", 1),
    "shared family": lambda m: m["test"]["novel_families"].append("cal-mfa-downgrade"),
    "cal runs a test family": lambda m: m["cal"]["scenarios"][0]["wave3_families"].__setitem__(
        0, "test-mule-fanout"
    ),
    "v1 family": lambda m: m["cal"]["novel_families"].append("A3"),
    "unused family": lambda m: [
        row["wave3_families"].__setitem__(slice(None), ["cal-mfa-downgrade"] * 5)
        for row in m["cal"]["scenarios"]
    ],
    "missing scenario": lambda m: m["test"]["scenarios"].pop(),
    "duplicate scenario": lambda m: m["cal"]["scenarios"].append(m["cal"]["scenarios"][0]),
    "wrong version": lambda m: m["cal"].__setitem__("generator_version", "world-v1.1"),
    "wrong split": lambda m: m["test"].__setitem__("split", "cal"),
    "short wave 3": lambda m: m["cal"]["scenarios"][0]["wave3_families"].pop(),
    "object in novel families": lambda m: m["cal"]["novel_families"].append({"name": "x"}),
    "list in wave 3": lambda m: m["cal"]["scenarios"][0]["wave3_families"].__setitem__(
        0, ["cal-mfa-downgrade"]
    ),
    "bool seed": lambda m: m["cal"]["scenarios"][0].__setitem__("seed", True),
}


def test_the_committed_manifests_pass_the_overlap_check() -> None:
    check_manifests(manifests())


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_the_overlap_check_fails_on_every_overlap(name: str) -> None:
    with pytest.raises(ManifestError):
        check_manifests(_mutate(MUTATIONS[name]))


BAD_IDS = ["v2/cal/\uff10\uff11", "v2/cal/\u0660\u0661",  # full-width and Arabic-Indic digits
           "v2/cal/1", "v2/cal/00", "v2/cal/09", "v2/test/21", " v2/cal/01", "v2/cal/01/..", "100",
           "v2\\cal\\01", "v1/cal/01", "V2/CAL/01"]  # fmt: skip


@pytest.mark.parametrize("text", BAD_IDS)
def test_only_canonical_ids_are_scenarios(text: str) -> None:
    with pytest.raises(UnknownScenarioError):
        parse_id(text)


def test_the_check_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["v2worlds", "check"]) == 0
    assert "pass the overlap check" in capsys.readouterr().out
    assert main(["v2worlds", "list"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 28


def test_the_check_command_fails_on_an_overlap(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    import rta.world.v2.scenarios as scenarios

    bad = _mutate(MUTATIONS["shared pool"])
    monkeypatch.setattr(scenarios, "read_manifest", lambda split: bad[split])
    assert main(["v2worlds", "check"]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_repeated_manifest_keys_are_refused() -> None:
    from rta.world.v2.scenarios import _no_repeated_keys

    with pytest.raises(ManifestError):
        json.loads('{"split": "cal", "split": "test"}', object_pairs_hook=_no_repeated_keys)


def test_pool_namespaces_are_distinct() -> None:
    spaces = [namespace(s.pool) for s in load_scenarios()]
    assert len(set(spaces)) == len(spaces)


# ----- the test-world gate ---------------------------------------------------------------------------


def _no_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args, **kwargs):
        raise AssertionError("a builder was created")

    monkeypatch.setattr(v1, "Builder", refuse)


@pytest.mark.parametrize("sid", TEST_IDS)
def test_every_test_world_is_refused_before_building(sid: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _no_builder(monkeypatch)
    assert not gate.V2_FREEZE_PATH.exists()
    with pytest.raises(gate.ScenarioNotAllowedError, match="no v2 freeze record"):
        generate(sid)


def test_a_freeze_record_file_alone_opens_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _no_builder(monkeypatch)
    record = tmp_path / "v2-freeze.json"
    record.write_text('{"approved": true, "worlds": ["v2/test/01"]}', "utf-8")
    monkeypatch.setattr(gate, "V2_FREEZE_PATH", record)
    with pytest.raises(gate.ScenarioNotAllowedError, match="cannot be verified"):
        generate("v2/test/01")


def test_the_v1_freeze_record_has_no_say(monkeypatch: pytest.MonkeyPatch) -> None:
    import rta.freeze

    _no_builder(monkeypatch)
    monkeypatch.setattr(rta.freeze, "unlocked_seeds", lambda: frozenset(range(3, 23)))
    with pytest.raises(gate.ScenarioNotAllowedError):
        generate("v2/test/20")


def test_the_builder_guard_covers_v2_test_seeds() -> None:
    assert held_out_seeds() <= NEVER_BUILT
    test = resolve("v2/test/01")
    with pytest.raises(ReportedWorldBuilt):
        v1.Builder(bank_config(), test.seed)


def test_the_command_refuses_test_worlds_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _no_builder(monkeypatch)
    out = tmp_path / "v2"
    assert main(["v2worlds", "generate", "--scenarios", "v2/cal/01,v2/test/03", "--out", str(out)]) == 2
    assert "reserved for the paired v2 evaluation" in capsys.readouterr().out
    assert not out.exists()


def test_the_command_refuses_unknown_scenarios(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["v2worlds", "generate", "--scenarios", "-20001", "--out", str(tmp_path)])
    assert exc.value.code == 2


def test_the_command_writes_calibration_worlds(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["v2worlds", "generate", "--scenarios", "v2/cal/01", "--out", str(tmp_path)]) == 0
    directory = tmp_path / "cal-01"
    manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
    assert manifest["scenario"] == "v2/cal/01"
    assert manifest["generator_version"] == "world-v2"
    for name, expected in manifest["sha256"].items():
        assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == expected
    assert b"\r\n" not in (directory / "events.jsonl").read_bytes()


# ----- calibration worlds -----------------------------------------------------------------------------


def test_generation_is_deterministic() -> None:
    assert generate("v2/cal/01").manifest == world("v2/cal/01").manifest
    assert world("v2/cal/01").manifest["sha256"] != world("v2/cal/02").manifest["sha256"]


@pytest.mark.parametrize("sid", CAL_IDS)
def test_calibration_worlds_have_three_waves_and_complete(sid: str) -> None:
    w = world(sid)
    scenario = resolve(sid)
    assert w.manifest["generator_version"] == "world-v2"
    assert w.manifest["seed"] == scenario.seed
    assert Counter(c["wave"] for c in w.campaigns) == Counter({1: 5, 2: 6, 3: 5})
    wave3 = [c for c in w.campaigns if c["wave"] == 3]
    assert [c["playbook"] for c in wave3] == list(scenario.wave3_families)
    assert all(c["playbook"] in KNOWN_PLAYBOOKS for c in w.campaigns if c["wave"] < 3)
    events = {e["event_id"]: e for e in w.events}
    labels = {label["event_id"]: label for label in w.labels}
    assert sum(label["is_completion_event"] for label in w.labels) == len(w.campaigns)
    for c in w.campaigns:
        event = events[c["completion"]["event_id"]]
        assert labels[event["event_id"]]["campaign_id"] == c["campaign_id"]
        if c["completion"]["kind"] == "cash_out":
            assert event["payload"]["payee_id"] in c["indicators"]["payee_ids"]
            assert event["payload"]["amount_eur"] >= 500
        else:
            upto = c["event_ids"][: c["event_ids"].index(event["event_id"]) + 1]
            actions = {events[i]["payload"]["action"] for i in upto if events[i]["channel"] == "device"}
            assert actions & set(CREDENTIAL_ACTIONS)
            assert set(CONTACT_ACTIONS) <= actions


@pytest.mark.parametrize("sid", CAL_IDS)
def test_wave_1_confirmations_are_delayed_and_wave_3_is_fresh(sid: str) -> None:
    w = world(sid)
    confirmed = [c for c in w.campaigns if c["analyst_confirmed"]]
    assert len(confirmed) == 3
    assert {c["wave"] for c in confirmed} == {1}
    for c in confirmed:
        assert c["confirmed_at"] == _shift(c["end_ts"], hours=24)
    wave2 = [c for c in w.campaigns if c["wave"] == 2]
    assert any(any(c["reused_indicators"].values()) for c in wave2), "wave 2 repeats wave 1's infrastructure"
    earlier = {v for c in w.campaigns if c["wave"] < 3 for values in c["indicators"].values() for v in values}
    for c in (c for c in w.campaigns if c["wave"] == 3):
        assert not any(c["reused_indicators"].values())
        assert not {v for values in c["indicators"].values() for v in values} & earlier


def _shift(ts: str, hours: int) -> str:
    when = datetime.fromisoformat(ts.replace("Z", "+00:00")) + timedelta(hours=hours)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("sid", CAL_IDS)
def test_events_follow_their_causes(sid: str) -> None:
    """As tests/test_world.py checks v1: a session is opened by a fresh login before anything else
    uses it, money goes to a payee only once the account has it, and events are in time order."""
    w = world(sid)
    opened: set[str] = set()
    payees = {a["account_id"]: set(a["payees"]) for a in w.accounts}
    assert [e["ts"] for e in w.events] == sorted(e["ts"] for e in w.events)
    assert all(e["ts"] < "2026-12-02T00:00:00Z" for e in w.events)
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


@pytest.mark.parametrize("sid", CAL_IDS)
def test_new_customers_join_during_the_month(sid: str) -> None:
    w = world(sid)
    joined = {row["account_id"]: row for row in w.manifest["new_customers"]}
    assert len(joined) == 6
    accounts = {a["account_id"]: a for a in w.accounts}
    victims = {c["victim_account_id"] for c in w.campaigns}
    for account, row in joined.items():
        assert accounts[account]["known_devices"] == []
        assert accounts[account]["payees"] == []
        assert account not in victims
        own = [e for e in w.events if e["account_id"] == account]
        first_day = (datetime.fromisoformat(own[0]["ts"].replace("Z", "+00:00")) - _start()).days
        assert first_day == row["joined_day"]
        assert own[0]["channel"] == "login"
        assert own[0]["payload"]["result"] == "success"
        seen = {e["device_fp"] for e in own if e["event_type"] == "new_device_seen"}
        assert own[0]["device_fp"] in seen
    # Nothing in the events or accounts says who is new.
    assert all("joined" not in json.dumps(a) for a in w.accounts)


def _start() -> datetime:
    return bank_config().world.start


@pytest.mark.parametrize("sid", CAL_IDS)
def test_genuine_hard_negatives(sid: str) -> None:
    w = world(sid)
    lookalikes = Counter(
        label["benign_lookalike_type"] for label in w.labels if label["benign_lookalike_type"]
    )
    assert set(lookalikes) == set(bank_config().lookalikes)
    assert lookalikes["travel"]
    assert lookalikes["household_device"]
    devices = Counter(fp for a in w.accounts for fp in a["known_devices"])
    assert any(count == 2 for count in devices.values()), "family members share a device"


@pytest.mark.parametrize("sid", CAL_IDS)
def test_every_identifier_is_in_the_scenarios_pool(sid: str) -> None:
    w, pool = world(sid), resolve(sid).pool
    values = set()
    for e in w.events:
        values.update(v for v in (e["device_fp"], e["ip"], e["session_id"]) if v)
        p = e["payload"]
        values.update(v for k in ("payee_id", "caller_number_hash", "old_value_hash", "new_value_hash")
                      if (v := p.get(k)))  # fmt: skip
    for a in w.accounts:
        values.update([a["registered_phone_hash"], a["email_hash"], *a["known_devices"], *a["payees"]])
    assert values
    assert {pool_of_identifier(v) for v in values} == {pool}


def test_calibration_worlds_share_no_infrastructure() -> None:
    def infra(w: WorldData) -> set[str]:
        return {v for e in w.events for v in (e["device_fp"], e["ip"], e["payload"].get("payee_id")) if v}

    pools = [infra(world(sid)) for sid in CAL_IDS[:3]]
    assert not pools[0] & pools[1]
    assert not pools[0] & pools[2]
    assert not pools[1] & pools[2]


@pytest.mark.parametrize("sid", CAL_IDS)
def test_no_ground_truth_in_detector_inputs(sid: str) -> None:
    w = world(sid)
    text = json.dumps(w.accounts) + json.dumps(w.events)
    for word in (*FAMILIES, "campaign", "W3-0", "wave", "nova", "is_attack"):
        assert word not in text


def test_b0_smoke_on_one_calibration_world() -> None:
    """The rules-only arm B0 (no memory, no model) reads a v2 world as it reads a v1 one: one decision
    per event. No score, cutoff or metric is looked at."""
    from rta.detect.agents import make_agents
    from rta.detect.feed import feed_from_campaigns
    from rta.detect.memory import MemoryMode, SharedMemory
    from rta.detect.pipeline import Pipeline

    w = world("v2/cal/01")
    accounts = json.loads(json.dumps(w.accounts))
    events = json.loads(json.dumps(w.events))
    pipeline = Pipeline(accounts, make_agents("rules"), SharedMemory(MemoryMode.OFF, {}),
                        feed_from_campaigns(w.campaigns), run_id="v2-smoke")  # fmt: skip
    result = asyncio.run(pipeline.run(events))
    assert sorted(d["event_id"] for d in result.decisions) == sorted(e["event_id"] for e in events)


def test_the_test_families_complete_within_their_reach() -> None:
    """The test families' code runs once here, in memory, on a v1 development seed (110) with no v2
    scenario, pool or output, so a bug shows up now rather than after the v2 freeze. No v2 test
    world is built: its seeds stay behind the gate and the guard."""
    b = v1.Builder(bank_config(), 110)
    v1.build_customers(b)
    v1.build_benign(b)
    names = tuple(sorted(TEST_FAMILIES)) * 2
    campaigns = plan_wave3(b, "development-110", names, set())
    emit_wave3(b, "development-110", campaigns)
    for c in campaigns:
        ordered = sorted(c.drafts, key=lambda d: (d.t, d.tiebreak))
        assert ordered, c.playbook
        assert _completion(ordered, c.indicators["payee_ids"], 500) is not None, c.playbook
        assert all(
            d.t < c.start // 86_400 * 86_400 + FAMILIES[c.playbook].reach_hours * 3600 for d in ordered
        )
        assert all(d.t < b.end for d in ordered)


def test_written_world_matches_its_manifest(tmp_path: Path) -> None:
    w = world("v2/cal/02")
    paths = write_world(w, tmp_path)
    assert {p.name for p in paths} == {"accounts.jsonl", "events.jsonl", "labels.jsonl", "campaigns.json",
                                       "manifest.json"}  # fmt: skip
    for name, expected in w.manifest["sha256"].items():
        assert hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() == expected


def test_novel_families_stay_out_of_playbooks_prompts_and_rules() -> None:
    root = Path(__file__).resolve().parents[1] / "rta"
    files = [*root.joinpath("playbooks").glob("*.md"), *root.joinpath("detect").glob("*.py"),
             *root.joinpath("eval").glob("*.py")]  # fmt: skip
    for path in files:
        text = path.read_text("utf-8")
        for name in (*CAL_FAMILIES, *TEST_FAMILIES):
            assert name not in text, (path.name, name)


def test_the_command_refuses_non_ascii_digits(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["v2worlds", "generate", "--scenarios", "v2/cal/\uff10\uff11", "--out", str(tmp_path)])
    assert exc.value.code == 2
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("sid", CAL_IDS)
def test_chat_recovery_never_logs_in(sid: str) -> None:
    """The attacker of cal-chat-recovery holds no second factor, so it never logs in."""
    w = world(sid)
    events = {e["event_id"]: e for e in w.events}
    for c in (c for c in w.campaigns if c["playbook"] == "cal-chat-recovery"):
        assert not [i for i in c["event_ids"] if events[i]["channel"] == "login"]
        assert c["attacker_factors"] == []


def test_a_push_victim_of_the_fanout_leaves_no_reusable_factor() -> None:
    """In memory, on v1 objects only (no world is built): a relayed push approval is a one-off."""
    from rta.world.attacks import Campaign
    from rta.world.v2.families import attacker_factors

    def campaign(mfa: str) -> Campaign:
        victim = type("Victim", (), {"mfa": mfa})()
        return Campaign("W3-01", "test-mule-fanout", "nova", 3, False, victim, 0)  # type: ignore[arg-type]

    assert attacker_factors(campaign("sms")) == ["sms_otp"]
    assert attacker_factors(campaign("push")) == []


@pytest.mark.parametrize("sid", CAL_IDS)
def test_new_customers_use_their_factor_until_a_device_is_seen(sid: str) -> None:
    w = world(sid)
    joined = {row["account_id"] for row in w.manifest["new_customers"]}
    mfa = {a["account_id"]: a["mfa_method"] for a in w.accounts}
    seen: dict[str, set[str]] = {account: set() for account in joined}
    for e in w.events:
        if e["account_id"] not in joined:
            continue
        if e["event_type"] == "new_device_seen":
            seen[e["account_id"]].add(e["device_fp"])
        p = e["payload"]
        fresh = e["channel"] == "login" and p["result"] == "success" and p["auth_method"] != "session_cookie"
        if fresh and e["device_fp"] not in seen[e["account_id"]]:
            assert p["auth_method"] != "password" or mfa[e["account_id"]] == "none", e["event_id"]


@pytest.mark.parametrize("sid", CAL_IDS)
def test_mfa_downgrade_returns_the_next_day(sid: str) -> None:
    w = world(sid)
    events = {e["event_id"]: e for e in w.events}
    for c in (c for c in w.campaigns if c["playbook"] == "cal-mfa-downgrade"):
        logins = [events[i]["ts"][:10] for i in c["event_ids"] if events[i]["channel"] == "login"]
        first, second = (datetime.fromisoformat(day) for day in logins)
        assert (second - first).days == 1
