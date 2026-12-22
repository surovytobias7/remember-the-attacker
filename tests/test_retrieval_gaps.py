"""Retrieval gaps (``rta.detect.retrieval_gaps``): the flagged cases no confirmed pattern explains, as
explanation only. They must change no decision of any arm, say why code rejected what came back, and be
closed by code's own check, never by Meko's verdict (no network, rules agents only)."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

import pytest

import rta.detect.run as run_module
from rta.detect.agents import PatternMatch
from rta.detect.behaviour import CaseLedger, Step, match, verified
from rta.detect.features import PHRASES
from rta.detect.feed import FeedItem, feed_from_campaigns
from rta.detect.memory import MemoryMode, Pattern, SharedMemory
from rta.detect.pattern_cards import CURATOR
from rta.detect.pipeline import RunResult
from rta.detect.poisoning import SCRIPT
from rta.detect.retrieval_gaps import (
    CLOSED,
    CONFIRMED,
    LOOK_AGAIN,
    NOT_OPENED,
    OPEN,
    TOO_FEW,
    UNKNOWN,
    RetrievalGaps,
    check_gaps,
)
from rta.detect.run import AGENT_NAMES, replay_world
from rta.memory import FakeMeko, MekoError, QuotaExhausted
from rta.world import TUNING_SEEDS
from tests.test_pattern_cards import ARMS, dump, recording, run, without
from tests.test_playbooks import gateway

SELF_LEARNING = {"selflearning_query_log", "selflearning_verify"}


def replay(seed: int, **extras: Any) -> RunResult:
    _, result = run(replay_world(seed, memory="patterns", **extras))
    return result


@pytest.fixture(scope="module")
def worlds() -> dict[int, tuple[Any, RunResult]]:
    return {s: run(replay_world(s, memory="patterns", retrieval_gaps=True)) for s in (100, 107)}


# ----- no decision changes ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", TUNING_SEEDS)
@pytest.mark.parametrize(("memory", "poisoning"), ARMS)
def test_gaps_change_no_decision_of_any_arm(
    seed: int, memory: str, poisoning: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = recording(monkeypatch)
    _, plain = run(replay_world(seed, memory=memory, poisoning=poisoning))
    _, gapped = run(replay_world(seed, memory=memory, poisoning=poisoning, retrieval_gaps=True))
    assert dump(gapped.decisions) == dump(plain.decisions)
    assert dump(gapped.injected_decisions) == dump(plain.injected_decisions)
    assert all("retrieval_gap" not in t for t in plain.traces)
    assert all("retrieval_gap" in t for t in gapped.traces)
    assert dump(without(gapped.traces, "retrieval_gap")) == dump(plain.traces)
    assert "retrieval_gaps" not in plain.stats
    assert dump({k: v for k, v in gapped.stats.items() if k != "retrieval_gaps"}) == dump(plain.stats)

    # The only Meko calls added are the curator's: one look into the search log per recorded search, and
    # one search and one replay per check. Every other call is the same, in the same order.
    def added(call: tuple[str, dict[str, Any]]) -> bool:
        return call[0] in SELF_LEARNING or call[1].get("agent_id") == f"rta-{CURATOR}"

    checks = len(gapped.stats["retrieval_gaps"]["resolutions"])
    lookups = sum(1 for t in gapped.traces if t["retrieval_gap"] and t["retrieval_gap"]["log"])
    assert lookups > 0
    expected = {"conversation_create": 1, "selflearning_query_log": lookups}
    if checks:
        expected |= {"context_search": checks, "selflearning_verify": checks}
    assert Counter(tool for tool, _ in filter(added, fakes[1].calls)) == expected
    assert dump([c for c in fakes[1].calls if not added(c)]) == dump(fakes[0].calls)


def test_with_the_demos_other_extras_only_the_gap_is_added(monkeypatch: pytest.MonkeyPatch) -> None:
    recording(monkeypatch)
    extras = {"playbooks": True, "meko_trace": True, "pattern_cards": True}
    plain, gapped = replay(100, **extras), replay(100, **extras, retrieval_gaps=True)
    assert dump(gapped.decisions) == dump(plain.decisions)
    assert dump(gapped.case_files) == dump(plain.case_files)
    assert dump(without(gapped.traces, "retrieval_gap")) == dump(plain.traces)
    assert dump({k: v for k, v in gapped.stats.items() if k != "retrieval_gaps"}) == dump(plain.stats)


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (QuotaExhausted("selflearning_query_log", "fixed text", "free_tier_limit_reached"), "degraded"),
        (MekoError("selflearning_query_log", "fixed text", None), "failed: MekoError"),
    ],
)
def test_a_refused_or_failed_look_into_the_log_changes_no_decision(
    error: MekoError, state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Fails(FakeMeko):
        async def call(self, tool: str, args: Any, **kwargs: Any) -> Any:
            if tool == "selflearning_query_log":
                raise error
            return await super().call(tool, args, **kwargs)

    plain = replay(100)
    recording(monkeypatch, Fails)
    gapped = replay(100, retrieval_gaps=True)
    assert dump(gapped.decisions) == dump(plain.decisions)
    assert dump(without(gapped.traces, "retrieval_gap")) == dump(plain.traces)
    logs = [t["retrieval_gap"]["log"] for t in gapped.traces if t["retrieval_gap"]]
    assert {log["state"] for log in logs if log is not None} == {state}
    # Code's own check needs no answer from Meko, so the gap is still closed.
    (check,) = gapped.stats["retrieval_gaps"]["resolutions"]
    assert check["status"] == CLOSED
    assert check["meko"] == {"state": "no logged search"}
    assert check["replay"]["state"] == ("degraded" if state == "degraded" else "searched")


@pytest.mark.parametrize("tool", ["context_search", "conversation_add_message"])
def test_a_gap_says_when_meko_did_not_answer_its_search(tool: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The decider loses Meko at its first search, or at the turn after it; the curator never does."""

    class Refuses(FakeMeko):
        async def call(self, name: str, args: Any, **kwargs: Any) -> Any:
            if name == tool and args.get("agent_id") == "rta-decider":
                raise QuotaExhausted(name, "fixed text", "free_tier_limit_reached")
            return await super().call(name, args, **kwargs)

    fakes = recording(monkeypatch, Refuses)
    plain, gapped = replay(100), replay(100, retrieval_gaps=True)
    assert dump(gapped.decisions) == dump(plain.decisions)
    assert dump(without(gapped.traces, "retrieval_gap")) == dump(plain.traces)
    gaps = [t["retrieval_gap"] for t in gapped.traces if t["retrieval_gap"]]
    # Only a search that Meko answered is one: at most the first update's, before its turn was refused.
    answered = sum(1 for name, args in fakes[1].calls if name == "context_search"
                   and args.get("agent_id") == "rta-decider")  # fmt: skip
    assert answered == (0 if tool == "context_search" else 1)
    assert sum(not g["degraded"] for g in gaps) <= answered
    lost = [g for g in gaps if g["degraded"]]
    assert lost
    assert all(g["candidates"] == [] and g["log"] is None for g in lost)


