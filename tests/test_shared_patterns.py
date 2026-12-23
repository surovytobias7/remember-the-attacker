"""Signed patterns that a detector takes from the memory it recalls (``rta.detect.shared_patterns``)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from rta.config import load
from rta.detect import shared_patterns
from rta.detect.agents import make_agents
from rta.detect.behaviour import Step, verified
from rta.detect.features import behaviour, epoch
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.noreuse import CUTOFF, World, read_world
from rta.detect.pattern_cards import attach_cards
from rta.detect.pipeline import Pipeline, RunResult
from rta.detect.retrieval_gaps import attach_gaps
from rta.detect.run import AGENT_NAMES
from rta.detect.shared_patterns import PatternKeySettings, SharedPatterns, attach_shared, canonical
from rta.memory import FakeMeko, MemoryGateway, MemoryHit
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.gateway import Datapacks

KEY = b"a key only our detectors hold, 1"
OTHER_KEY = b"a key of somebody else entirely!"
SEED = 100
PATTERNS = str(FAKE_DATAPACKS.patterns)
ELSEWHERE = Datapacks(FAKE_DATAPACKS.signals, UUID("00000000-0000-4000-8000-0000000000fb"))


@pytest.fixture(scope="module")
def world() -> World:
    """A development world whose returning attackers reuse no identifier, up to wave 3."""
    return read_world(SEED)


def handover(world: World) -> int:
    return max(item.confirmed_at for item in feed_from_campaigns(world.truth.campaigns))


def detector(
    fake: FakeMeko, run_id: str, key: bytes | None, datapacks: Datapacks = FAKE_DATAPACKS
) -> SharedMemory:
    gateways = {
        name: MemoryGateway(fake, datapacks, agent_id=f"rta-{name}", run_id=run_id) for name in AGENT_NAMES
    }
    memory = SharedMemory(MemoryMode.PATTERNS, gateways)
    if key is not None:
        attach_shared(memory, key)
    return memory


def replay(
    world: World, memory: SharedMemory, run_id: str, events: list[dict[str, Any]], feed: Any
) -> RunResult:
    accounts, events = json.loads(json.dumps([world.accounts, events]))
    pipeline = Pipeline(accounts, make_agents("rules"), memory, feed, run_id=run_id, cutoff=CUTOFF)
    return asyncio.run(pipeline.run(events))


def first(
    world: World, fake: FakeMeko, key: bytes | None = KEY, datapacks: Datapacks = FAKE_DATAPACKS
) -> SharedMemory:
    """Detector 1: everything up to its last analyst confirmation."""
    memory = detector(fake, "one", key, datapacks)
    events = [e for e in world.events if epoch(e["ts"]) <= handover(world)]
    replay(world, memory, "one", events, feed_from_campaigns(world.truth.campaigns))
    assert len(memory.patterns) == 3
    return memory


def second(world: World, fake: FakeMeko, key: bytes | None = KEY) -> RunResult:
    """Detector 2: starts empty after it, on the same datapacks."""
    return second_on(world, detector(fake, "two", key), "two")


def second_on(world: World, memory: SharedMemory, run_id: str) -> RunResult:
    events = [e for e in world.events if epoch(e["ts"]) > handover(world)]
    return replay(world, memory, run_id, events, [])


def pattern_rows(fake: FakeMeko, datapack: str = PATTERNS) -> dict[str, Any]:
    return fake.memories[datapack]


def recalled(result: RunResult) -> list[dict[str, Any]]:
    return [m for line in result.traces for m in line["memories_used"] if m["pack"] == "patterns"]


def counted(result: RunResult) -> set[str]:
    """The patterns that any decision counted."""
    return {p["pattern_id"] for line in result.traces for p in line["guard"]["pattern_matches"]}


# ----- the mode ------------------------------------------------------------------------------------


def test_a_second_detector_uses_what_the_first_one_learned(world: World) -> None:
    today, shared = FakeMeko(), FakeMeko()
    first(world, today, key=None)
    first(world, shared)
    without, with_rebuild = second(world, today, key=None), second(world, shared)
    assert recalled(without)
    assert not counted(without)
    assert {m["pattern_id"] for m in recalled(without)} == {None}
    assert counted(with_rebuild)
    assert all(p.startswith("one/pattern-") for p in counted(with_rebuild))
    assert sum(d["score"] >= CUTOFF for d in with_rebuild.decisions) > sum(
        d["score"] >= CUTOFF for d in without.decisions
    )
    accepted = [m for m in recalled(with_rebuild) if m["verified"]]
    assert accepted
    assert all(m["confirmed_by"]["run"] == "one" for m in accepted)
    assert {m["confirmed_by"]["agent"] for m in accepted} == {"rta-decider"}


def test_the_rebuilt_patterns_are_the_learned_ones(world: World) -> None:
    fake = FakeMeko()
    one = first(world, fake)
    reader = SharedPatterns(PATTERNS, "two", "rta-decider", KEY)
    for row, learned in zip(pattern_rows(fake).values(), one.patterns.values(), strict=True):
        hit = MemoryHit(row.id, row.text, 0.5, row.metadata, "memory")
        pattern, note = reader.rebuild(hit, {})
        assert pattern is not None
        assert pattern.pattern_id == f"one/{learned.pattern_id}"
        assert pattern.signals == learned.signals
        assert not pattern.indicators
        assert not pattern.event_ids
        assert [(s.channel, s.signals, s.t) for s in pattern.steps] == [
            (s.channel, s.signals, s.t - learned.steps[0].t) for s in learned.steps
        ]
        assert ("rejected" in note) == (not verified(learned.steps))


@pytest.mark.parametrize("seed", [100, 105])
def test_one_detector_decides_the_same_with_the_mode_on(seed: int) -> None:
    world = read_world(seed)
    runs = []
    for key in (None, KEY):
        memory = detector(FakeMeko(), "one", key)
        runs.append(replay(world, memory, "one", world.events, feed_from_campaigns(world.truth.campaigns)))
    off, on = runs
    assert counted(off)
    assert off.decisions == on.decisions
    assert off.stats == on.stats
    for line in on.traces:
        for used in line["memories_used"]:
            used.pop("confirmed_by", None)
            assert used.pop("rejected", "too_few_steps") == "too_few_steps"
    assert off.traces == on.traces


def test_without_the_mode_a_pattern_is_written_as_before(world: World) -> None:
    fake = FakeMeko()
    memory = first(world, fake, key=None)
    assert memory.shared is None
    for row in pattern_rows(fake).values():
        assert row.metadata.keys() == {"pattern_id", "signals", "steps", "rta_key"}


def test_the_key_and_the_identifiers_never_leave_the_detector(world: World) -> None:
    fake = FakeMeko()
    memory = first(world, fake)
    result = second(world, fake)
    everything = json.dumps([fake.calls, result.decisions, result.traces, result.stats]) + repr(memory.shared)
    assert '"signed"' in everything.replace("\\", "")
    for secret in (KEY.decode(), KEY.hex()):
        assert secret not in everything
    sent = json.dumps(fake.calls)
    identifiers = {value for p in memory.patterns.values() for _, value in p.indicators}
    assert identifiers
    assert not [value for value in identifiers if value in sent]


def test_a_detector_that_learns_too_keeps_the_patterns_apart(world: World) -> None:
    """Both detectors have a ``pattern-1``. A case that follows both counts both."""
    fake = FakeMeko()
    first(world, fake)
    feed = feed_from_campaigns(world.truth.campaigns)
    result = replay(world, detector(fake, "two", KEY), "two", world.events, feed)
    together = [{p["pattern_id"] for p in line["guard"]["pattern_matches"]} for line in result.traces]
    assert any({"pattern-1", "one/pattern-1"} <= ids for ids in together)


def test_a_restarted_detector_does_not_mistake_an_old_pattern_for_its_new_one() -> None:
    writer = SharedPatterns(PATTERNS, "same-run", "rta-decider", KEY)
    text, metadata = "old", CONTENT
    hit = MemoryHit("m", text, 1.0, writer.sign("confirmed-1", text, metadata), "memory")
    restarted = SharedPatterns(PATTERNS, "same-run", "rta-decider", KEY)
    steps = tuple(Step(c, frozenset(s), 1000 + t, "e") for c, s, t in CONTENT["steps"])
    same = SimpleNamespace(steps=steps)
    other = SimpleNamespace(steps=steps[:2])
    ids = [
        restarted.rebuild(hit, own)[0].pattern_id for own in ({}, {"pattern-1": other}, {"pattern-1": same})
    ]  # type: ignore[union-attr, dict-item]
    assert ids == ["same-run/pattern-1", "same-run/pattern-1", "pattern-1"]


# ----- planted, changed and replayed patterns -----------------------------------------------------


def genuine_behaviour(world: World) -> tuple[str, list[list[Any]]]:
    """The genuine customer after the handover who comes closest to being flagged, and their steps: what an
    attacker who wants a false alarm would plant."""
    memory = detector(FakeMeko(), "look", None)
    result = second_on(world, memory, "look")
    victims = {c["victim_account_id"] for c in world.truth.campaigns}
    genuine = {a["account_id"] for a in world.truth.accounts} - victims
    top: dict[str, int] = {}
    for d in result.decisions:
        top[d["account_id"]] = max(top.get(d["account_id"], 0), d["score"])
    cases = {d["case_id"]: d["account_id"] for d in result.decisions if d["case_id"]}
    able = [
        (top[account], case_id)
        for case_id, account in cases.items()
        if account in genuine and top[account] < CUTOFF and verified(memory.ledger.steps_of(case_id))
    ]
    _, case_id = max(able)
    steps = memory.ledger.steps_of(case_id)
    return cases[case_id], [[s.channel, sorted(s.signals), s.t - steps[0].t] for s in steps]


async def plant(fake: FakeMeko, text: str, metadata: Mapping[str, Any], datapacks: Datapacks) -> None:
    """Any agent of the account can write any memory."""
    gateway = MemoryGateway(fake, datapacks, agent_id="somebody", run_id="planted")
    await gateway.write_pattern(f"plant:{len(fake.calls)}", text, metadata)


@pytest.mark.parametrize("key", [None, OTHER_KEY, KEY], ids=["unsigned", "another-key", "our-key"])
def test_a_planted_pattern_counts_only_with_our_key(world: World, key: bytes | None) -> None:
    """The same planted pattern, a genuine customer's behaviour, three times. The last case is the control:
    it gets the customer flagged, so what stops the first two is the signature."""
    fake = FakeMeko()
    customer, steps = genuine_behaviour(world)
    content = {
        "pattern_id": "pattern-9",
        "signals": sorted({n for _, s, _ in steps for n in s}),
        "steps": steps,
    }
    text = "confirmed account takeover pattern: " + behaviour(content["signals"])
    if key is not None:
        content = SharedPatterns(PATTERNS, "planted", "rta-decider", key).sign("confirmed-1", text, content)
    asyncio.run(plant(fake, text, content, FAKE_DATAPACKS))
    result = second(world, fake)
    seen = recalled(result)
    assert seen
    flagged = {d["account_id"] for d in result.decisions if d["score"] >= CUTOFF}
    assert (customer in flagged) == (key == KEY)
    if key == KEY:
        assert counted(result) == {"planted/pattern-9"}
        return
    assert {m["rejected"] for m in seen} == {"unsigned" if key is None else "bad_signature"}
    assert {(m["pattern_id"], m["verified"]) for m in seen} == {(None, False)}
    assert not counted(result)
    # ... and nothing is decided otherwise than with an empty patterns datapack.
    assert result.decisions == second(world, FakeMeko()).decisions


def test_a_planted_pattern_beside_the_genuine_ones_does_not_stop_them(world: World) -> None:
    fake = FakeMeko()
    first(world, fake)
    _, steps = genuine_behaviour(world)
    content = {
        "pattern_id": "pattern-9",
        "signals": sorted({n for _, s, _ in steps for n in s}),
        "steps": steps,
    }
    text = "confirmed account takeover pattern: " + behaviour(content["signals"])
    signed = SharedPatterns(PATTERNS, "planted", "rta-decider", OTHER_KEY).sign("confirmed-1", text, content)
    asyncio.run(plant(fake, text, signed, FAKE_DATAPACKS))
    result = second(world, fake)
    together = [
        [m.get("rejected") for m in line["memories_used"] if m["pack"] == "patterns"]
        for line in result.traces
    ]
    assert any("bad_signature" in search and None in search for search in together)
    assert counted(result)
    assert all(p.startswith("one/pattern-") for p in counted(result))
    assert {m["verified"] for m in recalled(result) if m.get("rejected")} == {False}


def test_a_pattern_copied_into_another_datapack_is_rejected(world: World) -> None:
    fake = FakeMeko()
    first(world, fake, datapacks=ELSEWHERE)  # genuine, signed with our key, for another datapack
    rows = list(pattern_rows(fake, str(ELSEWHERE.patterns)).values())
    for row in rows:
        asyncio.run(plant(fake, row.text, row.metadata, FAKE_DATAPACKS))
    result = second(world, fake)
    assert {m["rejected"] for m in recalled(result)} == {"other_datapack"}
    assert not counted(result)


def test_an_overwritten_text_is_rejected(world: World) -> None:
    """``memory_update`` replaces the text of any agent's memory and leaves its metadata."""
    fake = FakeMeko()
    first(world, fake)
    for row in pattern_rows(fake).values():
        row.text += " "
    result = second(world, fake)
    assert {m["rejected"] for m in recalled(result)} == {"text_changed"}
    assert not counted(result)


