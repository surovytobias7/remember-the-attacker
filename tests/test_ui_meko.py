"""The demo's "Meko context" tab: its data layer (``rta.ui.meko``) on real replays of development
world 100 (rules agents, FakeMeko), and (with the ui extra) the tab in the app."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from rta.detect import walkthrough as W
from rta.ui import data as D
from rta.ui import meko as M
from rta.ui.runs import prepare
from tests.test_ui import _app, _copy, _rendered, _scramble_held_out

SEED = 100


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("meko-runs")
    asyncio.run(prepare(directory, SEED))
    return directory


@pytest.fixture(scope="module")
def meko(runs: Path) -> dict[str, M.MekoRun]:
    return M.load_meko(runs, SEED)


def _stats(runs: Path, arm: str) -> dict:
    return json.loads((D.run_directory(runs, SEED, arm) / "summary.json").read_text("utf-8"))["stats"]


def _views(meko: dict[str, M.MekoRun]) -> list:
    views: list = [M.showcase_walkthroughs(meko)]
    for m in meko.values():
        views.append(M.usage(m))
        views += [M.case_context(m, c) for c in M.case_ids(m)]
    return views


# ----- loading -------------------------------------------------------------------------------------


def test_only_complete_current_replays_are_loaded(runs: Path, tmp_path: Path) -> None:
    target = _copy(runs, tmp_path / "runs")
    assert set(M.load_meko(target, SEED)) == set(D.ARMS)
    (D.run_directory(target, SEED, D.ON) / "trace.jsonl").unlink()
    with pytest.raises(D.DemoDataError, match="no complete patterns run"):
        M.load_meko(target, SEED)


def test_the_meko_layer_imports_no_ui_library() -> None:
    code = (
        "import sys, rta.ui.meko; "
        "bad = [m for m in ('streamlit', 'plotly') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603


# ----- how Meko is used ----------------------------------------------------------------------------


def test_usage_counts_come_from_the_shown_traces(meko: dict[str, M.MekoRun]) -> None:
    on = meko[D.ON]
    used = M.usage(on)
    traces = on.run.traces
    by = {f.feature: f for f in used.features}
    assert by["Shared memory (signals datapack)"].count == sum(len(t["memories_written"]) for t in traces)
    assert by["Confirmed-pattern memory (patterns datapack)"].count == len(on.run.pattern_feed) == 3
    assert by["Knowledge base (fraud playbooks)"].count == 6
    assert by["Knowledge base (pattern cards)"].count == 3  # one per confirmed pattern
    # One retrieval gap per flagged or stepped-up case that no confirmed pattern ever explained.
    unexplained = {t["case_id"] for t in traces if t["retrieval_gap"]}
    explained = {t["case_id"] for t in traces if t["guard"]["pattern_matches"]}
    assert by["Self-learning (retrieval gaps)"].count == len(unexplained - explained) > 0
    assert by["Conversations as decision traces"].count == sum(1 for t in traces if t["turn_message_id"])
    # One case file per case update, stored by the decider; rules agents leave no token record.
    assert by["Artifacts (case files)"].count == len(traces) > 0
    assert by["Token-usage tracking"].count == 0
    calls = used.calls()
    # One of each per search; the curator asks one gap's search again after a confirmation.
    assert calls["memory_search"] == calls["context_search"] - 1 > 0
    assert calls["selflearning_verify"] == 1
    assert calls["selflearning_query_log"] == sum(
        1 for t in traces if t["retrieval_gap"] and t["retrieval_gap"]["log"]
    )
    assert calls["conversation_add_message"] == len(traces)
    assert calls["memory_add"] == by["Shared memory (signals datapack)"].count + 3
    # Four channel agents in signals, the decider in both, the curator (pattern cards) in patterns.
    assert calls["conversation_create"] == 7
    assert calls["knowledgebase_upload_document"] == calls["knowledgebase_document_status"] == 6 + 3
    assert calls["artifact_put"] == len(traces)
    assert "track_token_usage" not in calls
    # Who reads and writes which datapack.
    writers = {(a.agent, a.datapack, a.operation) for a in used.access if a.count}
    assert {(f"rta-{c}", "signals", "write") for c in D.CHANNELS} <= writers
    assert ("rta-decider", "signals", "read") in writers
    assert ("rta-decider", "patterns", "read") in writers
    assert ("rta-decider", "patterns", "write") in writers
    assert ("rta-curator", "patterns (knowledge base)", "write") in writers
    # Only the decider reads memory for a decision; the curator checks its uploads and the gaps.
    readers = {(a.agent, a.tool) for a in used.access if a.operation == "read" and a.agent != "rta-decider"}
    assert readers == {
        ("rta-curator", tool)
        for tool in (
            "knowledgebase_document_status", "selflearning_query_log", "context_search", "selflearning_verify"
        )
    }  # fmt: skip


def test_memory_off_makes_no_meko_call(meko: dict[str, M.MekoRun]) -> None:
    used = M.usage(meko[D.OFF])
    assert used.access == ()
    assert used.calls() == {}
    assert all(f.count == 0 for f in used.features)
    artifacts = next(f for f in used.features if f.feature.startswith("Artifacts"))
    assert f"({len(meko[D.OFF].run.traces)} case files hashed)" in artifacts.detail
    kb = next(f for f in used.features if f.feature.startswith("Knowledge base"))
    assert "ranked on this machine" in kb.detail


def test_whole_month_counts_match_the_run_statistics(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With nothing held out, the counts equal what the pipeline itself counted, so the shown
    period's counts are the same measure, only cut at wave 3."""
    monkeypatch.setattr(W, "holdout_start", lambda start: start + timedelta(days=10_000))
    monkeypatch.setattr(W, "HELD_OUT_WAVE", -1)
    whole = M.load_meko(runs, SEED)[D.ON]
    stats = _stats(runs, D.ON)
    calls = M.usage(whole).calls()
    assert calls["memory_add"] == stats["memory_writes"]
    # The pipeline's own searches, and one the curator asks again for each check of a retrieval gap.
    asked_again = len(stats["retrieval_gaps"]["resolutions"])
    assert calls["memory_search"] + calls["context_search"] == stats["memory_recalls"] + asked_again
    assert calls["conversation_add_message"] == stats["turns_logged"]
    assert calls["artifact_put"] == stats["meko_trace"]["artifacts_stored"] == stats["case_updates"]
    explained = next(f for f in M.usage(whole).features if f.feature.startswith("Knowledge base"))
    assert f"{stats['playbooks']['explained_updates']['meko']} case updates" in explained.detail