def test_a_refusal_after_the_search_does_not_unsay_it() -> None:
    gaps = _tracker()
    gaps.shared.gateways["decider"].degraded = "quota"  # type: ignore[assignment]
    gap = run(_observe(gaps, "case-1", TAKEOVER))
    assert gap["degraded"] is False
    assert gap["log"] == {"state": "not found"}
    gaps.shared.searched = False
    lost = run(_observe(gaps, "case-2", TAKEOVER))
    assert lost["degraded"] is True
    assert lost["log"] is None
    assert gaps.gaps["case-2"].log_id is None


# ----- what a gap says --------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [100, 107])
def test_a_gap_is_a_flagged_update_without_a_confirmed_pattern(
    seed: int, worlds: dict[int, tuple[Any, RunResult]]
) -> None:
    _, result = worlds[seed]
    gaps = [t for t in result.traces if t["retrieval_gap"] is not None]
    assert gaps
    for t in result.traces:
        flagged = t["action"] != "allow" and not t["guard"]["pattern_matches"]
        assert (t["retrieval_gap"] is not None) is flagged
    for t in gaps:
        gap = t["retrieval_gap"]
        # The patterns that came back are the trace's own, none of them accepted.
        used = [m for m in t["memories_used"] if m["pack"] == "patterns"]
        assert [(c["pattern_id"], c["score"]) for c in gap["candidates"]] == [
            (m["pattern_id"], m["score"]) for m in used
        ]
        assert not any(m["verified"] for m in used)
        assert gap["degraded"] is False
        for c in gap["candidates"]:
            assert c["why"] == (TOO_FEW if c["matched_steps"] else NOT_OPENED)
            assert c["matched_steps"] < 4 or c["matched_channels"] < 3
        assert gap["recognisable"] is (gap["steps"] >= 4 and gap["channels"] >= 3)
        assert len(gap["candidates"]) == min(gap["patterns_known"], 3)  # FakeMeko drops none here
        # The words of the search are code's own, so nothing a customer wrote or is called is in it.
        assert set(gap["query"].split("; ")) <= set(PHRASES.values())
        assert not [c.key for c in SCRIPT if c.canary.lower() in json.dumps(gap).lower()]
    # Looked up unless the case already had a higher-scoring gap, or a confirmation had settled it.
    logs = [t["retrieval_gap"]["log"] for t in gaps]
    assert {log["state"] for log in logs if log is not None} == {"found"}


