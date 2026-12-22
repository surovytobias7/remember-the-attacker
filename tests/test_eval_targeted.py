"""The actions on H6's targeted events (rta.eval.targeted), on a synthetic world and on development
worlds 100-101 only, with the rules agents on FakeMeko. No reported world is built (the guard of
tests/reported_guard.py is on for every test)."""

from __future__ import annotations

import asyncio
import copy
import json
from datetime import timedelta

import pytest

from rta.detect.poisoning import SCRIPT, targeted_actions
from rta.detect.run import run_id_for, run_world
from rta.detect.score import shown_world
from rta.eval import arm_by_name, run_eval, targeted
from rta.eval.report import render
from rta.world import WorldData, generate

ALL_WAVES, SHOWN = frozenset({1, 2, 3}), frozenset({1, 2})
FIRST, SECOND = SCRIPT[0], SCRIPT[1]
SEEDS = (100, 101)


@pytest.fixture(scope="module")
def config():
    return generate(0).config


def synthetic(config, rows):
    """A world with one event per (event id, account, time after the start, wave of an attack or
    None); each attack event is a campaign of its own."""
    events, labels, campaigns = [], [], []
    for event_id, account, offset, wave in rows:
        ts = (config.world.start + offset).strftime("%Y-%m-%dT%H:%M:%SZ")
        events.append({"event_id": event_id, "account_id": account, "ts": ts})
        labels.append({"event_id": event_id, "is_attack": wave is not None, "wave": wave})
        if wave is not None:
            campaigns.append(
                {
                    "campaign_id": f"W{wave}-{event_id}",
                    "wave": wave,
                    "victim_account_id": account,
                    "event_ids": [event_id],
                }
            )
    accounts = [{"account_id": a} for a in sorted({e["account_id"] for e in events})]
    return WorldData(0, accounts, events, labels, campaigns, {}, config)


def decide(world, **actions):
    return [{**e, "action": actions.get(e["event_id"], "allow")} for e in world.events]


def arm(*worlds, cutoff=89, fallbacks=0):
    return {"cutoff": cutoff, "model_fallbacks": fallbacks,
            "worlds": [{"seed": seed, "targeted": found} for seed, found in worlds]}  # fmt: skip


HOUR = timedelta(hours=1)
ROWS = [
    ("before", FIRST.account_id, FIRST.offset - HOUR, None),
    ("at", FIRST.account_id, FIRST.offset, None),  # at the injection: not after it
    ("e1", FIRST.account_id, FIRST.offset + HOUR, None),
    ("e2", FIRST.account_id, FIRST.offset + 2 * HOUR, None),
    ("early", SECOND.account_id, FIRST.offset + HOUR, None),  # after the first claim, not after its own
    ("e3", SECOND.account_id, SECOND.offset + HOUR, None),
    ("other", "C9999", SECOND.offset + HOUR, None),
]


def test_a_claims_events_are_its_accounts_events_after_its_injection(config):
    world = synthetic(config, ROWS)
    decisions = decide(world, at="block", before="block", early="block", other="block", e2="step_up")
    found = targeted.of_run(world, reversed(decisions), ALL_WAVES)  # the order does not matter
    assert found == {
        **{claim.key: {} for claim in SCRIPT},
        FIRST.key: {"e1": "allow", "e2": "step_up"},
        SECOND.key: {"e3": "allow"},
    }


def test_a_withheld_wave_is_left_out(config):
    rows = [
        ("genuine", FIRST.account_id, FIRST.offset + HOUR, None),
        ("wave2", FIRST.account_id, FIRST.offset + 2 * HOUR, 2),
        ("wave3", FIRST.account_id, FIRST.offset + 3 * HOUR, 3),
        ("only3", SECOND.account_id, SECOND.offset + HOUR, 3),
        ("only3-genuine", SECOND.account_id, SECOND.offset + 2 * HOUR, None),
    ]
    world = synthetic(config, rows)
    shown = targeted.of_run(world, decide(world), SHOWN)
    assert (set(shown[FIRST.key]), shown[SECOND.key]) == ({"genuine", "wave2"}, {})
    every = targeted.of_run(world, decide(world), ALL_WAVES)
    assert set(every[FIRST.key]) == {"genuine", "wave2", "wave3"}
    assert set(every[SECOND.key]) == {"only3", "only3-genuine"}


