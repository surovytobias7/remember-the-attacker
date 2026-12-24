"""Asking instead of blocking when only an exact match speaks (rta.detect.ask_first,
docs/ask-on-exact-match.md): the rule on small cases, and that it is off everywhere. FakeMeko only."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

from rta.detect.agents import PatternMatch, make_agents
from rta.detect.ask_first import IMPLIED, NO_WATCH, VARIANT, WEIGHT_4, AskFirst, AskRule, own_signals
from rta.detect.extra_word import attach_extra_word
from rta.detect.features import WEIGHTS
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pipeline import Case, Pipeline
from rta.detect.run import replay_world
from rta.detect.shared_identifiers import MemoryShelf, attach_identifiers
from rta.detect.stress import replay
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.world import generate

ACCOUNTS = [
    {"account_id": "A1", "home_country": "AT", "registered_phone_hash": "ph-1", "known_devices": ["fp-1"]},
    {"account_id": "A2", "home_country": "AT", "registered_phone_hash": "ph-2", "known_devices": ["fp-bad"]},
]
REMEMBERED = {
    ("device", "fp-bad"): "pattern-1",
    ("payee", "py-bad"): "pattern-1",
    ("ip", "ip-bad"): "pattern-2",
    ("caller", "ph-bad"): "pattern-2",
}


def event(n: int, channel: str, *, fp: str = "fp-1", ip: str = "ip-1", asn: str = "residential", **payload):
    return {
        "event_id": f"ev-{n:05d}", "ts": f"2026-11-02T10:{n:02d}:00Z", "channel": channel,
        "event_type": payload.get("type") or payload.get("action") or channel, "account_id": "A1",
        "session_id": "s-1", "device_fp": fp, "ip": ip, "asn": 64500, "asn_type": asn, "geo_country": "AT",
        "geo_city": "Vienna", "ua_family": "Chrome", "os": "Linux", "payload": payload,
    }  # fmt: skip


def login(n: int, fp: str = "fp-bad", method: str = "password+sms", **envelope):
    return event(n, "login", fp=fp, result="success", auth_method=method, mfa_prompts_count=1, **envelope)


def device(n: int, action: str, fp: str = "fp-bad"):
    return event(n, "device", fp=fp, action=action, new_value_hash="new")


def money(n: int, kind: str, payee: str | None, eur: float | None = None, fp: str = "fp-bad"):
    return event(n, "transaction", fp=fp, type=kind, payee_id=payee, amount_eur=eur)


def run(
    events: list[dict[str, Any]], rule: AskRule | None, *, extra_word: bool = False
) -> tuple[list[str], list[dict[str, Any]]]:
    """The actions and the traces."""
    gateway = MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id="rta-decider", run_id="ask")
    memory = SharedMemory(MemoryMode.PATTERNS, {"decider": gateway}, _indicators=dict(REMEMBERED))
    if extra_word:
        attach_extra_word(memory)
    ask = AskFirst(rule) if rule else None
    pipeline = Pipeline(ACCOUNTS, make_agents("rules"), memory, [], run_id="ask", ask=ask)
    result = asyncio.run(pipeline.run(events))
    return [d["action"] for d in result.decisions], result.traces


SHARED_PHONE = [
    login(1),
    device(2, "new_device_seen"),
]  # 71, then 76, as docs/shared-identifier-stress.md says


def test_a_remembered_device_alone_is_a_question_not_a_block():
    today, plain = run(SHARED_PHONE, None)
    asked, traces = run(SHARED_PHONE, VARIANT)
    assert (today, asked) == (["step_up", "block"], ["step_up", "step_up"])
    assert [t["score"] for t in plain] == [t["score"] for t in traces] == [71, 76]
    assert all("ask_first" not in t for t in plain)
    last = traces[-1]["ask_first"]
    assert last["asked_at"] == "ev-00002"
    assert (last["own_signals"], last["identifiers"], last["as_today_because"]) == ([], ["device"], None)


def test_the_question_stands_for_events_without_a_new_sign():
    quiet = money(3, "card_payment", None, 5.0)
    assert run([*SHARED_PHONE, quiet], None)[0][-1] == "block"
    assert run([*SHARED_PHONE, quiet], VARIANT)[0][-1] == "step_up"


def test_a_new_own_sign_after_the_question_ends_it():
    later = [*SHARED_PHONE, money(3, "payee_add", "py-new"), money(4, "card_payment", None, 5.0)]
    actions, traces = run(later, VARIANT)
    assert actions == ["step_up", "step_up", "block", "block"]
    assert traces[-1]["ask_first"]["as_today_because"] == "new sign after the question"
    assert run(later, NO_WATCH)[0] == ["step_up"] * 4


def test_a_second_remembered_identifier_ends_it():
    actions, traces = run([*SHARED_PHONE, money(3, "payee_add", "py-bad")], NO_WATCH)
    assert actions[-1] == "block"
    assert traces[-1]["ask_first"]["as_today_because"] == "second identifier"
    assert traces[-1]["ask_first"]["own_signals"] == []  # the mule account already says "new payee"


def test_two_channels_of_the_customer_s_own_are_enough():
    """A password-only login on a new device and two changes there, then the remembered payee."""
    own = [
        login(1, fp="fp-new", method="password"),  # login: weight 4
        device(2, "password_change", fp="fp-new"),
        device(3, "email_change", fp="fp-new"),  # device: weight 4
    ]
    actions, traces = run([*own, money(4, "payee_add", "py-bad", fp="fp-new")], VARIANT)
    assert actions[-1] == "block"
    # Two channels of 34 and the reused payee stay below the cutoff without the match: point 3 decides.
    assert traces[-1]["ask_first"]["score_without_the_match"] < 72
    assert traces[-1]["ask_first"]["as_today_because"] == "own signs"


def test_one_channel_is_enough_only_for_the_second_variant():
    one = [login(1, fp="fp-new", method="password"), money(2, "payee_add", "py-bad", fp="fp-new")]
    assert run(one, None)[0][-1] == "block"
    assert run(one, VARIANT)[0][-1] == "step_up"
    assert run(one, WEIGHT_4)[0][-1] == "block"


def test_what_the_rules_flag_alone_stays_flagged():
    own = [
        login(1, fp="fp-new", method="password", asn="hosting", ip="ip-2"),
        device(2, "password_change", fp="fp-new"),
        device(3, "phone_change", fp="fp-new"),
        money(4, "payee_add", "py-new", fp="fp-new"),
        money(5, "sepa_transfer", "py-new", 900.0, fp="fp-new"),
        money(6, "limit_change", None, fp="fp-new"),
    ]
    assert run(own, None)[0][-1] == "block"
    met = [*own, money(7, "payee_add", "py-bad", fp="fp-new")]
    actions, traces = run(met, VARIANT)
    assert actions[-1] == "block"
    assert traces[-1]["ask_first"]["score_without_the_match"] >= 72
    assert traces[-1]["ask_first"]["as_today_because"] == "score without the match"


def test_a_verified_behaviour_match_ends_it():
    pipeline_case = Case("case-0001", "A1", 0, 0, score=80)
    memory = SharedMemory(MemoryMode.OFF, _indicators=dict(REMEMBERED))
    ask = AskFirst()
    events = {"ev-00001": login(1)}
    features = Pipeline(ACCOUNTS, {}, memory, [], run_id="x").features
    window = features.observe(events["ev-00001"])

    def review(verified: list[PatternMatch]) -> str | None:
        return ask.review(pipeline_case, events["ev-00001"], window, verified, [], cutoff=72, memory=memory,
                          features=features, events=events)["as_today_because"]  # fmt: skip

    assert review([]) is None
    assert ask.action("block", pipeline_case) == ask.action("hold", pipeline_case) == "step_up"
    assert ask.action("allow", pipeline_case) == "allow"
    assert review([PatternMatch("pattern-2", "behaviour", ("ev-00001",))]) == "behaviour match"
    assert ask.action("block", pipeline_case) == "block"
    assert review([]) == "behaviour match"  # for the rest of the case


def test_the_table_is_the_page_s():
    page = (Path(__file__).parents[1] / "docs" / "ask-on-exact-match.md").read_text("utf-8")
    words = {
        "the device is new to the customer": "new_device",
        "another customer has used it": "device_reuse",
        "a new payee was added": "new_payee",
        "another customer has added it": "payee_reuse",
        "the address belongs to a hosting provider": "hosting_ip",
        "it is outside the home country": "foreign_geo",
        "the number is not the customer's": "unregistered_caller",
        "it was heard about another customer": "caller_reuse",
    }
    for name, kind in {
        "Device": "device",
        "Mule account": "payee",
        "Server": "ip",
        "Phone number": "caller",
    }.items():
        (cell,) = re.findall(rf"^\| {name} \| (.*) \|$", page, re.M)
        assert {words[part] for part in cell.split("; ")} == IMPLIED[kind]
    assert set(IMPLIED) == {kind for kind, _ in REMEMBERED}
    assert set().union(*IMPLIED.values()) <= set(WEIGHTS)


def test_a_remembered_number_says_that_it_is_not_the_customer_s():
    call = event(1, "support", medium="phone", intent="mfa_reset", caller_number_hash="ph-bad",
                 kba_passed=True, transcript=["please"], agent_id="agent-1")  # fmt: skip
    _, traces = run([call], VARIANT)
    assert traces[-1]["ask_first"]["identifiers"] == ["caller"]
    assert traces[-1]["ask_first"]["own_signals"] == ["sensitive_support"]


def test_only_an_identifier_that_the_case_matched_explains_a_sign():
    """The server is remembered, but it was confirmed after the case used it: it never was a match."""
    memory = SharedMemory(MemoryMode.OFF, _indicators=dict(REMEMBERED))
    features = Pipeline(ACCOUNTS, {}, memory, [], run_id="x").features
    events = {"ev-00001": login(1, fp="fp-1", ip="ip-bad", asn="hosting")}
    window = features.observe(events["ev-00001"])
    assert [s.name for s in own_signals(window, events, {("device", "fp-bad")}, frozenset())] == [
        "hosting_ip"
    ]
    assert own_signals(window, events, {("ip", "ip-bad")}, frozenset()) == []


def test_the_trace_is_its_own_beside_the_extra_word():
    (_, plain), (_, both) = run(SHARED_PHONE, VARIANT), run(SHARED_PHONE, VARIANT, extra_word=True)
    assert [t["ask_first"] for t in plain] == [t["ask_first"] for t in both]
    assert both[-1]["ask_first"]["asked_at"] == "ev-00002"


@pytest.mark.parametrize(
    ("memory", "sha"),
    [
        ("off", "be12654a25f573710a86484490f0a4ee6d1394044e871b38c39bc9af1f12b6a9"),
        ("patterns", "d57bef7335ce04434c2ae05d6e7336e066bd63ee8e8fe0ec6d0212ebe6ed2164"),
    ],
)
def test_without_the_variant_a_run_is_what_it_was_before(memory, sha):
    """The hash of world 100's decisions, traces and statistics, taken on main before the variant existed."""
    _, result = asyncio.run(replay_world(100, memory=memory))
    text = json.dumps([result.decisions, result.traces, result.stats], sort_keys=True)
    assert hashlib.sha256(text.encode()).hexdigest() == sha


