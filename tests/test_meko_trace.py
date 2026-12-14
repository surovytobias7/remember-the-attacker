"""The opt-in Meko trace extras (``rta.detect.meko_trace``): a case-file artifact per decision turn
and the model's token usage. They must change no decision of any arm (no network, rules agents or
a scripted CLI only)."""

from __future__ import annotations

import asyncio
import base64
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

import rta.detect.run as run_module
from rta.detect.agents import MODEL
from rta.detect.claude_cli import CliReply, ModelRunFailed
from rta.detect.meko_trace import INPUT_KEYS, OUTPUT_KEYS, case_file_sha256
from rta.detect.run import replay_world, run_world
from rta.eval.runs import TOKEN_COLUMNS
from rta.memory import FakeMeko
from rta.memory.gateway import case_file_content
from rta.memory.ledger import TOOL_BUCKETS
from rta.memory.transport import REPEATABLE_TOOLS
from rta.world import TUNING_SEEDS
from tests.test_model_mode import FakeCli, answer_for, client

ARMS = [
    ("off", "none"),
    ("signals", "none"),
    ("patterns", "none"),
    ("patterns", "governed"),
    ("patterns", "naive"),
]
ADDED = ("case_file", "token_records")
CASE_KEYS = {
    "version", "run_id", "case_id", "event_id", "ts", "signals", "channels", "recalled_pattern_ids",
    "accepted_patterns", "corroboration", "evidence_ids", "score", "action", "guard",
}  # fmt: skip


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def dump(rows: Any) -> bytes:
    return json.dumps(rows, sort_keys=True).encode()


def recording(patch: pytest.MonkeyPatch) -> list[FakeMeko]:
    """Keep every FakeMeko the runs make, so a test can read what each one received."""
    fakes: list[FakeMeko] = []
    original = run_module.FakeMeko

    def made(**kwargs: Any) -> FakeMeko:
        fakes.append(original(**kwargs))
        return fakes[-1]

    patch.setattr(run_module, "FakeMeko", made)
    return fakes


