"""``rta library`` (rta.detect.library, rta.detect.library_live, docs/pattern-library.md): the counts, the
page's numbers, and the live run's path rehearsed on FakeMeko. No live Meko call, no quota, no model."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import rta
from rta.cli import main
from rta.config import MekoMode, Settings
from rta.detect import library, library_live, live, replication, showcase
from rta.detect.behaviour import Step
from rta.detect.library import Asked, LibraryPattern, Update, WorldLibrary
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.memory import RECALL_LIMIT
from rta.detect.run import replay_world
from rta.detect.showcase import ShowcaseOptions
from rta.freeze import load_record
from rta.memory import FakeMeko, MekoError, TransportFailed
from rta.memory.ledger import allocation_for
from tests.test_live_january import RECORD, fail_once, move_clock
from tests.test_live_january_doc import parsed

DOCS = Path(__file__).parents[1] / "docs"
TEXT = (DOCS / "pattern-library.md").read_text("utf-8")
COUNTED = json.loads((DOCS / "results" / "pattern-library.json").read_text("utf-8"))
DECEMBER = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
ALLOCATION = allocation_for({"context_search": 53, "memory_add": 60})
OPTIONS = ShowcaseOptions(confirmed=True, datapacks=10)


@pytest.fixture(scope="module")
def two() -> list[WorldLibrary]:
    return [asyncio.run(library.read_world(seed)) for seed in (100, 101)]


@pytest.fixture
def frozen(monkeypatch):
    """The committed freeze record, which the tests otherwise do not see, and a day in December."""
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(replication, "load_record", lambda: record)
    unmetered(monkeypatch)
    move_clock(monkeypatch.setattr, DECEMBER)
    return monkeypatch


def unmetered(monkeypatch) -> None:
    """As on the server: the memory counts are not metered (docs/live-day.md, step 3)."""
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")


# ----- the counts, by hand ------------------------------------------------------------------------


def steps(*delays: int, device: str = "new_device") -> tuple[Step, ...]:
    channels = ("login", "support", "device", "transaction")
    return tuple(
        Step(channel, frozenset({f"{channel}:{device}"}), delay, f"{channel}-{delay}")
        for channel, delay in zip(channels, delays, strict=True)
    )


def pattern(name: str, seed: int, crew: str, playbook: str, how: tuple[Step, ...]) -> LibraryPattern:
    return LibraryPattern(name, seed, name, {"pattern_id": name}, how, f"W1-{name}", crew, playbook)


FAST, SLOW = steps(0, 60, 120, 180), steps(0, 60, 120, 180, device="other")
BY_HAND = {
    p.pattern_id: p
    for p in (
        pattern("own", 1, "harbor", "A4", FAST),
        pattern("own-other-crew", 1, "static", "A1", FAST),
        pattern("foreign", 2, "harbor", "A4", FAST),
        pattern("never", 2, "static", "A1", SLOW),
        pattern("nor-this", 2, "static", "A2", SLOW),
    )
}


def update(case: str, accepted: set[str], crew: str | None = "harbor", playbook: str | None = "A4") -> Update:
    return Update(1, case, f"ev-{case}", "query", FAST, frozenset(accepted), crew is not None, crew, playbook)


def test_the_measures_count_what_the_rule_says():
    ok = frozenset({"own", "own-other-crew", "foreign"})
    for name, one in BY_HAND.items():
        assert library.accepts(one, FAST) is (name in ok)
    asked = [
        Asked(update("a", {"own"}), ("never", "foreign", "own-other-crew"), ok),  # rank 2, not the own one
        Asked(update("a", {"own"}), ("own", "never", "nor-this"), ok),  # rank 1, the own one: the same case
        Asked(update("b", {"own"}), ("never", "nor-this"), ok, ("never", "nor-this", "x", "own", "foreign")),
        Asked(update("c", {"own-other-crew"}, None, None), ("own-other-crew", "own", "never"), ok),  # genuine
        # Accepted in the replay, but only another crew's: never asked for the own crew's pattern.
        Asked(update("d", {"own-other-crew"}), ("own-other-crew", "never", "nor-this"), ok),
    ]
    counted = library.measure(asked, BY_HAND, 5)
    assert counted["hit_at_3"] == {"updates": {"found": 4, "of": 5}, "cases": {"found": 3, "of": 4}}
    assert counted["rank"] == {"updates": {"1": 3, "2": 1, "3": 0}, "cases": {"1": 3, "2": 0, "3": 0}}
    assert counted["missed"] == {"updates": 1, "ranks_in_the_whole_list": [4]}
    # Without the whole list, as on live Meko, the miss still counts and its rank is unknown.
    unranked = library.measure([replace(a, ranking=()) for a in asked], BY_HAND, 5)
    assert unranked["missed"] == {"updates": 1, "ranks_in_the_whole_list": None}
    assert unranked == {**counted, "missed": unranked["missed"]}
    assert counted["accepted_patterns_mean"] == 3.0
    # Three of five always hold one of three accepted ones.
    assert counted["random_pick"] == {"updates": 5.0, "cases": 4.0}
    assert counted["own_crew"] == {"updates": {"found": 1, "of": 3}, "cases": {"found": 1, "of": 2}}
    assert counted["right_playbook"] == {"updates": {"found": 2, "of": 3}, "cases": {"found": 1, "of": 2}}
    # Every case, whether its replay accepted a pattern or not.
    others = [Asked(update("e", set(), None, None), ("never",), frozenset({"own"})),
              Asked(update("f", set()), ("never",), frozenset())]  # fmt: skip
    assert library.everyone([*asked, *others]) == {
        "attack": {"cases": 4, "search": 2, "check_all": 3},
        "genuine": {"cases": 2, "search": 1, "check_all": 2},
    }


def test_a_random_pick_and_the_growing_library():
    assert library.random_pick(1, 3) == 1
    assert library.random_pick(1, 60) == pytest.approx(3 / 60)
    assert library.random_pick(0, 60) == 0
    assert library.random_pick(58, 60) == 1
    assert library.members(100, 3) == (100,)
    assert library.members(118, 15) == (100, 101, 102, 118, 119)
    assert library.members(107, 60) == library.SEEDS
    asked_by = Counter(seed for own in library.SEEDS for seed in library.members(own, 30))
    assert set(asked_by.values()) == {10}  # every world is added equally often
    for size in (0, 4, 63):
        with pytest.raises(ValueError, match="a library holds"):
            library.members(100, size)


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 22, 99, 120])
def test_only_development_worlds_are_read(seed, monkeypatch):
    monkeypatch.setattr(library, "replay_world", lambda *a, **k: pytest.fail("a world was replayed"))
    with pytest.raises(ValueError, match="development worlds only"):
        asyncio.run(library.read_world(seed))


def test_a_world_gives_its_patterns_and_its_updates_before_wave_3(two):
    world, result = asyncio.run(replay_world(100))
    found = two[0]
    fed = [c for c in world.campaigns if c["analyst_confirmed"]]
    assert sorted(p.campaign for p in found.patterns) == sorted(c["campaign_id"] for c in fed)
    assert [p.pattern_id for p in found.patterns] == [f"seed-100:pattern-{n}" for n in (1, 2, 3)]
    assert all(p.metadata["pattern_id"] == p.pattern_id for p in found.patterns)
    when, end = {e["event_id"]: e["ts"] for e in world.events}, library.wave_3_starts(world)
    label = {row["event_id"]: row for row in world.labels}
    assert min(row["wave"] for i, row in label.items() if row["is_attack"] and when[i] >= end) == 3
    cases: dict[str, set[str]] = {}
    for decision in result.decisions:
        cases.setdefault(decision["case_id"], set()).add(decision["event_id"])
    own = {event_id for c in fed for event_id in c["event_ids"]}
    searched = [t for t in result.traces if t["ts"] < end and any(o["signals"] for o in t["observations"])]
    kept = {u.event_id for u in found.updates}
    assert kept == {t["event_id"] for t in searched if not cases[t["case_id"]] & own}
    for one in found.updates:
        assert when[one.event_id] < end
        attacks = {
            label[i]["campaign_id"] for i in cases[one.case_id] if label[i]["is_attack"] and when[i] < end
        }
        assert one.attack is bool(attacks)
    accepted = {
        t["event_id"] for t in searched
        if any(m["pack"] == "patterns" and m["verified"] for m in t["memories_used"])
    }  # fmt: skip
    assert {u.event_id for u in found.updates if u.accepted_in_replay} == accepted & kept
    assert found.left_out == len(accepted - kept)


def test_a_stuffing_run_of_a_library_campaign_is_left_out_too():
    """Its failed sign-ins are on other customers' accounts, and not among the campaign's own events."""
    world, result = asyncio.run(replay_world(116))
    fed = {c["campaign_id"] for c in world.campaigns if c["analyst_confirmed"]}
    stuffed = {
        row["event_id"] for row in world.labels if row["campaign_id"] in {f"{c}-stuffing" for c in fed}
    }
    cases = {d["case_id"] for d in result.decisions if d["case_id"] and d["event_id"] in stuffed}
    searched = {t["case_id"] for t in result.traces if any(o["signals"] for o in t["observations"])}
    kept = {u.case_id for u in asyncio.run(library.read_world(116)).updates}
    assert len(cases & searched) == 2
    assert not cases & kept


def test_what_is_computed_again_must_be_what_the_replay_did(monkeypatch):
    monkeypatch.setattr(library, "accepts", lambda pattern, case_steps: False)
    with pytest.raises(library.LibraryError, match="not the verdict of the replay"):
        asyncio.run(library.read_world(100))
    monkeypatch.undo()
    monkeypatch.setattr(library, "behaviour", lambda names: "something else")
    with pytest.raises(library.LibraryError, match="not the query the replay asked"):
        asyncio.run(library.read_world(100))


# ----- the page -----------------------------------------------------------------------------------


def test_the_committed_counts_and_the_run_s_cost_are_counted_again(monkeypatch, tmp_path):
    """All 20 worlds, at the size that the page is about (the other sizes take longer)."""
    record = load_record(Path(rta.__file__).with_name("tuning-freeze.json"))
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    unmetered(monkeypatch)
    worlds = [asyncio.run(library.read_world(seed)) for seed in library.SEEDS]
    again = asyncio.run(library.study(worlds, (60,)))
    assert again.pop("sizes") == {"60": COUNTED["sizes"]["60"]}
    assert again == {name: value for name, value in COUNTED.items() if name != "sizes"}
    plan = library_live.plan_of(worlds)
    run = asyncio.run(library_live.rehearse(plan, tmp_path, ShowcaseOptions(), Settings()))
    rows = re.findall(r"^\| `(\w+)` \| (\d+) \| (\d+) \|$", TEXT, re.MULTILINE)
    assert {name: (int(calls), int(cap)) for name, calls, cap in rows} == {
        bucket: (n, run["allocation"][bucket]) for bucket, n in run["used"].items() if n
    }
    assert f"It takes about {run['live_minutes']} minutes" in TEXT
    assert run["used"]["context_search"] <= 120  # the rule's limit
    # A dry run is FakeMeko against FakeMeko, and both are the offline count.
    for name in ("hit_at_3", "rank", "own_crew", "right_playbook", "random_pick"):
        assert run["this_run"][name] == run["fakemeko"][name] == COUNTED["sizes"]["60"][name]
    assert run["incomplete"] == []


def test_the_page_s_tables_are_the_committed_counts():
    tables = re.findall(r"(?:^\|.*\|\n)+", TEXT, re.MULTILINE)
    rows = [
        [[c.strip() for c in line.strip("|\n").split("|")] for line in t.splitlines()[2:]] for t in tables
    ]

    def of(count: dict[str, int]) -> str:
        return f"{count['found']} of {count['of']}"

    sizes = COUNTED["sizes"]
    assert list(sizes) == ["3", "6", "15", "30", "60"]
    assert rows[0] == [
        [n, of(c["hit_at_3"]["updates"]), ", ".join(str(r) for r in c["rank"]["updates"].values()),
         of(c["hit_at_3"]["cases"]), str(c["random_pick"]["updates"]), str(c["accepted_patterns_mean"])]
        for n, c in sizes.items()
    ]  # fmt: skip
    assert rows[1] == [
        [n, *(of(c[name][unit]) for name in ("own_crew", "right_playbook") for unit in ("updates", "cases"))]
        for n, c in sizes.items()
    ]
    turned = {n: c["opposite_order"] for n, c in sizes.items()}
    assert rows[3] == [
        [n, of(c["hit_at_3"]["updates"]), ", ".join(str(r) for r in c["rank"]["updates"].values()),
         of(c["own_crew"]["updates"]), of(c["own_crew"]["cases"])]
        for n, c in turned.items()
    ]  # fmt: skip
    assert all(c["hit_at_3"] == sizes[n]["hit_at_3"] for n, c in turned.items())
    orders, two = COUNTED["shuffled_orders"], (sizes["60"], turned["60"])
    assert (orders["orders"], orders["patterns"]) == (30, 60)
    spans = [f"{least} to {most}" for least, most in
             (orders[name] for name in ("hit_at_3", "hit_at_3_cases", "rank_1", "own_crew"))]  # fmt: skip
    assert [row[1:] for row in rows[4]] == [
        [*(str(c["hit_at_3"]["updates"]["found"]) for c in two), spans[0]],
        [*(str(c["hit_at_3"]["cases"]["found"]) for c in two), spans[1]],
        [*(str(c["rank"]["updates"]["1"]) for c in two), spans[2]],
        [*(str(c["own_crew"]["updates"]["found"]) for c in two), spans[3]],
    ]
    everyone = {n: c["everyone"] for n, c in sizes.items()}
    assert rows[2] == [
        [n, *(str(c[who][how]) for who in ("attack", "genuine") for how in ("search", "check_all"))]
        for n, c in everyone.items()
    ]
    text, last = " ".join(TEXT.split()), sizes["60"]
    picked, all_cases, between = last["random_pick"], last["everyone"], COUNTED["shuffled_orders"]
    for said in (
        f"{COUNTED['updates_asked']} updates of {last['hit_at_3']['cases']['of']} cases were asked,"
        f" {COUNTED['attack_updates_asked']} of them of attacks",
        f"Another {COUNTED['left_out_own_case']} were left out",
        f"have only {COUNTED['different_texts']} different texts",
        f"ask only {COUNTED['different_queries_asked']} different queries",
        f"asks the {COUNTED['different_queries_asked']} different queries",
        f"for {picked['updates']:.0f} updates (76%), and for {picked['cases']} of the",
        f"code accepts {last['accepted_patterns_mean']:.0f} of the 60",
        f"all {all_cases['attack']['cases']} attack cases and {all_cases['genuine']['cases']} genuine",
        f"one first for {between['rank_1'][0]} to {between['rank_1'][1]} of the 224",
        f"they are {last['hit_at_3']['updates']['found']}, {last['hit_at_3']['cases']['found']} and"
        f" {picked['updates']:.0f}",
    ):
        assert said in text, said
    assert last["missed"] == {"updates": 5, "ranks_in_the_whole_list": [4, 4, 4, 5, 5]}


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT)
    assert {args.command for args in given} == {"library"}
    assert [(args.check, args.live_confirm) for args in given] == [
        (False, False), (True, False), (False, True), (False, False),  # the last one is in a sentence
    ]  # fmt: skip
    assert "\nRTA_MEKO_MODE=live uv run rta library --check" in TEXT


# ----- the live run's path, on FakeMeko -------------------------------------------------------------


def backend(tmp_path: Path) -> Any:
    return live._Backend(Settings(), tmp_path / "dry")


def go(tmp_path: Path, worlds: list[WorldLibrary], options: ShowcaseOptions = OPTIONS) -> dict[str, Any]:
    """The live run's path with every refusal."""
    body = library_live._body(library_live.plan_of(worlds))
    there = backend(tmp_path)
    record = asyncio.run(
        showcase.guarded(library_live.KIND, body, tmp_path / "out", there, ALLOCATION, options, refuse=True)
    )
    return {**record, "fake": there.fake}


