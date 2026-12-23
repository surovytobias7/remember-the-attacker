"""``rta noreuse`` (rta.detect.noreuse, rta.detect.noreuse_live, docs/no-reuse.md): the comparison, the page's
numbers, and the live run's path rehearsed on FakeMeko. No live Meko call, no quota, no model."""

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

from rta.cli import main
from rta.config import Settings
from rta.detect import live, noreuse, noreuse_live, replication, showcase, stress
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.noreuse import FAKE, NO_ANSWERS, NO_SEARCH, OFF, SHAPES
from rta.detect.recall_report import EXACT_KINDS
from rta.detect.showcase import ShowcaseOptions
from rta.freeze import load_record
from rta.memory import FakeMeko, MekoError, QuotaExhausted
from rta.memory.ledger import MONTHLY_CAPS, allocation_for
from rta.world.stress import generate_stress
from tests.test_live_january import RECORD, fail_once, move_clock
from tests.test_live_january_doc import parsed

DOCS = Path(__file__).parents[1] / "docs"
TEXT = (DOCS / "no-reuse.md").read_text("utf-8")
COUNTED = json.loads((DOCS / "results" / "no-reuse.json").read_text("utf-8"))
ROWS = {row["seed"]: row for row in COUNTED["worlds"]}
DECEMBER = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
OPTIONS = ShowcaseOptions(confirmed=True, datapacks=10)
WORDS = {"behaviour": "a recalled pattern", "corroboration": "another customer's case"}


@pytest.fixture(scope="module")
def world() -> noreuse.World:
    return noreuse.read_world(100)


@pytest.fixture(scope="module")
def runs(world) -> dict[str, Any]:
    return {shape: asyncio.run(noreuse.replay_offline(world, shape)) for shape in SHAPES}


@pytest.fixture
def frozen(monkeypatch):
    """The committed freeze record, which the tests otherwise do not see, and a day in December."""
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(replication, "load_record", lambda: record)
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")  # as on the server
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")
    move_clock(monkeypatch.setattr, DECEMBER)
    return monkeypatch


# ----- the worlds and the shapes ------------------------------------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 22, 99, 120])
def test_only_development_worlds_are_read(seed):
    with pytest.raises(ValueError, match="a seed from 100 to 119"):
        noreuse.read_world(seed)


def test_the_world_ends_before_wave_3_and_its_decisions_are_the_whole_month_s(world, runs):
    assert max(e["ts"] for e in world.events) < "2026-11-24T00:00:00Z"  # day 22, the first of wave 3
    assert {c["wave"] for c in world.truth.campaigns} == {1, 2}
    # What a replay gets has no attack of wave 3, and the count has none of its victims.
    whole = generate_stress(100, noreuse.VARIANT)
    wave = {r["event_id"]: r.get("wave") for r in whole.labels if r["is_attack"]}
    assert {wave.get(e["event_id"]) for e in world.events} == {None, 1, 2}
    assert len(world.accounts) == 150
    later = {c["victim_account_id"] for c in whole.campaigns if c["wave"] == 3}
    assert not later & {a["account_id"] for a in world.truth.accounts}
    for shape, memory in ((OFF, "off"), (FAKE, "patterns")):
        month = asyncio.run(stress.replay(whole, memory, "month")).decisions
        ours = [(d["event_id"], d["score"], d["case_id"]) for d in runs[shape].decisions]
        assert ours == [(d["event_id"], d["score"], d["case_id"]) for d in month[: len(ours)]]


def test_a_world_that_breaks_the_rule_is_refused(monkeypatch):
    main_world = next(v for v in stress.ring_link_variants() if v.name == "main")
    monkeypatch.setattr(noreuse, "VARIANT", main_world)
    with pytest.raises(noreuse.NoReuseError, match="reuses an exact identifier of wave 1"):
        noreuse.read_world(100)
    monkeypatch.undo()
    monkeypatch.setattr(noreuse, "wave_3_starts", lambda world: "2026-11-20T00:00:00Z")
    with pytest.raises(noreuse.NoReuseError, match="is not over when wave 3 begins"):
        noreuse.read_world(100)


