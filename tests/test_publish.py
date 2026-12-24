"""``rta publish`` (rta.detect.publish_live, rta.detect.publish_page, docs/publishing-live-runs.md): the
public results file and the page's block of a completed live run, rehearsed with the dry runs of the three
kinds. No live Meko call, no quota, no model."""

from __future__ import annotations

import asyncio
import copy
import json
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from rta.cli import main
from rta.commands import publish as command
from rta.config import Settings
from rta.detect import library, library_live, second_live, showcase, showcase_store
from rta.detect.publish_live import (
    EARLIER,
    LIBRARY,
    NO_EARLIER,
    ON_FAKEMEKO,
    PAGES,
    SHOWCASE,
    TWO,
    WITHOUT_DATAPACKS,
    Refused,
    check_public,
    dumps,
    public_of,
    publish,
    read_public,
    results_name,
)
from rta.detect.publish_page import _RESULT, _STATUS, block_of, filled
from rta.detect.showcase import ShowcaseOptions
from rta.freeze import load_record
from rta.memory.errors import KNOWN_CODES, BudgetExceeded, LedgerCorrupt
from tests.test_live_january import RECORD
from tests.test_live_january_doc import parsed

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"
KINDS = (SHOWCASE, TWO, LIBRARY)
SECRET = "mko_tkn_9f8e7d6c5b4a39281706f5e4d3c2b1a0"
FOLDERS: dict[str, Path] = {}  # each kind's dry run, made once


async def _dry_run(kind: str, out: Path) -> dict[str, Any]:
    options, settings = ShowcaseOptions(), Settings()
    if kind == SHOWCASE:
        return await showcase.run_showcase(showcase.SEED, out, options, settings)
    if kind == TWO:
        return await second_live.run_second(out, options, settings, dry_out=out)
    plan = library_live.plan_of([await library.read_world(seed) for seed in library.SEEDS])
    return await library_live.rehearse(plan, out, options, settings)


@pytest.fixture
def folder(monkeypatch, tmp_path_factory) -> Callable[[str], Path]:
    """The folder that a kind's own dry run wrote."""
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)

    def of(kind: str) -> Path:
        if kind not in FOLDERS:
            run = asyncio.run(_dry_run(kind, tmp_path_factory.mktemp(kind)))
            FOLDERS[kind] = Path(run["directory"])
        return FOLDERS[kind]

    return of


@pytest.fixture
def live_file(folder) -> Callable[[str], dict[str, Any]]:
    """The ``live.json`` of a kind's dry run as a live run writes it."""

    def of(kind: str) -> dict[str, Any]:
        record = json.loads((folder(kind) / "live.json").read_text("utf-8"))
        return {**record, "backend": "live", "minutes": 57}

    return of


@pytest.fixture
def docs(tmp_path) -> Path:
    """A copy of the pages as they are before a run is published."""
    there = tmp_path / "docs"
    (there / "results").mkdir(parents=True)
    for page in PAGES.values():
        text = (DOCS / page).read_text("utf-8")
        text = _RESULT.sub(lambda m: m[1] + m[3], text)
        text = _STATUS.sub(lambda m: m[1] + "has not run" + m[3], text)
        (there / page).write_text(text, "utf-8", newline="\n")
    return there


def write(tmp_path: Path, record: dict[str, Any]) -> Path:
    run = tmp_path / "runs" / "one"
    run.mkdir(parents=True, exist_ok=True)
    (run / "live.json").write_text(json.dumps(record), "utf-8")
    return run


def flat(text: str) -> str:
    return " ".join(text.split())


