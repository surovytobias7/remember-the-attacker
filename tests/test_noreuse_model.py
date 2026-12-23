"""``rta noreusemodel`` (rta.detect.noreuse_model, rta.eval.noreuse_model, docs/no-reuse-model.md): the runs
with a scripted model, a kill and a resume, the count, and the page. No model call, no live Meko."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.detect import noreuse
from rta.detect import noreuse_model as runs
from rta.detect.agents import MODEL, make_agents
from rta.detect.answer_cache import AnswerCache, cache_key
from rta.detect.claude_cli import CliReply
from rta.detect.model_client import CallLog, ModelClient
from rta.eval import noreuse_model as count
from rta.freeze import load_record
from rta.world.stress import MAIN, generate_stress
from tests.test_live_january import RECORD
from tests.test_live_january_doc import parsed
from tests.test_model_mode import PIN, FakeCli, FakeTime

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"
TEXT = (DOCS / "no-reuse-model.md").read_text("utf-8")
PUBLISHED = DOCS / count.RESULT


def cautious(system: str, prompt: str, schema: Any) -> dict[str, Any]:
    """Answers a case view from its own signals, more sure of itself when memory names a pattern."""
    view = json.loads(prompt)
    names = sorted({s["name"] for s in view["signals"]})
    risk = min(95, 22 * len(names) + 30 * bool(view["verified_patterns"]))
    ids = sorted({s["event_id"] for s in view["signals"]})
    return {"risk": risk, "signals": names, "evidence_ids": ids, "rationale": "scripted"}


class Cautious(FakeCli):
    def call(self, system, prompt, schema) -> CliReply:
        self.calls.append(prompt)
        return CliReply("ok", answer=cautious(system, prompt, schema), model=MODEL, seconds=1.0)


def strict_client(cli: Any, root: Path, **kwargs: Any) -> ModelClient:
    fake = FakeTime()
    return ModelClient(
        cli, strict=True, sleep=fake.sleep, clock=fake.clock, notify=lambda _: None,
        **{"parallel": 4, "cache": AnswerCache(root / "cache"), "log": CallLog(root / "log"), **kwargs},
    )  # fmt: skip


class QuickCache(AnswerCache):
    """The answer cache without a file per answer."""

    def __init__(self) -> None:
        self.kept: dict[str, Any] = {}

    def get(self, determinants):
        return self.kept.get(cache_key(determinants))

    def put(self, determinants, reply, meta) -> None:
        self.kept[cache_key(determinants)] = reply


class QuickLog(CallLog):
    """The attempt log, written when its path is asked for."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.lines: dict[str, list[str]] = {}

    def write(self, scope, event) -> None:
        self.lines.setdefault(scope, []).append(json.dumps({"scope": scope, **event}))

    def path(self, scope: str) -> Path:
        path = super().path(scope)
        self.root.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(self.lines.get(scope, [])) + "\n", encoding="utf-8")
        return path


def make_all(root: Path) -> Path:
    """Every run of ``runs.pairs()`` with the scripted model; returns their folder."""
    client = strict_client(Cautious(), root, parallel=1, cache=QuickCache(), log=QuickLog(root / "log"))

    async def everything() -> None:
        for seed, arm in runs.pairs():
            await runs.run(seed, arm, client, root / "runs")

    asyncio.run(everything())
    return root / "runs"


TWO = (100, 105)  # in place of the 20 worlds; in 105 the rules agents had a catch by another case


@pytest.fixture
def two_worlds(monkeypatch):
    monkeypatch.setattr(runs, "SEEDS", TWO)


@pytest.fixture(scope="module")
def four(tmp_path_factory) -> Path:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runs, "SEEDS", TWO)
        return make_all(tmp_path_factory.mktemp("four"))


@pytest.fixture(scope="module")
def report(four) -> dict[str, Any]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runs, "SEEDS", TWO)
        return count.score(four)