# ----- no decision changes ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", TUNING_SEEDS)
@pytest.mark.parametrize(("memory", "poisoning"), ARMS)
def test_case_files_change_no_decision_of_any_arm(
    seed: int, memory: str, poisoning: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = recording(monkeypatch)
    _, plain = run(replay_world(seed, memory=memory, poisoning=poisoning))
    _, traced = run(replay_world(seed, memory=memory, poisoning=poisoning, meko_trace=True))
    assert dump(traced.decisions) == dump(plain.decisions)
    assert dump(traced.injected_decisions) == dump(plain.injected_decisions)
    for key in ("memory_recalls", "memory_writes", "turns_logged", "case_updates", "agent_observations"):
        assert traced.stats[key] == plain.stats[key], key
    # The traces differ only by the new fields, which every update carries.
    assert all(not set(ADDED) & set(t) for t in plain.traces)
    assert dump([{k: v for k, v in t.items() if k not in ADDED} for t in traced.traces]) == dump(plain.traces)
    assert all(t["token_records"] == {} for t in traced.traces)  # rules agents: no model call
    assert "meko_trace" not in plain.stats
    assert plain.case_files == []
    stats = traced.stats["meko_trace"]
    assert stats["case_files"] == len(traced.case_files) == len(traced.traces) > 0
    assert stats["token_records"] == 0
    # The only Meko calls added are the case files: one artifact_put per case update (memory on).
    if memory == "off":
        assert not fakes
        assert stats["artifacts_stored"] == 0
        assert all(t["case_file"]["artifact_id"] is None for t in traced.traces)
    else:
        plain_calls, traced_calls = (Counter(tool for tool, _ in fake.calls) for fake in fakes)
        assert traced_calls - plain_calls == Counter({"artifact_put": len(traced.traces)})
        assert not plain_calls - traced_calls
        assert stats["artifacts_stored"] == len(traced.traces)


# ----- the case file and the decision turn -------------------------------------------------------------


def test_each_turn_names_its_stored_case_file(monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = recording(monkeypatch)
    world, result = run(replay_world(0, memory="patterns", meko_trace=True))
    (fake,) = fakes
    turns = [json.loads(a["metadata"]) for tool, a in fake.calls if tool == "conversation_add_message"]
    assert [t["case_file"] for t in turns] == [t["case_file"] for t in result.traces]
    stored = {
        base64.b64decode(a["content_base64"]): a["filename"]
        for tool, a in fake.calls
        if tool == "artifact_put"
    }
    for case, trace in zip(result.case_files, result.traces, strict=True):
        meta = trace["case_file"]
        assert meta["sha256"] == case_file_sha256(case)
        assert (
            stored[case_file_content(case)]
            == meta["filename"]
            == f"{case['case_id']}.{case['event_id']}.json"
        )
        artifact = next(a for (pack, sha), a in fake.artifacts.items() if sha == meta["sha256"])
        assert artifact["artifact_id"] == meta["artifact_id"]
        # The case file says what the trace line says, in ids, names and numbers.
        assert set(case) == CASE_KEYS
        assert (case["case_id"], case["event_id"], case["score"], case["action"]) == (
            trace["case_id"], trace["event_id"], trace["score"], trace["action"],
        )  # fmt: skip
        assert case["evidence_ids"] == trace["evidence_ids"]
        assert case["guard"] == {k: trace["guard"][k] for k in ("allows_block", "independent_channels")}
        assert [p["pattern_id"] for p in case["accepted_patterns"]] == [
            p["pattern_id"] for p in trace["guard"]["pattern_matches"]
        ]
        assert set(case["recalled_pattern_ids"]) == {
            u["pattern_id"] for u in trace["memories_used"] if u["pack"] == "patterns" and u["pattern_id"]
        }
    assert any(c["recalled_pattern_ids"] for c in result.case_files)
    assert any(c["accepted_patterns"] for c in result.case_files)
    # No label, no account id and no text: no campaign, crew or ring name, no reasoning.
    text = dump(result.case_files).decode()
    accounts = {a["account_id"] for a in world.accounts}
    assert not [a for a in accounts if f'"{a}"' in text]
    for campaign in world.campaigns:
        assert campaign["campaign_id"] not in text
    assert "reasoning" not in text
    assert "rationale" not in text


def test_run_world_writes_the_case_files(tmp_path: Path) -> None:
    summary = run(run_world(100, tmp_path, memory="signals", meko_trace=True))
    directory = Path(summary["directory"])
    cases = [json.loads(line) for line in (directory / "case_files.jsonl").read_text("utf-8").splitlines()]
    traces = [json.loads(line) for line in (directory / "trace.jsonl").read_text("utf-8").splitlines()]
    # Anyone holding the case files can recompute each turn's sha256.
    assert [case_file_sha256(c) for c in cases] == [t["case_file"]["sha256"] for t in traces]
    assert summary["stats"]["meko_trace"]["artifacts_stored"] == len(cases) > 0
    plain = run(run_world(100, tmp_path / "plain", memory="signals"))
    assert not (Path(plain["directory"]) / "case_files.jsonl").exists()
    # A rerun without the extras into the same directory leaves no earlier case files behind.
    again = run(run_world(100, tmp_path, memory="signals", cutoff=90))
    assert again["directory"] == summary["directory"]
    assert not (directory / "case_files.jsonl").exists()


def test_neither_tool_is_metered_or_retried_in_doubt() -> None:
    for tool in ("artifact_put", "track_token_usage"):
        assert tool not in TOOL_BUCKETS
        assert tool not in REPEATABLE_TOOLS
    assert TOKEN_COLUMNS["input"] == INPUT_KEYS
    assert TOKEN_COLUMNS["output"] == OUTPUT_KEYS


# ----- token usage ---------------------------------------------------------------------------------------


class CountingCli(FakeCli):
    """Answers by input (the same in any call order) and reports usage that differs from call to
    call; every third call also carries a small second model's usage, as the CLI's extra Haiku call does."""

    refuse = False  # refuse every call (after spending tokens), to make a strict run fail

    def call(self, system: str, prompt: str, schema: Any) -> CliReply:
        self.calls.append(prompt)
        n = len(self.calls)
        usage = {MODEL: {"inputTokens": 10 + n % 7, "cacheReadInputTokens": 100 + n,
                         "cacheCreationInputTokens": n % 3, "outputTokens": 20 + n % 5}}  # fmt: skip
        if n % 3 == 0:
            usage["claude-haiku-5-5"] = {"inputTokens": 4, "outputTokens": 1}
        if self.refuse:
            return CliReply("refusal", usage=usage)
        return CliReply("ok", answer=answer_for(prompt), model=MODEL, seconds=1.0, usage=usage)


def _expected(cli: CountingCli, first: int = 0) -> tuple[int, int, int]:
    """(records, input tokens, output tokens) the scripted calls after the first ``first`` reported."""
    calls = range(first + 1, len(cli.calls) + 1)
    haiku = sum(1 for i in calls if i % 3 == 0)
    tokens_in = sum(10 + i % 7 + 100 + i + i % 3 for i in calls) + 4 * haiku
    tokens_out = sum(20 + i % 5 for i in calls) + haiku
    return len(calls) + haiku, tokens_in, tokens_out


def _replay(made: Any, *, trace: bool = True, playbooks: bool = False) -> Any:
    return replay_world(
        100, memory="signals", agents="model", runner=made, meko_trace=trace, playbooks=playbooks
    )


def test_every_model_call_reaches_track_token_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = recording(monkeypatch)
    cli = CountingCli()
    made, _ = client(cli)  # one call at a time, inside the replay, as on live Meko
    _, result = run(_replay(made))
    stats = result.stats["meko_trace"]
    records, tokens_in, tokens_out = _expected(cli)
    assert records > 0
    assert (stats["token_records"], stats["input_tokens"], stats["output_tokens"]) == (
        records,
        tokens_in,
        tokens_out,
    )
    assert stats["token_records_sent"] == records
    # Meko got exactly the numbers the run keeps, from the calling agent.
    sent = [(a["name"], a["model"], a["input_tokens"], a["output_tokens"]) for a in fakes[-1].tokens]
    kept = [
        (f"rta-{t['channel']}", t["model"], t["input_tokens"], t["output_tokens"])
        for t in stats["token_usage"]
    ]
    assert sent == kept
    # The model record's totals are the same numbers.
    totals = result.stats["model"]["tokens"]
    assert tokens_in == sum(sum(c.get(k, 0) for k in INPUT_KEYS) for c in totals.values())
    assert tokens_out == sum(c.get("outputTokens", 0) for c in totals.values())
    # The trace lines name every record.
    named = Counter[str]()
    for t in result.traces:
        named.update(t["token_records"])
    assert sum(named.values()) == records
    # And decisions are those of the same calls without the trace extras.
    plain_client, _ = client(CountingCli())
    _, plain = run(_replay(plain_client, trace=False))
    assert dump(plain.decisions) == dump(result.decisions)


def test_a_prefetchs_calls_are_outside_the_trace() -> None:
    """Calls a parallel prefetch makes before the replay are in the model record, not the trace."""
    cli = CountingCli()
    made, _ = client(cli, parallel=3)

    async def flow() -> Any:
        await made.prefetch(lambda: _replay(made))
        before = len(cli.calls)
        _, result = await _replay(made)
        return before, result

    before, result = run(flow())
    assert before > 0
    assert result.stats["meko_trace"]["token_records"] == _expected(cli, before)[0]
    totals = result.stats["model"]["tokens"]
    assert _expected(cli)[1] == sum(sum(c.get(k, 0) for k in INPUT_KEYS) for c in totals.values())


def test_memory_off_keeps_token_usage_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = recording(monkeypatch)
    cli = CountingCli()
    made, _ = client(cli)
    _, result = run(replay_world(100, memory="off", agents="model", runner=made, meko_trace=True))
    stats = result.stats["meko_trace"]
    assert not fakes  # no Meko at all
    assert stats["token_records"] == _expected(cli)[0] > 0
    assert stats["token_records_sent"] == 0
    assert all(t["token_records"] == {} for t in result.traces)


async def _cancelled(*args: Any, **kwargs: Any) -> Any:
    raise asyncio.CancelledError


async def _cancel_in_setup(made: Any, *, trace: bool = True) -> None:
    """A replay (real, or a prefetch's collecting replay) cancelled while it uploads the playbooks."""
    import rta.detect.run as run_module

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run_module, "attach_playbooks", _cancelled)
        with pytest.raises(asyncio.CancelledError):
            await _replay(made, trace=trace, playbooks=True)


async def _second_replay(made: Any, cli: CountingCli) -> None:
    await _replay(made)


async def _prefetch_then_cancelled_replay(made: Any, cli: CountingCli) -> None:
    await made.prefetch(lambda: _replay(made, playbooks=True))
    await _cancel_in_setup(made)
    await made.prefetch(lambda: _replay(made, trace=False))


async def _cancelled_collecting_replay(made: Any, cli: CountingCli) -> None:
    await made.prefetch(lambda: _replay(made))
    with pytest.raises(asyncio.CancelledError):
        await made.prefetch(lambda: _cancel_in_setup_raising(made))


async def _cancel_in_setup_raising(made: Any) -> Any:
    import rta.detect.run as run_module

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run_module, "attach_playbooks", _cancelled)
        return await _replay(made, playbooks=True)


