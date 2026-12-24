"""``rta libraryranking`` and ``rta library --extra-word`` (docs/library-ranking.md): the counts, the page's
numbers, and the prepared live run's path on FakeMeko. No live Meko call, no quota."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.config import Settings
from rta.detect import library, library_live, library_ranking, live, replication, showcase
from rta.detect.features import PHRASES
from rta.detect.library_ranking import AS_IS, MEM0, PLAIN, READINGS, AnswersError, Library
from rta.detect.live_log import LiveRunRefused
from rta.detect.publish_live import Refused, public_of
from rta.detect.showcase import ShowcaseOptions
from rta.freeze import load_record
from rta.memory import fake
from rta.memory.ledger import allocation_for
from tests.test_live_january import RECORD, move_clock
from tests.test_live_january_doc import parsed
from tests.test_pattern_library import DECEMBER, unmetered

DOCS = Path(__file__).parents[1] / "docs"
TEXT = (DOCS / "library-ranking.md").read_text("utf-8")
COUNTED = json.loads((DOCS / "results" / "library-ranking.json").read_text("utf-8"))
LINES = library_ranking.ANSWERS.read_text("utf-8").splitlines()


@pytest.fixture(scope="module")
def worlds() -> list[library.WorldLibrary]:
    return [asyncio.run(library.read_world(seed)) for seed in library.SEEDS]


@pytest.fixture(scope="module")
def whole(worlds) -> Library:
    return Library.of(worlds)


@pytest.fixture
def frozen(monkeypatch):
    """The committed freeze record, which the tests otherwise do not see, and a day in December."""
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(replication, "load_record", lambda: record)
    unmetered(monkeypatch)
    move_clock(monkeypatch.setattr, DECEMBER)
    return monkeypatch


# ----- the counts ---------------------------------------------------------------------------------


def test_the_committed_counts_are_counted_again(worlds):
    assert asyncio.run(library_ranking.study(worlds, LINES)) == COUNTED


def test_words_without_inner_hyphens_give_the_same_counts(worlds, monkeypatch):
    """The page's note on "plain words"."""
    monkeypatch.setattr(fake, "_WORD", re.compile(r"[a-z0-9]+"))
    assert "only" in fake._vector("password-only")
    assert asyncio.run(library_ranking.study(worlds, LINES)) == COUNTED


def test_the_live_answers_hold_simulated_content_only(whole):
    """Fixed phrases and names of patterns, and no other field, text or line."""
    phrases = set(PHRASES.values())
    assert len(LINES) == 52
    for line in LINES:
        row = json.loads(line)
        assert row.keys() == {"query", "answer"}
        assert set(row["query"].split("; ")) <= phrases
        assert all(re.fullmatch(r"seed-1[01]\d:pattern-[123]", name) for name in row["answer"])
    live_, again = library_ranking.read_answers(LINES, whole.plan)
    assert (len(live_), len(again)) == (42, 10)


@pytest.mark.parametrize(
    "change",
    [
        lambda rows: rows[::-1],
        lambda rows: rows[:-1],
        lambda rows: [{**rows[0], "token": "x"}, *rows[1:]],
        lambda rows: [{**rows[0], "answer": ["seed-100:pattern-1", "seed-100:pattern-2", "x"]}, *rows[1:]],
        lambda rows: [{**rows[0], "answer": rows[0]["answer"][:2]}, *rows[1:]],
        lambda rows: [{**rows[0], "answer": [*rows[0]["answer"], rows[0]["answer"][0]]}, *rows[1:]],
    ],
)
def test_another_file_of_answers_is_refused(whole, change):
    lines = [json.dumps(row) for row in change([json.loads(line) for line in LINES])]
    with pytest.raises(AnswersError):
        library_ranking.read_answers(lines, whole.plan)


def test_the_updates_live_meko_missed_are_those_that_only_full_patterns_can_serve(whole):
    live_, _ = library_ranking.read_answers(LINES, whole.plan)
    only_full = [
        {whole.text[i] for i in ok} <= library_ranking.full(u.query, whole.plan.patterns, MEM0)
        for u, ok in zip(whole.updates, whole.accepted, strict=True)
    ]
    assert [not yes for yes in library_ranking.served(whole, live_)] == only_full
    # The page's example: the second most used question.
    question = whole.plan.queries[1]
    playbook = {p.pattern_id: p.playbook for p in whole.plan.patterns}
    fake = asyncio.run(library_ranking.answers_of(whole.plan))[question]
    mine = [(u, ok) for u, ok in zip(whole.updates, whole.accepted, strict=True) if u.query == question]
    assert (len(mine), len(question.split("; "))) == (19, 9)
    assert all({playbook[i] for i in fake} == {u.playbook} and {*fake} & ok for u, ok in mine)
    assert {whole.text[i] for i in fake} <= library_ranking.full(question, whole.plan.patterns, MEM0)
    assert not any({*live_[question]} & ok for _, ok in mine)
    assert {playbook[i] for i in live_[question]} == {"A1"}
    assert all("password-only" in whole.text[i] for i in live_[question])
    row = COUNTED["by_question"][1]
    assert row["live"] == row["searches"][MEM0]


