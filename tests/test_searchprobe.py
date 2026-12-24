"""``rta searchprobe`` (rta.detect.searchprobe, rta.detect.searchprobe_live, docs/search-probe.md): small
stand-ins for Meko that each lose the best memory for one reason, and the live run's path rehearsed on
FakeMeko. No live Meko call, no quota, no model."""

from __future__ import annotations

import asyncio
import json
import math
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.config import Settings
from rta.detect import live, preflight, replication, searchprobe_live, showcase
from rta.detect.features import PHRASES
from rta.detect.live import LiveRunFailed
from rta.detect.live_log import LiveRunRefused
from rta.detect.searchprobe import (
    CAUSES,
    EXTRA,
    FULL,
    IN_PART,
    KINDS,
    NEAR,
    OPEN,
    RULED_OUT,
    SHORT,
    SHOWN,
    TOPICS,
    WIDE,
    Row,
    Seen,
    read,
)
from rta.detect.showcase import ShowcaseOptions
from rta.freeze import load_record
from rta.memory import FakeMeko, MekoError, TransportFailed
from rta.memory.fake import _WORD, SEARCH_FLOOR, _cosine
from rta.memory.ledger import allocation_for
from tests.test_live_january import RECORD, fail_once, move_clock
from tests.test_live_january_doc import parsed

ROOT = Path(__file__).parents[1]
TEXT = (ROOT / "docs" / "search-probe.md").read_text("utf-8")
DECEMBER = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
COST = {"memory_search": 16, "context_search": 6, "memory_add": 12}
OPTIONS = ShowcaseOptions(confirmed=True)


def words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


@pytest.fixture
def frozen(monkeypatch):
    """The committed freeze record, a day in December, and the listing not metered, as on the server."""
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(replication, "load_record", lambda: record)
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")
    move_clock(monkeypatch.setattr, DECEMBER)
    return monkeypatch


# ----- stand-ins for Meko, one cause each -----------------------------------------------------------


class Backend(FakeMeko):
    """FakeMeko with a cosine beside each score, as live Meko's replies have one. A subclass changes one
    thing. ``similarity`` is the cosine, ``fused`` the score that ranks, ``keep`` what may be returned."""

    shows_similarity = True

    def similarity(self, query: str, memory: Any) -> float:
        return _cosine(Counter(_WORD.findall(query.lower())), memory.vector)

    def fused(self, query: str, memory: Any) -> float:
        return self.similarity(query, memory)

    def keep(self, args: Any, memory: Any) -> bool:
        return True

    def candidates(self, args: Any) -> list[Any]:
        return list(self.memories.get(args["datapack_id"], {}).values())

    def _ranked(self, args: Any, floor: float) -> list[dict[str, Any]]:
        query = args["query"]
        found = [
            m for m in self.candidates(args) if self.keep(args, m) and self.similarity(query, m) >= floor
        ]
        found.sort(key=lambda m: (-self.fused(query, m), -m.seq))
        rows = [self._row(m, self.fused(query, m)) for m in found[: args["limit"]]]
        if self.shows_similarity:
            for row, memory in zip(rows, found, strict=False):
                row["raw_similarity_score"] = self.similarity(query, memory)
        return rows


class EveryWordLowers(Backend):
    """Meko's published score (its scoring.ts) with a keyword search that matches only a memory with every
    word and gives it next to nothing (docs/search-probe.md, "The first suspect")."""

    def fused(self, query, memory):
        cosine = self.similarity(query, memory)
        return (cosine + 0.0025) / 2 if words(query) <= words(memory.text) else cosine


class EveryWordLowersUnseen(EveryWordLowers):
    shows_similarity = False


class EveryWordLowersALittle(EveryWordLowers):
    """The same with a word score that is not next to nothing: the loss shows, the score is not halved."""

    word = 0.77

    def fused(self, query, memory):
        cosine = self.similarity(query, memory)
        return (cosine + self.word) / 2 if words(query) <= words(memory.text) else cosine


class ALittleUnseen(EveryWordLowersALittle):
    """And no cosine in the replies: too little to tell from a cosine that differs."""

    shows_similarity = False


class HalfwayUnseen(ALittleUnseen):
    word = 0.3