# ----- a rehearsal, and a run that went like FakeMeko --------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_a_rehearsal_from_the_dry_run(folder, tmp_path, capsys, kind):
    before = {path: path.read_bytes() for path in DOCS.rglob("*.*") if path.is_file()}
    to = tmp_path / "rehearsal"
    assert main(["publish", str(folder(kind)), "--rehearsal", str(to)]) == 0
    assert "never publish these files" in capsys.readouterr().out
    results, page = to / f"REHEARSAL-{results_name(kind)}", to / f"REHEARSAL-{PAGES[kind]}"
    assert sorted(to.iterdir()) == sorted([results, page])
    public = read_public(results)
    assert (public["kind"], public["rehearsal"], public["incomplete"]) == (kind, True, [])
    text = page.read_text("utf-8")
    assert "**REHEARSAL. This is a dry run on FakeMeko, not a run on live Meko.**" in text
    block = block_of(public)
    assert "Live Meko |" not in block
    assert "ran on live Meko" not in block + _STATUS.search(text)[2]
    assert block in text
    assert {path: path.read_bytes() for path in DOCS.rglob("*.*") if path.is_file()} == before


@pytest.mark.parametrize("kind", KINDS)
def test_without_rehearsal_a_dry_run_is_refused_and_docs_never_takes_one(folder, docs, capsys, kind):
    assert main(["publish", str(folder(kind))]) == 2
    assert "nothing was written: the run did not use live Meko" in capsys.readouterr().out
    with pytest.raises(Refused, match="never written into docs/"):
        publish(folder(kind), docs, docs / "results")
    assert list((docs / "results").iterdir()) == []


@pytest.mark.parametrize("kind", KINDS)
def test_a_live_run_fills_the_page_and_nothing_else(live_file, docs, tmp_path, monkeypatch, capsys, kind):
    record = live_file(kind)
    before = (docs / PAGES[kind]).read_text("utf-8")
    monkeypatch.setattr(command, "__file__", str(tmp_path / "rta" / "commands" / "publish.py"))
    run = write(tmp_path, record)
    assert main(["publish", str(run)]) == 0
    assert "open a PR" in capsys.readouterr().out
    text = (docs / "results" / results_name(kind)).read_text("utf-8")
    page = (docs / PAGES[kind]).read_text("utf-8")
    public = check_public(json.loads(text))
    # Only the two marked places changed.
    empty = _RESULT.sub(lambda m: m[1] + m[3], page)
    assert _STATUS.sub("", empty) == _STATUS.sub("", before)
    assert "has not run" in _STATUS.search(before)[2]
    assert "ran on live Meko on" in flat(page)
    assert "The run calls nothing of it incomplete." in page
    assert f"(results/{results_name(kind)})" in page
    # Nothing of the account or the server.
    private = [
        record["directory"],
        *record["datapack_names"].values(),
        *filter(None, record["datapacks"].values()),
    ]
    for value in private:
        assert value not in text
        assert value not in page
    for name in ("datapack", "conversation", "reconciliation", "allocation", "directory", "sha256"):
        assert f'"{name}' not in text
    # Once more: the same. Another run: refused.
    publish(run, docs)
    assert (docs / PAGES[kind]).read_text("utf-8") == page
    other = {**record, "run_id": record["run_id"][:-6] + "abcdef"}
    with pytest.raises(Refused, match="holds another run already"):
        publish(write(tmp_path, other), docs)
    assert filled(page, public)[0] == page


def test_fakemeko_s_numbers_that_a_live_run_does_not_write_are_the_dry_run_s(folder):
    ran = {kind: json.loads((folder(kind) / "live.json").read_text("utf-8")) for kind in (SHOWCASE, TWO)}
    for kind, record in ran.items():
        public = public_of(record, rehearsal=True)
        if kind == SHOWCASE:
            assert {name: public[name] for name in ("stored", "seen", "look_at")} == ON_FAKEMEKO[kind]
        else:
            assert public["planted"] == {**ON_FAKEMEKO[kind], "last_search": public["planted"]["last_search"]}
            ours, fixed = public["planted"]["last_search"], ON_FAKEMEKO[kind]["last_search"]
            assert Counter(map(dumps, ours)) == Counter(map(dumps, fixed))


def test_the_library_s_fixed_words_are_the_offline_count_s():
    counted = json.loads((DOCS / "results" / "pattern-library.json").read_text("utf-8"))
    assert counted["shuffled_orders"]["hit_at_3"] == [211, 219]
    assert (counted["updates_asked"], counted["patterns"], counted["different_texts"]) == (224, 60, 16)