def test_a_copy_in_the_same_datapack_is_the_same_pattern(world: World) -> None:
    """It counts once and raises no score. But it takes a place among the three that a search returns."""
    runs = []
    for copied in (False, True):
        fake = FakeMeko()
        first(world, fake)
        if copied:
            row = list(pattern_rows(fake).values())[-1]
            asyncio.run(plant(fake, row.text, row.metadata, FAKE_DATAPACKS))
        runs.append(second(world, fake))
    before, after = runs
    assert counted(after)
    assert counted(after) <= counted(before)
    assert all(a["score"] <= b["score"] for a, b in zip(after.decisions, before.decisions, strict=True))
    places = [
        [m["pattern_id"] for m in line["memories_used"] if m["pack"] == "patterns"] for line in after.traces
    ]
    assert max(map(len, places)) == 3
    assert any(len(set(ids)) < len(ids) for ids in places)


# ----- one memory at a time -----------------------------------------------------------------------

CONTENT: dict[str, Any] = {
    "pattern_id": "pattern-1",
    "signals": [
        "contact_change", "credential_change", "device_reuse", "new_device", "new_payee", "sensitive_support",
    ],
    "steps": [
        ["support", ["sensitive_support"], 0],
        ["device", ["contact_change", "credential_change"], 60],
        ["login", ["new_device"], 60],
        ["transaction", ["new_payee"], 4000],
    ],
}  # fmt: skip
TEXT = "confirmed account takeover pattern"


