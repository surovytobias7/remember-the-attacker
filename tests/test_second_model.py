"""``rta secondmodel`` (rta.detect.second_model, rta.eval.second_model, docs/second-detector-model.md): the
rows with rules agents against ``rta second``, the runs with a scripted model and finished runs of the same,
a failure and a resume, the count, and the page. No model call, no live Meko."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from rta.cli import main
from rta.detect import noreuse_model, second
from rta.detect import second_model as runs
from rta.detect.agents import make_agents
from rta.detect.answer_cache import AnswerCache
from rta.detect.claude_cli import CliReply, PinMismatch
from rta.detect.features import epoch
from rta.detect.model_client import ModelClient
from rta.detect.model_launch import RunRefused
from rta.detect.second import IDENTIFIERS, NO_REUSE, NORMAL, ONE, PLAIN_LIST, REBUILD, ROWS, TODAY, WITHOUT
from rta.eval import second_model as count
from rta.freeze import load_record
from tests.test_live_january import RECORD
from tests.test_live_january_doc import parsed
from tests.test_noreuse_model import Cautious, strict_client

DOCS = Path(__file__).parents[1] / "docs"
TEXT = (DOCS / "second-detector-model.md").read_text("utf-8")
WORDS = " ".join(TEXT.split())
PUBLISHED = DOCS / count.RESULT
TWO = (100, 105)  # in place of the 20 worlds


@pytest.fixture
def two_worlds(monkeypatch):
    monkeypatch.setattr(runs, "SEEDS", TWO)


@pytest.fixture(scope="module")
def finished(tmp_path_factory) -> Path:
    """The finished runs with memory on the two worlds, with the scripted model, laid out as
    ``rta noreusemodel`` leaves them."""
    root = tmp_path_factory.mktemp("finished")
    client = strict_client(Cautious(), root, cache=AnswerCache(root / "model-cache"))

    async def both() -> None:
        for seed in TWO:
            await noreuse_model.run(seed, "C", client, root / "noreuse-model")

    asyncio.run(both())
    return root


def contents(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture(scope="module")
def made(finished, tmp_path_factory) -> tuple[Path, Cautious]:
    """Both runs, and the scripted model that was asked. The finished runs stay as they were."""
    root, cli, before = tmp_path_factory.mktemp("made"), Cautious(), contents(finished)

    async def both() -> None:
        client = strict_client(cli, root)
        for seed in TWO:
            await runs.run(seed, client, root / "runs", finished)

    asyncio.run(both())
    assert contents(finished) == before
    return root / "runs", cli


@pytest.fixture(scope="module")
def report(made) -> dict[str, Any]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(runs, "SEEDS", TWO)
        return count.score(made[0])


def summary_of(folder: Path, seed: int = 100) -> dict[str, Any]:
    return json.loads((folder / runs.run_id_for(seed) / runs.SUMMARY).read_text("utf-8"))


def lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


# ----- what may run -------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 22, 99, 120, True, 100.0, "100"])
def test_no_other_world_runs(seed, tmp_path):
    cli = Cautious()
    with pytest.raises(RunRefused, match="a seed from 100 to 119"):
        asyncio.run(runs.run(seed, strict_client(cli, tmp_path), tmp_path / "runs", tmp_path))
    assert not cli.calls
    assert not (tmp_path / "runs").exists()


def test_the_command_takes_no_choice():
    for option in (["--seed", "100"], ["--row", ONE], ["--kind", NORMAL], ["--model-cache", "shared"]):
        with pytest.raises(SystemExit):
            main(["secondmodel", "run", *option])
    assert set(runs.SEEDS) == set(range(100, 120))


def test_the_cutoffs_are_the_frozen_ones():
    record = load_record(RECORD)
    without, with_memory = record.tau("A", "fake"), record.tau("C", "fake")
    assert {row: with_memory for row in ROWS} | {WITHOUT: without} == runs.CUTOFFS
    assert (without, with_memory) == (88, 89)


@pytest.mark.parametrize(
    ("change", "message"),
    [({"strict": False}, "must be strict"), ({"cache_mode": "shared"}, "shares none")],
)
def test_a_client_that_could_fall_back_or_share_is_refused(change, message, finished, tmp_path):
    cli = Cautious()
    client = strict_client(cli, tmp_path)
    for name, value in change.items():
        setattr(client, name, value)
    with pytest.raises(RunRefused, match=message):
        asyncio.run(runs.run(100, client, tmp_path / "runs", finished))
    assert not cli.calls


def test_the_finished_runs_must_hold(finished, tmp_path, monkeypatch):
    source = asyncio.run(runs.check_finished(100, finished))
    assert source["run_id"] == "noreuse-model-seed-100-arm-C"
    with pytest.raises(ValueError, match="not complete"):
        asyncio.run(runs.check_finished(100, tmp_path))
    ours = tmp_path / "finished"
    shutil.copytree(finished, ours)
    cached = next(
        path for path in sorted((ours / "model-cache").glob("*/*.json"))
        if json.loads(path.read_text("utf-8"))["determinants"]["scope"] == source["run_id"]
    )  # fmt: skip
    entry = json.loads(cached.read_text("utf-8"))
    cached.unlink()
    with pytest.raises(RunRefused, match="not every answer"):
        asyncio.run(runs.check_finished(100, ours))
    entry["reply"]["answer"]["risk"] = 100 - entry["reply"]["answer"]["risk"]
    cached.write_text(json.dumps(entry), encoding="utf-8")
    with pytest.raises(RunRefused, match="do not give its saved decisions"):
        asyncio.run(runs.check_finished(100, ours))
    # Another prompt than the pinned one is named as that, not as a missing answer.
    monkeypatch.setattr("rta.detect.agents.SYSTEM", "another prompt")
    with pytest.raises(PinMismatch, match="system prompt"):
        asyncio.run(runs.check_finished(100, finished))
    assert main(["secondmodel", "plan", "--finished", str(finished)]) == 2  # a refusal, not a crash


# ----- the rows -----------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [NORMAL, NO_REUSE])
def test_with_rules_agents_the_rows_are_those_of_the_first_count(kind, monkeypatch):
    monkeypatch.setattr(runs, "CUTOFFS", dict.fromkeys(ROWS, second.CUTOFF))
    world = second.read(kind, 100)
    for row in ROWS:
        ours = asyncio.run(runs.replay(world, row, make_agents("rules")))
        theirs = asyncio.run(second.replay_offline(world, row))
        assert (ours.decisions, ours.traces) == (theirs.decisions, theirs.traces), row


def test_what_the_rows_ask():
    """The page's sentences about one answer per question, on one world of each kind."""
    asked: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for kind in (NORMAL, NO_REUSE):
        world = second.read(kind, 100)
        for row in (ONE, WITHOUT, TODAY, REBUILD):
            planner = ModelClient(None, cache_mode="off")
            agents = make_agents("model", planner, run_id="plan")
            asyncio.run(planner.prefetch(lambda w=world, r=row, a=agents: runs.replay(w, r, a)))
            # What detector 1 asks in (c) and (b) is among these; it names events up to the handover.
            until = second.handover(world)
            early = {e["event_id"] for e in world.events if epoch(e["ts"]) <= until}
            asked[kind, row] = {
                (q.channel, q.prompt) for q in planner.take_collected()
                if row == ONE or not set(json.loads(q.prompt)["events"]) <= early
            }  # fmt: skip
            if row in (TODAY, REBUILD):
                first = {(q.channel, q.prompt) for q in _questions(world, row)} - asked[kind, row]
                assert first
                assert first <= asked[kind, ONE]
                assert first <= asked[NORMAL, ONE]
        assert asked[kind, WITHOUT] == asked[kind, TODAY]
        differ = asked[kind, REBUILD] - asked[kind, TODAY]
        assert differ
        assert all(json.loads(prompt)["verified_patterns"] for _, prompt in differ)
    finished_run = asked[NO_REUSE, ONE]
    for kind in (NORMAL, NO_REUSE):
        assert not finished_run & (asked[kind, WITHOUT] | asked[kind, REBUILD])