class EveryoneDivided(EveryWordLowers):
    """Upstream mem0's divisor: one memory's keyword match halves the score of all."""

    def fused(self, query, memory):
        cosine = self.similarity(query, memory)
        hit = any(words(query) <= words(m.text) for pack in self.memories.values() for m in pack.values())
        return cosine / 2 if hit else cosine


class LowSimilarity(Backend):
    def similarity(self, query, memory):
        cosine = super().similarity(query, memory)
        full = any(memory.text == topic.memories[FULL] for topic in TOPICS)
        return cosine * 0.5 if full else cosine


class LowSimilarityUnseen(LowSimilarity):
    shows_similarity = False


class ScoreFloor(EveryWordLowers):
    """The lowered score, and a floor on it in memory_search only."""

    def _memory_search(self, args):
        return {"results": [row for row in self._ranked(args, SEARCH_FLOOR) if row["score"] >= 0.5]}


class NearCopyFilter(Backend):
    def keep(self, args, memory):
        return not words(args["query"]) - {EXTRA} <= words(memory.text)


class FilterInOneTool(NearCopyFilter):
    """The filter in memory_search only. context_search returns the memory with a high score: no floor."""

    def _context_search(self, args):
        self.off = True
        try:
            return super()._context_search(args)
        finally:
            self.off = False

    def keep(self, args, memory):
        return getattr(self, "off", False) or super().keep(args, memory)


class EarlyCap(Backend):
    """Only as many memories are ranked as the search asks for, the oldest first."""

    def candidates(self, args):
        return super().candidates(args)[: max(args["limit"], 5)]


class TextChanged(Backend):
    def _memory_add(self, args):
        return super()._memory_add({**args, "text": args["text"].partition(";")[0]})


class Merged(Backend):
    """A memory much like one that is there is not kept, although its id is answered."""

    def _memory_add(self, args):
        there = [m.text for m in self.candidates(args)]
        reply = super()._memory_add(args)
        if any(len(words(args["text"]) - words(text)) <= 1 for text in there):
            del self.memories[args["datapack_id"]][reply["results"][0]["id"]]
        return reply


class OwnLeftOut(Backend):
    def keep(self, args, memory):
        return memory.agent_id != args["agent_id"]


class FormOfQuestion(Backend):
    """Semicolons are read as "not all of these"."""

    def keep(self, args, memory):
        phrases = args["query"].split("; ")
        return len(phrases) < 2 or not all(phrase in memory.text for phrase in phrases)


class OldAnswer(Backend):
    """yugabyte/meko#588 as a cache: a question asked before gets the memories it got then."""

    def _memory_search(self, args):
        kept = self.__dict__.setdefault("kept", {})
        key = args["query"], args["limit"]
        return kept.setdefault(key, super()._memory_search(args))


class OldMemories(EveryWordLowers):
    """#588 as reported: both tools give a question much like an earlier one the memories found then, with
    new scores. Here together with the lowered score."""

    def candidates(self, args):
        there, asked = super().candidates(args), words(args["query"])
        for earlier, found in self.__dict__.setdefault("kept", []):
            if len(asked & earlier) >= 0.9 * len(asked | earlier):
                return found
        self.kept.append((asked, there))
        return there


def run(tmp_path: Path, fake: FakeMeko | None = None, options: ShowcaseOptions = OPTIONS) -> dict[str, Any]:
    """The live run's path with every refusal, on ``fake``."""
    there = live._Backend(Settings(), tmp_path / "dry")
    if fake is not None:
        fake.spends_quota = True
        there.fake = fake
    record = asyncio.run(showcase.guarded(
        searchprobe_live.KIND, searchprobe_live._body, tmp_path / "out", there, allocation_for(COST), options,
        refuse=True,
    ))  # fmt: skip
    return {**record, "fake": there.fake}


def states(record: dict[str, Any], *wanted: str) -> set[str]:
    return {name for name, verdict in record["causes"].items() if verdict["state"] in (wanted or (SHOWN,))}