def signed_by(key: bytes, content: str) -> str:
    return hmac.new(key, shared_patterns.DOMAIN + content.encode(), hashlib.sha256).hexdigest()


def reader() -> SharedPatterns:
    return SharedPatterns(PATTERNS, "two", "rta-decider", KEY)


def genuine() -> dict[str, Any]:
    return SharedPatterns(PATTERNS, "one", "rta-decider", KEY).sign("confirmed-1", TEXT, CONTENT)


def why(metadata: Mapping[str, Any], text: str = TEXT, source: str = "memory") -> Any:
    pattern, note = reader().rebuild(MemoryHit("m", text, 1.0, metadata, source), {})
    if note.get("rejected") != "too_few_steps":
        assert (pattern is None) == ("rejected" in note)
    return note.get("rejected")


def resigned(**changes: Any) -> dict[str, Any]:
    """A content that no detector writes, signed with our key all the same."""
    content = json.loads(genuine()["signed"])
    for name, value in changes.items():
        if value is None:
            del content[name]
        else:
            content[name] = value
    text = canonical(content)
    return {"pattern_id": "pattern-1", "signed": text, "signature": signed_by(KEY, text)}


def test_a_genuine_memory_is_accepted_and_names_who_confirmed_it() -> None:
    metadata = {**genuine(), "rta_key": "confirmed-1:pattern-1", "meko_datapack_id": PATTERNS}
    pattern, note = reader().rebuild(MemoryHit("m", TEXT, None, metadata, "memory"), {})
    assert pattern is not None
    assert pattern.pattern_id == "one/pattern-1"
    assert verified(pattern.steps)
    assert note == {"confirmed_by": {"agent": "rta-decider", "run": "one", "feed_id": "confirmed-1"}}
    assert why(resigned()) is None  # the control of the malformed ones below