def _questions(world, row):
    planner = ModelClient(None, cache_mode="off")
    agents = make_agents("model", planner, run_id="plan")
    asyncio.run(planner.prefetch(lambda: runs.replay(world, row, agents)))
    return planner.take_collected()


# ----- a run --------------------------------------------------------------------------------------


def test_a_run_writes_no_outcome_and_is_never_made_again(made, finished, tmp_path, monkeypatch):
    monkeypatch.setenv("RTA_MEKO_MODE", "live")  # not read: the memory is always a new FakeMeko
    folder, _ = made
    summary = summary_of(folder)
    assert not re.search(r"caught|flagged|fp_|score", json.dumps(summary))
    assert summary["model"]["no_fallback"] is True
    assert summary["model"]["prefetch"]["misses"] == 0  # the questions do not depend on the answers
    assert (
        summary["all_starts"]["calls"] == summary["all_starts"]["answered"] == summary["model"]["cli_calls"]
    )
    # The one detector without reuse is the finished run, decision by decision.
    ours, theirs = (
        [(d["event_id"], d["score"], d["action"]) for d in lines(path)]
        for path in (
            folder / "second-model-seed-100" / "no_reuse.one_detector.decisions.jsonl",
            finished / "noreuse-model" / "noreuse-model-seed-100-arm-C" / "decisions.jsonl",
        )
    )
    assert ours == theirs
    assert max(d["ts"] for path in folder.glob("*/*.decisions.jsonl") for d in lines(path)) < (
        "2026-11-24T00:00:00Z"  # the first day of wave 3
    )
    cli = Cautious()
    with pytest.raises(RunRefused, match="never run again"):
        asyncio.run(runs.run(100, strict_client(cli, tmp_path), folder, finished))
    assert not cli.calls


