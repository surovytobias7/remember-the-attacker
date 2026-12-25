"""The demo UI's data layer, its run preparation, ``rta demo`` and (with the ui extra) the app.

The data layer is tested on real replays of development world 100 (rules agents, FakeMeko, a few
seconds), so the view models are checked against the files ``rta run`` writes. The app test needs
Streamlit (``uv sync --extra ui``) and is skipped without it: CI's default install runs the rest, and a
later CI step installs the extra and runs this file again with the app test.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import itertools
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from rta.cli import main
from rta.config import MekoMode
from rta.ui import data as D
from rta.ui import runs as R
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


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")


def _rehash(world: Path) -> None:
    """Write the current SHA-256 of each world file into the manifest, as if the generator had
    written the files as they are now."""
    manifest = json.loads((world / "manifest.json").read_text("utf-8"))
    for name in D.WORLD_FILES:
        manifest["sha256"][name] = hashlib.sha256((world / name).read_bytes()).hexdigest()
    (world / "manifest.json").write_text(json.dumps(manifest), "utf-8")


def _copy(runs: Path, target: Path, seed: int = SEED) -> Path:
    """Both arms' replays copied to ``target`` (as world ``seed``'s directories)."""
    for arm in D.ARMS:
        shutil.copytree(D.run_directory(runs, SEED, arm), D.run_directory(target, seed, arm))
    return target


def _with(run: D.Run, *, decisions=None, traces=None, outcomes=None) -> D.Run:
    """``run`` with some decisions, trace lines or outcomes replaced (synthetic cases)."""
    decisions = tuple(run.decisions if decisions is None else decisions)
    traces = tuple(run.traces if traces is None else traces)
    return dataclasses.replace(
        run,
        decisions=decisions,
        decision_by_event={d["event_id"]: d for d in decisions},
        traces=traces,
        trace_by_event={t["event_id"]: t for t in traces},
        outcomes={**run.outcomes, **(outcomes or {})},
    )


# ----- preparing and loading -----------------------------------------------------------------------


def test_prepare_reuses_current_runs_and_leaves_no_partial_replay(runs: Path) -> None:
    assert asyncio.run(prepare(runs, SEED)) == []
    assert all(is_current(runs, SEED, arm) for arm in D.ARMS)
    assert not list(runs.glob(".partial-*"))
    for arm in D.ARMS:
        stamp = json.loads((D.run_directory(runs, SEED, arm) / D.STAMP).read_text("utf-8"))
        assert stamp == D.run_stamp(SEED, arm)
        assert stamp["agents"] == "rules"


def test_a_replay_that_fails_half_way_is_never_published(
    runs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _copy(runs, tmp_path / "runs")
    before = (D.run_directory(target, SEED, D.ON) / "decisions.jsonl").read_bytes()

    async def broken(seed, out, **kwargs):
        made = Path(out) / f"seed-{seed}-memory-{kwargs['memory']}-rules"
        made.mkdir(parents=True)
        (made / "decisions.jsonl").write_text("", "utf-8")
        raise RuntimeError("stopped half-way")

    monkeypatch.setattr(R, "run_world", broken)
    with pytest.raises(RuntimeError, match="half-way"):
        asyncio.run(prepare(target, SEED, refresh=True))
    assert not list(target.glob(".partial-*"))
    assert (D.run_directory(target, SEED, D.ON) / "decisions.jsonl").read_bytes() == before
    D.load_demo(target, SEED)  # the earlier, complete replays still load


def test_the_previous_replay_stays_until_its_replacement_is_in_place(
    runs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _copy(runs, tmp_path / "runs")
    final = D.run_directory(target, SEED, D.OFF)
    before = (final / "decisions.jsonl").read_bytes()
    rename = Path.rename

    def failing(self: Path, to: Path) -> Path:
        if Path(to) == final and not self.name.startswith(".previous-"):
            raise OSError("cannot move the new replay into place")
        return rename(self, to)

    monkeypatch.setattr(Path, "rename", failing)
    with pytest.raises(OSError, match="into place"):
        asyncio.run(R.replay(target, SEED, D.OFF))
    monkeypatch.undo()
    assert (final / "decisions.jsonl").read_bytes() == before
    assert sorted(p.name for p in target.iterdir()) == sorted(
        D.run_directory(target, SEED, arm).name for arm in D.ARMS
    )
    assert is_current(target, SEED, D.OFF)


def test_the_demo_never_replaces_a_directory_it_did_not_make(tmp_path: Path) -> None:
    # An `rta run` replay of the same world sits beside the demo's under its own name.
    other = tmp_path / D.replay_name(SEED, D.OFF)
    other.mkdir()
    (other / "decisions.jsonl").write_text("mine\n", "utf-8")
    assert D.run_directory(tmp_path, SEED, D.OFF) != other
    # A directory under the demo's name without a demo stamp is refused, not deleted.
    foreign = D.run_directory(tmp_path, SEED, D.OFF)
    foreign.mkdir()
    (foreign / "notes.txt").write_text("keep me\n", "utf-8")
    with pytest.raises(D.DemoDataError, match="not a demo replay"):
        asyncio.run(prepare(tmp_path, SEED))
    assert (foreign / "notes.txt").read_text("utf-8") == "keep me\n"
    assert (other / "decisions.jsonl").read_text("utf-8") == "mine\n"
    assert main(["demo", "--prepare-only", "--seed", str(SEED), "--runs", str(tmp_path)]) == 2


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
    assert not is_current(tmp_path, SEED, D.ON)
    with pytest.raises(D.DemoDataError, match="refresh"):
        D.load_demo(tmp_path, SEED)
    assert asyncio.run(prepare(tmp_path, SEED)) == [D.ON]  # only the stale arm runs again
    (D.run_directory(tmp_path, SEED, D.OFF) / "summary.json").unlink()
    assert not is_current(tmp_path, SEED, D.OFF)
    with pytest.raises(D.DemoDataError, match="no complete off run"):
        D.load_demo(tmp_path, SEED)


def test_replays_filed_under_another_world_are_refused(runs: Path, tmp_path: Path) -> None:
    # World 100's replays, copied to where world 101's belong.
    target = _copy(runs, tmp_path / "runs", seed=101)
    assert D.stale_reason(D.run_directory(target, 101, D.ON), 101, D.ON) == (
        "the patterns run of world 101 was made by other code or settings"
    )
    with pytest.raises(D.DemoDataError, match="world 101"):
        D.load_demo(target, 101)
    # Even with a matching stamp, the summary and manifest still name world 100.
    for arm in D.ARMS:
        directory = D.run_directory(target, 101, arm)
        (directory / D.STAMP).write_text(json.dumps(D.run_stamp(101, arm)), "utf-8")
        assert (
            D.stale_reason(directory, 101, arm)
            == f"{directory.name} does not hold the {arm} run of world 101"
        )


def test_an_empty_mislabelled_or_differently_made_replay_is_refused(runs: Path, tmp_path: Path) -> None:
    target = _copy(runs, tmp_path / "runs")
    directory = D.run_directory(target, SEED, D.OFF)
    decisions = directory / "decisions.jsonl"
    kept = decisions.read_bytes()
    decisions.write_text("", "utf-8")
    assert D.stale_reason(directory, SEED, D.OFF) == f"the off run of world {SEED} is incomplete"
    decisions.write_bytes(kept)
    assert D.stale_reason(directory, SEED, D.OFF) is None
    # A duplicate decision in place of another keeps the line count but not one decision per event.
    lines = kept.decode("utf-8").splitlines(keepends=True)
    decisions.write_text("".join([lines[1], *lines[1:]]), "utf-8")
    assert D.stale_reason(directory, SEED, D.OFF) == f"the off run of world {SEED} is incomplete"
    decisions.write_bytes(kept)
    # Every decision that called the agents needs its trace line.
    trace = directory / "trace.jsonl"
    traces = trace.read_bytes()
    for broken in ("", "".join(traces.decode("utf-8").splitlines(keepends=True)[1:])):
        trace.write_text(broken, "utf-8")
        assert D.stale_reason(directory, SEED, D.OFF) == f"the off run of world {SEED} is incomplete"
    trace.write_bytes(traces)
    assert D.stale_reason(directory, SEED, D.OFF) is None
    # The off replay is not the patterns replay, whatever directory it sits in.
    assert D.stale_reason(directory, SEED, D.ON) is not None
    stamp = directory / D.STAMP
    stamp.write_text(json.dumps({**D.run_stamp(SEED, D.OFF), "code": "0" * 64}), "utf-8")
    assert "other code" in D.stale_reason(directory, SEED, D.OFF)
    assert asyncio.run(prepare(target, SEED)) == [D.OFF]  # a stale demo replay is replaced
    stamp.unlink()
    assert D.stale_reason(directory, SEED, D.OFF) == f"no complete off run of world {SEED}"


def test_the_code_digest_covers_the_replay_code() -> None:
    root = Path(D.__file__).resolve().parent.parent.parent
    for source in D.REPLAY_SOURCES:
        assert (root / source).exists(), source
    assert D.code_digest() == D.code_digest()
    assert len(D.code_digest()) == 64


def test_runs_of_different_worlds_are_refused(tmp_path: Path) -> None:
    asyncio.run(prepare(tmp_path, SEED))
    # The off replay's world differs in one event, and its manifest hashes it as it now is.
    world = D.run_directory(tmp_path, SEED, D.OFF) / "world"
    events = _jsonl(world / "events.jsonl")
    events[0]["geo_city"] = "Elsewhere"
    _write_jsonl(world / "events.jsonl", events)
    _rehash(world)
    assert D.stale_reason(world.parent, SEED, D.OFF) is None
    with pytest.raises(D.DemoDataError, match="different worlds"):
        D.load_demo(tmp_path, SEED)


@pytest.mark.parametrize("name", D.REPLAY_FILES)
def test_a_replay_missing_any_file_the_loader_reads_is_stale_and_replayed(
    runs: Path, tmp_path: Path, name: str
) -> None:
    target = _copy(runs, tmp_path / "runs")
    (D.run_directory(target, SEED, D.ON) / name).unlink()
    assert D.stale_reason(D.run_directory(target, SEED, D.ON), SEED, D.ON) == (
        f"no complete {D.ON} run of world {SEED}"
    )
    assert not is_current(target, SEED, D.ON)
    with pytest.raises(D.DemoDataError, match=f"no complete {D.ON} run"):
        D.load_demo(target, SEED)
    if name == D.STAMP:  # without its stamp it may not be the demo's: never replaced
        with pytest.raises(D.DemoDataError, match="not a demo replay"):
            asyncio.run(prepare(target, SEED))
        return
    assert asyncio.run(prepare(target, SEED)) == [D.ON]
    assert D.load_demo(target, SEED) == D.load_demo(runs, SEED)


def test_the_check_requires_exactly_the_files_the_loader_reads(
    runs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: set[str] = set()
    root = runs.resolve()
    for method in ("read_text", "read_bytes"):
        original = getattr(Path, method)

        def recording(self, *args, _original=original, **kwargs):
            path = self.resolve()
            if path.is_relative_to(root):
                read.add(path.relative_to(root).as_posix().split("/", 1)[1])
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(Path, method, recording)
    D.load_demo(runs, SEED)
    assert read == set(D.REPLAY_FILES)


@pytest.mark.parametrize("name", D.WORLD_FILES)
def test_a_world_file_that_differs_from_its_manifest_is_stale(runs: Path, tmp_path: Path, name: str) -> None:
    target = _copy(runs, tmp_path / "runs")
    path = D.run_directory(target, SEED, D.ON) / "world" / name
    path.write_bytes(path.read_bytes()[:-2])  # cut short, as by an interrupted copy
    assert D.stale_reason(D.run_directory(target, SEED, D.ON), SEED, D.ON) == (
        f"the {D.ON} run of world {SEED} has world files that differ from its manifest"
    )
    with pytest.raises(D.DemoDataError, match="differ from its manifest"):
        D.load_demo(target, SEED)
    assert asyncio.run(prepare(target, SEED)) == [D.ON]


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
        *(D.analyst_queue(run) for run in demo.runs.values()),
        D.learning(demo),
    ]
    assert "W3-" not in repr(views)
    summary = _summary(runs, D.ON)["score"]
    # The run's own scoring leaves wave 3 out too (rta.detect.score scores waves 1 and 2 only).
    assert not any(k.startswith("W3-") for k in summary["outcomes"])


def _scramble_held_out(runs: Path) -> int:
    """Change every held-out input in both arms' replays: decisions, trace lines, labels and events
    of wave 3 and of every event from the first day of wave 3 on, the wave-3 campaigns, and the
    wave-3 and whole-month figures of the summaries. Returns how many records changed."""
    world = D.run_directory(runs, SEED, D.ON) / "world"
    manifest = json.loads((world / "manifest.json").read_text("utf-8"))
    holdout = D.holdout_start(D.parse_ts(manifest["start"]))
    labels = {r["event_id"]: r for r in _jsonl(world / "labels.jsonl")}
    held = {
        e["event_id"]
        for e in _jsonl(world / "events.jsonl")
        if D.parse_ts(e["ts"]) >= holdout or labels[e["event_id"]]["wave"] == D.HELD_OUT_WAVE
    }
    changed = 0

    def scramble(path: Path, change) -> None:
        nonlocal changed
        rows = _jsonl(path)
        for row in rows:
            if row["event_id"] in held:
                change(row)
                changed += 1
        _write_jsonl(path, rows)

    def decision(d: dict) -> None:
        d.update(score=99, action="block", case_id="case-scrambled", evidence_ids=["ev-scrambled"])

    def trace(t: dict) -> None:
        t.update(score=99, action="block", reasoning="scrambled", memories_written=["mem-scrambled"])
        t["guard"].update(allows_block=True, pattern_matches=[
            {"pattern_id": "pattern-99", "how": "indicator", "evidence_ids": [t["event_id"]]}
        ])  # fmt: skip

    def label(row: dict) -> None:
        row.update(is_attack=not row["is_attack"], campaign_id="W3-99", playbook="A9")

    def event(e: dict) -> None:
        e.update(geo_city="Scrambled", account_id="C9999")

    for arm in D.ARMS:
        directory = D.run_directory(runs, SEED, arm)
        scramble(directory / "decisions.jsonl", decision)
        scramble(directory / "trace.jsonl", trace)
        scramble(directory / "world" / "labels.jsonl", label)
        scramble(directory / "world" / "events.jsonl", event)
        campaigns = json.loads((directory / "world" / "campaigns.json").read_text("utf-8"))
        for c in campaigns:
            if c["wave"] == D.HELD_OUT_WAVE:
                c.update(playbook="A9", crew="X9", victim_account_id="C0001", analyst_confirmed=True)
                c["indicators"] = {"device_fps": ["fp-scrambled"]}
                changed += 1
        (directory / "world" / "campaigns.json").write_text(json.dumps(campaigns), "utf-8")
        summary = json.loads((directory / "summary.json").read_text("utf-8"))
        score = summary["score"]
        for key in score["outcomes"]:
            if key.startswith("W3-"):
                score["outcomes"][key] = "before" if score["outcomes"][key] != "before" else "missed"
                changed += 1
        score["caught_before_by_wave"]["3"] = 99
        score["benign_fp_customers"] += 100
        (directory / "summary.json").write_text(json.dumps(summary), "utf-8")
        _rehash(directory / "world")  # held-out data that a current replay could hold
    return changed


def _views(demo: D.Demo) -> list:
    views: list = [
        demo,
        D.comparison(demo),
        D.campaign_rows(demo),
        D.showcase_candidates(demo),
        D.first_confirmation(demo),
        D.extra_false_alarms(demo),
        *(D.learning(demo, arm) for arm in D.ARMS),
    ]
    for run in demo.runs.values():
        queue = D.analyst_queue(run)
        views += [queue, [D.queue_truth(demo, run, i.case_id) for i in queue]]
        views += [D.why(demo, run.arm, d["event_id"]) for d in run.decisions if d["case_id"]]
    views += [D.timeline(demo, c) for c in demo.world.campaigns]
    return views


def test_held_out_inputs_change_nothing_shown(runs: Path, demo: D.Demo, tmp_path: Path) -> None:
    target = _copy(runs, tmp_path / "runs")
    assert _scramble_held_out(target) > 100
    scrambled = D.load_demo(target, SEED)
    assert scrambled == demo
    assert _views(scrambled) == _views(demo)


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


def test_showcase_ranking_prefers_decisive_then_lead_then_id(demo: D.Demo) -> None:
    candidates = D.showcase_candidates(demo)
    assert candidates
    keys = [(not s.carried, not s.decisive, -s.lead.minutes, s.campaign.campaign_id) for s in candidates]
    assert keys == sorted(keys)
    for s in candidates:
        assert s.decisive == (s.on.outcome == "before" and s.off.outcome != "before")
        assert s.recall.index <= s.flag.index
        assert not s.lead.off_never_flagged
        assert D.lead_text(s.lead) == D.plural(s.lead.steps, "step") + " before memory off"
        assert D.lead_summary(s.lead) == f"{D.fmt_minutes(s.lead.minutes)}, {D.lead_text(s.lead)}"


def test_a_pattern_counted_only_after_the_first_flag_is_no_showcase(demo: D.Demo) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    case = demo.runs[D.ON].decision_by_event[show.flag.event_id]["case_id"]
    # Synthetic: the case counts the pattern only from the update after its first flag on.
    early = set(show.campaign.event_ids[: show.flag.index])
    traces = [
        {**t, "guard": {**t["guard"], "pattern_matches": []}}
        if t["case_id"] == case and t["event_id"] in early
        else t
        for t in demo.runs[D.ON].traces
    ]
    on = _with(demo.runs[D.ON], traces=traces)
    changed = dataclasses.replace(demo, runs={**demo.runs, D.ON: on})
    result = D.arm_on_campaign(on, show.campaign)
    assert result.first_match is not None  # the case still counts it, later
    assert result.first_match.index > result.first_flag.index
    assert show.campaign.campaign_id not in {s.campaign.campaign_id for s in D.showcase_candidates(changed)}


def test_a_baseline_that_never_flags_is_measured_to_the_harm(demo: D.Demo) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    ids = set(show.campaign.event_ids)
    off = demo.runs[D.OFF]
    decisions = [
        {**d, "action": "allow"} if d["event_id"] in ids and d["action"] in D.FLAGS else d
        for d in off.decisions
    ]
    off = _with(off, decisions=decisions, outcomes={show.campaign.campaign_id: "missed"})
    changed = dataclasses.replace(demo, runs={**demo.runs, D.OFF: off})
    gain = D.lead(changed, show.campaign)
    assert gain is not None
    assert gain.off_never_flagged
    harm = show.campaign.event_ids.index(show.campaign.completion_event_id) + 1
    assert gain.steps == harm - show.flag.index
    assert D.lead_text(gain) == D.plural(gain.steps, "step") + " before the harm; memory off never flags it"
    assert D.lead_summary(gain).endswith("before the harm; memory off never flags it")
    picked = next(s for s in D.showcase_candidates(changed) if s.campaign == show.campaign)
    assert picked.decisive
    beats = D.story(changed, picked)
    assert beats[-1].title == f"Flagged {D.fmt_minutes(gain.minutes)} before the harm"
    assert "memory off never flags it" in beats[-1].text


def test_story_tells_the_journey_in_time_order(demo: D.Demo) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    beats = D.story(demo, show)
    assert len(beats) == 4
    assert [b.when for b in beats] == sorted(b.when for b in beats)
    assert show.campaign.campaign_id in beats[2].text
    assert show.pattern_id in beats[2].text
    assert D.fmt_minutes(show.lead.minutes) in beats[3].title


def test_the_story_never_calls_another_crew_the_same_attacker(demo: D.Demo) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    # World 100: W1-04 (crew harbor) and W2-02 (crew static) are two crews of ring R1 that share
    # a device; the arm only knows that the device belongs to the confirmed pattern.
    assert (show.campaign.campaign_id, show.campaign.crew, show.campaign.ring_id) == ("W2-02", "static", "R1")
    assert show.source is not None
    assert (show.source.campaign_id, show.source.crew, show.source.ring_id) == ("W1-04", "harbor", "R1")
    assert show.matched == (("device", "fp-d6c71945d150"),)
    beats = D.story(demo, show)
    wave2 = beats[2]
    assert wave2.title.startswith("Later attack (wave 2) · another crew of the same ring")
    arm_part, evaluator_part = wave2.text.split("Evaluator's view:")
    assert "device fp-d6c71945d150" in arm_part
    assert "pattern-1" in arm_part
    assert "crew" not in arm_part
    assert "ring" not in arm_part
    assert "crew static" in evaluator_part
    assert "crew harbor" in evaluator_part
    assert "ring R1" in evaluator_part
    assert "device fp-d6c71945d150" in evaluator_part
    for beat in beats:
        text = f"{beat.title} {beat.text}".lower()
        assert "same attacker" not in text
        assert "returns" not in text
        assert "remembers this attacker" not in text


def test_the_story_says_how_crews_relate(demo: D.Demo) -> None:
    show = D.pick_showcase(demo)
    assert show is not None
    assert show.source is not None
    same = dataclasses.replace(show.campaign, crew=show.source.crew)
    assert D.crew_relation(same, show.source) == "W2-02 is by crew harbor, the crew of W1-04"
    other = dataclasses.replace(show.campaign, ring_id=None)
    assert D.crew_relation(other, show.source) == "W2-02 is by crew static, not W1-04's crew harbor"
    titles = {
        "same": D.story(demo, dataclasses.replace(show, campaign=same))[2].title,
        "other": D.story(demo, dataclasses.replace(show, campaign=other))[2].title,
        "unknown": D.story(demo, dataclasses.replace(show, source=None))[-2].title,  # no wave-1 beat
    }
    assert titles["same"].startswith("Later attack (wave 2) · the same crew again")
    assert titles["other"].startswith("Later attack (wave 2) · another crew (")
    assert titles["unknown"].startswith("Later attack (wave 2) · one that memory on recognises")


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


def test_why_names_the_playbook_section_of_each_case_update(demo: D.Demo) -> None:
    # The demo's replays carry the opt-in playbook explanation: from the update's own pattern
    # search with memory on (ranked in process where a pattern card took the playbooks' places in the
    # results), ranked in process with memory off. Knowledge-base passages are never listed as
    # memories used.
    for arm, sources in ((D.ON, {"meko", "local"}), (D.OFF, {"local"})):
        views = [D.why(demo, arm, t["event_id"]) for t in demo.runs[arm].traces]
        assert views
        assert {v.playbook.source for v in views if v.playbook is not None} == sources
        assert all(v.playbook is not None for v in views)
        assert sum(v.playbook.source == "local" for v in views) < 0.1 * len(views) or arm == D.OFF  # type: ignore[union-attr]
        assert all(v.playbook.text and v.playbook.title.startswith(v.playbook.playbook_id) for v in views)  # type: ignore[union-attr]
    assert D.playbook_view(None) is None
    assert (
        D.playbook_view({"playbook_id": "PB-GONE", "section": "Signs", "score": 1, "source": "local"}) is None
    )


def test_why_lists_memories_with_their_verdicts_and_writers(demo: D.Demo) -> None:
    uses = [u for t in demo.runs[D.ON].traces for u in D.why(demo, D.ON, t["event_id"]).memories_used]
    assert {u.pack for u in uses} == {"signals", "patterns"}
    signals = [u for u in uses if u.pack == "signals"]
    assert all(u.written_by for u in signals)
    # A recalled signal that code verified is a corroboration (weight 2, never a block alone); every
    # other recalled signal is listed only. World 100 has both.
    assert all(u.verdict.startswith("verified corroboration") for u in signals if u.verified)
    assert all(u.verdict.startswith("listed only") for u in signals if not u.verified)
    assert any(u.verified for u in signals)
    assert any(not u.verified for u in signals)
    assert any(u.verified and u.verdict.startswith("verified") for u in uses)
    assert any(u.verified is False and u.verdict.startswith("rejected") for u in uses)
    off = [D.why(demo, D.OFF, t["event_id"]) for t in demo.runs[D.OFF].traces]
    assert all(not v.memories_used and not v.memories_written and not v.pattern_matches for v in off)


def test_memories_are_shown_accepted_first_then_rejected_then_listed_only(demo: D.Demo) -> None:
    views = [D.why(demo, D.ON, t["event_id"]) for t in demo.runs[D.ON].traces]
    kinds = set()
    for view in views:
        accepted, rejected, listed = D.split_memories(view.memories_used)
        assert sorted((*accepted, *rejected, *listed), key=repr) == sorted(view.memories_used, key=repr)
        assert all(u.verified for u in accepted)
        assert all(u.verdict.startswith("rejected") for u in rejected)
        assert all(u.verdict.startswith("listed only") for u in listed)
        kinds |= {u.pack for u in accepted}
    assert kinds == {"signals", "patterns"}  # an accepted memory of either kind comes first


def test_pattern_matches_say_where_they_were_counted_and_whether_they_score(demo: D.Demo) -> None:
    run = demo.runs[D.ON]
    views = [D.why(demo, D.ON, t["event_id"]) for t in run.traces if t["guard"]["pattern_matches"]]
    fresh = [(v, m) for v in views for m in v.pattern_matches if not m.carried]
    carried = [(v, m) for v in views for m in v.pattern_matches if m.carried]
    assert fresh
    assert carried  # a case keeps its verified matches on later updates
    for view, match in fresh:
        assert match.counted_at == view.event_id
        assert "Counted at this update." in D.match_text(match)
    for view, match in carried:
        first = run.trace_by_event[match.counted_at]
        assert first["case_id"] == view.case_id
        assert run.position[match.counted_at] < run.position[view.event_id]
        assert f"Counted at {match.counted_at} and kept by the case since." in D.match_text(match)
    ties = 0
    for view in views:
        hows = [m.how for m in view.pattern_matches]
        strongest = "indicator" if "indicator" in hows else "behaviour"
        for m in view.pattern_matches:
            # score_case adds one weight per update: indicator if any match is one, else behaviour.
            assert m.scored == (m.how == strongest)
            assert m.alongside == hows.count(m.how) - 1
            if m.scored and m.alongside:
                ties += 1
                assert "the weight counts once per update, however many patterns match" in D.match_text(m)
    assert ties  # world 100 has updates with two indicator matches (W1-05)
    show = D.pick_showcase(demo)
    assert show is not None
    text = D.match_text(D.why(demo, D.ON, show.recall.event_id).pattern_matches[0])
    assert text.startswith(f"{show.pattern_id} (learned from the analyst's {show.feed_id}): ")
    assert text.endswith("It adds the indicator weight to the score, once per update.")


def test_an_upgraded_match_is_counted_from_its_indicator_update() -> None:
    # A behaviour match of pattern-1 at ev-1, replaced by an indicator match of it at ev-2.
    def trace(event_id: str, how: str) -> dict:
        match = {"pattern_id": "pattern-1", "how": how, "evidence_ids": [event_id]}
        return {"case_id": "case-0001", "event_id": event_id, "guard": {"pattern_matches": [match]}}

    traces = [trace("ev-1", "behaviour"), trace("ev-2", "indicator"), trace("ev-3", "indicator")]
    run = SimpleNamespace(traces=traces)
    assert D._first_counted(run, traces[2], "pattern-1", "indicator") == "ev-2"
    assert D._first_counted(run, traces[0], "pattern-1", "behaviour") == "ev-1"


def test_match_text_for_behaviour_and_unscored_matches() -> None:
    match = D.PatternMatchView("pattern-2", "behaviour", (), None, "ev-1", False, False, 0)
    text = D.match_text(match)
    assert text.startswith("pattern-2: behaviour match: a search candidate that code verified")
    assert "ordered steps" in text
    assert "every signal" not in text
    assert text.endswith(
        "An indicator match on this update already sets the pattern weight, so it adds nothing."
    )


@pytest.mark.parametrize(
    ("alongside", "words"), [(1, "1 other indicator match"), (2, "2 other indicator matches")]
)
def test_match_text_counts_the_matches_that_share_the_weight(alongside: int, words: str) -> None:
    match = D.PatternMatchView("pattern-1", "indicator", ("ev-1",), None, "ev-1", False, True, alongside)
    assert f" It and {words} here add one indicator weight" in D.match_text(match)


def test_guard_text_follows_the_guard(demo: D.Demo) -> None:
    for trace in demo.runs[D.ON].traces:
        view = D.why(demo, D.ON, trace["event_id"])
        assert D.guard_text(view).startswith(
            "Block allowed" if view.guard_allows_block else "Block not allowed"
        )
        if view.action == "block":
            assert view.guard_allows_block
        if len(view.pattern_matches) > 1:
            assert f"{len(view.pattern_matches)} verified confirmed-pattern matches" in D.guard_text(view)
        if len(view.independent_channels) >= 2:
            count = len(view.independent_channels)
            assert f"{count} independent channels with risk ≥ 30 (" in D.guard_text(view)


# ----- comparison, queue, feed, learning -----------------------------------------------------------


def test_comparison_matches_the_runs_summaries(demo: D.Demo, runs: Path) -> None:
    result = D.comparison(demo)
    for arm in D.ARMS:
        score = _summary(runs, arm)["score"]
        for wave in D.SHOWN_WAVES:
            w = result[arm].wave(wave)
            assert w.before == score["caught_before_by_wave"][str(wave)]
            assert w.campaigns == score["campaigns_by_wave"][str(wave)] == w.before + w.at + w.missed
    assert [w.wave for w in result[D.ON].waves] == [1, 2]


def test_genuine_customers_are_counted_before_wave_3_only(demo: D.Demo, runs: Path) -> None:
    """An independent count from the raw files: customers who are not victims of a wave-1 or wave-2
    campaign, flagged or stepped up on events before wave 3 that are not labelled as attacks."""
    world = D.run_directory(runs, SEED, D.ON) / "world"
    shown = [c for c in json.loads((world / "campaigns.json").read_text("utf-8")) if c["wave"] in (1, 2)]
    victims = {c["victim_account_id"] for c in shown}
    attacks = {r["event_id"] for r in _jsonl(world / "labels.jsonl") if r["is_attack"]}
    cohort = {a["account_id"] for a in _jsonl(world / "accounts.jsonl")} - victims
    result = D.comparison(demo)
    for arm in D.ARMS:
        own = [
            d
            for d in _jsonl(D.run_directory(runs, SEED, arm) / "decisions.jsonl")
            if D.parse_ts(d["ts"]) < demo.world.holdout_start
            and d["account_id"] in cohort
            and d["event_id"] not in attacks
        ]
        flagged = {d["account_id"] for d in own if d["action"] in ("hold", "block")}
        stepped = {d["account_id"] for d in own if d["action"] == "step_up"}
        r = result[arm]
        assert (r.genuine_flagged, r.genuine_cohort, r.genuine_stepped_up) == (
            len(flagged),
            len(cohort),
            len(stepped),
        )
        assert r.genuine_rate == len(flagged) / len(cohort)
        # Not the summary's whole-month figures, which reach into wave 3.
        assert r.genuine_cohort != _summary(runs, arm)["score"]["benign_cohort"]


def test_campaign_rows_and_outcome_text(demo: D.Demo) -> None:
    rows = D.campaign_rows(demo)
    assert [r.campaign.campaign_id for r in rows] == [c.campaign_id for c in demo.world.campaigns]
    for row in rows:
        for arm in D.ARMS:
            text = D.outcome_text(row, arm)
            outcome = row.arms[arm].outcome
            assert text.startswith({"before": "✓", "at": "●", "missed": "✗"}[outcome])


def test_analyst_queue_holds_every_case_once(demo: D.Demo) -> None:
    for run in demo.runs.values():
        queue = D.analyst_queue(run)
        assert len(queue) == len({i.case_id for i in queue})
        assert {i.case_id for i in queue} == {d["case_id"] for d in run.decisions if d["case_id"]}
        flagged = {d["case_id"] for d in run.decisions if d["action"] in D.FLAGS}
        assert {i.case_id for i in queue if i.flagged} == flagged
        assert len(flagged) < len(queue)  # cases below the cutoff are alerts too
        assert [(i.opened, i.case_id) for i in queue] == sorted((i.opened, i.case_id) for i in queue)
        for item in queue:
            case = [d for d in run.decisions if d["case_id"] == item.case_id]
            focus = run.decision_by_event[item.focus_event]
            assert focus["case_id"] == item.case_id
            assert item.status == max((d["action"] for d in case), key=D.SEVERITY.__getitem__)
            if item.flagged:
                first = next(d for d in case if d["action"] in D.FLAGS)
                assert item.focus_event == first["event_id"]
                assert item.first_flag == D.parse_ts(first["ts"])
                assert item.opened <= item.first_flag
            else:
                assert item.first_flag is None
            truth = D.queue_truth(demo, run, item.case_id)
            assert truth == D.NO_ATTACK_EVENTS or truth.startswith("attack: W")
    # A case of ordinary activity on a victim's account is not called a genuine customer.
    victims = {c.victim for c in demo.world.campaigns}
    run = demo.runs[D.ON]
    plain = [
        i
        for i in D.analyst_queue(run)
        if i.account_id in victims and D.queue_truth(demo, run, i.case_id) == D.NO_ATTACK_EVENTS
    ]
    assert plain
    assert "genuine" not in D.NO_ATTACK_EVENTS


def test_the_queue_starts_with_the_most_severe_case(demo: D.Demo) -> None:
    for run in demo.runs.values():
        opened = D.analyst_queue(run)
        queue = D.most_severe_first(opened)
        assert sorted(queue, key=lambda i: (i.opened, i.case_id)) == opened  # the same cases
        keys = [(D.SEVERITY[i.status], i.peak_score) for i in queue]
        assert keys == sorted(keys, reverse=True)
        assert [i.status for i in queue] != [i.status for i in opened]
        statuses = list(dict.fromkeys(i.status for i in queue))
        assert statuses == [a for a in ("block", "hold", "step_up", "allow") if a in statuses]


def test_learning_counts_patterns_writes_and_verification(demo: D.Demo) -> None:
    learned = D.learning(demo, D.ON)
    run = demo.runs[D.ON]
    assert [p.pattern_id for p in learned.patterns] == sorted(run.pattern_feed)
    uses = [u for t in run.traces for u in t["memories_used"] if u["pack"] == "patterns"]
    assert learned.candidates_verified + learned.candidates_rejected == len(uses)
    assert sum(learned.writes_by_channel.values()) == len(run.memory_writes)
    # Of the signals recalled by other cases, the ones code accepted, by the agent that wrote them.
    signals = [u for t in run.traces for u in t["memories_used"] if u["pack"] == "signals"]
    accepted = [u for u in signals if u["verified"]]
    assert sum(learned.recalls_by_writer.values()) == len(signals)
    assert sum(learned.accepted_by_writer.values()) == len(accepted) > 0
    assert all(learned.accepted_by_writer[c] <= n for c, n in learned.recalls_by_writer.items())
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
    assert f"world {D.DEFAULT_SEED}: replayed off, patterns" in capsys.readouterr().out
    assert main(["demo", "--prepare-only", "--runs", str(runs)]) == 0
    assert "both replays are current" in capsys.readouterr().out


@pytest.mark.parametrize("seed", ["0", "1", "2", "3", "22", "120", "x"])
def test_demo_refuses_worlds_other_than_development(seed: str) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["demo", "--prepare-only", "--seed", seed])
    assert exc.value.code == 2


def test_demo_launches_streamlit_without_usage_statistics(
    runs: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util

    calls = []

    def call(command: list[str]) -> int:
        secrets = Path(command[command.index("--secrets.files") + 1])
        # While the app runs, the secrets path is in a private, empty temporary directory.
        calls.append((command, secrets.parent.is_dir() and not any(secrets.parent.iterdir())))
        return 0

    monkeypatch.setattr(subprocess, "call", call)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    assert main(["demo", "--runs", str(runs), "--seed", str(SEED), "--no-browser", "--port", "9001"]) == 0
    ((command, empty),) = calls
    assert empty
    assert command[:3] == [sys.executable, "-m", "streamlit"]
    assert Path(command[4]).name == "app.py"
    assert Path(command[4]).is_file()
    end = command.index("--")
    flags = dict(zip(command[5:end:2], command[6:end:2], strict=True))
    assert flags["--browser.gatherUsageStats"] == "false"
    assert flags["--server.headless"] == "true"
    assert flags["--client.toolbarMode"] == "minimal"  # no "Deploy" button
    # No pop-up about coding agents over the page. It hides the address too, so the command prints it.
    assert flags["--logger.hideWelcomeMessage"] == "true"
    assert "http://127.0.0.1:9001" in capsys.readouterr().out
    # A first-ever start must not wait in the terminal for an email address (seen on a clean HOME).
    assert flags["--server.showEmailPrompt"] == "false"
    assert flags["--server.port"] == "9001"
    # Loopback only, so Streamlit also never looks up the machine's external address.
    assert flags["--server.address"] == flags["--browser.serverAddress"] == "127.0.0.1"
    # No secrets file is read: the only one named is in a temporary directory removed afterwards.
    secrets = Path(flags["--secrets.files"])
    assert secrets.name == "no-secrets.toml"
    assert not secrets.parent.exists()
    assert runs.resolve() not in secrets.parents
    assert command[end:] == ["--", "--runs", str(runs.resolve()), "--seed", str(SEED)]


def test_the_streamlit_config_reads_no_secrets_and_stays_on_loopback() -> None:
    import tomllib

    root = Path(D.__file__).resolve().parent.parent.parent
    config = tomllib.loads((root / ".streamlit" / "config.toml").read_text("utf-8"))
    assert config["secrets"]["files"] == []
    assert config["server"]["address"] == config["browser"]["serverAddress"] == "127.0.0.1"
    assert config["browser"]["gatherUsageStats"] is False
    assert config["client"]["toolbarMode"] == "minimal"  # no "Deploy" button here either


def test_demo_explains_how_to_get_the_ui_extra(
    runs: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    assert main(["demo", "--runs", str(runs)]) == 2
    assert "uv run --extra ui rta demo" in capsys.readouterr().out


# ----- the app (ui extra only) ---------------------------------------------------------------------


def test_the_hidden_welcome_turns_off_streamlits_pop_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Streamlit's own check, on a machine with a coding agent and a start with a browser: a later version
    that asks another option fails here."""
    pytest.importorskip("streamlit")
    from streamlit import config
    from streamlit.web import skills

    monkeypatch.setattr(skills, "agent_harness_present", lambda: True)
    monkeypatch.setattr(skills, "_nudge_dismissed_marker_path", lambda: tmp_path / "never dismissed")
    # Nor what this machine has installed for its agents.
    monkeypatch.setattr(skills, "detect_installed_skills", lambda app_dir=None: [])
    monkeypatch.setattr(skills, "_install_completeness", lambda app_dir=None: "absent")
    monkeypatch.setattr(skills, "_one_click_install_would_be_refused", lambda app_dir=None: False)
    options = {"server.headless": False, "logger.hideWelcomeMessage": True}
    original = config.get_option
    monkeypatch.setattr(config, "get_option", lambda key: options.get(key, original(key)))
    assert skills.nudge_suppression_reason(str(tmp_path)) == "welcome_hidden"
    options["logger.hideWelcomeMessage"] = False
    assert skills.should_show_skills_nudge(str(tmp_path))  # the pop-up it turns off