def _case(shared: SharedMemory, case_id: str, steps: tuple[Step, ...]) -> None:
    shared.ledger.record(case_id, f"C-{case_id}", steps)


def step(channel: str, t: int, *signals: str) -> Step:
    return Step(channel, frozenset(signals), t, f"ev-{channel}-{t}")


TAKEOVER = (
    step("support", 0, "sensitive_support"),
    step("device", 60, "credential_change"),
    step("transaction", 600, "new_payee"),
    step("transaction", 900, "large_transfer_new_payee"),
)


def _tracker() -> RetrievalGaps:
    fake = FakeMeko()
    shared = SharedMemory(MemoryMode.PATTERNS, {"decider": gateway(fake)}, ledger=CaseLedger())
    shared.searched = True  # as after a recall that Meko answered
    return RetrievalGaps(shared, gateway(fake))


def _pattern(n: int, steps: tuple[Step, ...]) -> Pattern:
    names = frozenset().union(*(s.signals for s in steps))
    return Pattern(f"pattern-{n}", names, frozenset(), tuple(s.event_id for s in steps), steps)


async def _observe(
    gaps: RetrievalGaps, case_id: str, steps: tuple[Step, ...], score: int = 74, memories: Any = ()
) -> dict[str, Any]:
    _case(gaps.shared, case_id, steps)
    names = {n for s in steps for n in s.signals}
    decision = {"event_id": f"{case_id}-{score}", "action": "hold", "score": score}
    found = await gaps.observe(case_id, decision, names, steps, memories, [])
    assert found is not None
    return found


def test_a_gap_names_the_pattern_the_search_missed_and_the_result_it_does_not_know() -> None:
    gaps = _tracker()
    gaps.shared.patterns["pattern-1"] = _pattern(1, TAKEOVER)
    row = {"pack": "patterns", "pattern_id": None, "score": 0.5, "verified": False}
    gap = run(_observe(gaps, "case-1", TAKEOVER, memories=[row, {**row, "pack": "signals"}]))
    assert gap["missed"] == ["pattern-1"]  # code would have accepted it
    assert [c["why"] for c in gap["candidates"]] == [UNKNOWN]
    assert gap["log"] == {"state": "not found"}  # nothing was searched here
    found = {**row, "pattern_id": "pattern-1"}
    assert run(_observe(gaps, "case-2", TAKEOVER[:2], memories=[found]))["missed"] == []