@pytest.mark.parametrize(
    ("backend", "shown", "cannot_tell"),
    [
        (Backend, set(), set()),
        (EveryWordLowers, {"every_word_lowers"}, set()),
        (EveryWordLowersUnseen, {"every_word_lowers"}, set()),
        (EveryWordLowersALittle, {"every_word_lowers"}, set()),
        (HalfwayUnseen, {"every_word_lowers"}, set()),
        (ALittleUnseen, set(), {"every_word_lowers"}),
        (EveryoneDivided, set(), set()),
        (LowSimilarity, {"low_similarity"}, set()),
        (LowSimilarityUnseen, {"low_similarity"}, set()),
        (ScoreFloor, {"every_word_lowers", "score_floor"}, set()),
        (NearCopyFilter, {"near_copy_filter"}, {"every_word_lowers", "low_similarity"}),
        (FilterInOneTool, {"near_copy_filter"}, set()),
        (EarlyCap, {"early_cap"}, set()),
        (TextChanged, {"text_changed"}, {"score_floor", "near_copy_filter"}),
        (Merged, {"text_changed"}, None),
        (OwnLeftOut, {"own_left_out"}, set()),
        (FormOfQuestion, {"form_of_question"}, {"every_word_lowers", "low_similarity"}),
        (OldAnswer, {"old_answer"}, set()),
        (OldMemories, {"every_word_lowers", "old_answer"}, set()),
    ],
)
def test_the_answers_name_the_cause_of_each_stand_in_and_no_other(
    frozen, tmp_path, backend, shown, cannot_tell
):
    record = run(tmp_path, backend())
    assert states(record, SHOWN, IN_PART) == shown
    if cannot_tell is not None:
        assert states(record, OPEN) == cannot_tell
        assert len(states(record, RULED_OUT)) == len(CAUSES) - len(shown) - len(cannot_tell)
    assert record["incomplete"] == []
    if issubclass(backend, EveryWordLowers | LowSimilarity | NearCopyFilter | FormOfQuestion) and (
        backend is not EveryoneDivided
    ):
        assert record["loss"] == {"topics": 3, "of": 3}
    if backend in (Backend, EveryoneDivided, OwnLeftOut):
        assert record["loss"] == {"topics": 0, "of": 3}


def test_the_texts_are_what_the_rule_needs():
    for topic in TOPICS:
        memories, asked = topic.memories, words(topic.question)
        assert tuple(memories) == KINDS
        assert asked <= words(memories[FULL])
        assert words(topic.plain) == asked
        assert ";" not in topic.plain
        for kind, (word, other) in zip(NEAR, topic.replaced, strict=True):
            assert asked - words(memories[kind]) == {word}
            assert words(memories[kind]) - words(memories[FULL]) == {other}
            assert memories[kind].count(";") == memories[FULL].count(";")
        assert words(topic.extra) - asked == {EXTRA}
    texts = [text for topic in TOPICS for text in topic.memories.values()]
    assert len({*texts}) == 12 < WIDE
    assert not any(EXTRA in text for text in texts)
    assert [topic.asked_before for topic in TOPICS] == [False, False, True]
    # Nothing of the detector's own signals is asked or stored.
    assert not any(phrase in text for phrase in PHRASES.values() for text in texts)


# ----- what the run stores, asks and keeps ----------------------------------------------------------


def test_the_run_asks_what_the_page_says_and_makes_no_datapack(frozen, tmp_path):
    record = run(tmp_path)
    fake, packs = record["fake"], live._Backend(Settings(), tmp_path / "dry").setup_datapacks()
    tools = Counter(tool for tool, _ in fake.calls)
    assert {name: n for name, n in record["used"].items() if n} == COST
    assert tools["memory_search"] + tools["context_search"] == 22
    assert tools["memory_get_all"] == 1
    assert tools["datapack_create"] == 0
    assert set(fake.memories) == {str(packs.signals)}
    searches = [args for tool, args in fake.calls if tool in ("memory_search", "context_search")]
    assert {args["datapack_id"] for args in searches} == {str(packs.signals)}  # both tools, one datapack
    assert Counter(args["limit"] for args in searches) == {WIDE: 19, SHORT: 3}
    first = next(i for i, (tool, _) in enumerate(fake.calls) if tool == "memory_search")
    assert fake.calls[first][1]["query"] == TOPICS[2].question
    assert first < next(i for i, (tool, _) in enumerate(fake.calls) if tool == "memory_add")
    # The settle time lies between the last write and the first read after it.
    assert record["waits"]["waits"] == 1
    assert record["waits"]["waited_seconds"] == pytest.approx(14, abs=1)
    lines = [json.loads(line) for line in (tmp_path / "dry" / "ledger.jsonl").read_text("utf-8").splitlines()]
    assert {line["pool"] for line in lines} == {"searchprobe"}
    (logged,) = live._Backend(Settings(), tmp_path / "dry").log().runs()
    assert (logged.world, logged.status, logged.datapacks) == ("searchprobe/live", "completed", [])