# ----- what may run -------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 22, 99, 120, True, 100.0, "100"])
def test_no_other_world_runs(seed, tmp_path):
    cli = Cautious()
    with pytest.raises(runs.RunRefused, match="a seed from 100 to 119"):
        asyncio.run(runs.run(seed, "A", strict_client(cli, tmp_path), tmp_path / "runs"))
    assert not cli.calls
    assert not (tmp_path / "runs").exists()


def test_the_command_takes_no_choice(capsys):
    for option in (["--seed", "100"], ["--arms", "C"], ["--model-cache", "shared"], ["--model-cache", "off"]):
        with pytest.raises(SystemExit):
            main(["noreusemodel", "run", *option])
    with pytest.raises(runs.RunRefused, match="arms A and C only"):
        runs.run_id_for(100, "B")
    assert len(runs.SEEDS) == 20
    assert set(runs.SEEDS) == set(range(100, 120))
    assert runs.pairs()[:3] == [(100, "A"), (100, "C"), (101, "A")]
    assert len(set(runs.pairs())) == 40


def test_the_cutoffs_are_the_frozen_ones():
    record = load_record(RECORD)
    assert {arm: record.tau(arm, "fake") for arm in runs.ARMS} == runs.CUTOFFS


@pytest.mark.parametrize(
    ("change", "message"),
    [({"strict": False}, "must be strict"), ({"cache_mode": "shared"}, "shares none"),
     ({"cache_mode": "off"}, "keeps its own answers")],
)  # fmt: skip
def test_a_client_that_could_fall_back_or_share_is_refused(change, message, tmp_path):
    cli = Cautious()
    client = strict_client(cli, tmp_path)
    for name, value in change.items():
        setattr(client, name, value)
    with pytest.raises(runs.RunRefused, match=message):
        asyncio.run(runs.run(100, "C", client, tmp_path / "runs"))
    assert not cli.calls


# ----- a run --------------------------------------------------------------------------------------


def test_a_run_writes_no_outcome_and_is_never_made_again(four, tmp_path, monkeypatch):
    monkeypatch.setenv("RTA_MEKO_MODE", "live")  # not read: the memory is always a new FakeMeko
    folder = four / "noreuse-model-seed-100-arm-C"
    summary = json.loads((folder / runs.SUMMARY).read_text("utf-8"))
    assert (summary["memory"], summary["cutoff"], summary["meko"]) == ("patterns", 89, "fake")
    assert not re.search(r"caught|flagged|fp_|score", json.dumps(summary))
    assert summary["model"]["no_fallback"] is True
    assert (
        summary["all_starts"]["calls"] == summary["all_starts"]["answered"] == summary["model"]["cli_calls"]
    )
    decisions = [json.loads(line) for line in (folder / "decisions.jsonl").read_text("utf-8").splitlines()]
    assert max(d["ts"] for d in decisions) < "2026-11-24T00:00:00Z"  # the first day of wave 3
    cli = Cautious()
    with pytest.raises(runs.RunRefused, match="never run again"):
        asyncio.run(runs.run(100, "C", strict_client(cli, tmp_path), four))
    assert not cli.calls
    # Parallel calls give the same decisions as one at a time.
    asyncio.run(runs.run(100, "C", strict_client(cli, tmp_path), tmp_path / "runs"))
    for name in ("decisions.jsonl", "trace.jsonl"):
        assert (tmp_path / "runs" / folder.name / name).read_bytes() == (folder / name).read_bytes()


KILLED = """
import asyncio, os, sys
from pathlib import Path
from tests.test_noreuse_model import Cautious, runs, strict_client

class Dies(Cautious):
    def call(self, *args):
        if len(self.calls) == 60:
            os._exit(9)  # as a kill: no handler runs, nothing is flushed
        return super().call(*args)

root = Path(sys.argv[1])
asyncio.run(runs.run(100, "C", strict_client(Dies(), root), root / "runs"))
"""


