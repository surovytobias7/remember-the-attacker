"""``rta second`` (rta.detect.second, docs/second-detector.md): the two detectors, the count, and the page's
numbers against the committed file. FakeMeko and rules agents only."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.detect import second
from rta.detect.features import epoch
from rta.detect.second import (
    IDENTIFIERS,
    NO_REUSE,
    NORMAL,
    ONE,
    PLAIN_LIST,
    REBUILD,
    ROWS,
    SECOND,
    TODAY,
    WITHOUT,
)

DOCS = Path(__file__).parents[1] / "docs"
PAGE = (DOCS / "second-detector.md").read_text("utf-8")
TEXT = " ".join(PAGE.split())
COUNTED = json.loads((DOCS / "results" / "second-detector.json").read_text("utf-8"))
TOTAL = {kind: COUNTED["kinds"][kind]["total"] for kind in (NORMAL, NO_REUSE)}
CAMPAIGNS = {
    kind: [c for row in COUNTED["kinds"][kind]["worlds"] for c in row["campaigns"]] for kind in TOTAL
}
CUTOFF = 72


@pytest.fixture(scope="module")
def world() -> second.World:
    return second.read(NORMAL, 100)


@pytest.fixture(scope="module")
def runs(world: second.World) -> dict[str, Any]:
    return {row: asyncio.run(second.replay_offline(world, row)) for row in ROWS}


# ----- the two detectors --------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [NORMAL, NO_REUSE])
@pytest.mark.parametrize("seed", [0, 1, 2, 3, 22, 99, 120])
def test_only_development_worlds_are_read(kind: str, seed: int) -> None:
    with pytest.raises(ValueError, match="a seed from 100 to 119"):
        second.read(kind, seed)


def test_no_returning_campaign_is_split_between_the_detectors() -> None:
    """The rule says so for all 40 worlds, and that three attacks are confirmed in each."""
    days = []
    for kind in TOTAL:
        for seed in second.SEEDS:
            there = second.read(kind, seed)
            at = {e["event_id"]: epoch(e["ts"]) for e in there.events}
            begins = [min(at[i] for i in c["event_ids"]) for c in there.truth.campaigns if c["wave"] == 2]
            assert len(begins) == 6
            assert min(begins) > second.handover(there)
            assert len(second.feed_from_campaigns(there.truth.campaigns)) == 3
            days.append((second.handover(there) - epoch(there.events[0]["ts"][:10] + "T00:00:00Z")) / 86400)
    assert (int(min(days)), int(max(days))) == (6, 12)
    assert "the first 6 to 12 days of events" in TEXT


def test_the_second_detector_gets_only_what_comes_after(world: second.World, runs: dict[str, Any]) -> None:
    start = second.handover(world)
    later = [e["event_id"] for e in world.events if epoch(e["ts"]) > start]
    assert 0 < len(later) < len(world.events)
    assert [d["event_id"] for d in runs[ONE].decisions] == [e["event_id"] for e in world.events]
    for row in SECOND:
        assert [d["event_id"] for d in runs[row].decisions] == later
        assert runs[row].stats["feed_items"] == []
        # Nothing that a decision cites is from before.
        assert {i for d in runs[row].decisions for i in d["evidence_ids"]} <= set(later)
    assert runs[WITHOUT].stats["memory_recalls"] == 0


def matched(result: Any) -> set[tuple[str, str]]:
    return {
        (p["pattern_id"].split("/")[0], p["how"])
        for line in result.traces for p in line["guard"]["pattern_matches"]
    }  # fmt: skip


def test_the_rows_differ_in_what_reaches_the_second_detector(runs: dict[str, Any]) -> None:
    assert matched(runs[WITHOUT]) == matched(runs[TODAY]) == set()
    assert matched(runs[REBUILD]) == matched(runs[PLAIN_LIST]) == {("detector-1", "behaviour")}
    assert ("detector-1", "indicator") in matched(runs[IDENTIFIERS])
    assert {who for who, _ in matched(runs[IDENTIFIERS])} == {"detector-1"}
    # Without the rebuild the patterns come back from the datapack too, and none is accepted.
    back = [m for line in runs[TODAY].traces for m in line["memories_used"] if m["pack"] == "patterns"]
    assert back
    assert not [m for m in back if m["verified"]]


def test_the_plain_list_is_shared_and_has_no_search() -> None:
    one = second.SharedList("detector-1")
    asyncio.run(one.write_pattern("k", "text", {"pattern_id": "pattern-1"}))
    two = second.SharedList("detector-2", one)
    assert [h.id for h in asyncio.run(two.recall_pattern_candidates("anything", 0)).hits] == ["k"]
    assert (one.run_id, two.run_id) == ("detector-1", "detector-2")
    assert not second.SharedList("detector-3").patterns


# ----- the count ----------------------------------------------------------------------------------


def test_the_count_is_what_the_decisions_say(world: second.World, runs: dict[str, Any]) -> None:
    row = second.compare(world, runs)
    start = second.handover(world)
    victims = {c["victim_account_id"] for c in second.generate_stress(100, second.MAIN).campaigns}
    genuine = {a["account_id"] for a in world.accounts} - victims
    assert row["genuine_customers"] == len(genuine) == 134
    returning = [c for c in world.truth.campaigns if c["wave"] == 2]
    assert [c["campaign_id"] for c in row["campaigns"]] == [c["campaign_id"] for c in returning]
    for name, result in runs.items():
        flagged = {d["event_id"] for d in result.decisions if d["score"] >= CUTOFF}
        for campaign, found in zip(returning, row["campaigns"], strict=True):
            ids = campaign["event_ids"]
            before = ids[: ids.index(campaign["completion"]["event_id"])]
            assert (found[name] is not None) == bool(flagged & set(before))
        customers = {
            d["account_id"] for d in result.decisions if d["event_id"] in flagged and epoch(d["ts"]) > start
        }
        assert row["genuine_flagged"][name] == len(customers & genuine)
    # The one detector's flags from before the handover are left out.
    early = [d for d in runs[ONE].decisions if d["score"] >= CUTOFF and epoch(d["ts"]) <= start]
    assert early


@pytest.mark.parametrize("processes", [1, 2])
def test_the_committed_counts_come_out_again(processes: int) -> None:
    seeds = (100, 106) if processes == 1 else (117,)
    again = second.study(seeds, processes)
    for kind, found in again["kinds"].items():
        committed = COUNTED["kinds"][kind]
        assert found["worlds"] == [row for row in committed["worlds"] if row["seed"] in seeds]
        assert found["variant"] == committed["variant"]
    assert again["example"] == COUNTED["example"]
    assert again["cutoff"] == COUNTED["cutoff"] == CUTOFF


def test_the_totals_are_the_worlds_added_up() -> None:
    for kind, total in TOTAL.items():
        rows = COUNTED["kinds"][kind]["worlds"]
        assert [row["seed"] for row in rows] == list(second.SEEDS)
        assert second.total(rows) == total
        assert (total["campaigns"], total["genuine_customers"]) == (120, 2680)


def test_the_command_prints_the_count_and_writes_it(monkeypatch, capsys, tmp_path) -> None:
    monkeypatch.setattr(second, "study", partial(second.study, (100,)))
    assert main(["second", "--processes", "1", "--out", str(tmp_path)]) == 0
    said = capsys.readouterr().out
    written = json.loads((tmp_path / "second-detector.json").read_text("utf-8"))
    printed = [line.split()[-2:] for line in said.splitlines() if line.startswith("(b) with Meko")]
    totals = [written["kinds"][kind]["total"] for kind in TOTAL]
    assert printed == [[str(t["caught"][REBUILD]), str(t["genuine_flagged"][REBUILD])] for t in totals]
    assert "campaign W2-03 at ev-01545" in said
    assert "not a result of the study" in said
    assert main(["second", "--processes", "0", "--out", str(tmp_path / "none")]) == 2
    assert not (tmp_path / "none").exists()


# ----- the page -----------------------------------------------------------------------------------


def tables() -> list[list[list[str]]]:
    found = re.findall(r"(?:^\|.*\|\n)+", PAGE, re.MULTILINE)
    return [
        [[c.strip().replace("*", "") for c in line.strip("|\n").split("|")] for line in t.splitlines()[2:]]
        for t in found
    ]


def test_the_page_s_tables_are_the_committed_counts() -> None:
    short, _, _, normal, no_reuse, playbooks, example = tables()
    assert [line[1:] for line in short] == [
        [str(TOTAL[kind][what][row]) for kind in TOTAL for what in ("caught", "genuine_flagged")]
        for row in (ONE, WITHOUT, TODAY, REBUILD)
    ]
    for table, total in ((normal, TOTAL[NORMAL]), (no_reuse, TOTAL[NO_REUSE])):
        assert [line[1:] for line in table] == [
            [str(n) for n in (total["caught"][row], *total["evidence"][row].values(),
                              total["genuine_flagged"][row])]
            for row in (ONE, WITHOUT, TODAY, REBUILD, IDENTIFIERS, PLAIN_LIST)
        ]  # fmt: skip
        assert list(total["evidence"][ONE]) == ["indicator", "behaviour", "corroboration", "none"]
    assert {line[0][:2]: line[1:] for line in playbooks} == {
        name: [str(row["campaigns"]), *(str(TOTAL[kind]["by_playbook"][name][which])
                                        for kind in TOTAL for which in (TODAY, REBUILD))]
        for name, row in TOTAL[NORMAL]["by_playbook"].items()
    }  # fmt: skip
    assert [[cell.strip("`") for cell in line] for line in example] == [
        [p["pattern_id"], p["confirmed_by"]["feed_id"], p["confirmed_by"]["run"]]
        for p in COUNTED["example"]["patterns"]
    ]


def only(kind: str, there: str, not_there: str) -> list[dict[str, Any]]:
    return [c for c in CAMPAIGNS[kind] if c[there] and not c[not_there]]


def test_the_page_s_sentences_are_the_committed_counts() -> None:
    caught = {kind: total["caught"] for kind, total in TOTAL.items()}
    flagged = {kind: total["genuine_flagged"] for kind, total in TOTAL.items()}
    more = {kind: only(kind, REBUILD, TODAY) for kind in TOTAL}
    gained = {kind: len(found) for kind, found in more.items()}
    resets = {kind: Counter(c["playbook"] for c in found)["A5"] for kind, found in more.items()}
    against = {kind: total["rebuild_against_no_rebuild"] for kind, total in TOTAL.items()}
    lost = len(only(NORMAL, ONE, REBUILD))
    identifiers = len(only(NORMAL, IDENTIFIERS, REBUILD))
    assert {flagged[kind][REBUILD] - flagged[kind][TODAY] for kind in TOTAL} == {2}
    assert {(flagged[kind][REBUILD], flagged[kind][TODAY]) for kind in TOTAL} == {(42, 40)}
    for said in (
        f"catches {gained[NORMAL]} more returning attackers in the normal worlds and {gained[NO_REUSE]} more"
        " in the others than on the same Meko without them (c), and flags 2 more genuine customers in each",
        f"Against no Meko at all (a) it is {len(only(NORMAL, REBUILD, WITHOUT))} and"
        f" {len(only(NO_REUSE, REBUILD, WITHOUT))} more, and"
        f" {flagged[NORMAL][REBUILD] - flagged[NORMAL][WITHOUT]} more genuine customers",
        f"(b) gets {gained[NORMAL]} of the {caught[NORMAL][ONE] - caught[NORMAL][TODAY]} catches",
        f"{identifiers} of the other {lost} need exact identifiers",
        f"{resets[NORMAL]} of the {gained[NORMAL]} and {resets[NO_REUSE]} of the {gained[NO_REUSE]} are the",
        f"the second one catches {caught[NORMAL][PLAIN_LIST]} and {caught[NO_REUSE][PLAIN_LIST]}",
        "It flags more genuine customers**, 42 against 40",
        f"it catches more in {against[NORMAL]['worlds_with_more']} of 20 worlds and as many in"
        f" {against[NORMAL]['worlds_with_as_many']}; without reuse more in"
        f" {against[NO_REUSE]['worlds_with_more']} and as many in {against[NO_REUSE]['worlds_with_as_many']}",
        f"So the {TOTAL[NORMAL]['evidence'][REBUILD]['behaviour']} catches with a pattern"
        f" ({TOTAL[NO_REUSE]['evidence'][REBUILD]['behaviour']} without reuse) are not all",
        f"The {gained[NORMAL]} and {gained[NO_REUSE]} above",
        f"they raise {caught[NORMAL][REBUILD]} to {caught[NORMAL][IDENTIFIERS]}, with the same"
        f" {flagged[NORMAL][IDENTIFIERS]} genuine customers flagged",
        f"still catches {len(only(NORMAL, ONE, IDENTIFIERS))} more in the normal worlds and"
        f" {len(only(NO_REUSE, ONE, IDENTIFIERS))} more in the others, and flags {flagged[NORMAL][ONE]}"
        f" genuine customers instead of {flagged[NORMAL][IDENTIFIERS]}",
    ):
        assert said in TEXT, said
    assert flagged[NORMAL][IDENTIFIERS] == flagged[NORMAL][REBUILD]
    assert flagged[NO_REUSE][REBUILD] - flagged[NO_REUSE][WITHOUT] == 4
    # What the plain list has besides comes from the search for other customers' cases.
    for kind in TOTAL:
        assert [c[PLAIN_LIST] for c in only(kind, PLAIN_LIST, REBUILD)] == ["corroboration"]
    assert [flagged[kind][PLAIN_LIST] - flagged[kind][REBUILD] for kind in TOTAL] == [1, 0]
    assert (
        "it brings one more catch in each kind of world, by another customer's case, and flags one more"
        in TEXT
    )
    assert caught[NO_REUSE][IDENTIFIERS] == caught[NO_REUSE][REBUILD]
    for kind in TOTAL:  # each row catches everything that the one before it does
        for less, greater in ((WITHOUT, TODAY), (TODAY, REBUILD), (REBUILD, IDENTIFIERS), (IDENTIFIERS, ONE),
                              (REBUILD, PLAIN_LIST)):  # fmt: skip
            assert not only(kind, less, greater)
        assert against[kind]["worlds_with_fewer"] == against[kind]["caught_only_without_it"] == 0


def test_what_the_rule_counts_against_the_idea_is_on_top() -> None:
    """The five points of the rule: which of them hold, from the counts, and the page says them first."""
    share = {
        kind: (t["caught"][REBUILD] - t["caught"][TODAY]) / (t["caught"][ONE] - t["caught"][TODAY])
        for kind, t in TOTAL.items()
    }
    holds = [
        any(t["caught"][REBUILD] <= t["caught"][TODAY] for t in TOTAL.values()),
        share[NORMAL] < 1 / 2,
        any(t["genuine_flagged"][REBUILD] > t["genuine_flagged"][TODAY] for t in TOTAL.values()),
        all(
            max(t["rebuild_against_no_rebuild"]["caught_only_with_it_by_playbook"].values())
            > 3 / 4 * t["rebuild_against_no_rebuild"]["caught_only_with_it"]
            for t in TOTAL.values()
        ),
        all(t["caught"][PLAIN_LIST] >= t["caught"][REBUILD] for t in TOTAL.values()),
    ]
    assert holds == [False, True, True, True, True]
    assert share[NO_REUSE] > 1 / 2
    top = PAGE[PAGE.index("## In short") : PAGE.index("## The rule")]
    assert top.count("\n- **") == sum(holds)
    assert "The other point of the rule does not hold against it" in top


def test_the_page_s_example_is_the_committed_one(world: second.World) -> None:
    found, there = COUNTED["example"], second.read(NO_REUSE, 100)
    (campaign,) = [c for c in there.truth.campaigns if c["campaign_id"] == found["campaign_id"]]
    events = {e["event_id"]: e for e in there.events}
    event, done = events[found["event_id"]], events[campaign["completion"]["event_id"]]
    assert event["payload"]["type"] == "payee_add"
    assert (done["payload"]["type"], done["payload"]["payee_id"]) == (
        "instant_transfer", event["payload"]["payee_id"],
    )  # fmt: skip
    assert found["action"] == "block"
    first = next(c for c in CAMPAIGNS[NO_REUSE][:6] if c[REBUILD] and not c[TODAY])
    assert first["campaign_id"] == found["campaign_id"] == "W2-03"
    assert found["playbook"] == "A5"
    scores = found["scores"]
    for said in (
        f"World {found['seed']}, no reuse, campaign {found['campaign_id']}, a help-desk reset",
        f"At event `{found['event_id']}`",
        f"Its score is {scores[REBUILD]}, so it is blocked, {found['minutes_before_the_harm']} minutes",
        f"The same event scores {scores[TODAY]} without the rebuild and {scores[WITHOUT]} without Meko",
    ):
        assert said in TEXT, said


def test_what_no_rebuild_adds_comes_from_the_second_detector_itself(runs: dict[str, Any]) -> None:
    """It writes and recalls signals too. One of detector 1's is never accepted."""
    accepted = 0
    for line in runs[TODAY].traces:
        for used in line["memories_used"]:
            accepted += used["verified"]
    assert accepted
    own = {i for line in runs[TODAY].traces for i in line["memories_written"]}
    recalled = {m["memory_id"]: m["verified"] for t in runs[TODAY].traces for m in t["memories_used"]
                if m["pack"] == "signals"}  # fmt: skip
    foreign = {i: ok for i, ok in recalled.items() if i not in own}
    assert foreign  # detector 1's signals do come back
    assert not any(foreign.values())
    # They take places of a search that has to choose; the plain list returns every signal.
    most = {
        row: max(sum(m["pack"] == "signals" for m in t["memories_used"]) for t in runs[row].traces)
        for row in (REBUILD, PLAIN_LIST)
    }
    assert most[REBUILD] <= 10 < most[PLAIN_LIST]