def test_other_memories_of_the_datapack_change_nothing_and_are_not_kept(frozen, tmp_path):
    fake = EveryWordLowers()

    async def fill() -> None:
        packs = live._Backend(Settings(), tmp_path / "dry").setup_datapacks()
        made = await fake.call(
            "conversation_create",
            {"datapack_id": str(packs.signals), "agent_id": "someone", "session_id": "s"},
        )
        for n in range(8):
            text = f"SECRET-{n}: a brown note on the wall by the gate"
            await fake.call("memory_add", {
                "datapack_id": str(packs.signals), "conversation_id": made["id"], "text": text,
            })  # fmt: skip

    asyncio.run(fill())
    foreign = {m.id for m in fake.memories[next(iter(fake.memories))].values()}
    record = run(tmp_path, fake)
    assert states(record) == {"every_word_lowers"}
    # Once more in the same datapack, beside the twelve memories of the first run.
    again = run(tmp_path, fake, ShowcaseOptions(confirmed=True, again="a second look"))
    assert states(again) == {"every_word_lowers"}
    written = "".join(path.read_text("utf-8") for path in (tmp_path / "out").rglob("*.json*"))
    assert "other-1" in written
    assert "SECRET" not in written
    assert not any(memory_id in written for memory_id in foreign)
    kept = [
        json.loads(line)
        for line in Path(record["directory"], "answers.jsonl").read_text("utf-8").splitlines()
    ]
    assert len(kept) == 22
    assert kept[1]["answer"][0][0] == "lighthouse/near-3"


@pytest.mark.parametrize("backend", [Backend, EveryWordLowers])
def test_the_copies_of_earlier_runs_count_as_the_memories_themselves(frozen, tmp_path, backend):
    """Four runs in one datapack: the first three then hold only copies of the full memory, or none."""
    fake = backend()
    fake._ranked = lambda args, floor: older_first(backend._ranked, fake, args, floor)
    for n in range(4):
        record = run(tmp_path, fake, ShowcaseOptions(confirmed=True, again=f"run {n}" if n else None))
    lost = 0 if backend is Backend else 3
    assert record["loss"] == {"topics": lost, "of": 3}
    assert states(record, SHOWN, IN_PART) == ({"every_word_lowers"} if lost else set())


def test_a_full_answer_does_not_pass_for_a_filter_or_a_floor():
    """A lowered memory can fall out of 30 results in a datapack with many others: that is not a filter."""
    topic, ids = TOPICS[0], dict.fromkeys(KINDS, True)
    near = tuple(Row(f"lighthouse/{kind}", "lighthouse", kind, 0.85, 0.85) for kind in NEAR)
    full = Row("lighthouse/full", "lighthouse", FULL, 0.44, 0.88)
    more = tuple(Row(f"other-{n}", "", "", 0.5, 0.5) for n in range(WIDE))
    cut, room = (near + more)[:WIDE], near + more[:5]

    def told(question: Any, context: Any) -> dict[str, str]:
        answers = {"question": question, "plain": question, "writer": question, "context": context}
        verdicts = read([Seen(topic, answers, ids, ids)])["causes"]
        return {name: verdicts[name]["state"] for name in ("score_floor", "near_copy_filter")}

    assert told(cut, cut) == {"score_floor": OPEN, "near_copy_filter": OPEN}
    assert told(cut, (*near, full)) == {"score_floor": OPEN, "near_copy_filter": OPEN}
    assert told(room, cut) == {"score_floor": OPEN, "near_copy_filter": OPEN}
    assert told(room, (*near, full)) == {"score_floor": SHOWN, "near_copy_filter": RULED_OUT}
    assert told(room, room) == {"score_floor": RULED_OUT, "near_copy_filter": SHOWN}
    # As good as the last one returned, or a little below it: too close to tell.
    for score in (0.5, 0.4994):
        tied = Row("lighthouse/full", "lighthouse", FULL, score, 0.88)
        assert told(room, (*near, tied)) == {"score_floor": OPEN, "near_copy_filter": OPEN}


