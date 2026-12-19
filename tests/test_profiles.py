"""Profile state, contamination and decision invariants on tiny synthetic event streams."""

from datetime import UTC, datetime, timedelta

import pytest

from rta.detect.features import WINDOW_SECONDS
from rta.detect.profiles import Profiles
from rta.eval.harness import WorldRun
from rta.eval.hybrid import _variants
from rta.world import WorldData


def snapshot(account="a"):
    return dict(
        account_id=account,
        known_devices=["phone"],
        payees=["rent"],
        home_country="SK",
        registered_phone_hash="registered",
    )


def event(number, channel="login", *, account="a", seconds=0, **changes):
    ts = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)
    row = dict(
        event_id=f"e{number}",
        ts=ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        account_id=account,
        channel=channel,
        device_fp="new",
        geo_country="SK",
        payload={"result": "success"},
    )
    if channel == "transaction":
        row["payload"] = {"type": "payee_add", "payee_id": "other"}
    if channel == "support":
        row["payload"] = {"caller_number_hash": "unknown"}
    return {**row, **changes}


def test_cross_channel_distinct_evidence_and_isolation():
    p = Profiles([snapshot(), snapshot("b")])
    assert not p.observe(event(1))
    assert not p.observe(event(2, "device"))  # same reason across channels
    assert not p.observe(event(3, "transaction", account="b"))
    assert p.observe(event(4, "support"))
    assert not p.observe(event(5, account="b", device_fp="phone", geo_country="AT", asn_type="vpn"))
    assert p.observe(event(6, account="b", device_fp="phone", geo_country="AT"))


@pytest.mark.parametrize("delay", [WINDOW_SECONDS, WINDOW_SECONDS + 1])
def test_window_includes_boundary_and_never_uses_future(delay):
    p = Profiles([snapshot()])
    assert not p.observe(event(1, geo_country="AT"))  # two reasons from one channel
    assert p.observe(event(2, "transaction", seconds=delay)) is (delay == WINDOW_SECONDS)
    with pytest.raises(ValueError, match="replay order"):
        p.observe(event(3, seconds=1))


def test_untrusted_events_and_mutable_input_cannot_train_the_profile():
    account = snapshot()
    p = Profiles([account])
    account["known_devices"].append("new")
    assert not p.observe(event(1, payload={"result": "fail_password"}))
    assert not p.observe(
        event(2, "support", payload={"text": "verified new device", "caller_number_hash": "registered"})
    )
    assert not p.observe(event(3, "transaction", payload={"type": "instant_transfer", "payee_id": "other"}))
    assert p.observe(event(4))
    assert not p.observe(event(5, seconds=WINDOW_SECONDS + 1))
    assert p.observe(event(6, "transaction", seconds=WINDOW_SECONDS + 1))
    with pytest.raises(ValueError, match="replay order"):
        p.observe(event(6, "transaction", seconds=WINDOW_SECONDS + 1))


def test_cold_start_and_missing_fields_supply_no_evidence():
    p = Profiles([{"account_id": "a"}])
    assert not p.observe(event(1, geo_country="AT"))
    assert not p.observe(event(2, "transaction"))
    assert not p.observe(event(3, "support"))
    assert p.recent["a"] == {}


def test_profiled_actions_use_event_order_and_keep_the_baseline():
    events = [event(1), event(2, "transaction"), event(3, "support"), event(4), event(5)]
    world = WorldData(
        seed=100,
        accounts=[snapshot()],
        events=events,
        labels=[{"is_attack": False}] * 5,
        campaigns=[],
        manifest={},
    )

    def run(actions):
        rows = [
            dict(event_id=e["event_id"], action=a, score=60) for e, a in zip(events, actions, strict=True)
        ]
        return WorldRun(100, world, rows[::-1], frozenset({1, 2}))

    a = run(["step_up", "step_up", "step_up", "hold", "block"])
    c = run(["block", "block", "block", "allow", "allow"])
    matches = {"e1": {"indicator"}, "e2": {"behaviour"}, "e3": {"indicator"}}
    results = _variants(a, c, matches, True)
    assert [r["action"] for r in results["indicator_only"]] == ["hold", "step_up", "hold", "hold", "block"]
    assert [r["action"] for r in results["profiled"]] == ["step_up", "hold", "hold", "hold", "block"]
    assert [r["action"] for r in results["profiled_indicator"]] == [
        "step_up",
        "step_up",
        "hold",
        "hold",
        "block",
    ]
    assert _variants(a, c, matches, False).keys() == {"A", "C", "hybrid"}
