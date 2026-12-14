"""Stress variants of the world (rta.world.stress) and their arms pilot (rta.detect.stress).

Wave 3 is withheld before the tuning freeze, so the checks on attack calls and campaigns read the
shown waves 1-2 only (``shown_world``), never a wave-3 campaign's events."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import Counter
from functools import cache

import pytest

from rta.cli import main
from rta.detect.stress import run_variant, shown_world, sweep_variants
from rta.world import SeedNotAllowedError, WorldData, generate
from rta.world.generator import dumps_json, dumps_jsonl
from rta.world.stress import MAIN, STRESS_V1, StressVariant, generate_stress, hide_callers, variant_config

# A few development seeds keep the tests quick; the pooled check uses all twenty.
SEEDS = (0, 100, 101)
DEVELOPMENT_SEEDS = tuple(range(100, 120))


def _variant(**changes: float) -> StressVariant:
    return StressVariant(**{**MAIN.model_dump(), "name": "test", **changes})


@cache
def stress(seed: int, variant: StressVariant = STRESS_V1) -> WorldData:
    return generate_stress(seed, variant)


def _files(w: WorldData) -> dict[str, bytes]:
    return {
        "accounts": dumps_jsonl(w.accounts),
        "events": dumps_jsonl(w.events),
        "labels": dumps_jsonl(w.labels),
        "campaigns": dumps_json(w.campaigns),
    }


def _calls(w: WorldData) -> list[tuple[dict, dict]]:
    """The phone calls of the shown waves: wave-3 attack events and wave-3 victims are left out."""
    shown = shown_world(w)
    return [
        (e, label)
        for e, label in zip(shown.events, shown.labels, strict=True)
        if e["event_type"] == "support_contact" and e["payload"]["medium"] == "phone"
    ]


@pytest.mark.parametrize("seed", SEEDS)
def test_a_stress_world_is_deterministic(seed: int) -> None:
    first, second = generate_stress(seed), generate_stress(seed)
    assert _files(first) == _files(second)
    assert first.manifest == second.manifest
    assert first.manifest["variant"] == STRESS_V1.record() == STRESS_V1.model_dump(exclude={"ring_link_prob"})


@pytest.mark.parametrize("seed", SEEDS)
def test_the_main_settings_give_the_main_world(seed: int) -> None:
    main_world = generate(seed)
    assert _files(generate_stress(seed, MAIN)) == _files(main_world)
    # Hiding no caller changes nothing, the recomputed caller indicators included.
    unchanged = hide_callers(main_world, _variant(attack_withheld_share=0.0))
    assert _files(unchanged) == _files(main_world)
    assert unchanged.manifest == main_world.manifest


def test_the_main_world_is_left_as_it_was() -> None:
    before = _files(generate(100))
    stress(100)
    assert "variant" not in generate(100).manifest
    assert _files(generate(100)) == before
    assert generate(100).config.attacks.reuse_prob == 0.5
    assert variant_config(STRESS_V1).attacks.reuse_prob == STRESS_V1.reuse_prob


def test_the_manifest_hashes_follow_the_hidden_callers() -> None:
    w = stress(100)
    for name, data in (("events.jsonl", dumps_jsonl(w.events)), ("campaigns.json", dumps_json(w.campaigns))):
        assert w.manifest["sha256"][name] == hashlib.sha256(data).hexdigest()
    assert _files(w)["events"] != _files(generate_stress(100, _variant(reuse_prob=0.25)))["events"]


@pytest.mark.parametrize("seed", SEEDS)
def test_withheld_attack_calls_carry_no_number(seed: int) -> None:
    w = stress(seed, _variant(attack_withheld_share=1.0))
    attack = [e for e, label in _calls(w) if label["is_attack"]]
    assert attack
    assert all(e["payload"]["caller_number_hash"] is None for e in attack)
    for campaign in shown_world(w).campaigns:
        assert campaign["indicators"]["caller_numbers"] == []
        assert campaign["reused_indicators"]["caller_numbers"] == []
    # Genuine calls keep their numbers when only attack calls are withheld.
    assert all(
        e["payload"]["caller_number_hash"] is not None for e, label in _calls(w) if not label["is_attack"]
    )


@pytest.mark.parametrize("seed", SEEDS)
def test_spoofed_attack_calls_show_the_victims_registered_number(seed: int) -> None:
    w = shown_world(stress(seed, _variant(attack_victim_number_share=1.0)))
    registered = {a["account_id"]: a["registered_phone_hash"] for a in w.accounts}
    shown = 0
    for e, label in zip(w.events, w.labels, strict=True):
        if e["event_type"] == "phone_change":
            registered[e["account_id"]] = e["payload"]["new_value_hash"]
        elif (
            e["event_type"] == "support_contact" and e["payload"]["medium"] == "phone" and label["is_attack"]
        ):
            assert e["payload"]["caller_number_hash"] == registered[e["account_id"]]
            shown += 1
    assert shown


@pytest.mark.parametrize("seed", SEEDS)
def test_campaign_caller_numbers_are_the_numbers_the_bank_heard(seed: int) -> None:
    w = shown_world(stress(seed))
    events = {e["event_id"]: e for e in w.events}
    earlier: set[str] = set()
    for wave in (1, 2):
        in_wave = [c for c in w.campaigns if c["wave"] == wave]
        for c in in_wave:
            heard = {
                events[i]["payload"]["caller_number_hash"]
                for i in c["event_ids"]
                if events[i]["event_type"] == "support_contact"
            } - {None}
            assert set(c["indicators"]["caller_numbers"]) == heard
            assert set(c["reused_indicators"]["caller_numbers"]) == heard & earlier
        earlier |= {n for c in in_wave for n in c["indicators"]["caller_numbers"]}


def test_hidden_callers_follow_their_shares_and_genuine_calls_are_withheld_too() -> None:
    attack, genuine = Counter(), Counter()
    for seed in DEVELOPMENT_SEEDS:
        w, plain = stress(seed), generate_stress(seed, _variant(reuse_prob=STRESS_V1.reuse_prob))
        for (e, label), (p, _) in zip(_calls(w), _calls(plain), strict=True):
            number, original = e["payload"]["caller_number_hash"], p["payload"]["caller_number_hash"]
            kind = "withheld" if number is None else "changed" if number != original else "kept"
            (attack if label["is_attack"] else genuine)[kind] += 1
    attack_calls, genuine_calls = attack.total(), genuine.total()
    assert abs(attack["withheld"] / attack_calls - STRESS_V1.attack_withheld_share) < 0.1
    assert 0 < attack["changed"] / attack_calls < 0.2
    assert genuine["changed"] == 0
    assert 0 < genuine["withheld"] / genuine_calls < 0.05


def test_every_withheld_attack_call_shape_has_genuine_counterparts() -> None:
    """A withheld number is not attack-only: every (intent, security questions) shape of a withheld
    attack call also occurs in a withheld genuine call, pooled over the development seeds."""
    attack, genuine = set(), set()
    for seed in DEVELOPMENT_SEEDS:
        for e, label in _calls(stress(seed)):
            if e["payload"]["caller_number_hash"] is None:
                shape = (e["payload"]["intent"], e["payload"]["kba_passed"])
                (attack if label["is_attack"] else genuine).add(shape)
    assert attack
    assert attack <= genuine, sorted(attack - genuine)


@pytest.mark.parametrize("seed", SEEDS)
def test_the_reuse_rate_is_applied(seed: int) -> None:
    never = stress(seed, _variant(reuse_prob=0.0))
    always = stress(seed, _variant(reuse_prob=1.0))
    exact = ("payee_ids", "device_fps", "ips", "caller_numbers")
    for c in never.campaigns:
        if c["wave"] == 2 and not c["ring_id"]:
            assert not any(c["reused_indicators"][kind] for kind in exact)
        if c["wave"] == 2 and c["ring_id"]:
            # The ring's structural link does not depend on the reuse rate.
            assert c["reused_indicators"]["payee_ids"] or c["reused_indicators"]["device_fps"]
    for c in always.campaigns:
        if c["wave"] == 2 and not c["ring_id"]:
            assert c["reused_indicators"]["payee_ids"]
            assert c["reused_indicators"]["device_fps"]


@pytest.mark.parametrize("seed", [2, 3, 22])
def test_reported_seeds_are_refused(seed: int) -> None:
    with pytest.raises(SeedNotAllowedError):
        generate_stress(seed)


@pytest.mark.parametrize("seed", [23, 50, 99, 120, 160])
def test_only_tuning_and_development_seeds_are_generated(seed: int) -> None:
    with pytest.raises(ValueError, match="neither a tuning seed"):
        generate_stress(seed)


@pytest.mark.parametrize("seed", [True, False, 1.0, 100.0, "100"])
def test_seeds_that_only_compare_equal_are_refused(seed: object) -> None:
    # True == 1 and 100.0 == 100, but the generator seeds its streams from the seed's text.
    with pytest.raises(ValueError, match="not a plain integer"):
        generate_stress(seed)  # type: ignore[arg-type]


def test_the_pilot_runs_development_seeds_only() -> None:
    with pytest.raises(ValueError, match="development seeds"):
        asyncio.run(run_variant(STRESS_V1, seeds=(0,)))


@pytest.mark.parametrize("seed", [100.0, True])
def test_the_pilot_refuses_seeds_that_only_compare_equal(seed: object) -> None:
    with pytest.raises(ValueError, match="development seeds"):
        asyncio.run(run_variant(STRESS_V1, seeds=(seed,)))  # type: ignore[arg-type]


def test_invalid_shares_are_refused() -> None:
    with pytest.raises(ValueError, match="must not add up to more than 1"):
        _variant(attack_withheld_share=0.7, attack_victim_number_share=0.4)
    with pytest.raises(ValueError, match="less than or equal to 1"):
        _variant(reuse_prob=1.5)


def test_the_sweep_holds_the_main_world_and_stress_v1() -> None:
    variants = sweep_variants()
    assert len(variants) == len({v.name for v in variants}) == 12
    assert MAIN in variants
    assert STRESS_V1 in variants


def test_shown_world_drops_wave_3_and_keeps_the_cohort() -> None:
    w = stress(100)
    shown = shown_world(w)
    wave3_victims = {c["victim_account_id"] for c in w.campaigns if c["wave"] == 3}
    assert {c["wave"] for c in shown.campaigns} == {1, 2}
    assert all(label["wave"] != 3 for label in shown.labels)
    assert not wave3_victims & {e["account_id"] for e in shown.events}
    victims = {c["victim_account_id"] for c in w.campaigns}
    shown_victims = {c["victim_account_id"] for c in shown.campaigns}
    assert len([a for a in shown.accounts if a["account_id"] not in shown_victims]) == len(
        [a for a in w.accounts if a["account_id"] not in victims]
    )


def test_shown_world_drops_the_attack_events_of_other_waves() -> None:
    shown = shown_world(stress(100), frozenset({2}))
    assert {c["wave"] for c in shown.campaigns} == {2}
    assert all(label["wave"] == 2 for label in shown.labels if label["is_attack"])
    assert any(label["is_attack"] for label in shown.labels)


def test_the_stress_pilot_reports_no_wave_3(
    capsys: pytest.CaptureFixture[str], monkeypatch, tmp_path
) -> None:
    import rta.detect.stress as stress_module

    async def one_world(variants):
        return {"variants": [await run_variant(v, seeds=(100,)) for v in variants]}

    monkeypatch.setattr(stress_module, "run_stress", one_world)
    assert main(["stress", "--out", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "stress.json").read_text("utf-8"))
    (variant,) = report["variants"]
    assert variant["variant"]["name"] == STRESS_V1.name
    assert variant["campaigns"] == 6
    assert variant["wave1"]["campaigns"] == 5
    assert variant["cutoffs"]["off"] >= 1
    assert variant["cutoffs"]["patterns"] >= 1
    groups = variant["wave2_by_group"]
    assert sum(g["campaigns"] for g in groups.values()) == variant["campaigns"]
    assert sum(g["patterns"] for g in groups.values()) == variant["caught"]["patterns"]
    assert groups["ring"]["campaigns"] == 3
    extra = variant["wave2_extra_by_evidence"]
    assert set(extra) == set(groups)
    assert sum(sum(row.values()) for row in extra.values()) == variant["cells"]["only_treatment"]
    text = json.dumps(report)
    assert "W3-" not in text
    assert '"3"' not in text
    assert "stress-v1" in capsys.readouterr().out


def test_the_stress_pilot_runs_the_detectors_development_seeds() -> None:
    import rta.detect.stress as stress_module
    from rta.detect.run import DEVELOPMENT_SEEDS as DETECTOR_SEEDS

    assert stress_module.DEVELOPMENT_SEEDS == DETECTOR_SEEDS == DEVELOPMENT_SEEDS


def test_the_stress_feed_is_the_one_rta_run_reads(tmp_path) -> None:
    from rta.detect.feed import feed_from_campaigns, read_feed

    w = stress(100)
    path = tmp_path / "campaigns.json"
    path.write_bytes(dumps_json(w.campaigns))
    feed = feed_from_campaigns(w.campaigns)
    assert feed
    assert feed == read_feed(path)
