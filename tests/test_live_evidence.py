"""The live tuning runs next to FakeMeko (rta.eval.live_evidence, docs/live-evidence.md): the page and its
numbers, and the counts by hand and on FakeMeko runs of development world 100. The live runs themselves are
not in Git, so no test reads them; no live Meko call, no model."""

from __future__ import annotations

import asyncio
import copy
import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import rta.freeze
from rta.cli import main
from rta.detect.memory import SharedMemory
from rta.detect.run import replay_world
from rta.eval import live_evidence
from rta.eval.agreement import AgreementError, check_pair, read_run
from rta.eval.live_evidence import (
    Asked,
    LiveEvidenceError,
    Pair,
    Retraced,
    Shown,
    Signal,
    actions,
    agreement,
    fresh,
    pattern_scores,
    points,
    private,
    questions,
    read_pair,
    report,
    retrace,
    seconds_to_next_search,
)
from rta.eval.live_evidence_page import conclusions, render, summary
from rta.memory.gateway import MemoryGateway
from rta.world import generate
from tests.test_agreement import (  # noqa: F401  (built and runs are fixtures)
    ARM,
    SEED,
    TAU_FAKE,
    TAU_LIVE,
    _as_model,
    built,
    edit_trace,
    read_jsonl,
    runs,
)
from tests.test_live_january import RECORD
from tests.test_readme_links import HEADING, LINK, _slug

DOCS = Path(__file__).parents[1] / "docs"
PINNED = {"recalled": 0, "identifier": 21, "either": 8}  # world 100, rules agents, at 89
COUNTED = json.loads((DOCS / "results" / "live-evidence.json").read_text("utf-8"))
PAGE = (DOCS / "live-evidence.md").read_text("utf-8")


# ----- the page ------------------------------------------------------------------------------------


def test_the_page_is_written_from_the_committed_counts():
    assert render(COUNTED) == PAGE


def test_the_tuning_page_repeats_its_sentences():
    text = " ".join((DOCS / "tuning-results.md").read_text("utf-8").split())
    for sentence in summary(COUNTED):
        assert sentence in text


def test_the_page_s_links_lead_somewhere():
    links = [target for _, target in LINK.findall(PAGE) if not target.startswith("https://")]
    assert len(links) >= 8
    for target in links:
        path, _, fragment = target.partition("#")
        file = DOCS / path if path else DOCS / "live-evidence.md"
        assert file.is_file(), target
        if fragment:
            assert fragment in {_slug(h) for h in HEADING.findall(file.read_text("utf-8"))}, target


def test_nothing_private_is_published():
    counts = (DOCS / "results" / "live-evidence.json").read_text("utf-8")
    assert private(counts) == private(PAGE) == []
    # And the check does see each of them.
    for text in (
        "2f1c2a52-4a8e-4f4e-9a55-2f0a8c3e1b77", "C0061", "someone@example.org", "/home/someone/x",
        '"memory_id"', "rta-decider",
    ):  # fmt: skip
        assert private(text)


def test_the_counts_add_up():
    for row in COUNTED["agreement"]:
        assert sum(row["pairs"].values()) == row["events"]
        assert sum(n for k, n in row["pairs"].items() if len(set(k.split("/"))) == 1) == row["same"]
        assert len(row["differences"]) == row["updates"] - row["updates_same"]
        assert sum(row["corroborated"].values()) == row["updates"]
    for rows in COUNTED["questions"].values():
        assert [q["searches"] for q in rows] == [a["updates"] for a in COUNTED["agreement"]]
        assert all(q["different"] + q["repeated"] == q["searches"] for q in rows)


