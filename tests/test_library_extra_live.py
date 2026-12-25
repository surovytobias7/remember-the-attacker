"""The live run of ``rta library --extra-word`` (docs/library-ranking.md, "The live result with one more
word"): every number of the section is counted again from the committed answers.
No live Meko call, no quota."""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from rta.detect import library, library_live
from rta.detect import library_ranking as ranking
from rta.detect.extra_word import WORD
from rta.detect.features import PHRASES
from rta.detect.library_ranking import AS_IS, MEM0, PLAIN, READINGS, Library

DOCS = Path(__file__).parents[1] / "docs"
RESULTS = DOCS / "results"
PAGE = (DOCS / "library-ranking.md").read_text("utf-8")
SECTION = PAGE[PAGE.index("## The live result with one more word") : PAGE.index("## The live run\n")]
SAID = " ".join(SECTION.split())
RAW = (RESULTS / "library-extra-live-answers.jsonl").read_text("utf-8")
ROWS = [json.loads(line) for line in RAW.splitlines()]
RUN = json.loads((RESULTS / "library-extra-live.json").read_text("utf-8"))
FIRST = json.loads((RESULTS / "library-live.json").read_text("utf-8"))
COUNTED = json.loads((RESULTS / "library-ranking.json").read_text("utf-8"))


@pytest.fixture(scope="module")
def whole() -> Library:
    return Library.of([asyncio.run(library.read_world(seed)) for seed in library.SEEDS])


@pytest.fixture(scope="module")
def live() -> ranking.Answers:
    return {row["query"]: tuple(row["answer"]) for row in ROWS}


@pytest.fixture(scope="module")
def before(whole) -> ranking.Answers:
    """The first live run, without the word."""
    return ranking.read_answers(ranking.ANSWERS.read_text("utf-8").splitlines(), whole.plan)[0]


@pytest.fixture(scope="module")
def fake(whole) -> ranking.Answers:
    return asyncio.run(ranking.answers_of(whole.plan, word=WORD))


def shared(whole: Library, a: ranking.Answers, b: ranking.Answers, question: str) -> int:
    texts = [Counter(whole.text[i] for i in answers[question]) for answers in (a, b)]
    return (texts[0] & texts[1]).total()


# ----- the files ----------------------------------------------------------------------------------


def test_the_answers_hold_simulated_content_only(whole):
    """The 42 questions as they were meant, in the order they were asked, and names of patterns."""
    known, phrases = set(whole.text), set(PHRASES.values())
    assert [row["query"] for row in ROWS] == list(whole.plan.queries)
    for row in ROWS:
        assert row.keys() == {"query", "answer"}
        assert set(row["query"].split("; ")) <= phrases
        assert len(row["answer"]) == len(set(row["answer"])) == 3
        assert set(row["answer"]) <= known
    assert WORD not in RAW
    assert not any(WORD in text for text in whole.text.values())


def test_the_published_counts_are_counted_again_from_the_answers(whole, live):
    offline = asyncio.run(_whole_lists(whole))
    again = library_live.compare(whole.plan, [live[q] for q in whole.plan.queries], [], offline)
    for side in ("this_run", "fakemeko"):
        counted = again[side]
        for left_out in ("missed", "accepted_patterns_mean"):
            del counted[left_out]
        for part in ("rank", "random_pick"):
            counted[part] = counted[part]["updates"]
    # The same fields as the first run's file, and what the run says of its word.
    assert RUN.keys() == {*FIRST, "extra_word"}
    assert {name: RUN[name] for name in again} == json.loads(json.dumps(again))
    assert RUN["fakemeko"] == FIRST["fakemeko"]
    assert RUN["extra_word"] == {
        "word": WORD, "questions": 42, "memories_with_it": 0, "reading": library_live.reading(again),
    }  # fmt: skip
    assert (RUN["kind"], RUN["rehearsal"], RUN["incomplete"]) == ("library-extra", False, [])
    assert RUN["earlier_start"] == "none"


async def _whole_lists(whole: Library) -> list[tuple[str, ...]]:
    search = await library.FakeSearch.of(whole.plan.patterns)
    return [await search.ask(f"{q}; {WORD}", len(whole.plan.patterns)) for q in whole.plan.queries]


def test_nothing_private_is_published():
    text = json.dumps(RUN) + RAW
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", text)  # an id of a datapack or a conversation
    assert "datapack" not in text
    assert not re.search(r"/home|@|-patterns", text)


# ----- the page -----------------------------------------------------------------------------------