def test_a_killed_run_goes_on_with_its_own_answers(four, tmp_path, capsys, monkeypatch):
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    command = [sys.executable, "-c", KILLED, str(tmp_path)]
    killed = subprocess.run(command, env=env, cwd=tmp_path, check=False)  # noqa: S603 - our own script
    assert killed.returncode == 9
    run_id = "noreuse-model-seed-100-arm-C"
    assert not (tmp_path / "runs").exists()
    kept = len(AnswerCache(tmp_path / "cache"))
    assert 50 < kept <= 60
    (row,) = [r for r in runs.status(tmp_path / "runs", tmp_path / "log") if r["run_id"] == run_id]
    assert row["state"] == "started"
    assert row["answered"] >= kept
    # Another run finds none of these answers; the same run asks only what is still open.
    other, again = Cautious(), Cautious()
    asyncio.run(runs.run(100, "A", strict_client(other, tmp_path), tmp_path / "runs"))
    whole = _summaries(four)
    assert len(other.calls) == whole["noreuse-model-seed-100-arm-A"]["model"]["cli_calls"]
    done = asyncio.run(runs.run(100, "C", strict_client(again, tmp_path), tmp_path / "runs"))
    assert len(again.calls) == whole[run_id]["model"]["cli_calls"] - kept
    assert done["model"]["answers"]["from_cache"] == kept
    assert done["all_starts"]["starts"] == 2
    assert done["all_starts"]["cut_off"] >= 1
    # The same answers, so the same run as one that was never killed.
    assert done["decisions_sha256"] == whole[run_id]["decisions_sha256"]
    assert done["trace_sha256"] == whole[run_id]["trace_sha256"]


def _summary(folder: Path) -> dict[str, Any]:
    return json.loads((folder / runs.SUMMARY).read_text("utf-8"))


def _summaries(folder: Path) -> dict[str, dict[str, Any]]:
    return {path.parent.name: _summary(path.parent) for path in folder.glob(f"*/{runs.SUMMARY}")}