@pytest.mark.parametrize(
    ("conclusion", "change"),
    [
        ("because of Meko", lambda r: _set(r["agreement"][0], "fake_same_with_live_recall", 2158)),
        ("the same input", lambda r: _set(r["agreement"][1], "updates_same_input", 271)),
        ("around a cutoff", lambda r: _set(r["agreement"][0]["differences"][0], "live", [51, "allow"])),
        ("brought the new pattern", lambda r: _set(r["questions"]["live"][0]["new_pattern"], "returned", 24)),
        ("new signal that belonged", lambda r: _set(r["fresh"]["new_signal"], "returned", 52)),
        ("within minutes", lambda r: _set(r["fresh"]["minutes"]["new_pattern"], "within_5", 20)),
        ("with every word", lambda r: _set(r["questions"]["live"][0]["every_word"], "returned", 2)),
        ("score lower", lambda r: _set(r["pattern_scores"]["live"], "lengths_where_every_word_is_lower", 9)),
        ("a wrong block", lambda r: _set(r["points"][0]["recalled"][0], "attack", True)),
        ("where one was enough", lambda r: _set(r["points"][0], "either", r["points"][0]["recalled"])),
        ("score lower", lambda r: _set(r["pattern_scores"]["fake"], "lengths_where_every_word_is_higher", 9)),
        ("on attacks only", lambda r: _set(r["points"][1]["identifier"][0], "attack", False)),
        ("score lowest", lambda r: _set(r["trace"]["updates"][1]["memories"][-1], "score", 0.7)),
        ("before the attack completed", lambda r: _set(r["trace"]["updates"][1], "action", "step_up")),
    ],
)
def test_a_conclusion_is_not_printed_over_numbers_that_do_not_carry_it(
    conclusion: str, change: Callable[[dict[str, Any]], None]
):
    assert all(conclusions(COUNTED).values())
    changed = copy.deepcopy(COUNTED)
    change(changed)
    with pytest.raises(LiveEvidenceError, match=conclusion):
        render(changed)


def _set(where: dict[str, Any], key: str, value: Any) -> None:
    assert where[key] != value
    where[key] = value


# ----- the questions are the ones that the run asked ------------------------------------------------


@pytest.fixture(scope="module")
def asked_for_real() -> dict[str, Any]:
    """World 100 with the rules agents on FakeMeko, and every search and memory that its gateways were
    given."""
    seen: dict[str, Any] = {"searches": [], "patterns": [], "signals": {}}
    with pytest.MonkeyPatch.context() as patch:
        recall, signal, pattern = (
            getattr(MemoryGateway, n) for n in ("recall_behavior", "write_signal", "write_pattern")
        )

        async def recall_behavior(self, query, limit=5):
            seen["searches"].append((query, limit))
            return await recall(self, query, limit)

        async def write_signal(self, key, text, metadata):
            memory_id = await signal(self, key, text, metadata)
            seen["signals"][memory_id] = text
            return memory_id

        async def write_pattern(self, key, text, metadata):
            seen["patterns"].append((metadata["pattern_id"], text))
            return await pattern(self, key, text, metadata)

        patch.setattr(MemoryGateway, "recall_behavior", recall_behavior)
        patch.setattr(MemoryGateway, "write_signal", write_signal)
        patch.setattr(MemoryGateway, "write_pattern", write_pattern)
        _, result = asyncio.run(replay_world(SEED, memory="patterns", agents="rules"))
        seen["traces"] = result.traces
    return seen


def test_the_rebuilt_texts_are_the_ones_the_run_sent(asked_for_real):
    found = asyncio.run(retrace(generate(SEED), asked_for_real["traces"]))
    assert [(a.question, a.limit) for a in found.asked if a.question] == asked_for_real["searches"]
    assert {s.memory_id: s.text for s in found.signals} == asked_for_real["signals"]
    assert found.patterns == asked_for_real["patterns"]
    assert len(found.patterns) == 3
    assert len({a.limit for a in found.asked if a.question}) == 2  # both limits were asked for