def _app(runs: Path, monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    app = Path(D.__file__).with_name("app.py")
    monkeypatch.setattr(sys, "argv", ["app.py", "--runs", str(runs), "--seed", str(SEED)])
    at = AppTest.from_file(str(app), default_timeout=120)
    at.query_params["tab"] = "One attack, step by step"  # with the sidebar's switches
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error
    return at


def _rendered(at) -> dict[str, list[str]]:
    """Everything the app showed: text, fold titles, tables and the Plotly figures' specs."""
    return {
        "text": [str(e.value) for e in (*at.markdown, *at.caption, *at.info, *at.subheader)],
        "folds": [e.label for e in at.expander],
        "metrics": [f"{m.label}|{m.value}|{m.delta}" for m in at.metric],
        "tables": [t.value.to_csv() for t in (*at.dataframe, *at.table)],
        "charts": [chart.proto.spec for chart in at.get("plotly_chart")],
    }


def test_the_app_renders_every_tab_without_wave_3(runs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    at = _app(runs, monkeypatch)
    assert len(at.tabs) == 9
    # The world picker points to the published results instead of showing a reported world.
    assert "docs/results.md" in at.sidebar.selectbox[0].help
    labels = [m.label for m in at.metric]
    assert "Later attacks (wave 2) caught before the harm" in labels
    assert "Genuine customers flagged" in labels
    assert len(at.get("plotly_chart")) >= 3
    # The queue starts with the most severe case, and that one is open below the table.
    first = D.most_severe_first(D.analyst_queue(D.load_demo(runs, SEED).runs[D.ON]))[0]
    assert at.selectbox(key="queue-case").value.case_id == first.case_id
    (table,) = [t.value for t in at.table if "Peak score" in t.value]
    assert next(iter(table["Case"])) == first.case_id
    # Interact: the evaluator's verdict and flagged cases in the queue, another campaign.
    at.toggle(key="queue-truth").set_value(True).run()
    at.toggle(key="queue-flagged").set_value(True).run()
    # The queue's table shortens a long list of signals; the opened case names them all.
    opened = next(
        i for i in D.analyst_queue(D.load_demo(runs, SEED).runs[D.ON]) if len(i.signals) > 2 and i.flagged
    )
    at.selectbox(key="queue-case").set_value(opened).run()
    assert "; ".join(D.signal_phrase(s) for s in opened.signals) in "".join(m.value for m in at.markdown)
    at.selectbox(key="campaign").select_index(0).run()
    assert not at.exception, [e.value for e in at.exception]
    shown = _rendered(at)
    assert "W3-" not in repr(shown)
    intro = next(e for e in at.expander if e.label == "What am I looking at?")
    assert "**Wave 3 is held out" in intro.markdown[0].value
    # The first screen: what the page is stays in sight, and the longer explanation is folded.
    assert "One chosen example, not a result" in at.main.caption[0].value
    assert not next(e for e in at.expander if e.label == "What am I looking at?").proto.expanded


def test_held_out_inputs_change_nothing_the_app_shows(
    runs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _copy(runs, tmp_path / "runs")
    _scramble_held_out(target)
    shown = []
    for directory in (runs, target):
        at = _app(directory, monkeypatch)
        at.toggle(key="queue-truth").set_value(True).run()
        shown.append(_rendered(at))
    assert shown[0]["charts"]
    assert shown[0] == shown[1]