def test_the_command_stops_at_a_failure_and_goes_on_when_started_again(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(runs, "SEEDS", (100,))
    fine = Cautious()
    limit = CliReply("usage_limit", detail="limit", resets_at=1_800_009_000)
    limited = Cautious()
    limited.replies = [limit]
    broken = Cautious()

    def after_forty(system, prompt, schema):
        broken.calls.append(prompt)
        if len(broken.calls) > 40:
            return CliReply("refusal", detail="refused")
        return CliReply("ok", answer=cautious(system, prompt, schema), model=MODEL, seconds=1.0)

    broken.call = after_forty

    def pausing(system, prompt, schema):
        if limited.replies:
            return limited.replies.pop()
        return Cautious.call(limited, system, prompt, schema)

    limited.call = pausing
    clients = iter([strict_client(cli, tmp_path) for cli in (broken, limited, fine)])
    monkeypatch.setattr("rta.commands._model.client_from_args", lambda args: next(clients))
    command = ["noreusemodel", "run", "--out", str(tmp_path / "runs")]
    assert main(command) == 3
    said = capsys.readouterr().out
    assert "noreuse-model-seed-100-arm-A: failed: " in said
    assert "(refusal)" in said
    assert not list((tmp_path / "runs").glob("noreuse-*"))
    assert runs.status(tmp_path / "runs", tmp_path / "log")[0]["state"] == "failed: refusal"
    # The limit pauses the second start, which then finishes both runs.
    assert main(command) == 0
    said = capsys.readouterr().out
    assert said.count("complete, ") == 2
    assert not re.search(r"caught|flagged", said)
    first = _summary(tmp_path / "runs" / "noreuse-model-seed-100-arm-A")
    assert first["all_starts"]["pauses"] == 1
    assert first["all_starts"]["without_a_valid_answer"]["usage_limit"] == 1
    assert first["all_starts"]["without_a_valid_answer"]["refusal"] >= 1
    assert first["all_starts"]["answered_more_than_once"] == 0
    # A third start finds nothing to do.
    assert main(command) == 0
    assert capsys.readouterr().out.count("complete, not run again") == 2
    assert not fine.calls
    monkeypatch.setattr("rta.detect.noreuse_model.DEFAULT_LOG_DIR", tmp_path / "log")
    assert main(["noreusemodel", "status", "--out", str(tmp_path / "runs")]) == 0
    said = capsys.readouterr().out
    assert "2 of 2 runs are complete" in said
    answers = [line.split()[1] for line in said.splitlines() if "-seed-" in line]
    done = [_summary(tmp_path / "runs" / runs.run_id_for(100, arm)) for arm in runs.ARMS]
    assert answers == [str(summary["all_starts"]["answered"]) for summary in done]
    assert not re.search(r"caught|flagged", said)


def test_another_configuration_is_a_refusal_not_a_failure(tmp_path, capsys, monkeypatch):
    cli = Cautious(version="0.0.1")
    monkeypatch.setattr("rta.commands._model.client_from_args", lambda args: strict_client(cli, tmp_path))
    assert (
        main(["noreusemodel", "run", "--out", str(tmp_path / "runs")]) == 2
    )  # the service does not repeat it
    assert "refused" in capsys.readouterr().out
    assert not cli.calls


def test_a_full_disk_is_a_failure_that_may_pass(tmp_path, capsys, monkeypatch):
    client = strict_client(Cautious(), tmp_path)
    monkeypatch.setattr("rta.commands._model.client_from_args", lambda args: client)

    def full(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr(client.log, "write", full)
    assert main(["noreusemodel", "run", "--out", str(tmp_path / "runs")]) == 3
    assert "failed: No space left on device" in capsys.readouterr().out


def test_one_process_at_a_time(tmp_path):
    with (
        runs.one_at_a_time(tmp_path),
        pytest.raises(runs.RunRefused, match="another process"),
        runs.one_at_a_time(tmp_path),
    ):
        pass
    with runs.one_at_a_time(tmp_path):  # free again
        pass


def test_the_log_counts_every_start(tmp_path):
    attempt = {"event": "attempt", "channel": "login", "kind": "ok", "valid": True, "seconds": 2,
               "usage": {MODEL: {"outputTokens": 5, "costUSD": 1}}}  # fmt: skip
    lines = [
        {"event": "run_start", "at": "2027-01-01T10:00:00Z"},
        *({"event": "attempt_start", "at": "2027-01-01T10:00:01Z"} for _ in range(5)),
        {**attempt, "at": "2027-01-01T10:00:02Z", "input_sha256": "a"},
        {**attempt, "at": "2027-01-01T10:00:02Z", "input_sha256": "b", "valid": False},
        {**attempt, "at": "2027-01-01T10:00:03Z", "input_sha256": "b", "kind": "usage_limit", "usage": {}},
        {"event": "pause_end", "at": "2027-01-01T11:00:00Z", "seconds": 60.4},
        {"event": "run_start", "at": "2027-01-01T12:00:00Z"},
        {**attempt, "at": "2027-01-01T12:00:02Z", "input_sha256": "a"},
    ]
    path = tmp_path / "log.jsonl"
    path.write_text("\n".join(map(json.dumps, lines)) + '\n{"event": "att', encoding="utf-8")
    assert runs.log_counts(path) == {
        "starts": 2, "calls": 5, "answered": 2, "answered_more_than_once": 1,
        "without_a_valid_answer": {"invalid_answer": 1, "usage_limit": 1}, "cut_off": 1, "pauses": 1,
        "pause_seconds": 60, "call_seconds": 8, "tokens": {"outputTokens": 15}, "unreadable_lines": 1,
        "first": "2027-01-01T10:00:00Z", "last": "2027-01-01T12:00:02Z",
    }  # fmt: skip
    assert runs.log_counts(tmp_path / "none") is None


# ----- the count ----------------------------------------------------------------------------------


def test_the_count_is_the_count_by_hand(four, report):
    rules = {r["seed"]: r for r in json.loads(count.RULES.read_text("utf-8"))["worlds"]}
    for row in report["worlds"]:
        world = noreuse.read_world(row["seed"])
        victims = {c["victim_account_id"] for c in world.truth.campaigns}
        ours = {a["account_id"] for a in world.truth.accounts} - victims
        assert row["genuine_customers"] == len(ours) == 134
        assert {c["wave"] for c in row["campaigns"]} == {1, 2}
        for side, arm in count.SHAPES.items():
            folder = four / runs.run_id_for(world.seed, arm)
            decisions, traces = (
                [json.loads(line) for line in (folder / f"{name}.jsonl").read_text("utf-8").splitlines()]
                for name in ("decisions", "trace")
            )
            score = {d["event_id"]: d["score"] for d in decisions}
            of_case = {d["event_id"]: d["case_id"] for d in decisions}
            cutoff = {"off": 88, "memory": 89}[side]
            flagged = {d["account_id"] for d in decisions if d["score"] >= cutoff}
            assert row["genuine_flagged"][side] == len(flagged & ours)
            for campaign, found in zip(world.truth.campaigns, row["campaigns"], strict=True):
                ids = campaign["event_ids"]
                before = ids[: ids.index(campaign["completion"]["event_id"])]
                first = next((i for i in before if score[i] >= cutoff), None)
                assert bool(found[side]) == (first is not None)
                if side == "memory" and first:
                    order = [d["event_id"] for d in decisions]
                    known = [t for t in traces if t["case_id"] == of_case[first]
                             and order.index(t["event_id"]) <= order.index(first)][-1]  # fmt: skip
                    kinds = {p["how"] for p in known["guard"]["pattern_matches"]}
                    expected = next((k for k in ("indicator", "behaviour") if k in kinds), None) or (
                        "corroboration" if known["corroboration"] else "none"
                    )
                    assert found[side] == expected
        for theirs, found in zip(rules[world.seed]["campaigns"], row["campaigns"], strict=True):
            assert found["campaign_id"] == theirs["campaign_id"]
            assert found["rules_off"] == (theirs["off"] is not None)
            assert found["rules_memory"] == theirs["fakemeko"]
        for side, cutoff in (("off", "88"), ("memory", "89")):
            caught = sum(bool(c[side]) for c in row["campaigns"] if c["wave"] == 2)
            assert row["at_cutoff"][cutoff][side] == {
                "caught": caught, "flagged": row["genuine_flagged"][side]
            }  # fmt: skip
    assert report["total"]["waves"]["2"]["memory"] > report["total"]["waves"]["2"]["off"] > 0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s.update(cutoff=72), r"not the run of the rule \(cutoff\)"),
        (lambda s: s.update(seed=101), "seed"),
        (lambda s: s.update(decisions_sha256="0" * 64), "decisions_sha256"),
        (lambda s: s["model"].update(fallbacks=1), "fallback"),
        (lambda s: s["model"].update(strict=False), "not strict"),
        (lambda s: s["model"].update(cache="shared"), "shared"),
        (lambda s: s["model"].update(cache="off"), "not kept for this run alone"),
        (lambda s: s["model"]["pin"].update(model="claude-haiku-5-5"), "model pin model"),
    ],
)
def test_a_run_whose_record_does_not_hold_is_refused(two_worlds, four, tmp_path, change, message):
    shutil.copytree(four, tmp_path / "runs")
    path = tmp_path / "runs" / "noreuse-model-seed-105-arm-C" / runs.SUMMARY
    summary = json.loads(path.read_text("utf-8"))
    change(summary)
    path.write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(count.ScoreRefused, match=message):
        count.score(tmp_path / "runs")