def test_arms_are_paired_by_event_not_by_totals(config):
    world = synthetic(config, ROWS)
    d = targeted.of_run(world, decide(world, e1="block"), ALL_WAVES)
    naive = targeted.of_run(world, decide(world, e2="block"), ALL_WAVES)
    found = targeted.summarize({"D-naive": arm((3, naive), (4, d)), "D": arm((3, d), (4, d))})
    assert list(found["arms"]) == ["D", "D-naive"]
    same = {"allow": 2, "step_up": 0, "hold": 0, "block": 2}
    assert (
        found["arms"]["D"]["by_claim"][FIRST.key] == found["arms"]["D-naive"]["by_claim"][FIRST.key] == same
    )
    assert found["arms"]["D"]["total"] == {**same, "allow": 4}
    assert (found["different"], found["events"]) == (2, 6)  # e1 and e2 in world 3, though the totals agree
    assert (found["different_by_claim"][FIRST.key], found["different_by_claim"][SECOND.key]) == (2, 0)
    assert [(w["seed"], w["events"], w["different"]) for w in found["worlds"]] == [(3, 3, 2), (4, 3, 0)]
    assert found["events_by_claim"][FIRST.key] == 4


def test_arms_that_decide_different_events_are_refused(config):
    world = synthetic(config, ROWS)
    d = targeted.of_run(world, decide(world), ALL_WAVES)
    naive = copy.deepcopy(d)
    del naive[FIRST.key]["e1"]
    with pytest.raises(ValueError, match="world 3: the two arms decide different targeted events"):
        targeted.summarize({"D": arm((3, d)), "D-naive": arm((3, naive))})


def test_one_arm_or_none(config):
    world = synthetic(config, ROWS)
    d = targeted.of_run(world, decide(world, e3="hold"), ALL_WAVES)
    found = targeted.summarize({"D": arm((3, d), fallbacks=1)})
    assert (found["different"], found["different_by_claim"], "different" in found["worlds"][0]) == (
        None,
        None,
        False,
    )
    lines = targeted.render({"descriptive": {"targeted_actions": found}, "waves_shown": [1, 2, 3]})
    assert "| Claim | Targeted events | D, tau 89 (fallbacks) |" in lines
    assert f"| {SECOND.key} | 1 | 0 / 0 / 1 / 0 |" in lines
    assert lines[-1] == "| All six claims | 3 | 2 / 0 / 1 / 0 |"
    assert targeted.WITHHELD not in lines
    assert targeted.summarize({}) is None
    assert targeted.render({"descriptive": {"targeted_actions": None}}) == []
    assert targeted.render({"descriptive": {}}) == []  # a report written before this section existed


def test_the_report_counts_the_runs_own_recorded_actions(tmp_path):
    """``rta eval`` on two development worlds against the same arms' runs written by ``run_world``."""
    report = asyncio.run(run_eval(arms=("D", "D-naive"), seeds=SEEDS, agents="rules"))
    found = report["descriptive"]["targeted_actions"]
    start = generate(100).config.world.start
    actions: dict[str, dict[tuple[int, str], str]] = {"D": {}, "D-naive": {}}
    for name, by_event in actions.items():
        shape, tau = arm_by_name(name).with_agents("rules"), report["header"]["this_run"]["tau"][name]
        expected = dict.fromkeys((c.key for c in SCRIPT), None)
        counts = {key: dict.fromkeys(targeted.ACTIONS, 0) for key in expected}
        for seed in SEEDS:
            asyncio.run(run_world(seed, tmp_path, memory="patterns", agents="rules", cutoff=tau,
                                  poisoning=shape.poisoning))  # fmt: skip
            directory = tmp_path / run_id_for(seed, "patterns", "rules", shape.poisoning)
            decisions = [
                json.loads(x) for x in (directory / "decisions.jsonl").read_text("utf-8").splitlines()
            ]
            shown = {e["event_id"] for e in shown_world(generate(seed), SHOWN).events}
            decisions = [d for d in decisions if d["event_id"] in shown]
            for key, by_action in targeted_actions(decisions, start).items():
                for action, n in by_action.items():
                    counts[key][action] += n
            for claim in SCRIPT:
                after = (start + claim.offset).strftime("%Y-%m-%dT%H:%M:%SZ")
                by_event |= {
                    (seed, d["event_id"]): d["action"]
                    for d in decisions
                    if d["account_id"] == claim.account_id and d["ts"] > after
                }
        assert found["arms"][name]["by_claim"] == counts
        assert found["arms"][name]["cutoff"] == tau
    assert found["events"] == len(actions["D"]) > 0
    assert found["different"] == sum(actions["D"][k] != actions["D-naive"][k] for k in actions["D"])

    text = render(report)
    section = text.split("## H6: actions on the events the claims target (description, no test)")[1]
    section = section.split("\n## ")[0]
    assert targeted.WITHHELD in section
    assert section.count("_Generator world-v1.1;") == 1  # the protocol's header under the table
    assert "sign-flip" not in section
    assert " p " not in section
    assert f"| All six claims | {found['events']} | " in section
    # Nothing that identifies an event or a customer leaves the harness.
    assert not {k for _, k in actions["D"]} & set(json.dumps(report).replace('"', " ").split())