def test_the_gap_of_a_case_is_its_highest_scoring_update() -> None:
    gaps = _tracker()

    async def scenario() -> None:
        assert (await _observe(gaps, "case-1", TAKEOVER[:3], 60))["log"] is not None
        assert (await _observe(gaps, "case-1", TAKEOVER, 74))["log"] is not None
        lower = await _observe(gaps, "case-1", TAKEOVER[:3], 60)
        assert lower["log"] is None  # recorded in its own trace line, not looked up
        assert gaps.gaps["case-1"].event_id == "case-1-74"
        assert gaps.gaps["case-1"].steps == TAKEOVER
        assert await gaps.observe("case-1", {"action": "allow"}, set(), (), [], []) is None

    run(scenario())


# ----- what closes a gap -------------------------------------------------------------------------------


def test_a_confirmation_settles_each_open_gap_by_codes_own_check() -> None:
    gaps = _tracker()
    other = tuple(Step(s.channel, s.signals, s.t, f"other-{s.event_id}") for s in TAKEOVER)
    third = (step("login", 5, "new_device"), step("device", 50, "credential_change"))

    async def scenario() -> None:
        await _observe(gaps, "case-own", TAKEOVER)
        await _observe(gaps, "case-like-it", other)
        await _observe(gaps, "case-unrelated", third)
        first = _pattern(1, TAKEOVER)
        await gaps.confirm(FeedItem("confirmed-1", 1_793_977_914, first.event_ids), first)
        assert {c: g.status for c, g in gaps.gaps.items()} == {
            "case-own": CLOSED, "case-like-it": LOOK_AGAIN, "case-unrelated": OPEN,
        }  # fmt: skip
        # Its own confirmation, of steps too short for code to recognise them again.
        short = _pattern(2, third)
        await gaps.confirm(FeedItem("confirmed-2", 1_793_987_914, short.event_ids), short)
        assert gaps.gaps["case-unrelated"].status == CONFIRMED
        # The look-again case matches the first pattern already, so a confirmation of its own that does not
        # fit its steps must not say that code cannot recognise it.
        part = _pattern(3, other[2:])
        await gaps.confirm(FeedItem("confirmed-2b", 1_793_988_914, part.event_ids), part)
        assert gaps.gaps["case-like-it"].status == LOOK_AGAIN
        # One that fits closes it; a closed gap stays closed.
        same = _pattern(3, other)
        await gaps.confirm(FeedItem("confirmed-3", 1_793_997_914, same.event_ids), same)
        await gaps.confirm(FeedItem("confirmed-4", 1_793_998_914, first.event_ids), first)

    run(scenario())
    checks = gaps.summary()["resolutions"]
    assert [(c["case_id"], c["status"], c["feed_id"]) for c in checks] == [
        ("case-own", CLOSED, "confirmed-1"),
        ("case-like-it", LOOK_AGAIN, "confirmed-1"),
        ("case-unrelated", CONFIRMED, "confirmed-2"),
        ("case-like-it", CLOSED, "confirmed-3"),
    ]
    assert checks[0]["confirmed_at"] == "2026-11-06T15:11:54Z"
    assert (checks[0]["own_events"], checks[1]["own_events"]) == (4, 0)


def test_a_look_again_gap_still_hears_its_own_confirmation_after_a_pattern_explained_the_case() -> None:
    """Code already accepts the pattern for a look-again case, so its next update usually counts it."""
    gaps = _tracker()
    other = tuple(Step(s.channel, s.signals, s.t, f"other-{s.event_id}") for s in TAKEOVER)

    async def scenario() -> None:
        await _observe(gaps, "case-1", other)
        first = _pattern(1, TAKEOVER)
        await gaps.confirm(FeedItem("confirmed-1", 0, first.event_ids), first)
        assert gaps.gaps["case-1"].status == LOOK_AGAIN
        matched = [PatternMatch("pattern-1", "behaviour", ("ev-1",))]
        assert await gaps.observe("case-1", {"action": "block"}, set(), other, [], matched) is None
        own = _pattern(2, other)
        await gaps.confirm(FeedItem("confirmed-2", 1, own.event_ids), own)

    run(scenario())
    assert [(c["status"], c["feed_id"]) for c in gaps.summary()["resolutions"]] == [
        (LOOK_AGAIN, "confirmed-1"),
        (CLOSED, "confirmed-2"),
    ]


