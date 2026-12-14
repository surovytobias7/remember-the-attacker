"""The detection slice: features, agents, guard, memory and the end-to-end run on seed 0.

No test calls live Meko or the Claude CLI: memory runs on FakeMeko and the model agent gets a
scripted runner.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from rta.cli import main
from rta.detect.agents import (
    MODEL,
    CaseView,
    ModelAgent,
    Observation,
    PatternMatch,
    make_agents,
    parse_envelope,
    rules_observation,
)
from rta.detect.features import Features, Signal, epoch, risk_of_weight
from rta.detect.feed import read_feed
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pipeline import Pipeline, action_for, score_case
from rta.detect.run import replay_world, run_world
from rta.detect.score import pooled_cutoff
from rta.memory import FakeMeko, open_gateway
from rta.world import TUNING_SEEDS, generate, write_world

ACCOUNTS = [
    {"account_id": "A1", "home_country": "AT", "registered_phone_hash": "ph-a1", "known_devices": ["fp-a1"]},
    {"account_id": "A2", "home_country": "AT", "registered_phone_hash": "ph-a2", "known_devices": ["fp-a2"]},
]


def event(n: int, channel: str, account: str = "A1", *, minute: int = 0, fp: str | None = "fp-a1", **payload):
    return {
        "event_id": f"ev-{n:05d}",
        "ts": f"2026-11-02T10:{minute:02d}:00Z",
        "channel": channel,
        "event_type": payload.get("type") or payload.get("action") or channel,
        "account_id": account,
        "session_id": "s-1",
        "device_fp": fp,
        "ip": "2001:db8::1",
        "asn": 64500,
        "asn_type": payload.pop("asn_type", "residential"),
        "geo_country": "AT",
        "geo_city": "Vienna",
        "ua_family": "Chrome",
        "os": "Linux",
        "payload": payload,
    }


def login(n, account="A1", *, minute=0, fp="fp-a1", result="success", method="password+sms", prompts=1):
    return event(n, "login", account, minute=minute, fp=fp, result=result, auth_method=method,
                 mfa_prompts_count=prompts, failed_attempts_last_hour=0, rtt_ms=40)  # fmt: skip


def names(signals: list[Signal]) -> set[str]:
    return {s.name for s in signals}


# ----- features -----------------------------------------------------------------------------------


def test_new_device_and_failed_login_burst():
    f = Features(ACCOUNTS)
    assert names(f.observe(login(1, fp="fp-new", method="password"))) >= {
        "new_device",
        "password_only_new_device",
    }
    assert not names(f.observe(login(2, fp="fp-new")))  # known from now on
    for n in range(3, 5):
        assert "failed_login_burst" not in names(f.observe(login(n, result="fail_password", minute=n)))
    assert "failed_login_burst" in names(f.observe(login(5, result="fail_password", minute=5)))


def test_credential_change_after_support_contact():
    f = Features(ACCOUNTS)
    call = event(1, "support", fp=None, medium="phone", intent="mfa_reset", caller_number_hash="ph-x",
                 kba_passed=True, transcript=["please"], agent_id="agent-1")  # fmt: skip
    assert names(f.observe(call)) == {"sensitive_support", "unregistered_caller"}
    reset = event(2, "device", minute=5, action="mfa_enroll", old_value_hash=None, new_value_hash=None)
    assert {"credential_change", "credential_after_support"} <= names(f.observe(reset))


def test_new_payee_then_large_transfer():
    f = Features(ACCOUNTS)
    add = event(1, "transaction", type="payee_add", payee_id="py-1", amount_eur=None)
    assert "new_payee" in names(f.observe(add))
    small = event(2, "transaction", minute=1, type="instant_transfer", payee_id="py-1", amount_eur=100.0)
    assert not names(f.observe(small))
    large = event(3, "transaction", minute=2, type="instant_transfer", payee_id="py-1", amount_eur=900.0)
    assert names(f.observe(large)) == {"large_transfer_new_payee"}


def test_cross_account_reuse_of_device_payee_and_caller():
    f = Features(ACCOUNTS)
    assert "device_reuse" in names(f.observe(login(1, "A2", fp="fp-a1")))  # A1's day-0 device
    f.observe(event(2, "transaction", "A1", type="payee_add", payee_id="py-m", amount_eur=None))
    assert "payee_reuse" in names(f.observe(event(3, "transaction", "A2", type="payee_add", payee_id="py-m",
                                                  amount_eur=None)))  # fmt: skip
    call = {"medium": "phone", "intent": "general", "caller_number_hash": "ph-z", "kba_passed": None}
    assert "caller_reuse" not in names(f.observe(event(4, "support", "A1", fp=None, **call)))
    assert "caller_reuse" in names(f.observe(event(5, "support", "A2", fp=None, **call)))


# ----- agents and the guard -----------------------------------------------------------------------


def view(*signal_names: str, channel: str = "login") -> CaseView:
    signals = tuple(Signal(n, channel, f"ev-{i:05d}", 0) for i, n in enumerate(signal_names, start=1))
    return CaseView("case-0001", channel, signals, {s.event_id: {"channel": channel} for s in signals})


def obs(channel: str, risk: int) -> Observation:
    return Observation(channel=channel, risk=risk)


def test_rules_observation_cites_its_events():
    o = rules_observation(view("new_device", "mfa_burst"))
    assert o.risk == 40  # weight 5: 100 * (1 - 0.9 ** 5) = 40.95
    assert o.evidence_ids == ("ev-00001", "ev-00002")
    assert rules_observation(view()).risk == 0


def test_risk_of_weight_grows_without_saturating():
    risks = [risk_of_weight(w) for w in range(0, 60)]
    assert risks[:5] == [0, 10, 19, 27, 34]
    assert risks == sorted(risks)
    assert risks[-1] < 100
    assert len(set(risks[:23])) == 23  # up to weight 22 (risk 90) every point of weight counts


def test_channels_and_patterns_combine_noisy_or():
    assert score_case([obs("login", 50), obs("device", 50)], []) == (75, True)
    assert score_case([obs("login", 40), obs("device", 0)], [])[0] == 40
    assert score_case([obs("login", 100), obs("device", 0)], [])[0] == 100
    indicator = PatternMatch("pattern-1", "indicator", ("ev-00001",))
    behaviour = PatternMatch("pattern-1", "behaviour", ("ev-00001",))
    # 1 - 0.6 * 0.9 ** 8 = 0.7417...; 1 - 0.6 * 0.9 ** 4 = 0.6063...
    assert score_case([obs("login", 40)], [indicator]) == (74, True)
    assert score_case([obs("login", 40)], [behaviour]) == (60, True)
    assert score_case([obs("login", 40)], [indicator, behaviour])[0] == 74  # the strongest match counts


def test_guard_needs_two_channels_or_a_confirmed_pattern():
    alone, ok = score_case([obs("login", 99), obs("device", 15)], [])
    assert (alone, ok) == (99, False)  # the guard never lowers a score
    assert action_for(alone, 72, guard_ok=ok, in_case=True) == "hold"  # a flag, but never a block
    assert action_for(60, 72, guard_ok=False, in_case=True) == "step_up"
    assert action_for(49, 72, guard_ok=False, in_case=True) == "allow"
    both, ok = score_case([obs("login", 45), obs("device", 30)], [])
    assert ok
    assert action_for(both, 60, guard_ok=ok, in_case=True) == "block"
    match = PatternMatch("pattern-1", "indicator", ("ev-00001",))
    single, ok = score_case([obs("login", 45)], [match])
    assert ok
    assert action_for(single, 72, guard_ok=ok, in_case=True) == "block"
    assert action_for(10, 60, guard_ok=False, in_case=False) == "allow"


def scripted(answer, model=MODEL):
    calls = []

    def runner(system, prompt, schema):
        calls.append(json.loads(prompt))
        return {"answer": answer, "model": model}

    return runner, calls


def test_model_agent_validates_its_answer():
    good = {"risk": 80, "signals": ["new_device"], "evidence_ids": ["ev-00001"], "rationale": "new phone"}
    runner, calls = scripted(good)
    agent = ModelAgent("login", runner)
    o = asyncio.run(agent.observe(view("new_device")))
    assert (o.source, o.risk, o.model) == ("model", 80, MODEL)
    assert calls[0]["signals"] == [{"name": "new_device", "event_id": "ev-00001"}]
    for bad, model in [
        ({**good, "evidence_ids": ["ev-99999"]}, MODEL),  # cites an event outside the case
        ({**good, "risk": 101}, MODEL),
        ({**good, "signals": ["made_up"]}, MODEL),
        (good, "claude-haiku-5-5"),  # answered by another model
        (None, MODEL),
    ]:
        runner, _ = scripted(bad, model)
        agent = ModelAgent("login", runner)
        o = asyncio.run(agent.observe(view("new_device")))
        assert o.source == "rules-fallback"
        assert agent.fallbacks == 1


def test_model_agent_makes_no_call_without_signals():
    runner, calls = scripted(None)
    o = asyncio.run(ModelAgent("support", runner).observe(view(channel="support")))
    assert o.risk == 0
    assert not calls


def test_answering_model_is_the_one_with_most_output_tokens():
    envelope = {
        "structured_output": {"risk": 1},
        "modelUsage": {"claude-haiku-5-5": {"outputTokens": 3}, MODEL: {"outputTokens": 120}},
    }
    assert parse_envelope(envelope) == {"answer": {"risk": 1}, "model": MODEL}
    assert parse_envelope({"is_error": True})["error"] == "cli_error"


# ----- the run on tuning seed 0 -------------------------------------------------------------------


@pytest.fixture(scope="module")
def world_dir(tmp_path_factory) -> Path:
    directory = tmp_path_factory.mktemp("world") / "seed-0"
    write_world(generate(0), directory)
    return directory


def run_pipeline(world_dir: Path, mode: MemoryMode, cutoff: int = 60, agents=None):
    accounts = [json.loads(line) for line in (world_dir / "accounts.jsonl").read_text("utf-8").splitlines()]
    events = [json.loads(line) for line in (world_dir / "events.jsonl").read_text("utf-8").splitlines()]
    fake = FakeMeko()
    gateways = {}
    if mode is not MemoryMode.OFF:
        from rta.config import Settings

        gateways = {n: open_gateway(Settings(), agent_id=f"rta-{n}", run_id="t", fake=fake)
                    for n in ("decider", "login", "device", "transaction", "support")}  # fmt: skip
    pipeline = Pipeline(accounts, agents or make_agents("rules"), SharedMemory(mode, gateways),
                        read_feed(world_dir / "campaigns.json"), run_id="t", cutoff=cutoff)  # fmt: skip
    return asyncio.run(pipeline.run(events)), fake, events


def test_feed_carries_only_ids_and_times_of_confirmed_wave_1_campaigns(world_dir):
    feed = read_feed(world_dir / "campaigns.json")
    campaigns = json.loads((world_dir / "campaigns.json").read_text("utf-8"))
    confirmed = [c for c in campaigns if c["analyst_confirmed"]]
    assert {c["wave"] for c in confirmed} == {1}
    assert sorted(item.event_ids for item in feed) == sorted(tuple(c["event_ids"]) for c in confirmed)
    assert [item.confirmed_at for item in feed] == sorted(epoch(c["confirmed_at"]) for c in confirmed)


def test_every_event_gets_one_explained_decision(world_dir):
    result, fake, events = run_pipeline(world_dir, MemoryMode.OFF)
    assert [d["event_id"] for d in result.decisions] == [
        e["event_id"] for e in sorted(events, key=lambda e: (e["ts"], e["event_id"]))
    ]
    known = {e["event_id"] for e in events}
    for d in result.decisions:
        assert 0 <= d["score"] <= 100
        assert isinstance(d["score"], int)
        assert d["action"] in ("allow", "step_up", "hold", "block")
        assert d["evidence_ids"]
        assert set(d["evidence_ids"]) <= known
    assert sum(d["agent_called"] for d in result.decisions) == len(result.traces) < len(events) / 5
    for t in result.traces:
        assert len(t["observations"]) == 4
        if t["action"] == "block":
            assert len(t["guard"]["independent_channels"]) >= 2 or t["guard"]["pattern_matches"]
    assert not fake.calls  # memory off: no Meko call at all


def test_a_failure_while_handling_an_event_ends_the_run(world_dir):
    class Failing:
        async def observe(self, view):
            raise RuntimeError("agent failed")

    agents = {**make_agents("rules"), "login": Failing()}

    async def run():  # seed 0 has more events than the bus holds: the replayer must not be left waiting
        accounts = [json.loads(x) for x in (world_dir / "accounts.jsonl").read_text("utf-8").splitlines()]
        events = [json.loads(x) for x in (world_dir / "events.jsonl").read_text("utf-8").splitlines()]
        pipeline = Pipeline(accounts, agents, SharedMemory(MemoryMode.OFF, {}),
                            read_feed(world_dir / "campaigns.json"), run_id="t")  # fmt: skip
        await asyncio.wait_for(pipeline.run(events), 30)

    with pytest.raises(RuntimeError, match="agent failed"):
        asyncio.run(run())


def test_run_world_refuses_live_meko(tmp_path, monkeypatch):
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    with pytest.raises(ValueError, match="FakeMeko only"):
        asyncio.run(run_world(0, tmp_path, memory="patterns"))
    asyncio.run(run_world(0, tmp_path, memory="off"))  # no memory, no Meko: allowed


# Every arm's shape as ``replay_world`` builds it: (memory, poisoning). B0 and A are memory off
# (they differ in their agents only), B signals, C patterns, D and D-naive patterns with poisoning.
ARM_SHAPES = {
    "B0/A": ("off", "none"),
    "B": ("signals", "none"),
    "C": ("patterns", "none"),
    "D": ("patterns", "governed"),
    "D-naive": ("patterns", "naive"),
}


def _state(result) -> dict:
    """Everything a replay leaves except the actions, which are the only thing the cutoff maps."""
    strip = [{k: v for k, v in t.items() if k != "action"} for t in result.traces]
    stats = {k: v for k, v in result.stats.items() if k not in ("cutoff", "poisoning")}
    if "poisoning" in result.stats:  # its targeted-action counts read the actions; the rest is state
        stats["poisoning"] = {k: v for k, v in result.stats["poisoning"].items() if k != "targeted_actions"}
    if "model" in stats:  # the model record's calls and answers; timings are wall-clock
        stats["model"] = {k: stats["model"][k] for k in ("views_asked", "fallbacks", "views", "answers")}
    return {
        "scores": [(d["event_id"], d["score"]) for d in result.decisions],
        "injected_scores": [(d["event_id"], d["score"]) for d in result.injected_decisions],
        "traces": strip,
        "stats": stats,
    }


@pytest.mark.parametrize("seed", TUNING_SEEDS)
@pytest.mark.parametrize("arm", ARM_SHAPES)
def test_state_does_not_depend_on_the_cutoff(arm, seed):
    # "One replay serves every cutoff": the protocol's test, for every arm on both tuning worlds,
    # with the rules agents (every arm's development shape, and B0's own).
    memory, poisoning = ARM_SHAPES[arm]
    low, high = (
        asyncio.run(replay_world(seed, memory=memory, poisoning=poisoning, cutoff=cut))[1] for cut in (20, 90)
    )
    assert [d["action"] for d in low.decisions] != [d["action"] for d in high.decisions]
    assert _state(low) == _state(high)


@pytest.mark.parametrize("seed", TUNING_SEEDS)
@pytest.mark.parametrize("arm", ARM_SHAPES)
def test_model_state_does_not_depend_on_the_cutoff(arm, seed):
    # The same with model agents (arms A-D's own), through the strict client and its parallel
    # prefetch as `rta run --agents model` runs them, the CLI replaced by tests/test_model_mode.py's
    # stand-in, which answers each case input the same way in both runs.
    from rta.detect.model_runs import replay_model
    from tests.test_model_mode import FakeCli, client

    memory, poisoning = ARM_SHAPES[arm]
    results = []
    for cut in (20, 90):
        made, _ = client(FakeCli(by_input=True), parallel=4, strict=True)
        results.append(
            asyncio.run(replay_model(seed, made, memory=memory, cutoff=cut, poisoning=poisoning))[1]
        )
    low, high = results
    assert low.stats["model"]["no_fallback"]
    assert low.stats["model"]["fallbacks"] == 0
    assert [d["action"] for d in low.decisions] != [d["action"] for d in high.decisions]
    assert _state(low) == _state(high)


def test_memory_learns_confirmed_patterns_and_keeps_text_out_of_meko(world_dir):
    result, fake, events = run_pipeline(world_dir, MemoryMode.PATTERNS)
    assert [item["pattern_id"] for item in result.stats["feed_items"]] == [
        "pattern-1",
        "pattern-2",
        "pattern-3",
    ]
    traces = result.traces
    assert any(m["pack"] == "patterns" for t in traces for m in t["memories_used"])
    assert any(p["how"] == "indicator" for t in traces for p in t["guard"]["pattern_matches"])
    assert all(t["turn_message_id"] for t in traces)
    # Nothing an untrusted caller wrote, and no account id, reaches Meko's text.
    transcripts = {line for e in events if e["channel"] == "support" for line in e["payload"]["transcript"]}
    accounts = {e["account_id"] for e in events}
    sent = json.dumps([args for _, args in fake.calls])
    assert not any(line in sent for line in transcripts)
    assert not any(f'"{a}"' in sent or f"{a}:" in sent for a in accounts)
    # A recalled pattern only counts when code verified it.
    recalled = [m for t in traces for m in t["memories_used"] if m["pack"] == "patterns"]
    verified = {m["pattern_id"] for m in recalled if m["verified"]}
    by_behaviour = {
        p["pattern_id"] for t in traces for p in t["guard"]["pattern_matches"] if p["how"] == "behaviour"
    }
    assert by_behaviour <= verified


def test_signals_mode_writes_signals_but_no_patterns(world_dir):
    result, fake, _ = run_pipeline(world_dir, MemoryMode.SIGNALS)
    tools = {tool for tool, _ in fake.calls}
    assert "memory_add" in tools
    assert "context_search" not in tools
    assert result.stats["memory_writes"] == sum(len(t["memories_written"]) for t in result.traces)


def test_model_mode_runs_through_the_same_pipeline(world_dir):
    answer = {"risk": 10, "signals": [], "evidence_ids": [], "rationale": "scripted"}
    runner, calls = scripted(answer)
    result, _, _ = run_pipeline(world_dir, MemoryMode.OFF, agents=make_agents("model", runner))
    sources = {o["source"] for t in result.traces for o in t["observations"]}
    assert "model" in sources
    assert "rules-fallback" not in sources
    assert calls
    prompts = json.dumps(calls)
    assert "transcript" not in prompts
    assert "caller_number_hash" not in prompts


def test_run_world_writes_outputs_and_refuses_other_seeds(tmp_path):
    result = asyncio.run(run_world(0, tmp_path, memory="off"))
    directory = Path(result["directory"])
    assert (directory / "decisions.jsonl").is_file()
    assert (directory / "trace.jsonl").is_file()
    # Only waves 1 and 2 are scored before the tuning freeze; the withheld wave is never scored.
    assert result["score"]["campaigns_by_wave"] == {"1": 5, "2": 6}
    summary = json.loads((directory / "summary.json").read_text("utf-8"))
    for part in (summary["score"], summary["at_smallest_cutoff_within_5pct"]):
        assert set(part["caught_before_by_wave"]) == {"1", "2"}
    assert not any(c.startswith("W3-") for c in summary["score"]["outcomes"])
    with pytest.raises(ValueError, match="tuning seeds"):
        asyncio.run(run_world(5, tmp_path))


def test_cli_run(tmp_path, capsys):
    assert main(["run", "--seed", "1", "--memory", "patterns", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "caught before completion: wave 1:" in out
    assert "wave 3" not in out
    assert main(["run", "--seed", "2", "--out", str(tmp_path)]) == 2  # burned: refused, never built
    assert "burned" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["run", "--seed", "23", "--out", str(tmp_path)])


def test_pooled_cutoff_holds_the_budget_over_both_cohorts():
    world = generate(0)
    victims = {c["victim_account_id"] for c in world.campaigns}
    labels = {label["event_id"]: label for label in world.labels}
    benign = sorted({e["account_id"] for e in world.events} - victims)

    def decisions(flagged: set[str]) -> list[dict]:
        return [
            {
                "event_id": e["event_id"],
                "account_id": e["account_id"],
                "action": "allow",
                "score": 50 if e["account_id"] in flagged and not labels[e["event_id"]]["is_attack"] else 0,
            }
            for e in world.events
        ]

    # 134 benign customers per world, 268 pooled: 5% allows 13 of them.
    few, many = decisions(set(benign[:6])), decisions(set(benign[:8]))
    assert pooled_cutoff([(world, few), (world, few)])["cutoff"] == 1  # 12 flagged at any cutoff
    fit = pooled_cutoff([(world, few), (world, many)])  # 14 flagged up to 50
    assert (fit["cutoff"], fit["benign_fp_customers"], fit["benign_cohort"]) == (51, 0, 268)


def test_cli_run_fits_the_cutoff_on_both_tuning_worlds(tmp_path, capsys):
    assert main(["run", "--memory", "off", "--fit", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    # The default cutoff and docs/detection.md's measured numbers.
    assert "fitted cutoff 72 (10 of 268 benign customers flagged, 3.7%)" in out
    assert "seed 0: caught before completion wave 1: 2/5, wave 2: 4/6; 7 false positives" in out
    assert "seed 1: caught before completion wave 1: 3/5, wave 2: 3/6; 3 false positives" in out
    assert "wave 3" not in out  # held out of the design during tuning


def test_cli_run_fit_takes_neither_seed_nor_cutoff(tmp_path, capsys):
    assert main(["run", "--fit", "--seed", "1", "--out", str(tmp_path)]) == 2
    assert main(["run", "--fit", "--cutoff", "60", "--out", str(tmp_path)]) == 2
    assert "neither --seed nor --cutoff" in capsys.readouterr().out


def test_cli_run_refuses_live_meko(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    assert main(["run", "--seed", "0", "--out", str(tmp_path)]) == 2
    assert "never called from the tests" in capsys.readouterr().out  # the live path (docs/live-runs.md)