def test_each_question_is_asked_once_and_none_that_the_finished_run_answered(made, finished):
    folder, cli = made
    assert len(cli.calls) == sum(summary_of(folder, seed)["model"]["cli_calls"] for seed in TWO)
    answered = {
        (entry["determinants"]["scope"][-9:-6], entry["determinants"]["prompt"])
        for path in (finished / "model-cache").glob("*/*.json")
        for entry in [json.loads(path.read_text("utf-8"))]
    }
    first = summary_of(folder)["model"]["cli_calls"]
    for seed, calls in (("100", cli.calls[:first]), ("105", cli.calls[first:])):
        assert len(calls) == len(set(calls))
        assert not {(seed, prompt) for prompt in calls} & answered
        assert summary_of(folder, int(seed))["finished_run"]["answers_used"] == sum(
            scope == seed for scope, _ in answered
        )


def test_the_command_checks_first_stops_at_a_failure_and_goes_on(
    two_worlds, made, finished, tmp_path, capsys, monkeypatch
):
    broken, fine = Cautious(), Cautious()

    def after_forty(system, prompt, schema):
        if len(broken.calls) == 40:
            return CliReply("refusal", detail="refused")
        return Cautious.call(broken, system, prompt, schema)

    broken.call = after_forty
    unused = Cautious()
    clients = iter([strict_client(cli, tmp_path) for cli in (unused, broken, fine, unused)])
    monkeypatch.setattr("rta.commands._model.client_from_args", lambda args: next(clients))
    command = ["secondmodel", "run", "--out", str(tmp_path / "runs")]
    # No finished runs, or only one of them: a refusal before the first call.
    half = tmp_path / "half"
    shutil.copytree(finished, half)
    shutil.rmtree(half / "noreuse-model" / "noreuse-model-seed-105-arm-C")
    assert main([*command, "--finished", str(half)]) == 2
    assert "noreuse-model-seed-105-arm-C: not complete" in capsys.readouterr().out
    assert not unused.calls
    command += ["--finished", str(finished)]
    assert main(command) == 3
    said = capsys.readouterr().out
    assert "second-model-seed-100: failed: " in said
    assert not list((tmp_path / "runs").glob("second-*"))
    kept = len(AnswerCache(tmp_path / "cache"))
    assert 30 < kept <= 40
    assert main(command) == 0
    said = capsys.readouterr().out
    summary = summary_of(tmp_path / "runs")
    used = summary["finished_run"]["answers_used"]
    assert f"{kept} answers from an earlier start, {used} from the finished run" in said
    assert not re.search(r"caught|flagged", said)
    assert summary["all_starts"]["starts"] == 2
    assert summary["all_starts"]["answered_more_than_once"] == 0
    # The same answers, so the same run as one that never failed.
    assert summary["sha256"] == summary_of(made[0])["sha256"]
    assert used == summary_of(made[0])["finished_run"]["answers_used"]
    assert main(command) == 0  # nothing is left to do
    assert capsys.readouterr().out.count("complete, not run again") == 2
    assert not unused.calls
    monkeypatch.setattr(runs, "DEFAULT_LOG_DIR", tmp_path / "log")
    assert main(["secondmodel", "status", "--out", str(tmp_path / "runs")]) == 0
    said = capsys.readouterr().out
    assert "2 of 2 runs are complete" in said
    assert not re.search(r"caught|flagged", said)


