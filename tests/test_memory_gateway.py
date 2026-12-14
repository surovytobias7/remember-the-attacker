"""Contract tests for the Meko gateway, run against FakeMeko and scripted transports (no network)."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from rta.config import MekoMode, Settings
from rta.memory import (
    BudgetExceeded,
    CassetteMiss,
    ConnectFailed,
    Datapacks,
    FakeMeko,
    MekoError,
    MemoryGateway,
    MissingDatapack,
    QuotaExhausted,
    QuotaLedger,
    RateLimited,
    Recall,
    TransportFailed,
    WriteIndex,
    open_gateway,
)
from rta.memory.errors import LedgerCorrupt, classify
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.scrub import scrub
from rta.memory.throttle import TokenBucket
from rta.memory.transport import (
    WIRE_LOGGERS,
    Cassette,
    McpTransport,
    RecordingTransport,
    ReplayTransport,
    cassette_key,
    decode,
    guard_wire_loggers,
)

PACKS = Datapacks(UUID("37849a1a-0000-4000-8000-000000000001"), UUID("6ee5ba35-0000-4000-8000-000000000002"))
KEY = "mko_tkn_test-not-a-real-key"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class Metered(FakeMeko):
    """FakeMeko posing as a transport that spends quota, like the live one."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.spends_quota = True


class Scripted:
    """A transport that answers from a script: an exception is raised, anything else returned."""

    spends_quota = False

    def __init__(self, answers: Mapping[str, list[Any]]) -> None:
        self.answers = {tool: list(items) for tool, items in answers.items()}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, tool: str, args: Mapping[str, Any]) -> Any:
        self.calls.append((tool, dict(args)))
        if tool == "conversation_create" and tool not in self.answers:
            return {"id": "c" * 32}
        answer = self.answers[tool].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def aclose(self) -> None:
        return None


async def no_sleep(seconds: float) -> None:
    return None


def gateway(transport: Any = None, **kwargs: Any) -> MemoryGateway:
    # One attempt per call unless a test asks for retries: these tests predate the retry schedule,
    # which tests/test_memory_retries.py covers, and its waits are minutes long.
    kwargs.setdefault("retry_waits", ())
    return MemoryGateway(transport or FakeMeko(), PACKS, agent_id="arm-c", run_id="seed-0", **kwargs)


# ----- writes ------------------------------------------------------------------------------------


def test_writes_are_idempotent_by_key() -> None:
    fake = FakeMeko()

    async def scenario() -> tuple[str | None, str | None]:
        gw = gateway(fake)
        first = await gw.write_signal("evt-1", "login from new device at night")
        again = await gw.write_signal("evt-1", "login from new device at night")
        return first, again

    first, again = run(scenario())
    assert first is not None
    assert first == again
    adds = [call for call in fake.calls if call[0] == "memory_add"]
    assert len(adds) == 1  # Meko's memory_add is not idempotent, so the gateway must not repeat it
    assert json.loads(adds[0][1]["metadata"])["rta_key"] == "evt-1"


def test_write_index_survives_a_restart(tmp_path: Path) -> None:
    fake = FakeMeko()
    path = tmp_path / "writes.jsonl"
    run(gateway(fake, writes=WriteIndex(path)).write_pattern("p-1", "SIM swap then payee add"))
    run(gateway(fake, writes=WriteIndex(path)).write_pattern("p-1", "SIM swap then payee add"))
    assert sum(tool == "memory_add" for tool, _ in fake.calls) == 1
    assert WriteIndex(path).get(str(PACKS.patterns), "seed-0/p-1") is not None
    # Another run may use the same keys: its writes are its own.
    other = MemoryGateway(fake, PACKS, agent_id="arm-c", run_id="seed-1", writes=WriteIndex(path))
    run(other.write_pattern("p-1", "SIM swap then payee add"))
    assert sum(tool == "memory_add" for tool, _ in fake.calls) == 2
    index = WriteIndex(path)
    index.forget(str(PACKS.patterns))
    assert index.get(str(PACKS.patterns), "seed-0/p-1") is None
    assert WriteIndex(path).get(str(PACKS.patterns), "seed-1/p-1") is None


def test_signals_and_patterns_live_in_separate_datapacks() -> None:
    fake = FakeMeko()

    async def scenario() -> None:
        gw = gateway(fake)
        await gw.write_signal("s", "push prompt bombing burst")
        await gw.write_pattern("p", "push prompt bombing burst")

    run(scenario())
    assert set(fake.memories) == {str(PACKS.signals), str(PACKS.patterns)}
    assert all(len(memories) == 1 for memories in fake.memories.values())


def test_one_conversation_per_datapack_and_stable_across_restarts() -> None:
    fake = FakeMeko()

    async def scenario() -> None:
        for _ in range(2):
            gw = gateway(fake)
            await gw.write_signal(f"k{_}", "a")
            await gw.write_pattern(f"k{_}", "b")
            await gw.write_signal(f"x{_}", "c")

    run(scenario())
    creates = [args for tool, args in fake.calls if tool == "conversation_create"]
    assert len(creates) == 4  # once per datapack per gateway
    assert len(fake.conversations) == 2  # the restarted run reconnected to the same two


def test_log_turn_is_deduplicated_by_seed() -> None:
    fake = FakeMeko()

    async def scenario() -> tuple[str | None, str | None]:
        gw = gateway(fake)
        a = await gw.log_turn("case 7", "allow", seed="case-7", plan=["recall", "decide"], metadata={"s": 1})
        b = await gw.log_turn("case 7", "allow", seed="case-7", plan=["recall", "decide"], metadata={"s": 1})
        return a, b

    a, b = run(scenario())
    assert a is not None
    assert a == b
    assert len(fake.messages) == 1


def test_case_file_is_content_addressed() -> None:
    fake = FakeMeko()

    async def scenario() -> tuple[Any, Any]:
        gw = gateway(fake)
        case = {"case": 7, "events": ["a", "b"]}
        return await gw.put_case_file("case-7.json", case), await gw.put_case_file("case-7.json", case)

    first, second = run(scenario())
    assert first == second
    assert len(first.sha256) == 64
    assert len(fake.artifacts) == 1


# ----- recall ------------------------------------------------------------------------------------


def test_recall_behavior_returns_similar_signals() -> None:
    async def scenario() -> Any:
        gw = gateway()
        await gw.write_signal("a", "push prompt bombing at night from new device")
        await gw.write_signal("b", "salary payment to known payee")
        return await gw.recall_behavior("night push prompt bombing")

    recall = run(scenario())
    assert not recall.degraded
    assert [hit.metadata["rta_key"] for hit in recall.hits] == ["a"]
    assert recall.hits[0].source == "memory"


def test_recall_pattern_candidates_reads_the_patterns_datapack_only() -> None:
    async def scenario() -> Any:
        gw = gateway()
        await gw.write_signal("s", "cookie replay from a new country")
        await gw.write_pattern("p", "session cookie replay then payee add")
        return await gw.recall_pattern_candidates("cookie replay")

    recall = run(scenario())
    assert [hit.metadata["rta_key"] for hit in recall.hits] == ["p"]


def test_fake_meko_breaks_ties_by_write_order_whatever_else_is_written() -> None:
    """Tied hits come back newest first, and writes elsewhere (another datapack, an extracted turn)
    never reorder them: memory ids would, since every write moves the id counter."""

    async def tied(noise: int) -> list[str]:
        gw = gateway(FakeMeko())
        for i in range(6):
            for _ in range(noise):
                await gw.write_pattern(f"noise-{i}-{_}", "unrelated pattern text")
            await gw.write_signal(f"s-{i}", "device channel: login from a new device")
        recall = await gw.recall_behavior("login from a new device", limit=4)
        assert len({hit.score for hit in recall.hits}) == 1  # all tied
        return [hit.metadata["rta_key"] for hit in recall.hits]

    assert run(tied(0)) == ["s-5", "s-4", "s-3", "s-2"]
    assert run(tied(1)) == run(tied(3)) == run(tied(0))


def test_fake_meko_counts_an_update_as_the_newest_write() -> None:
    fake = FakeMeko()

    async def scenario() -> list[str]:
        gw = gateway(fake)
        first = await gw.write_signal("a", "card channel: first text")
        await gw.write_signal("b", "device channel: login from a new device")
        pack = {"datapack_id": str(PACKS.signals), "conversation_id": next(iter(fake.conversations))}
        await fake.call(
            "memory_update", {**pack, "memory_id": first, "text": "device channel: login from a new device"}
        )
        recall = await gw.recall_behavior("login from a new device", limit=1)
        return [hit.metadata["rta_key"] for hit in recall.hits]

    assert run(scenario()) == ["a"]


def test_track_tokens_reaches_meko() -> None:
    fake = FakeMeko()
    run(gateway(fake).track_tokens("decide", 120, 30, model="claude-haiku-5-5", message_id="m1"))
    assert fake.tokens[0]["input_tokens"] == 120
    assert fake.tokens[0]["model"] == "claude-haiku-5-5"


# ----- datapack guard ----------------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "default", "not-a-uuid"])
def test_calls_without_a_valid_datapack_are_refused(value: Any) -> None:
    args = {"query": "x"} if value is None else {"query": "x", "datapack_id": value}
    with pytest.raises(MissingDatapack):
        run(FakeMeko().call("memory_search", args))
    with pytest.raises(MissingDatapack):
        run(ReplayTransport(Cassette(Path("unused.jsonl"))).call("memory_search", args))


def test_the_two_datapacks_must_differ() -> None:
    with pytest.raises(ValueError, match="different"):
        Datapacks(PACKS.signals, PACKS.signals)


# ----- quota: ledger and degraded mode -----------------------------------------------------------


def test_a_spending_transport_needs_a_ledger() -> None:
    with pytest.raises(ValueError, match="ledger"):
        gateway(Metered())


def test_ledger_counts_every_attempt_before_the_call(tmp_path: Path) -> None:
    fake = Metered()
    ledger = QuotaLedger(tmp_path / "ledger.jsonl", run_id="seed-0")
    throttle = TokenBucket(per_minute=6000, burst=100)

    async def scenario() -> None:
        gw = gateway(fake, ledger=ledger, throttle=throttle)
        await gw.write_signal("a", "one")
        await gw.recall_behavior("one")
        await gw.log_turn("in", "out", seed="t1")

    run(scenario())
    assert ledger.used("memory_add") == 1
    assert ledger.used("memory_search") == 1
    assert ledger.used("turns") == 1
    assert ledger.used_in_run("turns") == 1
    reloaded = QuotaLedger(tmp_path / "ledger.jsonl", run_id="seed-0")
    assert reloaded.used("memory_add") == 1
    assert reloaded.used_in_run("memory_search") == 1
    records = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert {record["run"] for record in records} == {"seed-0"}
    # Conversation creation and artifacts are not metered.
    assert {record["tool"] for record in records} == {
        "memory_add",
        "memory_search",
        "conversation_add_message",
    }


def test_run_cap_switches_to_degraded_mode(tmp_path: Path) -> None:
    fake = Metered()
    ledger = QuotaLedger(tmp_path / "ledger.jsonl", run_caps={"memory_search": 1}, run_id="seed-0")

    async def scenario() -> tuple[Any, Any, Any, MemoryGateway]:
        gw = gateway(fake, ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))
        first = await gw.recall_behavior("x")
        second = await gw.recall_behavior("x")
        write = await gw.write_signal("k", "after the cap")
        return first, second, write, gw

    first, second, write, gw = run(scenario())
    assert not first.degraded
    assert second.degraded
    assert second.hits == ()
    assert write is None  # every call stops once degraded, writes included
    assert gw.degraded is not None
    assert gw.degraded.startswith("ledger:")
    assert sum(tool == "memory_search" for tool, _ in fake.calls) == 1
    assert not any(tool == "memory_add" for tool, _ in fake.calls)


def test_monthly_cap_counts_per_utc_month(tmp_path: Path) -> None:
    now = [datetime(2026, 12, 31, 23, 0, tzinfo=UTC)]
    ledger = QuotaLedger(tmp_path / "l.jsonl", monthly_caps={"turns": 1}, clock=lambda: now[0])
    ledger.reserve("conversation_add_message")
    with pytest.raises(BudgetExceeded) as refused:
        ledger.reserve("conversation_add_message")
    assert (refused.value.bucket, refused.value.scope, refused.value.cap) == ("turns", "monthly", 1)
    # A new month, a new allowance, once midnight is further away than the margin (see below).
    now[0] = datetime(2027, 1, 1, 1, 0, tzinfo=UTC)
    ledger.reserve("conversation_add_message")
    assert ledger.used("turns") == 1
    ledger.reserve("conversation_create")  # unmetered tools are never refused
    assert len((tmp_path / "l.jsonl").read_text().splitlines()) == 2


def test_an_attempt_just_before_midnight_counts_in_both_months(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    now = [datetime(2026, 12, 31, 23, 55, tzinfo=UTC)]
    ledger = QuotaLedger(path, monthly_caps={"turns": 1}, clock=lambda: now[0])
    ledger.reserve("conversation_add_message")  # may reach Meko after midnight
    now[0] = datetime(2027, 1, 1, 0, 1, tzinfo=UTC)
    with pytest.raises(BudgetExceeded):
        ledger.reserve("conversation_add_message")
    assert ledger.used("turns") == 1


def test_a_full_next_month_refuses_an_attempt_near_midnight(tmp_path: Path) -> None:
    # The checks and the record use one clock reading: a reading just before midnight checks
    # the month it will most likely be counted in by Meko too.
    path = tmp_path / "l.jsonl"
    now = [datetime(2027, 1, 1, 0, 0, tzinfo=UTC)]
    QuotaLedger(path, monthly_caps={"turns": 1}, clock=lambda: now[0]).reserve("conversation_add_message")
    readings = iter(
        [datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC), datetime(2027, 1, 1, 0, 0, 1, tzinfo=UTC)]
    )
    late = QuotaLedger(path, monthly_caps={"turns": 1}, clock=lambda: next(readings))
    with pytest.raises(BudgetExceeded):
        late.reserve("conversation_add_message")
    assert len(path.read_text().splitlines()) == 1