def test_the_plan_asks_each_text_once_and_the_most_used_first(two):
    plan = library_live.plan_of(two)
    used = Counter(u.query for w in two for u in w.updates if u.accepted_in_replay)
    assert sorted(plan.queries) == sorted(used)
    assert [used[q] for q in plan.queries] == sorted(used.values(), reverse=True)
    assert [p.pattern_id for p in plan.patterns] == [
        f"seed-{s}:pattern-{n}" for s in (100, 101) for n in (1, 2, 3)
    ]


def test_a_run_stores_the_library_and_counts_like_the_study(frozen, tmp_path, two):
    record = go(tmp_path, two)
    fake, plan = record["fake"], library_live.plan_of(two)
    (run,) = backend(tmp_path).log().runs()
    assert (run.world, run.status, len(run.datapacks)) == ("library/dev-100-119/live", "completed", 1)
    stored = list(fake.memories[run.datapacks[0]].values())
    assert [(m.text, m.metadata) for m in stored] == [
        (p.text, {**p.metadata, "rta_key": p.pattern_id}) for p in plan.patterns
    ]
    assert record["memories"] == {"patterns": 6}
    assert record["datapack_names"]["patterns"].startswith("rta-library-20261228T")
    asked = [a["query"] for tool, a in fake.calls if tool == "context_search"][1:]  # the probe comes first
    assert asked == [*plan.queries, *plan.queries[:10]]
    assert all(a["limit"] == RECALL_LIMIT for t, a in fake.calls[-20:] if t == "context_search")
    assert record["used"]["context_search"] == 1 + len(asked)
    assert record["used"]["memory_add"] == 6
    lines = [json.loads(line) for line in backend(tmp_path).ledger_file.read_text("utf-8").splitlines()]
    assert {line["pool"] for line in lines} == {"library"}
    assert record["waits"]["waits"] == 1  # one settle wait, between the last write and the first search
    assert record["waits"]["waited_seconds"] == pytest.approx(14, abs=1)
    study = asyncio.run(library.study(two, (6,)))
    for name in ("hit_at_3", "rank", "own_crew", "right_playbook"):
        assert record["this_run"][name] == record["fakemeko"][name] == study["sizes"]["6"][name]
    assert record["answers"]["same_patterns_as_fakemeko"]["3"] == len(plan.queries)
    assert (record["answers"]["repeats_the_same"], record["incomplete"]) == (10, [])
    saved = Path(record["directory"])
    assert json.loads((saved / "live.json").read_text("utf-8"))["status"] == "completed"
    kept = [json.loads(line) for line in (saved / "answers.jsonl").read_text("utf-8").splitlines()]
    assert [row["query"] for row in kept] == asked
    assert all(len(row["answer"]) == RECALL_LIMIT for row in kept)