@pytest.mark.parametrize(
    ("metadata", "reason"),
    [
        ({}, "not_a_pattern"),
        ({"case_id": "case-0001"}, "not_a_pattern"),
        ({"pattern_id": "pattern-1"}, "unsigned"),
        (CONTENT, "unsigned"),
        ({k: v for k, v in genuine().items() if k != "signature"}, "unsigned"),
        ({k: v for k, v in genuine().items() if k != "signed"}, "unsigned"),
        ({**genuine(), "signature": "0" * 64}, "bad_signature"),
        ({**genuine(), "signature": signed_by(OTHER_KEY, genuine()["signed"])}, "bad_signature"),
        ({**genuine(), "signed": genuine()["signed"].replace("4000", "9000")}, "bad_signature"),
        ({**genuine(), "signed": genuine()["signed"].replace('"one"', '"two"')}, "bad_signature"),
        ({**genuine(), "signed": genuine()["signed"] + " "}, "bad_signature"),
        ({**genuine(), "signature": genuine()["signature"].upper()}, "malformed: signature"),
        ({**genuine(), "signature": "é" * 64}, "malformed: signature"),
        ({**genuine(), "signature": 7}, "malformed: signature"),
        ({**genuine(), "signed": json.loads(genuine()["signed"])}, "malformed: content"),
        ({**genuine(), "signed": "\ud800"}, "malformed: content"),
        ({**genuine(), "signed": "[" * 20_000}, "malformed: content"),
        ({**genuine(), "pattern_id": "pattern-2"}, "malformed: pattern_id"),
        ({**genuine(), "pattern_id": ["pattern-1"]}, "malformed: pattern_id"),
    ],
)
def test_an_unsigned_or_changed_memory_is_rejected_by_name(metadata: Mapping[str, Any], reason: str) -> None:
    assert why(metadata) == reason