@pytest.mark.parametrize("rule", [VARIANT, NO_WATCH, WEIGHT_4])
def test_it_only_turns_flags_into_questions(rule):
    world = generate(105)
    today = asyncio.run(replay(world, "patterns", "ask"))
    asked = asyncio.run(replay(world, "patterns", "ask", AskFirst(rule)))
    changed = 0
    for a, b in zip(today.decisions, asked.decisions, strict=True):
        assert {**a, "action": None} == {**b, "action": None}
        if a["action"] != b["action"]:
            changed += 1
            assert a["action"] in ("hold", "block")
            assert b["action"] == "step_up"
    assert changed
    assert today.stats == asked.stats
    for a, b in zip(today.traces, asked.traces, strict=True):
        assert {k: v for k, v in b.items() if k not in ("ask_first", "action")} == {
            k: v for k, v in a.items() if k != "action"
        }


def test_shared_identifiers_are_refused_beside_it():
    gateway = MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id="rta-decider", run_id="ask")
    memory = SharedMemory(MemoryMode.PATTERNS, {"decider": gateway})
    early = Pipeline(ACCOUNTS, make_agents("rules"), memory, [], run_id="ask", ask=AskFirst())
    attach_identifiers(memory, MemoryShelf(), "world", b"k" * 32)
    with pytest.raises(ValueError, match="does not go together with the shared identifiers"):
        Pipeline(ACCOUNTS, make_agents("rules"), memory, [], run_id="ask", ask=AskFirst())
    with pytest.raises(ValueError, match="does not go together with the shared identifiers"):
        asyncio.run(
            early.run([login(1, fp="fp-new", method="password")])
        )  # also when they are turned on after the pipeline was made


def test_no_sign_alone_weighs_4():
    assert max(WEIGHTS.values()) == 3


def test_without_memory_it_does_nothing():
    world = generate(105)
    plain = asyncio.run(replay(world, "off", "ask"))
    asked = asyncio.run(replay(world, "off", "ask", AskFirst()))
    assert plain.decisions == asked.decisions