def test_another_ranking_gives_other_counts(frozen, tmp_path, two):
    """A search that returns the worst two patterns, and one row that names none of ours."""
    original = FakeMeko._context_search

    def worst(self, args):
        if args["limit"] != RECALL_LIMIT or self is not worst.here:
            return original(self, args)
        rows = original(self, {**args, "limit": 60})["results"]
        stranger = {**rows["memory"][0], "metadata": {}}
        return {"results": {**rows, "memory": [stranger, *rows["memory"][:-2:-1]]}}

    made = live._Backend.open

    def opened(self, *args, **kwargs):
        gateway = made(self, *args, **kwargs)
        worst.here = self.fake  # the run's own FakeMeko, not the one it is compared with
        return gateway

    frozen.setattr(live._Backend, "open", opened)
    frozen.setattr(FakeMeko, "_context_search", worst)
    record = go(tmp_path, two)
    answers, texts = record["answers"], record["asked"]["texts"]
    assert record["fakemeko"]["hit_at_3"]["updates"]["found"] == 24
    assert record["this_run"]["hit_at_3"]["updates"]["found"] < 24
    assert answers["fewer_than_three"] == answers["hits_outside_the_library"] == texts
    assert answers["same_patterns_as_fakemeko"]["3"] == 0
    hits = record["this_run"]["hit_at_3"]["updates"]["found"]
    assert record["this_run"]["missed"] == {"updates": 25 - hits, "ranks_in_the_whole_list": None}
    assert record["fakemeko"]["missed"] == {"updates": 1, "ranks_in_the_whole_list": [4]}
    assert record["incomplete"] == []  # an answer that is worse is an answer


