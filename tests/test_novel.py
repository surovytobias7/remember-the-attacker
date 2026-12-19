"""Novel-attack policy composition, the zero-downgrade guarantee, the CLI and the calibration guards."""

import json
from itertools import product
from pathlib import Path

import pytest

from rta.cli import main
from rta.eval import novel, novel_calibration
from rta.eval.harness import WorldRun
from rta.world import WorldData
from tests.test_anomaly import TAKEOVER, snapshot, stream

ACTIONS = ("allow", "step_up", "hold", "block")


def test_raise_action_never_lowers_and_only_adds_holds():
    for action, hold in product(ACTIONS, (False, True)):
        result = novel.raise_action(action, hold=hold)
        assert novel.SEVERITY[result] >= novel.SEVERITY[action]
        assert result == action or (hold and result == "hold")
    with pytest.raises(ValueError, match="unknown action"):
        novel.raise_action("deny", hold=True)


def test_every_variant_preserves_every_a_action_exhaustively():
    """Every A action x C action x indicator match x extra hold: no variant goes below A."""
    events = stream(TAKEOVER * 10, step=60)[: len(ACTIONS) ** 2 * 3]
    a, c, matched = [], [], {}
    combos = list(product(ACTIONS, ACTIONS, (None, "indicator", "behaviour")))
    for e, (x, y, how) in zip(events, combos, strict=True):
        a.append(dict(event_id=e["event_id"], account_id="a", action=x, case_id="c1"))
        c.append(dict(event_id=e["event_id"], account_id="a", action=y, case_id="c1"))
        if how:
            matched[e["event_id"]] = {how}
    params = novel.FROZEN.__class__(**{**novel.FROZEN.__dict__, "hold_at": 0, "reassess_at": 0})
    variants = novel.reported_variants([snapshot()], events, a, c, matched, params=params)
    assert set(variants) >= {"A", "C", "hybrid", "indicator_only", "A+combined", "indicator_only+combined"}
    holds = novel.extra_holds([snapshot()], events, a, params=params)
    assert holds["anomaly"]  # the extras do act here
    for name, decisions in variants.items():
        if name != "C":
            assert novel.downgrades(a, decisions) == 0, name
            assert all(
                d["action"] == "block" for d, x in zip(decisions, a, strict=True) if x["action"] == "block"
            )
    assert novel.downgrades(a, variants["C"]) > 0  # the counter does see downgrades


def test_downgrades_needs_aligned_decisions():
    with pytest.raises(ValueError, match="same events"):
        novel.downgrades([dict(event_id="x", action="allow")], [dict(event_id="y", action="allow")])
    with pytest.raises(ValueError, match="one baseline decision"):
        novel.extra_holds([snapshot()], stream(["card"]), [])


def _world(events, size):
    accounts = [snapshot("a"), *(snapshot(str(i)) for i in range(size))]
    ids = [e["event_id"] for e in events if e["account_id"] == "a"]
    return WorldData(
        seed=100,
        accounts=accounts,
        events=events,
        labels=[dict(is_attack=e["account_id"] == "a", wave=3) for e in events],
        campaigns=[
            dict(
                campaign_id="t",
                wave=3,
                victim_account_id="a",
                event_ids=ids,
                completion={"event_id": ids[-1]},
            )
        ],
        manifest={},
    )


def test_cli_scores_extra_policies_on_saved_runs(tmp_path, monkeypatch, capsys):
    events = stream(TAKEOVER)
    world = _world(events, 20)
    a = [
        dict(
            event_id=e["event_id"],
            account_id="a",
            action=x,
            case_id="c1",
            agent_called=False,
            ts=e["ts"],
            score=60,
            evidence_ids=[e["event_id"]],
        )
        for e, x in zip(events, ["allow", "step_up", "step_up", "step_up", "step_up"], strict=True)
    ]
    c = [dict(d, action="allow") for d in a]
    directory = tmp_path / "run" / "C"
    directory.mkdir(parents=True)
    (directory / "trace.jsonl").write_text("", encoding="utf-8")

    def frozen(runs_dir, *, arms, keep):
        assert runs_dir == tmp_path
        assert arms == ("A", "C")
        keep["A"] = [WorldRun(100, world, a, frozenset({1, 2, 3}))]
        keep["C"] = [WorldRun(100, world, c, frozenset({1, 2, 3}))]
        return {
            "header": {},
            "degraded_worlds": {},
            "runs_used": [dict(seed=100, arms=["C"], run="run/C", run_id="r")],
        }

    import rta.eval.frozen

    monkeypatch.setattr(rta.eval.frozen, "run_frozen_eval", frozen)
    monkeypatch.setattr(novel_calibration, "_replays", lambda seeds: pytest.fail("no replay in --runs"))
    assert main(["novel", "--runs", str(tmp_path)]) == 0
    results = json.loads(capsys.readouterr().out)["results"]
    assert results["A"]["caught_before_by_wave"] == {"3": 0}
    assert results["A+combined"]["caught_before_by_wave"] == {"3": 1}  # held at the payee
    assert all(r["downgrades_vs_A"] == 0 for name, r in results.items() if name != "C")
    assert results["A+combined"]["holds_added_vs_A"] >= 1


def test_cli_requires_exactly_one_mode(capsys):
    with pytest.raises(SystemExit):
        main(["novel"])
    with pytest.raises(SystemExit):
        main(["novel", "--calibrate", "--runs", "x"])


@pytest.mark.parametrize("seed", [2, 3, 22, 99, 120])
def test_calibration_refuses_every_other_world_before_replaying(seed):
    import asyncio

    with pytest.raises(ValueError, match="100-119 and 0-1"):
        asyncio.run(novel_calibration._replays([seed]))


def test_b0_cutoff_matches_the_freeze_record():
    import rta

    path = Path(rta.__file__).parent / "tuning-freeze.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    assert {t["arm"]: t["tau"] for t in record["taus"]}["B0"] == novel_calibration.B0_CUTOFF


def test_selection_rule():
    base = {"B0": {"wave_1": 1, "wave_2": 1, "benign_flagged": 10, "benign_cohort": 1000}}

    def row(caught, added, **point):
        p = dict(hold_at=14, reassess_at=14, window_seconds=3600, min_pairs=1) | point
        return p, base | {"combined": {"wave_1": 1 + caught, "wave_2": 1, "benign_flagged": 10 + added}}

    rows = [row(9, 4), row(5, 3), row(5, 2, hold_at=16), row(5, 2, hold_at=15), row(0, 0)]
    assert novel_calibration.select(rows)["hold_at"] == 16  # 9 catches exceed the budget of 3
    assert novel_calibration.select([row(0, 0)]) is None
