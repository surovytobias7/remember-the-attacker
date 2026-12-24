"""``rta liveranking`` (rta.detect.live_ranking, docs/live-ranking.md): FakeMeko with the live score, the
extra word, the count, and the page's numbers against the committed file. FakeMeko and rules agents only."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections import Counter
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.detect import live_ranking, noreuse, second
from rta.detect.decision_record import open_records
from rta.detect.extra_word import NOTE, WORD, attach_extra_word
from rta.detect.features import CHANNELS, PHRASES
from rta.detect.live_ranking import (
    AS_NOW,
    DETECTORS,
    EXTRA,
    MEASURED,
    ONE,
    PATTERNS,
    PUBLISHED,
    SEARCHES,
    SECOND,
    SIGNALS,
)
from rta.detect.memory import MemoryMode, SharedMemory
from rta.detect.pipeline import Pipeline
from rta.detect.poisoning import Poisoning
from rta.detect.retrieval_gaps import CURATOR, attach_gaps
from rta.detect.run import AGENT_NAMES
from rta.memory import FakeMeko, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.fake import _vector
from rta.memory.fake_ranking import WORD_SCORE, measured, published, published_word_score, published_words
from tests.test_searchprobe import frozen, run, states

__all__ = ["frozen"]  # a fixture

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"
PAGE = (DOCS / "live-ranking.md").read_text("utf-8")
TEXT = " ".join(PAGE.split())
COUNTED = json.loads((DOCS / "results" / "live-ranking.json").read_text("utf-8"))
PROBE = json.loads((DOCS / "results" / "search-probe.json").read_text("utf-8"))
SECOND_COUNTED = json.loads((DOCS / "results" / "second-detector.json").read_text("utf-8"))
GROUPS = [(detector, kind) for detector in DETECTORS for kind in second.KINDS]  # the page's order
TOTAL = {(detector, kind): COUNTED["kinds"][kind]["total"][detector] for detector, kind in GROUPS}


def gateways(store: FakeMeko, run_id: str = "same") -> dict[str, MemoryGateway]:
    return {
        name: MemoryGateway(store, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id=run_id)
        for name in (*AGENT_NAMES, CURATOR)
    }


@pytest.fixture(scope="module")
def world() -> second.World:
    return second.read(second.NORMAL, 100)


@pytest.fixture(scope="module")
def runs(world: second.World) -> dict[str, Any]:
    return {search: asyncio.run(live_ranking.replay_with(world, ONE, search)) for search in SEARCHES}


# ----- FakeMeko with the live score ----------------------------------------------------------------


def test_the_measured_score_is_the_one_in_every_answer_of_the_live_probe() -> None:
    lowered = 0
    for answer in PROBE["answers"]:
        asked = _vector(answer["text"])
        for name, score, similarity in answer["answer"]:
            if score == similarity:
                continue
            lowered += 1
            assert name == f"{answer['topic']}/full"
            assert measured(asked, asked, similarity) == pytest.approx(score, abs=1e-6)
    assert lowered == 12
    assert "in all 12 answers with such a memory: the score is (similarity + 0.0070336) / 2" in TEXT
    assert WORD_SCORE == 0.0070336


def test_the_live_probe_finds_on_it_what_it_found_on_live_meko(frozen, tmp_path) -> None:
    """The whole probe, on FakeMeko with the live score: shown, 3 of 3, and nothing else."""
    record = run(tmp_path, FakeMeko(every_word=measured))
    assert record["loss"] == PROBE["loss"] == {"topics": 3, "of": 3}
    assert states(record) == {"every_word_lowers"}
    assert {k: v["state"] for k, v in record["causes"].items()} == {
        k: v["state"] for k, v in PROBE["causes"].items()
    }


def ask(store: FakeMeko, texts: list[str], question: str, limit: int = 10) -> list[tuple[str, float, float]]:
    async def go() -> Any:
        gateway = MemoryGateway(store, FAKE_DATAPACKS, agent_id="rta-decider", run_id="r")
        for n, text in enumerate(texts):
            await gateway.write_signal(str(n), text, {})
        return await gateway.recall_behavior(question, limit)

    return [(hit.text, hit.score, hit.raw) for hit in asyncio.run(go()).hits]


def test_only_a_memory_with_every_word_is_lowered_and_the_limit_looks_at_the_similarity() -> None:
    full, near = "red lamp; green door; old key", "red lamp; green door"
    rows = ask(FakeMeko(every_word=measured), [full, near], "red lamp; old key")
    assert [text for text, _, _ in rows] == [near, full]
    assert rows[0][1] == rows[0][2]
    assert rows[1][1] == pytest.approx((rows[1][2] + WORD_SCORE) / 2, abs=1e-6)
    plain = ask(FakeMeko(), [full, near], "red lamp; old key")
    assert [text for text, _, _ in plain] == [full, near]
    assert [raw for _, _, raw in plain] == [None, None]
    # A similarity above 0.2 whose half is below it stays in the answer.
    long = "lamp " + " ".join(f"w{n}" for n in range(12))
    ((_, score, raw),) = ask(FakeMeko(every_word=measured), [long], "lamp")
    assert score < 0.2 < raw


def test_the_words_and_numbers_of_the_check_are_those_of_mem0() -> None:
    """The word lists were read off spaCy 3.8 with en_core_web_sm, phrase by phrase; some of them here."""
    for phrase, words in {
        "password-only login on a new device": "password login new device",
        "activity from a hosting provider network": "activity host hosting provider network",
        "burst of failed password logins": "burst fail password login",
        "transfer limit changed": "transfer limit change",
        "device already used by another account": "device account",
        "support call from an unregistered number": "support unregistered number",
        "caller number already heard about another account": "caller number hear account",
    }.items():
        assert phrase in PHRASES.values()
        assert published_words(_vector(phrase)) == Counter(words.split())
    assert published_word_score(12) == pytest.approx(WORD_SCORE, abs=1e-7)
    assert [round(published_word_score(n), 3) for n in (3, 6, 9, 15, 16)] == [
        0.031,
        0.016,
        0.012,
        0.007,
        0.003,
    ]
    asked, held = _vector("burst of failed logins"), _vector("a burst; login failed")
    assert measured(asked, held, 0.8) == 0.8
    assert published(asked, held, 0.8) == pytest.approx((0.8 + published_word_score(3)) / 2)


# ----- off by default ------------------------------------------------------------------------------

# sha256 of every decision, trace, statistic and Meko call of world 100, taken on main before the two switches
# existed (2a81d71).
BEFORE = {
    second.NORMAL: "7eba74bdced1e66dadd4b50d8836833d37a9eb17670ca724311611d7a8ca57b6",
    second.NO_REUSE: "78b2008ddda9ebddce952bee141f3554be4305779224ebe604ec0e5870e282c0",
}


@pytest.mark.parametrize("kind", list(BEFORE))
def test_without_the_switches_everything_is_byte_identical_to_before(kind: str) -> None:
    store = FakeMeko()
    result = asyncio.run(noreuse.replay(second.read(kind, 100), gateways(store), "same"))
    text = json.dumps([result.decisions, result.traces, result.stats, store.calls], sort_keys=True)
    assert hashlib.sha256(text.encode()).hexdigest() == BEFORE[kind]


def test_nothing_but_the_count_turns_them_on() -> None:
    assert FakeMeko().every_word is None
    assert SharedMemory(MemoryMode.OFF).extra_word is None
    using = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "rta").rglob("*.py")
        if re.search(r"every_word=\w|attach_extra_word\(\w+\)|ExtraWord\(\)", path.read_text("utf-8"))
    }
    assert using == {
        "rta/detect/live_ranking.py", "rta/detect/extra_word.py", "rta/memory/fake_ranking.py",
        "rta/detect/library_ranking.py",  # rta libraryranking: a count of its own
        "rta/detect/library_live.py",  # rta library, with --extra-word only (tests/test_library_ranking.py)
    }  # fmt: skip


# ----- the extra word ------------------------------------------------------------------------------


def test_the_word_goes_into_every_search_and_nowhere_else_in_meko(runs: dict[str, Any]) -> None:
    result, store = runs[EXTRA]
    searches = [args for tool, args in store.calls if tool in ("memory_search", "context_search")]
    assert len(searches) == 2 * len(result.traces)
    assert all(args["query"].endswith(f"; {WORD}") for args in searches)
    others = [args for tool, args in store.calls if tool not in ("memory_search", "context_search")]
    assert others
    assert WORD not in json.dumps(others)


def test_the_trace_and_the_turn_show_the_question_as_it_was_meant(runs: dict[str, Any]) -> None:
    result, store = runs[EXTRA]
    turns = {json.loads(m["input"])["event_id"]: m for m in store.messages.values()}
    sent = [args["query"] for tool, args in store.calls if tool == "memory_search"]
    for line, query in zip(result.traces, sent, strict=True):
        question = line["question"]
        assert question == {
            "asked": query.removesuffix(f"; {WORD}"),
            "extra_word": WORD,
            "memories_with_it": 0,
        }
        assert json.loads(turns[line["event_id"]]["metadata"]) == {
            "question": question["asked"], "question_note": NOTE,
        }  # fmt: skip
    assert result.stats["extra_word"] == {
        "word": WORD, "questions": len(result.traces), "memories_with_it": 0,
    }  # fmt: skip
    # The turn's text is as without it, and so is the rest of the trace but the search scores.
    plain, before = runs[AS_NOW]
    text = [(m["input"], m["output"], m["reasoning"]) for m in store.messages.values()]
    assert text == [(m["input"], m["output"], m["reasoning"]) for m in before.messages.values()]
    assert result.decisions == plain.decisions
    assert set(result.traces[0]) - set(plain.traces[0]) == {"question"}
    # The page's example is one of them, and the note is the page's.
    shown = json.loads(re.search(r"```json\n(.+?)```", PAGE, re.DOTALL).group(1))
    assert {line["event_id"]: line["question"] for line in result.traces}["ev-00361"] == shown
    assert f'"{NOTE}"' in TEXT


def test_none_of_our_texts_holds_the_word() -> None:
    ours = [*PHRASES.values(), *CHANNELS]
    ours += [path.read_text("utf-8") for path in (ROOT / "rta" / "playbooks").glob("*.md")]
    assert not any(WORD in text.lower() for text in ours)


def test_a_returned_memory_with_the_word_is_told() -> None:
    store = FakeMeko()
    memory = SharedMemory(MemoryMode.PATTERNS, gateways(store))
    word = attach_extra_word(memory)

    async def go() -> None:
        await memory.gateways["decider"].write_signal("k", f"new payee added {WORD}", {})
        await memory.recall("case-1", "a", {"new_payee"}, (), 0)

    asyncio.run(go())
    trace, turn = word.explain()
    assert trace == {"asked": "new payee added", "extra_word": WORD, "memories_with_it": 1}
    assert WORD not in json.dumps(turn)
    assert word.explain() == (None, {})  # an update that asks nothing says nothing
    assert word.summary() == {"word": WORD, "questions": 1, "memories_with_it": 1}


def test_what_it_does_not_go_together_with() -> None:
    with pytest.raises(ValueError, match="needs a memory"):
        attach_extra_word(SharedMemory(MemoryMode.OFF))
    there = gateways(FakeMeko())
    with pytest.raises(ValueError, match="raw support chats"):
        attach_extra_word(SharedMemory(MemoryMode.PATTERNS, there, poisoning=Poisoning.NAIVE))
    memory = SharedMemory(MemoryMode.PATTERNS, there)
    attach_gaps(memory, there)
    with pytest.raises(ValueError, match="retrieval gaps"):
        attach_extra_word(memory)
    memory = SharedMemory(MemoryMode.PATTERNS, there)
    attach_extra_word(memory)
    with pytest.raises(ValueError, match="extra word"):
        attach_gaps(memory, there)
    for first in (True, False):  # whichever is turned on first
        memory = SharedMemory(MemoryMode.PATTERNS, there)
        if first:
            attach_extra_word(memory)
        records = asyncio.run(open_records("r", memory, there, enabled=True))
        if not first:
            attach_extra_word(memory)
        with pytest.raises(ValueError, match="extra word"):
            Pipeline([], {}, memory, [], run_id="r", records=records)


# ----- the count -----------------------------------------------------------------------------------


def test_a_search_is_counted_as_the_rule_says(world: second.World, runs: dict[str, Any]) -> None:
    """Again from the calls alone, for one detector on world 100."""
    events = {e["event_id"] for e in second.after(world, world.events)}
    for search in (AS_NOW, MEASURED, EXTRA):
        result, store = runs[search]
        rows = {m.id: m for m in store.memories[str(FAKE_DATAPACKS.signals)].values()}
        lines = {line["event_id"]: line for line in result.traces}
        order = iter(result.traces)
        stored: list[str] = []
        ids = iter(rows)
        found = Counter()
        for tool, args in store.calls:
            if tool == "memory_add" and args["datapack_id"] == str(FAKE_DATAPACKS.signals):
                stored.append(next(ids))
            if tool != "memory_search":
                continue
            line = next(order)
            asks = set(_vector(args["query"].removesuffix(f"; {WORD}")))
            full = {i for i in stored if asks <= set(rows[i].vector)
                    and rows[i].metadata["case_id"] != line["case_id"]}  # fmt: skip
            back = {m["memory_id"] for m in lines[line["event_id"]]["memories_used"]}
            if line["event_id"] in events:
                found.update(searches=1, one_stored=bool(full), came_back=bool(full & back))
        counted = live_ranking.came_back(store, events)[SIGNALS]
        assert {name: counted[name] for name in found} == found
        assert found["one_stored"]


@pytest.mark.parametrize("processes", [1, 2])
def test_the_committed_counts_come_out_again(processes: int) -> None:
    seeds = (100, 106) if processes == 1 else (117,)
    again = live_ranking.study(seeds, processes)
    for kind, found in again["kinds"].items():
        committed = COUNTED["kinds"][kind]
        assert found["worlds"] == [row for row in committed["worlds"] if row["seed"] in seeds]
        assert found["variant"] == committed["variant"]
    assert (COUNTED["cutoff"], COUNTED["extra_word"]) == (72, WORD)


def test_the_totals_are_the_worlds_added_up() -> None:
    for (detector, kind), total in TOTAL.items():
        rows = COUNTED["kinds"][kind]["worlds"]
        assert [row["seed"] for row in rows] == list(live_ranking.SEEDS)
        assert live_ranking.total([row[detector] for row in rows]) == total
        assert (total["campaigns"], total["genuine_customers"]) == (120, 2680)
    assert live_ranking.reading(list(TOTAL.values())) == COUNTED["reading"]


def test_as_now_is_what_the_second_detector_s_page_published() -> None:
    names = {ONE: second.ONE, SECOND: second.REBUILD}
    for (detector, kind), _ in TOTAL.items():
        theirs = SECOND_COUNTED["kinds"][kind]["worlds"]
        for row, there in zip(COUNTED["kinds"][kind]["worlds"], theirs, strict=True):
            ours = row[detector]
            assert [c[AS_NOW] for c in ours["campaigns"]] == [c[names[detector]] for c in there["campaigns"]]
            assert ours["genuine_flagged"][AS_NOW] == there["genuine_flagged"][names[detector]]


@pytest.mark.parametrize(
    ("changes", "word"),
    [
        ([(0, 0), (0, 0)], "no effect on catches"),
        ([(1, 0), (0, 0)], "helps"),
        ([(1, 0), (0, 1)], "mixed"),
        ([(0, 0), (0, 1)], "does not help"),
        ([(1, 1), (0, 0)], "does not help"),  # other attacks, but not more
    ],
)
def test_the_rule_s_words(changes: list[tuple[int, int]], word: str) -> None:
    group = TOTAL[ONE, second.NORMAL]
    groups = [group | {"extra_word_against_measured": {"gained": g, "lost": n}} for g, n in changes]
    assert live_ranking.reading(groups)["the_extra_word"] == word


def test_the_command_prints_the_count_and_writes_it(monkeypatch, capsys, tmp_path) -> None:
    monkeypatch.setattr(live_ranking, "study", partial(live_ranking.study, (100,)))
    assert main(["liveranking", "--processes", "1", "--out", str(tmp_path)]) == 0
    said = capsys.readouterr().out
    written = json.loads((tmp_path / "live-ranking.json").read_text("utf-8"))
    printed = [line.split()[-5:] for line in said.splitlines() if line.startswith("(2)")]
    assert printed == [
        [str(found["came_back"]), "of", str(found["one_stored"]), str(total["caught"][MEASURED]),
         str(total["genuine_flagged"][MEASURED])]
        for detector, kind in GROUPS
        for total in [written["kinds"][kind]["total"][detector]]
        for found in [total["every_word"][MEASURED][SIGNALS]]
    ]  # fmt: skip
    assert "not a result of the study" in said
    assert main(["liveranking", "--processes", "0", "--out", str(tmp_path / "none")]) == 2
    assert not (tmp_path / "none").exists()


# ----- the page ------------------------------------------------------------------------------------


def tables() -> list[list[list[str]]]:
    found = re.findall(r"(?:^\|.*\|\n)+", PAGE, re.MULTILINE)
    return [
        [[c.strip().replace("*", "") for c in line.strip("|\n").split("|")] for line in t.splitlines()[2:]]
        for t in found
    ]


def signals(search: str, name: str) -> list[int]:
    return [total["every_word"][search][SIGNALS][name] for total in TOTAL.values()]


def test_the_page_s_tables_are_the_committed_counts() -> None:
    short, _, back, did, _, _ = tables()
    expected = []
    for detector in DETECTORS:
        mine = [total for (who, _), total in TOTAL.items() if who == detector]
        expected.append(["", "", ""])
        for search in (AS_NOW, MEASURED, EXTRA):
            found = [total["every_word"][search][SIGNALS] for total in mine]
            expected.append([
                f"{sum(f['came_back'] for f in found)} of {sum(f['one_stored'] for f in found)}",
                str(sum(total["caught"][search] for total in mine)),
                str(sum(total["genuine_flagged"][search] for total in mine)),
            ])  # fmt: skip
    assert [line[1:] for line in short] == expected
    assert [line[1:] for line in back] == [
        [
            f"{a} of {b}"
            for a, b in zip(signals(search, "came_back"), signals(search, "one_stored"), strict=True)
        ]
        for search in SEARCHES
    ]
    for search in SEARCHES:  # "the same for all four searches"
        assert [[c.replace(",", "") for c in line[1:]] for line in did] == [
            [str(total["updates_with_an_accepted_signal"][search]), str(total["caught"][search]),
             str(total["genuine_flagged"][search]), f"{total['other_actions'][search]} of {total['events']}"]
            for total in TOTAL.values()
        ]  # fmt: skip


def test_the_page_s_sentences_are_the_committed_counts() -> None:
    for total in TOTAL.values():
        for search in SEARCHES:
            assert total["lost_against_as_now"][search] == total["gained_against_as_now"][search] == 0
            assert total["evidence"][search] == total["evidence"][AS_NOW]
            patterns = total["every_word"][search][PATTERNS]
            assert patterns["came_back"] == patterns["one_stored"]
    assert COUNTED["reading"] == {
        "the_loss_shows": False,
        "the_extra_word_brings_them_back": True,
        "the_loss_costs_catches": False,
        "the_extra_word": "no effect on catches",
        "the_extra_word_flags_more_genuine_customers": [0, 0, 0, 0],
    }
    stored, back = signals(MEASURED, "one_stored"), signals(MEASURED, "came_back")
    share = [f"{100 * a / b:.0f}%" for a, b in zip(back, stored, strict=True)]
    again = [a / b for a, b in zip(signals(EXTRA, "came_back"), stored, strict=True)]
    now = signals(AS_NOW, "came_back")
    long = {
        search: Counter({
            name: sum(total["long_cases"][search][name] for total in TOTAL.values())
            for name in ("questions", "came_back", "accepted")
        })
        for search in (AS_NOW, MEASURED)
    }  # fmt: skip
    assert long[AS_NOW] == {"questions": 12, "came_back": 12, "accepted": 0}
    assert long[MEASURED] == {"questions": 12, "came_back": 0, "accepted": 0}
    for detector, kind in GROUPS:
        rows = COUNTED["kinds"][kind]["worlds"]
        asked = {row["seed"]: row[detector]["long_cases"][MEASURED]["questions"] for row in rows}
        assert {seed: n for seed, n in asked.items() if n} == {115: 3}
    patterns = sum(t["every_word"][MEASURED][PATTERNS]["one_stored"] for t in TOTAL.values())
    assert 0.98 <= min(again) <= max(again) < 0.995
    kept: Counter[str] = Counter()
    for total in TOTAL.values():
        kept.update(total["came_back_for"])
    ((question, times),) = kept.items()
    assert times == sum(back)
    for said in (
        f"our setting for {sum(back)} of {sum(stored):,}",
        f"It is {share[0]}, {share[1]}, {share[2]} and {share[3]}",
        f"Only in part: {share[0]}, {share[1]}, {share[2]} and {share[3]}, and the limit was 10%",
        f"only {100 * sum(back[:2]) / sum(stored[:2]):.0f}% of these questions still get such a signal back"
        f" for one detector and {100 * sum(back[2:]) / sum(stored[2:]):.0f}% for the second. As now it is"
        f" {100 * sum(now[:2]) / sum(stored[:2]):.0f}% for both",
        f"that happened for 12 of the {sum(stored):,} questions. The live score lost the signal there"
        " too, all 12 times",
        f"So the {sum(stored):,} questions with such a signal fall into two parts",
        f"{sum(stored) - 12:,} came from a shorter case",
        "three questions of world 115, in each of the four groups. As now, a signal with every word came"
        " back for all 12. With the live score it came back for none",
        f"often hold every word ({patterns:,} questions)",
        f'All {times} answers that kept such a signal belong to one question: "{question}"',
        f"So had {sum(signals(MEASURED, 'as_long_as_the_probe'))} of the {sum(stored):,} questions here",
        "Live Meko returned such a signal for 1 of 89 questions",
    ):
        assert said in TEXT, said
    assert round(100 * sum(now[2:]) / sum(stored[2:])) == round(100 * sum(now[:2]) / sum(stored[:2]))
    assert set(COUNTED["kinds"][second.NORMAL]["total"][ONE]["caught"]) == {
        AS_NOW,
        MEASURED,
        EXTRA,
        PUBLISHED,
    }


def test_what_the_page_says_of_the_probe_is_in_its_answers() -> None:
    similarity = {(a["topic"], a["ask"], name): raw for a in PROBE["answers"] for name, _, raw in a["answer"]}
    others = [raw for (topic, ask, name), raw in similarity.items()
              if ask == "question" and not name.startswith(topic)]  # fmt: skip
    assert (round(min(others), 2), round(max(others), 2)) == (0.33, 0.51)
    halved = {
        round(score, 2) for a in PROBE["answers"] if a["ask"] == "question"
        for name, score, _ in a["answer"] if name == f"{a['topic']}/full"
    }  # fmt: skip
    assert halved == {0.44}
    moved = [similarity[topic, "extra", name] - raw for (topic, ask, name), raw in similarity.items()
             if ask == "question"]  # fmt: skip
    assert round(max(map(abs, moved)), 2) == 0.06
    assert min(moved) < 0 < max(moved)
    for said in (
        "they had a similarity of 0.33 to 0.51, and the halved ones scored 0.44",
        "it moved the similarities by up to 0.06, some down and some up",
        "6 of 6 answers",
    ):
        assert said in TEXT, said


def test_the_other_pages_link_to_this_one() -> None:
    for name in ("search-probe.md", "meko-usage.md"):
        assert (DOCS / name).read_text("utf-8").count("(live-ranking.md)") == 1
