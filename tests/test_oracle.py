from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from rta.cli import main
from rta.world import WorldData, generate
from rta.world.oracle import (
    WEIGHTS,
    ArmResult,
    SeedReport,
    calibration_false_positives,
    check_seed,
    epoch_seconds,
    evaluate,
    gate,
    oracle_hits,
    prepare,
    rule_scores,
    rules_budget_to_match,
)


def account(account_id: str = "C1", devices: tuple[str, ...] = ("fp-home",)) -> dict[str, Any]:
    return {
        "account_id": account_id,
        "home_country": "SK",
        "home_city": "Bratislava",
        "mfa_method": "sms",
        "registered_phone_hash": "ph-own",
        "email_hash": "em-1",
        "known_devices": list(devices),
        "payees": [],
    }


def event(n: int, ts: str, channel: str, payload: dict[str, Any], **fields: Any) -> dict[str, Any]:
    base = {
        "event_id": f"ev-{n:05d}",
        "ts": ts,
        "channel": channel,
        "event_type": payload.get("action")
        or payload.get("type")
        or ("login" if channel == "login" else "support_contact"),
        "account_id": "C1",
        "session_id": None,
        "device_fp": None,
        "ip": None,
        "asn": None,
        "asn_type": None,
        "geo_country": None,
        "geo_city": None,
        "ua_family": None,
        "os": None,
        "payload": payload,
    }
    base.update(fields)
    return base


def login(
    n: int, ts: str, fp: str, session: str, auth: str = "password+sms", **fields: Any
) -> dict[str, Any]:
    payload = {
        "result": "success",
        "auth_method": auth,
        "mfa_prompts_count": 0,
        "failed_attempts_last_hour": 0,
        "rtt_ms": 50,
    }
    defaults = {
        "device_fp": fp,
        "session_id": session,
        "ip": "2001:db8::1",
        "asn": 64496,
        "asn_type": "residential",
        "geo_country": "SK",
        "geo_city": "Bratislava",
    }
    defaults.update(fields)
    return event(n, ts, "login", payload, **defaults)


def tiny_world(
    events: list[dict[str, Any]],
    campaigns: list[dict[str, Any]] | None = None,
    attack_ids: set[str] = frozenset(),
) -> WorldData:
    labels = [{"event_id": e["event_id"], "is_attack": e["event_id"] in attack_ids} for e in events]
    return WorldData(0, [account()], events, labels, campaigns or [], {})


def test_known_device_login_scores_nothing() -> None:
    w = tiny_world([login(1, "2026-11-02T08:00:00Z", "fp-home", "s-1")])
    assert rule_scores(w) == [0]


def test_signals_combine_within_the_window_and_expire() -> None:
    events = [
        login(1, "2026-11-02T08:00:00Z", "fp-new", "s-1", auth="password"),
        event(
            2,
            "2026-11-02T08:05:00Z",
            "transaction",
            {
                "type": "payee_add",
                "amount_eur": None,
                "payee_id": "py-x",
                "payee_is_new": True,
                "merchant_category": None,
                "country": "SK",
            },
            session_id="s-1",
        ),
        event(
            3,
            "2026-11-02T08:10:00Z",
            "transaction",
            {
                "type": "instant_transfer",
                "amount_eur": 900.0,
                "payee_id": "py-x",
                "payee_is_new": False,
                "merchant_category": None,
                "country": "SK",
            },
            session_id="s-1",
        ),
        login(4, "2026-11-05T08:00:00Z", "fp-new", "s-2"),  # three days later: the window has passed
    ]
    scores = rule_scores(tiny_world(events))
    new_device = WEIGHTS["new_device"] + WEIGHTS["password_only_new_device"]
    assert scores[0] == new_device
    assert scores[1] == new_device + WEIGHTS["new_payee"]
    assert scores[2] == new_device + WEIGHTS["new_payee"] + WEIGHTS["large_transfer_new_payee"]
    assert scores[3] == 0


