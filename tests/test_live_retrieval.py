"""The measures of live Meko's own pattern search in ``rta agreement`` (rta.eval.live_retrieval): why
hit@3 cannot fail in these worlds, and that these can. Hand-made traces, and FakeMeko runs of world 100."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from rta.detect.features import epoch
from rta.detect.feed import feed_from_campaigns
from rta.detect.memory import RECALL_LIMIT
from rta.detect.run import replay_world
from rta.eval.agreement import hit_at_3, render
from rta.eval.live_retrieval import live_retrieval, render_live_retrieval
from tests.test_agreement import accepted, agree, built, edit_trace, read_jsonl, runs  # noqa: F401


def update(event: int, *patterns: tuple[str | None, bool]) -> dict[str, Any]:
    """A case update whose search returned these patterns, each with code's verdict, in this order."""
    signal = {"pack": "signals", "verified": True}
    rows = [{"pack": "patterns", "pattern_id": p, "verified": ok} for p, ok in patterns]
    return {"event_id": f"ev-{event}", "memories_used": [signal, *rows]}


P1, P2, P3 = ("pattern-1", True), ("pattern-2", False), ("pattern-3", False)
FAKE = [update(1), update(2, P1), update(3, P1, P2), update(4, P2, P1, P3), update(5, P2, P3)]


def test_the_same_answers_leave_nothing_out():
    found = live_retrieval(FAKE, FAKE)
    assert found["returned"] == {
        "searches": 4, "all_stored_patterns": 4, "stored": 8, "stored_and_returned": 8,
    }  # fmt: skip
    assert found["accepted"] == {"searches": 3, "all_found": 3, "one_found": 3}
    # Only updates 3 and 4 had more than one pattern to put in order.
    assert found["rank"] == {
        "searches": 2, "live_first_is_accepted": 1, "fake_first_is_accepted": 1,
        "random_order_would_give": 0.8,  # 1/2 + 1/3
        "accepted_patterns": 2, "at_the_same_rank": 2, "ranks": {"1/1": 1, "2/2": 1},
    }  # fmt: skip
    assert [p["found_after"] for p in found["first_found"]] == [0, 0, 0]


def test_what_live_meko_leaves_out_is_counted_where_hit_at_3_says_nothing():
    # pattern-1 comes back late, pattern-3 never.
    live = [update(1), update(2), update(3, P2), update(4, P1, P2), update(5, P2)]
    assert hit_at_3(FAKE, live)["hit_at_3"] == 1.0
    found = live_retrieval(FAKE, live)
    assert found["returned"] == {
        "searches": 4, "all_stored_patterns": 0, "stored": 8, "stored_and_returned": 4,
    }  # fmt: skip
    assert found["accepted"] == {"searches": 3, "all_found": 1, "one_found": 1}
    assert found["rank"]["live_first_is_accepted"] == 1
    assert found["rank"]["at_the_same_rank"] == 0
    assert found["rank"]["ranks"] == {"1/missing": 1, "2/1": 1}
    assert found["first_found"] == [
        {"pattern_id": "pattern-1", "searches": 3, "found_after": 2},
        {"pattern_id": "pattern-2", "searches": 3, "found_after": 0},
        {"pattern_id": "pattern-3", "searches": 2, "found_after": None},
    ]
    text = "\n".join(render_live_retrieval(found))
    assert "0 of 4 (0.000) searches; 4 of 8 (0.500) patterns" in text
    assert "all returned in 1 of 3 (0.333) searches" in text
    assert "pattern-1 after 2, pattern-2 after 0, pattern-3 never" in text


def test_one_of_two_accepted_patterns_is_enough_for_the_score_and_counted_apart():
    fake = [update(1, ("pattern-1", True), ("pattern-2", True))]
    found = live_retrieval(fake, [update(1, ("pattern-2", True))])
    assert found["accepted"] == {"searches": 1, "all_found": 0, "one_found": 1}
    assert found["rank"]["random_order_would_give"] == 1.0