def test_a_text_without_an_answer_is_listed_and_left_out_on_both_sides(frozen, tmp_path, two):
    fail_once(frozen, "context_search", MekoError("context_search", "broken", "INTERNAL"), at=3)
    record = go(tmp_path, two)
    lost = library_live.plan_of(two).queries[1]
    left_out = sum(u.query == lost for w in two for u in w.updates if u.accepted_in_replay)
    assert record["status"] == "completed"
    assert record["incomplete"] == [
        f"texts without an answer: 1 of {record['asked']['texts']}",
        f"updates without an answer: {left_out} of 25",
        "texts asked again: 9 of 10",
    ]
    for side in ("this_run", "fakemeko"):
        assert record[side]["hit_at_3"]["updates"]["of"] == 25 - left_out


def test_an_interrupted_run_keeps_the_answers_it_paid_for(frozen, tmp_path, two):
    fail_once(frozen, "context_search", KeyboardInterrupt(), at=6)  # the probe, then four answers
    with pytest.raises(KeyboardInterrupt):
        go(tmp_path, two)
    (run,) = backend(tmp_path).log().runs()
    assert (run.status, run.reason) == ("failed", "interrupted: KeyboardInterrupt")
    kept = (tmp_path / "out" / run.run_id / "answers.jsonl").read_text("utf-8").splitlines()
    assert [json.loads(row)["query"] for row in kept] == list(library_live.plan_of(two).queries[:4])