def tables() -> list[list[list[str]]]:
    return [
        [[c.strip().strip("*") for c in line.strip("|").split("|")] for line in found.splitlines()[2:]]
        for found in re.findall(r"(?:^\|.*\|\n)+", SECTION, re.MULTILINE)
    ]


def of(count: dict[str, int]) -> str:
    return f"{count['found']} of {count['of']}"


def test_the_table_of_the_result(whole):
    sides = (RUN["this_run"], FIRST["this_run"], RUN["fakemeko"])
    chance = 1.0
    missed: dict[Any, float] = {}
    for u, ok in zip(whole.updates, whole.accepted, strict=True):
        missed[u.case] = missed.get(u.case, chance) * (1 - library.random_pick(len(ok), 60))
    cases = f"{sum(1 - m for m in missed.values()):.1f}"

    def row(name: str, value: Any, last: str = "") -> list[str]:
        return [name, *(str(value(side)) for side in sides), last]

    assert tables()[0] == [
        row("Top 3 holds an accepted pattern, of 224 updates",
            lambda s: s["hit_at_3"]["updates"]["found"], str(RUN["this_run"]["random_pick"])),
        row("The same, of 110 cases", lambda s: s["hit_at_3"]["cases"]["found"], cases),
        row("First accepted one at rank 1, 2, 3, updates", lambda s: ", ".join(map(str, s["rank"].values()))),
        row("Own crew's accepted pattern in the top 3, updates", lambda s: of(s["own_crew"]["updates"])),
        row("The same, cases", lambda s: of(s["own_crew"]["cases"])),
        row("First accepted one has the same playbook, updates",
            lambda s: of(s["right_playbook"]["updates"])),
        row("The same, cases", lambda s: of(s["right_playbook"]["cases"])),
    ]  # fmt: skip
    assert "24 December 2026, 23:16 UTC" in SAID
    assert RUN["started"].startswith("2026-12-24T23:16")
    assert FIRST["started"].startswith("2026-12-24T17:19")
    assert f"for about {RUN['minutes']} minutes" in SAID


def test_the_table_of_the_full_patterns(whole, live):
    now = [ranking.full_patterns(whole, live, r, shuffles=1) for r in READINGS]
    then = [COUNTED["full_patterns"][r] for r in READINGS]
    only = "updates_only_full_patterns_can_serve"
    assert tables()[1] == [
        ["Places with a full pattern, live Meko without the word",
         *(f"{f['full_in_the_answers']} of {f['places']}" for f in then)],
        ["Places with a full pattern, live Meko with the word",
         *(f"{f['full_in_the_answers']} of {f['places']}" for f in now)],
        ["By chance", *(str(f["by_chance"]) for f in now)],
        ["Updates that only full patterns can serve, served without the word",
         *(f"{f[only]['served_live']} of {f[only]['updates']}" for f in then)],
        ["The same, with the word", *(f"{f[only]['served_live']} of {f[only]['updates']}" for f in now)],
    ]  # fmt: skip
    plain = {q: ranking.full(q, whole.plan.patterns, PLAIN) for q in whole.plan.queries}
    without = [q for q, full in plain.items() if full and not any(whole.text[i] in full for i in live[q])]
    there = COUNTED["full_patterns"][PLAIN]["questions_with_one"]
    assert f"no full pattern for {len(without)} of the {there} questions" in SAID


def test_the_questions_without_a_full_pattern_got_nearly_the_same_texts(whole, live, before):
    full = {q: ranking.full(q, whole.plan.patterns, MEM0) for q in whole.plan.queries}
    assert sorted(shared(whole, live, before, q) for q in full if not full[q]) == [2, 3, 3, 3]
    assert "That is so for 4 questions. For 3 of them the three texts are the same" in SAID
    assert "for the other one 2 of 3" in SAID
    plain = [q for q in full if not ranking.full(q, whole.plan.patterns, PLAIN)]
    more = [q for q in plain if full[q]]
    assert not any(shared(whole, live, before, q) for q in more)
    assert f"With plain words {len(plain)} questions have no full pattern. The other {len(more)} have" in SAID


