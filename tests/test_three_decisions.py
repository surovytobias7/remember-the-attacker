"""The page docs/three-decisions.md (rta.eval.three_decisions): it is written from the committed trace lines,
the lines agree with the simulated world and with the run's published results, and they hold nothing private.
Offline: development world 100 is generated, no detector runs, no Meko and no model."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Iterator
from datetime import datetime
from fractions import Fraction
from math import floor
from typing import Any

import pytest

from rta.detect.agents import Observation, PatternMatch
from rta.detect.behaviour import MIN_CHANNELS, MIN_STEPS
from rta.detect.decision_record import REASONS
from rta.detect.features import CHANNELS
from rta.detect.pipeline import BEHAVIOUR_WEIGHT, INDEPENDENT_RISK, KEEP_PER_WEIGHT, action_for, score_case
from rta.eval import three_decisions
from rta.eval.three_decisions import (
    CATCH,
    DATA,
    DOCS,
    FORGED,
    LINES,
    MISS,
    PAGE,
    PATTERN_WHY,
    RUN,
    SIGNAL_WHY,
    PageError,
    check,
    extract,
    from_world,
    render,
)
from tests.test_readme_links import HEADING, LINK, _slug

TEXT = PAGE.read_text("utf-8")
KEPT = json.loads(DATA.read_text("utf-8"))
RESULTS = json.loads(RUN.read_text("utf-8"))
LINE = {line["event_id"]: line for line in KEPT["trace"]}
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def test_the_page_is_written_from_the_committed_files():
    assert render(KEPT, RESULTS) == TEXT


def test_the_page_is_short():
    read = re.sub(r"^!\[.*\n\n_[^_]+_$|^- \*\*Pictures\.(?:.|\n  )*$", "", TEXT, flags=re.MULTILINE)
    assert read.count("Meko's portal") == 0  # the pictures and what is said about them do not count
    assert len([word for word in read.split() if re.search(r"\w", word)]) <= 900
    assert "—" not in TEXT  # no em dash


def test_the_page_s_links_lead_somewhere():
    for _, target in LINK.findall(TEXT):
        path, _, fragment = target.partition("#")
        assert (DOCS / path).is_file(), target
        if fragment:
            assert fragment in {_slug(h) for h in HEADING.findall((DOCS / path).read_text("utf-8"))}, target


def test_the_events_and_the_labels_are_the_simulated_world_s():
    kept = KEPT["evaluator_labels"]["returning_attacks"]
    scores = [{"event_id": i, "score": n} for a in kept for i, n in a["scores_before_harm"]]
    assert from_world(scores) == {key: KEPT[key] for key in ("events", "evaluator_labels")}


def test_the_trace_is_the_published_run_s():
    assert {line["run_id"] for line in KEPT["trace"]} == {f"{RESULTS['run_id']}-{who}" for who in LINES}
    published = {b["memory_id"]: b["confirmation"] for c in RESULTS["catches"] for b in c["brought_by"]}
    patterns = [m for m in LINE[CATCH]["memories_used"] if m["pack"] == "patterns" and m["verified"]]
    assert {m["memory_id"]: m["confirmed_by"]["feed_id"] for m in patterns} == published
    for event_id, line in LINE.items():
        assert line["ts"] == KEPT["events"][event_id]["ts"]


@pytest.mark.parametrize("line", KEPT["trace"], ids=lambda line: line["event_id"])
def test_every_score_and_action_follows_from_its_parts(line):
    doubt = Fraction(1)
    for o in line["observations"]:
        doubt *= Fraction(100 - o["risk"], 100)
    matches = line["guard"]["pattern_matches"]
    assert all(p["how"] == "behaviour" for p in matches)
    assert line["corroboration"] is None
    kept = doubt * KEEP_PER_WEIGHT**BEHAVIOUR_WEIGHT if matches else doubt
    assert floor(100 * (1 - kept)) == line["score"]
    allowed, cutoff = line["guard"]["allows_block"], line["decision_record"]["cutoff"]
    assert action_for(line["score"], cutoff, guard_ok=allowed, in_case=True) == line["action"]
    if line["event_id"] == CATCH:  # the two offline counts of the page, by the same arithmetic
        assert floor(100 * (1 - doubt)) == RESULTS["catches"][1]["scores"]["without_meko"]
    if line["event_id"] == FORGED:
        signed = floor(100 * (1 - doubt * KEEP_PER_WEIGHT**BEHAVIOUR_WEIGHT))
        assert signed == RESULTS["planted"]["score_if_signed"]


def test_each_verdict_is_the_one_of_its_reason():
    for m in (m for line in KEPT["trace"] for m in line["memories_used"]):
        assert (m["why"] == "follows_its_steps") == m["verified"]
        if m["pack"] == "patterns" and m["matched_steps"]:
            enough = m["matched_steps"] >= MIN_STEPS and m["matched_channels"] >= MIN_CHANNELS
            assert enough == m["verified"]
    assert set(PATTERN_WHY) <= set(REASONS["patterns"])
    assert set(SIGNAL_WHY) <= set(REASONS["signals"])


def test_the_rule_for_a_block_is_the_page_s():
    def risks(*values: int) -> list[Observation]:
        return [Observation(channel=c, risk=r) for c, r in zip(CHANNELS, values, strict=False)]

    text = " ".join(TEXT.split())
    assert f"a pattern was accepted or two agents give {INDEPENDENT_RISK} or more, otherwise held" in text
    for observed, action in ((risks(80), "hold"), (risks(80, 29), "hold"), (risks(80, 30), "block")):
        score, allowed = score_case(observed, [])
        assert action_for(score, 72, guard_ok=allowed, in_case=True) == action
    match = PatternMatch("p", ("e",), "behaviour")
    assert score_case(risks(80), [match])[1]


def test_the_signals_are_all_counted():
    found = re.findall(r"Meko also returned (\d+) signals", " ".join(TEXT.split()))
    returned = [
        LINE[i]["decision_record"]["own_case_memories"]
        + sum(m["pack"] == "signals" for m in LINE[i]["memories_used"])
        for i in (CATCH, FORGED, MISS)
    ]
    assert [int(n) for n in found] == returned == [10, 10, 3]


def _leaves(value: Any, key: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict):
        for name, inner in value.items():
            yield from _leaves(inner, name)
    elif isinstance(value, list):
        for inner in value:
            yield from _leaves(inner, key)
    else:
        yield key, value


def test_nothing_private_is_published():
    # The ids of recalled memories are the only ids of Meko, as on the run's own page.
    assert {key for key, value in _leaves(KEPT) if UUID.search(str(value))} == {"memory_id"}
    assert not UUID.search(TEXT)
    for text in (DATA.read_text("utf-8"), TEXT):
        assert not re.search(r"@|/home/|datapack|conversation|\bC0\d{3}\b|\b(?:fp|py|ph|em)-[0-9a-f]", text)


def test_the_trace_is_cut_as_the_file_says(tmp_path):
    """The same extraction from a folder with the kept lines, and with what must not be kept."""
    for who, events in LINES.items():
        lines = [copy.deepcopy(LINE[i]) for i in events]
        for line in lines:
            line["memories_written"] = ["x"]
            line["decision_record"]["conversation"] = "x"
        (tmp_path / f"{who}.trace.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), "utf-8")
    kept = KEPT["evaluator_labels"]["returning_attacks"]
    rows = [{"event_id": i, "score": n} for a in kept for i, n in a["scores_before_harm"]]
    (tmp_path / "detector-2.decisions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    assert extract(tmp_path) == KEPT


def _line(data: dict[str, Any], event_id: str) -> dict[str, Any]:
    return next(line for line in data["trace"] if line["event_id"] == event_id)


@pytest.mark.parametrize(
    ("sentence", "change"),
    [
        ("the forgery is first", lambda d, r: _line(d, FORGED)["memories_used"][-1].update(score=0.9)),
        ("a genuine customer", lambda d, r: d["evaluator_labels"]["of_an_attack"].append(FORGED)),
        ("patterns 1 and 3 decide", lambda d, r: _line(d, CATCH)["memories_used"][-1].update(verified=False)),
        ("the next day", lambda d, r: d["events"]["ev-01483"].update(ts=d["events"]["ev-01411"]["ts"])),
        ("the forgery pushed out pattern 3", lambda d, r: r["planted"]["last_search"].pop()),
        ("one point short", lambda d, r: _line(d, MISS)["decision_record"].update(cutoff=73)),
        ("the catch is the run's", lambda d, r: r["catches"][1].update(score=80)),
        ("the pictures are of this run", lambda d, r: r.update(run_id="another run")),
        ("too low without Meko", lambda d, r: r["catches"][1]["scores"].update(without_meko=72)),
    ],
)
def test_other_numbers_are_refused(sentence: str, change: Callable[[Any, Any], object]):
    data, run = copy.deepcopy(KEPT), copy.deepcopy(RESULTS)
    change(data, run)
    with pytest.raises(PageError, match=sentence):
        check(data, run)


def test_the_command_writes_the_same_page(tmp_path, monkeypatch):
    monkeypatch.setattr(three_decisions, "PAGE", tmp_path / "page.md")
    three_decisions.main([])
    assert (tmp_path / "page.md").read_bytes() == TEXT.encode()
    assert datetime.fromisoformat(RESULTS["started"]).strftime("%d %B %Y") in TEXT


def test_the_two_pages_link_here():
    top = (DOCS / "walkthroughs-reported.md").read_text("utf-8").split("\n## ")[0]
    assert "(three-decisions.md)" in top
    text = (DOCS / "live-second-detector.md").read_text("utf-8")
    section = text.split("<!-- live-result:")[1].split("<!-- /live-result -->")
    assert "(three-decisions.md)" not in section[0]
    assert "(three-decisions.md)" in section[1]
