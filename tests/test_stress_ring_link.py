"""The ring-link setting of the stress variants (docs/stress-worlds.md, "Breaking the ring's link").

Wave 3 is withheld before the tuning freeze: every check on events and campaigns reads the shown
waves 1-2 (``shown_world``), and nothing here prints a wave-3 fact."""

from __future__ import annotations

import hashlib
import json
from functools import cache

import pytest

from rta.cli import main
from rta.detect.stress import (
    RING_LINK_PROBS,
    ring_link_variants,
    ring_linked,
    ring_pairs,
    run_variant,
    shown_world,
    sweep_variants,
)
from rta.world import WorldData, generate
from rta.world.generator import dumps_json, dumps_jsonl
from rta.world.stress import MAIN, STRESS_V1, StressVariant, generate_stress

SEEDS = (0, 100, 101)
SOME_DEVELOPMENT_SEEDS = tuple(range(100, 110))


def _with(base: StressVariant, prob: float) -> StressVariant:
    return StressVariant(**{**base.model_dump(), "name": f"test-{prob:g}", "ring_link_prob": prob})


@cache
def world(seed: int, base: StressVariant = MAIN, prob: float = 1.0) -> WorldData:
    return generate_stress(seed, _with(base, prob))


def _files(w: WorldData) -> dict[str, bytes]:
    return {
        "accounts": dumps_jsonl(w.accounts),
        "events": dumps_jsonl(w.events),
        "labels": dumps_jsonl(w.labels),
        "campaigns": dumps_json(w.campaigns),
    }


def _digest(w: WorldData) -> dict[str, str]:
    """The files' hashes: a whole world holds wave 3, so a failing comparison shows only hashes."""
    return {name: hashlib.sha256(data).hexdigest() for name, data in _files(w).items()}


def _ring_wave2(w: WorldData) -> list[dict]:
    return [c for c in shown_world(w).campaigns if c["wave"] == 2 and c["ring_id"]]


def _broken(w: WorldData) -> set[str]:
    return {c["campaign_id"] for c in _ring_wave2(w) if not ring_linked(c)}


@pytest.mark.parametrize("seed", SEEDS)
def test_the_default_keeps_the_main_world(seed: int) -> None:
    main_world = generate(seed)
    kept = generate(seed, ring_link_prob=1.0)
    assert _digest(kept) == _digest(main_world)
    assert kept.manifest["sha256"] == main_world.manifest["sha256"]
    assert kept.manifest == main_world.manifest
    assert "ring_link_prob" not in main_world.manifest
    # A variant that keeps every link gives the main world's files and records no new key.
    assert _digest(world(seed)) == _digest(main_world)
    assert world(seed).manifest["variant"] == _with(MAIN, 1.0).record()
    assert "ring_link_prob" not in world(seed).manifest["variant"]


def test_the_sweep_variants_are_recorded_as_before() -> None:
    for variant in sweep_variants():
        assert variant.ring_link_prob == 1
        assert "ring_link_prob" not in variant.record()
        assert variant.record() == variant.model_dump(exclude={"ring_link_prob"})


def test_a_lower_probability_is_recorded() -> None:
    w = world(100, MAIN, 0.5)
    assert w.manifest["ring_link_prob"] == 0.5
    assert w.manifest["variant"]["ring_link_prob"] == 0.5


@pytest.mark.parametrize("seed", SEEDS)
def test_every_link_holds_at_1_and_breaks_at_0(seed: int) -> None:
    kept, broken = _ring_wave2(world(seed)), _ring_wave2(world(seed, MAIN, 0.0))
    assert len(kept) == len(broken) == 3
    assert all(ring_linked(c) for c in kept)
    assert not any(ring_linked(c) for c in broken)
    # A broken campaign reuses no mule and no device of wave 1 at any reuse rate.
    for c in _ring_wave2(world(seed, STRESS_V1, 0.0)):
        assert not c["reused_indicators"]["payee_ids"]
        assert not c["reused_indicators"]["device_fps"]