def test_the_shapes_differ_in_what_a_search_returns_only(runs):
    asked = {name: result.stats["memory_recalls"] for name, result in runs.items()}
    assert asked[OFF] == 0
    assert asked[FAKE] == asked[NO_ANSWERS] == asked[NO_SEARCH] > 300
    recalled = {name: sum(len(t["memories_used"]) for t in result.traces) for name, result in runs.items()}
    assert recalled[OFF] == recalled[NO_ANSWERS] == 0
    assert recalled[NO_SEARCH] > recalled[FAKE] > 0
    # Without an answer, what is left of the memory is the exact identifiers.
    how = {p["how"] for t in runs[NO_ANSWERS].traces for p in t["guard"]["pattern_matches"]}
    assert how == {"indicator"}


def test_the_comparison_says_who_caught_what_and_what_brought_it(world, runs):
    row = noreuse.compare(world, runs)
    assert [c["campaign_id"] for c in row["campaigns"]] == [c["campaign_id"] for c in world.truth.campaigns]
    by_id = {t["event_id"]: t for t in runs[FAKE].traces}
    for campaign in world.truth.campaigns:
        (found,) = [c for c in row["campaigns"] if c["campaign_id"] == campaign["campaign_id"]]
        ids = campaign["event_ids"]
        before = ids[: ids.index(campaign["completion"]["event_id"])]
        for shape, result in runs.items():
            score = {d["event_id"]: d["score"] for d in result.decisions}
            flags = [i for i in before if score[i] >= 72]
            assert (found[shape] or {}).get("event_id") == (flags[0] if flags else None)
        if campaign["wave"] == 2 and found[FAKE]:
            assert found[FAKE]["evidence"] == "behaviour"
            assert found[FAKE]["brought_by"]
            for memory in found[FAKE]["brought_by"]:
                update = by_id[memory["event_id"]]
                assert runs[FAKE].traces[memory["turn"] - 1] is update
                assert memory["pattern_id"] in {p["pattern_id"] for p in update["guard"]["pattern_matches"]}
                (used,) = [m for m in update["memories_used"] if m["memory_id"] == memory["memory_id"]]
                assert (used["pack"], used["verified"]) == ("patterns", True)
                # The first update of its case with a pattern, and not after the flag that it explains.
                same = [t for t in runs[FAKE].traces if t["case_id"] == update["case_id"]]
                assert not [t for t in same[: same.index(update)] if t["guard"]["pattern_matches"]]
                assert before.index(memory["event_id"]) <= before.index(found[FAKE]["event_id"])
    exact = {wave: shapes[FAKE] for wave, shapes in row["updates_of_attack_cases"].items()}
    assert exact["2"] == {"updates": 27, "with_an_exact_identifier": 0}
    first = {i for c in world.truth.campaigns if c["wave"] == 1 for i in c["event_ids"]}
    cases = {d["case_id"] for d in runs[FAKE].decisions if d["event_id"] in first and d["case_id"]}
    lines = [t for t in runs[FAKE].traces if t["case_id"] in cases]
    known = [t for t in lines if "indicator" in {p["how"] for p in t["guard"]["pattern_matches"]}]
    assert exact["1"] == {"updates": len(lines), "with_an_exact_identifier": len(known)}
    assert 0 < len(known) < len(lines)
    assert noreuse.decided_otherwise(runs[FAKE], runs[FAKE]) == 0
    changed = sum(
        (a["score"], a["action"]) != (b["score"], b["action"])
        for a, b in zip(runs[OFF].decisions, runs[FAKE].decisions, strict=True)
    )
    assert noreuse.decided_otherwise(runs[OFF], runs[FAKE]) == changed > 0


