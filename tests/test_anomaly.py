"""Local anomaly scorer and step-up reassessment on tiny synthetic event streams."""

import dataclasses
from datetime import UTC, datetime, timedelta

import pytest

from rta.detect.anomaly import FROZEN, AnomalyScorer
from rta.detect.reassess import Reassessor


def snapshot(account="a"):
    return dict(
        account_id=account,
        known_devices=["phone"],
        payees=["rent"],
        home_country="SK",
        registered_phone_hash="registered",
    )


def event(number, kind, *, account="a", seconds=0, **changes):
    ts = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)
    base = dict(
        event_id=f"e{number:03d}",
        ts=ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        account_id=account,
        session_id=None,
        device_fp=None,
        asn_type="residential",
        geo_country="SK",
    )
    rows = {
        "login": dict(
            channel="login",
            device_fp="phone",
            session_id="s1",
            payload=dict(result="success", auth_method="password+push", mfa_prompts_count=1),
        ),
        "new_login": dict(
            channel="login",
            device_fp="attacker",
            session_id="s2",
            payload=dict(result="success", auth_method="password+push", mfa_prompts_count=1),
        ),
        "cookie": dict(
            channel="login",
            device_fp="attacker",
            session_id="s1",
            payload=dict(result="success", auth_method="session_cookie", mfa_prompts_count=0),
        ),
        "support": dict(
            channel="support", payload=dict(intent="mfa_reset", medium="phone", caller_number_hash="other")
        ),
        "chat": dict(
            channel="support", payload=dict(intent="card_issue", medium="phone", caller_number_hash="other")
        ),
        "enrol": dict(channel="device", device_fp="attacker", payload=dict(action="mfa_enroll")),
        "payee": dict(
            channel="transaction", device_fp="attacker", payload=dict(type="payee_add", payee_id="mule")
        ),
        "rent_payee": dict(
            channel="transaction", device_fp="phone", payload=dict(type="payee_add", payee_id="rent")
        ),
        "transfer": dict(
            channel="transaction",
            device_fp="attacker",
            payload=dict(type="sepa_transfer", payee_id="mule", amount_eur=900.0),
        ),
        "card": dict(channel="transaction", payload=dict(type="card_purchase", payee_id=None)),
    }
    return {**base, **rows[kind], **changes}


TAKEOVER = ["support", "enrol", "new_login", "payee", "transfer"]


def stream(kinds, *, account="a", start=0, step=600, first=1):
    return [event(first + i, k, account=account, seconds=start + i * step) for i, k in enumerate(kinds)]


DIRECT = dataclasses.replace(FROZEN, hold_at=10)  # direct holds are off in FROZEN


def assess(events, params=DIRECT, accounts=None):
    scorer = AnomalyScorer(accounts or [snapshot(), snapshot("b")], params=params)
    return [scorer.observe(e) for e in events]


def test_frozen_parameters_turn_direct_holds_off():
    assert not any(a.direct_hold for a in assess(stream(TAKEOVER), FROZEN))


def test_takeover_sequence_holds_at_the_payee_and_never_before_change_or_money():
    found = assess(stream(TAKEOVER))
    assert [a.current for a in found] == [
        {"support", "caller"},
        {"credential", "device"},
        {"device"},
        {"payee"},
        {"transfer_new"},
    ]
    holds = [a.event_id for a in found if a.direct_hold]
    assert holds == ["e004"]  # the payee completes access->money and change->money
    assert found[3].completed == {("access", "money"), ("change", "money")}
    assert all(not a.direct_hold for a in found if not a.current & {"credential", "payee", "transfer_new"})


def test_reversed_order_and_known_entities_raise_less():
    forward = assess(stream(TAKEOVER))[-1]
    reverse = assess(stream(list(reversed(TAKEOVER))))[-1]
    assert reverse.pairs < forward.pairs
    benign = assess(stream(["login", "rent_payee", "chat", "card"]))
    assert all(not a.current and a.score == 0 for a in benign)


def test_day0_snapshot_is_never_enrolled():
    found = assess(stream(["new_login", "new_login", "new_login"], step=3 * 86400))
    assert all(a.current == {"device"} for a in found)  # a repeated unknown device stays unknown


def test_repeats_do_not_accumulate_weight():
    once = assess(stream(["new_login"]))[-1].score
    many = assess(stream(["new_login"] * 5, step=60))[-1]
    velocity = FROZEN.velocity_bonus if many.events >= 3 and len(many.channels) >= 2 else 0
    assert many.score == once + velocity


def test_session_mismatch_needs_a_known_origin():
    assert "session" not in assess(stream(["cookie"]))[0].current
    assert "session" in assess(stream(["login", "cookie"]))[1].current