@pytest.mark.parametrize("seed", SEEDS)
def test_at_reuse_0_a_broken_ring_campaign_reuses_no_exact_indicator(seed: int) -> None:
    reuse_0 = StressVariant(**{**MAIN.model_dump(), "name": "test-reuse-0", "reuse_prob": 0.0})
    for c in shown_world(world(seed, reuse_0, 0.0)).campaigns:
        if c["wave"] == 2:
            exact = ("payee_ids", "device_fps", "ips", "caller_numbers")
            assert not any(c["reused_indicators"][kind] for kind in exact), c["campaign_id"]


def test_links_break_by_common_random_numbers() -> None:
    """The same links break whatever the reuse rate and hidden callers, and a link that breaks at
    0.5 breaks at 0; pooled over ten development seeds both outcomes occur at 0.5."""
    linked = broken = 0
    for seed in SOME_DEVELOPMENT_SEEDS:
        half = _broken(world(seed, MAIN, 0.5))
        assert half == _broken(world(seed, STRESS_V1, 0.5))
        assert half <= _broken(world(seed, MAIN, 0.0))
        broken += len(half)
        linked += 3 - len(half)
    assert linked
    assert broken


@pytest.mark.parametrize("base", [MAIN, STRESS_V1], ids=["main", "stress-v1"])
@pytest.mark.parametrize("seed", SEEDS)
def test_only_the_broken_campaigns_mule_and_device_change(seed: int, base: StressVariant) -> None:
    kept, cut = shown_world(world(seed, base)), shown_world(world(seed, base, 0.0))
    assert kept.accounts == cut.accounts
    assert kept.labels == cut.labels
    broken = _broken(world(seed, base, 0.0))
    assert len(broken) == 3
    labels = {label["event_id"]: label for label in kept.labels}
    changed = 0
    assert len(kept.events) == len(cut.events)
    for a, b in zip(kept.events, cut.events, strict=True):
        if labels[a["event_id"]]["campaign_id"] not in broken:
            assert a == b
            continue
        same = {**b, "device_fp": a["device_fp"], "payload": {**b["payload"]}}
        if "payee_id" in a["payload"]:
            same["payload"]["payee_id"] = a["payload"]["payee_id"]
        assert same == a
        changed += a != b
    assert changed
    # The fresh mule and phone appear nowhere else in the shown world.
    others = {c["campaign_id"]: c for c in cut.campaigns if c["campaign_id"] not in broken}
    for c in cut.campaigns:
        if c["campaign_id"] in broken:
            for kind in ("payee_ids", "device_fps"):
                fresh = set(c["indicators"][kind])
                assert fresh
                assert not any(fresh & set(o["indicators"][kind]) for o in others.values())
    for a, b in zip(kept.campaigns, cut.campaigns, strict=True):
        if a["campaign_id"] not in broken:
            assert a == b


def test_invalid_probabilities_are_refused() -> None:
    with pytest.raises(ValueError, match="ring_link_prob"):
        generate(100, ring_link_prob=1.5)
    with pytest.raises(ValueError, match="greater than or equal to 0"):
        _with(MAIN, -0.1)


def test_the_ring_link_sweep_is_fixed() -> None:
    variants = ring_link_variants()
    assert RING_LINK_PROBS == (0.5, 0.0)
    assert [v.name for v in variants] == [
        "main",
        "main-ring-0.5",
        "main-ring-0",
        "stress-v1",
        "stress-v1-ring-0.5",
        "stress-v1-ring-0",
        "reuse-0-shown-ring-0",
    ]
    assert variants[0] is MAIN
    assert variants[3] is STRESS_V1
    for variant in variants[1:3]:
        assert variant.model_dump(exclude={"name", "ring_link_prob"}) == MAIN.model_dump(
            exclude={"name", "ring_link_prob"}
        )
    for variant in variants[4:6]:
        assert variant.model_dump(exclude={"name", "ring_link_prob"}) == STRESS_V1.model_dump(
            exclude={"name", "ring_link_prob"}
        )
    floor = variants[-1]
    assert (floor.reuse_prob, floor.ring_link_prob, floor.hides_callers) == (0.0, 0.0, False)


