"""What arm C's memory searches had to choose from (rta.eval.searches). Development worlds with the
rules agents on FakeMeko, and made-up traces; no reported world is built (the guard of
tests/reported_guard.py is on for every test)."""

from __future__ import annotations

import asyncio

import pytest

from rta.detect.memory import RECALL_LIMIT, SharedMemory
from rta.detect.run import replay_world
from rta.detect.score import shown_world
from rta.eval import run_eval, searches
from rta.eval.evidence import TraceError
from rta.eval.report import render
from rta.world import WorldData

SEEDS = (102, 105)
SHOWN = frozenset({1, 2})  # wave 3 stays withheld on development worlds
FIELDS = {"updates", "complete", "returned", "accepted", "median_stored", "most_returned", "most_held"}


@pytest.fixture(scope="module")
def report():
    return asyncio.run(run_eval(arms=("A", "C"), seeds=SEEDS, agents="rules"))


def test_the_report_counts_both_kinds_of_search(report):
    found = report["descriptive"]["memory_searches"]
    assert set(found) == {"arm", *searches.PACKS}
    for pack in searches.PACKS:
        assert set(found[pack]) == FIELDS
        assert 0 <= found[pack]["complete"] <= found[pack]["updates"]
        assert 0 < found[pack]["accepted"] < found[pack]["returned"]
        assert found[pack]["updates"] <= found[pack]["returned"]
    patterns, signals = found["patterns"], found["signals"]
    # The analyst confirms three campaigns in a world, and the pattern search asks for three.
    assert patterns["most_held"] == patterns["most_returned"] == RECALL_LIMIT == 3
    assert patterns["complete"] == patterns["updates"] > 0
    assert signals["complete"] < signals["updates"]
    assert signals["most_returned"] < signals["median_stored"] < signals["most_held"]


def test_the_stored_counts_are_the_stores_own(monkeypatch):
    """The rule reads the traces and the analyst feed only. Here FakeMeko's two datapacks are read before
    every search, and what the search returned is counted as the detector got it."""
    asked, recall = [], SharedMemory.recall

    async def spy(self, case_id, *args):
        decider = self.gateways["decider"]
        patterns, signals = (
            [m.metadata for m in decider.transport.memories.get(decider.datapacks.id(pack), {}).values()]
            for pack in searches.PACKS
        )
        others = [m["event_id"] for m in signals if m["case_id"] != case_id]
        result = await recall(self, case_id, *args)
        asked.append((len(patterns), others, result[0]))
        return result

    monkeypatch.setattr(SharedMemory, "recall", spy)
    world, result = asyncio.run(replay_world(105, memory="patterns", agents="rules", cutoff=72))
    shown = {e["event_id"] for e in shown_world(world, SHOWN).events}
    event_of = {i: t["event_id"] for t in result.traces for i in t["memories_written"]}
    expected = {"patterns": [], "signals": []}
    for trace, (patterns, others, used) in zip(result.traces, asked, strict=True):
        if trace["event_id"] not in shown:
            continue
        hits = [m["verified"] for m in used if m["pack"] == "patterns"]
        if hits:
            expected["patterns"].append(searches.Search(patterns, len(hits), sum(hits)))
        hits = [m["verified"] for m in used if m["pack"] == "signals" and event_of[m["memory_id"]] in shown]
        if hits:
            expected["signals"].append(searches.Search(sum(e in shown for e in others), len(hits), sum(hits)))
    found = searches.of_run(world, result.traces, SHOWN)
    assert {pack: list(found[pack].made) for pack in searches.PACKS} == expected
    assert found["signals"].held == sum(e in shown for e in event_of.values())


def test_the_markdown_report_has_the_table_with_the_version_line(report):
    section = render(report).split("## What arm C's memory searches had to choose from (no test)")[1]
    section = section.split("\n## ")[0]
    assert section.count("_Generator world-v1.1;") == 1
    assert "The events of wave 3, which is withheld, are left out." in section
    row = report["descriptive"]["memory_searches"]["patterns"]
    assert f"| Confirmed patterns | {row['updates']} | {row['complete']} | {row['returned']} |" in section


# ----- made-up traces ------------------------------------------------------------------------------


def day(n: int) -> str:
    return f"2026-01-{n:02d}T12:00:00Z"


