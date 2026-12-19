import json
from itertools import product

import pytest

from rta.cli import main
from rta.detect.hybrid import hybrid_action
from rta.eval import hybrid
from rta.eval.harness import WorldRun
from rta.world import WorldData


def test_action_floor_for_every_pair():
    actions = ("allow", "step_up", "hold", "block")
    changes = []
    for a, c, match in product(actions, actions, (False, True)):
        result = hybrid_action(a, c, matched_pattern=match)
        assert actions.index(result) >= actions.index(a)
        if result != a:
            changes.append((a, c, match, result))
    assert changes == [("step_up", "block", True, "hold")]


def decision(event, account, action):
    return dict(
        event_id=event,
        account_id=account,
        case_id="case-" + account,
        agent_called=True,
        ts="t",
        score=95 if action == "block" else 60,
        action=action,
        evidence_ids=[event],
    )


def trace(d):
    match = dict(how="indicator", pattern_id="p", evidence_ids=d["evidence_ids"])
    return dict(d, run_id="chosen", guard={"pattern_matches": [match]})


@pytest.mark.parametrize("problem", ["missing", "duplicate", "other run", "wrong evidence", "wrong action"])
def test_trace_must_match_selected_decisions(tmp_path, problem):
    d = decision("x", "customer", "block")
    row = trace(d)
    if problem == "other run":
        row["run_id"] = "first"
    if problem == "wrong evidence":
        row["guard"]["pattern_matches"][0]["evidence_ids"] = ["other"]
    if problem == "wrong action":
        row["action"] = "allow"
    path = tmp_path / "trace.jsonl"
    count = {"missing": 0, "duplicate": 2}.get(problem, 1)
    path.write_text((json.dumps(row) + "\n") * count, encoding="utf-8")
    with pytest.raises(ValueError, match="chosen"):
        hybrid.matched_updates(path, "chosen", [d])


@pytest.mark.parametrize(("size", "passes"), [(20, True), (19, False)])
def test_cli_pairs_updates_and_counts_distinct_customers(tmp_path, monkeypatch, capsys, size, passes):
    events = [("a", "victim"), ("b", "victim"), ("c", "0"), ("d", "0"), ("e", "1")]
    world = WorldData(
        seed=100,
        accounts=[{"account_id": x} for x in ["victim", *map(str, range(size))]],
        events=[dict(event_id=i, account_id=x) for i, x in events],
        labels=[dict(is_attack=x == "victim", wave=2) for _, x in events],
        campaigns=[
            dict(
                campaign_id="test",
                wave=2,
                victim_account_id="victim",
                event_ids=["a", "b"],
                completion={"event_id": "b"},
            )
        ],
        manifest={},
    )
    a = [decision(i, x, "step_up") for i, x in events]
    c = [decision(i, x, "block") for i, x in reversed(events)]
    rows = [trace(d) for d in c]
    rows[0]["guard"]["pattern_matches"] = []  # e: a block alone cannot escalate customer 1
    directory = tmp_path / "repeat" / "C"
    directory.mkdir(parents=True)
    (directory / "trace.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")

    def frozen(runs_dir, *, arms, keep):
        assert runs_dir == tmp_path
        assert arms == ("A", "C")
        for arm, decisions in (("A", a), ("C", c)):
            keep[arm] = [WorldRun(100, world, decisions, frozenset({1, 2}))]
        return {
            "header": {},
            "degraded_worlds": {},
            "runs_used": [dict(seed=100, arms=["C"], run="repeat/C", run_id="chosen")],
        }

    monkeypatch.setattr(hybrid, "run_frozen_eval", frozen)
    assert main(["hybrid", "--runs", str(tmp_path)]) == 0
    results = json.loads(capsys.readouterr().out)["results"]
    assert results["A"]["caught_before_by_wave"] == {"2": 0}
    assert results["C"]["false_positive_customers"] == 2
    assert results["hybrid"] == {
        "caught_before_by_wave": {"2": 1},
        "false_positive_customers": 1,
        "within_pooled_5_percent": passes,
    }
    assert all(d["action"] == "step_up" for d in a)
    (directory / "trace.jsonl").write_text("", encoding="utf-8")
    assert main(["hybrid", "--runs", str(tmp_path)]) == 2
    assert "missing trace" in capsys.readouterr().out