def test_the_ring_link_report_splits_the_ring_and_shows_no_wave_3(
    capsys: pytest.CaptureFixture[str], monkeypatch, tmp_path
) -> None:
    import rta.detect.stress as stress_module

    async def one_world(variants, ring_split=False):
        chosen = [v for v in variants if v.name == "stress-v1-ring-0"]
        report = {"variants": [await run_variant(v, seeds=(100,), ring_split=ring_split) for v in chosen]}
        return {**report, "ring_pairs": ring_pairs(report["variants"])}

    monkeypatch.setattr(stress_module, "run_stress", one_world)
    assert main(["stress", "--ring-link", "--out", str(tmp_path)]) == 0
    assert not (tmp_path / "stress.json").exists()
    report = json.loads((tmp_path / "stress-ring-link.json").read_text("utf-8"))
    (variant,) = report["variants"]
    assert variant["variant"]["ring_link_prob"] == 0.0
    split = variant["wave2_ring_by_link"]
    assert split["linked"]["campaigns"] == 0
    assert split["broken"]["campaigns"] == variant["wave2_by_group"]["ring"]["campaigns"] == 3
    for arm in ("off", "patterns"):
        assert sum(row[arm] for row in split.values()) == variant["wave2_by_group"]["ring"][arm]
    extra = sum(sum(row["extra_by_evidence"].values()) for row in split.values())
    assert extra == sum(variant["wave2_extra_by_evidence"]["ring"].values())
    rows = variant["wave2_ring_campaigns"]
    assert len(rows) == 3
    assert all(row["campaign_id"].startswith("W2-") and not row["linked"] for row in rows)
    states = [row["state"] for row in rows]
    assert sum(s in ("both", "only_baseline") for s in states) == split["broken"]["off"]
    assert sum(s == "both" or s.startswith("only_treatment") for s in states) == split["broken"]["patterns"]
    for kind, count in variant["wave2_extra_by_evidence"]["ring"].items():
        assert states.count(f"only_treatment:{kind}") == count
    assert report["ring_pairs"] == []  # only one variant ran, so nothing to pair
    text = json.dumps(report)
    assert "W3-" not in text
    assert '"3"' not in text
    assert "stress-v1-ring-0" in capsys.readouterr().out


def test_the_ring_link_and_sweep_flags_exclude_each_other(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["stress", "--sweep", "--ring-link"])
    assert "not allowed with" in capsys.readouterr().err


def test_ring_pairs_pair_campaigns_by_seed_and_id() -> None:
    def variant(name: str, states: list[str]) -> dict:
        rows = [
            {"seed": 100 + i // 3, "campaign_id": f"W2-0{i % 3 + 1}", "linked": True, "state": state}
            for i, state in enumerate(states)
        ]
        return {"variant": {"name": name}, "wave2_ring_campaigns": rows}

    kept = variant("main", ["both", "both", "only_treatment:indicator", "neither"])
    broken = variant("main-ring-0", ["both", "only_treatment:behaviour", "neither", "neither"])
    other = {"variant": {"name": "stress-v1"}}  # no ring rows: not paired
    (pair,) = ring_pairs([kept, broken, other])
    assert (pair["kept"], pair["broken"], pair["ring_link_prob"]) == ("main", "main-ring-0", 0.0)
    assert pair["moves"] == {
        "both": {"both": 1, "only_treatment:behaviour": 1},
        "neither": {"neither": 1},
        "only_treatment:indicator": {"neither": 1},
    }