# ----- a live run that went otherwise --------------------------------------------------------------------


def two_with(live_file, change: Callable[[dict[str, Any]], None]) -> str:
    record = live_file(TWO)
    change(record)
    return block_of(public_of(record))


def test_live_meko_that_did_worse_is_said_the_same_way(live_file):
    def worse(record):
        record["catches"] = record["catches"][:1]
        record["catches"][0]["brought_by"] = []
        for campaign in record["comparison"]["campaigns"]:
            if campaign["campaign_id"] in ("W2-03", "W2-06"):
                campaign["this_run"] = None
        record["comparison"]["genuine_flagged"]["this_run"] = 6
        record["returned"] |= {"with_every_pattern": 20, "with_none": 90, "rejected": {"text_changed": 7}}
        record["decided_otherwise"]["detector-2"] = 31
        record["incomplete"] = ["searches without an answer: 12 of 475", "memories not stored: 1 of 179"]

    block = two_with(live_file, worse)
    assert (
        "It caught 1 of 6 returning attackers before the harm; on FakeMeko 3, and offline 0 without" in block
    )
    assert "It flagged 6 of 134 genuine customers." in block
    assert "caught 2 attackers fewer than on FakeMeko and flagged 2 genuine customers more than" in block
    assert "| W2-03 (A5) | missed | caught |" in block
    assert "No recalled pattern counts in it." in block
    assert "| 20 of 124 | 124 of 124 |" in block
    assert "| 7 text_changed | none |" in block
    assert "31 of 1,042 by detector 2" in block
    assert "nothing above claims it:\n\n- searches without an answer: 12 of 475\n- memories not" in block


def test_no_catch_at_all(live_file):
    def none(record):
        record["catches"] = []
        for campaign in record["comparison"]["campaigns"]:
            campaign["this_run"] = None

    block = two_with(live_file, none)
    assert "It caught 0 of 6 returning attackers" in block
    assert "What each catch rests on" not in block


def test_a_planted_pattern_that_never_came_back(live_file):
    def never(record):
        planted = record["planted"]
        planted |= {"came_back": 0, "verdicts": {}, "last_search": planted["last_search"][1:]}
        record["incomplete"] = ["the planted pattern never came back, so its rejection is not shown"]

    block = two_with(live_file, never)
    assert "never came back in 5 searches, so this run does not show that it is rejected." in block
    assert "it came back in 0 of 5 searches (FakeMeko: 5 of 5). In the last" in block
    assert "- the planted pattern never came back" in block
    assert "rejected each time" not in block


@pytest.mark.parametrize("at_the_last_search", [False, True])
def test_a_planted_pattern_s_part_that_ended_early(live_file, at_the_last_search):
    """Before detector 3 was done, or after it: then the run counts its events."""

    def ended(record):
        record["planted"] = {"error": "INTERNAL"}
        if not at_the_last_search:
            del record["events"]["detector-3"], record["decided_otherwise"]["detector-3"]
        record["incomplete"] = ["the planted pattern's part ended early (a Meko call failed: INTERNAL)"]

    block = two_with(live_file, ended)
    assert "Of a pattern planted without a signature nothing is said: that part ended early." in block
    assert ("0 of 8 by detector 3" in block) is at_the_last_search
    assert "rejected each time" not in block


def test_a_planted_pattern_that_was_accepted_is_said_loudly(live_file):
    def believed(record):
        record["planted"] |= {"verdicts": {"unsigned": 3, "accepted": 1}, "score": 81, "flagged": True}

    block = two_with(live_file, believed)
    assert "came back in 5 of 5 searches and was **accepted in 1 of them**" in block
    assert "scores 81 and **is flagged**" in block
    assert "rejected each time" not in block