def _first(traces: list[dict[str, Any]], pack: str) -> dict[str, Any]:
    return next(m for t in traces for m in t["memories_used"] if m["pack"] == pack)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda t: _set(_first(t, "patterns"), "verified", True), "other verdicts"),
        (lambda t: _set(_first(t, "signals"), "memory_id", "of another run"), "never wrote"),
        (lambda t: next(x for x in t if x["memories_written"])["memories_written"].clear(), "lacks a memory"),
        (lambda t: t[0]["memories_written"].append("one more"), "does not write"),
        (lambda t: _set(next(x for x in t if x["corroboration"]), "corroboration", None), "corroboration"),
        (lambda t: _set(t[-1], "event_id", "ev-99999"), "not on an event"),
    ],
)
def test_a_trace_that_the_code_does_not_give_is_refused(asked_for_real, change, message):
    traces = copy.deepcopy(asked_for_real["traces"])
    change(traces)
    with pytest.raises(LiveEvidenceError, match=message):
        asyncio.run(retrace(generate(SEED), traces))


# ----- the counts, by hand --------------------------------------------------------------------------


def update(question: str, signals: int, patterns: int, *back: tuple[str, float], case: str = "case-now",
           limit: int = 2) -> Asked:  # fmt: skip
    """A case update that asked ``question`` when so many signals and patterns were stored, and what came
    back: "s1" is a signal, "pattern-1" a pattern."""
    rows = [
        {"memory_id": m, "pack": "patterns", "pattern_id": m, "score": s, "verified": False}
        if m.startswith("pattern")
        else {"memory_id": m, "pack": "signals", "score": s, "verified": False}
        for m, s in back
    ]
    trace = {"event_id": f"ev-{question}-{signals}-{patterns}", "case_id": case, "memories_used": rows}
    return Asked(trace, question, limit, signals, patterns, ())


def run_of(*asked: Asked) -> Retraced:
    signals = [
        Signal("s1", "case-1", "login channel: red"),
        Signal("s2", "case-2", "login channel: red; green"),
        Signal("s3", "case-now", "login channel: red; green"),
        Signal("s4", "case-4", "login channel: red; green; blue"),
    ]
    patterns = [("pattern-1", "a pattern: red"), ("pattern-2", "a pattern: red; green")]
    return Retraced(list(asked), signals, patterns)


def pair_of(run: Retraced, asked_at: tuple[Any, ...] | None = None) -> Pair:
    return Pair(0, None, None, None, run, run, asked_at)  # type: ignore[arg-type]


def test_a_repeated_question_is_counted_with_what_was_new():
    found = questions(
        run_of(
            update("red; green", 1, 1, ("s1", 0.9), ("pattern-1", 0.5)),
            # The new pattern does not come back, and neither does the new signal: an old answer.
            update("red; green", 2, 2, ("s1", 0.9), ("pattern-1", 0.5)),
            # Now both do. Only the case's own signal is new, which a trace leaves out.
            update("red; green", 3, 2, ("s2", 0.9), ("pattern-2", 0.5)),
            update("blue", 3, 2, ("s1", 0.9)),
            update("red; green", 4, 2, ("s4", 0.9)),
        )
    )
    assert (found["searches"], found["different"], found["repeated"]) == (5, 2, 3)
    assert found["new_pattern"] == {"repeated": 1, "returned": 0}
    assert found["new_signal"] == {"repeated": 2, "returned": 1}


def test_a_signal_with_every_word_is_counted_when_it_is_left_out():
    found = questions(
        run_of(
            update("red; green", 1, 0, ("s1", 0.9)),  # none stored that holds both words
            update("red; green", 3, 0, ("s1", 0.9)),  # s2 does; s3 is the case's own
            update("green", 4, 0, ("s4", 0.4), ("s1", 0.9)),  # first time: s2 is left out, the newer s4 not
            update("green", 4, 0, ("s1", 0.9)),
        )
    )
    assert found["every_word"] == {
        "questions": 3, "returned": 1, "first": 1, "first_returned": 1, "full_answers": 1,
        "newer_in_answer": 1,
    }  # fmt: skip
    assert found["pairs"] == {"pairs": 5, "returned": 1}
    assert found["every_word_scores"] == [0.4]


