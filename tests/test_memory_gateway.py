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
    Datapacks,
    FakeMeko,
    MekoError,
    MemoryGateway,
    MissingDatapack,
    QuotaExhausted,
    QuotaLedger,
    RateLimited,
    TransportFailed,
    WriteIndex,
    open_gateway,
)
from rta.memory.errors import classify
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
    quiet_wire_loggers,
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
        if tool == "conversation_create":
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
    now = [datetime(2026, 12, 31, 23, 59, tzinfo=UTC)]
    ledger = QuotaLedger(tmp_path / "l.jsonl", monthly_caps={"turns": 1}, clock=lambda: now[0])
    ledger.reserve("conversation_add_message")
    with pytest.raises(BudgetExceeded) as refused:
        ledger.reserve("conversation_add_message")
    assert (refused.value.bucket, refused.value.scope, refused.value.cap) == ("turns", "monthly", 1)
    now[0] = datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
    ledger.reserve("conversation_add_message")  # a new month, a new allowance
    assert ledger.used("turns") == 1
    ledger.reserve("conversation_create")  # unmetered tools are never refused
    assert len((tmp_path / "l.jsonl").read_text().splitlines()) == 2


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
    assert decode("x", "plain text") == "plain text"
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
    error = classify("memory_add", {"error": "denied"}, '{"error":"denied for someone@example.com"}')
    assert "example.com" not in str(error)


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
    error = classify("memory_add", body, json.dumps(body))
    assert "7f3a" not in str(error)
    assert "mko_tkn_secret" not in str(error)
    assert error.code is None
    known = classify("artifact_get", {"error": "ARTIFACT_NOT_FOUND"}, "{}")
    assert known.code == "ARTIFACT_NOT_FOUND"


def test_decode_masks_an_echoed_api_key() -> None:
    echoed = json.dumps({"results": [{"memory": "header was Bearer mko_tkn_secret"}]})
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
    assert recorder.writes.path is None  # a recording starts with an empty index, like its replay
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
    def __init__(self, answers: list[Any]) -> None:
        self.answers = answers

    async def call_tool(self, tool: str, args: dict[str, Any]) -> Any:
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def live_transport(monkeypatch: pytest.MonkeyPatch, answers: list[Any]) -> tuple[McpTransport, list[int]]:
    opened: list[int] = []

    async def own(self: McpTransport, ready: asyncio.Event, closing: asyncio.Event, failure: list) -> None:
        opened.append(1)
        self._session = _Session(answers)
        ready.set()
        await closing.wait()
        self._session = None

    monkeypatch.setattr(McpTransport, "_own_session", own)
    return McpTransport("https://meko.example/mcp", "mko_tkn_secret", "arm-c"), opened


ARGS = {"query": "x", "datapack_id": str(PACKS.signals)}


def test_mcp_error_flag_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    transport, _ = live_transport(monkeypatch, [_Result("PAT_RATE_LIMITED", is_error=True)])

    async def scenario() -> None:
        try:
            await transport.call("memory_search", ARGS)
        finally:
            await transport.aclose()

    with pytest.raises(RateLimited):
        run(scenario())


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
    assert type(errors[1]) is MekoError
    assert isinstance(errors[2], TransportFailed)
    text = " ".join(str(error) for error in errors)
    assert "owner@corp.example" not in text
    assert "mko_tkn_secret" not in text


def test_one_session_for_concurrent_first_calls_closed_from_another_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport, opened = live_transport(monkeypatch, [_Result("{}"), _Result("{}")])

    async def scenario() -> None:
        await asyncio.gather(
            asyncio.create_task(transport.call("memory_search", ARGS)),
            asyncio.create_task(transport.call("memory_search", ARGS)),
        )
        await transport.aclose()  # the session's own task exits its contexts

    run(scenario())
    assert opened == [1]


def test_wire_loggers_are_kept_above_debug(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in WIRE_LOGGERS:
        monkeypatch.setattr(logging.getLogger(name), "level", logging.DEBUG)
    quiet_wire_loggers()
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