def test_what_is_not_better(whole, live, before, fake):
    of_pattern = {p.pattern_id: p.playbook for p in whole.plan.patterns}
    other = Counter()
    for u, ok in zip(whole.updates, whole.accepted, strict=True):
        first = next((of_pattern[i] for i in live[u.query] if i in ok), None)
        if u.attack and first not in (None, u.playbook):
            other[u.playbook, first] += 1
    right = RUN["this_run"]["right_playbook"]["updates"]
    assert other == {("A4", "A5"): right["of"] - right["found"]}  # a SIM swap, a help-desk reset
    assert f"For {other.total()} of {right['of']} updates of attacks" in SAID

    now, then, offline = (ranking.served(whole, answers) for answers in (live, before, fake))
    (lost,) = [n for n, yes in enumerate(now) if not yes]
    assert (then[lost], offline[lost]) == (True, True)
    assert {of_pattern[i] for i in live[whole.updates[lost].query]} == {whole.updates[lost].playbook}

    # With the word FakeMeko's three are those it gives without it.
    assert fake == asyncio.run(ranking.answers_of(whole.plan))
    agrees = ranking.agreement(whole, live, fake)
    assert agrees["all_texts_in_order"] == agrees["by_text"]["questions"]["3"]
    best = COUNTED["agreement"][MEM0]["by_text"]["mean"]
    for said in (
        f"for {agrees['all_texts_in_order']} of the 42 questions, and for"
        f" {agrees['by_text']['questions']['0']} they share none",
        f"On average it is {agrees['by_text']['mean']} of 3 texts. The lowered score had shared {best} with",
    ):
        assert said in SAID, said

    # Three at random from the patterns with every word only, or from all where there is none.
    would = {}
    for reading in READINGS:
        full = {q: ranking.full(q, whole.plan.patterns, reading) for q in whole.plan.queries}
        pool = {q: {i for i, t in whole.text.items() if t in found or not found} for q, found in full.items()}
        chances = [
            library.random_pick(len(ok & pool[u.query]), len(pool[u.query]))
            for u, ok in zip(whole.updates, whole.accepted, strict=True)
        ]
        would[reading] = f"{sum(chances):.1f}"
    assert f"would serve {would[MEM0]} updates with mem0's words, and {would[PLAIN]} with plain words" in SAID


def test_the_size_of_the_run():
    asked, updates, stored = RUN["asked"], RUN["updates"], RUN["library"]
    size = stored["patterns"]
    for said in (
        f"{size} patterns stored, {asked['answered']} of {asked['texts']} questions answered,"
        f" for all {updates['covered']} updates",
        "had been at 17:19 UTC the same day",
        f"it would be more than {library_live.RANDOM_SERVES}.",
        f"With these {size} patterns that never happened",
        f"(from all {size} where none is full)",
        f"with {size} patterns of {len(library.SEEDS)} development worlds, which have"
        f" {stored['different_texts']} texts",
        f"Code that checks all {size} patterns finds an accepted one for [all {updates['of']}]",
    ):
        assert said in SAID, said
    assert updates["covered"] == updates["of"]


def test_the_reading_and_the_prediction():
    found = RUN["this_run"]["hit_at_3"]["updates"]["found"]
    orders = json.loads((RESULTS / "pattern-library.json").read_text("utf-8"))["shuffled_orders"]
    least, most = orders["hit_at_3"]
    own = [RUN[side]["own_crew"]["updates"]["found"] for side in ("this_run", "fakemeko")]
    assert f"is there for {own[0]} of 206 updates. FakeMeko's {own[1]} moves between" in SAID
    assert f"moves between {orders['own_crew'][0]} and {orders['own_crew'][1]} with the order" in SAID
    assert f"brings them back**: {found} is at least {library_live.BRINGS_BACK}" in SAID
    assert f'It had said "probably {least} to {most}", and {found} is above that' in SAID
    fake_found = COUNTED["agreement"][AS_IS]["updates_served"]
    assert f"moves by {most - least} with the order of writing alone, so {found - fake_found} more" in SAID
    # The prediction and the rule stay as they were written before the run.
    page = " ".join(PAGE.split())
    assert (
        "with the extra word more than 171 updates get an accepted pattern, and probably 211 to 219, which is"
        " what FakeMeko gives in different orders of writing"
    ) in page
    assert "it **brings them back** if it is at least 211" in page


@pytest.mark.parametrize(
    "name", ["../README.md", "pattern-library.md", "submission.md", "live-ranking.md", "search-probe.md",
             "meko-usage.md"],
)  # fmt: skip
def test_the_other_pages_say_the_same_count(name):
    text = " ".join((DOCS / name).read_text("utf-8").split())
    found = RUN["this_run"]["hit_at_3"]["updates"]["found"]
    assert re.search(
        rf"\b{found}\b.{{0,250}}library-ranking\.md|library-ranking\.md.{{0,250}}\b{found}\b", text
    )