def test_nearly_every_word_is_not_every_word():
    question = "a b c d e f g h i j"
    signals = [Signal("s1", "case-1", question), Signal("s2", "case-2", question[:-2]),
               Signal("s3", "case-3", question[:-4])]  # fmt: skip
    found = questions(Retraced([update(question, 3, 0, ("s2", 0.9))], signals, []))
    assert found["pairs"] == {"pairs": 1, "returned": 0}
    assert found["nearly_pairs"] == {"pairs": 1, "returned": 1}


def _minutes(*at: int) -> tuple[Any, ...]:
    from datetime import UTC, datetime, timedelta

    return tuple(datetime(2026, 12, 16, tzinfo=UTC) + timedelta(minutes=m) for m in at)


def test_a_signal_belongs_in_the_answer_by_meko_s_own_score():
    # The first search shows what the text "y" scores for this question: 0.8. The question is asked again
    # four minutes later, when a second signal with that text is stored. It belongs in the answer.
    texts = [Signal("a", "case-1", "x"), Signal("b", "case-2", "y"), Signal("c", "case-3", "y")]
    first = update("q", 2, 0, ("b", 0.8), ("a", 0.5))
    good = update("q", 3, 1, ("c", 0.8), ("b", 0.8), ("a", 0.5), limit=3)
    old = update("q", 3, 1, ("b", 0.8), ("a", 0.5))
    for second, back in ((good, 1), (old, 0)):
        run = Retraced([first, second], texts, [("pattern-1", "p")])
        found = fresh([pair_of(run, _minutes(0, 4))])
        assert found["new_signal"] == {"signals": 1, "returned": back}
        assert found["minutes"] == {
            "new_pattern": {"count": 1, "median": 4, "within_5": 1},
            "new_signal": {"count": 1, "median": 4, "within_5": 1},
        }
    # Without another search that shows its score, nothing is said about a signal.
    assert fresh([pair_of(Retraced([old], texts, []))])["every_search"] == {"signals": 0, "returned": 0}
    # Nor when it ties with the last place.
    tie = update("q", 3, 1, ("b", 0.8), ("d", 0.8))
    tied = Retraced([first, tie], [*texts, Signal("d", "case-4", "y")], [])
    assert fresh([pair_of(tied)])["new_signal"] == {"signals": 0, "returned": 0}
    # Nor when the case's own signal may have taken a place.
    short = Retraced([first, replace(old, limit=3)], texts, [])
    assert fresh([pair_of(short)])["new_signal"] == {"signals": 0, "returned": 0}


def test_the_pattern_scores_are_of_different_pairs():
    found = pattern_scores(
        [
            (0, run_of(update("red; green", 0, 2, ("pattern-1", 0.8), ("pattern-2", 0.3)),
                       update("red; green", 0, 2, ("pattern-1", 0.8), ("pattern-2", 0.3)),
                       update("red", 0, 2, ("pattern-1", 0.2), ("pattern-2", 0.1)))),
        ]
    )  # fmt: skip
    assert found["every_word"] == {"pairs": 3, "lowest": 0.1, "median": 0.2, "highest": 0.3}
    assert found["not_every_word"] == {"pairs": 1, "lowest": 0.8, "median": 0.8, "highest": 0.8}
    assert (found["lengths"], found["lengths_where_every_word_is_lower"]) == (1, 1)