# ----- the count ----------------------------------------------------------------------------------


def test_the_count_is_the_count_by_hand(made, report):
    for kind, found in report["kinds"].items():
        for row in found["worlds"]:
            world = second.read(kind, row["seed"])
            start = second.handover(world)
            victims = {
                c["victim_account_id"]
                for c in second.generate_stress(row["seed"], second.KINDS[kind]).campaigns
            }
            genuine = {a["account_id"] for a in world.accounts} - victims
            assert row["genuine_customers"] == len(genuine) == 134
            returning = [c for c in world.truth.campaigns if c["wave"] == 2]
            assert len(returning) == 6
            for name in ROWS:
                folder = made[0] / f"second-model-seed-{row['seed']}"
                decisions = lines(folder / f"{kind}.{name}.decisions.jsonl")
                cutoff = 88 if name == WITHOUT else 89
                flagged = {d["event_id"] for d in decisions if d["score"] >= cutoff}
                customers = {
                    d["account_id"] for d in decisions
                    if d["event_id"] in flagged and epoch(d["ts"]) > start
                }  # fmt: skip
                assert row["genuine_flagged"]["model"][name] == len(customers & genuine)
                assert row["at_cutoff"][str(cutoff)][name]["flagged"] == len(customers & genuine)
                for campaign, counted in zip(returning, row["campaigns"], strict=True):
                    ids = campaign["event_ids"]
                    before = ids[: ids.index(campaign["completion"]["event_id"])]
                    assert counted["campaign_id"] == campaign["campaign_id"]
                    assert (counted["model"][name] is not None) == bool(flagged & set(before))
    # The scripted model is more sure of itself when a pattern matches, so there is something to count.
    caught = report["kinds"][NO_REUSE]["total"]["caught"]["model"]
    assert caught[REBUILD] > caught[WITHOUT]
    assert report["kinds"][NO_REUSE]["total"]["evidence"][REBUILD]["behaviour"] > 0
    assert report["kinds"][NORMAL]["total"]["evidence"][IDENTIFIERS]["indicator"] > 0


