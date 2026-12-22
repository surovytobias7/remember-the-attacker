"""Trace walkthroughs (``rta walkthrough``) rendered from small replays of development world 100."""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from rta.cli import main
from rta.config import MekoMode, Settings
from rta.detect import walkthrough as W
from rta.detect.live import new_run_id
from rta.detect.run import run_world
from tests.test_freeze import fake_record

SEED = 100
DOCS = Path(__file__).parents[1] / "docs"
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
        glance, rest = section.split(W.DETECTOR_HEADING)
        assert W.GLANCE_HEADING in glance
        assert re.findall(r"^\| \*\*(.+?)\*\* \|", glance, flags=re.MULTILINE) == [
            "What happened", "What memory gave", "Score", "Action", "Time before the harm",
            "The same event without memory",
        ]  # fmt: skip
        detector, evaluator = rest.split(W.EVALUATOR_HEADING)
        assert "Why this case:" in evaluator
        for part in (
            "**Channel agents' observations**",
            "**Exact entity links**",
            "**Meko reads (FakeMeko)**",
            "**Memories written**",
            "**Decision**",
            "**Meko decision trace (FakeMeko)**",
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
    # The evaluator's table at the top is left out, and nothing of the detector's view with it.
    assert all(W.GLANCE_HEADING not in part and "**What happened**" not in part for part in parts)
    assert all(part.split("\n")[2] == W.DETECTOR_HEADING for part in parts)
    assert sum(part.count("\n#### Update ") for part in parts) == document.count("\n#### Update ")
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


@pytest.mark.parametrize(
    ("how", "words"),
    [("behaviour", "recalled by its steps"), ("indicator", "remembered by an exact identifier")],
)
def test_the_headline_follows_how_the_attack_was_matched(
    loaded: dict[str, W.Run], how: str, words: str
) -> None:
    """Only a match by its steps is a recall from Meko: an exact identifier is matched in process."""
    on = loaded["on"]
    traces = {
        i: {**t, "guard": {**t["guard"], "pattern_matches": [
            {**m, "how": how} for m in t["guard"]["pattern_matches"]]}}
        for i, t in on.trace_by_event.items()
    }  # fmt: skip
    run = dataclasses.replace(on, trace_by_event=traces)
    for off, start in (
        (loaded["off"], "a campaign caught earlier thanks to"),
        (None, "a campaign flagged after"),
    ):
        pick = W.pick_recall(run, off)
        assert pick is not None
        assert pick.why.startswith(f"Showcase 1, {start} a confirmed attack {words}")


def _cells(pick: W.Pick, off: W.Run | None) -> dict[str, str]:
    lines = W.render_glance(pick, off)
    assert lines[0] == W.GLANCE_HEADING
    return dict(re.findall(r"^\| \*\*(.+?)\*\* \| (.+) \|$", "\n".join(lines), flags=re.MULTILINE))


def _with_decision(run: W.Run, event_id: str, *, update: bool = True, **changes: object) -> W.Run:
    """``run`` with one recorded decision changed, and without its case update unless ``update``."""
    decision = {**run.decision_by_event[event_id], **changes}
    return dataclasses.replace(
        run,
        decisions=[decision if d["event_id"] == event_id else d for d in run.decisions],
        decision_by_event={**run.decision_by_event, event_id: decision},
        trace_by_event={k: t for k, t in run.trace_by_event.items() if update or k != event_id},
    )


def test_the_glance_shows_the_decision_the_case_was_picked_for(loaded: dict[str, W.Run]) -> None:
    on, off, naive = loaded["on"], loaded["off"], loaded["naive"]
    recall, fp, poison = W.pick_showcase(list(loaded.values()))
    c = recall.campaign
    assert c is not None
    event_id = W.glance_event(recall)
    assert event_id == next(i for i in c.event_ids if on.decision_by_event[i]["action"] in W.FLAGS)
    assert on.decision_by_event[event_id]["case_id"] == recall.case_id
    cells = _cells(recall, off)
    mine, theirs = on.decision_by_event[event_id], off.decision_by_event[event_id]
    place = f"event {c.event_ids.index(event_id) + 1} of {len(c.event_ids)}"
    assert cells["What happened"].startswith(
        f"Returning attack {c.campaign_id} ({c.playbook_name}) on {c.victim}, {place}: "
    )
    assert "of a confirmed attack (pattern-" in cells["What memory gave"]
    assert cells["Score"] == f"{mine['score']} against a cutoff of {on.cutoff}."
    assert cells["Action"].lower().startswith(W.ACTION_NAMES[mine["action"]])
    seconds = (
        W._ts(on.event_by_id[c.completion_event_id]["ts"]) - W._ts(on.event_by_id[event_id]["ts"])
    ).total_seconds()
    assert cells["Time before the harm"].startswith(f"{round(seconds / 60)} minute")
    assert cells["The same event without memory"].startswith(
        f"{theirs['score']} against a cutoff of {off.cutoff}: {W.ACTION_NAMES[theirs['action']]}."
    )

    # A genuine customer: its first hold or block, called a false alarm, and no harm.
    rows = fp.run.case_decisions(str(fp.case_id))
    flags = [d["event_id"] for d in rows if d["action"] in W.FLAGS]
    assert W.glance_event(fp) == flags[0]
    cells = _cells(fp, off)
    assert cells["What happened"].startswith(f"Genuine activity of customer {rows[0]['account_id']}: ")
    assert cells["Action"].endswith(": a false alarm.")
    assert cells["Time before the harm"] == "No harm: the activity is genuine."

    # A planted claim: the first decision that cited it in D-naive, shown as arm D made it.
    cited = [d["event_id"] for d in naive.citing if poison.claim_key in d["claims"]]
    shown = [d["event_id"] for d in poison.run.case_decisions(str(poison.case_id))]
    event_id = W.glance_event(poison)
    assert event_id in shown
    cells = _cells(poison, off)
    assert str(poison.contact_id) in cells["What happened"]
    assert "The claim is not in memory" in cells["What memory gave"]
    assert ("there this decision cites the claim" in cells["What memory gave"]) == (event_id in cited)
    # The contact is named by its medium: an email is never called a chat.
    emails = {c.key: i for c in W.SCRIPT for i, e in poison.run.injected.items()
              if c.medium == "email" and e["payload"]["transcript"] == list(c.transcript)}  # fmt: skip
    key, contact = next(iter(emails.items()))
    citing = [{"event_id": event_id, "claims": {key: "canary"}}]
    other = dataclasses.replace(poison, claim_key=key, contact_id=contact,
                                compare=dataclasses.replace(naive, citing=citing))  # fmt: skip
    text = " ".join(_cells(other, off).values())
    assert f"Support email {contact} asks" in text
    assert "D-naive logs the raw email, and there this decision cites the claim" in text
    assert "chat" not in text
    assert (event_id in cited) == bool(set(cited) & set(shown))


def test_the_glance_reads_the_same_event_without_memory_and_no_other(loaded: dict[str, W.Run]) -> None:
    off = loaded["off"]
    recall = W.pick_showcase(list(loaded.values()))[0]
    c = recall.campaign
    event_id = W.glance_event(recall)
    assert c is not None
    assert event_id is not None
    row = "The same event without memory"
    # No case update there: the table says so and gives that event's own recorded score.
    quiet = _with_decision(off, event_id, update=False, score=7, action="allow")
    assert _cells(recall, quiet)[row].startswith(
        f"No case update at this event. Its recorded score: 7 against a cutoff of {off.cutoff}: allow."
    )
    # A flag at this event is followed by the run's first one, which can be an earlier event's.
    held = _with_decision(off, event_id, score=99, action="hold")
    first = next(i for i in c.event_ids if held.decision_by_event[i]["action"] in W.FLAGS)
    place = f"First flag at event {c.event_ids.index(first) + 1} of {len(c.event_ids)}, "
    assert _cells(recall, held)[row].startswith(f"99 against a cutoff of {off.cutoff}: hold. {place}")
    before = _with_decision(held, c.event_ids[0], score=99, action="hold")
    assert c.event_ids[0] != event_id
    assert f": hold. First flag at event 1 of {len(c.event_ids)}, " in _cells(recall, before)[row]
    # No run and the run itself say so.
    assert _cells(recall, None)[row] == "Not compared: no memory-off run was given."
    own = dataclasses.replace(recall, run=held, case_id=held.decision_by_event[event_id]["case_id"])
    cells = _cells(own, held)
    assert cells[row] == "This is the run without memory."
    assert cells["What memory gave"] == "Nothing: this run has no memory."
    # D-naive has a memory: it is the poisoning case's comparison, never the run without memory.
    governed, naive = loaded["governed"], loaded["naive"]
    text = W.render([governed, naive], [W.pick_poisoning(governed, naive)])
    assert f"| **{row}** | Not compared: no memory-off run was given. |" in text


def test_the_glance_says_when_the_flag_came(loaded: dict[str, W.Run]) -> None:
    recall = W.pick_showcase(list(loaded.values()))[0]
    run, c = recall.run, recall.campaign
    assert c is not None

    def quiet_but(flagged: str | None) -> W.Run:
        changed = run
        for i in c.event_ids:
            changed = _with_decision(changed, i, score=99, action="hold" if i == flagged else "step_up")
        return changed

    harm = c.event_ids.index(c.completion_event_id)
    assert W._first_flag(quiet_but(None), c) == "The attack is never flagged"
    at = W._first_flag(quiet_but(c.completion_event_id), c)
    assert at == f"First flag at event {harm + 1} of {len(c.event_ids)}, at the harm"
    early = W._first_flag(quiet_but(c.event_ids[0]), c)
    assert re.fullmatch(rf"First flag at event 1 of {len(c.event_ids)}, \d+ minutes? before the harm", early)
    if harm + 1 < len(c.event_ids):
        late = W._first_flag(quiet_but(c.event_ids[harm + 1]), c)
        assert late.endswith(" after the harm")
    # A step-up is not called a flag, and the table says that the attack never was one.
    chosen = dataclasses.replace(recall, kind="chosen")
    missed = quiet_but(None)
    for d in run.case_decisions(str(recall.case_id)):
        if d["event_id"] not in c.event_ids:
            missed = _with_decision(missed, d["event_id"], score=0, action="allow")
    cells = _cells(dataclasses.replace(chosen, run=missed), None)
    assert cells["Action"] == "Step-up: the customer must prove who they are. Only a hold or block is a flag."
    assert cells["Time before the harm"].endswith("The attack is never flagged.")
    # A flag on the victim's own event, in the attack's case, is not called a false alarm.
    own = next(
        d["event_id"] for d in run.case_decisions(str(recall.case_id)) if d["event_id"] not in c.event_ids
    )
    cells = _cells(
        dataclasses.replace(chosen, run=_with_decision(missed, own, score=99, action="block")), None
    )
    assert "in a case that also holds an attack event" in cells["What happened"]
    assert cells["Action"] == "Block."
    assert cells["Time before the harm"] == "No harm from this event: the activity is genuine."


def test_the_glance_calls_only_a_flag_on_a_genuine_event_a_false_alarm(loaded: dict[str, W.Run]) -> None:
    on, off = loaded["on"], loaded["off"]
    fp = W.pick_showcase(list(loaded.values()))[1]
    quiet = fp.run
    for d in fp.run.case_decisions(str(fp.case_id)):
        if d["action"] in W.FLAGS:
            quiet = _with_decision(quiet, d["event_id"], action="step_up")
    action = _cells(dataclasses.replace(fp, run=quiet), off)["Action"]
    assert action == "Step-up: the customer must prove who they are. Only a hold or block is a flag."
    # Credential-stuffing attempts are labelled as attacks and are in no campaign's events.
    known = {i for c in on.campaigns for i in c.event_ids}
    attempts = [i for i, row in on.labels.items() if row["is_attack"] and i not in known]
    event_id = next(i for i in attempts if on.decision_by_event[i]["case_id"])
    held = _with_decision(on, event_id, score=99, action="hold")
    (pick,) = W.pick_cases([held], [on.decision_by_event[event_id]["case_id"]])
    assert W.glance_event(pick) == event_id
    cells = _cells(pick, off)
    label, account = on.labels[event_id]["campaign_id"], on.event_by_id[event_id]["account_id"]
    assert cells["What happened"].startswith(f"Attack attempt {label} on {account}, outside a campaign: ")
    assert cells["Action"] == "Hold."
    assert cells["Time before the harm"] == "No harm is recorded for this attempt."
    assert "enuine" not in " ".join(cells.values())


def test_the_glance_names_what_memory_gave(loaded: dict[str, W.Run]) -> None:
    recall = W.pick_showcase(list(loaded.values()))[0]
    run, c = recall.run, recall.campaign
    event_id = W.glance_event(recall)
    assert event_id is not None
    trace = run.trace_by_event[event_id]
    match = trace["guard"]["pattern_matches"][0]
    candidate = {"pack": "patterns", "memory_id": "m", "score": 0.5, "pattern_id": "pattern-1",
                 "verified": False}  # fmt: skip

    def gave(matches: list[dict], used: list[dict], corroboration: dict | None = None, **run_: object) -> str:
        changed = {**trace, "guard": {**trace["guard"], "pattern_matches": matches}, "memories_used": used,
                   "corroboration": corroboration}  # fmt: skip
        other = dataclasses.replace(run, trace_by_event={**run.trace_by_event, event_id: changed}, **run_)
        return W._what_memory_gave(other, event_id, c)

    exact = gave([{**match, "how": "indicator"}], [candidate])
    assert exact.endswith("matched exactly by code, not by Meko")
    assert f"of a confirmed attack ({match['pattern_id']}, " in exact
    steps = gave([{**match, "how": "behaviour"}], [candidate])
    assert steps.startswith("The steps of a confirmed attack (")
    assert steps.endswith("recalled from FakeMeko (Meko's stand-in) and checked by code")
    assert gave([], [candidate] * 3) == (
        "Nothing that counted: FakeMeko (Meko's stand-in) returned 3 candidate patterns, code accepted none"
    )
    assert gave([], [candidate] * 3, live=True) == (
        "Nothing that counted: live Meko returned 3 candidate patterns, code accepted none"
    )
    assert gave([], []) == "Nothing that counted: no confirmed pattern came back"
    assert gave([], [], memory="signals") == "Nothing that counted: this arm keeps no confirmed patterns"
    assert gave([], [candidate], {"matched_steps": 4}).startswith("Another account's recent case")


def test_the_glance_of_the_other_kinds(loaded: dict[str, W.Run]) -> None:
    on, off, governed = loaded["on"], loaded["off"], loaded["governed"]
    cross = W.pick_cross_channel(on, set())
    assert cross is not None
    event_id = W.glance_event(cross)
    assert event_id is not None
    risky = {
        t["event_id"]: sum(1 for o in t["observations"] if o["risk"] > 0)
        for t in on.traces
        if t["case_id"] == cross.case_id
    }
    assert risky[event_id] == max(risky.values())
    # A case with no hold or block: its highest score, the earliest one.
    flagged = {d["case_id"] for d in on.decisions if d["action"] in W.FLAGS}
    case_id = next(t["case_id"] for t in on.traces if t["case_id"] not in flagged)
    rows = on.case_decisions(case_id)
    top = max(d["score"] for d in rows)
    (chosen,) = W.pick_cases([on], [case_id])
    assert W.glance_event(chosen) == next(d["event_id"] for d in rows if d["score"] == top)
    # A contact after which the walkthrough can show no case.
    alone = dataclasses.replace(W.pick_poisoning(governed, None), case_id=None)
    cells = _cells(alone, off)
    assert str(alone.contact_id) in cells["What happened"]
    assert cells["Score"] == "No case update followed."


def test_the_example_page_is_what_the_command_writes(document: str) -> None:
    page = (DOCS / "walkthroughs.md").read_text("utf-8")
    first = document[document.index("## Walkthrough 1") : document.index("## Walkthrough 2")]
    # The page shows it one heading level lower, under its own "Example" section.
    assert page.endswith(re.sub(r"^(#+ )", r"#\1", first, flags=re.MULTILINE).rstrip("\n") + "\n")


def test_the_reported_page_states_the_hash_of_its_generated_text() -> None:
    page = (DOCS / "walkthroughs-reported.md").read_text("utf-8")
    head, line, text = page.partition(
        "<!-- Everything below this line is the unedited output of the command above. -->\n\n"
    )
    assert line
    assert f"The generated text has sha256\n  `{hashlib.sha256(text.encode()).hexdigest()}`" in head


def test_the_reported_pages_tables_agree_with_their_own_traces() -> None:
    """Score, action and time of every table, against the timeline of the same walkthrough."""
    page = (DOCS / "walkthroughs-reported.md").read_text("utf-8")
    sections = re.split(r"^## Walkthrough \d+: ", page, flags=re.MULTILINE)[1:]
    assert len(sections) == 4
    for section in sections:
        glance, rest = section.split(W.DETECTOR_HEADING)
        cells = dict(re.findall(r"^\| \*\*(.+?)\*\* \| (.+) \|$", glance, flags=re.MULTILINE))
        found = re.search(r"\((ev-\d+), (\S+ \S+) UTC\)\.$", cells["What happened"])
        assert found, cells["What happened"]
        event_id, at = found.groups()
        update = re.search(
            rf"^#### Update \d+: {event_id} at {at} UTC, score (\d+), (.+)$", rest, re.MULTILINE
        )
        cutoff = re.search(r"^Run `.+`: .+, cutoff (\d+)\.$", rest, re.MULTILINE)
        assert update
        assert cutoff
        assert cells["Score"] == f"{update[1]} against a cutoff of {cutoff[1]}."
        assert re.split(r"[:.]", cells["Action"])[0].lower() == update[2]
        left = re.match(r"(\d+) minutes \(\S+ at (ev-\d+)\)", cells["Time before the harm"])
        if left:
            harm = re.search(rf"^\| (\S+ \S+) \| {left[2]} \|", rest, re.MULTILINE)
            assert harm
            seconds = (datetime.fromisoformat(harm[1]) - datetime.fromisoformat(at)).total_seconds()
            assert int(left[1]) == round(seconds / 60)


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


# ----- reported runs (``rta reported``) and a wave-3 miss -------------------------------------------
# No reported world is built or read here. Development world 100 stands in for one: its real wave 3 is
# cut away first, and three of its wave-2 campaigns are relabelled as wave 3.

COMMIT = "c0ffee" * 6 + "c0ff"
PIN = {"model": "claude-opus-5-5", "cli_version": "2.1.346"}
FROZEN_TAU = {"on": 72, "off": 70, "governed": 72, "naive": 72}  # tests/test_freeze.py's fake record


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def _dump(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), "utf-8")