def test_the_run_s_log_gives_the_times(tmp_path):
    def call(tool: str, second: int, pack: str = "patterns", outcome: str = "answered") -> dict[str, Any]:
        return {
            "tool": tool,
            "pack": pack,
            "outcome": outcome,
            "sent_at": f"2026-12-16T04:00:{second:02}+00:00",
        }

    log = [
        call("context_search", 0),  # the probe
        call("context_search", 5), call("memory_add", 10), call("memory_add", 11, pack="signals"),
        call("context_search", 20, outcome="error"), call("context_search", 24),
    ]  # fmt: skip
    (tmp_path / "meko-attempts.jsonl").write_text("".join(json.dumps(c) + "\n" for c in log), "utf-8")
    assert seconds_to_next_search(tmp_path) == [14.0]
    two = run_of(update("red", 0, 0), update("green", 0, 0))
    assert [t.second for t in live_evidence._asked_at(tmp_path, two)] == [5, 24]
    with pytest.raises(LiveEvidenceError, match="one pattern search per question"):
        live_evidence._asked_at(tmp_path, run_of(update("red", 0, 0)))


# ----- whole runs, with FakeMeko in live Meko's place -------------------------------------------------


@pytest.fixture
def pair(runs) -> Pair:  # noqa: F811
    return asyncio.run(read_pair(SEED, *runs, agents="rules", stand_in=True))


def test_the_same_run_twice_agrees_everywhere_at_one_cutoff(pair):
    # The two runs recorded different cutoffs (TAU_FAKE, TAU_LIVE); both are read at one.
    found = agreement(pair, 80)
    assert found["same"] == found["events"] == found["fake_same_with_live_recall"]
    assert found["updates_same"] == found["updates_same_patterns"] == found["updates_same_risks"]
    assert found["updates_same"] == found["updates"] == len(pair.live.traces)
    assert found["differences"] == []
    # At its own cutoff a run gives the actions it saved.
    saved = {t["event_id"]: (t["score"], t["guard"]["allows_block"]) for t in pair.fake.traces}
    assert [d["action"] for d in actions(pair.fake, TAU_FAKE, saved)] == [
        d["action"] for d in pair.fake.decisions
    ]
    assert TAU_FAKE != TAU_LIVE


def test_a_different_answer_is_the_model_s_and_other_evidence_is_meko_s(pair):
    tau = 80
    # The model's answer: one update of the live run with other risks and the score that follows from them.
    model = copy.deepcopy(pair.live)
    trace = next(t for t in model.traces if t["score"] >= tau and not t["guard"]["pattern_matches"])
    for o in trace["observations"]:
        o["risk"] = min(o["risk"], 10)
    trace["score"], trace["guard"]["allows_block"] = live_evidence._score(trace)
    found = agreement(replace(pair, live=model), tau)
    assert found["same"] < found["events"] == found["fake_same_with_live_recall"]
    assert found["events"] == found["live_same_with_fake_recall"]
    assert found["updates_same_input"] == found["updates"]
    assert found["differences"][0]["event_id"] == trace["event_id"]
    # Meko's evidence: the same run, but none of its recalled or matched patterns came back.
    meko = copy.deepcopy(pair.live)
    for t in meko.traces:
        t["guard"]["pattern_matches"], t["corroboration"] = [], None
        t["score"], t["guard"]["allows_block"] = live_evidence._score(t)
    found = agreement(replace(pair, live=meko), tau)
    assert found["updates_same_risks"] == found["updates"] > found["updates_same_input"]
    assert found["fake_same_with_live_recall"] == found["same"] < found["events"]