def test_the_rules_agents_side_is_the_first_count(report):
    first = json.loads(count.RULES.read_text("utf-8"))["kinds"]
    for kind, found in report["kinds"].items():
        theirs = {w["seed"]: w for w in first[kind]["worlds"]}
        for row in found["worlds"]:
            assert row["genuine_flagged"]["rules"] == theirs[row["seed"]]["genuine_flagged"]
            assert [c["rules"] for c in row["campaigns"]] == [
                {name: c[name] for name in ROWS} for c in theirs[row["seed"]]["campaigns"]
            ]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s["cutoffs"].update(rebuild=72), r"not the run of the rule \(cutoffs\)"),
        (lambda s: s["worlds"]["normal"].update(events=1), "worlds"),
        (lambda s: s["sha256"].popitem(), "sha256"),
        (lambda s: s["model"].update(fallbacks=1), "fallback"),
        (lambda s: s["model"].update(strict=False), "not strict"),
        (lambda s: s["model"].update(cache="off"), "not kept for this run alone"),
        (lambda s: s["model"]["pin"].update(model="claude-haiku-5-5"), "model pin model"),
    ],
)
def test_a_run_whose_record_does_not_hold_is_refused(two_worlds, made, tmp_path, change, message):
    shutil.copytree(made[0], tmp_path / "runs")
    path = tmp_path / "runs" / "second-model-seed-105" / runs.SUMMARY
    summary = json.loads(path.read_text("utf-8"))
    change(summary)
    path.write_text(json.dumps(summary), encoding="utf-8")
    with pytest.raises(count.ScoreRefused, match=message):
        count.score(tmp_path / "runs")


def test_nothing_is_counted_before_every_run_is_complete(two_worlds, made, tmp_path, capsys):
    shutil.copytree(made[0], tmp_path / "runs")
    (tmp_path / "runs" / "second-model-seed-105" / runs.SUMMARY).unlink()
    assert main(["secondmodel", "score", "--out", str(tmp_path / "runs")]) == 2
    said = capsys.readouterr().out
    assert "1 of 2 runs are not complete, the first is second-model-seed-105" in said
    assert "caught" not in said


def made_up(seed: int, caught: dict[str, int], flagged: dict[str, int] | None = None) -> dict[str, Any]:
    """A world of 6 campaigns and 100 genuine customers. Each row catches its first ``caught[row]``."""
    model = {row: caught.get(row, 0) for row in ROWS}
    flags = {row: (flagged or {}).get(row, 0) for row in ROWS}
    side = {row: {"caught": 0, "flagged": 0} for row in ROWS}
    return {
        "seed": seed,
        "campaigns": [
            {"campaign_id": f"W2-0{i}", "playbook": "A5" if i < 3 else "A1",
             "model": {row: "behaviour" if i < n else None for row, n in model.items()},
             "rules": {row: "behaviour" if row == REBUILD and i < 1 else None for row in ROWS}}
            for i in range(6)
        ],
        "genuine_customers": 100,
        "genuine_flagged": {"model": flags, "rules": dict.fromkeys(ROWS, 0)},
        "at_cutoff": {str(c): side for c in count.SWEEP},
    }  # fmt: skip


def said_of(*worlds: dict[str, Any]) -> tuple[str, set[str], str]:
    t = count.total(worlds)
    return t["answer"], {p for p, holds in t["against_the_idea"].items() if holds}, " ".join(count._said(t))