def test_replayed_session_with_another_fingerprint_is_an_anomaly() -> None:
    events = [
        login(1, "2026-11-02T08:00:00Z", "fp-home", "s-1"),
        event(
            2,
            "2026-11-02T09:00:00Z",
            "device",
            {
                "action": "session_seen",
                "old_value_hash": None,
                "new_value_hash": None,
                "initiated_via": "web",
            },
            session_id="s-1",
            device_fp="fp-thief",
            asn_type="hosting",
            geo_country="NL",
        ),
    ]
    scores = rule_scores(tiny_world(events))
    assert scores[1] == WEIGHTS["session_anomaly"] + WEIGHTS["hosting_ip"] + WEIGHTS["foreign_geo"]


def test_sensitive_call_from_another_number() -> None:
    payload = {
        "medium": "phone",
        "intent": "mfa_reset",
        "kba_passed": True,
        "caller_number_hash": "ph-other",
        "agent_id": "agent-01",
        "transcript": [],
    }
    scores = rule_scores(tiny_world([event(1, "2026-11-02T10:00:00Z", "support", payload)]))
    assert scores == [WEIGHTS["sensitive_support"] + WEIGHTS["unregistered_caller"]]


def test_oracle_knows_infrastructure_only_after_confirmation() -> None:
    campaign = {
        "campaign_id": "W1-01",
        "wave": 1,
        "victim_account_id": "C9",
        "analyst_confirmed": True,
        "confirmed_at": "2026-11-03T00:00:00Z",
        "indicators": {
            "payee_ids": ["py-mule"],
            "device_fps": [],
            "ips": [],
            "caller_numbers": [],
            "scripts": ["mfa_reset:0"],
        },
    }
    payee = {
        "type": "payee_add",
        "amount_eur": None,
        "payee_id": "py-mule",
        "payee_is_new": True,
        "merchant_category": None,
        "country": "SK",
    }
    events = [
        event(1, "2026-11-02T12:00:00Z", "transaction", payee),
        event(2, "2026-11-04T12:00:00Z", "transaction", payee),
    ]
    assert oracle_hits(tiny_world(events, [campaign])) == [False, True]


def test_unconfirmed_campaigns_teach_the_oracle_nothing() -> None:
    campaign = {
        "campaign_id": "W1-02",
        "wave": 1,
        "victim_account_id": "C9",
        "analyst_confirmed": False,
        "confirmed_at": None,
        "indicators": {
            "payee_ids": ["py-mule"],
            "device_fps": [],
            "ips": [],
            "caller_numbers": [],
            "scripts": [],
        },
    }
    payee = {
        "type": "payee_add",
        "amount_eur": None,
        "payee_id": "py-mule",
        "payee_is_new": True,
        "merchant_category": None,
        "country": "SK",
    }
    assert oracle_hits(tiny_world([event(1, "2026-11-04T12:00:00Z", "transaction", payee)], [campaign])) == [
        False
    ]


def test_outcomes_split_before_at_and_missed() -> None:
    events = [login(i, f"2026-11-02T0{i}:00:00Z", "fp-home", f"s-{i}") for i in range(1, 4)]
    campaign = {
        "campaign_id": "W2-01",
        "wave": 2,
        "victim_account_id": "C1",
        "event_ids": ["ev-00001", "ev-00002", "ev-00003"],
        "completion": {"event_id": "ev-00002"},
    }
    w = tiny_world(events, [campaign], attack_ids={"ev-00001", "ev-00002", "ev-00003"})
    assert evaluate(w, [True, False, False]).outcomes == {"W2-01": "before"}
    assert evaluate(w, [False, True, True]).outcomes == {"W2-01": "at"}
    assert evaluate(w, [False, False, True]).outcomes == {"W2-01": "missed"}