def test_nothing_is_counted_before_every_run_is_complete(two_worlds, four, tmp_path, capsys):
    shutil.copytree(four, tmp_path / "runs")
    (tmp_path / "runs" / "noreuse-model-seed-105-arm-C" / runs.SUMMARY).unlink()
    assert main(["noreusemodel", "score", "--out", str(tmp_path / "runs")]) == 2
    said = capsys.readouterr().out
    assert "1 of 4 runs are not complete, the first is noreuse-model-seed-105-arm-C" in said
    assert "caught" not in said


def made_up(seed: int, off: int, memory: list[str], flagged: tuple[int, int] = (0, 0)) -> dict[str, Any]:
    """A world whose first ``off`` returning campaigns are caught without memory and whose first
    ``len(memory)`` ones with it."""
    side = {"caught": 0, "flagged": 0}
    return {
        "seed": seed,
        "campaigns": [
            {"campaign_id": f"W2-0{i}", "wave": 2, "playbook": "A5", "off": i < off,
             "memory": memory[i] if i < len(memory) else None, "rules_off": False,
             "rules_memory": "behaviour" if i < 3 else None}
            for i in range(6)
        ],
        "genuine_customers": 100,
        "genuine_flagged": {"off": flagged[0], "memory": flagged[1], "rules_off": 2, "rules_memory": 3},
        "at_cutoff": {str(c): {"off": side, "memory": side} for c in count.SWEEP},
    }  # fmt: skip