def test_an_answer_with_a_new_memory_is_not_an_old_one():
    """Only the orchard's full memory is missing, for whatever reason: the three near ones are new."""
    ids = dict.fromkeys(KINDS, True)

    def told(orchard: tuple[str, ...], rest: tuple[str, ...] = KINDS, listed: Any = ids) -> str:
        seen = []
        for topic in TOPICS:
            kinds = orchard if topic.asked_before else rest
            answer = tuple(Row(f"{topic.name}/{kind}", topic.name, kind, 0.8) for kind in kinds)
            seen.append(Seen(topic, {"before": (), "question": answer}, listed, listed))
        return read(seen)["causes"]["old_answer"]["state"]

    assert told(NEAR) == RULED_OUT
    assert told(("near-1",)) == RULED_OUT
    assert told(()) == SHOWN
    assert told((), NEAR) == SHOWN
    assert told((), ()) == RULED_OUT
    assert told((), KINDS, dict.fromkeys(KINDS, False)) == OPEN


def test_the_cap_needs_a_clearly_better_memory_or_a_short_answer():
    topic, ids = TOPICS[0], dict.fromkeys(KINDS, True)
    rows = {
        kind: Row(f"lighthouse/{kind}", "lighthouse", kind, score)
        for kind, score in zip(KINDS, (0.89, 0.861, 0.861, 0.86), strict=True)
    }

    def told(*kinds: str) -> str:
        answers = {"question": tuple(rows.values()), "short": tuple(rows[kind] for kind in kinds)}
        return read([Seen(topic, answers, ids, ids)])["causes"]["early_cap"]["state"]

    assert told("full", "near-1", "near-2") == RULED_OUT
    assert told("full", "near-1", "near-3") == RULED_OUT  # near-2 is only 0.001 better
    assert told("near-1", "near-2", "near-3") == SHOWN
    assert told("full", "near-1") == SHOWN
    assert told() == SHOWN


def older_first(ranked: Any, fake: Any, args: Any, floor: float) -> Any:
    """Ties go to the memory stored first."""
    rows = ranked(fake, {**args, "limit": 10_000}, floor)
    seq = {m.id: m.seq for pack in fake.memories.values() for m in pack.values()}
    return sorted(rows, key=lambda row: (-round(row["score"], 9), seq[row["id"]]))[: args["limit"]]


def test_without_an_answer_of_three_the_loss_is_not_known(frozen, capsys):
    from rta.commands.searchprobe import _print

    record = {
        "loss": {"topics": 0, "of": 0}, "incomplete": [], "topics": [], "directory": "d",
        "causes": {cause.name: {"state": OPEN, "topics": 0, "of": 0} for cause in CAUSES},
    }  # fmt: skip
    frozen.setattr("rta.commands.searchprobe.print_calls", lambda record, live: None)
    _print(record, live=True)
    printed = capsys.readouterr().out
    assert "whether the loss showed is not known" in printed
    assert "did not show" not in printed


def test_a_question_without_an_answer_is_named_and_the_others_still_tell(frozen, tmp_path):
    fail_once(frozen, "memory_search", MekoError("memory_search", "broken", "INTERNAL"), at=2)
    record = run(tmp_path, EveryWordLowers())
    assert record["incomplete"] == ["no answer: lighthouse, question"]
    assert record["causes"]["every_word_lowers"] == {"state": SHOWN, "topics": 3, "of": 3}  # context_search
    assert record["causes"]["score_floor"] == {"state": RULED_OUT, "topics": 0, "of": 2}


def test_a_datapack_that_is_not_listed_leaves_its_causes_open(frozen, tmp_path):
    fail_once(frozen, "memory_get_all", MekoError("memory_get_all", "broken", "INTERNAL"))
    record = run(tmp_path)
    assert record["incomplete"] == ["the datapack's memories were not listed"]
    assert states(record, OPEN) == {"text_changed", "score_floor", "near_copy_filter", "old_answer"}


