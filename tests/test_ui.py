"""The demo UI's data layer, its run preparation, ``rta demo`` and (with the ui extra) the app.

The data layer is tested on real replays of development world 100 (rules agents, FakeMeko, a few
seconds), so the view models are checked against the files ``rta run`` writes. The app test needs
Streamlit (``uv sync --extra ui``) and is skipped without it, so CI's default install runs the rest.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rta.cli import main
from rta.config import MekoMode
from rta.ui import data as D
from rta.ui.runs import demo_settings, is_current, prepare

SEED = 100


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("demo-runs")
    assert asyncio.run(prepare(directory, SEED)) == [D.OFF, D.ON]
    return directory


@pytest.fixture(scope="module")
def demo(runs: Path) -> D.Demo:
    return D.load_demo(runs, SEED)


def _summary(runs: Path, arm: str) -> dict:
    return json.loads((D.run_directory(runs, SEED, arm) / "summary.json").read_text("utf-8"))


# ----- preparing and loading -----------------------------------------------------------------------


def test_prepare_reuses_current_runs_and_refreshes_on_request(runs: Path) -> None:
    assert asyncio.run(prepare(runs, SEED)) == []
    assert all(is_current(D.run_directory(runs, SEED, arm)) for arm in D.ARMS)


def test_demo_settings_are_fake_whatever_the_environment_says(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    monkeypatch.setenv("MEKO_API_KEY", "not-a-real-key")
    settings = demo_settings()
    assert settings.meko_mode is MekoMode.FAKE
    assert settings.meko_api_key is None


def test_a_stale_or_partial_run_is_not_current(tmp_path: Path) -> None:
    asyncio.run(prepare(tmp_path, SEED))
    directory = D.run_directory(tmp_path, SEED, D.ON)
    manifest = directory / "world" / "manifest.json"
    data = json.loads(manifest.read_text("utf-8"))
    manifest.write_text(json.dumps({**data, "generator_version": "world-v0"}), "utf-8")
    assert not is_current(directory)
    with pytest.raises(D.DemoDataError, match="refresh"):
        D.load_demo(tmp_path, SEED)
    assert asyncio.run(prepare(tmp_path, SEED)) == [D.ON]  # only the stale arm runs again
    (D.run_directory(tmp_path, SEED, D.OFF) / "summary.json").unlink()
    assert not is_current(D.run_directory(tmp_path, SEED, D.OFF))
    with pytest.raises(D.DemoDataError, match="no off run"):
        D.load_demo(tmp_path, SEED)


def test_runs_of_different_worlds_are_refused(tmp_path: Path) -> None:
    asyncio.run(prepare(tmp_path, SEED))
    manifest = D.run_directory(tmp_path, SEED, D.OFF) / "world" / "manifest.json"
    data = json.loads(manifest.read_text("utf-8"))
    data["sha256"]["events.jsonl"] = "0" * 64
    manifest.write_text(json.dumps(data), "utf-8")
    with pytest.raises(D.DemoDataError, match="different worlds"):
        D.load_demo(tmp_path, SEED)


def test_wave_3_never_leaves_the_loader(runs: Path, demo: D.Demo) -> None:
    world = demo.world
    assert world.holdout_start == datetime(2026, 11, 24, tzinfo=UTC)  # day 22 of world.toml
    assert world.holdout_start == world.start + timedelta(days=22)
    assert {c.wave for c in world.campaigns} == {1, 2}
    labels = [
        json.loads(line)
        for line in (D.run_directory(runs, SEED, D.ON) / "world" / "labels.jsonl")
        .read_text("utf-8")
        .splitlines()
        if line
    ]
    held_out = {row["event_id"] for row in labels if row["wave"] == D.HELD_OUT_WAVE}
    assert held_out  # the world has wave-3 events; none of them may be shown
    assert not held_out & set(world.event_by_id)
    assert all(D.parse_ts(e["ts"]) < world.holdout_start for e in world.events)
    for run in demo.runs.values():
        assert not held_out & set(run.decision_by_event)
        assert not held_out & set(run.trace_by_event)
        assert all(D.parse_ts(d["ts"]) < world.holdout_start for d in run.decisions)
        assert set(run.outcomes) == {c.campaign_id for c in world.campaigns}
    # Nothing in any view model names a wave-3 campaign.
    views = [
        demo,
        D.comparison(demo),
        D.campaign_rows(demo),
        D.showcase_candidates(demo),
        *(D.activity_feed(demo, arm) for arm in D.ARMS),
        *(D.analyst_queue(run) for run in demo.runs.values()),
        D.learning(demo),
    ]
    assert "W3-" not in repr(views)
    summary = _summary(runs, D.ON)["score"]
    assert any(k.startswith("W3-") for k in summary["outcomes"])  # what the loader dropped


def test_only_development_worlds_are_shown(runs: Path, tmp_path: Path) -> None:
    world_dir = tmp_path / "world"
    world_dir.mkdir()
    source = D.run_directory(runs, SEED, D.ON) / "world"
    for name in ("labels.jsonl", "events.jsonl", "campaigns.json", "accounts.jsonl"):
        (world_dir / name).write_bytes((source / name).read_bytes())
    manifest = json.loads((source / "manifest.json").read_text("utf-8"))
    (world_dir / "manifest.json").write_text(json.dumps({**manifest, "seed": 0}), "utf-8")
    with pytest.raises(D.DemoDataError, match="development worlds"):
        D.load_world(world_dir)


# ----- the showcase and the story --------------------------------------------------------------


def test_showcase_is_a_deterministic_memory_win(demo: D.Demo, runs: Path) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    assert show == D.pick_showcase(D.load_demo(runs, SEED))
    assert show.campaign.wave == 2
    assert show.lead.minutes > 0
    assert show.lead.steps > 0
    assert show.recall.index <= show.flag.index
    if show.off.first_flag is not None:
        assert show.flag.index < show.off.first_flag.index
    assert show.pattern_id in demo.runs[D.ON].pattern_feed
    # The pattern came from a confirmed wave-1 campaign, delivered before the return.
    assert show.source is not None
    assert show.source.wave == 1
    assert show.source.confirmed
    assert show.learned_at == show.source.confirmed_at
    assert show.learned_at is not None
    assert show.learned_at < show.recall.ts
    # Memory off never counts a pattern.
    assert all(not t["guard"]["pattern_matches"] for t in demo.runs[D.OFF].traces)


def test_showcase_ranking_prefers_decisive_then_early_recall_then_lead(demo: D.Demo) -> None:
    candidates = D.showcase_candidates(demo)
    keys = [
        (not s.decisive, s.recall.index > s.flag.index, -s.lead.minutes, s.campaign.campaign_id)
        for s in candidates
    ]
    assert keys == sorted(keys)
    for s in candidates:
        assert s.decisive == (s.on.outcome == "before" and s.off.outcome != "before")


def test_story_tells_the_journey_in_time_order(demo: D.Demo) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    beats = D.story(demo, show)
    assert len(beats) == 4
    assert [b.when for b in beats] == sorted(b.when for b in beats)
    assert show.campaign.campaign_id in beats[2].text
    assert show.pattern_id in beats[2].text
    assert D.fmt_minutes(show.lead.minutes) in beats[3].title


# ----- timeline and "Why?" ---------------------------------------------------------------------------


def test_timeline_rows_are_the_arms_decisions(demo: D.Demo) -> None:
    for campaign in demo.world.campaigns:
        rows = D.timeline(demo, campaign)
        assert [r.event_id for r in rows] == list(campaign.event_ids)
        assert sum(r.harm for r in rows) == 1
        for row in rows:
            for arm, run in demo.runs.items():
                d = run.decision_by_event[row.event_id]
                assert (row.cells[arm].score, row.cells[arm].action) == (d["score"], d["action"])
                assert row.cells[arm].updated == (row.event_id in run.trace_by_event)


def test_why_explains_case_updates_standing_scores_and_events_outside_cases(demo: D.Demo) -> None:
    run = demo.runs[D.ON]
    update = run.traces[0]
    view = D.why(demo, D.ON, update["event_id"])
    assert view.kind == "update"
    assert view.score == update["score"]
    assert [o.channel for o in view.observations] == list(D.CHANNELS)
    assert view.evidence_ids == tuple(update["evidence_ids"])
    standing = next(d for d in run.decisions if d["case_id"] and d["event_id"] not in run.trace_by_event)
    view = D.why(demo, D.ON, standing["event_id"])
    assert view.kind == "standing"
    assert view.score == standing["score"]
    assert view.trace_event_id is not None
    source = run.trace_by_event[view.trace_event_id]
    assert source["case_id"] == standing["case_id"]
    assert source["score"] == standing["score"]
    outside = next(d for d in run.decisions if d["case_id"] is None)
    view = D.why(demo, D.ON, outside["event_id"])
    assert view.kind == "outside"
    assert view.score <= 29
    assert not view.observations
    assert D.guard_text(view) == "No case, so no block is possible."


def test_why_lists_memories_with_their_verdicts_and_writers(demo: D.Demo) -> None:
    uses = [u for t in demo.runs[D.ON].traces for u in D.why(demo, D.ON, t["event_id"]).memories_used]
    assert {u.pack for u in uses} == {"signals", "patterns"}
    assert all(u.verdict.startswith("listed only") and u.written_by for u in uses if u.pack == "signals")
    assert any(u.verified and u.verdict.startswith("verified") for u in uses)
    assert any(u.verified is False and u.verdict.startswith("rejected") for u in uses)
    off = [D.why(demo, D.OFF, t["event_id"]) for t in demo.runs[D.OFF].traces]
    assert all(not v.memories_used and not v.memories_written and not v.pattern_matches for v in off)


def test_guard_text_follows_the_guard(demo: D.Demo) -> None:
    for trace in demo.runs[D.ON].traces:
        view = D.why(demo, D.ON, trace["event_id"])
        assert D.guard_text(view).startswith(
            "Block allowed" if view.guard_allows_block else "Block not allowed"
        )
        if view.action == "block":
            assert view.guard_allows_block


# ----- comparison, queue, feed, learning -----------------------------------------------------------


def test_comparison_matches_the_runs_summaries(demo: D.Demo, runs: Path) -> None:
    result = D.comparison(demo)
    for arm in D.ARMS:
        score = _summary(runs, arm)["score"]
        for wave in D.SHOWN_WAVES:
            w = result[arm].wave(wave)
            assert w.before == score["caught_before_by_wave"][str(wave)]
            assert w.campaigns == score["campaigns_by_wave"][str(wave)] == w.before + w.at + w.missed
        assert result[arm].benign_fp_customers == score["benign_fp_customers"]
        assert result[arm].benign_cohort == score["benign_cohort"]
    assert [w.wave for w in result[D.ON].waves] == [1, 2]


def test_campaign_rows_and_outcome_text(demo: D.Demo) -> None:
    rows = D.campaign_rows(demo)
    assert [r.campaign.campaign_id for r in rows] == [c.campaign_id for c in demo.world.campaigns]
    for row in rows:
        for arm in D.ARMS:
            text = D.outcome_text(row, arm)
            outcome = row.arms[arm].outcome
            assert text.startswith({"before": "✓", "at": "●", "missed": "✗"}[outcome])


def test_analyst_queue_holds_every_flagged_case_once(demo: D.Demo) -> None:
    for run in demo.runs.values():
        queue = D.analyst_queue(run)
        flagged = {d["case_id"] for d in run.decisions if d["action"] in D.FLAGS}
        assert {i.case_id for i in queue} == flagged
        assert [i.first_flag for i in queue] == sorted(i.first_flag for i in queue)
        for item in queue:
            assert run.decision_by_event[item.first_flag_event]["action"] in D.FLAGS
            assert item.status in D.FLAGS
            assert item.opened <= item.first_flag
            truth = D.queue_truth(demo, run, item.case_id)
            assert truth == "genuine customer" or truth.startswith("attack: W")


def test_activity_feed_is_in_time_order_and_names_the_memory_difference(demo: D.Demo) -> None:
    for arm in D.ARMS:
        items = D.activity_feed(demo, arm)
        assert [a.ts for a in items] == sorted(a.ts for a in items)
        analyst = [a for a in items if a.kind == "analyst"]
        assert len(analyst) == len(demo.world.feed)
        assert all(a.ts < demo.world.holdout_start for a in items)
    off = [a for a in D.activity_feed(demo, D.OFF) if a.kind == "analyst"]
    assert all("nowhere to keep it" in a.detail for a in off)
    assert not [a for a in D.activity_feed(demo, D.OFF) if a.kind == "memory"]
    on = [a for a in D.activity_feed(demo, D.ON) if a.kind == "analyst"]
    assert all("kept as pattern-" in a.detail for a in on)


def test_learning_counts_patterns_writes_and_verification(demo: D.Demo) -> None:
    learned = D.learning(demo, D.ON)
    run = demo.runs[D.ON]
    assert [p.pattern_id for p in learned.patterns] == sorted(run.pattern_feed)
    uses = [u for t in run.traces for u in t["memories_used"] if u["pack"] == "patterns"]
    assert learned.candidates_verified + learned.candidates_rejected == len(uses)
    assert sum(learned.writes_by_channel.values()) == len(run.memory_writes)
    counts = [(p.signals_written, p.patterns_learned, p.patterns_counted) for p in learned.timeline]
    for before, after in itertools.pairwise(counts):
        assert all(a >= b for a, b in zip(after, before, strict=True))
    assert counts[-1][1] == len(learned.patterns)
    nothing = D.learning(demo, D.OFF)
    assert not nothing.patterns
    assert not any(nothing.writes_by_channel.values())


# ----- formatting --------------------------------------------------------------------------------


def test_durations_and_times_for_people() -> None:
    assert D.fmt_minutes(58.9) == "59 min"
    assert D.fmt_minutes(125) == "2 h 5 min"
    assert D.fmt_minutes(120) == "2 h"
    assert D.fmt_minutes(60 * 24 + 60 * 3) == "1 day 3 h"
    assert D.fmt_minutes(60 * 48) == "2 days"
    assert D.fmt_ts(datetime(2026, 11, 17, 14, 57, tzinfo=UTC)) == "Tue 17 Nov 14:57"
    assert D.plural(1, "case") == "1 case"
    assert D.plural(3, "case") == "3 cases"


def test_describe_event_uses_safe_fields_only() -> None:
    base = {
        "ua_family": "Chrome",
        "os": "Linux",
        "geo_city": "Brno",
        "geo_country": "CZ",
        "asn_type": "hosting",
    }
    login = {
        **base,
        "channel": "login",
        "event_type": "login",
        "payload": {"result": "fail_mfa", "auth_method": "password+push", "mfa_prompts_count": 6},
    }
    assert D.describe_event(login) == (
        "Login failed: second factor · password+push · Chrome on Linux · 6 push prompts · Brno, CZ (hosting)"
    )
    device = {
        **base,
        "channel": "device",
        "event_type": "mfa_enroll",
        "payload": {"action": "mfa_enroll", "initiated_via": "support"},
    }
    assert D.describe_event(device) == "Second factor enrolled (via support) · Chrome on Linux"
    transfer = {
        **base,
        "channel": "transaction",
        "event_type": "instant_transfer",
        "payload": {"amount_eur": 1754.67, "payee_id": "py-1", "payee_is_new": False},
    }
    assert D.describe_event(transfer) == "Instant transfer €1,754.67 to py-1"
    support = {
        **base,
        "channel": "support",
        "event_type": "support_contact",
        "payload": {
            "medium": "phone",
            "intent": "mfa_reset",
            "kba_passed": False,
            "transcript": ["Caller says the secret is 1234"],
        },
    }
    text = D.describe_event(support)
    assert text == "Support phone: mfa reset · security questions failed"
    assert "secret" not in text


def test_the_data_layer_imports_no_ui_library() -> None:
    code = (
        "import sys, rta.ui.data, rta.ui.runs; "
        "bad = [m for m in ('streamlit', 'plotly') if m in sys.modules]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603


# ----- rta demo ------------------------------------------------------------------------------------


def test_demo_prepare_only_needs_no_streamlit(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    runs = tmp_path / "runs"
    assert main(["demo", "--prepare-only", "--runs", str(runs)]) == 0
    assert "replayed off, patterns" in capsys.readouterr().out
    assert main(["demo", "--prepare-only", "--runs", str(runs)]) == 0
    assert "both replays are current" in capsys.readouterr().out


@pytest.mark.parametrize("seed", ["0", "1", "2", "21", "120", "x"])
def test_demo_refuses_worlds_other_than_development(seed: str) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["demo", "--prepare-only", "--seed", seed])
    assert exc.value.code == 2


def test_demo_launches_streamlit_without_usage_statistics(
    runs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util

    calls = []
    monkeypatch.setattr(subprocess, "call", lambda command: calls.append(command) or 0)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    assert main(["demo", "--runs", str(runs), "--seed", str(SEED), "--no-browser", "--port", "9001"]) == 0
    (command,) = calls
    assert command[:3] == [sys.executable, "-m", "streamlit"]
    assert Path(command[4]).name == "app.py"
    assert Path(command[4]).is_file()
    flags = dict(zip(command[5::2], command[6::2], strict=False))
    assert flags["--browser.gatherUsageStats"] == "false"
    assert flags["--server.headless"] == "true"
    assert flags["--server.port"] == "9001"
    assert command[-4:] == ["--runs", str(runs.resolve()), "--seed", str(SEED)]


def test_demo_explains_how_to_get_the_ui_extra(
    runs: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    assert main(["demo", "--runs", str(runs)]) == 2
    assert "uv run --extra ui rta demo" in capsys.readouterr().out


# ----- the app (ui extra only) ---------------------------------------------------------------------


def test_the_app_renders_every_tab_without_wave_3(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    app = Path(D.__file__).with_name("app.py")
    monkeypatch.setattr(sys, "argv", ["app.py", "--runs", str(runs), "--seed", str(SEED)])
    at = AppTest.from_file(str(app), default_timeout=120)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error
    assert len(at.tabs) == 5
    labels = [m.label for m in at.metric]
    assert "Wave 2 caught early" in labels
    assert "Genuine customers flagged" in labels
    show = D.pick_showcase(D.load_demo(runs, SEED))
    assert show is not None
    assert any(m.label == f"{show.campaign.campaign_id} flagged earlier" for m in at.metric)
    # Interact: the evaluator's verdict in the queue, another campaign on the timeline.
    at.toggle[0].set_value(True).run()
    at.selectbox(key="campaign").select_index(0).run()
    assert not at.exception, [e.value for e in at.exception]
    shown = [e.value for e in (*at.markdown, *at.caption, *at.info, *at.metric, *at.subheader)]
    text = repr(shown) + "".join(df.value.to_string() for df in at.dataframe)
    assert "W3-" not in text
    assert "Wave 3 is held out" in at.info[0].value
