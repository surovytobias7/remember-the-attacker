"""Trace walkthroughs (``rta walkthrough``) rendered from small replays of development world 100."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import re
from pathlib import Path

import pytest

from rta.cli import main
from rta.config import MekoMode, Settings
from rta.detect import walkthrough as W
from rta.detect.run import run_world

SEED = 100
ARMS = {
    "on": {"memory": "patterns"},
    "off": {"memory": "off"},
    "governed": {"memory": "patterns", "poisoning": "governed"},
    "naive": {"memory": "patterns", "poisoning": "naive"},
}
# Words that only the evaluator's view may use: they speak of labels.
LABEL_WORDS = (
    "attack", "attacker", "benign", "genuine", "campaign", "wave", "playbook", "victim", "crew",
    "ring", "label", "labelled", "ground truth", "false positive", "injected", "injection",
    "poisoning", "canary", "claim", "look-alike", "lookalike", "completion", "harm", "showcase",
)  # fmt: skip


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out = tmp_path_factory.mktemp("walkthrough-runs")
    settings = Settings.model_construct(meko_mode=MekoMode.FAKE)  # FakeMeko, no settings file
    return {
        name: Path(asyncio.run(run_world(SEED, out, settings=settings, **kwargs))["directory"])
        for name, kwargs in ARMS.items()
    }


@pytest.fixture(scope="module")
def loaded(runs: dict[str, Path]) -> dict[str, W.Run]:
    return {name: W.load_run(path) for name, path in runs.items()}


@pytest.fixture(scope="module")
def document(loaded: dict[str, W.Run]) -> str:
    runs = list(loaded.values())
    return W.render(runs, W.pick_showcase(runs))


def _label_tokens(world: Path) -> set[str]:
    """Every label value of the world (campaigns of all three waves, crews, rings, playbooks,
    look-alike types), as whole words."""
    tokens: set[str] = set()
    for c in json.loads((world / "campaigns.json").read_text("utf-8")):
        tokens |= {c["campaign_id"], c["crew"], c["playbook"]}
        if c["ring_id"]:
            tokens.add(c["ring_id"])
    for line in (world / "labels.jsonl").read_text("utf-8").splitlines():
        row = json.loads(line)
        if row["benign_lookalike_type"]:
            tokens.add(row["benign_lookalike_type"])
    tokens |= set(W.PLAYBOOKS.values())
    return tokens


def test_showcase_picks_the_three_kinds(loaded: dict[str, W.Run]) -> None:
    picks = W.pick_showcase(list(loaded.values()))
    assert [p.kind for p in picks] == ["recall", "false_positive", "poisoning"]
    recall, fp, poison = picks
    assert recall.campaign is not None
    assert recall.campaign.wave == 2
    assert recall.run.run_id == loaded["on"].run_id
    assert recall.compare is loaded["off"]
    assert fp.case_id != recall.case_id
    fp_account = fp.run.case_decisions(str(fp.case_id))[0]["account_id"]
    assert fp_account not in W._attack_accounts(fp.run)
    assert poison.run is loaded["governed"]
    assert poison.compare is loaded["naive"]
    assert poison.contact_id in loaded["governed"].injected


def test_without_poisoning_runs_the_third_is_cross_channel(loaded: dict[str, W.Run]) -> None:
    picks = W.pick_showcase([loaded["on"], loaded["off"]])
    assert [p.kind for p in picks] == ["recall", "false_positive", "cross_channel"]
    assert len({p.case_id for p in picks}) == 3


def test_structure_of_each_walkthrough(document: str) -> None:
    sections = re.split(r"^## ", document, flags=re.MULTILINE)[1:]
    assert len(sections) == 3
    for section in sections:
        detector, evaluator = section.split(W.EVALUATOR_HEADING)
        assert W.DETECTOR_HEADING in detector
        assert "Why this case:" in evaluator
        for part in (
            "**Channel agents' observations**",
            "**Exact entity links**",
            "**Meko reads**",
            "**Memories written**",
            "**Decision**",
            "**Meko decision trace**",
            "- Conversation turn: `",
            "| Time (UTC) | Event |",
        ):
            assert part in detector, part
        assert '`memory_search` in the signals datapack, query: "' in detector
        assert '`context_search` in the patterns datapack, query: "' in detector
        assert "- Guard: " in detector
        # Updates are numbered in time order.
        times = re.findall(r"^#### Update \d+: ev-\d+ at (\S+ \S+) UTC", detector, flags=re.MULTILINE)
        assert times
        assert times == sorted(times)
    first = sections[0]
    assert "Confirmed indicator of pattern-" in first or "accepted: the case follows" in first
    assert "`device_reuse`: device `fp-" in first
    assert "Support contact turn" in sections[2]
    assert "Without governance" in sections[2]


def test_no_label_in_the_detector_view(document: str, runs: dict[str, Path]) -> None:
    parts = W.detector_parts(document)
    assert len(parts) == 3
    tokens = _label_tokens(runs["on"] / "world")
    for part in parts:
        # A run id names the arm's own configuration (memory mode, poisoning arm), not a label.
        part = re.sub(r"`seed-\d+-memory-[a-z0-9-]+`", "`run`", part)
        lowered = part.lower()
        for word in LABEL_WORDS:
            assert not re.search(rf"\b{re.escape(word)}", lowered), word
        for token in tokens:
            assert not re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", part), token
    assert all(W.EVALUATOR_HEADING not in part for part in parts)
    assert re.search(r"\bW[12]-\d\d\b", document)  # the evaluator's views do name campaigns


def test_queries_match_the_pipelines_window(loaded: dict[str, W.Run]) -> None:
    """With rules agents, each observation's signals are its channel's window signals, so the
    window the module re-derives must be exactly their union, at every update."""
    run = loaded["on"]
    derived = W.derive(run)
    for trace in run.traces:
        names = {s for o in trace["observations"] for s in o["signals"]}
        assert set(derived.window[trace["event_id"]]) == names


def test_links_and_signals_agree_with_the_features(loaded: dict[str, W.Run]) -> None:
    # derive() raises when the link index and the features disagree on any event.
    derived = W.derive(loaded["governed"])
    reused = [i for i, links in derived.links.items() if links]
    assert reused
    for event_id in reused:
        kinds = [W.REUSE_SIGNALS[link.kind] for link in derived.links[event_id]]
        assert [s for s in derived.signals[event_id] if s.endswith("_reuse")] == kinds


def test_deterministic_and_wave_3_held_out(loaded: dict[str, W.Run], document: str) -> None:
    runs = list(loaded.values())
    assert W.render(runs, W.pick_showcase(runs)) == document
    run = loaded["on"]
    assert all(
        W._ts(e["ts"]) < W.holdout_start(W._ts("2026-11-02T00:00:00Z")) for e in run.event_by_id.values()
    )
    assert {c.wave for c in run.campaigns} <= {1, 2}


def test_explicit_case_and_errors(loaded: dict[str, W.Run]) -> None:
    runs = [loaded["on"], loaded["off"]]
    case_id = loaded["off"].traces[0]["case_id"]
    picks = W.pick_cases(runs, [case_id, f"{loaded['off'].run_id}:{case_id}"])
    assert [p.run.run_id for p in picks] == [loaded["on"].run_id, loaded["off"].run_id]
    text = W.render(runs, picks)
    assert "none: memory is off in this run, so no Meko call is made." in text
    assert "Conversation turn: none (memory is off)." in text
    with pytest.raises(W.WalkthroughError):
        W.pick_cases(runs, ["case-9999"])
    with pytest.raises(W.WalkthroughError):
        W.pick_cases(runs, ["seed-0-nothing:case-0001"])


def test_cli_writes_the_file(
    runs: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "walk.md"
    assert main(["walkthrough", str(runs["on"]), str(runs["off"]), "--out", str(out)]) == 0
    assert "3 walkthroughs written" in capsys.readouterr().out
    assert out.read_text("utf-8").startswith(f"# Trace walkthroughs: world {SEED}")
    assert main(["walkthrough", str(tmp_path)]) == 2
    assert "not a run output directory" in capsys.readouterr().out


def test_run_without_world_needs_world(runs: dict[str, Path], tmp_path: Path) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()
    for name in ("summary.json", "decisions.jsonl", "trace.jsonl"):
        (bare / name).write_bytes((runs["on"] / name).read_bytes())
    with pytest.raises(W.WalkthroughError, match="--world"):
        W.load_run(bare)
    assert W.load_run(bare, runs["on"] / "world").run_id == W.load_run(runs["on"]).run_id


def test_timeline_holds_only_the_case_accounts_events(loaded: dict[str, W.Run]) -> None:
    run = loaded["on"]
    cases = sorted({d["case_id"] for d in run.decisions if d["case_id"]})
    corroborated = 0
    for case_id in cases:
        account = run.case_decisions(case_id)[0]["account_id"]
        before, events = W.timeline_ids(run, case_id)
        assert {run.event_by_id[i]["account_id"] for i in (*before, *events)} == {account}
        traces = [run.trace_by_event[i] for i in events if i in run.trace_by_event]
        corroborated += any(t.get("corroboration") for t in traces)
    assert corroborated  # world 100 has corroborated cases, whose evidence names other accounts
    case_id = next(
        t["case_id"]
        for t in run.traces
        if t.get("corroboration")
        and any(run.event_by_id[i]["account_id"] != run.event_by_id[t["event_id"]]["account_id"]
                for i in t["corroboration"]["evidence_ids"])
    )  # fmt: skip
    text = W.render([run], W.pick_cases([run], [case_id]))
    assert "another account's case)" in text


def test_aggregates_respect_the_wave_3_cut(loaded: dict[str, W.Run], runs: dict[str, Path]) -> None:
    run = loaded["governed"]
    summary = json.loads((runs["governed"] / "summary.json").read_text("utf-8"))["stats"]["poisoning"]
    shown = sum(1 for e in run.event_by_id.values() if e["channel"] == "support")
    assert run.contact_turns == shown < summary["contact_turns_logged"]
    for key, actions in run.targeted.items():
        assert sum(actions.values()) <= sum(summary["targeted_actions"][key].values())
    assert run.targeted != summary["targeted_actions"]


def test_recall_pick_when_memory_off_never_flags(loaded: dict[str, W.Run]) -> None:
    off = loaded["off"]
    quiet = [{**d, "action": "allow"} for d in off.decisions]
    never = dataclasses.replace(off, decisions=quiet, decision_by_event={d["event_id"]: d for d in quiet})
    pick = W.pick_recall(loaded["on"], never)
    assert pick is not None
    assert pick.why.endswith("the arm without memory never flagged it.")
    assert "events before the arm without memory" not in pick.why


def test_queries_are_the_ones_sent_to_meko(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, loaded: dict[str, W.Run]
) -> None:
    """The re-derived queries equal, in order, the queries the replay sent to (Fake)Meko."""
    from rta.memory.gateway import MemoryGateway

    sent: list[str] = []
    original = MemoryGateway.recall_behavior

    async def spy(self: MemoryGateway, query: str, limit: int = 5):  # type: ignore[no-untyped-def]
        sent.append(query)
        return await original(self, query, limit)

    monkeypatch.setattr(MemoryGateway, "recall_behavior", spy)
    settings = Settings.model_construct(meko_mode=MekoMode.FAKE)
    directory = Path(
        asyncio.run(run_world(SEED, tmp_path, settings=settings, memory="patterns"))["directory"]
    )
    run = W.load_run(directory)
    derived = W.derive(run)
    rendered = [
        W.behaviour(derived.window[t["event_id"]]) for t in run.traces if derived.window[t["event_id"]]
    ]
    # The run's searches after the wave-3 cut are not shown; the shown ones come first, in order.
    assert rendered == sent[: len(rendered)]
    assert len(rendered) < len(sent)


def test_recall_pick_without_memory_off_claims_no_lead(loaded: dict[str, W.Run]) -> None:
    pick = W.pick_recall(loaded["on"], None)
    assert pick is not None
    assert "caught earlier" not in pick.why
    assert "no memory-off run given" in pick.why
    with_off = W.pick_recall(loaded["on"], loaded["off"])
    assert with_off is not None
    assert "caught earlier" in with_off.why


def test_model_run_summary_without_outcomes(runs: dict[str, Path], tmp_path: Path) -> None:
    """A model run's summary (``shown_score``) has no outcomes and the run writes no world: they are
    scored from the decisions, exactly as ``run_world``'s summary has them."""
    model = tmp_path / "model"
    model.mkdir()
    for name in ("decisions.jsonl", "trace.jsonl"):
        (model / name).write_bytes((runs["on"] / name).read_bytes())
    summary = json.loads((runs["on"] / "summary.json").read_text("utf-8"))
    summary["score"] = {k: v for k, v in summary["score"].items() if k != "outcomes"}
    (model / "summary.json").write_text(json.dumps(summary), "utf-8")
    run = W.load_run(model, runs["on"] / "world")
    expected = W.load_run(runs["on"]).outcomes
    assert expected
    assert run.outcomes == expected