def test_whole_worlds_are_drawn_with_both_their_runs():
    # The lead is 2 in every world, whatever its level, so its interval has no width.
    rows = [made_up(s, off, ["behaviour"] * (off + 2)) for s, off in enumerate([0, 4] * 10)]
    spread = count.intervals(rows)
    assert spread["lead"] == [40, 40]
    assert spread["off"][0] < 40 < spread["off"][1]
    assert spread == count.intervals(rows)
    # Ten worlds of 0 and ten of 4 give 4 times a binomial(20, 1/2) count: 6 to 14 at 2.5%.
    assert spread["off"] == [24, 56]


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ([made_up(s, 0, ["behaviour"] * 3) for s in range(20)], "holds"),
        ([made_up(s, 0, ["none"] * 3) for s in range(20)], "not shown"),  # the lead has no evidence behind it
        ([made_up(s, 0, ["behaviour"] * (s < 2)) for s in range(20)], "not shown"),  # two worlds carry it
        ([made_up(s, 2, []) for s in range(20)], "reversed"),
        ([made_up(s, 1, ["behaviour"]) for s in range(20)], "not shown"),
    ],
)
def test_the_answer_follows_the_rule(rows, expected):
    assert count.total(rows)["answer"] == expected


def test_what_counts_against_memory_is_said():
    def said(rows) -> str:
        return " ".join(count._said(count.total(rows), "2,000"))

    fine = said([made_up(s, 0, ["behaviour"] * 3, (4, 5)) for s in range(20)])
    assert "The lead holds" in fine
    assert "not smaller" in fine
    assert "limit" not in fine
    assert "one point" not in fine
    assert "reaches zero" not in fine
    assert "only without memory" not in fine
    costly = said([made_up(s, 0, ["behaviour"] * 2, (4, 6)) for s in range(20)])
    assert "lead is smaller" in costly
    assert "more than the study's limit of 5%" in costly
    assert "more than one point" in costly
    worse = said([made_up(s, 2, []) for s in range(20)])
    assert "memory did worse" in worse
    assert "40: 40 fewer (95% interval -40 to -40)" in worse
    assert "No campaign was caught only with memory" in worse
    assert "The interval of the lead reaches zero or below" in worse
    assert "Campaigns caught only without memory: 40." in worse
    lucky = said([made_up(s, 0, ["none", "behaviour"]) for s in range(20)])
    assert "Of the 40 campaigns caught only with memory, 20 had no memory evidence in force." in lucky
    assert "Without them the lead is 20 (95% interval 20 to 20)" in lucky
    assert "reaches zero" not in lucky
    chance = said([made_up(s, 0, ["none"]) for s in range(20)])
    assert "Without the catches that had no memory evidence, the interval of the lead reaches zero" in chance