def test_another_customer_s_case_is_named_by_its_signal():
    seed = next(
        s for s, row in ROWS.items()
        if any(c["wave"] == 2 and c[FAKE] == "corroboration" for c in row["campaigns"])
    )  # fmt: skip
    there = noreuse.read_world(seed)
    result = asyncio.run(noreuse.replay_offline(there, FAKE))
    row = noreuse.compare(there, {OFF: result, FAKE: result})
    found = [c[FAKE] for c in row["campaigns"] if c["wave"] == 2 and c[FAKE]]
    signals = [o for o in found if o["evidence"] == "corroboration"]
    assert signals  # else the checks below would pass on an empty list
    for outcome in signals:
        assert outcome["brought_by"]
        for memory in outcome["brought_by"]:
            line = result.traces[memory["turn"] - 1]
            assert line["corroboration"] is not None
            earlier = [t for t in result.traces[: memory["turn"] - 1] if t["case_id"] == line["case_id"]]
            assert not [t for t in earlier if t["corroboration"]]
            assert memory["pattern_id"] is None
            assert memory["memory_id"] in {
                m["memory_id"] for m in line["memories_used"] if m["pack"] == "signals" and m["verified"]
            }


# ----- the page -----------------------------------------------------------------------------------


def test_the_committed_counts_are_what_the_planned_worlds_give():
    again = asyncio.run(noreuse.study(noreuse_live.PLANNED))
    assert again["worlds"] == [ROWS[seed] for seed in noreuse_live.PLANNED]
    assert (again["variant"], again["cutoff"]) == (COUNTED["variant"], COUNTED["cutoff"])
    assert tuple(ROWS) == noreuse.SEEDS
    assert noreuse.total(COUNTED["worlds"]) == COUNTED["total"]


def test_the_counts_are_the_stress_study_s():
    page = (DOCS / "stress-worlds.md").read_text("utf-8")
    waves, name = COUNTED["total"]["waves"], noreuse.VARIANT.name
    one, two = waves["1"], waves["2"]
    assert (
        f"| {name} | 0 | {one[OFF]['caught']} → {one[FAKE]['caught']} |"
        f" {two[OFF]['caught']} → {two[FAKE]['caught']} |"
    ) in page
    assert re.search(rf"\| {name} \| none \| 0 / 31 / 5 \| none \| 0 / 18 / 2 \|", page)
    assert two[FAKE]["only_here"] == {"indicator": 0, "behaviour": 49, "corroboration": 7, "none": 0}
    lift = [sum((c[FAKE] is not None) - (c[OFF] is not None) for c in row["campaigns"] if c["wave"] == 2)
            for row in COUNTED["worlds"]]  # fmt: skip
    assert f"- {name}: {', '.join(map(str, lift))}\n" in page
    assert lift[:5] == [3] * 5
    assert sum(lift) / 20 == 2.8


def tables() -> list[list[list[str]]]:
    found = re.findall(r"(?:^\|.*\|\n)+", TEXT, re.MULTILINE)
    return [[[c.strip() for c in line.strip("|\n").split("|")] for line in t.splitlines()[2:]] for t in found]