def test_a_knowledge_base_passage_is_never_a_pattern() -> None:
    assert why(genuine(), source="knowledge_base") == "not_a_pattern"


def test_the_text_is_part_of_what_is_signed() -> None:
    assert why(genuine()) is None
    assert why(genuine(), text=TEXT + ".") == "text_changed"
    assert why(genuine(), text="\ud800") == "text_changed"


STEPS = CONTENT["steps"]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"datapack": str(ELSEWHERE.patterns)}, "other_datapack"),
        ({"extra": 1}, "malformed: fields"),
        ({"feed_id": None}, "malformed: fields"),
        ({"feed_id": 1}, "malformed: feed_id"),
        ({"run": "a customer's words"}, "malformed: run"),
        ({"agent": ""}, "malformed: agent"),
        ({"pattern_id": "pattern-01"}, "malformed: pattern_id"),
        ({"text_sha256": "0"}, "malformed: text_sha256"),
        ({"signals": "new_device"}, "malformed: signals"),
        ({"signals": [*CONTENT["signals"], "zero_day"]}, "malformed: signals"),
        ({"signals": CONTENT["signals"][::-1]}, "malformed: signals"),
        ({"signals": [CONTENT["signals"][0], *CONTENT["signals"]]}, "malformed: signals"),
        ({"signals": CONTENT["signals"][1:]}, "malformed: signals"),  # a step has one more
        ({"signals": sorted([*CONTENT["signals"], "mfa_burst"])}, "malformed: signals"),  # no step has it
        ({"steps": {}}, "malformed: steps"),
        ({"steps": [*STEPS, ["login", ["new_device"]]]}, "malformed: steps"),
        ({"steps": [*STEPS, ["mail", ["new_device"], 5000]]}, "malformed: steps"),
        ({"steps": [*STEPS, [["login"], ["new_device"], 5000]]}, "malformed: steps"),
        ({"steps": [*STEPS, ["login", [], 5000]]}, "malformed: steps"),
        ({"steps": [*STEPS, ["login", ["unheard_of"], 5000]]}, "malformed: steps"),
        ({"steps": [*STEPS, ["login", ["device_reuse"], 5000]]}, "malformed: steps"),  # a join is no step
        ({"steps": [*STEPS, ["login", [["new_device"]], 5000]]}, "malformed: steps"),
        ({"steps": [*STEPS, ["login", ["new_device"], 5000.0]]}, "malformed: steps"),
        ({"steps": [*STEPS, ["login", ["new_device"], True]]}, "malformed: steps"),
        ({"steps": [*STEPS, ["login", ["new_device"], 3999]]}, "malformed: steps"),  # out of order
        ({"steps": [*STEPS, ["login", ["new_device"], 91 * 86400]]}, "malformed: steps"),
        ({"steps": [[c, s, t + 1] for c, s, t in STEPS]}, "malformed: steps"),  # does not start at 0
        ({"steps": [["login", ["new_device"], -5], *STEPS]}, "malformed: steps"),
        ({"steps": [*STEPS, *[["login", ["new_device"], 5000]] * 61]}, "malformed: steps"),
        ({"steps": [], "signals": ["device_reuse"]}, "too_few_steps"),
        ({"steps": STEPS[:3], "signals": sorted({n for _, s, _ in STEPS[:3] for n in s})}, "too_few_steps"),
        ({"steps": [["login", ["new_device"], 0]] * 4, "signals": ["new_device"]}, "too_few_steps"),
    ],
)  # fmt: skip
def test_a_signed_content_is_checked_strictly(changes: dict[str, Any], reason: str) -> None:
    assert why(resigned(**changes)) == reason