def test_window_boundary_is_inclusive_and_evidence_expires():
    w = FROZEN.window_seconds
    inside = assess([event(1, "support"), event(2, "payee", seconds=w)])
    outside = assess([event(1, "support"), event(2, "payee", seconds=w + 1)])
    assert ("change", "money") in inside[1].pairs
    assert outside[1].pairs == frozenset()


def test_accounts_are_isolated_and_order_is_enforced():
    events = [*stream(TAKEOVER[:3]), event(10, "payee", account="b", seconds=10_000)]
    assert not assess(events)[-1].direct_hold
    scorer = AnomalyScorer([snapshot()])
    scorer.observe(event(2, "login", seconds=5))
    with pytest.raises(ValueError, match="replay order"):
        scorer.observe(event(1, "login", seconds=5))  # equal time, smaller event id


def test_prefix_invariance():
    events = stream(TAKEOVER) + stream(["card", "payee"], account="b", start=100, first=20)
    events.sort(key=lambda e: (e["ts"], e["event_id"]))
    full = assess(events)
    for n in range(1, len(events) + 1):
        assert assess(events[:n]) == full[:n]


# Step-up reassessment


def decision(e, action, case="c1"):
    return dict(event_id=e["event_id"], account_id=e["account_id"], action=action, case_id=case)


def reassess(events, actions, params=FROZEN, cases=None):
    scorer = AnomalyScorer([snapshot(), snapshot("b")], params=params)
    r = Reassessor(params=params)
    cases = cases or ["c1"] * len(events)
    return [
        r.observe(e, decision(e, a, c), scorer.observe(e))
        for e, a, c in zip(events, actions, cases, strict=True)
    ]


LOW = dataclasses.replace(FROZEN, reassess_at=0)


def test_new_evidence_after_step_up_escalates_once():
    events = stream(TAKEOVER)
    actions = ["allow", "step_up", "step_up", "step_up", "step_up"]
    assert reassess(events, actions, LOW) == [False, False, False, True, False]


def test_no_escalation_at_the_step_up_or_on_standing_step_ups_or_silence():
    events = stream(["support", "enrol", "card", "card", "card"], step=3600)
    actions = ["allow", "step_up", "step_up", "step_up", "step_up"]
    assert not any(reassess(events, actions, LOW))  # time passes, no outcome: no hold


def test_repeated_evidence_is_not_new():
    events = stream(["support", "enrol", "new_login", "new_login"])
    assert reassess(events, ["allow", "step_up", "step_up", "step_up"], LOW) == [False] * 4


def test_another_case_hold_or_expiry_clears_the_step_up():
    events = stream(TAKEOVER)
    actions = ["allow", "step_up", "step_up", "step_up", "step_up"]
    # The payee would corroborate case c1, but it belongs to c2, whose own step-up starts here.
    assert reassess(events, actions, LOW, cases=["c1", "c1", "c1", "c2", "c2"])[3] is False
    assert not any(reassess(events, ["allow", "step_up", "hold", "allow", "allow"], LOW))
    late = stream(["enrol", "payee"], step=FROZEN.window_seconds + 1)
    assert not any(reassess(late, ["step_up", "allow"], LOW))


def test_threshold_and_mismatched_inputs():
    events = stream(TAKEOVER)
    actions = ["allow", "step_up", "step_up", "step_up", "step_up"]
    assert not any(reassess(events, actions, dataclasses.replace(FROZEN, reassess_at=99)))
    scorer, r = AnomalyScorer([snapshot()]), Reassessor()
    a = scorer.observe(events[0])
    with pytest.raises(ValueError, match="same event"):
        r.observe(events[0], decision(events[1], "allow"), a)


def test_a_continuing_step_up_never_restarts_an_expired_reassessment():
    """Review round 1: after the window ends, a standing step-up in the same case starts nothing."""
    w = FROZEN.window_seconds
    events = [
        event(1, "card", seconds=0),
        event(2, "card", seconds=w + 1),  # the first step-up has expired here
        *stream(TAKEOVER, start=w + 2, first=3),
    ]
    assert not any(reassess(events, ["step_up"] * len(events), LOW))


def test_evidence_shown_earlier_in_the_case_is_never_new_again():
    """Review round 1: a kind the case showed before the window still counts as seen."""
    w = FROZEN.window_seconds
    events = [
        event(1, "support"),  # support and caller, long before the step-up
        event(2, "new_login", seconds=w + 1800),  # the step-up; the support call has left the window
        event(3, "support", seconds=w + 2400),  # repeats support and caller: not new
        event(4, "payee", seconds=w + 3000),  # a payee the case never showed: new
    ]
    assert reassess(events, ["allow", "step_up", "step_up", "step_up"], LOW) == [False, False, False, True]