def test_a_row_without_a_pattern_and_an_update_live_does_not_have():
    fake = [update(1, P2, P1), update(2, P1)]
    found = live_retrieval(fake, [update(1, (None, False), P1)])
    assert found["rank"]["live_first_is_accepted"] == 0
    assert found["rank"]["ranks"] == {"2/2": 1}  # the row that names no pattern keeps its place
    assert found["returned"]["all_stored_patterns"] == 0
    assert found["accepted"] == {"searches": 2, "all_found": 1, "one_found": 1}


def test_it_measures_nothing_without_patterns_or_with_more_than_the_search_asks_for():
    nothing = live_retrieval([update(1)], [update(1)])
    assert nothing["patterns"] == 0
    assert "nothing to measure" in render_live_retrieval(nothing)[0]
    many = [update(n, (f"pattern-{n}", True)) for n in range(RECALL_LIMIT + 1)]
    assert live_retrieval(many, many) == {"defined": False, "patterns": RECALL_LIMIT + 1}
    assert "not measured" in render_live_retrieval(live_retrieval(many, many))[0]


def test_fakemeko_returns_every_stored_pattern_so_hit_at_3_cannot_fail(runs):  # noqa: F811
    """The statement of docs/agreement.md, on a whole world: at each search FakeMeko returns exactly the
    patterns confirmed by then, and no more are confirmed than the search asks for."""
    fake, _ = runs
    summary = json.loads((fake / "summary.json").read_text("utf-8"))
    world, _ = asyncio.run(replay_world(summary["seed"]))
    confirmed = [item.confirmed_at for item in feed_from_campaigns(world.campaigns)]
    assert len(confirmed) == len(summary["stats"]["feed_items"]) == RECALL_LIMIT
    sizes = set()
    for trace in read_jsonl(fake / "trace.jsonl"):
        if not any(o["signals"] for o in trace["observations"]):
            continue  # an exact identifier alone: it searched nothing
        found = [m["pattern_id"] for m in trace["memories_used"] if m["pack"] == "patterns"]
        stored = sum(at < epoch(trace["ts"]) for at in confirmed)
        assert sorted(found) == [f"pattern-{n + 1}" for n in range(stored)]
        sizes.add(stored)
    assert sizes == {0, 1, 2, 3}


def test_the_report_carries_them_beside_the_protocol_s_two_numbers(runs):  # noqa: F811
    fake, live = runs
    whole = agree(fake, live)
    searches = whole["live_retrieval"]["returned"]["searches"]
    assert whole["live_retrieval"]["returned"]["all_stored_patterns"] == searches > 0
    lost = next(t["event_id"] for t in read_jsonl(live / "trace.jsonl") if accepted(t))

    def lose(traces):  # live Meko brings back nothing for one update that had an accepted pattern
        for trace in traces:
            if trace["event_id"] == lost:
                trace["memories_used"] = [m for m in trace["memories_used"] if m["pack"] == "signals"]

    edit_trace(live, lose)
    report = agree(fake, live)
    assert report["retrieval"]["hit_at_3"] == 1.0
    found = report["live_retrieval"]
    assert found["returned"]["all_stored_patterns"] == searches - 1
    assert found["accepted"]["one_found"] == found["accepted"]["searches"] - 1
    assert report["decisions"] == whole["decisions"]
    printed = render(report)
    assert "hit@3 cannot fail" in printed
    assert f"every stored pattern returned: {searches - 1} of {searches}" in printed
    # The protocol's own measure keeps its fields.
    assert set(report["retrieval"]) == {
        "hit_at_3", "hits", "live_updates_with_accepted_pattern", "misses_without_fake_update",
        "live_updates", "fake_updates", "matched_updates", "live_only_updates", "fake_only_updates",
        "fake_updates_accepting_a_pattern_live_did_not",
    }  # fmt: skip