def test_an_unreadable_ledger_refuses_every_call_until_repaired(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    good = json.dumps({"ts": "2026-12-01T00:00:00Z", "tool": "conversation_add_message", "bucket": "turns"})
    path.write_text("not json\n" + good + "\n", encoding="utf-8")
    ledger = QuotaLedger(path, monthly_caps={"turns": 1}, clock=lambda: datetime(2026, 12, 2, tzinfo=UTC))
    for _ in range(2):  # the cursor does not move past a bad record
        with pytest.raises(LedgerCorrupt):
            ledger.reserve("conversation_add_message")
    with pytest.raises(LedgerCorrupt):
        ledger.used("turns")
    path.write_text(good + "\n", encoding="utf-8")  # repaired
    # A fresh ledger reads the repaired file. (A ledger that had counted records from the old file
    # would refuse a file rewritten below its cursor or replaced: its counts are not the file's.)
    repaired = QuotaLedger(path, monthly_caps={"turns": 1}, clock=lambda: datetime(2026, 12, 2, tzinfo=UTC))
    with pytest.raises(BudgetExceeded) as refused:
        repaired.reserve("conversation_add_message")
    assert refused.value.scope == "monthly"


def test_a_torn_last_record_is_dropped_not_glued(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    path.write_bytes(b'{"ts": "2026-12-01T00:00:00Z", "bucket": "tu')  # a writer died mid-line
    ledger = QuotaLedger(path, monthly_caps={"turns": 5}, clock=lambda: datetime(2026, 12, 2, tzinfo=UTC))
    ledger.reserve("conversation_add_message")
    assert ledger.used("turns") == 1
    assert len(path.read_text().splitlines()) == 1


def test_a_corrupt_ledger_degrades_the_gateway(tmp_path: Path) -> None:
    path = tmp_path / "l.jsonl"
    path.write_text("{}\n", encoding="utf-8")
    fake = Metered()
    gw = gateway(fake, ledger=QuotaLedger(path), throttle=TokenBucket(per_minute=6000, burst=100))
    assert run(gw.recall_behavior("x")).degraded
    assert "unreadable" in (gw.degraded or "")
    assert not any(tool == "memory_search" for tool, _ in fake.calls)


def test_meko_quota_error_switches_to_degraded_mode_without_retry() -> None:
    fake = FakeMeko(quota={"memory_search": 0})

    async def scenario() -> tuple[Any, Any, MemoryGateway]:
        gw = gateway(fake, sleep=no_sleep)
        recall = await gw.recall_behavior("x")
        turn = await gw.log_turn("in", "out", seed="t")
        return recall, turn, gw

    recall, turn, gw = run(scenario())
    assert recall.degraded
    assert turn is None
    assert gw.degraded == "meko: free_tier_limit_reached"
    assert sum(tool == "memory_search" for tool, _ in fake.calls) == 1  # never retried


def test_rate_limit_is_retried_once_after_waiting() -> None:
    limited = RateLimited("memory_search", '{"error":"PAT_RATE_LIMITED"}', "PAT_RATE_LIMITED")
    transport = Scripted({"memory_search": [limited, {"results": []}, limited, limited]})
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    async def scenario() -> Any:
        gw = gateway(transport, sleep=sleep)
        ok = await gw.recall_behavior("x")
        with pytest.raises(RateLimited):
            await gw.recall_behavior("x")
        return ok

    ok = run(scenario())
    assert not ok.degraded
    assert waits == [60.0, 60.0]
    assert sum(tool == "memory_search" for tool, _ in transport.calls) == 4


def test_other_meko_errors_are_raised() -> None:
    transport = Scripted({"memory_search": [MekoError("memory_search", "boom", "internal")]})
    with pytest.raises(MekoError, match="boom"):
        run(gateway(transport).recall_behavior("x"))


def test_a_bucket_shared_by_two_event_loops_never_overspends() -> None:
    import threading
    import time

    clock = [0.0]
    sleeps: list[float] = []
    wake = threading.Semaphore(0)

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        wake.acquire(timeout=10)  # each sleeper waits for the test to wake it

    bucket = TokenBucket(per_minute=60, burst=2, clock=lambda: clock[0], sleep=sleep)
    taken: list[int] = []

    def take() -> None:
        asyncio.run(bucket.acquire())
        taken.append(1)

    def until(condition: Any) -> None:
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            time.sleep(0.005)

    run(bucket.acquire())
    run(bucket.acquire())  # the burst is spent
    threads = [threading.Thread(target=take) for _ in range(2)]
    for thread in threads:
        thread.start()
    until(lambda: len(sleeps) == 2)
    clock[0] = 1.0  # exactly one token refills
    wake.release(2)  # both waiters wake
    until(lambda: len(sleeps) == 3 and len(taken) == 1)  # one took it; the other sleeps again
    assert len(taken) == 1
    assert bucket._tokens >= 0
    clock[0] = 2.0
    wake.release()
    for thread in threads:
        thread.join(timeout=10)
    assert len(taken) == 2
    assert bucket._tokens >= 0


def test_token_bucket_waits_when_the_burst_is_spent() -> None:
    clock = [0.0]
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        clock[0] += seconds

    bucket = TokenBucket(per_minute=60, burst=2, clock=lambda: clock[0], sleep=sleep)

    async def scenario() -> None:
        for _ in range(4):
            await bucket.acquire()

    run(scenario())
    assert waits == pytest.approx([1.0, 1.0])
    with pytest.raises(ValueError, match="positive"):
        TokenBucket(per_minute=0)


# ----- decoding and errors -----------------------------------------------------------------------


def test_decode_unwraps_results_and_raises_in_band_errors() -> None:
    wrapped = json.dumps({"result": json.dumps({"results": [{"id": "m1"}]})})
    assert decode("memory_search", wrapped) == {"results": [{"id": "m1"}]}
    assert decode("x", "", {"id": "c1"}) == {"id": "c1"}
    with pytest.raises(TransportFailed, match="unexpected reply"):  # not in a form the gateway reads
        decode("x", "plain text")
    with pytest.raises(QuotaExhausted):
        decode("memory_search", json.dumps({"result": json.dumps({"error": "free_tier_limit_reached"})}))
    with pytest.raises(RateLimited) as limited:
        decode("memory_add", json.dumps({"error": {"code": "PAT_RATE_LIMITED"}}))
    assert limited.value.code == "PAT_RATE_LIMITED"
    with pytest.raises(MekoError) as other:
        decode("artifact_get", json.dumps({"error": "ARTIFACT_NOT_FOUND", "detail": "no such artifact"}))
    assert other.value.code == "ARTIFACT_NOT_FOUND"
    with pytest.raises(MekoError):
        decode("x", "server exploded", is_error=True)


def test_error_messages_hide_the_account_email() -> None:
    error = classify("memory_add", {"error": "denied for someone@example.com"})
    assert "example.com" not in str(error)
    assert error.code is None


def test_scrub_removes_account_identifiers() -> None:
    payload = {
        "results": [
            {"id": "m1", "user_email": "a@b.io", "owner_name": "X", "metadata": {"created_by_name": "Y"}}
        ],
        "note": "mail a@b.io for help",
        "agent_id": "arm-c",
    }
    clean = scrub(payload)
    assert clean["results"][0]["user_email"] == "<scrubbed>"
    assert clean["results"][0]["owner_name"] == "<scrubbed>"
    assert clean["results"][0]["metadata"]["created_by_name"] == "<scrubbed>"
    assert "a@b.io" not in clean["note"]
    assert clean["agent_id"] == "arm-c"
    assert clean["results"][0]["id"] == "m1"


def test_gateway_results_are_scrubbed() -> None:
    row = {"id": "m", "memory": "ask a@b.io", "metadata": {"user_email": "a@b.io", "kind": "signal"}}
    recall = run(gateway(Scripted({"memory_search": [{"results": [row]}]})).recall_behavior("x"))
    assert recall.hits[0].metadata == {"user_email": "<scrubbed>", "kind": "signal"}
    assert "a@b.io" not in recall.hits[0].text


# ----- cassettes ---------------------------------------------------------------------------------


def test_cassette_key_depends_on_tool_args_and_datapack() -> None:
    base = {"query": "x", "datapack_id": str(PACKS.signals)}
    assert cassette_key("memory_search", base) == cassette_key("memory_search", dict(reversed(base.items())))
    assert cassette_key("memory_search", base) != cassette_key("context_search", base)
    assert cassette_key("memory_search", base) != cassette_key(
        "memory_search", {**base, "datapack_id": str(PACKS.patterns)}
    )


def test_record_then_replay_gives_the_same_answers(tmp_path: Path) -> None:
    path = tmp_path / "arm-c.jsonl"

    async def scenario(gw: MemoryGateway) -> list[Any]:
        out: list[Any] = []
        out.append(await gw.write_signal("a", "push bombing at night"))
        out.append(await gw.recall_behavior("push bombing"))
        out.append(await gw.recall_behavior("push bombing"))
        out.append(await gw.log_turn("in", "out", seed="t1"))
        out.append(await gw.put_case_file("c.json", {"a": 1}))
        return out

    recorded = run(scenario(gateway(RecordingTransport(FakeMeko(), Cassette(path)))))
    replayed = run(scenario(gateway(ReplayTransport(Cassette(path)))))
    assert replayed == recorded
    with pytest.raises(CassetteMiss):
        run(gateway(ReplayTransport(Cassette(path))).recall_behavior("never asked"))


def test_replay_reproduces_quota_errors_and_ledger_refusals(tmp_path: Path) -> None:
    meko_path = tmp_path / "meko.jsonl"
    fake = FakeMeko(quota={"memory_search": 0})
    run(gateway(RecordingTransport(fake, Cassette(meko_path))).recall_behavior("x"))
    replay = gateway(ReplayTransport(Cassette(meko_path)))
    assert run(replay.recall_behavior("x")).degraded
    assert replay.degraded == "meko: free_tier_limit_reached"

    ledger_path = tmp_path / "ledger-refusal.jsonl"
    ledger = QuotaLedger(tmp_path / "l.jsonl", run_caps={"memory_search": 0}, run_id="seed-0")
    recorder = gateway(
        RecordingTransport(Metered(), Cassette(ledger_path)),
        ledger=ledger,
        throttle=TokenBucket(per_minute=6000, burst=100),
    )
    assert run(recorder.recall_behavior("x")).degraded
    replay = gateway(ReplayTransport(Cassette(ledger_path)))
    assert run(replay.recall_behavior("x")).degraded  # no CassetteMiss: the refusal was recorded
    assert replay.degraded is not None
    assert replay.degraded.startswith("ledger:")


def test_replay_matches_identical_calls_by_invocation_order(tmp_path: Path) -> None:
    # Two identical concurrent recalls under a one-call cap: the admitted call is still in flight
    # when the second one's refusal is recorded. The replay must give each the same outcome.
    path = tmp_path / "c.jsonl"
    release = asyncio.Event()

    class Slow(Metered):
        async def call(self, tool: str, args: Mapping[str, Any], **kwargs: Any) -> Any:
            if tool == "memory_search":
                await release.wait()
            return await super().call(tool, args, **kwargs)

    async def both(gw: MemoryGateway) -> list[bool]:
        first = asyncio.create_task(gw.recall_behavior("x"))
        second = asyncio.create_task(gw.recall_behavior("x"))
        await asyncio.sleep(0.01)
        release.set()
        return [r.degraded for r in await asyncio.gather(first, second)]

    ledger = QuotaLedger(tmp_path / "l.jsonl", run_caps={"memory_search": 1}, run_id="seed-0")
    recorder = gateway(
        RecordingTransport(Slow(), Cassette(path)),
        ledger=ledger,
        throttle=TokenBucket(per_minute=6000, burst=100),
    )
    recorded = run(both(recorder))
    replayed = run(both(gateway(ReplayTransport(Cassette(path)))))
    assert recorded == [False, True]
    assert replayed == recorded


def test_cassettes_are_scrubbed(tmp_path: Path) -> None:
    path = tmp_path / "c.jsonl"
    transport = Scripted({"memory_search": [{"results": [], "user_email": "owner@corp.example"}]})
    run(gateway(RecordingTransport(transport, Cassette(path))).recall_behavior("x"))
    assert "owner@corp.example" not in path.read_text(encoding="utf-8")


# ----- factory -----------------------------------------------------------------------------------


def settings(tmp_path: Path, mode: MekoMode, **extra: Any) -> Settings:
    # Settings take their environment names (the fields are aliased).
    values = {
        "RTA_MEKO_MODE": mode,
        "RTA_CASSETTE_DIR": tmp_path / "cassettes",
        "RTA_LEDGER_FILE": tmp_path / "ledger" / "meko-ledger.jsonl",
        **extra,
    }
    return Settings.model_validate(values)


def test_factory_fake_mode(tmp_path: Path) -> None:
    shared = FakeMeko()
    gw = open_gateway(settings(tmp_path, MekoMode.FAKE), agent_id="arm-c", run_id="r", fake=shared)
    assert gw.transport is shared
    assert gw.datapacks == FAKE_DATAPACKS
    assert gw.ledger is None


def test_factory_live_modes_need_key_and_datapacks(tmp_path: Path) -> None:
    for mode in (MekoMode.LIVE, MekoMode.RECORD):
        with pytest.raises(ValueError, match="MEKO_API_KEY"):
            open_gateway(settings(tmp_path, mode), agent_id="arm-c")


def test_factory_record_then_replay(tmp_path: Path) -> None:
    live = settings(
        tmp_path,
        MekoMode.RECORD,
        MEKO_API_KEY=KEY,
        RTA_DATAPACK_SIGNALS=PACKS.signals,
        RTA_DATAPACK_PATTERNS=PACKS.patterns,
    )
    recorder = open_gateway(live, agent_id="arm-c", run_id="r1")
    assert isinstance(recorder.transport, RecordingTransport)
    assert recorder.ledger is not None
    assert recorder.ledger.path == tmp_path / "ledger" / "meko-ledger.jsonl"
    manifest = json.loads((tmp_path / "cassettes" / "r1" / "manifest.json").read_text())
    assert manifest == {"signals": str(PACKS.signals), "patterns": str(PACKS.patterns)}
    assert KEY not in (tmp_path / "cassettes" / "r1" / "manifest.json").read_text()

    replayer = open_gateway(settings(tmp_path, MekoMode.REPLAY), agent_id="arm-c", run_id="r1")
    assert isinstance(replayer.transport, ReplayTransport)
    assert replayer.datapacks == PACKS
    with pytest.raises(FileNotFoundError):
        open_gateway(settings(tmp_path, MekoMode.REPLAY), agent_id="arm-c", run_id="missing")


# ----- review 1 of PR #14 ------------------------------------------------------------------------


def test_ledgers_sharing_a_file_never_exceed_a_cap(tmp_path: Path) -> None:
    path = tmp_path / "shared.jsonl"
    first = QuotaLedger(path, monthly_caps={"turns": 1})
    second = QuotaLedger(path, monthly_caps={"turns": 1})  # opened before either reserved
    first.reserve("conversation_add_message")
    with pytest.raises(BudgetExceeded):
        second.reserve("conversation_add_message")
    assert len(path.read_text().splitlines()) == 1


def test_ledger_cap_holds_across_processes(tmp_path: Path) -> None:
    path = tmp_path / "shared.jsonl"
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "from rta.memory import BudgetExceeded, QuotaLedger\n"
        "ledger = QuotaLedger(Path(sys.argv[1]), monthly_caps={'turns': 25})\n"
        "for _ in range(20):\n"
        "    try:\n"
        "        ledger.reserve('conversation_add_message')\n"
        "    except BudgetExceeded:\n"
        "        pass\n"
    )
    workers = [subprocess.Popen([sys.executable, "-c", script, str(path)]) for _ in range(3)]  # noqa: S603
    assert all(worker.wait(timeout=60) == 0 for worker in workers)
    assert len(path.read_text().splitlines()) == 25


def test_meko_quota_exhaustion_stops_other_gateways_on_the_ledger(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    fast = TokenBucket(per_minute=6000, burst=100)
    exhausted = Metered(quota={"memory_search": 0})
    other = Metered()

    async def scenario() -> tuple[Any, MemoryGateway]:
        first = gateway(exhausted, ledger=QuotaLedger(path), throttle=fast)
        second = gateway(other, ledger=QuotaLedger(path), throttle=fast)
        assert (await first.recall_behavior("x")).degraded
        return await second.recall_behavior("x"), second

    recall, second = run(scenario())
    assert recall.degraded
    assert second.degraded is not None
    assert not any(tool == "memory_search" for tool, _ in other.calls)


def test_error_messages_never_carry_the_server_text() -> None:
    body = {
        "error": {"code": "user 7f3a mko_tkn_secret"},
        "user_id": "u-7f3a",
        "detail": "key mko_tkn_secret",
    }
    error = classify("memory_add", body)
    assert "7f3a" not in str(error)
    assert "mko_tkn_secret" not in str(error)
    assert error.code is None
    known = classify("artifact_get", {"error": "ARTIFACT_NOT_FOUND"})
    assert known.code == "ARTIFACT_NOT_FOUND"


def test_only_known_codes_are_kept_and_never_searched_for_in_text(tmp_path: Path) -> None:
    # A configured key echoed in the code field is not a code.
    with pytest.raises(MekoError) as error:
        decode("memory_add", json.dumps({"error": "synthetic_key"}))
    assert error.value.code is None
    assert "synthetic_key" not in str(error.value)
    path = tmp_path / "c.jsonl"
    transport = Scripted({"memory_search": [MekoError("memory_search", "Meko error (details withheld)")]})
    with pytest.raises(MekoError):
        run(gateway(RecordingTransport(transport, Cassette(path))).recall_behavior("x"))
    assert "synthetic_key" not in path.read_text(encoding="utf-8")
    # A rate-limit code quoted in the detail is not a rate limit (no automatic resend).
    with pytest.raises(MekoError) as quoted:
        decode("memory_add", json.dumps({"error": "bad_input", "detail": "you said RATE_LIMITED"}))
    assert not isinstance(quoted.value, RateLimited)


def test_secrets_and_emails_used_as_keys_are_scrubbed() -> None:
    metadata = {"owner@corp.example": 1, "mko_tkn_secret": {"a@b.io": "x"}}
    echoed = json.dumps({"results": [{"id": "m1", "metadata": metadata}]})
    data = decode("memory_search", echoed, secrets=("mko_tkn_secret",))
    text = json.dumps(data)
    assert "owner@corp.example" not in text
    assert "a@b.io" not in text
    assert "mko_tkn_secret" not in text


def test_decode_masks_an_echoed_api_key() -> None:
    echoed = json.dumps({"results": [{"id": "m1", "memory": "header was Bearer mko_tkn_secret"}]})
    data = decode("memory_search", echoed, secrets=("mko_tkn_secret",))
    assert "mko_tkn_secret" not in json.dumps(data)


def test_unsupported_tools_are_refused() -> None:
    with pytest.raises(MekoError, match="not a supported"):
        run(FakeMeko().call("datapack_delete", {"datapack_id": str(PACKS.signals)}))
    with pytest.raises(MissingDatapack):
        run(FakeMeko().call("selflearning_verify", {"query": "x"}))


def test_concurrent_writes_of_one_key_send_once() -> None:
    fake = FakeMeko()

    async def scenario() -> list[str | None]:
        gw = gateway(fake)
        return list(await asyncio.gather(*(gw.write_signal("k", "same signal") for _ in range(5))))

    ids = run(scenario())
    assert len(set(ids)) == 1
    assert sum(tool == "memory_add" for tool, _ in fake.calls) == 1
    assert sum(tool == "conversation_create" for tool, _ in fake.calls) == 1


def test_a_write_lost_in_transit_is_never_resent(tmp_path: Path) -> None:
    path = tmp_path / "writes.jsonl"
    lost = TransportFailed("memory_add", "transport error (ReadTimeout)")
    transport = Scripted({"memory_add": [lost, {"results": [{"id": "m2"}]}]})

    async def first_run() -> None:
        with pytest.raises(TransportFailed):
            await gateway(transport, writes=WriteIndex(path)).write_signal("k", "x")

    run(first_run())
    restarted = gateway(transport, writes=WriteIndex(path))
    assert run(restarted.write_signal("k", "x")) is None  # outcome unknown: not sent again
    assert restarted.unresolved_writes() == [(str(PACKS.signals), "seed-0/k")]
    assert sum(tool == "memory_add" for tool, _ in transport.calls) == 1


def test_a_write_whose_connection_closed_is_never_resent(tmp_path: Path) -> None:
    from mcp.shared.exceptions import MCPError
    from mcp.types import CONNECTION_CLOSED

    path = tmp_path / "writes.jsonl"
    stored_then_lost = MCPError(CONNECTION_CLOSED, "Connection closed")
    conversation = _Result(json.dumps({"id": "c" * 32}))
    transport, _ = live_transport_answers(
        [conversation, stored_then_lost, conversation, _Result(json.dumps({"results": [{"id": "m2"}]}))]
    )
    transport.spends_quota = False

    async def scenario() -> list[Any]:
        gw = gateway(transport, writes=WriteIndex(path))
        with pytest.raises(TransportFailed):
            await gw.write_signal("k", "x")
        again = await gateway(transport, writes=WriteIndex(path)).write_signal("k", "x")
        await transport.aclose()
        return [again, WriteIndex(path).unresolved()]

    again, unresolved = run(scenario())
    assert again is None
    assert unresolved == [(str(PACKS.signals), "seed-0/k")]


def test_two_gateways_sharing_a_write_index_send_a_key_once(tmp_path: Path) -> None:
    path = tmp_path / "writes.jsonl"
    fake = FakeMeko()

    async def scenario() -> list[str | None]:
        first = gateway(fake, writes=WriteIndex(path))
        second = gateway(fake, writes=WriteIndex(path))  # loaded before either wrote
        one = await first.write_signal("k", "same signal")
        two = await second.write_signal("k", "same signal")
        return [one, two]

    one, two = run(scenario())
    assert one is not None
    assert two == one
    assert sum(tool == "memory_add" for tool, _ in fake.calls) == 1


def test_a_write_index_claim_is_atomic_across_processes(tmp_path: Path) -> None:
    path = tmp_path / "writes.jsonl"
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "from rta.memory.gateway import WriteIndex\n"
        "index = WriteIndex(Path(sys.argv[1]))\n"
        "print(sum(index.claim('pack', f'k{i}')[0] == 'claimed' for i in range(40)))\n"
    )
    root = Path(__file__).resolve().parents[1]
    procs = [
        subprocess.Popen(  # noqa: S603 - our own interpreter and script
            [sys.executable, "-c", script, str(path)], cwd=root, stdout=subprocess.PIPE, text=True
        )
        for _ in range(3)
    ]
    claimed = sum(int(proc.communicate(timeout=120)[0].strip()) for proc in procs)
    assert claimed == 40  # every key claimed exactly once


def test_forget_keeps_other_writers_entries(tmp_path: Path) -> None:
    path = tmp_path / "writes.jsonl"
    keep, drop = WriteIndex(path), WriteIndex(path)
    keep.claim("pack-a", "k1")
    keep.add("pack-a", "k1", "m1")
    drop.claim("pack-b", "k2")
    drop.forget("pack-b")
    assert WriteIndex(path).get("pack-a", "k1") == "m1"
    assert WriteIndex(path).unresolved() == []


def test_a_write_meko_refused_may_be_sent_again(tmp_path: Path) -> None:
    refused = MekoError("memory_add", "Meko error conversation_id_required", "conversation_id_required")
    transport = Scripted({"memory_add": [refused, {"results": [{"id": "m2"}]}]})
    gw = gateway(transport, writes=WriteIndex(tmp_path / "writes.jsonl"))
    with pytest.raises(MekoError):
        run(gw.write_signal("k", "x"))
    assert run(gw.write_signal("k", "x")) == "m2"
    assert gw.unresolved_writes() == []


def test_no_call_is_sent_after_another_degraded_the_gateway() -> None:
    limited = RateLimited("memory_search", "Meko error PAT_RATE_LIMITED", "PAT_RATE_LIMITED")
    exhausted = QuotaExhausted(
        "context_search", "Meko error free_tier_limit_reached", "free_tier_limit_reached"
    )
    transport = Scripted({"memory_search": [limited, {"results": []}], "context_search": [exhausted]})
    release = asyncio.Event()

    async def sleep(seconds: float) -> None:
        await release.wait()

    async def scenario() -> tuple[Any, Any]:
        gw = gateway(transport, sleep=sleep)
        waiting = asyncio.create_task(gw.recall_behavior("x"))  # rate-limited, then waits
        await asyncio.sleep(0)
        patterns = await gw.recall_pattern_candidates("x")  # quota exhausted meanwhile
        release.set()
        return await waiting, patterns

    behavior, patterns = run(scenario())
    assert patterns.degraded
    assert behavior.degraded
    assert sum(tool == "memory_search" for tool, _ in transport.calls) == 1  # the retry was not sent


def test_gateways_with_one_key_share_a_throttle() -> None:
    from rta.memory.factory import shared_throttle

    assert shared_throttle("key-a") is shared_throttle("key-a")
    assert shared_throttle("key-a") is not shared_throttle("key-b")


def test_record_never_extends_an_existing_recording(tmp_path: Path) -> None:
    live = settings(
        tmp_path,
        MekoMode.RECORD,
        MEKO_API_KEY=KEY,
        RTA_DATAPACK_SIGNALS=PACKS.signals,
        RTA_DATAPACK_PATTERNS=PACKS.patterns,
    )
    recorder = open_gateway(live, agent_id="arm-c", run_id="r1")
    # A recording sends real writes, so it claims them in the shared index, as a live run does.
    assert recorder.writes.path == tmp_path / "ledger" / "meko-writes.jsonl"
    cassette = tmp_path / "cassettes" / "r1" / "arm-c.jsonl"
    cassette.parent.mkdir(parents=True, exist_ok=True)
    cassette.write_text("")
    with pytest.raises(FileExistsError):
        open_gateway(live, agent_id="arm-c", run_id="r1")


# ----- the live MCP transport, with the SDK session faked ----------------------------------------


class _Result:
    def __init__(self, text: str, is_error: bool = False) -> None:
        self.content = [type("Part", (), {"text": text})()]
        self.structured_content = None
        self.is_error = is_error


class _Session:
    """Answers each tools/call request from a list (noting the tool in ``called``); any other
    request fails the test."""

    def __init__(self, answers: list[Any], called: list[str] | None = None) -> None:
        self.answers = answers
        self.called = called if called is not None else []

    async def send_request(self, request: Any, result_type: Any) -> Any:
        from mcp import types

        assert isinstance(request, types.CallToolRequest)
        assert result_type is types.CallToolResult
        self.called.append(request.params.name)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def live_transport(
    monkeypatch: pytest.MonkeyPatch, answers: list[Any], called: list[str] | None = None
) -> tuple[McpTransport, list[int]]:
    opened: list[int] = []

    async def own(self: McpTransport, ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        opened.append(1)
        self._session = _Session(answers, called)
        ready.set()
        await closing.wait()
        self._session = None

    monkeypatch.setattr(McpTransport, "_own_session", own)
    return McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c"), opened


ARGS = {"query": "x", "datapack_id": str(PACKS.signals)}


def live_transport_answers(answers: list[Any]) -> tuple[McpTransport, list[int]]:
    """Like :func:`live_transport`, without a monkeypatch fixture (patched on the instance)."""
    opened: list[int] = []
    transport = McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c")

    async def own(ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        opened.append(1)
        transport._session = _Session(answers)
        ready.set()
        await closing.wait()
        transport._session = None

    transport._own_session = own  # type: ignore[method-assign]
    return transport, opened


def test_mcp_error_flag_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[str] = []
    transport, _ = live_transport(monkeypatch, [_Result("PAT_RATE_LIMITED", is_error=True)], called)

    async def scenario() -> None:
        try:
            await transport.call("memory_search", ARGS)
        finally:
            await transport.aclose()

    with pytest.raises(RateLimited):
        run(scenario())
    assert called == ["memory_search"]  # one tools/call request for the tool, nothing else


def test_json_rpc_errors_keep_known_codes_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp.shared.exceptions import MCPError

    answers = [
        MCPError(-32000, "limit", "free_tier_limit_reached"),
        MCPError(-32000, "bad request for owner@corp.example"),
        ConnectionError("POST https://meko.example/mcp failed, key mko_tkn_secret"),
    ]
    transport, _ = live_transport(monkeypatch, answers)
    errors: list[MekoError] = []

    async def scenario() -> None:
        for _ in range(3):  # the fake session pops from answers
            try:
                await transport.call("memory_search", ARGS)
            except MekoError as error:
                errors.append(error)
        await transport.aclose()

    run(scenario())
    assert isinstance(errors[0], QuotaExhausted)
    assert isinstance(errors[1], TransportFailed)  # an unknown JSON-RPC error: outcome unknown
    assert isinstance(errors[2], TransportFailed)
    text = " ".join(str(error) for error in errors)
    assert "owner@corp.example" not in text
    assert "mko_tkn_secret" not in text


def test_one_session_for_concurrent_first_calls_closed_from_another_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, opened = live_transport(monkeypatch, [_Result('{"results": []}'), _Result('{"results": []}')])

    async def scenario() -> None:
        await asyncio.gather(
            asyncio.create_task(transport.call("memory_search", ARGS)),
            asyncio.create_task(transport.call("memory_search", ARGS)),
        )
        await transport.aclose()  # the session's own task exits its contexts

    run(scenario())
    assert opened == [1]


def test_a_cancelled_first_caller_does_not_open_a_second_session(monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[int] = []
    alive: list[int] = []
    release = asyncio.Event()

    async def own(self: McpTransport, ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        opened.append(1)
        alive.append(1)
        try:
            await release.wait()  # initialize() still running
            self._session = _Session([_Result('{"results": []}'), _Result('{"results": []}')])
            ready.set()
            await closing.wait()
        finally:
            self._session = None
            alive.pop()

    monkeypatch.setattr(McpTransport, "_own_session", own)
    transport = McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c")

    async def scenario() -> None:
        first = asyncio.create_task(transport.call("memory_search", ARGS))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(transport.call("memory_search", ARGS))
        await asyncio.sleep(0)
        release.set()
        await second
        await transport.aclose()

    run(scenario())
    assert opened == [1]
    assert alive == []


def test_closing_during_an_opening_closes_that_session(monkeypatch: pytest.MonkeyPatch) -> None:
    alive: list[int] = []
    release = asyncio.Event()

    async def own(self: McpTransport, ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        alive.append(1)
        try:
            await release.wait()
            self._session = _Session([])
            ready.set()
            await closing.wait()
        finally:
            self._session = None
            alive.pop()

    monkeypatch.setattr(McpTransport, "_own_session", own)
    transport = McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c")

    async def scenario() -> None:
        caller = asyncio.create_task(transport.call("memory_search", ARGS))
        await asyncio.sleep(0)
        caller.cancel()
        closer = asyncio.create_task(transport.aclose())
        await asyncio.sleep(0)
        release.set()
        await closer
        with pytest.raises(asyncio.CancelledError):
            await caller

    run(scenario())
    assert alive == []


def test_the_sdk_parser_never_logs_wire_data(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture
) -> None:
    import anyio
    from mcp.client.streamable_http import StreamableHTTPTransport

    guard_wire_loggers()
    body = b'{"jsonrpc": "2.0", "id": 1, "result": {"owner": "owner@corp.example", "broken": '

    class Response:
        async def aread(self) -> bytes:
            return body

    async def scenario() -> None:
        send, receive = anyio.create_memory_object_stream(5)
        transport = StreamableHTTPTransport("https://meko.example/mcp")
        async with send, receive:
            await transport._handle_json_response(Response(), send, request_id=1)  # type: ignore[arg-type]
            await receive.receive()

    with caplog.at_level(logging.DEBUG):
        run(scenario())
    logged = " ".join(r.getMessage() + str(r.exc_info or "") + str(r.exc_text or "") for r in caplog.records)
    assert caplog.records  # the SDK did log the failure, as withheld text
    assert "owner@corp.example" not in logged
    assert "owner@corp.example" not in capsys.readouterr().err


def test_wire_loggers_are_kept_above_debug(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in WIRE_LOGGERS:
        monkeypatch.setattr(logging.getLogger(name), "level", logging.DEBUG)
    guard_wire_loggers()
    assert all(logging.getLogger(name).getEffectiveLevel() >= logging.INFO for name in WIRE_LOGGERS)


def test_plain_pytest_skips_live_tests() -> None:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_memory_live.py", "-q", "-p", "no:cacheprovider"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert "1 skipped" in result.stdout, result.stdout


def test_marker_expressions_never_select_live_tests() -> None:
    root = Path(__file__).resolve().parents[1]
    for expression in ("live", "not (live and not live)", "live or not live"):
        result = subprocess.run(  # noqa: S603 - our own interpreter and test file
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/test_memory_live.py",
                "-q",
                "-rs",
                "-p",
                "no:cacheprovider",
                "-m",
                expression,
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert "1 skipped" in result.stdout, (expression, result.stdout)
        assert "run with --live" in result.stdout, (expression, result.stdout)


# ----- review 3 of PR #14 ------------------------------------------------------------------------


def sdk_transport(serve: Any, after_close: Any = None) -> tuple[McpTransport, list[str]]:
    """A live transport whose session is the MCP SDK's own ``ClientSession``, talking over memory
    streams to a scripted server: ``serve`` turns each request after ``initialize`` into the
    messages the server sends back. Also returns the methods the server received. When given,
    ``after_close`` is awaited once the ``ClientSession`` has closed, before the rest of the
    teardown."""
    import anyio
    from mcp import ClientSession, types
    from mcp.shared.memory import create_client_server_memory_streams
    from mcp.shared.message import SessionMessage

    transport = McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c")
    received: list[str] = []

    async def server(read: Any, write: Any) -> None:
        async for message in read:
            request = getattr(message, "message", None)
            if not isinstance(request, types.JSONRPCRequest):
                continue
            received.append(request.method)
            if request.method == "initialize":
                info = {
                    "protocolVersion": (request.params or {})["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "scripted", "version": "1"},
                }
                replies = [types.JSONRPCResponse(jsonrpc="2.0", id=request.id, result=info)]
            else:
                replies = serve(request)
            for reply in replies:
                await write.send(SessionMessage(reply))

    async def own(ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        guard_wire_loggers()
        try:
            async with (
                create_client_server_memory_streams() as (client, server_side),
                anyio.create_task_group() as group,
            ):
                group.start_soon(server, *server_side)
                async with ClientSession(*client) as session:
                    await session.initialize()
                    transport._session = session
                    ready.set()
                    await closing.wait()
                if after_close is not None:
                    await after_close()
                group.cancel_scope.cancel()
        finally:
            transport._session = None
            ready.set()

    transport._own_session = own  # type: ignore[method-assign]
    return transport, received


def tool_answer(request: Any, payload: Any) -> Any:
    from mcp import types

    text = [{"type": "text", "text": json.dumps(payload)}]
    return types.JSONRPCResponse(jsonrpc="2.0", id=request.id, result={"content": text})


def rpc_error(request: Any, data: Any = None) -> Any:
    from mcp import types

    error = types.ErrorData(code=-32000, message="refused", data=data)
    return types.JSONRPCError(jsonrpc="2.0", id=request.id, error=error)


def test_a_tool_answer_is_never_followed_by_a_request_that_could_fail_it(tmp_path: Path) -> None:
    # The SDK's ClientSession.call_tool lists the tools after an answer, to check it against an
    # output schema. A rate limit on that tools/list looked like Meko refusing memory_add, which
    # was then sent again although Meko had stored it.
    adds: list[str] = []
    listings: list[int] = []

    def serve(request: Any) -> list[Any]:
        if request.method == "tools/call" and request.params["name"] == "memory_add":
            adds.append(request.params["arguments"]["text"])
            return [tool_answer(request, {"results": [{"id": f"m{len(adds)}"}]})]
        if request.method == "tools/call":
            return [tool_answer(request, {"id": "c" * 32})]
        if request.method == "tools/list":
            listings.append(1)
            if len(listings) == 1:  # the conversation's check passes, the write's is rate-limited
                tools = [{"name": "conversation_create", "inputSchema": {"type": "object"}}]
                from mcp import types

                return [types.JSONRPCResponse(jsonrpc="2.0", id=request.id, result={"tools": tools})]
            return [rpc_error(request, "PAT_RATE_LIMITED")]
        return [rpc_error(request)]

    transport, received = sdk_transport(serve)
    transport.spends_quota = False
    path = tmp_path / "writes.jsonl"

    async def scenario() -> Any:
        try:
            return await gateway(transport, writes=WriteIndex(path), sleep=no_sleep).write_signal("k", "x")
        except MekoError as error:
            return error
        finally:
            await transport.aclose()

    outcome = run(scenario())
    assert adds == ["x"]  # stored once, never sent again
    assert outcome == "m1"
    assert WriteIndex(path).get(str(PACKS.signals), "seed-0/k") == "m1"
    assert WriteIndex(path).unresolved() == []
    assert received == ["initialize", "tools/call", "tools/call"]  # no tools/list after an answer


class _Formatted(logging.Handler):
    """Keeps each record as a handler would write it, traceback and stack included."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


def test_the_mcp_session_never_logs_wire_data(
    caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture
) -> None:
    # The SDK's session logs under the bare name "client". A server notification that fails
    # validation is logged with the validation error, which quotes the server's values.
    from mcp import types

    def serve(request: Any) -> list[Any]:
        if request.method == "tools/list":
            return [types.JSONRPCResponse(jsonrpc="2.0", id=request.id, result={"tools": []})]
        malformed = types.JSONRPCNotification(
            jsonrpc="2.0",
            method="notifications/message",
            params={"level": "owner@corp.example", "data": "owner@corp.example"},
        )
        return [malformed, tool_answer(request, {"results": []})]

    transport, received = sdk_transport(serve)
    direct = _Formatted()
    session_logger = logging.getLogger("client")
    session_logger.addHandler(direct)  # attached directly to the SDK's own logger

    async def scenario() -> Any:
        try:
            return await transport.call("memory_search", ARGS)
        finally:
            await transport.aclose()

    try:
        with caplog.at_level(logging.DEBUG):
            assert run(scenario()) == {"results": []}
    finally:
        session_logger.removeHandler(direct)
    assert direct.lines  # the SDK did log the notification, as withheld text
    assert "owner@corp.example" not in " ".join(direct.lines)
    assert all("withheld" in line for line in direct.lines)
    assert "owner@corp.example" not in caplog.text
    assert "owner@corp.example" not in capsys.readouterr().err
    assert received == ["initialize", "tools/call"]


def test_a_wire_logger_created_after_the_guard_is_withheld_too() -> None:
    from uuid import uuid4

    guard_wire_loggers()
    logger = logging.getLogger(f"mcp.created_later_{uuid4().hex}")
    direct = _Formatted()
    logger.addHandler(direct)
    try:
        try:
            raise ValueError("answer from owner@corp.example")
        except ValueError:
            logger.exception("could not parse %s", "owner@corp.example")
        logger.warning("at %s", "owner@corp.example", stack_info=True)
    finally:
        logger.removeHandler(direct)
    assert len(direct.lines) == 2
    text = " ".join(direct.lines)
    assert "owner@corp.example" not in text
    assert "Traceback" not in text
    assert "Stack (most recent call last)" not in text


def test_overlapping_calls_replay_as_recorded(tmp_path: Path) -> None:
    # Recall "a" gets Meko's quota error late; recall "b" is answered while "a" is in flight, and
    # recall "c" comes after the gateway degraded. A replay must give each what it got live.
    path = tmp_path / "c.jsonl"

    class Delayed(FakeMeko):
        release: asyncio.Event | None = None

        async def call(self, tool: str, args: Mapping[str, Any]) -> Any:
            if tool == "memory_search" and args["query"] == "a" and self.release is not None:
                self.calls.append((tool, dict(args)))
                await self.release.wait()
                raise QuotaExhausted(tool, "Meko error free_tier_limit_reached", "free_tier_limit_reached")
            return await super().call(tool, args)

    async def scenario(gw: MemoryGateway, meko: Delayed | None) -> list[Any]:
        if meko is not None:
            meko.release = asyncio.Event()
        written = await gw.write_signal("s", "b signal at night")
        first = asyncio.create_task(gw.recall_behavior("a"))
        second = asyncio.create_task(gw.recall_behavior("b signal"))
        answered = await second  # while "a" waits
        if meko is not None:
            meko.release.set()
        late = await first
        after = await gw.recall_behavior("c")
        return [written, late, answered, after, gw.degraded]

    meko = Delayed()
    recorded = run(scenario(gateway(RecordingTransport(meko, Cassette(path))), meko))
    written, late, answered, after, reason = recorded
    assert written is not None
    assert late.degraded
    assert not answered.degraded
    assert [hit.metadata["rta_key"] for hit in answered.hits] == ["s"]
    assert after.degraded
    assert reason == "meko: free_tier_limit_reached"
    assert sum(tool == "memory_search" for tool, _ in meko.calls) == 2  # "c" was never sent
    assert run(scenario(gateway(ReplayTransport(Cassette(path))), None)) == recorded


class _Gated(Metered):
    """Metered FakeMeko whose first memory_add waits for ``gate``, when set."""

    gate: asyncio.Event | None = None

    async def call(self, tool: str, args: Mapping[str, Any], **kwargs: Any) -> Any:
        if tool == "memory_add" and self.gate is not None:
            gate, self.gate = self.gate, None
            await gate.wait()
        return await super().call(tool, args, **kwargs)


def test_agents_of_one_recorded_run_send_a_key_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from rta.memory import factory

    meko = _Gated()
    monkeypatch.setattr(factory, "McpTransport", lambda url, key, client_name: meko)
    record = settings(
        tmp_path,
        MekoMode.RECORD,
        MEKO_API_KEY=KEY,
        RTA_DATAPACK_SIGNALS=PACKS.signals,
        RTA_DATAPACK_PATTERNS=PACKS.patterns,
    )
    replay = settings(tmp_path, MekoMode.REPLAY)

    async def one_after_another(config: Settings) -> list[str | None]:
        out = []
        for agent in ("arm-a", "arm-b"):
            async with open_gateway(config, agent_id=agent, run_id="r1") as gw:
                out.append(await gw.write_signal("evt-1", "login from a new device"))
        return out

    async def together(config: Settings) -> list[str | None]:
        gate = asyncio.Event()
        if config.meko_mode is MekoMode.RECORD:
            meko.gate = gate
        first = open_gateway(config, agent_id="arm-a", run_id="r2")
        second = open_gateway(config, agent_id="arm-b", run_id="r2")
        writing = asyncio.create_task(first.write_signal("evt-1", "login from a new device"))
        await asyncio.sleep(0.01)  # the first agent's write is in flight
        skipped = await asyncio.wait_for(second.write_signal("evt-1", "login from a new device"), 10)
        gate.set()
        out = [await asyncio.wait_for(writing, 10), skipped]
        await first.aclose()
        await second.aclose()
        return out

    done = run(one_after_another(record))
    assert done[0] is not None
    assert done == [done[0], done[0]]  # the second agent found the first one's write
    pending = run(together(record))
    assert pending[0] is not None
    assert pending[1] is None  # in flight in the other agent: not sent again
    assert sum(tool == "memory_add" for tool, _ in meko.calls) == 2  # once per run
    assert run(one_after_another(replay)) == done
    assert run(together(replay)) == pending


@pytest.mark.parametrize("change", ["truncated", "deleted", "replaced", "rewritten"])
def test_a_ledger_whose_file_changed_under_it_refuses_calls(tmp_path: Path, change: str) -> None:
    import os

    path = tmp_path / "l.jsonl"

    def ledger(run_id: str) -> QuotaLedger:
        return QuotaLedger(
            path, monthly_caps={"turns": 9}, run_id=run_id, clock=lambda: datetime(2026, 12, 2, tzinfo=UTC)
        )

    counted = ledger("run-a")
    counted.reserve("conversation_add_message")
    counted.reserve("conversation_add_message")
    if change == "truncated":
        path.write_bytes(path.read_bytes().splitlines(keepends=True)[0])
    elif change == "deleted":
        path.unlink()
    elif change == "replaced":
        copy = tmp_path / "copy.jsonl"
        copy.write_bytes(path.read_bytes())
        os.replace(copy, path)
    else:  # emptied, then grown past the cursor again by another run
        path.write_bytes(b"")
        other = ledger("run-b")
        for _ in range(3):
            other.reserve("conversation_add_message")
    with pytest.raises(LedgerCorrupt):
        counted.reserve("conversation_add_message")
    with pytest.raises(LedgerCorrupt):
        counted.used("turns")


def test_a_reservation_is_on_disk_before_the_call_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    synced: list[int] = []
    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        synced.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync)

    class Checked(Metered):
        async def call(self, tool: str, args: Mapping[str, Any], **kwargs: Any) -> Any:
            if tool == "memory_search":
                assert synced, "sent before the reservation was synced"
            return await super().call(tool, args, **kwargs)

    ledger = QuotaLedger(tmp_path / "l.jsonl")
    gw = gateway(Checked(), ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))
    assert not run(gw.recall_behavior("x")).degraded
    assert len(synced) == 1


def test_the_first_minutes_of_a_month_count_against_the_last_one(tmp_path: Path) -> None:
    # Meko's clock may still say December when ours says January.
    path = tmp_path / "l.jsonl"

    def at(moment: datetime) -> QuotaLedger:
        return QuotaLedger(path, monthly_caps={"turns": 1}, clock=lambda: moment)

    at(datetime(2026, 12, 15, tzinfo=UTC)).reserve("conversation_add_message")  # December at its cap
    with pytest.raises(BudgetExceeded):
        at(datetime(2027, 1, 1, 0, 5, tzinfo=UTC)).reserve("conversation_add_message")
    at(datetime(2027, 1, 1, 0, 11, tzinfo=UTC)).reserve("conversation_add_message")  # past the margin
    assert len(path.read_text().splitlines()) == 2


def test_cancelling_the_retry_wait_after_a_refusal_releases_the_write() -> None:
    # Meko refused the first attempt and the second never left: the write is not in doubt.
    limited = RateLimited("memory_add", "Meko error PAT_RATE_LIMITED", "PAT_RATE_LIMITED")
    transport = Scripted({"memory_add": [limited, {"results": [{"id": "m2"}]}]})

    async def scenario() -> tuple[Any, Any]:
        waiting = asyncio.Event()

        async def sleep(seconds: float) -> None:
            waiting.set()
            await asyncio.Event().wait()  # until cancelled

        gw = gateway(transport, sleep=sleep)
        first = asyncio.create_task(gw.write_signal("k", "x"))
        await waiting.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        return gw.unresolved_writes(), await gw.write_signal("k", "x")

    unresolved, again = run(scenario())
    assert unresolved == []
    assert again == "m2"
    assert sum(tool == "memory_add" for tool, _ in transport.calls) == 2


# ----- deferred review follow-ups ----------------------------------------------------------------


def test_two_recorders_of_one_agent_and_run_cannot_both_open(tmp_path: Path) -> None:
    live = settings(
        tmp_path,
        MekoMode.RECORD,
        MEKO_API_KEY=KEY,
        RTA_DATAPACK_SIGNALS=PACKS.signals,
        RTA_DATAPACK_PATTERNS=PACKS.patterns,
    )
    open_gateway(live, agent_id="arm-c", run_id="r1")  # has not made a call yet
    # The second would number its calls from 0 into the same file, and a replay would differ.
    with pytest.raises(FileExistsError, match="use a new run id"):
        open_gateway(live, agent_id="arm-c", run_id="r1")
    assert (tmp_path / "cassettes" / "r1" / "arm-c.jsonl").read_text() == ""
    open_gateway(live, agent_id="arm-b", run_id="r1")  # another agent of the run still records


def test_a_session_that_cannot_be_opened_sends_nothing_and_spends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opens = [True, False, True]  # the first session works, reopening fails once, then works
    answers = [
        _Result(json.dumps({"id": "c" * 32})),
        _Result(json.dumps({"results": []})),
        _Result(json.dumps({"results": [{"id": "m1"}]})),
    ]

    async def own(self: McpTransport, ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        try:
            if not opens.pop(0):
                failure.append(ConnectionError("refused"))
                return
            self._session = _Session(answers)
            ready.set()
            await closing.wait()
        finally:
            self._session = None
            ready.set()

    monkeypatch.setattr(McpTransport, "_own_session", own)
    transport = McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c")
    ledger = QuotaLedger(tmp_path / "ledger.jsonl", run_id="seed-0")
    throttle = TokenBucket(per_minute=6000, burst=100)

    async def scenario() -> tuple[MekoError, list[tuple[str, str]], int, str | None]:
        gw = gateway(transport, ledger=ledger, throttle=throttle, writes=WriteIndex(tmp_path / "w.jsonl"))
        await gw.recall_behavior("x")  # opens the session and the conversation
        await transport.aclose()  # the session is gone; the conversation stays known
        with pytest.raises(MekoError) as caught:
            await gw.write_signal("k", "x")
        unresolved, reserved = gw.unresolved_writes(), ledger.used("memory_add")
        again = await gw.write_signal("k", "x")  # not in doubt, so it may be sent now
        await transport.aclose()
        return caught.value, unresolved, reserved, again

    error, unresolved, reserved, again = run(scenario())
    assert unresolved == []  # nothing was sent, so nothing is in doubt
    assert reserved == 0  # and nothing was metered
    assert isinstance(error, ConnectFailed)
    assert again == "m1"
    assert ledger.used("memory_add") == 1


def test_a_session_lost_before_sending_releases_the_write_in_record_and_replay(tmp_path: Path) -> None:
    lost = ConnectFailed("connect", "transport error (closed)")
    tape = Cassette(tmp_path / "arm-c.jsonl")
    transport = RecordingTransport(Scripted({"memory_add": [lost, {"results": [{"id": "m1"}]}]}), tape)

    async def record() -> tuple[list[tuple[str, str]], str | None]:
        gw = gateway(transport)
        with pytest.raises(ConnectFailed):
            await gw.write_signal("k", "x")
        return gw.unresolved_writes(), await gw.write_signal("k", "x")

    assert run(record()) == ([], "m1")
    errors = [entry for entry in map(json.loads, tape.path.read_text().splitlines()) if "error" in entry]
    assert [(entry["error"]["type"], entry["sent"]) for entry in errors] == [("ConnectFailed", False)]

    async def replay() -> tuple[list[tuple[str, str]], str | None]:
        gw = gateway(ReplayTransport(Cassette(tape.path)))
        with pytest.raises(ConnectFailed):
            await gw.write_signal("k", "x")
        return gw.unresolved_writes(), await gw.write_signal("k", "x")

    assert run(replay()) == ([], "m1")


def test_a_protocol_error_keeps_no_sdk_exception_in_its_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp.shared.exceptions import MCPError

    answers = [
        MCPError(-32000, "bad request for owner@corp.example"),
        ConnectionError("POST https://meko.example/mcp failed, key mko_tkn_secret"),
    ]
    transport, _ = live_transport(monkeypatch, answers)
    errors: list[MekoError] = []

    async def scenario() -> None:
        for _ in range(2):
            try:
                await transport.call("memory_search", ARGS)
            except MekoError as error:
                errors.append(error)
        await transport.aclose()

    run(scenario())
    assert len(errors) == 2
    for error in errors:
        assert isinstance(error, TransportFailed)
        assert error.__cause__ is None
        assert error.__context__ is None  # the wire text cannot be reached through the chain


# ----- review 1 of the deferred follow-ups -------------------------------------------------------


class _ClockedSession:
    """A faked SDK session that notes each tool it sends with the month it is sent in."""

    def __init__(self, now: list[datetime], sent: list[tuple[str, str]]) -> None:
        self.now = now
        self.sent = sent

    async def send_request(self, request: Any, result_type: Any) -> Any:
        tool = request.params.name
        self.sent.append((tool, self.now[0].strftime("%Y-%m")))
        return _Result(json.dumps({"id": "c" * 32} if tool == "conversation_create" else {"results": []}))


def test_a_session_closed_while_the_throttle_waits_is_not_reopened_after_the_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The attempt is reserved at 23:45 on the last day of a month, outside the month-end margin,
    # so it counts in December only. Had the transport reopened its session after the
    # reservation, a slow reconnect would send it at 00:15 in January, where a cap of one would
    # then let another call through: two sent in January, one counted there.
    now = [datetime(2026, 12, 31, 23, 40, tzinfo=UTC)]
    sent: list[tuple[str, str]] = []
    opened: list[datetime] = []

    async def own(self: McpTransport, ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        if opened:
            now[0] = datetime(2027, 1, 1, 0, 15, tzinfo=UTC)  # reopening the session is slow
        opened.append(now[0])
        self._session = _ClockedSession(now, sent)
        ready.set()
        try:
            await closing.wait()
        finally:
            self._session = None

    monkeypatch.setattr(McpTransport, "_own_session", own)
    transport = McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c")
    path = tmp_path / "ledger.jsonl"
    ledger = QuotaLedger(path, monthly_caps={"memory_search": 1}, clock=lambda: now[0])
    blocked, release = asyncio.Event(), asyncio.Event()
    ticks = [0.0]

    async def throttled(seconds: float) -> None:
        blocked.set()
        await release.wait()
        ticks[0] += seconds

    # One token: the conversation takes it, so the search waits for the throttle.
    throttle = TokenBucket(per_minute=60, burst=1, clock=lambda: ticks[0], sleep=throttled)

    async def scenario() -> list[Any]:
        gw = gateway(transport, ledger=ledger, throttle=throttle)
        first = asyncio.create_task(gw.recall_behavior("x"))
        await blocked.wait()  # the session is open and the search waits for the throttle
        await transport.aclose()  # meanwhile the transport's session closes
        now[0] = datetime(2026, 12, 31, 23, 45, tzinfo=UTC)
        release.set()
        outcomes: list[Any] = []
        try:
            outcomes.append(await first)
        except ConnectFailed:
            outcomes.append("not sent")
        now[0] = datetime(2027, 1, 1, 0, 15, tzinfo=UTC)  # the next calls come in January
        outcomes.append(await gw.recall_behavior("x"))  # opens a session before it is reserved
        outcomes.append(await gw.recall_behavior("x"))  # January's cap is reached
        await transport.aclose()
        return outcomes

    outcomes = run(scenario())
    searches = [month for tool, month in sent if tool == "memory_search"]
    assert searches.count("2027-01") <= 1  # never more than January's cap
    assert outcomes[0] == "not sent"  # its session was gone, and no other was opened for it
    assert outcomes[1] == Recall()
    assert outcomes[2].degraded
    assert searches == ["2027-01"]
    # The attempt never sent still counts in December (the ledger may overcount, never undercount).
    for day, count in ((datetime(2026, 12, 30, tzinfo=UTC), 1), (datetime(2027, 1, 2, tzinfo=UTC), 1)):
        assert QuotaLedger(path, clock=lambda day=day: day).used("memory_search") == count
    assert len(opened) == 2


@pytest.mark.parametrize("state", ["full", "corrupt"])
def test_a_refusing_ledger_degrades_before_a_session_is_reopened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    opens: list[int] = []

    async def own(self: McpTransport, ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        opens.append(1)
        try:
            if len(opens) > 1:  # Meko cannot be reached any more
                failure.append(ConnectionError("refused"))
                return
            self._session = _Session([_Result(json.dumps({"id": "c" * 32})), _Result('{"results": []}')])
            ready.set()
            await closing.wait()
        finally:
            self._session = None
            ready.set()

    monkeypatch.setattr(McpTransport, "_own_session", own)
    transport = McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c")
    path = tmp_path / "ledger.jsonl"
    caps = {"memory_search": 1} if state == "full" else {}
    throttle = TokenBucket(per_minute=6000, burst=100)

    async def scenario() -> list[tuple[Recall, str | None]]:
        gw = gateway(transport, ledger=QuotaLedger(path, monthly_caps=caps), throttle=throttle)
        await gw.recall_behavior("x")  # opens the session and the conversation
        await transport.aclose()  # the session is gone; the conversation stays known
        if state == "corrupt":
            with path.open("a", encoding="utf-8") as handle:
                handle.write("not json\n")
        # ``gw`` knows its conversation; ``fresh`` would have to create one first.
        fresh = gateway(transport, ledger=QuotaLedger(path, monthly_caps=caps), throttle=throttle)
        out = []
        for each in (gw, fresh):
            out.append((await each.recall_behavior("x"), each.degraded))
        return out

    for recall, reason in run(scenario()):
        assert recall.degraded  # as before sessions were opened first, not ConnectFailed
        assert reason is not None
        assert reason.startswith("ledger:")
    assert len(opens) == 1  # no session was reopened for calls the ledger refuses anyway


def test_a_second_recorder_is_refused_without_its_ids_or_the_path(tmp_path: Path) -> None:
    live = settings(
        tmp_path,
        MekoMode.RECORD,
        MEKO_API_KEY=KEY,
        RTA_DATAPACK_SIGNALS=PACKS.signals,
        RTA_DATAPACK_PATTERNS=PACKS.patterns,
    )
    run_id, agent_id = "r-owner@corp.example", "owner@corp.example"
    open_gateway(live, agent_id=agent_id, run_id=run_id)
    with pytest.raises(FileExistsError) as refused:
        open_gateway(live, agent_id=agent_id, run_id=run_id)
    error = refused.value
    # The error of the failed exclusive create names the path, so it must not be in the chain.
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.filename is None
    text = f"{error} {error.args!r}"
    for leak in ("@", "corp.example", "owner", "r-owner", str(tmp_path), "cassettes"):
        assert leak not in text
    assert "use a new run id" in text


def _record_settings(tmp_path: Path, packs: Datapacks = PACKS) -> Settings:
    return settings(
        tmp_path,
        MekoMode.RECORD,
        MEKO_API_KEY=KEY,
        RTA_DATAPACK_SIGNALS=packs.signals,
        RTA_DATAPACK_PATTERNS=packs.patterns,
    )


def test_the_manifest_is_never_written_in_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import contextlib
    import io
    import os

    real_open = io.open

    def crashing_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        # Writing the manifest in place: the process dies after the file was truncated.
        if (
            isinstance(file, str | os.PathLike)
            and Path(file).name == "manifest.json"
            and set(mode) & set("wax+")
        ):
            real_open(file, "w", encoding="utf-8").close()
            raise OSError("the recorder died while it wrote the manifest")
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(io, "open", crashing_open)
    record = _record_settings(tmp_path)
    for agent in ("arm-a", "arm-b"):  # the first recorder publishes it, the second finds it
        with contextlib.suppress(OSError):
            open_gateway(record, agent_id=agent, run_id="r1")
    monkeypatch.undo()
    # The completed recording still replays: its manifest was published whole and never rewritten.
    replayer = open_gateway(settings(tmp_path, MekoMode.REPLAY), agent_id="arm-a", run_id="r1")
    assert replayer.datapacks == PACKS
    assert sorted(p.name for p in (tmp_path / "cassettes" / "r1").iterdir()) == [
        "arm-a.jsonl",
        "arm-b.jsonl",
        "manifest.json",
    ]


def test_a_recorder_with_other_datapacks_is_refused(tmp_path: Path) -> None:
    other = Datapacks(
        UUID("37849a1a-0000-4000-8000-0000000000a1"), UUID("6ee5ba35-0000-4000-8000-0000000000a2")
    )
    open_gateway(_record_settings(tmp_path), agent_id="arm-a", run_id="r1")
    manifest = tmp_path / "cassettes" / "r1" / "manifest.json"
    published = manifest.read_bytes()
    with pytest.raises(ValueError, match="other datapacks") as refused:
        open_gateway(_record_settings(tmp_path, other), agent_id="arm-b", run_id="r1")
    error = refused.value
    assert error.__cause__ is None
    assert error.__context__ is None
    text = f"{error} {error.args!r}"
    for leak in (str(PACKS.signals), str(PACKS.patterns), str(other.signals), str(other.patterns)):
        assert leak not in text
    for leak in ("r1", "arm-", str(tmp_path), "manifest"):
        assert leak not in text
    assert manifest.read_bytes() == published  # the first recording's ids stay
    assert not (tmp_path / "cassettes" / "r1" / "arm-b.jsonl").exists()  # and no cassette blocks the id
    # A recorder of the run with the same datapacks is still welcome.
    open_gateway(_record_settings(tmp_path), agent_id="arm-b", run_id="r1")
    assert manifest.read_bytes() == published


# ----- review 2 of the deferred follow-ups -------------------------------------------------------


def _stall_after_sync(monkeypatch: pytest.MonkeyPatch, now: list[datetime], until: datetime) -> list[bool]:
    """Once armed, the next fsync stalls the process (a suspended machine, a stalled disk): the
    clock jumps to ``until``. Returns the arming switch."""
    import os

    armed = [False]
    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        real_fsync(fd)
        if armed[0]:
            armed[0] = False
            now[0] = until

    monkeypatch.setattr(os, "fsync", fsync)
    return armed


def test_a_call_stalled_after_its_reservation_is_not_sent_into_the_next_month(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The search is reserved at 23:45 on the last day of December, outside the month-end margin,
    # so it counts in December only. The process then stalls while the record is synced, until
    # 00:15 on 1 January. Sent then, it would be a January search that January's count does not
    # hold, and another gateway would still get January's only search: two sent in January,
    # against a cap of one.
    now = [datetime(2026, 12, 31, 23, 45, tzinfo=UTC)]
    sent: list[tuple[str, str]] = []

    async def own(self: McpTransport, ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        self._session = _ClockedSession(now, sent)
        ready.set()
        try:
            await closing.wait()
        finally:
            self._session = None

    monkeypatch.setattr(McpTransport, "_own_session", own)
    stall = _stall_after_sync(monkeypatch, now, datetime(2027, 1, 1, 0, 15, tzinfo=UTC))
    transport = McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c")
    path = tmp_path / "ledger.jsonl"
    fast = TokenBucket(per_minute=6000, burst=100)

    def ledger() -> QuotaLedger:
        return QuotaLedger(path, monthly_caps={"memory_search": 1}, clock=lambda: now[0])

    async def scenario() -> list[Any]:
        stalled = gateway(transport, ledger=ledger(), throttle=fast)
        other = MemoryGateway(
            transport, PACKS, agent_id="arm-b", run_id="seed-0", ledger=ledger(), throttle=fast
        )
        outcomes: list[Any] = []
        stall[0] = True
        try:
            outcomes.append(await stalled.recall_behavior("x"))
        except ConnectFailed as error:
            outcomes.append(type(error).__name__)
        outcomes.append(await other.recall_behavior("x"))  # January's only search
        outcomes.append(await other.recall_behavior("x"))  # January's cap is reached
        await transport.aclose()
        return outcomes

    outcomes = run(scenario())
    searches = [month for tool, month in sent if tool == "memory_search"]
    assert searches.count("2027-01") <= 1  # never more than January's cap
    assert searches == ["2027-01"]
    assert outcomes[0] == "ReservationExpired"  # not sent: its reservation covered December only
    assert outcomes[1] == Recall()
    assert outcomes[2].degraded
    # The attempt never sent still counts in December (the ledger may overcount, never undercount).
    for day in (datetime(2026, 12, 30, tzinfo=UTC), datetime(2027, 1, 2, tzinfo=UTC)):
        assert QuotaLedger(path, clock=lambda day=day: day).used("memory_search") == 1


def test_a_write_whose_reservation_expired_is_released_not_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [datetime(2026, 12, 31, 23, 45, tzinfo=UTC)]
    stall = _stall_after_sync(monkeypatch, now, datetime(2027, 1, 1, 0, 15, tzinfo=UTC))
    fake = Metered()
    ledger = QuotaLedger(tmp_path / "ledger.jsonl", clock=lambda: now[0])
    gw = gateway(fake, ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))

    async def scenario() -> tuple[BaseException, list[tuple[str, str]], str | None]:
        stall[0] = True
        with pytest.raises(ConnectFailed) as refused:
            await gw.write_signal("k", "x")
        unresolved = gw.unresolved_writes()
        return refused.value, unresolved, await gw.write_signal("k", "x")  # a new reservation

    error, unresolved, again = run(scenario())
    assert type(error).__name__ == "ReservationExpired"
    assert unresolved == []  # never sent, so not in doubt
    assert again is not None
    assert sum(tool == "memory_add" for tool, _ in fake.calls) == 1  # only the second attempt left
    # Both attempts count: the one never sent in December, the new one in January.
    for day in (datetime(2026, 12, 30, tzinfo=UTC), datetime(2027, 1, 2, tzinfo=UTC)):
        assert QuotaLedger(ledger.path, clock=lambda day=day: day).used("memory_add") == 1
    assert gw.degraded is None


def test_a_reservation_covers_only_the_months_it_counted_in(tmp_path: Path) -> None:
    from rta.memory.errors import ReservationExpired

    def reserved(at: datetime) -> Any:
        ledger = QuotaLedger(tmp_path / f"{at:%d%H%M}.jsonl", clock=lambda: at)
        return ledger.reserve("memory_search")

    def at(*parts: int) -> datetime:
        return datetime(*parts, tzinfo=UTC)

    late = reserved(at(2026, 12, 31, 23, 45))  # December only
    assert late.months == ("2026-12",)
    assert late.covers(at(2026, 12, 31, 23, 49, 59))
    assert not late.covers(at(2026, 12, 31, 23, 50))  # Meko's clock may already say January
    assert not late.covers(at(2027, 1, 1, 0, 15))
    near = reserved(at(2026, 12, 31, 23, 55))  # both months
    assert set(near.months) == {"2026-12", "2027-01"}
    assert near.covers(at(2027, 1, 1, 0, 15))
    assert near.covers(at(2027, 1, 31, 23, 49))
    assert not near.covers(at(2027, 1, 31, 23, 50))
    early = reserved(at(2027, 1, 1, 0, 5))  # both months, from the other side of midnight
    assert set(early.months) == {"2026-12", "2027-01"}
    assert early.covers(at(2026, 12, 31, 23, 59))  # a clock set back a little
    assert QuotaLedger(tmp_path / "u.jsonl").reserve("conversation_create") is None  # not metered
    # A transport refuses to send an expired call, and records nothing.
    fake = Metered()
    args = {"query": "x", "datapack_id": str(PACKS.signals)}
    expired = QuotaLedger(tmp_path / "e.jsonl", clock=lambda: at(2026, 12, 31, 23, 45)).reserve(
        "memory_search"
    )
    stale = type(expired)(expired.tool, expired.months, lambda: at(2027, 1, 1, 0, 15))
    with pytest.raises(ReservationExpired):
        run(fake.call("memory_search", args, reservation=stale))
    assert fake.calls == []


LEAKS = ("@", "corp.example", "owner")


def _assert_withheld(error: BaseException, *leaks: str) -> None:
    """``error`` carries no path: no cause or context, no file names, none of ``leaks``."""
    assert error.__cause__ is None
    assert error.__context__ is None
    assert getattr(error, "filename", None) is None
    assert getattr(error, "filename2", None) is None
    text = f"{error} {error.args!r}"
    for leak in leaks:
        assert leak not in text, (leak, text)


@pytest.mark.parametrize("blocked", ["ledger is a folder", "its folder is a file", "unreadable record"])
def test_a_ledger_that_cannot_be_used_degrades_without_naming_its_path(tmp_path: Path, blocked: str) -> None:
    owner = tmp_path / "owner@corp.example"
    if blocked == "ledger is a folder":
        owner.mkdir()
        path = owner
    elif blocked == "its folder is a file":
        owner.write_text("")
        path = owner / "meko-ledger.jsonl"
    else:  # the decoding error would quote the record, run id and all
        path = tmp_path / "meko-ledger.jsonl"
        path.write_text('{"ts": "2026-12-01T00:00:00Z", "run": "owner@corp.example", \n', encoding="utf-8")
    ledger = QuotaLedger(path, run_id="r-owner@corp.example")
    refusals = (
        lambda: ledger.check("memory_search"),
        lambda: ledger.reserve("memory_search"),
        lambda: ledger.used("memory_search"),
        lambda: ledger.mark_exhausted("memory_search"),
    )
    for refuse in refusals:
        with pytest.raises(LedgerCorrupt) as refused:
            refuse()
        _assert_withheld(refused.value, *LEAKS, str(tmp_path))
    fake = Metered()
    gw = gateway(fake, ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))
    assert run(gw.recall_behavior("x")).degraded  # degraded, not an error naming the path
    assert gw.degraded is not None
    assert gw.degraded.startswith("ledger:")
    assert not any(leak in gw.degraded for leak in LEAKS)
    assert not any(tool == "memory_search" for tool, _ in fake.calls)


@pytest.mark.parametrize("blocked", ["its folder is a file", "unreadable line"])
def test_a_write_index_that_cannot_be_used_is_refused_without_its_path(tmp_path: Path, blocked: str) -> None:
    if blocked == "its folder is a file":
        owner = tmp_path / "owner@corp.example"
        owner.write_text("")
        path = owner / "meko-writes.jsonl"
    else:  # the decoding error would quote the line, run id and key included
        path = tmp_path / "meko-writes.jsonl"
        path.write_text('{"datapack_id": "p", "key": "r-owner@corp.example/k", "state": \n', encoding="utf-8")
    with pytest.raises(OSError, match="write index") as refused:
        WriteIndex(path)
    from rta.memory import StorageFailed

    assert isinstance(refused.value, StorageFailed)
    _assert_withheld(refused.value, *LEAKS, str(tmp_path))


@pytest.mark.parametrize(
    "blocked",
    ["record: run folder is a file", "replay: cassette is a folder", "live: ledger folder is a file"],
)
def test_opening_a_gateway_on_unusable_files_never_names_the_path(tmp_path: Path, blocked: str) -> None:
    run_id, agent_id = "r-owner@corp.example", "owner@corp.example"
    folder = tmp_path / "cassettes" / run_id
    if blocked.startswith("record"):
        folder.parent.mkdir(parents=True)
        folder.write_text("")  # a regular file where the run's recordings belong
        config = _record_settings(tmp_path)
    elif blocked.startswith("replay"):
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text(
            json.dumps({"signals": str(PACKS.signals), "patterns": str(PACKS.patterns)}), encoding="utf-8"
        )
        (folder / f"{agent_id}.jsonl").mkdir()  # a folder where the agent's cassette belongs
        config = settings(tmp_path, MekoMode.REPLAY)
    else:
        owner = tmp_path / "owner@corp.example"
        owner.write_text("")  # a regular file where the ledger's folder belongs
        config = settings(
            tmp_path,
            MekoMode.LIVE,
            MEKO_API_KEY=KEY,
            RTA_DATAPACK_SIGNALS=PACKS.signals,
            RTA_DATAPACK_PATTERNS=PACKS.patterns,
            RTA_LEDGER_FILE=owner / "meko-ledger.jsonl",
        )
    with pytest.raises(OSError, match=r"could not|cannot") as refused:
        open_gateway(config, agent_id=agent_id, run_id=run_id)
    _assert_withheld(refused.value, *LEAKS, str(tmp_path), "cassettes")


def test_a_cassette_that_cannot_be_written_never_names_its_path(tmp_path: Path) -> None:
    path = tmp_path / "r-owner@corp.example" / "owner@corp.example.jsonl"
    tape = Cassette(path)
    path.mkdir(parents=True)  # the cassette cannot be appended to any more
    with pytest.raises(OSError, match="cassette could not be written") as refused:
        run(gateway(RecordingTransport(FakeMeko(), tape)).recall_behavior("x"))
    _assert_withheld(refused.value, *LEAKS, str(tmp_path))


@pytest.mark.parametrize("caller", ["holding the session", "new"])
def test_a_session_that_began_closing_is_never_used(tmp_path: Path, caller: str) -> None:
    # Two gateways share a transport. One closes it, and the teardown is paused after the SDK
    # session has closed. A write through the other gateway must not reach that session: the SDK
    # would refuse it before the server saw it, and it would look like a failure in transit,
    # a write left pending forever. A caller holding the session gets ConnectFailed (not sent, so
    # the write is released); a new caller waits for the teardown and opens another session.
    adds: list[str] = []

    def serve(request: Any) -> list[Any]:
        name = request.params["name"] if request.method == "tools/call" else None
        if name == "memory_add":
            adds.append(request.params["arguments"]["text"])
            return [tool_answer(request, {"results": [{"id": f"m{len(adds)}"}]})]
        if name == "conversation_create":
            return [tool_answer(request, {"id": "c" * 32})]
        return [tool_answer(request, {"results": []})]

    closed, resume = asyncio.Event(), asyncio.Event()

    async def after_close() -> None:
        closed.set()
        await resume.wait()

    transport, received = sdk_transport(serve, after_close)
    ledger = QuotaLedger(tmp_path / "ledger.jsonl")
    held, release = asyncio.Event(), asyncio.Event()
    hold, ticks = [False], [0.0]

    async def throttled(seconds: float) -> None:
        if hold[0]:
            hold[0] = False
            held.set()
            await release.wait()
        ticks[0] += seconds

    async def scenario() -> tuple[Any, list[tuple[str, str]], list[str], Any]:
        closer = gateway(transport, ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))
        other = MemoryGateway(
            transport,
            PACKS,
            agent_id="arm-b",
            run_id="seed-0",
            ledger=ledger,
            throttle=TokenBucket(per_minute=60, burst=1, clock=lambda: ticks[0], sleep=throttled),
            writes=WriteIndex(tmp_path / "writes.jsonl"),
            retry_waits=(),  # one attempt: the retry of a call never sent is tested elsewhere
        )
        await closer.recall_behavior("x")  # opens the shared session
        await other.recall_behavior("x")  # the other gateway knows its conversation
        writing: asyncio.Task[Any] | None = None
        if caller == "holding the session":
            hold[0] = True
            writing = asyncio.create_task(other.write_signal("k", "x"))
            await asyncio.wait_for(held.wait(), 10)  # it has the session and waits for the throttle
        closing = asyncio.create_task(closer.aclose())
        await asyncio.wait_for(closed.wait(), 10)  # the SDK session closed; the teardown is paused
        if writing is None:
            writing = asyncio.create_task(other.write_signal("k", "x"))
        else:
            release.set()
        for _ in range(50):  # let the write go as far as it can while the teardown is paused
            await asyncio.sleep(0)
        sent_while_closing = list(adds)
        resume.set()
        await asyncio.wait_for(closing, 10)
        try:
            outcome: Any = await asyncio.wait_for(writing, 10)
        except MekoError as error:
            outcome = error
        unresolved = other.unresolved_writes()
        again = await other.write_signal("k", "x")
        await transport.aclose()
        return outcome, unresolved, sent_while_closing, again

    outcome, unresolved, sent_while_closing, again = run(scenario())
    assert sent_while_closing == []
    assert unresolved == []  # never left in doubt
    if caller == "new":
        assert outcome == "m1"  # sent on a new session, opened once the old one was torn down
        assert again == "m1"
    else:
        assert isinstance(outcome, ConnectFailed)  # not sent: its session had begun closing
        assert again == "m1"  # released, so the next write sends it
    assert adds == ["x"]
    assert received.count("initialize") == 2


# ----- review 3 of the deferred follow-ups -------------------------------------------------------

_WIRE = "WIRE-TEXT-7f3a"  # stands for the server's own text, which no cassette or error may hold
_UNREADABLE_REPLIES: dict[str, Any] = {
    "plain text": f"{_WIRE} upstream timeout",  # not JSON
    "wrapped text": {"result": f"{_WIRE} upstream timeout"},  # Meko's wrapper, around text
    "a list": [_WIRE],
    "rows that are text": {"results": _WIRE},
}


@pytest.mark.parametrize("call", ["search", "write"])
@pytest.mark.parametrize(
    ("layer", "reply"),
    [("mcp", name) for name in _UNREADABLE_REPLIES]
    + [("scripted", "plain text"), ("scripted", "a list"), ("scripted", "rows that are text")],
)
def test_an_unreadable_reply_is_refused_before_anything_records_it(
    tmp_path: Path, layer: str, reply: str, call: str
) -> None:
    # A reply the gateway cannot read must never reach a cassette verbatim. It is refused with a
    # fixed TransportFailed before anything records it, whatever transport returned it: the live
    # one checks it while decoding, and the gateway checks any other transport's reply. Meko may
    # have acted on the call, so a write stays in doubt and is never sent again.
    tool = "memory_search" if call == "search" else "memory_add"
    payload = _UNREADABLE_REPLIES[reply]
    tape = Cassette(tmp_path / "arm-c.jsonl")
    writes = WriteIndex(tmp_path / "writes.jsonl")
    if layer == "mcp":
        text = payload if isinstance(payload, str) else json.dumps(payload)
        live, _ = live_transport_answers([_Result(json.dumps({"id": "c" * 32})), _Result(text)])
        ledger = QuotaLedger(tmp_path / "ledger.jsonl")
        throttle = TokenBucket(per_minute=6000, burst=100)
        gw = gateway(RecordingTransport(live, tape), ledger=ledger, throttle=throttle, writes=writes)
    else:
        gw = gateway(RecordingTransport(Scripted({tool: [payload]}), tape), writes=writes)

    async def scenario() -> tuple[MekoError, str | None]:
        with pytest.raises(MekoError) as caught:
            await (gw.recall_behavior("x") if call == "search" else gw.write_signal("k", "x"))
        again = await gw.write_signal("k", "x") if call == "write" else None
        await gw.aclose()
        return caught.value, again

    error, again = run(scenario())
    assert type(error) is TransportFailed
    assert error.args == (f"{tool} failed: unexpected reply (details withheld)",)
    assert error.__cause__ is None
    assert error.__context__ is None  # not the parsing error, which quotes the reply
    recorded = tape.path.read_text(encoding="utf-8")
    assert _WIRE not in recorded
    [outcome] = [entry for entry in map(json.loads, recorded.splitlines()) if entry["tool"] == tool]
    assert "response" not in outcome
    assert (outcome["error"]["type"], outcome["sent"]) == ("TransportFailed", True)
    if call == "write":
        assert gw.unresolved_writes() == [(str(PACKS.signals), "seed-0/k")]  # Meko may have stored it
        assert again is None  # so it is not sent again

    async def replay() -> MekoError:
        replayed = gateway(ReplayTransport(Cassette(tape.path)))
        with pytest.raises(MekoError) as caught:
            await (replayed.recall_behavior("x") if call == "search" else replayed.write_signal("k", "x"))
        return caught.value

    assert run(replay()).args == error.args  # replayed as recorded, without a key


def test_a_cassette_line_that_fails_part_way_is_cut_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk can stop an append part-way. The cassette cuts off what reached the file, so
    no partial line is left for the next entry to be glued to (follow-up of PR #18's review)."""
    import errno

    from rta.memory import StorageFailed

    path = tmp_path / "arm-c.jsonl"
    cassette = Cassette(path)
    cassette.append("memory_search", {"query": "a"}, 0, response={"results": []})
    before = path.read_bytes()
    real_open = Path.open

    class HalfThenFull:
        def __init__(self, handle: Any) -> None:
            self.handle = handle

        def __enter__(self) -> HalfThenFull:
            return self

        def __exit__(self, *exc: object) -> None:
            self.handle.close()

        def seek(self, *args: Any) -> int:
            return self.handle.seek(*args)

        def fileno(self) -> int:
            return self.handle.fileno()

        def write(self, data: memoryview) -> int:
            self.handle.write(bytes(data[: len(data) // 2]))
            raise OSError(errno.ENOSPC, "No space left on device")

    def failing_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        handle = real_open(self, *args, **kwargs)
        return HalfThenFull(handle) if self == path else handle

    monkeypatch.setattr(Path, "open", failing_open)
    with pytest.raises(StorageFailed):
        cassette.append("memory_search", {"query": "b"}, 0, response={"results": []})
    monkeypatch.setattr(Path, "open", real_open)
    assert path.read_bytes() == before
    cassette.append("memory_search", {"query": "c"}, 0, response={"results": []})
    assert [json.loads(line)["key"] for line in path.read_text(encoding="utf-8").splitlines()] == [
        cassette_key("memory_search", {"query": "a"}),
        cassette_key("memory_search", {"query": "c"}),
    ]


def test_a_claim_the_cassette_cannot_take_releases_the_write(tmp_path: Path) -> None:
    # The cassette takes a write's claim after the write index marks the key pending, with the
    # index locked. When it cannot (a full disk), nothing has been sent and the key is released
    # again: once there is room again, the same key is sent, exactly once.
    import errno

    from rta.memory import StorageFailed
    from rta.memory.transport import WRITE_CLAIM

    tape = Cassette(tmp_path / "r-owner@corp.example" / "arm-c.jsonl")
    write, full = tape._write, [True]

    def append(line: bytes) -> None:
        if full[0] and WRITE_CLAIM.encode() in line:
            raise OSError(errno.ENOSPC, "No space left on device", str(tape.path))
        write(line)

    tape._write = append  # type: ignore[method-assign]
    fake = FakeMeko()
    gw = gateway(RecordingTransport(fake, tape), writes=WriteIndex(tmp_path / "writes.jsonl"))

    async def scenario() -> tuple[OSError, list[tuple[str, str]], int, str | None, str | None]:
        with pytest.raises(StorageFailed) as caught:
            await gw.write_signal("k", "x")
        unresolved, calls = gw.unresolved_writes(), len(fake.calls)
        full[0] = False  # storage restored
        return (
            caught.value,
            unresolved,
            calls,
            await gw.write_signal("k", "x"),
            await gw.write_signal("k", "x"),
        )

    error, unresolved, calls, first, second = run(scenario())
    assert str(error) == "a cassette could not be written"
    _assert_withheld(error, *LEAKS, str(tmp_path))
    assert unresolved == []  # released: nothing was sent
    assert calls == 0
    assert first is not None
    assert second == first  # done, not sent again
    assert [tool for tool, _ in fake.calls].count("memory_add") == 1
    assert gw.unresolved_writes() == []
    assert WriteIndex(tmp_path / "writes.jsonl").get(str(PACKS.signals), "seed-0/k") == first


def _legacy(path: Path) -> bytes:
    """The cassette at ``path`` as recorders wrote it before its lines were ASCII: raw UTF-8."""
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]
    return "".join(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n" for entry in entries).encode()


@pytest.mark.parametrize("torn", ["part of a UTF-8 character", "an incomplete line"])
def test_a_torn_cassette_is_refused_without_its_contents(tmp_path: Path, torn: str) -> None:
    # An interrupted append can leave part of a character or of a line. Reading the cassette must
    # not raise the decoding error: it holds the bytes (UnicodeDecodeError.object) or the line
    # (JSONDecodeError.doc), and with them what Meko answered. Cassettes are ASCII now, but one
    # recorded before held raw UTF-8, as this one does.
    from rta.memory import StorageFailed

    path = tmp_path / "arm-c.jsonl"
    text = f"{_WIRE} at the café"

    async def scenario(gw: MemoryGateway) -> None:
        await gw.write_signal("k", text)
        await gw.recall_behavior(text)  # its answer holds the text

    run(scenario(gateway(RecordingTransport(FakeMeko(), Cassette(path)))))
    whole = _legacy(path)
    if torn == "part of a UTF-8 character":
        cut = whole.index("é".encode()) + 1
    else:
        cut = whole.index(_WIRE.encode()) + len(_WIRE)
    path.write_bytes(whole[:cut])
    with pytest.raises(StorageFailed) as refused:
        Cassette(path)
    error = refused.value
    assert error.args == ("a cassette could not be read",)
    _assert_withheld(error, _WIRE, str(tmp_path))
    held = [getattr(error, name, None) for name in dir(error) if not name.startswith("__")]
    assert not any(_WIRE in repr(value) for value in held if not callable(value))
    for name in ("object", "doc", "strerror"):
        assert getattr(error, name, None) is None


@pytest.mark.parametrize("written", ["ascii", "raw UTF-8, as before"])
def test_a_reply_with_line_separators_replays(tmp_path: Path, written: str) -> None:
    # A recorded string may hold U+2028 or U+0085. Cassettes escape them now, but one recorded
    # before holds them as they are, and str.splitlines would cut the recorded line there: a
    # cassette is read by "\n" alone.
    path = tmp_path / "arm-c.jsonl"

    async def scenario(gw: MemoryGateway) -> Recall:
        await gw.write_signal("k", "first\N{LINE SEPARATOR}second\x85third")
        return await gw.recall_behavior("first second third")

    recorded = run(scenario(gateway(RecordingTransport(FakeMeko(), Cassette(path)))))
    assert recorded.hits[0].text == "first\N{LINE SEPARATOR}second\x85third"
    if written == "ascii":
        assert path.read_bytes().isascii()
    else:
        path.write_bytes(_legacy(path))
        assert "\N{LINE SEPARATOR}" in path.read_text(encoding="utf-8")
    assert run(scenario(gateway(ReplayTransport(Cassette(path))))) == recorded


# ----- review 4 of the deferred follow-ups -------------------------------------------------------

# Answers outside the documented form of their tool's answer. Each holds the server's own text
# (``_WIRE``) where the gateway would otherwise have recorded it.
_OUTSIDE_THE_FORM: dict[str, tuple[str, Any]] = {
    "an add with text beside a status": ("memory_add", {"result": f"{_WIRE} stored", "status": "ok"}),
    "an add without rows": ("memory_add", {"results": [], "detail": _WIRE}),
    "an add whose row has no id": ("memory_add", {"results": [{"memory": _WIRE, "event": "ADD"}]}),
    "an add with an empty id": ("memory_add", {"results": [{"id": "", "memory": _WIRE}]}),
    "an add with a numeric id": ("memory_add", {"results": [{"id": 7, "memory": _WIRE}]}),
    "a search with null rows": ("memory_search", {"results": None, "detail": _WIRE}),
    "a search without rows": ("memory_search", {"status": _WIRE}),
    "a search row without an id": ("memory_search", {"results": [{"memory": _WIRE}]}),
    "a search row whose text is an object": (
        "memory_search",
        {"results": [{"id": "m1", "memory": {"t": _WIRE}}]},
    ),
    "a search row whose metadata is text": ("memory_search", {"results": [{"id": "m1", "metadata": _WIRE}]}),
    "a search row whose score is text": ("memory_search", {"results": [{"id": "m1", "score": _WIRE}]}),
    "a search row whose score overflows a float": (
        "memory_search",
        {"results": [{"id": "m1", "score": 10**400}]},
    ),
    "a context search without buckets": ("context_search", {"results": None, "agent_hint": _WIRE}),
    "a context search bucket of text": ("context_search", {"results": {"memory": _WIRE}}),
    "a conversation without an id": ("conversation_create", {"status": _WIRE}),
    "a turn without a message id": ("conversation_add_message", {"status": "accepted", "detail": _WIRE}),
    "a case file without an artifact id": ("artifact_put", {"stored_in": _WIRE}),
    "token usage that is a list": ("track_token_usage", [_WIRE]),
}


async def _invoke(gw: MemoryGateway, tool: str) -> Any:
    """The gateway method that calls ``tool`` (a recall creates the conversation first)."""
    if tool == "memory_add":
        return await gw.write_signal("k", "x")
    if tool in ("memory_search", "conversation_create"):
        return await gw.recall_behavior("x")
    if tool == "context_search":
        return await gw.recall_pattern_candidates("x")
    if tool == "conversation_add_message":
        return await gw.log_turn("in", "out", seed="t1")
    if tool == "artifact_put":
        return await gw.put_case_file("c.json", {"a": 1})
    return await gw.track_tokens("llm", 1, 2)


@pytest.mark.parametrize("layer", ["mcp", "scripted"])
@pytest.mark.parametrize("case", list(_OUTSIDE_THE_FORM))
def test_a_reply_outside_its_documented_form_is_refused_before_anything_records_it(
    tmp_path: Path, case: str, layer: str
) -> None:
    # Each tool's answer has a documented form, with the fields the gateway reads and their types
    # (a memory id is a non-empty string, search rows are objects with their ids). Anything else
    # is refused with a fixed TransportFailed before it is scrubbed, recorded or marked done,
    # whichever transport returned it: nothing of it reaches the cassette, a write is never
    # marked done without its id, and Meko may have acted on it, so a write stays in doubt.
    tool, reply = _OUTSIDE_THE_FORM[case]
    tape = Cassette(tmp_path / "arm-c.jsonl")
    writes = WriteIndex(tmp_path / "writes.jsonl")
    if layer == "mcp":
        answers = [] if tool == "conversation_create" else [_Result(json.dumps({"id": "c" * 32}))]
        live, _ = live_transport_answers([*answers, _Result(json.dumps(reply))])
        ledger = QuotaLedger(tmp_path / "ledger.jsonl")
        throttle = TokenBucket(per_minute=6000, burst=100)
        gw = gateway(RecordingTransport(live, tape), ledger=ledger, throttle=throttle, writes=writes)
    else:
        gw = gateway(RecordingTransport(Scripted({tool: [reply]}), tape), writes=writes)

    async def scenario() -> MekoError:
        with pytest.raises(MekoError) as caught:
            await _invoke(gw, tool)
        await gw.aclose()
        return caught.value

    error = run(scenario())
    assert type(error) is TransportFailed
    assert error.args == (f"{tool} failed: unexpected reply (details withheld)",)
    assert error.__cause__ is None
    assert error.__context__ is None
    recorded = tape.path.read_text(encoding="utf-8")
    assert _WIRE not in recorded
    [outcome] = [entry for entry in map(json.loads, recorded.splitlines()) if entry["tool"] == tool]
    assert "response" not in outcome
    assert (outcome["error"]["type"], outcome["sent"]) == ("TransportFailed", True)
    if tool == "memory_add":
        assert gw.unresolved_writes() == [(str(PACKS.signals), "seed-0/k")]  # Meko may have stored it
        assert writes.get(str(PACKS.signals), "seed-0/k") is None  # never marked done without its id

    async def replay() -> MekoError:
        replayed = gateway(ReplayTransport(Cassette(tape.path)))
        with pytest.raises(MekoError) as caught:
            await _invoke(replayed, tool)
        return caught.value

    assert run(replay()).args == error.args  # replayed as recorded, without a key


def test_a_recording_keeps_only_the_fields_the_gateway_reads(tmp_path: Path) -> None:
    # Meko's answers carry more than the gateway reads: hashes, timestamps, statuses and hints in
    # the server's own words. A recording keeps only the fields the gateway reads (an allow-list),
    # and replays the same, also from a cassette recorded before, which kept whole answers.
    from rta.memory.gateway import MemoryHit

    row = {
        "id": "m1",
        "memory": "push bombing at night",
        "metadata": {"kind": "signal"},
        "score": 0.68,
        "hash": _WIRE,
        "created_at": _WIRE,
        "raw_similarity_score": 0.68,
        "role": "user",
    }
    passage = {"id": "kb1", "chunk_text": "card testing ring", "document_id": _WIRE, "distance": 0.4}
    replies: dict[str, list[Any]] = {
        "conversation_create": [
            {"id": "c" * 32, "title": _WIRE},
            {"conversation_id": "d" * 32, "title": _WIRE},
        ],
        "memory_search": [{"results": [row], "note": _WIRE}],
        "context_search": [
            {
                "results": {"memory": [row], "knowledge_base": [passage], "conversation": {"hits": [_WIRE]}},
                "agent_hint": _WIRE,
                "match_quality": "low",
            }
        ],
        "memory_add": [
            {"results": [{"id": "m2", "memory": _WIRE, "event": "ADD", "role": "user"}, {"id": _WIRE}]}
        ],
        "conversation_add_message": [{"status": "accepted", "message_id": "t1", "conversation_id": _WIRE}],
        "artifact_put": [{"artifact_id": "a1", "filename": _WIRE, "stored_in": "db"}],
        "track_token_usage": [{"recorded": True, "detail": _WIRE}],
    }
    path = tmp_path / "arm-c.jsonl"

    async def scenario(gw: MemoryGateway) -> list[Any]:
        return [
            await gw.recall_behavior("x"),
            await gw.recall_pattern_candidates("x"),
            await gw.write_signal("k", "x"),
            await gw.log_turn("in", "out", seed="t1"),
            await gw.put_case_file("c.json", {"a": 1}),
            await gw.track_tokens("llm", 1, 2),
        ]

    whole = {tool: list(answers) for tool, answers in replies.items()}
    recorded = run(scenario(gateway(RecordingTransport(Scripted(replies), Cassette(path)))))
    hit = MemoryHit("m1", "push bombing at night", 0.68, {"kind": "signal"}, "memory")
    assert recorded[0] == Recall((hit,))
    # A knowledge-base passage's text is its chunk_text.
    assert recorded[1] == Recall((hit, MemoryHit("kb1", "card testing ring", None, {}, "knowledge_base")))
    assert recorded[2:4] == ["m2", "t1"]
    assert recorded[4].artifact_id == "a1"
    text = path.read_text(encoding="utf-8")
    assert _WIRE not in text
    for field in ("hash", "agent_hint", "document_id", "status", "event", "conversation_id", "title"):
        assert f'"{field}"' not in text, field
    assert run(scenario(gateway(ReplayTransport(Cassette(path))))) == recorded
    # A cassette recorded before kept whole answers (scrubbed): it replays the same.
    entries = [json.loads(line) for line in text.splitlines()]
    for entry in entries:
        if "response" in entry and entry["tool"] in whole:
            entry["response"] = scrub(whole[entry["tool"]].pop(0))
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
    assert _WIRE in path.read_text(encoding="utf-8")
    assert run(scenario(gateway(ReplayTransport(Cassette(path))))) == recorded


def test_an_empty_structured_reply_is_an_answer(tmp_path: Path) -> None:
    # track_token_usage may answer with an empty JSON object as its structured content and no
    # text: that is an answer in its documented form, not a missing one.
    empty = _Result("")
    empty.content = []
    empty.structured_content = {}
    live, _ = live_transport_answers([_Result(json.dumps({"id": "c" * 32})), empty])
    ledger = QuotaLedger(tmp_path / "ledger.jsonl")
    gw = gateway(live, ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))

    async def scenario() -> None:
        await gw.track_tokens("llm", 1, 2)
        await gw.aclose()

    run(scenario())


@pytest.mark.parametrize("layer", ["mcp", "scripted"])
@pytest.mark.parametrize("where", ["text", "metadata key", "id"])
def test_a_reply_with_a_lone_surrogate_is_refused_before_anything_records_it(
    tmp_path: Path, where: str, layer: str
) -> None:
    # JSON can escape a lone surrogate, and json.loads reads it back. A string holding one cannot
    # be encoded as UTF-8: recording it raised UnicodeEncodeError, whose ``object`` held the whole
    # line, answer and all. It is not valid Unicode, so not in the documented form: refused with
    # a fixed TransportFailed before anything records it.
    lone = "\ud800"
    row: dict[str, Any] = {"id": "m1", "memory": _WIRE}
    if where == "text":
        row["memory"] = f"{_WIRE} {lone}"
    elif where == "metadata key":
        row["metadata"] = {f"k{lone}": _WIRE}
    else:
        row["id"] = f"m{lone}"
    reply = {"results": [row]}
    tape = Cassette(tmp_path / "arm-c.jsonl")
    if layer == "mcp":
        wire = json.dumps(reply)  # the surrogate escaped, as a server may send it
        assert "\\ud800" in wire
        live, _ = live_transport_answers([_Result(json.dumps({"id": "c" * 32})), _Result(wire)])
        ledger = QuotaLedger(tmp_path / "ledger.jsonl")
        throttle = TokenBucket(per_minute=6000, burst=100)
        gw = gateway(RecordingTransport(live, tape), ledger=ledger, throttle=throttle)
    else:
        gw = gateway(RecordingTransport(Scripted({"memory_search": [reply]}), tape))

    async def scenario() -> MekoError:
        with pytest.raises(MekoError) as caught:
            await gw.recall_behavior("x")
        await gw.aclose()
        return caught.value

    error = run(scenario())
    assert type(error) is TransportFailed
    assert error.args == ("memory_search failed: unexpected reply (details withheld)",)
    assert error.__cause__ is None
    assert error.__context__ is None
    recorded = tape.path.read_text(encoding="utf-8")
    assert _WIRE not in recorded
    entries = [json.loads(line) for line in recorded.splitlines()]
    [outcome] = [entry for entry in entries if entry["tool"] == "memory_search"]
    assert outcome["error"]["type"] == "TransportFailed"


def test_a_cassette_line_is_ascii_and_never_fails_to_encode(tmp_path: Path) -> None:
    # Whatever reaches a cassette is written as ASCII JSON: a lone surrogate, accents and line
    # separators are escaped, so encoding cannot fail, and a replay reads the same strings back.
    # An entry that cannot be serialized at all raises a fixed StorageFailed without a chain and
    # writes nothing.
    from rta.memory import StorageFailed

    path = tmp_path / "arm-c.jsonl"
    tape = Cassette(path)
    args = {"query": "x", "datapack_id": str(PACKS.signals)}
    odd = {"results": [{"id": "m1", "memory": f"{_WIRE} \ud800 café \u2028 \x85"}]}
    tape.append("memory_search", args, 0, response=odd)
    raw = path.read_bytes()
    assert raw.isascii()
    assert raw.count(b"\n") == 1
    assert Cassette(path).take("memory_search", args, 0)["response"] == odd
    with pytest.raises(StorageFailed) as refused:
        tape.append("memory_search", args, 1, response={"results": [{"id": "m1", "memory": {_WIRE}}]})
    assert refused.value.args == ("a cassette could not be written",)
    _assert_withheld(refused.value, _WIRE, str(tmp_path))
    assert path.read_bytes() == raw


class _Volume:
    """The one volume that holds a test's ledger, write index and cassettes. Once it is full,
    every write to a file on it that would make it longer fails with ENOSPC; truncating a file
    or overwriting bytes it already holds still works, as neither needs space. ``fill_after``
    fills it as soon as a write holding that text went through."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, root: Path, fill_after: str | None) -> None:
        import pathlib

        self.full = False
        self.fill_after = fill_after
        real = pathlib.Path.open
        volume = self

        def open_on_volume(path: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
            handle = real(path, mode, *args, **kwargs)
            if set(mode) & set("wax+") and Path(path).is_relative_to(root):
                return _OnVolume(handle, volume, path)
            return handle

        monkeypatch.setattr(pathlib.Path, "open", open_on_volume)


class _OnVolume:
    def __init__(self, handle: Any, volume: _Volume, path: Path) -> None:
        self._handle = handle
        self._volume = volume
        self._path = path

    def write(self, data: Any) -> Any:
        import errno
        import os

        grows = "a" in self._handle.mode or self._handle.tell() + len(data) > os.path.getsize(self._path)
        if self._volume.full and grows:
            raise OSError(errno.ENOSPC, "No space left on device")
        count = self._handle.write(data)
        text = data if isinstance(data, str) else bytes(data).decode("utf-8", "replace")
        if self._volume.fill_after is not None and self._volume.fill_after in text:
            self._volume.full = True
        return count

    def __getattr__(self, name: str) -> Any:
        return getattr(self._handle, name)

    def __enter__(self) -> _OnVolume:
        return self

    def __exit__(self, *exc: object) -> Any:
        return self._handle.__exit__(*exc)


@pytest.mark.parametrize(
    "when",
    ["record: full after the key was marked", "live: full after the key was marked", "record: full before"],
)
def test_a_full_volume_never_strands_a_write_that_never_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    # The write index, the ledger and the cassettes share one volume. When it fills up right
    # after the index marked a key pending, the write cannot leave: a recording cannot record its
    # conversation, or the ledger cannot record the attempt. Nor can an "abandoned" line be
    # added. The key must not stay pending: the index rewrites its own pending line in place as
    # "dropped", which needs no space. A claim the cassette cannot take is released the same way;
    # one the index cannot mark is never recorded. Once there is room again, a fresh gateway
    # sends the key, exactly once.
    from rta.memory import StorageFailed

    live = when.startswith("live")
    volume = _Volume(monkeypatch, tmp_path, fill_after=None if when.endswith("before") else '"pending"')
    volume.full = when.endswith("before")
    index = tmp_path / "meko-writes.jsonl"
    fake = Metered() if live else FakeMeko()

    def opened(cassette: str) -> MemoryGateway:
        writes = WriteIndex(index)
        if live:
            ledger = QuotaLedger(tmp_path / "meko-ledger.jsonl", run_id="seed-0")
            throttle = TokenBucket(per_minute=6000, burst=100)
            return gateway(fake, ledger=ledger, throttle=throttle, writes=writes)
        return gateway(RecordingTransport(fake, Cassette(tmp_path / cassette)), writes=writes)

    async def scenario() -> tuple[Any, list[tuple[str, str]], list[str], str | None]:
        gw = opened("arm-c.jsonl")
        first: Any
        try:
            first = await gw.write_signal("k", "x")
        except OSError as error:
            first = error
        stranded, sent = WriteIndex(index).unresolved(), [tool for tool, _ in fake.calls]
        volume.full, volume.fill_after = False, None  # there is room again
        return first, stranded, sent, await opened("arm-c-again.jsonl").write_signal("k", "x")

    first, stranded, sent, again = run(scenario())
    assert "memory_add" not in sent
    assert stranded == []  # nothing was sent, and the key was not left pending
    assert again is not None  # so it is sent now
    assert [tool for tool, _ in fake.calls].count("memory_add") == 1
    if live:
        assert first is None  # degraded: the ledger could not record the attempt
    else:
        # Full before: the index could not mark the key. Full after it: the cassette could not
        # record the claim, which released the key again.
        assert isinstance(first, StorageFailed)
        if when.endswith("before"):
            assert str(first) == "the write index cannot be read or written"
        else:
            assert str(first) == "a cassette could not be written"
        _assert_withheld(first, str(tmp_path))
    assert WriteIndex(index).unresolved() == []
    assert WriteIndex(index).get(str(PACKS.signals), "seed-0/k") == again


def test_a_claim_whose_line_could_not_be_synced_leaves_the_key_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The pending line reached the file, but syncing it failed: the claim fails, and the line is
    # cut off again, so that no key is left pending that nobody sends.
    import os

    from rta.memory import StorageFailed

    path = tmp_path / "writes.jsonl"
    index = WriteIndex(path)
    real_fsync, failing = os.fsync, [True]

    def fsync(descriptor: int) -> None:
        if failing[0]:
            failing[0] = False
            raise OSError(5, "Input/output error")
        real_fsync(descriptor)

    monkeypatch.setattr(os, "fsync", fsync)
    with pytest.raises(StorageFailed):
        index.claim("pack", "k")
    assert path.read_bytes() == b""
    assert WriteIndex(path).unresolved() == []
    assert WriteIndex(path).claim("pack", "k") == ("claimed", None)


def test_a_release_drops_its_own_pending_line_in_place(tmp_path: Path) -> None:
    # A key that was never sent is released by rewriting the pending line this index wrote as
    # "dropped" in place, wherever it is; if the file was rewritten since, an "abandoned" line
    # is appended.
    path = tmp_path / "writes.jsonl"
    first, second = WriteIndex(path), WriteIndex(path)
    first.claim("pack", "k1")
    second.claim("pack", "k2")
    size = path.stat().st_size
    first.abandon("pack", "k1")  # k2's line follows it: still rewritten in place
    assert path.stat().st_size == size
    assert path.read_text(encoding="utf-8").splitlines()[0].endswith('"state": "dropped"}')
    assert WriteIndex(path).unresolved() == [("pack", "k2")]
    second.abandon("pack", "k2")
    assert path.stat().st_size == size
    first.claim("pack", "k4")
    second.forget("other")  # rewrites the file: another file now, so its line is left alone
    first.abandon("pack", "k4")
    assert path.read_text(encoding="utf-8").splitlines()[-1].endswith('"state": "abandoned"}')
    assert WriteIndex(path).unresolved() == []
    assert WriteIndex(path).claim("pack", "k1") == ("claimed", None)


def test_a_release_on_a_full_volume_does_not_need_the_last_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Write A claims a key, write B appends another claim, then the volume fills up before A is
    # sent. A's release cannot append a line, but rewriting its own line in place needs no space,
    # so a fresh index does not see A's key as pending.
    path = tmp_path / "writes.jsonl"
    volume = _Volume(monkeypatch, tmp_path, fill_after=None)
    first, second = WriteIndex(path), WriteIndex(path)
    first.claim("pack", "a")
    second.claim("pack", "b")
    volume.full = True
    first.abandon("pack", "a")
    assert WriteIndex(path).unresolved() == [("pack", "b")]
    volume.full = False
    assert WriteIndex(path).claim("pack", "a") == ("claimed", None)


def test_a_claim_the_index_could_not_mark_is_not_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The pending line could not be written: the claim fails before the cassette records it, so
    # a replay cannot give its memory_add slot to a later, successful retry.
    from rta.memory import StorageFailed

    volume = _Volume(monkeypatch, tmp_path, fill_after=None)
    index = WriteIndex(tmp_path / "writes.jsonl")
    recorded: list[tuple[str, str | None]] = []
    volume.full = True
    with pytest.raises(StorageFailed):
        index.claim("pack", "k", lambda state, existing: recorded.append((state, existing)))
    assert recorded == []
    volume.full = False
    assert index.claim("pack", "k", lambda state, existing: recorded.append((state, existing))) == (
        "claimed",
        None,
    )
    assert recorded == [("claimed", None)]