def test_the_answer_and_what_counts_against_the_idea_follow_the_rule():
    fine = {ONE: 6, REBUILD: 5, TODAY: 1, WITHOUT: 1, PLAIN_LIST: 4}
    answer, points, said = said_of(*(made_up(s, fine) for s in range(20)))
    assert (answer, points) == ("helps", set())
    assert "**The signed patterns help.**" in said
    assert "(b) minus (c) is +80 (95% interval 80 to 80)" in said
    assert "Against the idea" not in said

    # Two worlds carry the whole difference: the interval reaches zero.
    few = [made_up(s, fine if s < 2 else {ONE: 6}) for s in range(20)]
    answer, points, said = said_of(*few)
    assert answer == "not shown"
    assert points == {
        "interval_reaches_zero", "less_than_half_of_the_way", "smaller_gain_than_with_rules_agents",
    }  # fmt: skip
    assert "do not show that the signed patterns help" in said
    assert "(b) gets 8 of the 118 catches that separate (c) from the one detector" in said

    # Better than (c) and worse than (a): the cutoff of (a) is lower, so this can happen.
    worse = {ONE: 6, REBUILD: 2, TODAY: 1, WITHOUT: 3, PLAIN_LIST: 2}
    answer, points, said = said_of(*(made_up(s, worse, {REBUILD: 6, WITHOUT: 4}) for s in range(20)))
    assert answer == "worse"
    assert points == {
        "no_more_caught", "less_than_half_of_the_way", "more_genuine_flagged",
        "over_1_point_more_false_alarms", "over_the_5_percent_limit", "one_playbook",
        "a_plain_list_does_as_well", "caught_only_without_it",
    }  # fmt: skip
    for words in (
        "With the signed patterns it did worse",
        "(b) catches no more than (a).",
        "(b) flags more genuine customers than (c) and (a).",
        "over one percentage point more genuine customers than (a)",
        "more than the study's limit of 5%",
        "20 of the 20 campaigns that (b) catches and (c) does not are one attack, A5, help-desk reset",
        "a plain list in place of Meko (e) catches 40, with 0 genuine customers flagged.",
        "(b) misses 20 campaigns that (a) catches.",
    ):
        assert words in said, words
    assert "What helps" not in said
    listed = said_of(*(made_up(s, fine | {PLAIN_LIST: 5}) for s in range(20)))
    assert (listed[0], listed[1]) == ("helps", {"a_plain_list_does_as_well"})
    assert "What helps is a shared store, and it need not be Meko." in listed[2]
    same = said_of(*(made_up(s, dict.fromkeys(ROWS, 2)) for s in range(20)))
    assert same[0] == "not shown"
    assert "(b) catches no more than (c) and no more than (a)." in same[2]
    assert "What helps" not in same[2]


# ----- the page -----------------------------------------------------------------------------------


def block(text: str) -> str:
    return text.split(count.START)[1].split(count.END)[0].strip("\n")


def test_the_page_has_the_result_of_the_committed_count():
    if not PUBLISHED.exists():
        assert block(TEXT) == count.NOT_RUN
        return
    published = json.loads(PUBLISHED.read_text("utf-8"))  # pragma: no cover - once it has run
    for found in published["kinds"].values():
        assert [row["seed"] for row in found["worlds"]] == list(range(100, 120))
        assert count.total(found["worlds"]) == found["total"]
    assert published["cutoffs"] == {"model": runs.CUTOFFS, "rules": 72}
    # The one detector without reuse is the published one, campaign by campaign.
    before = json.loads((DOCS / "results" / "no-reuse-model.json").read_text("utf-8"))["worlds"]
    assert [
        (row["seed"], c["campaign_id"], c["model"][ONE])
        for row in published["kinds"][NO_REUSE]["worlds"] for c in row["campaigns"]
    ] == [
        (row["seed"], c["campaign_id"], c["memory"])
        for row in before for c in row["campaigns"] if c["wave"] == 2
    ]  # fmt: skip
    assert block(TEXT) == count.result(published)


def test_publishing_writes_the_count_and_the_page_from_it(two_worlds, made, report, tmp_path):
    docs = tmp_path / "docs"
    (docs / "results").mkdir(parents=True)
    (docs / count.PAGE).write_text(TEXT, encoding="utf-8")
    shutil.copytree(made[0], tmp_path / "runs")
    command = ["secondmodel", "score", "--out", str(tmp_path / "runs"), "--publish", str(docs)]
    assert main(command) == 0
    page = (docs / count.PAGE).read_text("utf-8")
    kept = json.loads((docs / count.RESULT).read_text("utf-8"))
    assert kept == json.loads(json.dumps(report))
    assert block(page) == count.result(kept)
    assert "has not run yet" not in page
    # Nothing but the result changed, and a second time changes nothing.
    assert page.split(count.START)[0] == TEXT.split(count.START)[0]
    assert page.split(count.END)[1] == TEXT.split(count.END)[1]
    assert main(command) == 0
    assert (docs / count.PAGE).read_text("utf-8") == page