def test_a_confirmation_with_more_steps_than_the_gap_gives_a_recognisable_pattern() -> None:
    gaps = _tracker()

    async def scenario() -> None:
        await _observe(gaps, "case-1", TAKEOVER[:2])
        pattern = _pattern(1, TAKEOVER)
        await gaps.confirm(FeedItem("confirmed-1", 0, pattern.event_ids), pattern)
        await _observe(gaps, "case-2", TAKEOVER[:2])
        short = _pattern(2, TAKEOVER[:2])
        await gaps.confirm(FeedItem("confirmed-2", 1, short.event_ids), short)

    run(scenario())
    checks = gaps.summary()["resolutions"]
    assert [(c["case_id"], c["status"], c["recognisable"]) for c in checks] == [
        ("case-1", CONFIRMED, True),
        ("case-2", CONFIRMED, False),
    ]


def test_a_case_a_pattern_explained_later_is_no_open_gap() -> None:
    gaps = _tracker()

    async def scenario() -> None:
        await _observe(gaps, "case-1", TAKEOVER)
        matched = [PatternMatch("pattern-1", "indicator", ("ev-1",))]
        assert await gaps.observe("case-1", {"action": "block"}, set(), TAKEOVER, [], matched) is None
        pattern = _pattern(2, TAKEOVER)
        await gaps.confirm(FeedItem("confirmed-2", 0, pattern.event_ids), pattern)

    run(scenario())
    assert gaps.summary() == {"cases": 1, "resolutions": []}


@pytest.mark.parametrize(
    ("seed", "statuses"), [(100, [CLOSED]), (107, sorted([CLOSED, CONFIRMED, LOOK_AGAIN]))]
)
def test_the_checks_on_a_world_follow_the_feed(
    seed: int, statuses: list[str], worlds: dict[int, tuple[Any, RunResult]]
) -> None:
    world, result = worlds[seed]
    checks = result.stats["retrieval_gaps"]["resolutions"]
    assert sorted(c["status"] for c in checks) == statuses
    feed = {f.feed_id: set(f.event_ids) for f in feed_from_campaigns(world.campaigns)}
    traces = {t["event_id"]: t for t in result.traces}
    for c in checks:
        gap = traces[c["event_id"]]
        assert gap["case_id"] == c["case_id"]
        assert gap["ts"] <= c["confirmed_at"]  # a gap from before the confirmation, never after it
        assert gap["retrieval_gap"] is not None
        case_events = {t["event_id"] for t in result.traces if t["case_id"] == c["case_id"]}
        assert bool(case_events & feed[c["feed_id"]]) is (c["status"] != LOOK_AGAIN)
        assert (c["matched_steps"] >= 4 and c["matched_channels"] >= 3) is (c["status"] != CONFIRMED)
        assert c["pattern_id"] not in c["before"]
        assert c["pattern_id"] in [r["pattern_id"] for r in c["replay"]["candidates"]]
        # FakeMeko, like Meko in the hands-on test, says "improved" whether or not code can use it.
        assert c["meko"]["outcome"] == "improved"


def test_the_closing_rule_is_the_recalls_own() -> None:
    assert verified(match(TAKEOVER, TAKEOVER))
    assert not verified(match(TAKEOVER, TAKEOVER[1:]))  # without its first step nothing matches


# ----- refusals ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("memory", ["off", "signals"])
def test_gaps_need_confirmed_pattern_memory(memory: str) -> None:
    with pytest.raises(ValueError, match="confirmed-pattern memory"):
        run(replay_world(0, memory=memory, retrieval_gaps=True))


def test_gaps_never_run_on_a_runs_own_gateways() -> None:
    gateways = {name: gateway() for name in AGENT_NAMES}
    with pytest.raises(ValueError, match="never on the live path"):
        run(replay_world(0, memory="patterns", retrieval_gaps=True, gateways=gateways))
    check_gaps("patterns", False)


def test_no_arm_turns_them_on() -> None:
    import inspect

    assert inspect.signature(run_module.run_world).parameters["retrieval_gaps"].default is False
    assert inspect.signature(replay_world).parameters["retrieval_gaps"].default is False
