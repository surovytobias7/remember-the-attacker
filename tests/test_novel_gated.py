"""The opt-in gated step-up reassessment (reassess-gated-v1): its gates, the zero-downgrade guarantee
over A, its equivalence with the frozen reassessment when every gate is off, the world guard and the
selection rule. No v2 test world, tuning, burned or reported seed is built here."""

import asyncio
import json
import random
from datetime import UTC, datetime, timedelta
from itertools import product
from pathlib import Path

import pytest

from rta.cli import main
from rta.detect.anomaly import FROZEN, Assessment
from rta.detect.reassess import Reassessor
from rta.detect.reassess_gates import (
    ALL_KINDS,
    NO_TRANSFER_NEW,
    UNGATED,
    GatedParams,
    GatedReassessor,
    GatedScorer,
    gated_holds,
)
from rta.eval import novel_gated
from rta.eval.novel import SEVERITY, downgrades, extra_holds
from tests.test_anomaly import event, snapshot

ACTIONS = ("allow", "step_up", "hold", "block")


# ----- the session gate -------------------------------------------------------------------------


def _drift(ua="Chrome", os="Windows"):
    login = event(1, "login", ua_family="Chrome", os="Windows")
    later = event(2, "cookie", seconds=600, device_fp="updated", ua_family=ua, os=os)
    return [login, later]


@pytest.mark.parametrize(
    ("gate", "ua", "os", "expected"),
    [
        ("off", "Chrome", "Windows", True),  # the frozen scorer: any fingerprint change
        ("same_agent", "Chrome", "Windows", False),  # a browser update keeps family and OS
        ("same_agent", "Firefox", "Windows", True),
        ("same_agent", "Chrome", "Linux", True),
    ],
)
def test_session_gate_drops_session_evidence_only_when_agent_and_os_are_unchanged(gate, ua, os, expected):
    scorer = GatedScorer([snapshot()], params=GatedParams(session_gate=gate))
    found = [scorer.observe(e) for e in _drift(ua, os)]
    assert ("session" in found[1].current) is expected
    assert "device" in found[1].current  # the unknown fingerprint still counts


def test_session_gate_off_scores_exactly_like_the_frozen_scorer():
    from rta.detect.anomaly import AnomalyScorer

    events = [*_drift(), event(3, "payee", seconds=1200), event(4, "transfer", seconds=1800)]
    frozen = AnomalyScorer([snapshot()], params=FROZEN)
    gated = GatedScorer([snapshot()], params=UNGATED)
    assert [frozen.observe(e) for e in events] == [gated.observe(e) for e in events]


def test_params_are_validated():
    with pytest.raises(ValueError, match="session gate"):
        GatedParams(session_gate="loose")
    with pytest.raises(ValueError, match="trigger kinds"):
        GatedParams(triggers=frozenset({"telepathy"}))
    assert UNGATED.gates_on == 0
    assert GatedParams(session_gate="same_agent", triggers=NO_TRANSFER_NEW, cross_channel=True).gates_on == 3