def test_each_kind_of_points_is_taken_away_alone(pair):
    """Counted a second way: from the matches that stand at each update, with one kind of them removed."""
    tau, found = 89, points(pair, 89)
    third = {i for c in pair.world.campaigns if c["wave"] == 3 for i in c["event_ids"]}
    recalled: dict[str, set[str]] = {}
    expected: dict[str, list[str]] = {kind: [] for kind in PINNED}
    for trace in pair.live.traces:
        seen = recalled.setdefault(trace["case_id"], set())
        seen |= {m["pattern_id"] for m in trace["memories_used"] if m["pack"] == "patterns" and m["verified"]}
        if trace["event_id"] in third:
            continue
        exact = [m for m in trace["guard"]["pattern_matches"] if m["how"] == "indicator"]

        def action(*, identifiers: bool, memories: bool, trace=trace, exact=exact, seen=seen) -> str:
            matches = list(exact) if identifiers else []
            if memories:
                rest = sorted(seen - {m["pattern_id"] for m in matches})
                matches += [{"pattern_id": p, "how": "behaviour", "evidence_ids": []} for p in rest]
            guard = {**trace["guard"], "pattern_matches": matches}
            corroboration = trace["corroboration"] if memories else None
            score, allows = live_evidence._score({**trace, "guard": guard, "corroboration": corroboration})
            return live_evidence.action_for(score, tau, guard_ok=allows, in_case=True)

        was = action(identifiers=True, memories=True)
        assert was == live_evidence.action_for(
            trace["score"], tau, guard_ok=trace["guard"]["allows_block"], in_case=True
        )
        needs_recalled = action(identifiers=True, memories=False) != was
        needs_identifier = action(identifiers=False, memories=True) != was
        needs_one = action(identifiers=False, memories=False) != was
        for kind, needed in (
            ("recalled", needs_recalled),
            ("identifier", needs_identifier),
            ("either", needs_one and not needs_recalled and not needs_identifier),
        ):
            if needed:
                expected[kind].append(trace["event_id"])
    assert {kind: [e["event_id"] for e in found[kind]] for kind in PINNED} == expected
    assert {kind: len(ids) for kind, ids in expected.items()} == PINNED


def test_the_points_leave_out_the_attacks_of_wave_3(pair):
    found = points(pair, 80)
    third = {i for c in pair.world.campaigns if c["wave"] == 3 for i in c["event_ids"]}
    assert third & {t["event_id"] for t in pair.live.traces}
    assert 0 < found["updates"] < len(pair.live.traces)
    assert not third & {e["event_id"] for e in (*found["recalled"], *found["identifier"])}


def test_the_report_of_a_pair_labels_every_memory(pair):
    accepted = next(
        t for t in pair.live.traces
        if any(p["how"] == "behaviour" for p in t["guard"]["pattern_matches"])
        and not any(p["wave"] == 3 and t["event_id"] in p["event_ids"] for p in pair.world.campaigns)
    )  # fmt: skip
    before = next(t for t in pair.live.traces if t["case_id"] == accepted["case_id"])
    events = tuple(dict.fromkeys((before["event_id"], accepted["event_id"])))
    found = report([pair], 80, Shown(SEED, accepted["case_id"], events))
    text = json.dumps(found)
    ids = {m["memory_id"] for t in pair.live.traces for m in t["memories_used"]}
    ids |= {i for t in pair.live.traces for i in (*t["memories_written"], t["turn_message_id"])}
    accounts = {a["account_id"] for a in pair.world.accounts}
    assert ids
    assert not [i for i in ids | accounts if i in text]
    rows = found["trace"]["updates"][-1]["memories"]
    assert len(rows) == len(accepted["memories_used"])
    assert all(re.fullmatch(r"M\d+", m["memory"]) for m in rows)
    chosen = [m for m in rows if m["datapack"] == "patterns" and m["accepted"]]
    assert chosen
    assert all(m["steps_matched"] >= 4 and m["channels_matched"] >= 3 for m in chosen)
    # FakeMeko has none of live Meko's gap: it brings back a signal that holds every word.
    for q in found["questions"]["live"]:
        assert q["every_word"]["returned"] == q["every_word"]["questions"] > 0


def test_an_id_or_an_address_in_the_model_s_text_stops_the_report(pair):
    changed = copy.deepcopy(pair)
    trace = changed.live_retraced.asked[0].trace
    trace["observations"][0].update(risk=50, rationale=f"customer {pair.world.accounts[0]['account_id']}")
    shown = Shown(SEED, trace["case_id"], (trace["event_id"],))
    with pytest.raises(LiveEvidenceError, match="an id of a memory, turn, datapack or account"):
        report([changed], 80, shown)
    trace["observations"][0]["rationale"] = "see someone@example.org"
    with pytest.raises(LiveEvidenceError, match="an email address"):
        report([changed], 80, shown)