def test_the_two_swaps_by_hand():
    a, b, c = "a", "b", "c"
    came = {"q1": [a, a, a], "q2": [b, b, b]}
    sets = {"q1": frozenset({b}), "q2": frozenset({a})}
    # Of the 6 ways to name three texts, "a" and "b" both miss their questions' sets in 3.
    found = library_ranking.other_names([a, b, c], came, sets, 0, 30_000)
    assert found / 30_000 == pytest.approx(3 / 6, abs=0.02)
    assert library_ranking.other_names([a, b, c], came, sets, 6, 100) == 100
    groups = [frozenset({a}), frozenset({b})]
    assert library_ranking.other_questions(groups, came, sets, 0) == (1, 2)


def test_at_random_agrees_with_drawing(whole):
    """The calculated chance of an accepted pattern is the page's of the library."""
    live_, _ = library_ranking.read_answers(LINES, whole.plan)
    assert library_ranking.at_random(whole, live_)["updates_served"] == 171.2
    # With only one text left to draw from, a random pick is that text.
    texts = set(whole.text.values())
    answer = {q: ("seed-100:pattern-1",) * 3 for q in whole.plan.queries}
    kept = max(texts, key=lambda t: sum(t == x for x in whole.text.values()))
    answer = dict.fromkeys(answer, tuple(i for i, t in whole.text.items() if t == kept)[:3])
    rest = library_ranking.at_random(whole, answer, dict.fromkeys(answer, frozenset(texts - {kept})))
    assert (rest["by_text"]["mean"], rest["all_texts_in_order"]) == (3.0, 42.0)


@pytest.mark.parametrize(
    ("says", "mean", "served", "expected"),
    [
        ("avoids", 2.0, 88, "explained"),
        ("avoids", 2.0, 132, "explained"),
        ("avoids", 2.0, 87, "partly explained"),
        ("avoids", 2.0, 133, "partly explained"),
        ("avoids", 1.99, 110, "partly explained"),
        ("in part", 3.0, 110, "partly explained"),
        ("does not avoid", 3.0, 110, "not explained"),
    ],
)
def test_the_rule_s_verdict(says, mean, served, expected):
    agrees = {"by_text": {"mean": mean}, "updates_served": served}
    assert library_ranking.verdict({"says": says}, agrees, 110, 224) == expected


def test_the_live_counts_are_the_published_ones():
    """The file of answers belongs to the run that docs/pattern-library.md publishes."""
    run = json.loads((DOCS / "results" / "library-live.json").read_text("utf-8"))
    as_is = COUNTED["agreement"][AS_IS]
    assert run["this_run"]["hit_at_3"]["updates"]["found"] == COUNTED["live"]["updates_served"]
    assert run["fakemeko"]["hit_at_3"]["updates"]["found"] == as_is["updates_served"]
    assert run["answers"]["same_patterns_as_fakemeko"] == as_is["by_pattern"]["questions"]
    assert run["answers"]["same_texts_as_fakemeko"] == as_is["by_text"]["questions"]
    assert run["answers"]["repeats_the_same"] == COUNTED["live"]["the_same_answer"]


# ----- the page -----------------------------------------------------------------------------------


def table(after: str) -> list[list[str]]:
    found = re.search(r"(?:^\|.*\|\n)+", TEXT[TEXT.index(after) :], re.MULTILINE)
    assert found
    rows = [[c.strip().strip("*") for c in line.strip("|").split("|")] for line in found[0].splitlines()]
    return rows[2:]