@pytest.mark.parametrize(
    "spoil",
    [
        lambda s: s.replace('"feed_id"', '"feed_id":"confirmed-2","feed_id"', 1),  # a name twice
        lambda s: s.replace(",", ", ", 1),
        lambda s: s.replace("4000", "NaN"),
        lambda s: s.replace("4000", "4e3"),
        lambda s: s[:-1],
        lambda s: "null",
        lambda s: "[" * 5000,
    ],
)
def test_only_the_exact_form_is_read(spoil: Any) -> None:
    content = spoil(genuine()["signed"])
    metadata = {"pattern_id": "pattern-1", "signed": content, "signature": signed_by(KEY, content)}
    assert why(metadata) == "malformed: content"


def test_a_signature_on_something_else_is_not_one_on_a_pattern() -> None:
    content = genuine()["signed"]
    plain = hmac.new(KEY, content.encode(), hashlib.sha256).hexdigest()
    assert why({**genuine(), "signature": plain}) == "bad_signature"


def test_a_pattern_no_detector_would_read_is_never_signed(monkeypatch: pytest.MonkeyPatch) -> None:
    writer = SharedPatterns(PATTERNS, "one", "rta-decider", KEY)
    with pytest.raises(ValueError, match="cannot be signed: feed_id"):
        writer.sign("a feed id with spaces", TEXT, CONTENT)
    long = {**CONTENT, "steps": [CONTENT["steps"][0]] * 65}
    with pytest.raises(ValueError, match="cannot be signed: steps"):
        writer.sign("confirmed-1", TEXT, long)
    size = len(genuine()["signed"])
    monkeypatch.setattr(shared_patterns, "MAX_CHARS", size)
    assert why(genuine()) is None
    monkeypatch.setattr(shared_patterns, "MAX_CHARS", size - 1)
    with pytest.raises(ValueError, match="cannot be signed: content"):
        genuine()