def test_a_library_that_live_meko_searched_worse_and_in_part(live_file):
    record = live_file(LIBRARY)
    record["asked"] |= {"answered": 40, "repeated": 9}
    record["updates"]["covered"] = 210
    for side, found in (("this_run", 150), ("fakemeko", 205)):
        record[side]["hit_at_3"] = {"updates": {"found": found, "of": 210}, "cases": {"found": 90, "of": 104}}
        record[side]["rank"]["updates"] = {"1": found - 30, "2": 20, "3": 10}
        record[side]["random_pick"]["updates"] = 160.4
    record["answers"]["fewer_than_three"] = 1
    record["incomplete"] = ["texts without an answer: 2 of 42", "updates without an answer: 14 of 224"]
    block = block_of(public_of(record))
    assert "For 150 of 210 case updates (90 of 104 cases) one of the three" in block
    assert "On FakeMeko it was 205 (90 cases); three patterns drawn at random would do it for 160." in block
    assert "for 55 updates fewer than on FakeMeko" in block
    assert "40 of 42 different queries were answered, for 210 of the 224 updates." in block
    assert "- 1 query got fewer than three patterns" in block
    assert "- updates without an answer: 14 of 224" in block


def test_a_showcase_that_lost_parts_and_its_case(live_file):
    record = live_file(SHOWCASE)
    record["stored"] |= {"playbooks_indexed": 5, "pattern_cards_indexed": 0, "case_files": 230}
    record["look_at"] = [{**record["look_at"][0], "attack": None}]
    record["decided_otherwise"] = 1
    record["again"] = "the first one lost its network"
    record["incomplete"] = [
        "curator stopped calling Meko (meko: free_tier_limit_reached)", "playbooks not indexed: 1 (failed)",
        "cards not indexed: 3 (degraded)", "case files not stored: 3",
    ]  # fmt: skip
    public = public_of(record)
    block = block_of(public)
    assert "230 case files stored as artifacts, 5 of six playbooks and 0 pattern cards indexed" in block
    assert "1 of its 2,087 events was decided otherwise" in block
    assert "`case-0045` and `case-0046` were stopped this way on FakeMeko and not on live Meko" in block
    assert "**a genuine customer** | block at 92 |" in block
    assert "1 genuine customer was stopped wrongly this way." in block
    assert "- cards not indexed: 3 (degraded)" in block
    assert "It was not the first start of this run." in block
    assert public["earlier_start"] == EARLIER
    assert "network" not in dumps(public)


def test_a_showcase_without_gaps_has_no_row_of_them(live_file):
    record = live_file(SHOWCASE)
    for name in [name for name in record["seen"] if "gap" in name]:
        del record["seen"][name]
    assert "gap" not in block_of(public_of(record))


STORE = {
    "backend": "postgres", "world_id": "seed-105-833ef7327576", "run_id": "a-run",
    "world_loaded_now": True,
    "reuse_queries": 5, "indicator_queries": 5, "patterns_recorded": 3, "cases_written": 78,
    "case_events_written": 300, "decisions_written": 2087, "events": 2087, "events_answered": 2087,
    "answered_otherwise": 0, "seconds": 6.4, "stopped": None,
}  # fmt: skip


def with_store(live_file, database: str, **changes: Any) -> dict[str, Any]:
    record = live_file(SHOWCASE)
    record["event_store"] = {"database": database, "server_version": "18.2"}
    record["stats"]["store"] = {**STORE, **changes}
    record["incomplete"] = showcase_store.incomplete(record["stats"]["store"])
    return record


def test_the_event_store_is_meko_s_only_on_amp_and_silent_once_it_stopped(live_file):
    amp = block_of(public_of(with_store(live_file, "amp")))
    said = "3 confirmed patterns, 78 cases and 2,087 decisions in Meko's PostgreSQL (AMP). SQL there"
    assert f"{said} answered the exact joins of all 2,087 events, for 0 of them otherwise" in amp
    other = block_of(public_of(with_store(live_file, "url", answered_otherwise=2)))
    assert "decisions in PostgreSQL. SQL" in other
    assert "AMP" not in other
    assert "for 2 of them otherwise" in other
    unknown = dict.fromkeys(("patterns_recorded", "cases_written", "decisions_written"))
    why = "database: could not connect to db.example.net at /var/run"
    public = public_of(with_store(live_file, "amp", **unknown, events_answered=900, stopped=why))
    stopped = block_of(public)
    assert "PostgreSQL" not in stopped
    assert "- the event store stopped answering after 900 of 2087 events: what it holds" in stopped
    assert "example" not in stopped + dumps(public)