# ----- what is refused ------------------------------------------------------------------------------


@pytest.mark.parametrize(("seed", "stand_in"), [(2, False), (3, False), (22, False), (100, False), (0, True)])
def test_only_the_tuning_worlds_are_counted(tmp_path, seed, stand_in):
    with pytest.raises(LiveEvidenceError, match=f"world {seed} is refused"):
        asyncio.run(read_pair(seed, tmp_path, tmp_path, stand_in=stand_in))


def test_runs_that_are_no_checked_pair_are_refused(runs):  # noqa: F811
    fake, live = runs
    edit_trace(live, lambda traces: traces.pop())
    with pytest.raises(LiveEvidenceError, match="incomplete trace"):
        asyncio.run(read_pair(SEED, fake, live, agents="rules", stand_in=True))


def test_only_a_replay_from_its_own_stored_answers_is_accepted_and_only_when_asked(runs):  # noqa: F811
    fake, live = runs
    arm = ARM.with_agents("model")
    stored = {"cache": "run", "answers": {"fresh": 0, "from_run": 3, "from_cache": 7}, "cli_calls": 0}
    options: dict[str, Any] = {"arm": arm, "seed": SEED, "tau_fake": TAU_FAKE, "tau_live": TAU_LIVE,
                               "stand_in": True}  # fmt: skip

    def check(record: dict[str, Any], **more: Any) -> None:
        _as_model(fake, **record)
        check_pair(read_run(fake, "FakeMeko"), read_run(live, "live"), **options, **more)

    _as_model(live)
    check(stored, fake_from_stored_answers=True)
    with pytest.raises(AgreementError, match="came from the cache"):
        check(stored)
    mixed = {**stored, "answers": {**stored["answers"], "fresh": 1}}
    for other in (mixed, {**stored, "cli_calls": 1}, {**stored, "cache": "shared"}):
        with pytest.raises(AgreementError, match="cache"):
            check(other, fake_from_stored_answers=True)
    _as_model(live, **stored)  # the live run must have asked the model
    with pytest.raises(AgreementError, match=r"live run .* came from the cache"):
        check(stored, fake_from_stored_answers=True)


def test_the_command_refuses_without_a_fitted_cutoff_or_without_the_runs(tmp_path, capsys, monkeypatch):
    assert main(["liveruns", "--data", str(tmp_path)]) == 2
    assert "no tuning freeze record" in capsys.readouterr().out
    monkeypatch.setattr(rta.freeze, "RECORD_PATH", RECORD)
    assert main(["liveruns", "--data", str(tmp_path)]) == 2
    assert "no such run directory" in capsys.readouterr().out


def test_the_command_writes_the_page_and_its_counts(tmp_path, capsys, monkeypatch):
    async def no_runs(seed: int, fake: Path, live: Path) -> tuple[int, str, str]:
        return seed, fake.name, live.name

    def counted(pairs: list[Any], tau: int) -> dict[str, Any]:
        assert tau == COUNTED["cutoff"]
        assert pairs == [(r["seed"], r["fake"], r["live"]) for r in COUNTED["runs"]]
        return COUNTED

    monkeypatch.setattr(rta.freeze, "RECORD_PATH", RECORD)
    monkeypatch.setattr(live_evidence, "read_pair", no_runs)
    monkeypatch.setattr(live_evidence, "report", counted)
    assert main(["liveruns", "--out", str(tmp_path / "out")]) == 0
    for name in ("live-evidence.md", "results/live-evidence.json"):
        published = (DOCS / name).read_text("utf-8").encode()  # Git may check it out with CRLF on Windows
        assert (tmp_path / "out" / name).read_bytes() == published
    assert "99.5% of events" in capsys.readouterr().out


def test_no_memory_code_is_copied():
    """The texts come from the arm's own code, so a change there changes the count too."""
    assert live_evidence.SharedMemory is SharedMemory