def test_the_page_s_tables_are_the_committed_counts():
    planned, check, playbooks, _ = tables()
    rows = [ROWS[seed] for seed in noreuse_live.PLANNED]
    expected = []
    for row in rows:
        returning = [c for c in row["campaigns"] if c["wave"] == 2]
        brought = Counter(WORDS[c[FAKE]] for c in returning if c[FAKE])
        flagged = row["genuine_flagged"]
        assert row["genuine_customers"] == 134
        assert {c["campaign_id"][:5] for c in returning if c[FAKE]} == {"W2-01", "W2-03", "W2-06"}
        assert {c["playbook"] for c in returning if c[FAKE]} == {"A5"}
        expected.append([
            str(row["seed"]), str(sum(c[OFF] is not None for c in returning)), str(brought.total()),
            ", ".join(f"{words}, {n}" for words, n in brought.items()), f"{flagged[OFF]} and {flagged[FAKE]}",
        ])  # fmt: skip
    assert planned == expected
    total = COUNTED["total"]
    waves = total["waves"]

    def by(evidence: str) -> list[str]:
        return ["", *(str(waves["2"][name]["only_here"][evidence]) for name in SHAPES[1:])]

    assert [line[1:] for line in check] == [
        [str(waves["2"][name]["caught"]) for name in SHAPES],
        by("behaviour"), by("corroboration"), by("indicator"),
        [str(waves["1"][name]["caught"]) for name in SHAPES],
        [str(total["genuine_flagged"][name]) for name in SHAPES],
    ]  # fmt: skip
    assert total["genuine_customers"] == 2680
    assert {line[0][:2]: line[1:] for line in playbooks} == {
        name: [str(row[key]) for key in ("campaigns", OFF, FAKE)]
        for name, row in total["wave_2_by_playbook"].items()
    }


def test_the_page_s_sentences_are_the_committed_counts():
    text, total = " ".join(TEXT.split()), COUNTED["total"]
    two, rows = total["waves"]["2"], [ROWS[seed] for seed in noreuse_live.PLANNED]
    assert not any(two[name]["only_without_memory"] for name in SHAPES)
    # The loop catches everything that the search does, and three more by another customer's case.
    returning = [c for row in COUNTED["worlds"] for c in row["campaigns"] if c["wave"] == 2]
    more = [c[NO_SEARCH] for c in returning if c[NO_SEARCH] and not c[FAKE]]
    assert more == ["corroboration"] * 3
    assert not [c for c in returning if c[FAKE] and not c[NO_SEARCH]]
    exact = {
        wave: [
            sum(row["updates_of_attack_cases"][wave][FAKE][key] for row in rows)
            for key in ("with_an_exact_identifier", "updates")
        ]
        for wave in ("1", "2")
    }
    assert total["updates_of_attack_cases"]["2"][FAKE]["with_an_exact_identifier"] == 0
    caught = sum(c[FAKE] is not None for row in rows for c in row["campaigns"] if c["wave"] == 2)
    flagged = [sum(row["genuine_flagged"][name] for row in rows) for name in (FAKE, OFF)]
    extra = [c["playbook"] for c in returning if c[FAKE] and not c[OFF]]
    for said in (
        "in force: {} of {}. In wave 1, which the variant does not change, it was {} of {}.".format(
            *exact["2"], *exact["1"]
        ),
        f"the FakeMeko side is {caught} of 24 against 0, and {flagged[0]} genuine customers against"
        f" {flagged[1]}, of {sum(row['genuine_customers'] for row in rows)}",
        f"{extra.count('A5')} of the {len(extra)} are the help-desk reset (playbook A5), "
        f"{extra.count('A2')} the phishing proxy",
        f"catches {two[NO_SEARCH]['caught']}, all {two[FAKE]['caught']} and 3 more",
    ):
        assert said in text, said
    scripts = [
        c for seed in noreuse.SEEDS for c in noreuse.read_world(seed).truth.campaigns
        if c["wave"] == 2 and c["reused_indicators"]["scripts"]
    ]  # fmt: skip
    assert f"{len(scripts)} of the 120 returning campaigns" in text
    assert not [c for c in scripts if any(c["reused_indicators"][kind] for kind in EXACT_KINDS)]