# ----- the trigger and cross-channel gates ------------------------------------------------------

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _step(n, minutes, channel, action, current, score=15):
    eid = f"e{n:03d}"
    ev = {"event_id": eid, "ts": (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ"),
          "account_id": "a", "channel": channel}  # fmt: skip
    decision = {"event_id": eid, "action": action, "case_id": "c1"}
    a = Assessment(eid, score, frozenset(current), frozenset(current) | {"device", "support"},
                   frozenset({"device", "support", channel}), 3, frozenset(), frozenset(), False)  # fmt: skip
    return ev, decision, a


def _run(reassessor, steps):
    return [reassessor.observe(*s) for s in steps]


def test_trigger_gate_rejects_transfer_new_but_keeps_the_case_open():
    steps = [
        _step(1, 0, "device", "step_up", {"device"}),
        _step(2, 10, "transaction", "step_up", {"transfer_new"}),
        _step(3, 20, "transaction", "step_up", {"payee"}),
    ]
    assert _run(Reassessor(params=FROZEN), steps) == [False, True, False]  # frozen: holds, then closes
    gated = GatedReassessor(params=GatedParams(triggers=NO_TRANSFER_NEW))
    assert _run(gated, steps) == [False, False, True]  # rejected trigger; the later payee escalates
    assert gated.cases["a"].rejected == ["trigger"]


def test_trigger_gate_still_counts_transfer_new_with_another_new_kind():
    steps = [
        _step(1, 0, "device", "step_up", {"device"}),
        _step(2, 10, "transaction", "allow", {"transfer_new", "payee"}),
    ]
    assert _run(GatedReassessor(params=GatedParams(triggers=NO_TRANSFER_NEW)), steps) == [False, True]


def test_cross_channel_gate_needs_new_evidence_on_another_channel():
    steps = [
        _step(1, 0, "transaction", "step_up", {"limit"}),
        _step(2, 10, "transaction", "allow", {"payee"}),
        _step(3, 20, "device", "allow", {"contact"}),
    ]
    assert _run(Reassessor(params=FROZEN), steps) == [False, True, False]
    gated = GatedReassessor(params=GatedParams(cross_channel=True))
    assert _run(gated, steps) == [False, False, True]
    assert gated.cases["a"].rejected == ["cross_channel"]


def test_gates_never_extend_the_window_or_reopen_a_closed_case():
    w = FROZEN.window_seconds // 60
    steps = [
        _step(1, 0, "device", "step_up", {"device"}),
        _step(2, 10, "transaction", "allow", {"transfer_new"}),
        _step(3, w + 1, "transaction", "allow", {"payee"}),
    ]
    assert _run(GatedReassessor(params=GatedParams(triggers=NO_TRANSFER_NEW)), steps) == [False] * 3
    held = [_step(1, 0, "device", "step_up", {"device"}), _step(2, 5, "login", "hold", set()),
            _step(3, 10, "transaction", "allow", {"payee"})]  # fmt: skip
    assert _run(GatedReassessor(params=GatedParams(triggers=NO_TRANSFER_NEW)), held) == [False] * 3


def test_gated_reassessor_checks_inputs_and_order():
    r = GatedReassessor()
    ev, d, a = _step(2, 10, "device", "allow", set())
    r.observe(ev, d, a)
    with pytest.raises(ValueError, match="replay order"):
        r.observe(*_step(1, 0, "device", "allow", set()))
    with pytest.raises(ValueError, match="same event"):
        r.observe(ev, {**d, "event_id": "x"}, a)
    with pytest.raises(ValueError, match="one baseline decision"):
        gated_holds([snapshot()], [ev], [])


# ----- real worlds: equivalence and zero downgrades vs A ----------------------------------------


@pytest.fixture(scope="module")
def runs():
    return novel_gated.replays(["v2/cal/01", 100])


@pytest.mark.parametrize("widen", [None, novel_gated.WIDEN_AT])
def test_every_gate_off_holds_exactly_what_the_frozen_reassessment_holds(runs, widen):
    for _, world, decisions in runs:
        floor = novel_gated.stand_in(decisions, widen)
        frozen = extra_holds(world.accounts, world.events, floor, params=FROZEN)["reassess"]
        assert gated_holds(world.accounts, world.events, floor, params=UNGATED) == frozen


def test_gated_policy_never_downgrades_a_on_real_and_shuffled_floors(runs):
    rng = random.Random(20261220)
    assert novel_gated.GATED_V1 is not None
    for _, world, decisions in runs:
        floors = [decisions, novel_gated.stand_in(decisions, novel_gated.WIDEN_AT)]
        floors.append([{**d, "action": rng.choice(ACTIONS)} for d in decisions])  # any A, any cases
        for floor in floors:
            for params in (
                novel_gated.GATED_V1,
                UNGATED,
                GatedParams(session_gate="same_agent", cross_channel=True),
            ):
                chosen = novel_gated.gated_policy(world.accounts, world.events, floor, params=params)
                assert downgrades(floor, chosen) == 0
                for a, c in zip(floor, chosen, strict=True):
                    assert c["action"] == a["action"] or (c["action"] == "hold" and SEVERITY[a["action"]] < 2)


@pytest.mark.parametrize("widen", [None, novel_gated.WIDEN_AT])
def test_gated_v1_holds_fewer_events_each_on_a_new_kind_other_than_transfer_new(runs, widen):
    params = novel_gated.GATED_V1
    for _, world, decisions in runs:
        floor = novel_gated.stand_in(decisions, widen)
        frozen = extra_holds(world.accounts, world.events, floor, params=FROZEN)["reassess"]
        scorer, reassessor = GatedScorer(world.accounts, params=params), GatedReassessor(params=params)
        held = []
        for e, d in zip(world.events, floor, strict=True):
            a = scorer.observe(e)
            case = reassessor.cases.get(e["account_id"])
            seen = set(case.seen) if case and case.case_id == d.get("case_id") else set(a.kinds - a.current)
            if reassessor.observe(e, d, a):
                held.append(e["event_id"])
                assert (a.current - seen) - {"transfer_new"}
        assert len(held) <= len(frozen)
        assert set(held) == gated_holds(world.accounts, world.events, floor, params=params)


def test_stand_in_raises_only_in_case_allows_at_the_threshold():
    decisions = [
        {"event_id": f"e{i}", "action": action, "case_id": case, "score": score}
        for i, (action, case, score) in enumerate(product(ACTIONS, (None, "c"), (39, 40)))
    ]
    widened = novel_gated.stand_in(decisions, 40)
    for d, w in zip(decisions, widened, strict=True):
        expected = "step_up" if d["action"] == "allow" and d["case_id"] and d["score"] >= 40 else d["action"]
        assert w["action"] == expected
    assert novel_gated.stand_in(decisions, None) == decisions


# ----- worlds, cutoff, selection rule, command -------------------------------------------------


@pytest.mark.parametrize(
    "key", ["v2/test/01", "v2/test/20", "v2/cal/09", "v2/cal/1", 0, 1, 2, 3, 22, 99, 120, True]
)
def test_every_other_world_is_refused_before_anything_is_replayed(key, monkeypatch):
    replay = novel_gated._replay
    with pytest.raises(ValueError, match="v2/cal/01-08 and worlds 100-119"):
        asyncio.run(replay(key))

    async def boom(_key):  # pragma: no cover - must never run
        raise AssertionError("replayed")

    monkeypatch.setattr(novel_gated, "_replay", boom)
    with pytest.raises(ValueError, match="v2/cal/01-08 and worlds 100-119"):
        novel_gated.replays([100, key])


def test_waves_scored_per_seed_set():
    assert novel_gated.waves_for("v2/cal/03") == frozenset({1, 2, 3})
    assert novel_gated.waves_for(110) == frozenset({1, 2})


def test_b0_cutoff_matches_the_freeze_record():
    import rta

    record = json.loads((Path(rta.__file__).parent / "tuning-freeze.json").read_text(encoding="utf-8"))
    assert {t["arm"]: t["tau"] for t in record["taus"]}["B0"] == novel_gated.B0_CUTOFF


EVALS = ("calibration/S0", "calibration/S40", "development/S0", "development/S40")


def _evals(benign, caught=(1, 1)):
    return {n: {"added_benign": b, "added_caught": {"wave_1": caught[0], "wave_2": caught[1]}}
            for n, b in zip(EVALS, benign, strict=True)}  # fmt: skip


def _point(**changes):
    return {"session_gate": "off", "triggers": "all", "cross_channel": False, "reassess_at": 14,
            "window_seconds": 21600} | changes  # fmt: skip


def test_selection_rule():
    ref = _evals((7, 20, 13, 46))
    assert novel_gated.eligible(_evals((4, 4, 9, 9)), ref)
    assert not novel_gated.eligible(ref, ref)  # not strictly fewer pooled
    assert not novel_gated.eligible(_evals((4, 4, 9, 9), caught=(0, 1)), ref)  # loses a catch
    assert not novel_gated.eligible(_evals((8, 4, 9, 9)), ref)  # more in one evaluation
    rows = [
        (_point(triggers="no_transfer_new", cross_channel=True), _evals((4, 4, 9, 9))),
        (_point(triggers="no_transfer_new"), _evals((4, 4, 9, 9))),  # fewer gates wins the tie
        (_point(session_gate="same_agent"), _evals((7, 7, 12, 12))),
        (_point(reassess_at=16), _evals((0, 0, 0, 0), caught=(0, 0))),  # loses catches
    ]
    assert novel_gated.select(rows, ref) == _point(triggers="no_transfer_new")
    tied = [(_point(reassess_at=13), _evals((4, 4, 9, 9))), (_point(reassess_at=15), _evals((4, 4, 9, 9)))]
    assert novel_gated.select(tied, ref)["reassess_at"] == 15  # equal distance from 14: the higher
    windows = [(_point(window_seconds=86400), _evals((4, 4, 9, 9))), (_point(), _evals((4, 4, 9, 9)))]
    assert novel_gated.select(windows, ref)["window_seconds"] == 21600
    assert novel_gated.select([(_point(reassess_at=16), _evals((0, 0, 0, 0), caught=(0, 0)))], ref) is None


def test_gated_v1_is_the_documented_choice_and_keeps_frozen_parameters_untouched():
    chosen = _point(triggers="no_transfer_new")
    assert novel_gated.params_for(chosen) == novel_gated.GATED_V1
    assert novel_gated.GATED_V1.base == FROZEN
    assert novel_gated.GATED_V1.triggers == ALL_KINDS - {"transfer_new"}
    assert (FROZEN.reassess_at, FROZEN.window_seconds, FROZEN.hold_at) == (14, 6 * 3600, 99)


def test_cli_requires_exactly_one_mode():
    with pytest.raises(SystemExit):
        main(["novelgated"])
    with pytest.raises(SystemExit):
        main(["novelgated", "--calibrate", "--diagnose"])


def test_cli_reports_a_refusal(monkeypatch, capsys):
    def refuse():
        raise ValueError("nope")

    monkeypatch.setattr(novel_gated, "calibrate", refuse)
    assert main(["novelgated", "--calibrate"]) == 2
    assert "rta novelgated refused: nope" in capsys.readouterr().out