def test_false_positives_count_the_benign_cohort_and_report_victims_apart() -> None:
    accounts = [account("C1"), account("C2"), account("C3")]
    events = [
        {**login(1, "2026-11-02T08:00:00Z", "fp-home", "s-1"), "account_id": "C1"},  # victim, ordinary
        {**login(2, "2026-11-02T09:00:00Z", "fp-home", "s-2"), "account_id": "C2"},  # cohort
        {**login(3, "2026-11-02T10:00:00Z", "fp-home", "s-3"), "account_id": "C1"},  # attack
    ]
    labels = [{"event_id": e["event_id"], "is_attack": e["event_id"] == "ev-00003"} for e in events]
    campaign = {
        "campaign_id": "W1-01",
        "wave": 1,
        "victim_account_id": "C1",
        "event_ids": ["ev-00003"],
        "completion": {"event_id": "ev-00003"},
    }
    result = evaluate(WorldData(0, accounts, events, labels, [campaign], {}), [True, True, True])
    assert result.cohort == 2  # C2 and C3; the victim C1 is outside the cohort
    assert result.fp_customers == 1
    assert result.victim_flags == 1


def _report(rules: int, oracle: int, rules_fp: int = 0, oracle_fp: int = 0) -> SeedReport:
    campaigns = [{"campaign_id": f"W2-{i:02d}", "wave": 2} for i in range(10)]
    w = WorldData(0, [], [], [], campaigns, {})

    def arm(caught: int, fp: int) -> ArmResult:
        outcomes = {c["campaign_id"]: "before" if i < caught else "missed" for i, c in enumerate(campaigns)}
        return ArmResult(outcomes, cohort=100, fp_customers=fp, fp_events=fp, victim_flags=0)

    return SeedReport(0, 1, arm(rules, rules_fp), arm(oracle, oracle_fp), w)


@pytest.mark.parametrize(
    ("rules", "oracle", "passed"),
    [(5, 7, True), (5, 6, False), (0, 1, True), (0, 0, False), (1, 2, True), (3, 4, False)],
)
def test_gate_needs_forty_percent_more_and_at_least_one(rules: int, oracle: int, passed: bool) -> None:
    assert gate([_report(rules, oracle)], 0.05)["passed"] is passed


def test_gate_holds_both_arms_to_the_budget() -> None:
    assert gate([_report(5, 9, rules_fp=5, oracle_fp=5)], 0.05)["passed"] is True
    over = gate([_report(5, 9, rules_fp=5, oracle_fp=6)], 0.05)
    assert over["passed"] is False
    assert over["oracle_within_budget"] is False
    assert gate([_report(5, 9, rules_fp=6, oracle_fp=6)], 0.05)["rules_within_budget"] is False


def test_oracle_flags_on_a_benign_collision_count_as_false_positives() -> None:
    """A genuine customer who happens to pay a remembered payee is a false alarm for the oracle."""
    campaign = {
        "campaign_id": "W1-01",
        "wave": 1,
        "victim_account_id": "C9",
        "analyst_confirmed": True,
        "confirmed_at": "2026-11-03T00:00:00Z",
        "event_ids": ["ev-00002"],
        "completion": {"event_id": "ev-00002"},
        "indicators": {
            "payee_ids": ["py-shared"],
            "device_fps": [],
            "ips": [],
            "caller_numbers": [],
            "scripts": [],
        },
    }
    payee = {
        "type": "payee_add",
        "amount_eur": None,
        "payee_id": "py-shared",
        "payee_is_new": True,
        "merchant_category": None,
        "country": "SK",
    }
    events = [
        event(1, "2026-11-04T12:00:00Z", "transaction", payee),  # C1, a genuine customer
        {**event(2, "2026-11-02T12:00:00Z", "transaction", payee), "account_id": "C9"},  # the attack
    ]
    w = tiny_world(events, [campaign], attack_ids={"ev-00002"})
    hits = oracle_hits(w)
    assert hits == [True, False]  # the attack itself came before the confirmation
    assert evaluate(w, hits).fp_customers == 1