def test_a_write_in_doubt_fails_the_run_and_leaves_the_development_datapacks_usable(frozen, tmp_path):
    fail_once(frozen, "memory_add", TransportFailed("memory_add", "connection lost"), at=3)
    with pytest.raises(LiveRunFailed, match="memory write in doubt"):
        run(tmp_path)
    there = live._Backend(Settings(), tmp_path / "dry")
    (logged,) = there.log().runs()
    assert (logged.status, logged.repeatable) == ("failed", False)
    # January needs these two datapacks to make its own.
    assert there.log().retired() == set()
    preflight.refuse_retired(there.log(), there.setup_datapacks())


def test_it_has_the_showcase_s_refusals_but_needs_no_datapack_count(frozen, tmp_path):
    run(tmp_path)
    for why, options in (
        ("the searchprobe ran before", OPTIONS),
        ("balance in memory_search", ShowcaseOptions(True, None, {"memory_search": 2490}, "x")),
    ):
        with pytest.raises(LiveRunRefused, match=why):
            run(tmp_path, options=options)
    there = live._Backend(Settings(), tmp_path / "dry")
    with there.log().running(), pytest.raises(LiveRunRefused, match="another live run is going"):
        run(tmp_path, options=ShowcaseOptions(confirmed=True, again="x"))
    move_clock(frozen.setattr, datetime(2027, 1, 4, 9, 0, tzinfo=UTC))
    with pytest.raises(LiveRunRefused, match="kept for the live replication, and its worlds 3, 4, 5"):
        run(tmp_path / "later")


# ----- the command and the page ---------------------------------------------------------------------