def world() -> WorldData:
    """Two confirmed campaigns (days 2 and 4) and a wave-3 campaign with the event ``ev-w3``."""
    campaigns = [
        {"wave": 1, "analyst_confirmed": True, "confirmed_at": day(2), "event_ids": ["a"],
         "victim_account_id": "v1"},
        {"wave": 1, "analyst_confirmed": True, "confirmed_at": day(4), "event_ids": ["b"],
         "victim_account_id": "v2"},
        {"wave": 3, "analyst_confirmed": False, "confirmed_at": None, "event_ids": ["ev-w3"],
         "victim_account_id": "v3"},
    ]  # fmt: skip
    ids = ["ev-1", "ev-2", "ev-3", "ev-w3", "ev-4", "ev-5"]
    return WorldData(
        seed=100, accounts=[], campaigns=campaigns, manifest={}, config=None,
        events=[{"event_id": i, "account_id": "v3" if i == "ev-w3" else "customer"} for i in ids],
        labels=[{"is_attack": i == "ev-w3", "wave": 3 if i == "ev-w3" else None} for i in ids],
    )  # fmt: skip


def trace(event, case, on, *, patterns=(), signals=(), wrote=()):
    """A case update; ``patterns`` and ``signals`` are (id, verified) pairs."""
    used = [{"pack": "signals", "memory_id": i, "verified": ok} for i, ok in signals]
    used += [{"pack": "patterns", "memory_id": f"m-{i}", "pattern_id": i, "verified": ok}
             for i, ok in patterns]  # fmt: skip
    return {"event_id": event, "case_id": case, "ts": day(on), "memories_used": used,
            "memories_written": list(wrote)}  # fmt: skip


def test_a_search_is_complete_only_when_it_returned_everything_stored_by_then():
    made = [
        trace("ev-1", "c1", 1, wrote=("s1", "s2")),  # nothing is stored yet
        trace("ev-2", "c2", 3, patterns=[("pattern-1", True)], signals=[("s1", False), ("s2", True)],
              wrote=("s3",)),  # all of both
        trace("ev-3", "c1", 5, patterns=[("pattern-2", False)], signals=[("s3", False)]),  # one pattern short
        trace("ev-w3", "c3", 5, signals=[("s1", True)], wrote=("s4",)),  # withheld
        trace("ev-4", "c4", 6, patterns=[("pattern-1", False), ("pattern-2", True)],
              signals=[("s4", True), ("s1", False)], wrote=("s5",)),  # s4 is a withheld event's
        trace("ev-5", "c4", 7),  # the search returned nothing: not counted
    ]  # fmt: skip
    S = searches.Search
    found = searches.of_run(world(), made, SHOWN)
    assert found["patterns"] == searches.Searches((S(1, 1, 1), S(2, 1, 0), S(2, 2, 1)), held=2)
    assert found["signals"] == searches.Searches((S(2, 2, 1), S(1, 1, 0), S(3, 1, 0)), held=4)

    class Run:
        searches = found

    assert searches.describe({"C": {"worlds": [Run(), Run()]}}) == {
        "arm": "C",
        "patterns": {"updates": 6, "complete": 4, "returned": 8, "accepted": 4, "median_stored": 2,
                     "most_returned": 2, "most_held": 2},
        "signals": {"updates": 6, "complete": 4, "returned": 8, "accepted": 2, "median_stored": 2,
                    "most_returned": 2, "most_held": 4},
    }  # fmt: skip


@pytest.mark.parametrize(
    "late",
    [
        trace("ev-2", "c2", 3, patterns=[("pattern-2", True)]),  # confirmed a day later
        trace("ev-2", "c2", 3, patterns=[(None, False)]),  # no pattern of this run
        trace("ev-2", "c2", 3, signals=[("s9", True)]),  # never stored
        trace("ev-2", "c1", 3, signals=[("s1", True)]),  # the case's own signal
    ],
)
def test_a_memory_that_the_run_did_not_have_is_refused(late):
    with pytest.raises(TraceError, match="the trace of ev-2 names a memory that its run did not have"):
        searches.of_run(world(), [trace("ev-1", "c1", 1, wrote=("s1",)), late], SHOWN)


def test_without_the_arm_or_without_traces_there_is_no_count():
    class Untraced:
        searches = None

    assert searches.describe({"A": {"worlds": [Untraced()]}}) is None
    assert searches.describe({"C": {"worlds": [Untraced()]}}) is None