# ----- the page -----------------------------------------------------------------------------------


def block(text: str) -> str:
    return text.split(count.START)[1].split(count.END)[0].strip("\n")


def test_the_page_has_the_result_of_the_committed_count():
    if not PUBLISHED.exists():
        assert block(TEXT) == count.NOT_RUN
        return
    published = json.loads(PUBLISHED.read_text("utf-8"))  # pragma: no cover - once it has run
    assert [row["seed"] for row in published["worlds"]] == list(range(100, 120))
    assert count.total(published["worlds"]) == published["total"]
    assert published["cutoffs"] == {"off": 88, "memory": 89, "rules": 72}
    assert block(TEXT) == count.result(published)


def test_publishing_writes_the_count_and_the_page_from_it(two_worlds, four, report, tmp_path, capsys):
    docs = tmp_path / "docs"
    (docs / "results").mkdir(parents=True)
    (docs / "no-reuse-model.md").write_text(TEXT, encoding="utf-8")
    command = ["noreusemodel", "score", "--out", str(four), "--publish", str(docs)]
    assert main(command) == 0
    page = (docs / "no-reuse-model.md").read_text("utf-8")
    kept = json.loads((docs / "results" / "no-reuse-model.json").read_text("utf-8"))
    assert kept == json.loads(json.dumps(report))
    assert count.total(kept["worlds"]) == kept["total"]
    assert block(page) == count.result(kept)
    assert "has not run yet" not in page
    # Nothing but the result changed, and a second time changes nothing.
    assert page.split(count.START)[0] == TEXT.split(count.START)[0]
    assert page.split(count.END)[1] == TEXT.split(count.END)[1]
    assert main(command) == 0
    assert (docs / "no-reuse-model.md").read_text("utf-8") == page


def test_every_table_has_the_false_alarms(report):
    tables = re.findall(r"(?:^\|.*\|\n?)+", count.result(report), re.MULTILINE)
    assert len(tables) == 5
    assert all("Genuine customers flagged, " in table for table in tables)
    changed = copy.deepcopy(report)
    changed["total"]["genuine_flagged"]["memory"] += 1
    assert count.result(changed) != count.result(report)


def test_the_page_s_calls_are_the_calls_of_all_forty_runs(tmp_path):
    """All 40 runs with the scripted model: one call per distinct input, which is what ``plan`` counts."""
    calls: Counter[str] = Counter()
    for summary in _summaries(make_all(tmp_path)).values():
        calls[summary["arm"]] += summary["all_starts"]["calls"]
    text = " ".join(TEXT.split())
    assert (
        f"**{calls.total():,} calls** before retries: {calls['A']:,} without memory and {calls['C']:,}"
        in text
    )
    full = count.score(tmp_path / "runs")
    assert full["runs"]["calls"] == calls.total()
    # The rules agents' side is the published one.
    rules = json.loads(count.RULES.read_text("utf-8"))["total"]
    two = full["total"]["waves"]["2"]
    assert (two["rules_off"], two["rules_memory"]) == (rules["waves"]["2"]["off"]["caught"],
                                                       rules["waves"]["2"]["fakemeko"]["caught"])  # fmt: skip
    assert full["total"]["rules_agents"]["only_with_memory"] == rules["waves"]["2"]["fakemeko"]["only_here"]
    assert f"caught {two['rules_memory']} before the harm with memory and {two['rules_off']} without" in text
    flagged = full["total"]["genuine_flagged"]
    assert (f"flagged {flagged['rules_memory']} and {flagged['rules_off']} of"
            f" {full['total']['genuine_customers']:,} genuine customers") in text  # fmt: skip
    assert f"the rules agents' {full['total']['rules_lead']};" in text
    assert "20 worlds" not in count.result(full)  # the page's words say it