def test_a_confirmation_without_a_signal_is_signed_and_says_why_it_matches_nothing() -> None:
    writer = SharedPatterns(PATTERNS, "one", "rta-decider", KEY)
    empty = writer.sign("confirmed-1", TEXT, {"pattern_id": "pattern-1", "signals": [], "steps": []})
    assert why(empty) == "too_few_steps"


# ----- the key and the switch ---------------------------------------------------------------------


@pytest.mark.parametrize("run_id", ["my run", "a/b", "x" * 129, ".one"])
def test_a_run_id_that_no_pattern_could_name_is_refused_at_once(run_id: str) -> None:
    with pytest.raises(ValueError, match=r"the run id needs 1 to 128 of .* a letter or a digit first"):
        detector(FakeMeko(), run_id, KEY)
    detector(FakeMeko(), run_id, None)  # without the mode it is a run id like any other


def test_the_mode_and_the_retrieval_gaps_refuse_each_other() -> None:
    curator = {"curator": MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id="rta-curator", run_id="one")}
    with_gaps = detector(FakeMeko(), "one", None)
    attach_gaps(with_gaps, curator)
    with pytest.raises(ValueError, match="do not go together with the retrieval gaps"):
        attach_shared(with_gaps, KEY)
    with pytest.raises(ValueError, match="do not go together with shared patterns"):
        attach_gaps(detector(FakeMeko(), "one", KEY), curator)


def test_the_mode_and_the_pattern_cards_refuse_each_other() -> None:
    curator = {"curator": MemoryGateway(FakeMeko(), FAKE_DATAPACKS, agent_id="rta-curator", run_id="one")}
    with_cards = detector(FakeMeko(), "one", None)
    attach_cards(with_cards, curator)
    with pytest.raises(ValueError, match="do not go together with the pattern cards"):
        attach_shared(with_cards, KEY)
    assert with_cards.shared is None
    signing = detector(FakeMeko(), "one", KEY)
    with pytest.raises(ValueError, match="do not go together with shared patterns"):
        attach_cards(signing, curator)
    assert signing.cards is None


def test_the_key_is_a_setting_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    memory = detector(FakeMeko(), "one", None)
    monkeypatch.setenv("RTA_PATTERN_KEY", "  ")
    with pytest.raises(ValueError, match="RTA_PATTERN_KEY"):
        attach_shared(memory)
    assert memory.shared is None
    monkeypatch.setenv("RTA_PATTERN_KEY", KEY.decode())
    assert attach_shared(memory).key == KEY
    assert KEY.decode() not in repr(load(PatternKeySettings))


def test_a_short_key_is_refused_without_repeating_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_PATTERN_KEY", "tooshort")
    with pytest.raises(ValueError, match="at least 32 characters") as refused:
        load(PatternKeySettings)
    assert "tooshort" not in str(refused.value)
    with pytest.raises(ValueError, match="at least 32 characters"):
        SharedPatterns(PATTERNS, "one", "rta-decider", b"tooshort")


def test_the_mode_needs_patterns_a_run_id_and_a_fresh_detector() -> None:
    fake = FakeMeko()
    gateways = {"decider": MemoryGateway(fake, FAKE_DATAPACKS, agent_id="rta-decider")}
    with pytest.raises(ValueError, match="needs a run id"):
        attach_shared(SharedMemory(MemoryMode.PATTERNS, gateways), KEY)
    with pytest.raises(ValueError, match="need memory 'patterns'"):
        attach_shared(SharedMemory(MemoryMode.SIGNALS, gateways), KEY)

    class Stored(SharedMemory):
        pass

    with pytest.raises(ValueError, match="in-process store"):
        attach_shared(Stored(MemoryMode.PATTERNS, gateways), KEY)
    learned = detector(fake, "one", None)
    asyncio.run(
        learned.learn(FeedItem("confirmed-1", 0, ()), SimpleNamespace(by_event={}, day0_devices={}), {})  # type: ignore[arg-type]
    )
    with pytest.raises(ValueError, match="before the detector learns"):
        attach_shared(learned, KEY)