def test_the_page_s_costs_are_the_dry_runs_and_they_fit(frozen, tmp_path):
    costs = tables()[3]
    assert [int(line[0]) for line in costs] == list(noreuse_live.PLANNED)
    searches = {}
    for line in costs:
        seed = int(line[0])
        run = asyncio.run(
            noreuse_live.run_world(seed, tmp_path, ShowcaseOptions(), Settings(), dry_out=tmp_path)
        )
        used, held = run["used"], run["allocation"]
        assert used["memory_search"] == used["context_search"]
        row = (used["memory_search"], held["memory_search"], used["turns"], used["memory_add"])
        assert line[1:] == [str(n) for n in (*row, run["live_minutes"])]
        assert run["incomplete"] == []
        assert run["decided_otherwise"] == 0
        searches[seed] = used["memory_search"]
    # What fits, by the rule of the balance check: each start needs a full allocation.
    record = load_record(RECORD)
    study = 5 * record.allocation["memory_search"]

    def fits(left: int, seeds: tuple[int, ...]) -> list[int]:
        started = []
        for seed in seeds:
            if left < allocation_for({"memory_search": searches[seed]})["memory_search"]:
                break
            left -= searches[seed]
            started.append(seed)
        return started

    january = MONTHLY_CAPS["memory_search"] - study
    assert (study, january) == (1710, 790)
    planned = noreuse_live.PLANNED
    assert fits(january, planned) == [101, 102, 103, 104]
    searches[105] = ROWS[105]["case_updates"][FAKE] + 1
    assert fits(january, (*planned, 105)) == [101, 102, 103, 104]  # no fifth one
    # With the run of two detectors first (docs/live-second-detector.md), if it was not in December.
    searches[100] = 177
    assert fits(january, (100, *planned)) == [100, 101, 102, 103]


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT.replace('"$SEED"', "101"))
    assert {(args.command, args.seed) for args in given} == {("noreuse", 101)}
    assert [(args.check, args.live_confirm) for args in given] == [
        (False, False), (True, False), (False, True), (False, False),  # the last one is in a sentence
    ]  # fmt: skip


# ----- the live run's path, on FakeMeko -------------------------------------------------------------


def backend(tmp_path: Path) -> Any:
    return live._Backend(Settings(), tmp_path / "dry")


def go(tmp_path: Path, seed: int = 101, options: ShowcaseOptions = OPTIONS) -> dict[str, Any]:
    """The live run's path with every refusal."""
    there, world = backend(tmp_path), noreuse.read_world(seed)
    offline = {shape: asyncio.run(noreuse.replay_offline(world, shape)) for shape in SHAPES}
    allocation = allocation_for(dict.fromkeys(live.RUN_BUCKETS, 190))
    kind, body = noreuse_live.kind_of(seed), noreuse_live._body(world, offline)
    record = asyncio.run(
        showcase.guarded(kind, body, tmp_path / "out", there, allocation, options, refuse=True)
    )
    return {**record, "fake": there.fake}


def test_a_run_compares_with_the_offline_replays_and_names_what_meko_returned(frozen, tmp_path):
    record = go(tmp_path)
    (run,) = backend(tmp_path).log().runs()
    assert (run.world, run.status, len(run.datapacks)) == ("noreuse/seed-101/rules/live", "completed", 2)
    assert (record["variant"], record["seed"], record["incomplete"]) == ("reuse-0-shown-ring-0", 101, [])
    lines = [json.loads(line) for line in backend(tmp_path).ledger_file.read_text("utf-8").splitlines()]
    assert {line["pool"] for line in lines} == {"noreuse"}
    found = record["comparison"]
    stored = record["fake"].memories
    caught = [c for c in found["campaigns"] if c["wave"] == 2 and c["this_run"]]
    assert len(caught) == 3
    for campaign in found["campaigns"]:  # the ids are the run's own, the rest is FakeMeko's again
        ours, theirs = campaign["this_run"], campaign[FAKE]
        assert (ours and ours["evidence"]) == (theirs and theirs["evidence"])
    for campaign in caught:
        assert campaign["this_run"]["brought_by"]
        for memory in campaign["this_run"]["brought_by"]:
            (kept,) = [pack[memory["memory_id"]] for pack in stored.values() if memory["memory_id"] in pack]
            assert kept.metadata["pattern_id"] == memory["pattern_id"]
    assert record["pattern_searches"]["returned_all"] == record["pattern_searches"]["with_a_pattern"] > 100
    assert (record["decided_otherwise"], record["events"]) == (0, len(noreuse.read_world(101).events))
    # One settle wait before the searches of each update that follows a write.
    assert record["waits"]["waited_seconds"] == pytest.approx(14 * record["waits"]["waits"], rel=0.05)
    saved = Path(record["directory"])
    assert {path.name for path in saved.iterdir()} == {
        "decisions.jsonl", "live.json", "meko-attempts.jsonl", "trace.jsonl",
    }  # fmt: skip
    kept = json.loads((saved / "live.json").read_text("utf-8"))
    assert (kept["status"], kept["comparison"]) == ("completed", found)


