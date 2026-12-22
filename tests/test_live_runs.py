"""The live arm path (rta.detect.live), always through its dry run on FakeMeko: no live Meko call,
no quota, no model (rules agents, or the fake CLI of tests/test_model_mode.py)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from rta.config import Settings
from rta.detect import live
from rta.detect.live import LiveOptions, LiveRunFailed, pool_for, run_live_world
from rta.detect.live_log import LiveLog, LiveRunRefused
from rta.memory import FakeMeko, QuotaLedger, TransportFailed
from rta.memory.errors import LedgerCorrupt

COSTS = {"turns": 300, "memory_search": 300, "context_search": 300, "memory_add": 300}
SEED = 100  # a development world: rta run --live-dry-run takes it, and so does a live run


def options(tmp_path: Path, **changes) -> LiveOptions:
    values = {"costs": COSTS, "portal": None, "dry_run": True, "dry_dir": tmp_path / "dry"}
    return LiveOptions(**{**values, **changes})


def run(tmp_path: Path, **kwargs):
    opts = kwargs.pop("opts", None) or options(tmp_path)
    return asyncio.run(run_live_world(SEED, tmp_path / "out", opts, settings=Settings(), **kwargs))


def log_lines(tmp_path: Path) -> list[dict]:
    path = tmp_path / "dry" / "meko-live-runs.jsonl"
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def test_a_dry_run_takes_the_whole_live_path(tmp_path):
    result = run(tmp_path)
    assert result["status"] == "completed"
    assert result["repeat_of"] is None
    assert result["run_id"].startswith(f"seed-{SEED}-memory-patterns-rules-")
    assert len(result["runs"]) == 1
    # New datapacks, recorded in the live-run log, and probed empty.
    packs = set(result["datapacks"].values())
    assert LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").retired() == packs
    probes = result["probes"]
    assert probes["memory_search"]["hits"] == 0
    assert probes["context_search"]["hits"] == 0
    assert probes["memory_count"] == {"signals": 0, "patterns": 0}
    # The allocation is ceil(1.25 x cost), the run's caps; the probes count against it.
    assert result["allocation"]["memory_search"] == 375
    used = result["used_in_run"]
    assert used["memory_search"] == result["stats"]["memory_recalls"] // 2 + 3  # 1 search, 2 counts
    assert result["reconciliation"]["turns"]["portal"] is None  # a dry run has no portal reading
    directory = Path(result["directory"])
    for name in ("decisions.jsonl", "trace.jsonl", "summary.json", "live.json", "meko-attempts.jsonl"):
        assert (directory / name).is_file()
    saved = json.loads((directory / "live.json").read_text("utf-8"))
    assert saved["status"] == "completed"
    assert saved["datapacks"] == result["datapacks"]
    # One line per datapack, written as soon as Meko returned it.
    events = [line["event"] for line in log_lines(tmp_path)]
    assert events == ["start", "datapacks", "datapacks", *["probes"] * 4, "end"]  # a probe line per result


def test_a_world_with_a_complete_run_needs_a_declared_rerun(tmp_path):
    first = run(tmp_path)
    with pytest.raises(LiveRunRefused, match="complete live run"):
        run(tmp_path)
    again = run(tmp_path, opts=options(tmp_path, rerun="changed the prefilter"))
    assert again["run_id"] != first["run_id"]
    assert not set(again["datapacks"].values()) & set(first["datapacks"].values())
    with pytest.raises(LiveRunRefused, match="needs its reason"):
        run(tmp_path, opts=options(tmp_path, rerun="  "))


def _fail_first(monkeypatch, tool: str, error: Exception | None = None, reply=None):
    """FakeMeko answers the first call of ``tool`` with ``error`` (or ``reply``), then as usual."""
    original = getattr(FakeMeko, f"_{tool}")
    seen = {"n": 0}

    def patched(self, args):
        seen["n"] += 1
        if seen["n"] == 1:
            if error is not None:
                raise error
            return reply(args)
        return original(self, args)

    monkeypatch.setattr(FakeMeko, f"_{tool}", patched)
    return seen


def test_a_write_in_doubt_fails_the_run_logs_its_keys_and_is_repeated_once(tmp_path, monkeypatch):
    _fail_first(monkeypatch, "memory_add", TransportFailed("memory_add", "connection lost"))
    result = run(tmp_path)
    failed, repeat = result["runs"]
    assert failed["status"] == "failed"
    assert "write in doubt" in failed["reason"]
    assert repeat["status"] == "completed"
    assert repeat["repeat_of"] == failed["run_id"]
    assert repeat["run_id"] != failed["run_id"]
    record = json.loads((Path(failed["directory"]) / "live.json").read_text("utf-8"))
    assert record["writes_in_doubt"]
    assert record["writes_in_doubt"][0]["kind"] == "write"
    assert record["retired_by_doubt"]
    assert (Path(failed["directory"]) / "writes-in-doubt.json").is_file()
    # The repeat used new datapacks; both pairs are retired.
    assert not set(result["datapacks"].values()) & set(record["datapacks"].values())
    ends = [line for line in log_lines(tmp_path) if line["event"] == "end"]
    assert ends[0]["pending"] == record["writes_in_doubt"]
    assert ends[0]["status"] == "failed"
    # The world now has its complete run.
    with pytest.raises(LiveRunRefused):
        run(tmp_path)


def test_a_failed_probe_is_an_infrastructure_failure(tmp_path, monkeypatch):
    _fail_first(monkeypatch, "datapack_describe", reply=lambda args: {"datapack_id": args["datapack_id"],
                                                                      "memory_count": 3})  # fmt: skip
    result = run(tmp_path)
    failed, repeat = result["runs"]
    assert failed["reason"] == "failed probe: a new datapack holds memories"
    assert repeat["status"] == "completed"
    # The failed probe's results are kept with the run (L2: "their results are logged").
    record = json.loads((Path(failed["directory"]) / "live.json").read_text("utf-8"))
    assert record["probes"]["memory_count"]["signals"] == 3
    assert record["probes"]["memory_search"]["hits"] == 0


def test_a_second_failure_leaves_the_pair_missing(tmp_path, monkeypatch):
    original = FakeMeko._datapack_describe
    monkeypatch.setattr(
        FakeMeko, "_datapack_describe", lambda self, args: {**original(self, args), "memory_count": 1}
    )
    with pytest.raises(LiveRunFailed, match="holds memories"):
        run(tmp_path)
    runs = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()
    assert [r.status for r in runs] == ["failed", "failed"]
    assert runs[1].repeat_of == runs[0].run_id
    monkeypatch.setattr(FakeMeko, "_datapack_describe", original)
    with pytest.raises(LiveRunRefused, match="one repeat"):
        run(tmp_path)


@pytest.mark.parametrize("bucket", ["memory_search", "turns"])
def test_a_refusal_by_meko_s_account_cap_is_a_failure_not_a_degradation(tmp_path, monkeypatch, bucket):
    # Meko refuses a bucket long before the run's allocation is used.
    monkeypatch.setattr(live, "FakeMeko", lambda **kw: FakeMeko(quota={bucket: 5}, **kw))
    with pytest.raises(LiveRunFailed, match="not repeated"):
        run(tmp_path)
    (first,) = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()
    assert first.reason.startswith("refused by Meko's account cap before the run's allocation was used")
    assert "; not repeated: " in first.reason  # logged (no_repeat), so no later command repeats it
    assert not first.repeatable
    record = json.loads((tmp_path / "out" / first.run_id / "live.json").read_text("utf-8"))
    assert {r["bucket"] for r in record["account_cap_refusals"]} == {bucket}
    # Meko's refusal marks the bucket used up for the month: no repeat can get its allocation.
    with pytest.raises(LiveRunRefused, match="cannot be spent this month"):
        run(tmp_path)


def test_a_crash_in_the_process_is_repeated_at_once(tmp_path, monkeypatch):
    _fail_first(monkeypatch, "conversation_add_message", RuntimeError("bug"))
    result = run(tmp_path)
    failed, repeat = result["runs"]
    assert failed["reason"].startswith("crash: RuntimeError")
    assert repeat["status"] == "completed"
    assert repeat["repeat_of"] == failed["run_id"]


def test_an_interrupted_run_is_logged_and_its_next_start_is_the_repeat(tmp_path, monkeypatch):
    _fail_first(monkeypatch, "conversation_add_message", KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path)
    runs = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()
    assert len(runs) == 1
    assert runs[0].reason.startswith("interrupted: KeyboardInterrupt")
    result = run(tmp_path)
    assert result["repeat_of"] == runs[0].run_id


def test_a_run_that_never_ended_counts_as_failed(tmp_path):
    log = LiveLog(tmp_path / "log.jsonl")
    world = "seed-100/memory-patterns/rules/live"
    log.start("run-1", world, log.slot(world))
    log.add_datapack("run-1", "pack-a")
    log.add_datapack("run-1", "pack-b")
    slot = log.slot(world)
    assert slot.repeat_of == "run-1"
    log.start("run-2", world, slot)
    first = log.runs()[0]
    assert first.status == "failed"
    assert first.reason.startswith("crash")
    with pytest.raises(LiveRunRefused, match="never used again"):
        log.add_datapack("run-2", "pack-b")
    assert log.runs()[1].datapacks == ["pack-b"]  # recorded anyway, so it stays retired
    with pytest.raises(LiveRunRefused, match="never used again"):
        log.add_datapack("run-2", "setup-pack", forbidden={"setup-pack"})
    with pytest.raises(LiveRunRefused, match="started and is going"):
        log.add_datapack("run-1", "pack-c")
    with pytest.raises(LiveRunRefused, match="new one"):
        log.start("run-2", "other", log.slot("other"))


def test_only_one_live_world_runs_at_a_time(tmp_path):
    log = LiveLog.beside(tmp_path / "dry" / "ledger.jsonl")
    with log.running(), pytest.raises(LiveRunRefused, match="one runs at a time"):
        run(tmp_path)
    assert run(tmp_path)["status"] == "completed"  # released when the first holder ended


@pytest.mark.parametrize(
    "lines",
    [
        # A second start of one run would hide the first one's datapacks.
        [{"event": "start", "run": "r", "world": "w"}, {"event": "datapacks", "run": "r", "ids": ["p"]},
         {"event": "start", "run": "r", "world": "w"}],
        # A string where the list of ids belongs.
        [{"event": "start", "run": "r", "world": "w"}, {"event": "datapacks", "run": "r", "ids": "pack"}],
        # Two ends of one run, a line for a run that never started, an unknown event.
        [{"event": "start", "run": "r", "world": "w"}, {"event": "end", "run": "r", "status": "failed"},
         {"event": "end", "run": "r", "status": "completed"}],
        [{"event": "datapacks", "run": "x", "ids": ["p"]}],
        [{"event": "start", "run": "r", "world": "w"}, {"event": "end", "run": "r", "status": "done"}],
        [{"event": "start", "run": "r", "world": "w"}, {"event": "paused", "run": "r"}],
    ],
)  # fmt: skip
def test_a_malformed_live_run_log_fails_closed(tmp_path, lines):
    path = tmp_path / "log.jsonl"
    path.write_text("".join(json.dumps({"ts": "2026-12-14T00:00:00Z", **line}) + "\n" for line in lines))
    with pytest.raises(LiveRunRefused, match="unreadable"):
        LiveLog(path).retired()


def test_a_repeat_comes_before_any_other_run(tmp_path):
    log = LiveLog(tmp_path / "log.jsonl")
    log.start("a-1", "a", log.slot("a"))
    log.end("a-1", "failed", reason="x", repeatable=True)
    log.start("b-1", "b", log.slot("b"))
    with pytest.raises(LiveRunRefused, match="immediately after"):
        log.slot("a")


def test_an_unreadable_live_run_log_refuses_everything(tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_text('{"event": "start"}\n', "utf-8")
    with pytest.raises(LiveRunRefused, match="unreadable"):
        LiveLog(path).retired()


def test_the_run_must_fit_the_month_s_balance(tmp_path):
    with pytest.raises(LiveRunRefused, match="below the run's allocation"):
        run(tmp_path, opts=options(tmp_path, costs={**COSTS, "memory_search": 2100}))
    assert not (tmp_path / "dry" / "meko-live-runs.jsonl").exists()


def test_the_balance_is_checked_after_the_portal_reading(tmp_path):
    portal = {"turns": 9000, "memory_search": 0, "context_search": 0, "memory_add": 0}
    with pytest.raises(LiveRunRefused, match="balance in turns"):
        run(tmp_path, opts=options(tmp_path, portal=portal))
    assert not (tmp_path / "dry" / "meko-live-runs.jsonl").exists()


@pytest.mark.parametrize(
    "bad",
    [
        {"adjust": 0, "portal": 0},
        {"adjust": 2, "portal": 1},
        {"adjust": 1, "portal": 5, "exhausted": True},
        {"adjust": 1, "portal": 5, "tool": "memory_search"},
        {"portal": 5},
        {"portal": 5, "tool": "memory_search"},
    ],
)
def test_a_malformed_reconciliation_record_fails_closed(tmp_path, bad):
    path = tmp_path / "ledger.jsonl"
    path.write_text(json.dumps({"ts": "2026-12-14T00:00:00Z", "bucket": "turns", **bad}) + "\n", "utf-8")
    with pytest.raises(LedgerCorrupt):
        QuotaLedger(path).used("turns")


def test_reconciliation_takes_the_larger_count(tmp_path):
    path = tmp_path / "ledger.jsonl"
    ledger = QuotaLedger(path)
    for _ in range(5):
        ledger.reserve("memory_search")
    assert ledger.reconcile("memory_search", 3) == {"ledger": 5, "portal": 3, "added": 0}
    assert ledger.reconcile("memory_search", 12) == {"ledger": 5, "portal": 12, "added": 7}
    assert QuotaLedger(path).used("memory_search") == 12  # every ledger on the file counts it
    with pytest.raises(ValueError, match="whole number"):
        ledger.reconcile("memory_search", -1)
    with pytest.raises(ValueError, match="not a metered bucket"):
        ledger.reconcile("search", 1)


def test_a_dry_run_reconciles_the_owner_s_portal_reading(tmp_path):
    portal = {"turns": 40, "memory_search": 2, "context_search": 0, "memory_add": 7}
    result = run(tmp_path, opts=options(tmp_path, portal=portal))
    assert result["reconciliation"]["turns"] == {"ledger": 0, "portal": 40, "added": 40}
    assert QuotaLedger(tmp_path / "dry" / "ledger.jsonl").used("turns") >= 40


def _live_settings(monkeypatch, mode: str = "live") -> Settings:
    monkeypatch.setenv("RTA_MEKO_MODE", mode)
    monkeypatch.setenv("MEKO_API_KEY", "test-key-never-sent")
    monkeypatch.setenv("RTA_DATAPACK_SIGNALS", "00000000-0000-4000-8000-000000000001")
    monkeypatch.setenv("RTA_DATAPACK_PATTERNS", "00000000-0000-4000-8000-000000000002")
    return Settings()


@pytest.mark.parametrize("confirmed", [False, True])
def test_live_meko_is_refused_in_the_tests_and_without_confirmation(tmp_path, monkeypatch, confirmed):
    settings = _live_settings(monkeypatch)
    opts = options(tmp_path, dry_run=False, confirmed=confirmed, portal=dict.fromkeys(COSTS, 0))
    with pytest.raises(LiveRunRefused) as refused:
        asyncio.run(run_live_world(SEED, tmp_path / "out", opts, settings=settings))
    assert "never called from the tests" in str(refused.value)
    assert not (tmp_path / "out").exists()


def test_the_live_refusals_that_need_no_call(tmp_path, monkeypatch):
    settings = _live_settings(monkeypatch)
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    check = live.check_live_allowed
    base = options(tmp_path, dry_run=False, confirmed=True, portal=dict.fromkeys(COSTS, 0))
    with pytest.raises(LiveRunRefused, match="--live-confirm"):
        check(SEED, "patterns", settings, options(tmp_path, dry_run=False, portal=base.portal), None)
    check(
        0, "patterns", settings, base, None
    )  # a tuning world runs live as a guided run (docs/live-tuning.md)
    with pytest.raises(LiveRunRefused, match="portal"):
        check(SEED, "patterns", settings, options(tmp_path, dry_run=False, confirmed=True), None)
    with pytest.raises(LiveRunRefused, match="cost per bucket"):
        check(SEED, "patterns", settings, options(tmp_path, dry_run=False, confirmed=True, costs={},
                                                  portal=base.portal), None)  # fmt: skip
    with pytest.raises(LiveRunRefused, match="no Meko call"):
        check(SEED, "off", settings, base, None)
    with pytest.raises(LiveRunRefused, match="record or live"):
        check(SEED, "patterns", Settings(_env_file=None, RTA_MEKO_MODE="fake"), base, None)
    check(SEED, "patterns", settings, base, None)  # everything a live run needs is there


def test_live_runs_call_the_model_one_call_at_a_time_with_no_cache(tmp_path, monkeypatch):
    from rta.detect.model_client import ModelClient
    from tests.test_model_mode import FakeCli, client

    parallel, _ = client(FakeCli(by_input=True), parallel=4, strict=False)
    with pytest.raises(LiveRunRefused, match="one call at a time"):
        run(tmp_path, agents="model", runner=parallel)
    shared, _ = client(FakeCli(by_input=True), tmp_path, strict=False, cache_mode="shared")
    with pytest.raises(LiveRunRefused, match="no cached answers"):
        run(tmp_path, agents="model", runner=shared)

    async def no_prefetch(self, replay):
        raise AssertionError("a live run never prefetches")

    monkeypatch.setattr(ModelClient, "prefetch", no_prefetch)
    cli = FakeCli(by_input=True)
    made, _ = client(cli, strict=False)
    result = run(tmp_path, agents="model", runner=made)
    assert result["status"] == "completed"
    assert cli.calls
    assert result["stats"]["model"]["views_asked"] >= len(cli.calls)


def test_rta_run_takes_the_dry_run_and_refuses_live_options_without_it(tmp_path, capsys):
    from rta.cli import main

    out = tmp_path / "out"
    costs = [arg for bucket, n in COSTS.items() for arg in ("--cost", f"{bucket}={n}")]
    assert main(["run", "--seed", str(SEED), "--live-dry-run", "--out", str(out), *costs]) == 0
    assert "completed" in capsys.readouterr().out
    assert main(["run", "--seed", str(SEED), "--live-dry-run", "--out", str(out), *costs]) == 2
    assert "complete live run" in capsys.readouterr().out
    assert main(["run", "--live-confirm", "--out", str(out)]) == 2
    assert "need RTA_MEKO_MODE" in capsys.readouterr().out
    assert main(["run", "--seed", str(SEED), "--out", str(out)]) == 2
    assert main(["run", "--seed", str(SEED), "--live-dry-run", "--fit", "--out", str(out), *costs]) == 2


def test_rta_live_reserves_the_study_s_quota_and_lists_the_runs(tmp_path, monkeypatch, capsys):
    from rta.cli import main

    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("RTA_LEDGER_FILE", str(ledger))
    costs = [arg for bucket, n in COSTS.items() for arg in ("--cost", f"{bucket}={n}")]
    assert main(["live", "reserve", "--month", "2099-01", "--worlds", "3", *costs]) == 0
    # (3 worlds + 2 repeats) x ceil(1.25 x 300)
    assert QuotaLedger(ledger).reserved("study", "memory_search", "2099-01") == 5 * 375
    assert QuotaLedger(ledger).reserved("study", "kb_search", "2099-01") == 0
    capsys.readouterr()
    assert main(["live", "reserve", "--month", "2099-01", "--worlds", "9", *costs]) == 2
    assert "not reserved" in capsys.readouterr().out
    assert main(["live", "reserve", "--month", "2099-01", "--worlds", "1", "--cost", "nonsense"]) == 2
    # A new reservation replaces the old one in every bucket: one that now costs nothing is released.
    cheaper = [
        arg for bucket, n in {**COSTS, "memory_search": 0}.items() for arg in ("--cost", f"{bucket}={n}")
    ]
    assert main(["live", "reserve", "--month", "2099-01", "--worlds", "3", *cheaper]) == 0
    assert QuotaLedger(ledger).reserved("study", "memory_search", "2099-01") == 0
    assert QuotaLedger(ledger).reserved("study", "turns", "2099-01") == 5 * 375
    assert main(["live", "runs"]) == 0
    assert "no live run yet" in capsys.readouterr().out
    log = LiveLog.beside(ledger)
    log.start("run-1", "w", log.slot("w"))
    log.add_datapack("run-1", "pack-a")
    assert main(["live", "runs"]) == 0
    printed = capsys.readouterr().out
    assert "run-1" in printed
    assert "never ended" in printed
    assert "retired datapack pack-a" in printed


def test_arm_b_s_shape_gets_one_new_datapack_and_probes_it_alone(tmp_path):
    result = asyncio.run(run_live_world(SEED, tmp_path / "out", options(tmp_path), memory="signals",
                                        settings=Settings()))  # fmt: skip
    assert result["status"] == "completed"
    assert result["datapacks"]["patterns"] is None
    assert LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").retired() == {result["datapacks"]["signals"]}
    assert set(result["probes"]) == {"memory_search", "memory_count"}
    assert result["probes"]["memory_count"] == {"signals": 0}
    assert result["used_in_run"]["context_search"] == 0


def test_a_reconciliation_record_must_still_match_the_count_before_it(tmp_path):
    path = tmp_path / "ledger.jsonl"
    # Read from scratch: no attempt before it, so +1 cannot make 8999.
    path.write_text(json.dumps({"ts": "2026-12-14T00:00:00Z", "bucket": "turns", "adjust": 1,
                                "portal": 8999}) + "\n", "utf-8")  # fmt: skip
    with pytest.raises(LedgerCorrupt):
        QuotaLedger(tmp_path / "ledger.jsonl").used("turns")
    # Read incrementally: a ledger that counted earlier records checks the new one against them.
    good = tmp_path / "good.jsonl"
    ledger = QuotaLedger(good)
    ledger.reserve("conversation_add_message")
    ledger.reconcile("turns", 4)  # 1 + 3 = 4
    reader = QuotaLedger(good)
    assert reader.used("turns") == 4
    stamp = json.loads(good.read_text("utf-8").splitlines()[-1])["ts"]
    with good.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"ts": stamp, "bucket": "turns", "adjust": 2, "portal": 9}) + "\n")
    with pytest.raises(LedgerCorrupt):
        reader.used("turns")


def test_a_failure_writing_the_outputs_fails_the_run_and_is_repeated(tmp_path, monkeypatch):
    original = live._write_outputs
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")
        return original(*args, **kwargs)

    monkeypatch.setattr(live, "_write_outputs", flaky)
    result = run(tmp_path)
    failed, repeat = result["runs"]
    assert failed["reason"] == "crash: OSError"
    assert repeat["status"] == "completed"
    assert [r.status for r in LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()] == [
        "failed",
        "completed",
    ]


def test_rta_live_runs_tells_a_running_run_from_a_dead_one(tmp_path, monkeypatch, capsys):
    from rta.cli import main

    ledger = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("RTA_LEDGER_FILE", str(ledger))
    log = LiveLog.beside(ledger)
    with log.running():
        log.start("run-1", "w", log.slot("w"))
        assert main(["live", "runs"]) == 0
        assert "run-1 [w] first: running" in capsys.readouterr().out
    # Its process died (no end line, no run lock): a failed run, with no promise of a repeat.
    assert main(["live", "runs"]) == 0
    printed = capsys.readouterr().out
    assert "never ended (its process died: a failed run)" in printed
    assert "repeat" not in printed
    # The next live run takes the run lock and ends it as failed before anything else, so a
    # listing while that run is going never shows the dead run as running.
    with log.running():
        assert main(["live", "runs"]) == 0
        assert "run-1 [w] first: failed (crash: the run started and never ended)" in capsys.readouterr().out


def test_a_folder_that_cannot_be_written_does_not_stop_the_repeat(tmp_path, monkeypatch):
    original_outputs, original_dump = live._write_outputs, live.dumps_json
    state = {"outputs": 0, "dumps": 0}

    def outputs(*args, **kwargs):
        state["outputs"] += 1
        if state["outputs"] == 1:
            raise OSError("not writable")
        return original_outputs(*args, **kwargs)

    def dump(value):
        state["dumps"] += 1
        if state["dumps"] == 1:  # the failed run's own live.json cannot be written either
            raise OSError("not writable")
        return original_dump(value)

    monkeypatch.setattr(live, "_write_outputs", outputs)
    monkeypatch.setattr(live, "dumps_json", dump)
    result = run(tmp_path)
    failed, repeat = result["runs"]
    assert failed["status"] == "failed"
    assert repeat["status"] == "completed"
    runs = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()
    assert [r.status for r in runs] == ["failed", "completed"]  # the log holds the failure


def test_the_listing_reads_the_runs_and_the_run_lock_together(tmp_path, monkeypatch):
    fcntl = pytest.importorskip("fcntl")  # POSIX; Windows takes the same code path

    log = LiveLog(tmp_path / "log.jsonl")
    log.start("run-1", "w", log.slot("w"))
    seen = {}
    original = LiveLog.is_running

    def checked(self):
        # A run writes its end under the log's lock: it must be held while the run lock is read.
        with self.lock_path.open("a+b") as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                seen["held"] = True
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                seen["held"] = False
        return original(self)

    monkeypatch.setattr(LiveLog, "is_running", checked)
    runs, going = log.snapshot()
    assert seen == {"held": True}
    assert going is False
    assert runs[0].status is None


def test_a_live_model_failure_gives_no_advice_to_resume_from_cached_answers(tmp_path):
    from rta.detect.claude_cli import CliReply
    from tests.test_model_mode import FakeCli, client, ok

    cli = FakeCli(default=CliReply("transient", detail="timeout"))
    answer = cli.call
    # The model answers the check before each run (rta.detect.preflight), then no case of the run.
    cli.call = lambda system, prompt, schema: (
        ok()(prompt) if '"preflight"' in prompt else answer(system, prompt, schema)
    )
    made, _ = client(cli, strict=True)
    with pytest.raises(LiveRunFailed) as failed:
        run(tmp_path, agents="model", runner=made)
    runs = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()
    assert len(runs) == 2
    for entry in runs:
        assert entry.reason.startswith("model run failed: a ")
        assert "cached answers" not in entry.reason
    assert "cached answers" not in str(failed.value)


def test_a_bad_portal_reading_leaves_the_ledger_as_it_was(tmp_path):
    portal = {"turns": 9000, "typo": 1}
    with pytest.raises(LiveRunRefused, match="not a metered bucket"):
        run(tmp_path, opts=options(tmp_path, portal=portal))
    assert QuotaLedger(tmp_path / "dry" / "ledger.jsonl").used("turns") == 0


def test_the_cli_says_when_a_failed_run_s_files_could_not_be_written(tmp_path, monkeypatch, capsys):
    from rta.cli import main

    original = FakeMeko._datapack_describe
    monkeypatch.setattr(
        FakeMeko, "_datapack_describe", lambda self, args: {**original(self, args), "memory_count": 1}
    )

    def unwritable(value):
        raise OSError("not writable")

    monkeypatch.setattr(live, "dumps_json", unwritable)
    costs = [arg for bucket, n in COSTS.items() for arg in ("--cost", f"{bucket}={n}")]
    assert main(["run", "--seed", str(SEED), "--live-dry-run", "--out", str(tmp_path / "out"), *costs]) == 3
    printed = capsys.readouterr().out
    assert printed.count("its files could not be written") == 2
    assert "live.json, attempt log" not in printed


def test_the_cli_names_a_failed_run_s_missing_files_after_a_good_repeat(tmp_path, monkeypatch, capsys):
    from rta.cli import main

    original_describe, original_dump = FakeMeko._datapack_describe, live.dumps_json
    calls = {"describe": 0, "dump": 0}

    def describe(self, args):  # the first run's first probe finds a memory: a failed probe
        calls["describe"] += 1
        return {**original_describe(self, args), "memory_count": 1 if calls["describe"] == 1 else 0}

    def dump(value):  # and its live.json cannot be written
        calls["dump"] += 1
        if calls["dump"] == 1:
            raise OSError("not writable")
        return original_dump(value)

    monkeypatch.setattr(FakeMeko, "_datapack_describe", describe)
    monkeypatch.setattr(live, "dumps_json", dump)
    costs = [arg for bucket, n in COSTS.items() for arg in ("--cost", f"{bucket}={n}")]
    assert main(["run", "--seed", str(SEED), "--live-dry-run", "--out", str(tmp_path / "out"), *costs]) == 0
    printed = capsys.readouterr().out
    assert printed.count("its files could not be written") == 1
    assert "completed, repeat of" in printed


def test_a_run_that_never_ended_is_logged_with_its_pending_writes(tmp_path):
    from rta.memory.factory import WRITE_INDEX
    from rta.memory.gateway import WriteIndex

    log = LiveLog(tmp_path / "meko-live-runs.jsonl")
    world = "seed-100/memory-patterns/rules/live"
    with log.running():
        log.start("run-1", world, log.slot(world))
        log.add_datapack("run-1", "pack-a")
        log.add_datapack("run-1", "pack-b")
    writes = WriteIndex(tmp_path / WRITE_INDEX)
    assert writes.claim("pack-a", "run-1/k1")[0] == "claimed"  # its process died before the answer
    assert writes.claim("pack-z", "other/k2")[0] == "claimed"  # another datapack's: not this run's
    with log.running():
        pass
    end = log_lines_at(tmp_path / "meko-live-runs.jsonl")[-1]
    assert end["event"] == "end"
    assert end["status"] == "failed"
    assert end["reason"] == "crash: the run started and never ended, with a memory write in doubt"
    assert end["pending"] == [{"kind": "write", "datapack_id": "pack-a", "key": "run-1/k1"}]
    assert end["retired_by_doubt"] == ["pack-a"]
    assert log.slot(world).repeat_of == "run-1"


def test_an_unreadable_write_index_refuses_to_end_a_dead_run(tmp_path):
    from rta.memory.factory import WRITE_INDEX

    log = LiveLog(tmp_path / "meko-live-runs.jsonl")
    with log.running():
        log.start("run-1", "w", log.slot("w"))
    (tmp_path / WRITE_INDEX).write_text("not json\n", encoding="utf-8")
    with pytest.raises(LiveRunRefused, match="write index cannot be read"), log.running():
        pass
    assert log.runs()[0].status is None  # nothing was written; the run lock was let go
    assert not log.is_running()


def test_a_corrupt_ledger_refuses_the_run_before_anything_is_spent(tmp_path, capsys):
    from rta.cli import main

    dry = tmp_path / "out" / "live-dry-run"
    dry.mkdir(parents=True)
    (dry / "ledger.jsonl").write_text("not a record\n", encoding="utf-8")
    costs = [arg for bucket, n in COSTS.items() for arg in ("--cost", f"{bucket}={n}")]
    portal = [arg for bucket in COSTS for arg in ("--portal", f"{bucket}=0")]
    args = ["run", "--seed", str(SEED), "--live-dry-run", "--out", str(tmp_path / "out"), *costs, *portal]
    assert main(args) == 2
    assert (
        "live run refused (nothing was spent): the quota ledger cannot be reconciled"
        in capsys.readouterr().out
    )
    assert not (dry / "meko-live-runs.jsonl").exists() or LiveLog(dry / "meko-live-runs.jsonl").runs() == []


def log_lines_at(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def test_the_reconciliation_is_on_disk_before_anything_is_spent(tmp_path):
    run(tmp_path, opts=options(tmp_path, portal={b: 0 for b in COSTS}))
    start = log_lines(tmp_path)[0]
    assert start["event"] == "start"
    assert set(start["reconciliation"]) >= set(COSTS)
    assert start["reconciliation"]["turns"]["portal"] == 0
    assert start["allocation"]["turns"] == 375


def test_an_unreadable_write_index_leaves_a_failed_run_unfinished(tmp_path, monkeypatch):
    from rta.memory.errors import StorageFailed
    from rta.memory.factory import WRITE_INDEX

    _fail_first(monkeypatch, "datapack_describe", reply=lambda args: {"datapack_id": args["datapack_id"],
                                                                      "memory_count": 3})  # fmt: skip

    def unreadable(gateways):
        raise StorageFailed("the write index cannot be read")

    monkeypatch.setattr(live, "in_doubt_of", unreadable)
    with pytest.raises(LiveRunFailed, match="left unfinished") as caught:
        run(tmp_path)
    assert not caught.value.repeatable
    log = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl")
    assert [r.status for r in log.runs()] == [None]  # no end line: its pending writes are unknown
    index = tmp_path / "dry" / WRITE_INDEX
    kept = index.read_bytes() if index.exists() else b""
    index.write_text("not json\n", encoding="utf-8")
    with pytest.raises(LiveRunRefused, match="write index cannot be read"), log.running():
        pass
    index.write_bytes(kept)  # repaired: the next live run logs the run's end first
    with log.running():
        pass
    assert log.runs()[0].status == "failed"


def test_the_probe_results_are_on_disk_before_the_replay(tmp_path, monkeypatch):
    seen = {}

    async def replay(*args, **kwargs):  # the process would die here: what is on disk already?
        seen["runs"] = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()
        raise KeyboardInterrupt

    monkeypatch.setattr(live, "replay_world", replay)
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path)
    (entry,) = seen["runs"]
    assert entry.status is None
    assert entry.probes["memory_search"]["hits"] == 0
    assert entry.probes["memory_count"] == {"signals": 0, "patterns": 0}
    assert [line["event"] for line in log_lines(tmp_path)].count("probes") >= 3


def test_a_failed_probe_s_results_are_in_the_live_run_log(tmp_path, monkeypatch):
    _fail_first(monkeypatch, "datapack_describe", reply=lambda args: {"datapack_id": args["datapack_id"],
                                                                      "memory_count": 3})  # fmt: skip
    run(tmp_path)
    first = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()[0]
    assert first.status == "failed"
    assert first.probes["memory_count"]["signals"] == 3


def test_live_json_says_completed_only_once_the_log_does(tmp_path, monkeypatch):
    original = LiveLog.end

    def end(self, run_id, status, **kwargs):
        if status == "completed":
            raise OSError("the log cannot be written")
        return original(self, run_id, status, **kwargs)

    monkeypatch.setattr(LiveLog, "end", end)
    with pytest.raises(OSError, match="cannot be written"):
        run(tmp_path)
    (saved,) = [json.loads(p.read_text("utf-8")) for p in (tmp_path / "out").glob("*/live.json")]
    assert saved["status"] == live.UNCONFIRMED
    monkeypatch.setattr(LiveLog, "end", original)
    log = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl")
    with log.running():  # the next live run ends it as failed; its folder never said completed
        pass
    assert log.runs()[0].status == "failed"


def test_a_repeat_the_balance_refused_is_never_run_later(tmp_path, monkeypatch):
    original = live._check_balance
    calls = {"n": 0}

    def balance(*args):
        calls["n"] += 1
        if calls["n"] == 2:  # the check before the repeat: the month is short
            raise LiveRunRefused("balance below the run's allocation")
        return original(*args)

    _fail_first(monkeypatch, "datapack_describe", reply=lambda args: {"datapack_id": args["datapack_id"],
                                                                      "memory_count": 3})  # fmt: skip
    monkeypatch.setattr(live, "_check_balance", balance)
    with pytest.raises(LiveRunFailed, match="not repeated: balance below"):
        run(tmp_path)
    first = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl").runs()[0]
    assert not first.repeatable
    with pytest.raises(LiveRunRefused, match="not repeated"):  # the balance recovered: still no repeat
        run(tmp_path)


def test_an_interrupted_run_s_repeat_refused_by_the_balance_is_never_run(tmp_path, monkeypatch):
    log = LiveLog(tmp_path / "dry" / "meko-live-runs.jsonl")
    world = live.world_key(SEED, "patterns", "rules")
    with log.running():
        log.start("run-1", world, log.slot(world), extra={"allocation": live.allocation_for(COSTS)})
        log.end("run-1", "failed", reason="interrupted: KeyboardInterrupt", repeatable=True)
    original = live._check_balance

    def short(*args):
        raise LiveRunRefused("balance below the run's allocation")

    monkeypatch.setattr(live, "_check_balance", short)
    with pytest.raises(LiveRunRefused, match="balance below"):
        run(tmp_path)
    monkeypatch.setattr(live, "_check_balance", original)
    with pytest.raises(LiveRunRefused, match="not repeated"):
        run(tmp_path)


def test_a_later_repeat_needs_the_failed_run_s_allocation(tmp_path, monkeypatch):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(live, "replay_world", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path)
    monkeypatch.undo()
    typo = {**COSTS, "memory_search": 3000}
    with pytest.raises(LiveRunRefused, match="needs its allocation"):
        run(tmp_path, opts=options(tmp_path, costs=typo))
    more = {**COSTS, "memory_search": 200}  # within the balance, but not the failed run's caps
    with pytest.raises(LiveRunRefused, match="needs its allocation"):
        run(tmp_path, opts=options(tmp_path, costs=more))
    result = run(tmp_path)  # the right costs: the repeat runs
    assert result["status"] == "completed"
    assert result["runs"][0]["repeat_of"]
    assert "no_repeat" not in [line["event"] for line in log_lines(tmp_path)]


def test_pool_for_classifies_every_seed_and_refuses_the_burned_one():
    """Tuning and development worlds take no pool, reported worlds the study's, and the burned
    seed 2 (or any seed that is no world) is refused: nothing is built."""
    for seed in (0, 1, 100, 119):
        assert pool_for(seed) is None
    assert pool_for(3) == pool_for(22) == "study"
    for seed in (2, 23, 50):
        with pytest.raises(ValueError, match="neither"):
            pool_for(seed)