def test_a_library_that_is_not_whole_fails_before_the_first_search(frozen, tmp_path, two):
    fail_once(frozen, "memory_add", TransportFailed("memory_add", "connection lost"), at=2)
    with pytest.raises(LiveRunFailed, match="write in doubt"):
        go(tmp_path, two)
    (run,) = backend(tmp_path).log().runs()
    assert (run.status, run.repeatable) == ("failed", False)
    lines = [json.loads(line) for line in backend(tmp_path).ledger_file.read_text("utf-8").splitlines()]
    assert sum(line["bucket"] == "context_search" for line in lines) == 1  # the probe


def test_it_has_the_showcase_s_refusals(frozen, tmp_path, two):
    checks = showcase.Checks(
        library_live.KIND, backend(tmp_path), ShowcaseOptions(datapacks=39), ALLOCATION, DECEMBER
    )
    assert checks.slots() == "39 of 50 used, 1 needed, 10 kept for the live replication"
    go(tmp_path, two)
    for why, options in (
        ("the library ran before", OPTIONS),
        ("give --datapacks N", ShowcaseOptions(confirmed=True, again="x")),
        ("40 datapacks, 1 new and 10 kept", ShowcaseOptions(confirmed=True, again="x", datapacks=40)),
        ("balance in context_search", ShowcaseOptions(True, 10, {"context_search": 2450}, "x")),
    ):
        with pytest.raises(LiveRunRefused, match=why):
            go(tmp_path, two, options)
    move_clock(frozen.setattr, datetime(2027, 1, 4, 9, 0, tzinfo=UTC))
    with pytest.raises(LiveRunRefused, match="kept for the live replication, and its worlds 3, 4, 5"):
        go(tmp_path / "later", two)
    # A showcase that ran before is no library run, and the other way round.
    assert "0 showcase runs before" in replace(checks, kind=showcase.kind_of(105)).runs()