def of_this_run(monkeypatch, tool: str, answer: Any) -> None:
    """``answer`` stands in for ``tool`` of the run's own FakeMeko, not of the offline replays'."""
    original, made, own = getattr(FakeMeko, tool), live._Backend.open, []

    def opened(self, *args, **kwargs):
        gateway = made(self, *args, **kwargs)
        own.append(self.fake)
        return gateway

    def patched(self, args):
        return answer(original(self, args)) if any(self is f for f in own) else original(self, args)

    monkeypatch.setattr(live._Backend, "open", opened)
    monkeypatch.setattr(FakeMeko, tool, patched)


def test_a_meko_that_returns_no_pattern_is_shown_as_it_is(frozen, tmp_path):
    empty = {"memory": [], "knowledge_base": None}
    of_this_run(frozen, "_context_search", lambda found: {"results": {**found["results"], **empty}})
    record = go(tmp_path)
    rows = [c for c in record["comparison"]["campaigns"] if c["wave"] == 2]
    assert sum(c[FAKE] is not None for c in rows) == 3
    assert sum(c["this_run"] is not None for c in rows) < 3
    assert record["pattern_searches"]["returned_all"] == 0
    assert record["decided_otherwise"] > 0
    assert record["incomplete"] == []  # an answer that is worse is an answer


def test_a_used_up_quota_is_listed_and_the_rest_of_the_run_goes_on(frozen, tmp_path):
    offline = ROWS[101]["case_updates"][FAKE]  # the FakeMeko replay's pattern searches come first
    fail_once(frozen, "context_search", QuotaExhausted("context_search", "used up"), at=offline + 51)
    record = go(tmp_path)
    asked = record["comparison"]["case_updates"]["this_run"]
    assert record["status"] == "completed"
    stopped, searches, memories, turns = record["incomplete"]  # the others still call Meko
    assert stopped.startswith("decider stopped calling Meko (")
    # Answered were 50 searches of signals and 49 of patterns, besides the two probes.
    assert searches == f"searches without an answer: {2 * asked - 99} of {2 * asked}"
    assert memories == f"memories not stored: 2 of {asked + 3}"  # the last two patterns
    assert turns == f"decision turns not stored: {asked - 49} of {asked}"
    assert record["pattern_searches"]["returned_all"] <= 49


def test_a_failed_call_fails_the_run_and_its_world_waits_for_a_reason(frozen, tmp_path):
    fail_once(frozen, "conversation_add_message", MekoError("conversation_add_message", "no", "INTERNAL"),
              at=ROWS[101]["case_updates"][FAKE] + 5)  # fmt: skip
    with pytest.raises(LiveRunFailed, match="a Meko call failed: INTERNAL"):
        go(tmp_path)
    (run,) = backend(tmp_path).log().runs()
    assert (run.status, run.repeatable) == ("failed", False)
    with pytest.raises(LiveRunRefused, match="give its reason with --again"):
        go(tmp_path)