def test_the_dry_run_prints_the_table_and_spends_nothing(frozen, tmp_path, capsys):
    frozen.setenv("RTA_MEKO_MODE", "live")  # even so nothing leaves the machine without --live-confirm
    frozen.setattr(live, "open_gateway", lambda *a, **k: pytest.fail("a live gateway was opened"))
    assert main(["searchprobe", "--out", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert "completed on FakeMeko (a dry run)" in printed
    assert "missing from the first 3: 0 of 3 questions" in printed
    assert "says nothing about Meko" in printed
    for cause in CAUSES:
        assert re.search(rf"^{re.escape(cause.says)} +ruled out +0 of [13]$", printed, re.MULTILINE)
    (directory,) = (tmp_path / "out").iterdir()
    saved = json.loads((directory / "live.json").read_text("utf-8"))
    assert (saved["status"], saved["backend"]) == ("completed", "fake-dry-run")
    assert set(saved["causes"]) == {cause.name for cause in CAUSES}
    assert not Settings().ledger_file.parent.exists()
    # The page's costs are this run's.
    rows = re.findall(r"^\| `(\w+)` \| (\d+) \| (\d+) \|", TEXT, re.MULTILINE)
    assert {name: (int(calls), int(cap)) for name, calls, cap in rows} == {
        bucket: (n, saved["allocation"][bucket]) for bucket, n in saved["used"].items() if n
    }
    assert re.search(r"a live run would take about 1 minutes?$", printed, re.MULTILINE)


def test_the_check_and_the_confirmation(frozen, tmp_path, capsys):
    assert main(["searchprobe", "--check"]) == 1
    printed = capsys.readouterr().out
    assert "NO    settings: needs RTA_MEKO_MODE=live\n" in printed
    assert "ok    datapacks: it makes no new datapack" in printed
    assert main(["searchprobe", "--check", "--live-confirm"]) == 2
    assert main(["searchprobe", "--live-confirm"]) == 2
    assert "refused (nothing was spent): --live-confirm needs RTA_MEKO_MODE=live" in capsys.readouterr().out
    frozen.setenv("RTA_MEKO_MODE", "live")
    assert main(["searchprobe", "--live-confirm"]) == 2
    assert "live Meko is never called from the tests" in capsys.readouterr().out


def test_the_live_command_from_its_options_to_its_report(frozen, tmp_path, capsys):
    """``--live-confirm`` with a stand-in where live Meko would be, and the refusal of the tests lifted."""
    made, stand_in = live._Backend, EveryWordLowers(spends_quota=True)
    frozen.setattr(
        live, "_Backend",
        lambda settings, dry: made(settings, dry or tmp_path / "dry", fake=None if dry else stand_in),
    )  # fmt: skip
    for module in (showcase, searchprobe_live):
        frozen.setattr(module, "check_live", lambda name, settings, options: None)
    command = ["searchprobe", "--live-confirm", "--out", str(tmp_path / "out")]
    assert main(command) == 0
    printed = capsys.readouterr().out
    assert ": completed on live Meko" in printed
    assert "missing from the first 3: 3 of 3 questions" in printed
    assert re.search(r"^holding every word lowers the score +shown +3 of 3$", printed, re.MULTILINE)
    assert re.search(r"^lighthouse +0\.\d{3} \(0\.\d{3}\)", printed, re.MULTILINE)
    assert "FakeMeko" not in printed
    assert main(command) == 2
    assert "search probe refused (nothing was spent): the searchprobe ran before" in capsys.readouterr().out
    fail_once(frozen, "memory_add", TransportFailed("memory_add", "connection lost"))
    assert main([*command, "--again", "once more"]) == 3
    assert "search probe failed: " in capsys.readouterr().out


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT)
    assert {args.command for args in given} == {"searchprobe"}
    assert [(args.check, args.live_confirm) for args in given][:3] == [
        (False, False), (True, False), (False, True),
    ]  # fmt: skip
    assert "\nRTA_MEKO_MODE=live uv run rta searchprobe --check" in TEXT


def test_the_page_s_numbers_are_the_committed_ones():
    """The live counts, and what the recorded replies of live Meko say about its score."""
    text = " ".join(TEXT.split())
    counted = json.loads((ROOT / "docs" / "results" / "live-evidence.json").read_text("utf-8"))
    whole, other = (counted["pattern_scores"]["live"][k] for k in ("every_word", "not_every_word"))
    assert f"scored above {whole['highest']} ({whole['pairs']} pairs)" in text
    assert f"without every word reached {other['highest']}" in text
    every = [world["every_word"] for world in counted["questions"]["live"]]
    returned, asked = (sum(w[k] for w in every) for k in ("returned", "questions"))
    assert f"{returned} of {asked} such questions" in text
    first = sum(w["first"] for w in every)
    assert sum(w["first_returned"] for w in every) == 0
    assert f"on {first} of {first} questions asked for the first time" in text
    assert f"all {counted['fresh']['every_search']['signals']} cases" in text
    assert counted["fresh"]["every_search"]["returned"] == counted["fresh"]["every_search"]["signals"]
    memories = {m["memory"]: m for m in counted["trace"]["updates"][1]["memories"]}
    assert [round(memories[m]["score"], 2) for m in ("M4", "M5", "M6")] == [0.65, 0.42, 0.42]
    assert [memories[m]["holds_every_word"] for m in ("M4", "M5", "M6")] == [False, True, True]

    answers = list(recorded_answers())
    rows = [row for answer in answers for row in answer]
    same = [row for row in rows if abs(row[0] - row[1]) < 0.0011]  # one spike kept three decimals
    boosted = [row for row in rows if row not in same]
    mixed = sum(any(r in same for r in answer) and any(r in boosted for r in answer) for answer in answers)
    assert f"for {len(rows)} returned memories in {len(answers)} answers" in text
    assert f"For {len(same)} the score is the similarity. For the other {len(boosted)} it is higher" in text
    assert f"In {mixed} answers both kinds" in text
    assert all(score > raw and 0 < 1.5 * score - raw <= 0.502 for score, raw in boosted)


def recorded_answers() -> Any:
    """(score, similarity) of each memory of each answer in the recorded replies that gives both."""

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            for inner in value.values():
                yield from walk(inner)
        elif isinstance(value, list):
            pairs = [
                (row["score"], raw) for row in value if isinstance(row, dict) and row.get("score") is not None
                and (raw := row.get("raw_similarity_score", row.get("raw"))) is not None
            ]  # fmt: skip
            if pairs:
                yield pairs
            for inner in value:
                yield from walk(inner)

    for path in sorted((ROOT / "spikes" / "meko" / "out").glob("*.json")):
        yield from walk(json.loads(path.read_text("utf-8")))


# ----- the similarity on a hit ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sent", "kept"),
    [
        (0.84, 0.84),
        (1, 1.0),
        (None, None),
        ("high", None),
        (True, None),
        (float("nan"), None),
        (10**400, None),
    ],
)
def test_a_reply_s_similarity_is_kept_if_it_is_a_number_and_refuses_nothing(sent, kept):
    from rta.memory.gateway import _hit
    from rta.memory.transport import check_reply

    row = {"id": "m1", "memory": "a text", "score": 0.42, "raw_similarity_score": sent}
    for tool, results in (("memory_search", [row]), ("context_search", {"memory": [row]})):
        reply = check_reply(tool, {"results": results})["results"]
        (read,) = reply if tool == "memory_search" else reply["memory"]
        hit = _hit(read, "memory")
        assert (hit.score, hit.raw) == (0.42, kept)
        assert ("raw_similarity_score" in read) is (kept is not None)