def test_every_table_has_the_false_alarms(report):
    said = count.result(report)
    tables = re.findall(r"((?:^.*\n){2})((?:^\|.*\|\n?)+)", said, re.MULTILINE)
    assert len(tables) == 10
    assert all(re.search("[Gg]enuine (customers )?flagged", before + table) for before, table in tables)
    changed = copy.deepcopy(report)
    changed["kinds"][NORMAL]["total"]["genuine_flagged"]["model"][REBUILD] += 1
    assert count.result(changed) != said


def test_the_page_s_numbers_of_the_first_count():
    kinds = json.loads(count.RULES.read_text("utf-8"))["kinds"]
    totals = [kinds[kind]["total"] for kind in (NORMAL, NO_REUSE)]
    caught = [[t["caught"][row] for row in (REBUILD, TODAY, WITHOUT)] for t in totals]
    split = [t["rebuild_against_no_rebuild"] for t in totals]
    gained = [s["caught_only_with_it"] for s in split]
    resets = [s["caught_only_with_it_by_playbook"]["A5"] for s in split]
    for said in (
        f"the second detector caught {caught[0][0]} before the harm with the signed patterns, {caught[0][1]}"
        f" on the same Meko without them and {caught[0][2]} without Meko",
        f"it caught {caught[1][0]}, {caught[1][1]} and {caught[1][2]}",
        f"{gained[0]} campaigns in the normal worlds, {gained[1]} without reuse",
        f"{resets[0]} of their {gained[0]} extra catches and {resets[1]} of their {gained[1]} are one attack",
        f"There the rules agents caught {caught[0][2]} of 120 without any memory",
    ):
        assert said in WORDS, said


def test_the_plan_calls_nothing_and_counts_what_a_run_asks(two_worlds, made, finished, capsys, monkeypatch):
    monkeypatch.setattr(ModelClient, "_call", None)
    assert main(["secondmodel", "plan", "--finished", str(finished)]) == 0
    said = capsys.readouterr().out
    assert "2 finished runs replayed from their saved answers" in said
    planned = {
        line.split()[0]: list(map(int, line.split()[1:])) for line in said.splitlines() if "-seed-" in line
    }
    for seed in TWO:
        summary = summary_of(made[0], seed)
        used, calls = summary["finished_run"]["answers_used"], summary["model"]["cli_calls"]
        assert planned[runs.run_id_for(seed)] == [used + calls, used, calls]


@pytest.mark.parametrize("part", range(4))
def test_the_page_s_calls_are_those_of_the_plan(part, monkeypatch):
    """All 20 worlds, in four parts for the test workers. The parts' sums are written here."""
    expected = PARTS[part]
    monkeypatch.setattr(runs, "SEEDS", runs.SEEDS[part::4])
    rows = asyncio.run(runs.plan())
    assert tuple(sum(row[key] for row in rows) for key in ("questions", "finished", "calls")) == expected
    questions, known, calls = map(sum, zip(*PARTS, strict=True))
    for said in (
        f"| each question once per world | {questions:,} |",
        f"| of these, answered in the finished runs | {known:,} |",
        f"| **to ask** | **{calls:,}** |",
        f"`plan` counts **{calls:,} calls** before retries",
    ):
        assert said in TEXT, said


# Questions, those the finished runs answered, and calls.
PARTS = ((2841, 1121, 1720), (2643, 1081, 1562), (2830, 1192, 1638), (2929, 1099, 1830))


def test_every_command_of_the_page_is_one_rta_takes():
    given = parsed(TEXT)
    ours = [args.action for args in given if args.command == "secondmodel"]
    assert set(ours) == {"plan", "run", "status", "score"}
    assert {args.command for args in given} == {"secondmodel", "model"}