def test_an_earlier_start_without_datapacks_is_told_by_its_own_reason(live_file):
    record = live_file(TWO)
    assert public_of(record)["earlier_start"] == NO_EARLIER
    record["again"] = f"second-100-20261227T101112Z-0a1b2c: {second_live.NO_DATAPACKS}"
    public = public_of(record)
    assert public["earlier_start"] == WITHOUT_DATAPACKS
    assert "An earlier start got no new datapacks from Meko and spent nothing." in block_of(public)
    assert "0a1b2c" not in dumps(public)


# ----- every line a run can write is one that may be published -------------------------------------------


def degraded(agent: str) -> list[dict[str, Any]]:
    refused: list[Any] = [
        BudgetExceeded("context_search", scope, 415)
        for scope in ("meko", "reservation", "named-month", "monthly", "reserved", "run")
    ]
    why = [f"ledger: {exc}" for exc in (*refused, LedgerCorrupt("kb_search"))]
    return [{"agent": agent, "reason": text} for text in (*why, *(f"meko: {code}" for code in KNOWN_CODES))]


def test_every_incomplete_line_of_the_runs_code_may_be_published(live_file, monkeypatch):
    plan = SimpleNamespace(patterns=range(60))
    lines = {LIBRARY: library_live._incomplete(plan, {
        "degradations": degraded("library"), "asked": {"texts": 42, "answered": 40, "repeated": 8},
        "updates": {"covered": 200, "of": 224}, "memories": {"patterns": None},
    })}  # fmt: skip
    stats = {
        "memory_recalls": 10, "memory_writes": 10, "turns_logged": 10,
        "decision_records": {"turns_not_complete": 2, "conversations_not_opened": 1},
    }  # fmt: skip
    ran = [SimpleNamespace(stats=stats)]
    agents = ("decider", "login of detector-2", "support of detector-3", "stranger of not-a-detector")
    stopped = [line for agent in agents for line in degraded(agent)]
    never = {"came_back": 0, "last_search": []}
    lines[TWO] = [
        line
        for planted in (never, {"error": "INTERNAL"}, {"error": "TransportFailed"})
        for line in second_live._missing(ran, planted, Counter(), stopped)
    ]
    live_file(SHOWCASE)  # made before the patch below, which would spoil it for every other test
    monkeypatch.setattr(showcase, "_look_at", lambda *_: [])
    states = ("failed", "processing", "not polled", "degraded", "failed: TransportFailed")
    changed = [{"replay": {"state": s}, "meko": {"state": s}} for s in ("degraded", "failed: MekoError")]
    result = SimpleNamespace(
        traces=[{"retrieval_gap": {"log": {"state": "not found"}}}],
        stats={
            "playbooks": {"uploaded": [{"state": s} for s in states], "explained_updates": {}},
            "pattern_cards": {"cards": [{"state": s} for s in states], "updates_citing": 0,
                              "updates_returned": 0},
            "meko_trace": {"artifacts_stored": 1, "case_files": 9}, "case_updates": 9,
            "decision_records": {"turns_shortened": 0, "turns_not_complete": 1,
                                 "conversations_not_opened": 1},
            "retrieval_gaps": {"resolutions": changed, "cases": 1},
            "store": {**STORE, "answered_otherwise": 1,
                      "stopped": "database: database error 57P01 (AdminShutdown)"},
        },
    )  # fmt: skip
    shown = showcase._shown(
        None, result, Counter(failed=1), Counter(), [*degraded("curator"), *degraded("decider")]
    )
    lines[SHOWCASE] = shown["incomplete"]
    for kind, written in lines.items():
        assert len(written) > 10
        public = public_of({**live_file(kind), "incomplete": written})
        assert len(public["incomplete"]) == len(written)
        block = block_of(public)
        assert all(f"- {line}" in block for line in public["incomplete"])