def test_the_page_s_tables_are_the_committed_counts():
    full = [COUNTED["full_patterns"][r] for r in READINGS]
    assert table("### Part 1: no answer") == [
        [name, *(str(value(f)) for f in full)]
        for name, value in (
            ("Questions with a full pattern", lambda f: f["questions_with_one"]),
            ("Places in their answers", lambda f: f["places"]),
            ("Places with a full pattern, live Meko", lambda f: f["full_in_the_answers"]),
            ("By chance", lambda f: f["by_chance"]),
            ("Test 1, other names for the texts: p", lambda f: f"{f['other_names']['p']:.3f}"),
            ("Test 2, other questions for the answers: p", lambda f: f"{f['other_questions']['p']:.2f}"),
            ("Live Meko and full patterns", lambda f: f["says"]),
            ("Updates that only full patterns can serve",
             lambda f: f["updates_only_full_patterns_can_serve"]["updates"]),
            ("Of these, served by live Meko",
             lambda f: f["updates_only_full_patterns_can_serve"]["served_live"]),
        )
    ]  # fmt: skip
    agreement = COUNTED["agreement"]

    def row(a: dict[str, Any]) -> list[str]:
        return [
            f"{a['by_text']['mean']:.2f}", str(a["by_text"].get("questions", {}).get("3", "")),
            f"{a['by_pattern']['mean']:.2f}", str(a["first_text_the_same"]), str(a["all_texts_in_order"]),
            str(a["updates_served"]), str(a["updates_that_agree"]),
        ]  # fmt: skip

    rows = table("### Part 2: the same answers")
    assert [r[1:] for r in rows] == [row(a) for a in agreement.values()]
    assert [r[0] for r in rows] == [
        "FakeMeko as it is", "The measured score, plain words", "The measured score, mem0's words",
        "The shortest texts first", "Three at random",
    ]  # fmt: skip
    assert [r[1:] for r in table("## One more word")] == [
        [str(e["without"]), str(e["with"])] for e in COUNTED["extra_word"].values()
    ]


def test_the_page_s_sentences_are_the_committed_counts():
    text = " ".join(TEXT.split())
    mem0, best = COUNTED["full_patterns"][MEM0], COUNTED["agreement"][MEM0]
    plain, after = COUNTED["full_patterns"][PLAIN], COUNTED["added_after_the_count"]
    rest, none = after["three_at_random_of_the_rest"], after["questions_without_a_full_pattern"]
    live_ = COUNTED["live"]["updates_served"]
    assert COUNTED["verdict"] == {PLAIN: "partly explained", MEM0: "explained"}
    assert (COUNTED["live"]["asked_again"], COUNTED["live"]["the_same_answer"]) == (10, 10)
    assert (plain["different_sets"], plain["other_questions"]["ways"]) == (6, 720)
    assert mem0["updates_only_full_patterns_can_serve"]["updates"] == COUNTED["updates"] - live_ == 114
    where = [f["the_same_texts_where_not_full"] for f in (plain, mem0)]
    for said in (
        f"{best['all_texts_in_order']} of the 42 answers have the same three texts",
        f"comes back for {best['updates_served']} of the 224 updates (live {live_})",
        f"for {best['updates_that_agree']} of the 224 the two say the same",
        f"0 of {mem0['places']} places, where chance would give {mem0['by_chance']:.0f}",
        f"took {where[0]['held']} places in the answers to questions for which they are not (by chance"
        f" {where[0]['by_chance']} with plain words, {where[1]['by_chance']} with mem0's)",
        f"would share {rest['by_text']['mean']} of 3 texts with live Meko, and serve"
        f" {rest['updates_served']} updates",
        f"for {none['questions']} questions with {none['updates']} updates. Live Meko served all"
        f" {none['served_live']}, FakeMeko as it is {none['served_by_fakemeko_as_it_is']}.",
        f"For {42 - best['by_text']['questions']['3']} of the 42 questions they did not.",
        f"Live Meko itself: {live_} updates.",
    ):
        assert said in text, said
    assert where[0]["held"] == where[1]["held"]
    orders = after["orders_of_writing"]
    assert [orders[k] for k in ("by_text_mean", "all_texts_in_order", "updates_served")] == [
        [2.64, 2.64], [35, 35], [105, 105],
    ]  # fmt: skip
    assert COUNTED["extra_word"][AS_IS]["with"] == COUNTED["agreement"][AS_IS]["updates_served"]


def test_the_limits_of_the_prepared_run_are_the_library_s_own_counts():
    offline = json.loads((DOCS / "results" / "pattern-library.json").read_text("utf-8"))
    assert offline["shuffled_orders"]["hit_at_3"] == [library_live.BRINGS_BACK, 219]
    assert int(offline["sizes"]["60"]["random_pick"]["updates"]) == library_live.RANDOM_SERVES


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT)
    assert {args.command for args in given} == {"library", "libraryranking"}
    runs = [(a.check, a.live_confirm) for a in given if a.command == "library" and a.extra_word]
    assert {(False, False), (True, False), (False, True)} == set(runs)