def test_lost_searches_memories_and_turns_are_counted():
    result = type("R", (), {"stats": {"memory_recalls": 20, "memory_writes": 13, "turns_logged": 10}})()
    answered = Counter(memory_search=11, context_search=9, memory_add=13, conversation_add_message=8)
    gone = [{"agent": "login", "reason": "quota", "tool": "memory_add", "bucket": "memory_add", "at": ""}]
    assert noreuse_live._incomplete(result, answered, gone) == [
        "login stopped calling Meko (quota)",
        "searches without an answer: 2 of 20",
        "decision turns not stored: 2 of 10",
    ]
    whole = Counter(memory_search=11, context_search=11, memory_add=13, conversation_add_message=10)
    assert noreuse_live._incomplete(result, whole, []) == []


def test_the_worlds_run_once_each_and_in_order(frozen, tmp_path):
    def checks(seed: int, **options: Any) -> showcase.Checks:
        given = ShowcaseOptions(confirmed=True, datapacks=10, **options)
        return showcase.Checks(noreuse_live.kind_of(seed), backend(tmp_path), given, {}, DECEMBER)

    log = backend(tmp_path).log()

    def ran(seed: int, status: str, **end: Any) -> None:
        kind = noreuse_live.kind_of(seed)
        run_id = f"{kind.label}-{len(log.runs())}"
        log.start(run_id, kind.world, log.slot(kind.world, rerun="again"))
        log.end(run_id, status, **end)

    assert checks(101).runs() == "0 noreuse runs before this one"
    with pytest.raises(LiveRunRefused, match="noreuse/seed-101/rules/live comes first"):
        checks(103).runs()
    ran(101, "failed", reason="x", repeatable=False)
    with pytest.raises(LiveRunRefused, match="noreuse/seed-101/rules/live comes first"):
        checks(102, again="101 failed").runs()  # a failed world is not skipped
    with pytest.raises(LiveRunRefused, match="give its reason with --again"):
        checks(101).runs()
    assert checks(101, again="x").runs() == "1 noreuse run before this one"
    ran(101, "completed")
    for again in (None, "a better number"):  # a complete one is never run again
        with pytest.raises(LiveRunRefused, match="has a complete run, and is not run again"):
            checks(101, again=again).runs()
    assert checks(102).runs() == "0 noreuse runs before this one"  # 101's runs are not 102's
    with pytest.raises(LiveRunRefused, match="noreuse/seed-102/rules/live comes first"):
        checks(103).runs()
    # The other kinds are no series: any earlier run of theirs counts, and none of this one's.
    assert "0 showcase runs before" in replace(checks(102), kind=showcase.kind_of(105)).runs()


def test_it_has_the_showcase_s_refusals(frozen, tmp_path):
    for why, options in (
        ("give --datapacks N", ShowcaseOptions(confirmed=True)),
        ("39 datapacks, 2 new and 10 kept", ShowcaseOptions(confirmed=True, datapacks=39)),
        ("balance in memory_search", ShowcaseOptions(True, 10, {"memory_search": 2300})),
    ):
        with pytest.raises(LiveRunRefused, match=why):
            go(tmp_path, options=options)
    move_clock(frozen.setattr, datetime(2027, 1, 4, 9, 0, tzinfo=UTC))
    with pytest.raises(LiveRunRefused, match="kept for the live replication, and its worlds 3, 4, 5"):
        go(tmp_path)
    assert backend(tmp_path).log().runs() == []


# ----- the command --------------------------------------------------------------------------------