def test_rules_budget_to_match() -> None:
    rows = [
        {"fp_budget": 0.01, "rules_caught_before": 0, "oracle_caught_before": 5},
        {"fp_budget": 0.05, "rules_caught_before": 2, "oracle_caught_before": 6},
        {"fp_budget": 0.10, "rules_caught_before": 6, "oracle_caught_before": 8},
    ]
    assert rules_budget_to_match(rows, 6) == 0.10
    assert rules_budget_to_match(rows, 2) == 0.05
    assert rules_budget_to_match(rows, 7) is None


def test_calibration_never_looks_past_wave_2() -> None:
    prepared = prepare(generate(0))
    before = check_seed(prepared, 0.05).threshold
    # Push every score after the calibration slice to the maximum: the threshold must not move.
    late = [epoch_seconds(e["ts"]) >= prepared.calibration_end for e in prepared.world.events]
    noisy = replace(
        prepared, scores=[99 if is_late else s for s, is_late in zip(prepared.scores, late, strict=True)]
    )
    assert check_seed(noisy, 0.05).threshold == before


@pytest.mark.parametrize("budget", [0.05, 0.15])
def test_calibration_ignores_whom_later_campaigns_target(budget: float) -> None:
    """Moving a wave-2 campaign to another victim changes nothing before wave 2, so the threshold
    must not move: the calibration cohort may not depend on future labels."""
    prepared = prepare(generate(0))
    before = check_seed(prepared, budget).threshold
    victims = {c["victim_account_id"] for c in prepared.world.campaigns}
    others = [a["account_id"] for a in prepared.world.accounts if a["account_id"] not in victims]
    later = [c for c in prepared.world.campaigns if c["wave"] >= 2]
    for campaign, account_id in zip(later, others[:: len(others) // len(later)], strict=False):
        campaigns = [
            {**c, "victim_account_id": account_id} if c is campaign else c for c in prepared.world.campaigns
        ]
        moved = replace(prepared, world=replace(prepared.world, campaigns=campaigns))
        assert check_seed(moved, budget).threshold == before


def test_threshold_respects_the_scaled_budget_on_the_calibration_slice() -> None:
    prepared = prepare(generate(0))
    report = check_seed(prepared, 0.05)
    flagged, cohort = calibration_false_positives(
        prepared.world, [s >= report.threshold for s in prepared.scores], prepared.calibration_end
    )
    assert flagged <= 0.05 * prepared.calibration_share * cohort
    # The oracle only adds flags, so it never catches fewer campaigns.
    for wave in (1, 2, 3):
        assert report.oracle.caught_before(prepared.world, wave) >= report.rules.caught_before(
            prepared.world, wave
        )


def test_cli_oracle_reports_and_refuses_reported_seeds(capsys: pytest.CaptureFixture[str], tmp_path) -> None:
    code = main(["world", "oracle", "--seeds", "0", "--json", str(tmp_path / "oracle.json")])
    out = capsys.readouterr().out
    assert code in (0, 1)
    assert "Gate (wave 2" in out
    assert "Budget sweep" in out
    assert (tmp_path / "oracle.json").is_file()
    assert main(["world", "oracle", "--seeds", "0-3"]) == 2
    assert "tuning freeze" in capsys.readouterr().out


def test_cli_generate_writes_files(capsys: pytest.CaptureFixture[str], tmp_path) -> None:
    assert main(["world", "generate", "--seeds", "1", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "seed-1" / "events.jsonl").is_file()
    assert "seed 1:" in capsys.readouterr().out


def test_cli_generate_refuses_before_writing_anything(tmp_path) -> None:
    assert main(["world", "generate", "--seeds", "0-3", "--out", str(tmp_path)]) == 2
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("bad", ["x", "1-", "", "119-100", "0,119-100"])
def test_cli_rejects_bad_seed_lists(bad: str) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["world", "oracle", "--seeds", bad])
    assert exit_info.value.code == 2