def test_the_plan_calls_nothing_and_counts_what_a_run_asks(two_worlds, four, capsys, monkeypatch):
    monkeypatch.setattr(ModelClient, "_call", None)
    assert main(["noreusemodel", "plan"]) == 0
    said = capsys.readouterr().out
    asked = {run_id: summary["model"]["cli_calls"] for run_id, summary in _summaries(four).items()}
    assert {line.split()[0]: int(line.split()[2]) for line in said.splitlines() if "-seed-" in line} == asked
    assert f"all 4 runs: {sum(asked.values()):,} calls before retries; none was made now" in said


def test_a_new_fit_would_ask_the_same_questions():
    """The page's reason for the frozen cutoffs: on tuning worlds 0 and 1 the genuine customers' case updates
    have the same input in the main world and in the variant, up to the numbers of events and cases."""
    text = " ".join(TEXT.split())
    updates = same_input = same_evidence = 0
    calls = 0
    for seed in (0, 1):
        for memory in ("off", "patterns"):
            (main_updates, _), (ours, asked) = (
                _genuine_updates(seed, variant, memory) for variant in (MAIN, noreuse.VARIANT)
            )
            calls += asked
            assert Counter(i for i, _ in ours) == Counter(i for i, _ in main_updates)
            if memory == "patterns":
                updates += len(ours)
                same_input += (Counter(i for i, _ in ours) & Counter(i for i, _ in main_updates)).total()
                same_evidence += (Counter(ours) & Counter(main_updates)).total()
            else:
                assert Counter(ours) == Counter(main_updates)
    assert updates == same_input
    assert f"they have {updates} case updates" in text
    assert f"is the same in {same_evidence}." in text
    assert f"It costs {calls:,} more calls" in text


def _genuine_updates(seed: int, variant: Any, memory: str) -> tuple[list[tuple[str, str]], int]:
    """The input and the memory evidence of every case update of a customer who is never a victim, and the
    calls of the whole run."""
    from rta.detect.feed import feed_from_campaigns
    from rta.detect.memory import MemoryMode, SharedMemory
    from rta.detect.pipeline import Pipeline
    from rta.detect.run import AGENT_NAMES
    from rta.memory import FakeMeko, MemoryGateway
    from rta.memory.factory import FAKE_DATAPACKS

    world = generate_stress(seed, variant)
    asked: list[tuple[int, str, str]] = []

    def runner(system: str, prompt: str, schema: Any) -> dict[str, Any]:
        asked.append((len(pipeline.traces), system, prompt))
        return {"answer": cautious(system, prompt, schema), "model": PIN["model"]}

    fake = FakeMeko()
    gateways = {
        name: MemoryGateway(fake, FAKE_DATAPACKS, agent_id=f"rta-{name}", run_id="fit")
        for name in AGENT_NAMES if memory != "off"
    }  # fmt: skip
    pipeline = Pipeline(
        world.accounts, make_agents("model", runner, run_id="fit"),
        SharedMemory(MemoryMode(memory), gateways), feed_from_campaigns(world.campaigns), run_id="fit",
    )  # fmt: skip
    traces = asyncio.run(pipeline.run(json.loads(json.dumps(world.events)))).traces
    victims = {c["victim_account_id"] for c in world.campaigns}
    owner = {e["event_id"]: e["account_id"] for e in world.events}
    found = []
    for turn, trace in enumerate(traces):
        if owner[trace["event_id"]] in victims:
            continue
        prompts = [(system, prompt) for at, system, prompt in asked if at == turn]
        evidence = [
            sorted((p["pattern_id"], p["how"]) for p in trace["guard"]["pattern_matches"]),
            bool(trace.get("corroboration")),
        ]
        found.append(tuple(re.sub(r"\b(ev|case)-\d+", r"\1", json.dumps(x)) for x in (prompts, evidence)))
    return found, len({(system, prompt) for _, system, prompt in asked})


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT)
    ours = [args.action for args in given if args.command == "noreusemodel"]
    assert set(ours) == {"plan", "run", "status", "score"}
    assert {args.command for args in given} == {"noreusemodel", "model"}