# ----- what is refused -----------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"status": "failed", "reason": f"crash {SECRET}"}, "the run failed"),
        ({"status": "unconfirmed: see the live-run log"}, "does not say that the run completed"),
        ({"backend": "fake-dry-run"}, "did not use live Meko"),
        ({"backend": "record"}, "did not use live Meko"),
        ({"pool": "noreuse"}, "no run of rta showcase"),
        ({"pool": ["showcase"]}, "no run of rta showcase"),
        ({"started": "2026-13-45T09:00:00+00:00"}, "is no date"),
        ({"minutes": "57"}, "not of the form"),
        ({"minutes": True}, "not of the form"),
        ({"run_id": "showcase-3-20261228T090000Z-1a2b3c"}, "not of the form"),
        ({"notes": "all fine"}, "does not know: notes"),
        ({SECRET: 1}, r"does not know: \(withheld\)"),
    ],
)
def test_a_run_that_is_not_what_the_command_knows(live_file, docs, tmp_path, kind, change, why):
    before = (docs / PAGES[kind]).read_bytes()
    with pytest.raises(Refused, match=why):
        publish(write(tmp_path, {**live_file(kind), **change}), docs)
    assert (docs / PAGES[kind]).read_bytes() == before
    assert list((docs / "results").iterdir()) == []


PRIVATE = {
    "a key": SECRET,
    "a path": "/home/somebody/live-showcase/data",
    "an address": "somebody@example.com",
    "an id": "0af1b2b7-2a9a-5c40-ac00-45f40825a3a0",
}
PLACES: dict[str, tuple[str, Callable[[dict[str, Any], str], Any]]] = {
    "incomplete": (SHOWCASE, lambda r, v: r["incomplete"].append(v)),
    "a line's reason": (
        SHOWCASE, lambda r, v: r["incomplete"].append(f"decider stopped calling Meko (meko: {v})")
    ),
    "a document's state": (SHOWCASE, lambda r, v: r["incomplete"].append(f"cards not indexed: 1 ({v})")),
    "a stored field": (SHOWCASE, lambda r, v: r["stored"].update(note=v)),
    "a count": (SHOWCASE, lambda r, v: r["stored"].update(case_files=v)),
    "a case": (SHOWCASE, lambda r, v: r["look_at"][0].update(case_id=v)),
    "a campaign": (TWO, lambda r, v: r["comparison"]["campaigns"][0].update(playbook=v)),
    "a verdict": (TWO, lambda r, v: r["planted"]["last_search"][0].update(verdict=v)),
    "a rejection": (TWO, lambda r, v: r["returned"].update(rejected={v: 3})),
    "a signer": (TWO, lambda r, v: r["catches"][0]["brought_by"][0]["confirmed_by"].update(run=v)),
    "the planted part": (TWO, lambda r, v: r.update(planted={"error": f"no {v}"})),
    "an answer count": (LIBRARY, lambda r, v: r["answers"].update({v: 1})),
    "a side": (LIBRARY, lambda r, v: r["this_run"].update(query=v)),
    "incomplete texts": (LIBRARY, lambda r, v: r["incomplete"].append(f"texts without an answer: {v}")),
}  # fmt: skip


@pytest.mark.parametrize("value", PRIVATE.values(), ids=PRIVATE)
@pytest.mark.parametrize("place", PLACES)
def test_a_planted_secret_path_or_id_is_refused_and_not_repeated(live_file, docs, tmp_path, place, value):
    kind, plant = PLACES[place]
    record = live_file(kind)
    plant(record, value)
    with pytest.raises(Refused) as refused:
        publish(write(tmp_path, record), docs)
    assert value not in str(refused.value)
    assert list((docs / "results").iterdir()) == []