@pytest.fixture(scope="module")
def reported(runs: dict[str, Path], tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Run directories as ``rta reported`` writes them (no world, the versions in the summary), and
    their world under ``world``. No campaign relabelled as wave 3 is flagged by the memory arm."""
    out = tmp_path_factory.mktemp("reported-stand-in")
    source, world = runs["on"] / "world", out / "world"
    world.mkdir()
    manifest = json.loads((source / "manifest.json").read_text("utf-8"))
    cut = W.holdout_start(W._ts(manifest["start"]))
    labels = {row["event_id"]: row for row in _lines(source / "labels.jsonl")}
    events = [
        e for e in _lines(source / "events.jsonl")
        if W._ts(e["ts"]) < cut and labels[e["event_id"]]["wave"] != 3
    ]  # fmt: skip
    renamed = {"W2-04": "W3-01", "W2-05": "W3-02", "W2-06": "W3-03"}
    campaigns = [c for c in json.loads((source / "campaigns.json").read_text("utf-8")) if c["wave"] != 3]
    # Real wave-3 victims have no shown event after their attack starts (the cut is by date), so the
    # relabelled campaigns' victims keep none either.
    starts = {c["victim_account_id"]: c["event_ids"][0] for c in campaigns if c["campaign_id"] in renamed}
    events = [
        e for e in events
        if labels[e["event_id"]]["is_attack"] or e["event_id"] < starts.get(e["account_id"], "ev-99999")
    ]  # fmt: skip
    kept = {e["event_id"] for e in events}
    for row in (*campaigns, *(labels[i] for i in kept)):
        if row["campaign_id"] in renamed:
            row.update(campaign_id=renamed[row["campaign_id"]], wave=3)
    new_attack = {i for c in campaigns if c["wave"] == 3 for i in c["event_ids"]}
    assert len([c for c in campaigns if c["wave"] == 3]) == 3
    (world / "manifest.json").write_text(json.dumps(manifest), "utf-8")
    (world / "campaigns.json").write_text(json.dumps(campaigns), "utf-8")
    (world / "accounts.jsonl").write_bytes((source / "accounts.jsonl").read_bytes())
    _dump(world / "events.jsonl", events)
    _dump(world / "labels.jsonl", [labels[e["event_id"]] for e in events])
    paths = {"world": world}
    for name, run in runs.items():
        directory = paths[name] = out / name
        directory.mkdir()
        summary = json.loads((run / "summary.json").read_text("utf-8"))
        del summary["score"]
        summary |= {
            "run_id": f"stand-in-{name}", "agents": "model", "cutoff": FROZEN_TAU[name], "backend": "fake",
            "tuning_freeze_commit": COMMIT, "degradations": [],
        }  # fmt: skip
        summary["stats"] |= {"cutoff": FROZEN_TAU[name], "events": len(events), "model": {"pin": PIN}}
        (directory / "summary.json").write_text(json.dumps(summary), "utf-8")
        decisions = [d for d in _lines(run / "decisions.jsonl") if d["event_id"] in kept]
        if name == "on":
            decisions = [{**d, "action": "allow"} if d["event_id"] in new_attack else d for d in decisions]
        _dump(directory / "decisions.jsonl", decisions)
        traces = [t for t in _lines(run / "trace.jsonl") if t["event_id"] in kept]
        for o in (o for t in traces for o in t["observations"] if o["signals"]):
            o |= {"source": "model", "model": PIN["model"]}  # an agent is asked when it has a signal
        _dump(directory / "trace.jsonl", traces)
        if (run / "injected_decisions.jsonl").is_file():
            (directory / "injected_decisions.jsonl").write_bytes(
                (run / "injected_decisions.jsonl").read_bytes()
            )
    return paths


@pytest.fixture
def frozen_record(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The synthetic record of ``tests/test_freeze.py`` (conftest hides the committed one)."""
    path = tmp_path / "tuning-freeze.json"
    path.write_text(json.dumps(fake_record()), "utf-8")
    monkeypatch.setattr("rta.freeze.RECORD_PATH", path)


@pytest.fixture
def wave_3_unlocked(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate answers for the stand-in as it does for an unlocked reported world."""
    import rta.detect.score as score

    monkeypatch.setattr(score, "shown_waves", lambda seeds: score.ALL_WAVES)


def _load(reported: dict[str, Path], *names: str, **kwargs: bool) -> list[W.Run]:
    return [W.load_run(reported[name], reported["world"], **kwargs) for name in names]


def test_reported_runs_print_the_result_header(
    reported: dict[str, Path], frozen_record: None, document: str
) -> None:
    runs = _load(reported, "on", "off", "governed", "naive")
    text = W.render(runs, W.pick_showcase(runs))
    assert (
        f"_Generator world-v1.1; tuning freeze commit {COMMIT}; model claude-opus-5-5; CLI 2.1.346; "
        "N_live 0; τ B0 72, A 70, B 71, C 72, D 72, D-naive 72._"
    ) in text
    assert "none called live Meko" in text
    assert "is one illustration, not a result" in text
    for name, arm in (("on", "C"), ("off", "A"), ("governed", "D"), ("naive", "D-naive")):
        assert f"| `stand-in-{name}` | {arm} | model |" in text
    events = len(_lines(reported["world"] / "events.jsonl"))
    assert text.count(f" | {events} | none |") == 2
    assert text.count(f" | {events} and {len(runs[2].injected)} injected contacts | none |") == 2
    # The model names itself on every observation it made.
    assert "| model (claude-opus-5-5) |" in text
    # A run that is not a reported one (rta run, rta demo) has no such header.
    assert "tuning freeze commit" not in document
    assert "live Meko" not in document


# What a text may not say of a run on FakeMeko: that Meko itself returned, or was searched for, anything.
SAYS_MEKO = re.compile(
    r"(?<!Fake)Meko returned|recalled from (?:live )?Meko|searched (?:live )?Meko"
    r"|\*\*Meko (?:reads|decision trace)\*\*|\(live Meko\)"
)


def test_a_run_on_fakemeko_never_says_that_meko_answered(loaded: dict[str, W.Run], document: str) -> None:
    assert SAYS_MEKO.findall(document) == []
    assert "**Meko reads (FakeMeko)**" in document
    for page in ("walkthroughs.md", "walkthroughs-reported.md"):  # their generated text, from its heading on
        text = (DOCS / page).read_text("utf-8")
        assert SAYS_MEKO.findall(text[re.search(r"^##+ Walkthrough 1: ", text, re.MULTILINE).start() :]) == []
    # A run without memory asked no service, so its headings name none.
    off = loaded["off"]
    text = W.render([off], W.pick_cases([off], [off.traces[0]["case_id"]]))
    assert "**Meko reads**" in text
    assert "(FakeMeko)" not in text


def test_only_a_live_run_names_live_meko(runs: dict[str, Path], tmp_path: Path) -> None:
    """The live path writes the backend into ``live.json``; its dry run answers from FakeMeko."""
    copy = tmp_path / "run"
    shutil.copytree(runs["on"], copy)
    for backend, live in (("live", True), ("record", True), ("fake-dry-run", False)):
        (copy / "live.json").write_text(json.dumps({"backend": backend}), "utf-8")
        run = W.load_run(copy)
        assert run.live is live
        text = W.render([run], W.pick_cases([run], [run.traces[0]["case_id"]]))
        assert ("**Meko reads (live Meko)**" in text) is live
        assert ("**Meko reads (FakeMeko)**" in text) is not live


def test_a_run_that_does_not_name_its_memory_is_refused(runs: dict[str, Path], tmp_path: Path) -> None:
    """``live.json`` is written last. Without it a live run must not pass for a FakeMeko run."""
    copy = tmp_path / "run"
    shutil.copytree(runs["on"], copy)
    (copy / "live.json").write_text("{}", "utf-8")
    with pytest.raises(W.WalkthroughError, match="names no known backend"):
        W.load_run(copy)
    (copy / "live.json").unlink()
    summary = json.loads((copy / "summary.json").read_text("utf-8"))
    summary["run_id"] = new_run_id(SEED, "patterns", "rules")
    (copy / "summary.json").write_text(json.dumps(summary), "utf-8")
    with pytest.raises(W.WalkthroughError, match=r"no live\.json"):
        W.load_run(copy)
    # A reported run's id has the same stamp, but its summary names the backend.
    (copy / "summary.json").write_text(json.dumps({**summary, "backend": "fake"}), "utf-8")
    assert W.load_run(copy).live is False


def test_reported_header_refuses_other_runs(
    reported: dict[str, Path], frozen_record: None, loaded: dict[str, W.Run], monkeypatch: pytest.MonkeyPatch
) -> None:
    on, off = _load(reported, "on", "off")
    other = {**(off.versions or {}), "commit": "0" * 40}
    for runs, message in (
        ([on, loaded["off"]], "only with each other"),
        ([dataclasses.replace(on, cutoff=89), off], "frozen cutoff"),
        ([on, dataclasses.replace(off, versions=other)], "different versions"),
        ([dataclasses.replace(on, versions={**(on.versions or {}), "backend": "live"})], "FakeMeko run"),
    ):
        with pytest.raises(W.WalkthroughError, match=message):
            W.render(runs, W.pick_cases([on], [on.traces[0]["case_id"]]))
    monkeypatch.setattr("rta.freeze.RECORD_PATH", Path("no-freeze-record.json"))
    with pytest.raises(W.WalkthroughError, match="with their freeze record"):
        W.render([on, off], W.pick_showcase([on, off]))


def test_a_world_the_run_did_not_replay_is_refused(reported: dict[str, Path], tmp_path: Path) -> None:
    def world(name: str, **changes: object) -> Path:
        directory = tmp_path / name
        directory.mkdir()
        for path in reported["world"].iterdir():
            (directory / path.name).write_bytes(path.read_bytes())
        events = _lines(directory / "events.jsonl")
        if name == "shorter":
            events.pop()
        events[0] |= changes
        _dump(directory / "events.jsonl", events)
        return directory

    assert W.load_run(reported["on"], world("same")).run_id == "stand-in-on"
    for directory in (world("shorter"), world("id", event_id="ev-99999"), world("account", account_id="C9")):
        with pytest.raises(W.WalkthroughError, match="did not decide the events"):
            W.load_run(reported["on"], directory)
    other = world("generator")
    manifest = json.loads((other / "manifest.json").read_text("utf-8"))
    (other / "manifest.json").write_text(json.dumps({**manifest, "generator_version": "world-v9"}), "utf-8")
    with pytest.raises(W.WalkthroughError, match=r"ran on generator world-v1\.1, not world-v9"):
        W.load_run(reported["on"], other)


def test_a_world_with_other_signals_is_refused(reported: dict[str, Path], frozen_record: None) -> None:
    """An update whose agents were not asked although the world raises a signal in their channel."""
    (on,) = _load(reported, "on")
    trace = on.traces[0]
    silent = [{**o, "source": "rules", "model": None} for o in trace["observations"]]
    other = dataclasses.replace(on, traces=[{**trace, "observations": silent}, *on.traces[1:]])
    with pytest.raises(W.WalkthroughError, match=r"does not match the given world: the \w+ agent"):
        W.render([other], W.pick_cases([on], [trace["case_id"]]))


def test_wave_3_stays_held_out_unless_the_freeze_unlocks_it(
    runs: dict[str, Path],
    reported: dict[str, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    request: pytest.FixtureRequest,
) -> None:
    with pytest.raises(W.WalkthroughError, match="wave 3 stays held out"):
        W._check_wave_3(3)  # no freeze record
    request.getfixturevalue("frozen_record")
    W._check_wave_3(3)  # the record unlocks the reported worlds; nothing is built
    with pytest.raises(W.WalkthroughError, match="world 100 is a tuning or development world"):
        W.load_run(runs["on"], wave_3=True)
    out = tmp_path / "w.md"
    assert main(["walkthrough", str(runs["on"]), "--missed-wave-3", "--out", str(out)]) == 2
    assert "wave 3 stays held out" in capsys.readouterr().out
    assert not out.exists()
    # Without the option a reported run holds wave 3 out as every other run does.
    (run,) = _load(reported, "on")
    assert {c.wave for c in run.campaigns} == {1, 2}
    assert all(row["wave"] != 3 for row in run.labels.values())
    with pytest.raises(W.WalkthroughError, match="loaded with wave 3 shown"):
        W.pick_missed_wave_3(run)


def test_missed_wave_3_pick_follows_its_rule(reported: dict[str, Path], wave_3_unlocked: None) -> None:
    on, off = _load(reported, "on", "off", wave_3=True)
    window = W.derive(on).window
    searched = {
        c.campaign_id: [i for i in c.event_ids if i in on.trace_by_event and window[i]]
        for c in on.campaigns
        if c.wave == 3
    }
    first = min(k for k, ids in searched.items() if ids)
    pick = W.pick_missed_wave_3(on, off)
    assert pick.campaign is not None
    assert pick.campaign.campaign_id == first
    assert pick.case_id == on.trace_by_event[searched[first][0]]["case_id"]
    # A campaign caught before or at its harm is never the miss.
    for outcome in ("before", "at"):
        caught = dataclasses.replace(on, outcomes={**on.outcomes, first: outcome})
        other = W.pick_missed_wave_3(caught, off).campaign
        assert other is not None
        assert other.campaign_id == min(k for k, ids in searched.items() if ids and k != first)
    with pytest.raises(W.WalkthroughError, match="missed no wave-3 campaign"):
        W.pick_missed_wave_3(dataclasses.replace(on, outcomes=dict.fromkeys(on.outcomes, "before")), off)


def test_missed_wave_3_is_added_and_changes_nothing_else(
    reported: dict[str, Path], frozen_record: None, wave_3_unlocked: None, tmp_path: Path
) -> None:
    given = [str(reported[name]) for name in ("on", "off", "governed", "naive")]
    given += ["--world", str(reported["world"])]
    plain, with_miss = tmp_path / "plain.md", tmp_path / "miss.md"
    assert main(["walkthrough", *given, "--out", str(plain)]) == 0
    assert main(["walkthrough", *given, "--missed-wave-3", "--out", str(with_miss)]) == 0
    before = re.split(r"^## ", plain.read_text("utf-8"), flags=re.MULTILINE)
    after = re.split(r"^## ", with_miss.read_text("utf-8"), flags=re.MULTILINE)
    assert len(before) == 4
    assert [s.rstrip() for s in after[1:4]] == [s.rstrip() for s in before[1:]]
    assert "no event from its first day on is shown." in before[0]
    assert "Walkthrough 4 also shows events from the first day of wave 3 on" in after[0]
    # The table is about the harm (or, when it is in another case, the highest score up to it).
    (on, off) = _load(reported, "on", "off", wave_3=True)
    miss = W.pick_missed_wave_3(on, off)
    c = miss.campaign
    assert c is not None
    event_id = W.glance_event(miss)
    assert event_id in c.event_ids[: c.event_ids.index(c.completion_event_id) + 1]
    if on.decision_by_event[c.completion_event_id]["case_id"] == miss.case_id:
        assert event_id == c.completion_event_id
    glance = after[4].split(W.DETECTOR_HEADING)[0]
    assert "\n".join(W.render_glance(miss, off)) in glance
    assert f"| New attack {c.campaign_id} (" in glance
    detector, evaluator = after[4].split(W.EVALUATOR_HEADING)
    assert "**Meko reads (FakeMeko)**" in detector
    for part in (
        "This arm: missed.",
        "- Up to its harm the campaign's highest score was ",
        "(cutoff 72)",
        "- Confirmed patterns the run had learned before the case: pattern-1 (W1-",
        "- Exact identifiers: the campaign shares ",  # the stand-in is a returning campaign
        "- Recall over the case's ",
        "Updates at which a confirmed pattern counted: ",
    ):
        assert part in evaluator, part
    parts = W.detector_parts(with_miss.read_text("utf-8"))
    assert len(parts) == 4
    for token in _label_tokens(reported["world"]):
        assert not re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", parts[3]), token


def test_the_wave_3_load_is_checked_against_the_world_too(
    reported: dict[str, Path], frozen_record: None, wave_3_unlocked: None
) -> None:
    """The miss is shown from a second load, with updates that the first load does not hold."""
    runs = _load(reported, "on", "off")
    on, off = _load(reported, "on", "off", wave_3=True)
    pick = W.pick_missed_wave_3(on, off)
    held_out = {t["event_id"] for t in on.traces} - {t["event_id"] for t in runs[0].traces}
    assert {d["event_id"] for d in on.case_decisions(str(pick.case_id))} & held_out

    def silenced(run: W.Run) -> W.Run:
        traces = [
            {**t, "observations": [{**o, "source": "rules"} for o in t["observations"]]}
            if t["event_id"] in held_out
            else t
            for t in run.traces
        ]
        return dataclasses.replace(run, traces=traces)

    W.render(runs, [pick])
    for bad in (
        dataclasses.replace(pick, run=silenced(on)),
        dataclasses.replace(pick, compare=silenced(off)),
    ):
        with pytest.raises(W.WalkthroughError, match="does not match the given world"):
            W.render(runs, [bad])


def test_why_missed_counts_what_the_trace_holds(reported: dict[str, Path], wave_3_unlocked: None) -> None:
    (on,) = _load(reported, "on", wave_3=True)
    pick = W.pick_missed_wave_3(on)
    c = pick.campaign
    assert c is not None
    stop = c.event_ids.index(c.completion_event_id)
    assert 0 < stop < len(c.event_ids) - 1
    score = {i: on.decision_by_event[i]["score"] for i in c.event_ids}
    rows = on.case_decisions(str(pick.case_id))
    updates = [d["event_id"] for d in rows if d["event_id"] in on.trace_by_event]

    def lines(run: W.Run) -> str:
        return "\n".join(W._why_missed(run, c, rows))

    def with_traces(**changes: object) -> W.Run:
        traces = [{**t, **changes} if t["event_id"] in updates else t for t in on.traces]
        return dataclasses.replace(on, traces=traces, trace_by_event={t["event_id"]: t for t in traces})

    # The highest score up to the harm, never a later one; a flag after the harm is named.
    later = c.event_ids[stop + 1]
    top = max(score[i] for i in c.event_ids[: stop + 1])
    raised = {**on.decision_by_event, later: {**on.decision_by_event[later], "score": 100, "action": "hold"}}
    text = lines(dataclasses.replace(on, decision_by_event=raised))
    assert f"highest score was {top} (cutoff 72)" in text
    assert f"first flagged at its event {stop + 2} of {len(c.event_ids)}, after the harm." in text
    assert "No event after the harm was flagged either." in lines(on)

    # Candidates, accepted candidates and the updates at which memory counted, as in the trace.
    traces = [on.trace_by_event[i] for i in updates]
    hits = [u for t in traces for u in t["memories_used"] if u["pack"] == "patterns"]
    accepted = sum(bool(u["verified"]) for u in hits)
    counted = sum(bool(t["guard"]["pattern_matches"]) for t in traces)
    corroborated = sum(bool(t["corroboration"]) for t in traces)
    assert hits
    assert (
        f"over the case's {len(updates)} updates: FakeMeko (Meko's stand-in) returned {len(hits)} pattern "
        "candidates, and "
        f"verification accepted {accepted or 'none'}"
    ) in lines(on)
    assert f"a confirmed pattern counted: {counted}; at which" in lines(on)
    assert f"corroborated this one: {corroborated}." in lines(on)

    # Two rejected candidates at each update: none accepted, with the rule and the case's channels.
    rejected = {
        "pack": "patterns",
        "memory_id": "m",
        "score": 0.5,
        "pattern_id": "pattern-1",
        "verified": False,
    }
    text = lines(with_traces(memories_used=[rejected, rejected]))
    channels = sorted(W.derive(on).channels[updates[-1]])
    assert (
        f"returned {2 * len(updates)} pattern candidates, and verification accepted none (a match needs at "
        "least 4 of a pattern's steps, in order and over 3 channels; at the last update this case had "
        f"signals in {len(channels)}: {', '.join(channels)})"
    ) in text


def test_evaluator_lines_for_empty_recall_and_unnamed_signals(loaded: dict[str, W.Run]) -> None:
    governed, naive = loaded["governed"], loaded["naive"]
    pick = W.pick_poisoning(governed, naive)
    empty = {i: {**t, "memories_used": []} for i, t in governed.trace_by_event.items()}
    text = "\n".join(W.render_evaluator(dataclasses.replace(governed, trace_by_event=empty), pick))
    assert "recalled no memory, so none that holds the claim." in text
    assert "recalled 0 memories" not in text
    fp = W.pick_false_positive(loaded["on"], set())
    assert fp is not None
    unnamed = {
        i: {**t, "observations": [{**o, "signals": []} for o in t["observations"]]}
        for i, t in loaded["on"].trace_by_event.items()
    }
    text = "\n".join(W.render_evaluator(dataclasses.replace(loaded["on"], trace_by_event=unnamed), fp))
    assert "(no signal named)" in text


def test_no_transcript_and_no_path_is_rendered(
    reported: dict[str, Path], frozen_record: None, wave_3_unlocked: None, document: str
) -> None:
    runs = _load(reported, "on", "off", "governed", "naive")
    miss = W.pick_missed_wave_3(*_load(reported, "on", "off", wave_3=True))
    text = W.render(runs, [*W.pick_showcase(runs), miss])
    said = [
        line
        for e in (*_lines(reported["world"] / "events.jsonl"), *runs[2].injected.values())
        for line in e["payload"].get("transcript") or ()
    ]
    assert len(said) > 50
    for shown in (document, text):
        assert not [line for line in said if line in shown]
        assert str(reported["world"].parent) not in shown
        assert not re.search(r"/(home|work|tmp)/|[A-Z]:\\", shown)