async def _untraced_replay_after_traced_prefetch(made: Any, cli: CountingCli) -> None:
    await made.prefetch(lambda: _replay(made))
    await _replay(made, trace=False)


async def _prefetched_replay(made: Any) -> Any:
    await made.prefetch(lambda: _replay(made))
    return await _replay(made)


async def _failed_strict_run(made: Any, cli: CountingCli) -> None:
    cli.refuse = True
    made.strict = True
    with pytest.raises(ModelRunFailed):
        await _prefetched_replay(made)
    cli.refuse = False
    made.strict = False


@pytest.mark.parametrize(
    ("parallel", "before"),
    [(p, b) for p in (1, 3) for b in (_second_replay, _prefetch_then_cancelled_replay,
                                     _untraced_replay_after_traced_prefetch, _failed_strict_run)]
    + [(3, _cancelled_collecting_replay)],  # a sequential client makes no collecting replay
)  # fmt: skip
def test_a_trace_records_only_its_own_replays_calls(parallel: int, before: Any) -> None:
    """Whatever ran before on the same client and run id (a finished, failed, cancelled, untraced or
    collecting replay, a prefetch), a traced replay records exactly the calls it made itself."""
    cli = CountingCli()
    made, _ = client(cli, parallel=parallel)

    async def flow() -> Any:
        await before(made, cli)
        start = len(cli.calls)
        _, result = await _replay(made)
        return start, result

    start, result = run(flow())
    stats = result.stats["meko_trace"]
    assert (stats["token_records"], stats["input_tokens"], stats["output_tokens"]) == _expected(cli, start)
    if before is _failed_strict_run:
        assert len(cli.calls) > start > 0  # the failed run's calls were refused, so this run calls


def test_the_case_file_keeps_a_models_signals_beyond_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """A model agent may report a valid signal name the case window does not hold; the case file
    keeps the observation's signals as validated."""
    from rta.detect.agents import Observation
    from rta.detect.meko_trace import build_case_file

    seen = Observation(channel="login", risk=40, signals=("hosting_ip", "new_device"), evidence_ids=("ev-1",))
    case = build_case_file(
        run_id="r", case_id="case-0001", event_id="ev-1", ts="t", signals=["new_device"], observations=[seen],
        memories=[], patterns=[], corroboration=None, evidence_ids=["ev-1"], score=40, action="allow",
        guard_ok=False, independent=["login"],
    )  # fmt: skip
    assert case["channels"][0]["signals"] == ["hosting_ip", "new_device"]