def test_the_published_live_run_read_again_with_the_rule():
    """docs/results/search-probe.json: the rule gives its verdicts again, and the page's numbers are its."""
    live_run = json.loads((ROOT / "docs" / "results" / "search-probe.json").read_text("utf-8"))
    text = " ".join(TEXT.split())
    answers: dict[str, dict[str, tuple[Row, ...]]] = {topic.name: {} for topic in TOPICS}
    for line in live_run["answers"]:
        rows = (Row(label, *label.split("/"), score, raw) for label, score, raw in line["answer"])
        answers[line["topic"]][line["ask"]] = tuple(rows)
    stored = live_run["stored_as_sent"]
    found = read([Seen(t, answers[t.name], stored[t.name], stored[t.name]) for t in TOPICS])
    assert (found["loss"], found["causes"]) == (live_run["loss"], live_run["causes"])
    shown = {name for name, cause in found["causes"].items() if cause["state"] == SHOWN}
    assert shown == {"every_word_lowers"}
    assert sum(cause["state"] == RULED_OUT for cause in found["causes"].values()) == 8
    assert found["loss"] == {"topics": 3, "of": 3}
    loss, lowers = found["loss"], found["causes"]["every_word_lowers"]
    assert f"every word of the question, for {loss['topics']} of {loss['of']} questions" in text
    assert f"**Shown, {lowers['topics']} of {lowers['of']}:** holding every word lowered the score." in text
    assert "**Ruled out** for these texts: all eight other causes below." in text
    assert "3 of `memory_search` and 3 of `context_search`" in text

    lowered, first = [], 0
    for topic in TOPICS:
        cells = []
        for ask in ("question", "extra"):
            rows = {row.kind: row for row in answers[topic.name][ask] if row.topic == topic.name}
            full = rows.pop("full")
            best = max(rows.values(), key=lambda row: row.score)
            assert ask == "extra" or full.raw > max(row.raw for row in rows.values())
            cells += [f"**{full.score:.3f}** ({full.raw:.3f})", f"{best.score:.3f} ({best.raw:.3f})"]
        assert f"| {topic.name} | {' | '.join(cells)} |" in text
        for ask, rows in answers[topic.name].items():
            if ask in ("extra", "context_extra"):
                first += rows[0].kind == "full" and rows[0].topic == topic.name
            for row in rows:
                if (row.topic, row.kind) == (topic.name, "full") and ask not in ("extra", "context_extra"):
                    lowered.append(2 * row.score - row.raw)
                    near = [r.score for r in rows if r.topic == topic.name and r.kind != "full"]
                    assert row.score < min(near)
                else:
                    assert row.score == row.raw
    assert f"came first in {first} of 6 answers" in text
    assert first == 6
    # mem0's sigmoid for a question of 10 to 15 words, of PostgreSQL's 0.1 for a full match
    word_score = 1 / (1 + math.exp(-0.5 * (0.1 - 10)))
    assert lowered == pytest.approx([word_score] * len(lowered), abs=1e-12)
    assert f"In all {len(lowered)} answers that held a lowered score" in text
    assert f"(similarity + {word_score:.7f}) / 2" in text
