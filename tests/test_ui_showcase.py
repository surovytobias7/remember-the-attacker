"""The demo's default world and showcase: a catch that a recalled pattern carried, and the open statement
of why it is shown, on real replays of development worlds 105 and 100 (rules agents, FakeMeko).

The statement's figures are compared with the pilot table in ``docs/detection.md``. The app tests need the
ui extra and are skipped without it.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
import sys
from pathlib import Path

import pytest

from rta.detect.pipeline import DEFAULT_CUTOFF
from rta.ui import data as D
from rta.ui import guide as G
from rta.ui.runs import prepare
from tests.test_ui_guide import EVALUATOR_ONLY, FORBIDDEN
from tests.test_ui_whatif import _tab

ROOT = Path(__file__).resolve().parent.parent
WITHOUT = 100  # a world where no recalled pattern carried a wave-2 catch


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("showcase-runs")
    for seed in (D.DEFAULT_SEED, WITHOUT):
        asyncio.run(prepare(directory, seed))
    return directory


@pytest.fixture(scope="module")
def demo(runs: Path) -> D.Demo:
    return D.load_demo(runs)


@pytest.fixture(scope="module")
def without(runs: Path) -> D.Demo:
    return D.load_demo(runs, WITHOUT)


def _show(demo: D.Demo) -> D.Showcase:
    show = D.pick_showcase(demo)
    assert show is not None
    return show


def test_the_default_showcase_is_carried_by_a_recalled_pattern(demo: D.Demo) -> None:
    show = _show(demo)
    assert (demo.seed, show.campaign.campaign_id) == (105, "W2-05")
    assert show.carried
    assert (show.on.outcome, show.off.outcome) == ("before", "missed")
    # The flag's own trace: one behaviour match, nothing else that memory adds.
    trace = demo.runs[D.ON].trace_by_event[show.flag.event_id]
    assert [(m["pattern_id"], m["how"]) for m in trace["guard"]["pattern_matches"]] == [
        ("pattern-2", "behaviour")
    ]
    assert not trace.get("corroboration")
    # The match is a search hit that code verified, the best scored of the three.
    r = show.recalled
    assert r is not None
    hits = [u for u in trace["memories_used"] if u["pack"] == "patterns"]
    assert (r.event_id, r.rank, r.returned, r.accepted) == (show.flag.event_id, 1, 3, 1)
    assert [u["pattern_id"] for u in hits if u["verified"]] == [show.pattern_id]
    assert r.score == max(u["score"] for u in hits)
    # No identifier links the two campaigns (evaluator's view), and the arm names none.
    assert (show.shared, show.matched) == ({}, ())


def test_a_carried_catch_comes_first_even_with_a_shorter_lead(demo: D.Demo) -> None:
    candidates = D.showcase_candidates(demo)
    by_id = {s.campaign.campaign_id: s for s in candidates}
    assert by_id["W2-02"].decisive
    assert by_id["W2-02"].evidence == "indicator"
    assert by_id["W2-02"].recalled is None
    assert by_id["W2-02"].lead.minutes > by_id["W2-05"].lead.minutes
    assert [s.campaign.campaign_id for s in candidates[:2]] == ["W2-05", "W2-06"]
    keys = [(not s.carried, not s.decisive, -s.lead.minutes, s.campaign.campaign_id) for s in candidates]
    assert keys == sorted(keys)


def test_an_exact_identifier_at_the_flag_is_no_recalled_catch(demo: D.Demo) -> None:
    """Synthetic: the same flag, with an indicator match beside the behaviour match."""
    show = _show(demo)
    on = demo.runs[D.ON]
    extra = {"pattern_id": "pattern-1", "how": "indicator", "evidence_ids": [show.flag.event_id]}
    traces = tuple(
        {**t, "guard": {**t["guard"], "pattern_matches": [*t["guard"]["pattern_matches"], extra]}}
        if t["event_id"] == show.flag.event_id
        else t
        for t in on.traces
    )
    changed = dataclasses.replace(on, traces=traces, trace_by_event={t["event_id"]: t for t in traces})
    again = D.showcase_candidates(dataclasses.replace(demo, runs={**demo.runs, D.ON: changed}))
    same = next(s for s in again if s.campaign == show.campaign)
    assert same.evidence == "indicator"
    assert not same.carried
    assert again[0].campaign.campaign_id == "W2-06"  # the other recalled catch of this world


def test_a_match_kept_from_an_earlier_update_names_the_search_that_found_it(demo: D.Demo) -> None:
    show = _show(demo)
    harm = show.campaign.completion_event_id  # one update after the flag: the case keeps the match
    kept = D.recalled_pattern(demo.runs[D.ON], harm, show.pattern_id)
    assert kept == show.recalled
    assert D.recalled_pattern(demo.runs[D.ON], harm, "pattern-1") is None
    assert D.recalled_pattern(demo.runs[D.OFF], harm, show.pattern_id) is None


def test_a_world_without_a_carried_catch_keeps_the_longest_lead(without: D.Demo) -> None:
    show = _show(without)
    assert show.campaign.campaign_id == "W2-02"
    assert not any(s.carried for s in D.showcase_candidates(without))
    text = G.choice(without, show)
    assert "an exact identifier, looked up in process, carried it" in text
    assert "a recalled pattern carried none of memory's extra wave-2 catches" in text
    assert f"world {D.DEFAULT_SEED} has such a case" in text
    case_id = without.runs[D.ON].decision_by_event[show.flag.event_id]["case_id"]
    assert G.choice_note(without, show, D.ON, case_id) is None


def test_the_choice_says_why_and_how_rare(demo: D.Demo, without: D.Demo) -> None:
    text = G.choice(demo, _show(demo))
    assert "World 105, the demo's default, and its case W2-05 were chosen because a recalled pattern" in text
    assert "That is the rarer kind" in text
    for each in (text, G.choice(without, _show(without))):
        assert G.PILOT_SPLIT[1:] in each
        assert "Rules agents on FakeMeko, a development world: an illustration, not a result." in each
    assert "gain on this world is 3 extra catches; the pilot's average is 1.5 per world" in text
    note = G.choice_note(demo, _show(demo), D.ON, "case-0046")
    assert note is not None
    assert "the rarer kind" in note
    assert G.PILOT_RECALLED in note
    assert not EVALUATOR_ONLY.search(note)
    assert G.choice_note(demo, _show(demo), D.ON, "case-0012") is None  # no other case was chosen
    assert G.choice_note(demo, _show(demo), D.OFF, "case-0046") is None


def test_the_reason_is_the_rule_that_chose_the_case(without: D.Demo) -> None:
    # World 100's case does not have the longest lead: another leads by more, but memory off caught that one.
    show = _show(without)
    longest = max(D.showcase_candidates(without), key=lambda s: s.lead.minutes)
    assert show.decisive
    assert longest.campaign.campaign_id != show.campaign.campaign_id
    assert not longest.decisive
    text = G.choice(without, show)
    assert (
        "W2-02 was chosen because memory on caught it before the harm and memory off did not: an exact"
        in text
    )
    assert "for its lead" not in text
    # Only where memory decided no outcome does the lead choose.
    assert (
        "W2-02 was chosen for its lead, although the outcome is the same without memory: an exact"
        in G.choice(without, dataclasses.replace(show, decisive=False))
    )


def test_a_shared_signal_at_the_flag_is_named(demo: D.Demo) -> None:
    show = _show(demo)
    assert not show.corroborated
    run = demo.runs[D.ON]
    traces = [
        {**t, "corroboration": {"event_id": "ev-1"}} if t["event_id"] == show.flag.event_id else t
        for t in run.traces
    ]
    too = _show(dataclasses.replace(demo, runs={**demo.runs, D.ON: dataclasses.replace(run, traces=traces)}))
    assert too.carried
    assert too.corroborated
    assert "; a shared signal from another case added to the score too. That is the rarer kind" in G.choice(
        demo, too
    )
    assert "Code had also accepted a shared signal from another case" in G.recall_text(too)
    for text in (G.choice(demo, show), G.recall_text(show)):
        assert "added to the score" not in text


def test_the_pilots_figures_are_the_documents() -> None:
    section = (
        (ROOT / "docs" / "detection.md").read_text("utf-8").split("## Pilot on the development worlds")[1]
    )
    row = re.search(r"^\| patterns \(C\) \| (\d+) \| (\d+) \| (\d+) \|", section, re.MULTILINE)
    assert row is not None
    exact, recalled, shared = map(int, row.groups())
    total = exact + recalled + shared
    assert f"{exact} of memory's {total} extra wave-2 catches came from exact identifiers" in G.PILOT_SPLIT
    assert f"{recalled} from recalled patterns and {shared} from a shared signal" in G.PILOT_SPLIT
    assert f"{recalled} of memory's {total} extra wave-2 catches" in G.PILOT_RECALLED
    assert f"the {total} extra catches come from" in section
    assert total / 20 == G.PILOT_GAIN
    off, on = (
        re.search(rf"^\| {arm} \|.*\| (\d+) of 2,680 ", section, re.MULTILINE)
        for arm in (r"off \(A\)", r"patterns \(C\)")
    )
    assert off is not None
    assert on is not None
    assert (
        f"In the pilot memory on flagged {on[1]} of 2,680 genuine customers, memory off {off[1]}."
    ) == G.PILOT_PRICE
    assert "the ring is linked to wave 1 by construction" in " ".join(section.split())


def test_the_documented_rates_of_accepted_recalls_are_the_replays(demo: D.Demo, without: D.Demo) -> None:
    text = " ".join((ROOT / "docs" / "ui.md").read_text("utf-8").split())
    for world, start in ((demo, "on world 105 code accepted "), (without, "on world 100 ")):
        learned = D.learning(world, D.ON)
        recalled, accepted = sum(learned.recalls_by_writer.values()), sum(learned.accepted_by_writer.values())
        candidates = learned.candidates_verified + learned.candidates_rejected
        said = re.search(re.escape(start) + r"(\d+) of (\d+)[a-z ]* and (\d+) of (\d+)", text)
        assert said, start
        assert [int(n) for n in said.groups()] == [
            accepted,
            recalled,
            learned.candidates_verified,
            candidates,
        ]


def test_the_near_miss_of_memory_off_is_told(demo: D.Demo) -> None:
    show = _show(demo)
    scores = [demo.runs[D.OFF].decision_by_event[e]["score"] for e in show.campaign.event_ids]
    assert max(scores) == show.off.peak.score == DEFAULT_CUTOFF - 1
    assert show.off.peak_before_harm < show.off.peak.score
    assert D.near_miss(demo, show) == (
        "its score peaks at 71, 1 point under the cutoff of 72, with a step-up at step 6, the harm itself"
    )
    assert D.near_miss(demo, show) in D.story(demo, show)[-1].text


def test_the_extra_false_alarms_are_told_with_their_cause(demo: D.Demo, without: D.Demo) -> None:
    for world in (demo, without):
        alarms = D.extra_false_alarms(world)
        result = D.comparison(world)
        assert len(alarms) == result[D.ON].genuine_flagged - result[D.OFF].genuine_flagged == 1
    (alarm,) = D.extra_false_alarms(demo)
    assert (alarm.account_id, alarm.evidence) == ("C0059", "corroboration")
    assert alarm.account_id not in {c.victim for c in demo.world.campaigns}
    assert alarm.flag.event_id not in demo.world.attack_events
    assert demo.runs[D.ON].trace_by_event[alarm.flag.event_id]["corroboration"]
    assert G.price(demo) == (
        "**What memory cost here:** 1 more genuine customer flagged. C0059 got a hold at score 74, where "
        "memory off gave a step-up at 68, because code accepted a shared signal from another case. "
        + G.PILOT_PRICE
    )
    # A recalled pattern and a shared signal can both add to the score, and then both are named.
    both = dataclasses.replace(alarm, evidence="behaviour")
    assert G.added(both) == ", because code accepted a recalled pattern and a shared signal from another case"
    assert (
        G.added(dataclasses.replace(both, corroborated=False)) == ", because code accepted a recalled pattern"
    )
    assert G.added(dataclasses.replace(alarm, evidence="indicator")).endswith(
        "attack matched, and code accepted a shared signal from another case"
    )
    same = dataclasses.replace(demo, runs={**demo.runs, D.ON: demo.runs[D.OFF]})
    assert G.price(same) == (
        f"**What memory cost here:** no genuine customer was flagged with memory on only. {G.PILOT_PRICE}"
    )


def test_every_extra_catch_names_what_carried_it(demo: D.Demo) -> None:
    rows = D.campaign_rows(demo)
    extra = {r.campaign.campaign_id: r.evidence for r in D.extra_catches(rows)}
    assert extra == {"W2-02": "indicator", "W2-05": "behaviour", "W2-06": "behaviour"}
    for r in rows:
        earlier = r.lead is not None and r.lead.minutes > 0
        assert (r.evidence is not None) == earlier
        assert r.evidence != "none"  # both arms use one cutoff, so only memory can bring a flag forward


def test_the_highlight_says_what_came_back_in_the_arms_view(demo: D.Demo) -> None:
    show = _show(demo)
    text = G.showcase_highlight(demo, show)
    assert "returned 3 patterns for this case's behaviour, with pattern-2 ranked first" in text
    assert "(search score 0.907). Code accepted pattern-2 and rejected the other 2." in text
    assert "No exact identifier of a confirmed attack matched by then." in text
    assert not EVALUATOR_ONLY.search(text), text
    link = G.showcase_link(show)
    assert link is not None
    for each in (text, link, G.choice(demo, show), G.price(demo)):
        assert not any(f in each.lower() for f in FORBIDDEN)
    assert show.recalled is not None
    other = dataclasses.replace(show, recalled=dataclasses.replace(show.recalled, rank=2, accepted=2))
    assert G.recall_text(other).count("pattern-2 ranked 2 of 3") == 1
    assert "Code accepted pattern-2 and 1 other pattern and rejected the other." in G.recall_text(other)


# ----- the app (ui extra only) ---------------------------------------------------------------------


def _app(runs: Path, monkeypatch: pytest.MonkeyPatch, *args: str, world: str | None = None):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(sys, "argv", ["app.py", "--runs", str(runs), *args])
    at = AppTest.from_file(str(Path(D.__file__).with_name("app.py")), default_timeout=120)
    if world is not None:
        at.query_params["world"] = world
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error
    return at


def test_the_app_opens_on_the_default_world_and_says_why(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch)
    assert at.selectbox(key="world").value == D.DEFAULT_SEED
    metrics = {m.label: (m.value, m.delta) for m in at.metric}
    assert metrics["Later attacks (wave 2) caught before the harm"] == ("6 of 6", "+3 vs memory off (3)")
    assert metrics["Genuine customers flagged"] == ("4 of 139", "+1 vs memory off (3)")
    # Why it was chosen is folded; the fold's title already says what memory cost.
    fold = next(e for e in at.expander if e.label.startswith("Why this case?"))
    assert fold.label == "Why this case? And what memory cost here: 1 more genuine customer flagged"
    assert not fold.proto.expanded
    told = fold.markdown[0].value
    assert G.PILOT_SPLIT in told
    assert "What memory cost here" in told
    assert any(G.PILOT_RECALLED in m.value for m in _tab(at, "Meko context").markdown)
    campaigns = next(t.value for t in at.table if "What carried the lead" in t.value.columns)
    assert set(campaigns["What carried the lead"]) >= {"recalled pattern", "exact identifier"}
    assert "world" not in at.query_params  # a plain address stays plain
    # The Meko context opens on the same case, with its accepted recall.
    case_id = at.selectbox(key="meko-case").value
    assert case_id == "case-0046"
    counts = next(c.value for c in at.caption if c.value.startswith(f"{case_id} on "))
    assert "1 recalled memory accepted by code verification, at 2 updates" in counts
    # Its flagged update opens on what counted: the accepted pattern, then the rejected ones.
    memories = next(t.value for t in at.table if "Verdict" in t.value.columns)
    assert list(memories["Pattern"]) == ["pattern-2", "pattern-1", "pattern-3"]
    assert [v[0] for v in memories["Verdict"]] == ["✓", "✗", "✗"]
    assert any(e.label.startswith("8 recalled signals listed only") for e in at.expander)


def test_world_100_has_an_address_of_its_own(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch, world=str(WITHOUT))
    assert at.selectbox(key="world").value == WITHOUT
    assert at.selectbox(key="campaign").value.campaign_id == "W2-02"
    at.selectbox(key="world").set_value(D.DEFAULT_SEED).run()  # the address follows the picker
    assert not at.exception, [e.value for e in at.exception]
    assert at.query_params["world"] in ("105", ["105"])
    assert at.selectbox(key="campaign").value.campaign_id == "W2-05"
    at = _app(runs, monkeypatch, "--seed", str(WITHOUT), world="22")  # no development world: ignored
    assert at.selectbox(key="world").value == WITHOUT