# ----- the command --------------------------------------------------------------------------------


@pytest.fixture
def small(frozen):
    frozen.setattr(library, "SEEDS", (100, 101))
    frozen.setattr(library, "SIZES", (3, 6))
    return frozen


def test_the_dry_run_prints_the_count_and_spends_nothing(small, tmp_path, capsys):
    small.setenv("RTA_MEKO_MODE", "live")  # even so nothing leaves the machine without --live-confirm
    small.setattr(live, "open_gateway", lambda *a, **k: pytest.fail("a live gateway was opened"))
    assert main(["library", "--out", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert re.search(r"^6 +24 of 25 ", printed, re.MULTILINE)
    assert re.search(r"^6 patterns written in 30 random orders: top 3 \d+ to \d+, ", printed, re.MULTILINE)
    assert "completed on FakeMeko (a dry run)" in printed
    assert re.search(r"^top 3 holds an accepted pattern, updates +24 of 25 +24 of 25$", printed, re.MULTILINE)
    assert "not a result of the study" in printed
    assert set(json.loads((tmp_path / "out" / "offline.json").read_text("utf-8"))["sizes"]) == {"3", "6"}
    assert not Settings().ledger_file.parent.exists()


def test_the_check_and_the_confirmation(small, tmp_path, capsys):
    assert main(["library", "--check"]) == 1
    printed = capsys.readouterr().out
    assert "NO    settings: needs RTA_MEKO_MODE=live\n" in printed
    assert "The live library run would be refused" in printed
    assert main(["library", "--check", "--live-confirm"]) == 2
    assert main(["library", "--live-confirm", "--datapacks", "10"]) == 2
    assert "library run refused (nothing was spent): --live-confirm needs RTA_MEKO_MODE=live" in (
        capsys.readouterr().out
    )
    with pytest.raises(LiveRunRefused, match="never called from the tests"):
        showcase.check_live(
            "library run", Settings().model_copy(update={"meko_mode": MekoMode.LIVE}), OPTIONS
        )


def test_the_live_command_from_its_options_to_its_report(small, tmp_path, capsys):
    """``--live-confirm`` with FakeMeko where live Meko would be, and the refusal of the tests lifted."""
    made = live._Backend
    small.setattr(live, "_Backend", lambda settings, dry: made(settings, dry or tmp_path / "dry"))
    for module in (showcase, library_live):
        small.setattr(module, "check_live", lambda name, settings, options: None)
    command = ["library", "--live-confirm", "--datapacks", "10", "--out", str(tmp_path / "out")]
    assert main(command) == 0
    printed = capsys.readouterr().out
    assert ": completed on live Meko" in printed
    assert re.search(r"^ +live Meko +FakeMeko$", printed, re.MULTILINE)
    (run,) = backend(tmp_path).log().runs()  # the rehearsals before it have logs of their own
    assert (run.world, run.status) == ("library/dev-100-119/live", "completed")
    assert main(command) == 2
    assert "library run refused (nothing was spent): the library ran before" in capsys.readouterr().out
    write, calls = library_live.write_library, []

    async def short(gateway, patterns):  # Meko does not take one of the live run's, after two rehearsals
        calls.append(await write(gateway, patterns))
        return calls[-1] - (len(calls) == 3)

    small.setattr(library_live, "write_library", short)
    assert main([*command, "--again", "once more"]) == 3
    printed = capsys.readouterr().out
    assert "library run failed: only 5 of the 6 patterns were stored" in printed
    assert str(tmp_path / "out") in printed