def test_a_datapack_s_id_in_the_place_of_a_memory_s_is_refused(live_file, docs, tmp_path):
    """It has the form of a memory's id: the last look finds it."""
    record = live_file(TWO)
    record["catches"][0]["brought_by"][0]["memory_id"] = record["datapacks"]["patterns"]
    with pytest.raises(Refused, match="names a datapack or the folder of the run"):
        publish(write(tmp_path, record), docs)


def test_counts_that_contradict_each_other_are_refused(live_file):
    record = live_file(TWO)
    record["catches"].pop()
    with pytest.raises(Refused, match="do not agree"):
        public_of(record)
    record = live_file(LIBRARY)
    record["this_run"]["rank"]["updates"]["1"] += 1
    with pytest.raises(Refused, match="do not agree"):
        public_of(record)


def test_a_folder_that_is_no_run(folder, docs, tmp_path):
    with pytest.raises(Refused, match=f"it holds the runs {folder(TWO).name}: give one of them"):
        publish(folder(TWO).parent, docs)
    with pytest.raises(Refused, match=r"no live\.json in this folder$"):
        publish(tmp_path / "nothing", docs)
    run = write(tmp_path, {})
    (run / "live.json").write_text("{", "utf-8")
    with pytest.raises(Refused, match="cannot be read as JSON"):
        publish(run, docs)


def test_a_published_file_changed_by_hand_is_refused(live_file):
    public = copy.deepcopy(public_of(live_file(SHOWCASE)))
    public["stored"]["note"] = "x"
    with pytest.raises(Refused, match="does not know: note"):
        check_public(public)


# ----- the pages of docs/ ----------------------------------------------------------------------------------


def published(kind: str) -> bool:
    return (DOCS / "results" / results_name(kind)).exists()


@pytest.mark.parametrize("kind", KINDS)
def test_the_page_s_block_is_what_the_command_writes(kind):
    page = (DOCS / PAGES[kind]).read_text("utf-8")
    if published(kind):
        public = read_public(DOCS / "results" / results_name(kind))
        assert public["rehearsal"] is False
        assert (DOCS / "results" / results_name(kind)).read_text("utf-8") == dumps(public)
        assert filled(page, public)[0] == page
    else:
        assert [block for _, block, _ in _RESULT.findall(page)] == [""]
        ((_, status, _),) = _STATUS.findall(page)
        assert status.startswith("has not run")
    # A comment that begins a line would end the paragraph around it.
    assert not re.search(r"^<!-- /?live-status", page, re.MULTILINE)


GUIDE = (DOCS / "publishing-live-runs.md").read_text("utf-8")


@pytest.mark.parametrize(
    ("kind", "name"), [(SHOWCASE, "showcase"), (TWO, "secondlive"), (LIBRARY, "library")]
)
def test_the_sentences_that_the_guide_changes_are_there_until_a_run_is_published(kind, name):
    section = GUIDE.split(f"\n### After `rta {name}`\n", 1)[1].split("\n#", 1)[0]
    rows = re.findall(r'^\| `([^`]+)` \| "(.+?)" \| (.*) \|$', section, re.MULTILINE)
    assert len(rows) == len(re.findall(r'^\| `[^`]+` \| "', section, re.MULTILINE)) > 1
    there = {
        (file, sentence): flat(sentence.replace("\\|", "|")) in flat((ROOT / file).read_text("utf-8"))
        for file, sentence, _ in rows
    }
    if published(kind):  # what is still to be changed
        stays = {(file, sentence) for file, sentence, after in rows if "may stay" in after}
        assert [row for row, found in there.items() if found and row not in stays] == []
    else:
        assert [row for row, found in there.items() if not found] == []


def test_every_command_of_the_guide_is_one_rta_takes():
    given = parsed(GUIDE)
    assert {args.command for args in given} == {"publish", "showcase"}
    assert sum(args.command == "publish" and args.rehearsal is None for args in given) == 3