def test_calls_equal_what_fake_meko_received(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every call the replays sent to FakeMeko, tool by tool, with nothing held out: the tab
    leaves no Meko call out and adds none."""
    from collections import Counter

    from rta.memory.fake import FakeMeko

    received: list[str] = []
    original = FakeMeko.call

    async def call(self, tool, args, **kwargs):
        received.append(tool)
        return await original(self, tool, args, **kwargs)

    monkeypatch.setattr(FakeMeko, "call", call)
    asyncio.run(prepare(tmp_path, SEED))
    monkeypatch.setattr(W, "holdout_start", lambda start: start + timedelta(days=10_000))
    monkeypatch.setattr(W, "HELD_OUT_WAVE", -1)
    loaded = M.load_meko(tmp_path, SEED)
    assert M.usage(loaded[D.OFF]).calls() == {}  # memory off: FakeMeko got nothing from it
    assert M.usage(loaded[D.ON]).calls() == dict(Counter(received))
    assert set(received) <= set(M.TOOLS)


def test_held_out_inputs_change_nothing_shown(runs: Path, meko: dict[str, M.MekoRun], tmp_path: Path) -> None:
    target = _copy(runs, tmp_path / "runs")
    assert _scramble_held_out(target) > 100
    for arm in D.ARMS:  # the whole-month counts of the summaries too
        path = D.run_directory(target, SEED, arm) / "summary.json"
        summary = json.loads(path.read_text("utf-8"))
        stats = summary["stats"]
        stats.update(memory_writes=9999, memory_recalls=9999, turns_logged=9999, case_updates=9999)
        if "playbooks" in stats:
            stats["playbooks"]["explained_updates"] = {"meko": 9999, "local": 9999}
        path.write_text(json.dumps(summary), "utf-8")
    assert _views(M.load_meko(target, SEED)) == _views(meko)


# ----- one case's Meko context ---------------------------------------------------------------------


def _showcase_case(runs: Path, meko: dict[str, M.MekoRun]) -> str:
    show = D.pick_showcase(D.load_demo(runs, SEED))
    assert show is not None
    case = M.first_flag_case(meko[D.ON], [show.flag.event_id])
    assert case is not None
    return case


def test_case_context_follows_the_trace(runs: Path, meko: dict[str, M.MekoRun]) -> None:
    on = meko[D.ON]
    case_id = _showcase_case(runs, meko)
    context = M.case_context(on, case_id)
    traces = [t for t in on.run.traces if t["case_id"] == case_id]
    assert [u.event_id for u in context.updates] == [t["event_id"] for t in traces]
    assert context.turn_ids == tuple(t["turn_message_id"] for t in traces)
    assert context.artifacts == tuple(t["case_file"]["artifact_id"] for t in traces)
    assert [u.case_file_sha256 for u in context.updates] == [t["case_file"]["sha256"] for t in traces]
    for update, trace in zip(context.updates, traces, strict=True):
        used = trace["memories_used"]
        hits = [h for r in update.reads for h in r.hits]
        assert [h.memory_id for h in hits] == [u["memory_id"] for u in used]
        assert [h.accepted for h in hits] == [bool(u["verified"]) for u in used]
        channel = on.run.event_by_id[trace["event_id"]]["channel"]
        assert [(w.memory_id, w.agent, w.channel, w.datapack) for w in update.written] == [
            (m, f"rta-{channel}", channel, "signals") for m in trace["memories_written"]
        ]
        assert update.playbook is not None
        assert update.playbook.source == "meko"
        if update.reads:
            assert [(r.tool, r.datapack) for r in update.reads] == [
                ("memory_search", "signals"),
                ("context_search", "patterns"),
            ]
            assert update.reads[0].query == update.reads[1].query
            assert update.reads[0].query == W.behaviour(on.derived.window[trace["event_id"]])
    # The showcase case is the one where a confirmed pattern counted: its context says so.
    assert any(t["guard"]["pattern_matches"] for t in traces)


def test_accepted_hits_are_exactly_the_verified_ones(meko: dict[str, M.MekoRun]) -> None:
    on = meko[D.ON]
    accepted = sum(len(M.case_context(on, c).accepted) for c in M.case_ids(on))
    assert accepted == sum(1 for t in on.run.traces for u in t["memories_used"] if u["verified"])
    assert accepted > 0
    for c in M.case_ids(on):
        for hit in M.case_context(on, c).accepted:
            assert hit.verdict.startswith("accepted")


def test_the_case_section_shows_accepted_memories_first(meko: dict[str, M.MekoRun]) -> None:
    on = meko[D.ON]
    updates = [u for c in M.case_ids(on) for u in M.case_context(on, c).updates]
    turned = 0
    for update in updates:
        reads = M.accepted_first(update.reads)
        assert sorted(r.tool for r in reads) == sorted(r.tool for r in update.reads)
        brought = [any(h.accepted for h in r.hits) for r in reads]
        assert brought == sorted(brought, reverse=True)
        turned += [r.tool for r in reads] != [r.tool for r in update.reads]
        for read in reads:
            checked, listed = M.split_hits(read)
            assert sorted((*checked, *listed), key=repr) == sorted(read.hits, key=repr)
            order = [h.accepted for h in checked]
            assert order == sorted(order, reverse=True)
            assert not any(h.accepted for h in listed)
            assert all(h.verdict.startswith("listed only") for h in listed)
            assert not (listed and read.datapack == M.PATTERNS)  # a rejected pattern is never folded away
    assert turned  # some update accepted a pattern and no signal, so its pattern search comes first


def test_a_memory_accepted_again_is_counted_once(meko: dict[str, M.MekoRun]) -> None:
    contexts = [M.case_context(meko[D.ON], c) for c in M.case_ids(meko[D.ON])]
    again = next(c for c in contexts if len(c.accepted) > len({h.memory_id for h in c.accepted}))
    count = len({h.memory_id for h in again.accepted})
    assert M.accepted_text(again).startswith(
        D.plural(count, "recalled memory", "recalled memories") + " accepted by code verification, at "
    )
    none = next(c for c in contexts if not c.accepted)
    assert M.accepted_text(none) == "0 recalled memories accepted by code verification"


def test_memory_off_cases_read_and_write_nothing(meko: dict[str, M.MekoRun]) -> None:
    off = meko[D.OFF]
    for case_id in M.case_ids(off):
        for update in M.case_context(off, case_id).updates:
            assert update.reads == ()
            assert update.written == ()
            assert update.turn_id is None
            assert update.no_read is not None
            assert "memory is off" in update.no_read


def test_no_label_reaches_the_case_context(runs: Path, meko: dict[str, M.MekoRun]) -> None:
    world = D.run_directory(runs, SEED, D.ON) / "world"
    tokens = set()
    for c in json.loads((world / "campaigns.json").read_text("utf-8")):
        tokens |= {c["campaign_id"], f"crew {c['crew']}"} | ({c["ring_id"]} if c["ring_id"] else set())
    for m in meko.values():
        for case_id in M.case_ids(m):
            context = M.case_context(m, case_id)
            # The playbook passage is knowledge-base text, not a label; leave it out of the check.
            text = repr([(u.event_id, u.reads, u.written, u.turn_id, u.no_read) for u in context.updates])
            assert not [t for t in tokens if t in text], case_id
            assert "is_attack" not in text
            assert "campaign" not in text


def test_an_unknown_case_is_refused(meko: dict[str, M.MekoRun]) -> None:
    with pytest.raises(KeyError):
        M.case_context(meko[D.ON], "case-9999")


# ----- the showcase walkthroughs -------------------------------------------------------------------


def test_showcase_walkthroughs_are_the_walkthrough_commands(runs: Path, meko: dict[str, M.MekoRun]) -> None:
    markdown = M.showcase_walkthroughs(meko)
    assert markdown == M.showcase_walkthroughs(M.load_meko(runs, SEED))  # deterministic
    assert M.WALKTHROUGH_NOTE in markdown
    assert markdown.count("\n## Walkthrough ") == 3
    assert "FakeMeko" in markdown
    # Detector's and evaluator's views stay apart, as in rta walkthrough.
    assert markdown.count(W.EVALUATOR_HEADING) == 3
    loaded = [meko[D.ON].run, meko[D.OFF].run]
    assert markdown == W.render(loaded, W.pick_showcase(loaded), note=M.WALKTHROUGH_NOTE)
    assert M.walkthrough_filename(SEED) == "walkthroughs-demo-seed-100.md"


# ----- the tab in the app (ui extra) ---------------------------------------------------------------


def test_the_meko_tab_renders_and_says_it_is_fake_meko(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch)
    assert any(i.value == M.FAKE_MEKO_NOTE for i in at.info)
    shown = _rendered(at)
    text = repr(shown)
    assert "How Meko is used" in text
    # World 100's showcase counts its pattern by an exact identifier, and the line says so.
    assert (
        "0 recalled memories accepted by code verification (pattern-1 matched by an exact identifier, looked "
        "up in process, not by a recall)" in text
    )
    # The first walkthrough is not always a recall (here an exact identifier), and the caption says so.
    assert "or by an exact identifier (looked up in process; the walkthrough says which)" in text
    assert "thanks to a recalled confirmed pattern" not in text
    # The walkthrough pick prefers a blocked or held customer, and the caption says so.
    assert "a genuine customer blocked, held or stepped up" in text
    assert "rta-decider" in text
    assert "context_search" in text
    assert "W3-" not in text
    # The calls chart's numbers are not cut off at the end of its axis.
    assert any('"cliponaxis":false' in spec.replace(" ", "") for spec in shown["charts"])
    # The showcase case's flagged update shows its playbook passage, not only its heading.
    demo = D.load_demo(runs, SEED)
    show = D.pick_showcase(demo)
    assert show is not None
    trace = demo.runs[D.ON].trace_by_event[show.flag.event_id]
    passage = D.playbook_view(trace["playbook"])
    assert passage is not None
    assert passage.text.split("\n")[0] in text
    buttons = at.get("download_button")
    assert len(buttons) == 1
    at.segmented_control(key="meko-arm").set_value(D.OFF).run()
    assert not at.exception, [e.value for e in at.exception]
    assert "memory is off in this arm" in repr(_rendered(at)).lower()
    at.segmented_control(key="meko-arm").set_value(D.ON).run()
    at.selectbox(key="meko-case").select_index(0).run()
    assert not at.exception, [e.value for e in at.exception]


def test_the_walkthroughs_name_each_case_file(meko: dict[str, M.MekoRun]) -> None:
    """The demo's replays store case files, so each walked-through update names its artifact and sha256
    (memory on) or its locally kept sha256 (memory off)."""
    text = M.showcase_walkthroughs(meko)
    assert "- Case file: artifact `" in text
    assert "the Meko trace extras are off" not in text