# ----- the command, and the prepared live run on FakeMeko ------------------------------------------


def test_the_command_writes_the_committed_file(tmp_path, capsys):
    assert main(["libraryranking", "--out", str(tmp_path)]) == 0
    written = (tmp_path / "library-ranking.json").read_bytes()
    assert json.loads(written) == COUNTED
    assert written.decode() == (DOCS / "results" / "library-ranking.json").read_text("utf-8")
    printed = capsys.readouterr().out
    assert "the lowered score, mem0's words: explained" in printed
    assert "not a result of the study" in printed


def test_the_prepared_run_costs_what_the_page_says(whole, frozen, tmp_path):
    plan = library_live.plan_of(whole.plan.worlds, extra_word=True)
    run = asyncio.run(library_live.rehearse(plan, tmp_path, ShowcaseOptions(), Settings()))
    rows = re.findall(r"^\| `(\w+)` \| (\d+) \| (\d+) \|$", TEXT, re.MULTILINE)
    assert {name: (int(calls), int(cap)) for name, calls, cap in rows} == {
        bucket: (n, run["allocation"][bucket]) for bucket, n in run["used"].items() if n
    }
    assert f"About {run['live_minutes']} minutes, one datapack" in TEXT
    assert run["this_run"]["hit_at_3"]["updates"] == {"found": 219, "of": 224}
    assert run["extra_word"] == {
        "word": "ocarina", "questions": 42, "memories_with_it": 0, "reading": "brings them back",
    }  # fmt: skip
    assert run["incomplete"] == []
    with pytest.raises(Refused, match="no run of rta showcase"):
        public_of(run, rehearsal=True)


@pytest.fixture(scope="module")
def two(worlds) -> list[library.WorldLibrary]:
    return worlds[:2]


def go(tmp_path: Path, two: Any, datapacks: int = 10, *, extra_word: bool = True) -> tuple[Any, list[str]]:
    """The live run's path with every refusal; what it returns, and the questions that went out."""
    plan = library_live.plan_of(two, extra_word=extra_word)
    backend = live._Backend(Settings(), tmp_path / "dry")
    options = ShowcaseOptions(confirmed=True, datapacks=datapacks)
    allocation = allocation_for({"context_search": 53, "memory_add": 60})
    record = asyncio.run(
        showcase.guarded(
            plan.kind, library_live._body(plan), tmp_path / "out", backend, allocation, options, refuse=True
        )
    )
    asked = [args["query"] for tool, args in backend.fake.calls if tool == "context_search"][1:]
    return record, asked


def test_the_extra_word_is_in_every_question_and_only_with_the_option(frozen, tmp_path, two):
    queries = library_live.plan_of(two).queries
    without, asked = go(tmp_path, two, extra_word=False)
    assert asked == [*queries, *queries[:10]]
    assert "extra_word" not in without
    # A run of its own: the library run before it does not refuse it, and neither uses the other's pool.
    record, asked = go(tmp_path, two)
    assert asked == [f"{q}; ocarina" for q in queries]
    assert (record["pool"], without["pool"]) == ("library-extra", "library")
    assert record["asked"]["repeated"] == 0
    assert record["incomplete"] == []
    kept = (Path(record["directory"]) / "answers.jsonl").read_text("utf-8").splitlines()
    assert [json.loads(line)["query"] for line in kept] == list(queries)  # as it was meant
    with pytest.raises(LiveRunRefused, match="the library-extra ran before"):
        go(tmp_path, two)


def test_it_leaves_at_most_34_datapacks(frozen, tmp_path, two):
    with pytest.raises(LiveRunRefused, match="34 datapacks and 1 new are more than the 34 that the account"):
        go(tmp_path, two, datapacks=34)
    go(tmp_path, two, datapacks=33)
    go(tmp_path / "other", two, datapacks=39, extra_word=False)  # the library run keeps its own limit


@pytest.mark.parametrize(
    ("found", "covered", "expected"),
    [
        (211, 224, "brings them back"), (210, 224, "helps"), (172, 224, "helps"),
        (171, 224, "does not help"), (223, 223, None),
    ],
)  # fmt: skip
def test_the_reading_of_the_prepared_run(found, covered, expected):
    record = {
        "updates": {"covered": covered, "of": 224},
        "this_run": {"hit_at_3": {"updates": {"found": found, "of": covered}}},
    }
    assert library_live.reading(record) == expected