def test_the_dry_run_prints_the_count_and_spends_nothing(frozen, tmp_path, capsys):
    frozen.setattr(noreuse, "SEEDS", (100, 101))
    frozen.setenv("RTA_MEKO_MODE", "live")  # even so nothing leaves the machine without --live-confirm
    frozen.setattr(live, "open_gateway", lambda *a, **k: pytest.fail("a live gateway was opened"))
    frozen.setattr(noreuse.study, "__defaults__", ((100, 101),))
    assert main(["noreuse", "--out", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert re.search(r"^wave 2, of 12 +0 +6 +0 +6$", printed, re.MULTILINE)
    assert re.search(r"^world 101 +0 +3 +0 +3$", printed, re.MULTILINE)
    assert "completed on FakeMeko (a dry run)" in printed
    assert re.search(r"^W2-01 +A5 +- +a recalled pattern +a recalled pattern$", printed, re.MULTILINE)
    assert "wave 2, of 6: memory off 0, FakeMeko 3, no answers 0, no search 3, this run 3" in printed
    assert "updates of wave-1 cases with an exact identifier of a confirmed attack: 15 of 30" in printed
    assert "updates of wave-2 cases with an exact identifier of a confirmed attack: 0 of 24" in printed
    assert re.search(r"^  W2-01: pattern-\d, memory [0-9a-f-]{36}, turn \d+$", printed, re.MULTILINE)
    assert "not a result of the study" in printed
    counted = json.loads((tmp_path / "out" / "offline.json").read_text("utf-8"))
    assert [row["seed"] for row in counted["worlds"]] == [100, 101]
    assert not Settings().ledger_file.parent.exists()


def test_the_check_and_the_refusals(frozen, tmp_path, capsys):
    assert main(["noreuse", "--check"]) == 1
    printed = capsys.readouterr().out
    assert "NO    settings: needs RTA_MEKO_MODE=live\n" in printed
    assert "The live noreuse run would be refused" in printed
    assert main(["noreuse", "--check", "--live-confirm"]) == 2
    capsys.readouterr()
    assert main(["noreuse", "--live-confirm", "--datapacks", "10"]) == 2
    assert "--live-confirm needs RTA_MEKO_MODE=live" in capsys.readouterr().out
    for command in ([], ["--check"], ["--live-confirm"]):
        for seed in ("3", "100", "105"):
            assert main(["noreuse", "--seed", seed, *command]) == 2
            printed = capsys.readouterr().out
            assert "refused (nothing was spent): a planned world only: a seed from 101 to 104" in printed


def test_the_live_command_from_its_options_to_its_report(frozen, tmp_path, capsys):
    """``--live-confirm`` with FakeMeko where live Meko would be, and the refusal of the tests lifted."""
    made = live._Backend
    frozen.setattr(live, "_Backend", lambda settings, dry: made(settings, dry or tmp_path / "dry"))
    for module in (showcase, noreuse_live):
        frozen.setattr(module, "check_live", lambda name, settings, options: None)
    command = ["noreuse", "--live-confirm", "--datapacks", "10", "--out", str(tmp_path / "out")]
    assert main([*command, "--seed", "102"]) == 2
    assert "noreuse/seed-101/rules/live comes first" in capsys.readouterr().out
    assert main(command) == 0
    printed = capsys.readouterr().out
    assert ": completed on live Meko" in printed
    assert re.search(r"^campaign +playbook +memory off +FakeMeko +live Meko$", printed, re.MULTILINE)
    assert re.search(r"^wave 2, of 6: .*, live Meko 3$", printed, re.MULTILINE)
    (run,) = backend(tmp_path).log().runs()  # the rehearsals before it have logs of their own
    assert (run.world, run.status) == ("noreuse/seed-101/rules/live", "completed")
    assert main(command) == 2
    assert "has a complete run, and is not run again" in capsys.readouterr().out
    replay, calls = noreuse_live.replay, []

    async def broken(world, gateways, run_id):  # after the two rehearsals
        calls.append(run_id)
        if len(calls) == 3:
            raise MekoError("memory_add", "refused", "INTERNAL")
        return await replay(world, gateways, run_id)

    frozen.setattr(noreuse_live, "replay", broken)
    assert main([*command, "--seed", "102"]) == 3
    printed = capsys.readouterr().out
    assert "noreuse run failed: a Meko call failed: INTERNAL. It is not repeated; see" in printed
    assert str(tmp_path / "out") in printed
