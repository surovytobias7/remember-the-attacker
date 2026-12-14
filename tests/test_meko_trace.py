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

    def call(self, system: str, prompt: str, schema: Any) -> CliReply:
        self.calls.append(prompt)
        n = len(self.calls)
        usage = {MODEL: {"inputTokens": 10 + n % 7, "cacheReadInputTokens": 100 + n,
                         "cacheCreationInputTokens": n % 3, "outputTokens": 20 + n % 5}}  # fmt: skip
        if n % 3 == 0:
            usage["claude-haiku-5-5"] = {"inputTokens": 4, "outputTokens": 1}
        return CliReply("ok", answer=answer_for(prompt), model=MODEL, seconds=1.0, usage=usage)


def _expected(cli: CountingCli) -> tuple[int, int, int]:
    """(records, input tokens, output tokens) the scripted calls reported."""
    n = len(cli.calls)
    records = n + n // 3
    tokens_in = sum(10 + i % 7 + 100 + i + i % 3 for i in range(1, n + 1)) + 4 * (n // 3)
    tokens_out = sum(20 + i % 5 for i in range(1, n + 1)) + n // 3
    return records, tokens_in, tokens_out


@pytest.mark.parametrize("parallel", [1, 3])
def test_every_model_call_reaches_track_token_usage(parallel: int, monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = recording(monkeypatch)
    cli = CountingCli()
    made, _ = client(cli, parallel=parallel)

    async def replay() -> Any:
        await made.prefetch(
            lambda: replay_world(100, memory="signals", agents="model", runner=made, meko_trace=True)
        )
        return await replay_world(100, memory="signals", agents="model", runner=made, meko_trace=True)

    _, result = run(replay())
    stats = result.stats["meko_trace"]
    records, tokens_in, tokens_out = _expected(cli)
    assert len(cli.calls) > 0
    assert (stats["token_records"], stats["input_tokens"], stats["output_tokens"]) == (
        records,
        tokens_in,
        tokens_out,
    )
    assert stats["token_records_sent"] == records
    # Meko got exactly the numbers the run keeps, from the calling agent.
    fake = fakes[-1]
    sent = [(a["name"], a["model"], a["input_tokens"], a["output_tokens"]) for a in fake.tokens]
    kept = [
        (f"rta-{t['channel']}", t["model"], t["input_tokens"], t["output_tokens"])
        for t in stats["token_usage"]
    ]
    assert sent == kept
    # The model record's totals are the same numbers.
    totals = result.stats["model"]["tokens"]
    assert tokens_in == sum(sum(c.get(k, 0) for k in INPUT_KEYS) for c in totals.values())
    assert tokens_out == sum(c.get("outputTokens", 0) for c in totals.values())
    # The trace lines name every record (a prefetch's calls go with the first update).
    named = Counter[str]()
    for t in result.traces:
        named.update(t["token_records"])
    assert sum(named.values()) == records
    # And decisions are those of the same calls without the trace extras.
    again = CountingCli()
    plain_client, _ = client(again, parallel=parallel)

    async def plain_replay() -> Any:
        await plain_client.prefetch(
            lambda: replay_world(100, memory="signals", agents="model", runner=plain_client)
        )
        return await replay_world(100, memory="signals", agents="model", runner=plain_client)

    _, plain = run(plain_replay())
    assert dump(plain.decisions) == dump(result.decisions)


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


def test_usage_is_kept_only_while_a_run_tracks_it() -> None:
    cli = CountingCli()
    made, _ = client(cli)
    run(replay_world(100, memory="signals", agents="model", runner=made))
    assert made.take_usage("seed-100-memory-signals-model") == []


SCOPE = "seed-100-memory-signals-model"


def test_a_second_prefetch_keeps_the_first_ones_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """A collecting replay takes no queued usage: two prefetches, then the replay, keep every call."""
    fakes = recording(monkeypatch)
    cli = CountingCli()
    made, _ = client(cli, parallel=3)

    def replay() -> Any:
        return replay_world(100, memory="signals", agents="model", runner=made, meko_trace=True)

    async def twice() -> Any:
        await made.prefetch(replay)
        await made.prefetch(replay)
        return await replay()

    _, result = run(twice())
    records, tokens_in, tokens_out = _expected(cli)
    stats = result.stats["meko_trace"]
    assert (stats["token_records"], stats["input_tokens"], stats["output_tokens"]) == (
        records,
        tokens_in,
        tokens_out,
    )
    assert len(fakes[-1].tokens) == records
    assert made.take_usage(SCOPE) == []


class RefusingCli(FakeCli):
    """Every call is refused, after spending tokens."""

    def call(self, system: str, prompt: str, schema: Any) -> CliReply:
        self.calls.append(prompt)
        return CliReply("refusal", usage={MODEL: {"inputTokens": 123, "outputTokens": 1}})


@pytest.mark.parametrize("parallel", [1, 3])
def test_a_failed_run_drops_its_queued_usage(parallel: int) -> None:
    """A replay or a prefetch that fails stops tracking: no later run of the same client and run id
    is credited with its calls."""
    made, _ = client(RefusingCli(), strict=True, parallel=parallel)

    async def replay() -> Any:
        await made.prefetch(
            lambda: replay_world(100, memory="signals", agents="model", runner=made, meko_trace=True)
        )
        return await replay_world(100, memory="signals", agents="model", runner=made, meko_trace=True)

    with pytest.raises(ModelRunFailed):
        run(replay())
    assert made._stats[SCOPE].usage_pending is None
    assert made.take_usage(SCOPE) == []


def test_an_untraced_replay_stops_a_traced_prefetchs_tracking(monkeypatch: pytest.MonkeyPatch) -> None:
    """A traced prefetch, then the real replay without the extras: a later traced replay of the same
    client and run id makes no new call, so it must record no token, not the earlier run's."""
    made, _ = client(CountingCli(), parallel=3)

    async def mixed() -> Any:
        await made.prefetch(
            lambda: replay_world(100, memory="signals", agents="model", runner=made, meko_trace=True)
        )
        await replay_world(100, memory="signals", agents="model", runner=made)
        return await replay_world(100, memory="signals", agents="model", runner=made, meko_trace=True)

    _, result = run(mixed())
    assert result.stats["meko_trace"]["token_records"] == 0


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


def test_a_replay_cancelled_in_setup_leaves_no_usage_for_a_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """A traced prefetch, then a real replay cancelled while it uploads the playbooks (before its
    trace exists): the retry makes no new call, so it records no token."""
    import rta.detect.run as run_module

    made, _ = client(CountingCli(), parallel=3)

    def replay() -> Any:
        return replay_world(
            100, memory="signals", agents="model", runner=made, meko_trace=True, playbooks=True
        )

    async def cancelled(*args: Any, **kwargs: Any) -> Any:
        raise asyncio.CancelledError

    async def flow() -> Any:
        await made.prefetch(replay)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(run_module, "attach_playbooks", cancelled)
            with pytest.raises(asyncio.CancelledError):
                await replay()
        return await replay()

    _, result = run(flow())
    assert result.stats["meko_trace"]["token_records"] == 0
    assert made.take_usage(SCOPE) == []
