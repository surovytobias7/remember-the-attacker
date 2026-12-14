"""The gateway's retry schedule, attempt log, writes in doubt, degradation reasons and the tools of
the time-to-searchable measurement and of fresh datapacks (no network)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from rta.memory import (
    ConnectFailed,
    Datapacks,
    FakeMeko,
    MekoError,
    MemoryGateway,
    QuotaExhausted,
    QuotaLedger,
    RateLimited,
    TransportFailed,
    WriteIndex,
)
from rta.memory.errors import StorageFailed, WritesInDoubt
from rta.memory.gateway import (
    RETRY_WAITS,
    AttemptLog,
    InDoubt,
    fail_if_in_doubt,
    in_doubt_of,
    retired_datapacks,
)
from rta.memory.throttle import TokenBucket
from rta.memory.transport import (
    AGENTLESS_TOOLS,
    REPEATABLE_TOOLS,
    SUPPORTED_TOOLS,
    Cassette,
    RecordingTransport,
    ReplayTransport,
    check_reply,
)

PACKS = Datapacks(UUID("37849a1a-0000-4000-8000-000000000001"), UUID("6ee5ba35-0000-4000-8000-000000000002"))
NOW = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def lost(tool: str) -> TransportFailed:
    return TransportFailed(tool, "transport error (ReadTimeout)")


def unsent(tool: str) -> ConnectFailed:
    return ConnectFailed(tool, "transport error (closed)")


def limited(tool: str) -> RateLimited:
    return RateLimited(tool, "Meko error PAT_RATE_LIMITED", "PAT_RATE_LIMITED")


class Scripted:
    """Answers each tool from a script (an exception is raised); other tools come from FakeMeko."""

    def __init__(self, answers: Mapping[str, list[Any]], *, spends_quota: bool = False) -> None:
        self.answers = {tool: list(items) for tool, items in answers.items()}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.spends_quota = spends_quota
        self.fake = FakeMeko()

    async def call(self, tool: str, args: Mapping[str, Any], *, reservation: Any = None) -> Any:
        self.calls.append((tool, dict(args)))
        if self.answers.get(tool):
            answer = self.answers[tool].pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return await self.fake.call(tool, args)

    def sent(self, tool: str) -> list[dict[str, Any]]:
        return [args for name, args in self.calls if name == tool]

    async def aclose(self) -> None:
        return None


class Sleeps:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


def gateway(transport: Any, sleep: Sleeps | None = None, **kwargs: Any) -> MemoryGateway:
    return MemoryGateway(
        transport,
        PACKS,
        agent_id="arm-c",
        run_id="seed-0",
        sleep=sleep or Sleeps(),
        clock=lambda: NOW,
        **kwargs,
    )


# ----- the retry schedule (F2) -------------------------------------------------------------------


def test_the_schedule_is_the_protocols_example() -> None:
    assert RETRY_WAITS == (10.0, 60.0, 300.0)


def test_a_read_is_retried_after_transport_errors_with_increasing_waits() -> None:
    transport = Scripted({"memory_search": [lost("memory_search")] * 3 + [{"results": [{"id": "m1"}]}]})
    sleeps = Sleeps()
    gw = gateway(transport, sleeps)
    recall = run(gw.recall_behavior("login from a new device"))
    assert [hit.id for hit in recall.hits] == ["m1"]
    assert sleeps.waits == [10.0, 60.0, 300.0]
    searches = transport.sent("memory_search")
    assert len(searches) == 4
    assert all(args == searches[0] for args in searches)  # the same input every time
    attempts = [a for a in gw.attempt_log.attempts if a.tool == "memory_search"]
    assert [(a.attempt, a.outcome, a.waited) for a in attempts] == [
        (1, "in_doubt", 0.0),
        (2, "in_doubt", 10.0),
        (3, "in_doubt", 60.0),
        (4, "answered", 300.0),
    ]
    assert len({a.call for a in attempts}) == 1


def test_a_read_whose_retries_run_out_raises() -> None:
    transport = Scripted({"context_search": [lost("context_search")] * 5})
    sleeps = Sleeps()
    gw = gateway(transport, sleeps)
    with pytest.raises(TransportFailed):
        run(gw.recall_pattern_candidates("x"))
    assert len(transport.sent("context_search")) == 4  # once, then three retries
    assert sleeps.waits == [10.0, 60.0, 300.0]


def test_a_write_in_doubt_is_never_sent_again() -> None:
    transport = Scripted({"memory_add": [lost("memory_add"), {"results": [{"id": "m1"}]}]})
    sleeps = Sleeps()
    gw = gateway(transport, sleeps)
    with pytest.raises(TransportFailed):
        run(gw.write_signal("evt-1", "login from a new device"))
    assert len(transport.sent("memory_add")) == 1
    assert sleeps.waits == []
    assert gw.in_doubt() == [InDoubt("write", str(PACKS.signals), "seed-0/evt-1")]
    assert retired_datapacks([gw]) == {str(PACKS.signals)}  # a memory write retires what it touched
    assert run(gw.write_signal("evt-1", "login from a new device")) is None  # still pending, not sent
    assert len(transport.sent("memory_add")) == 1


def test_a_write_never_sent_is_retried() -> None:
    transport = Scripted(
        {"memory_add": [unsent("memory_add"), unsent("memory_add"), {"results": [{"id": "m1"}]}]}
    )
    sleeps = Sleeps()
    gw = gateway(transport, sleeps)
    assert run(gw.write_pattern("P-1", "pattern")) == "m1"
    assert sleeps.waits == [10.0, 60.0]
    assert gw.in_doubt() == []
    outcomes = [a.outcome for a in gw.attempt_log.attempts if a.tool == "memory_add"]
    assert outcomes == ["not_sent", "not_sent", "answered"]


def test_a_write_never_sent_whose_retries_run_out_is_released() -> None:
    transport = Scripted({"memory_add": [unsent("memory_add")] * 4 + [{"results": [{"id": "m1"}]}]})
    gw = gateway(transport)
    with pytest.raises(ConnectFailed):
        run(gw.write_signal("k", "x"))
    assert gw.in_doubt() == []
    assert run(gw.write_signal("k", "x")) == "m1"  # released, so a later call may send it


def test_a_write_refused_for_the_rate_limit_is_retried_once_then_by_the_schedule_if_unsent() -> None:
    script = [limited("memory_add"), unsent("memory_add"), {"results": [{"id": "m1"}]}]
    transport = Scripted({"memory_add": script})
    sleeps = Sleeps()
    gw = gateway(transport, sleeps)
    assert run(gw.write_signal("k", "x")) == "m1"
    assert sleeps.waits == [60.0, 10.0]


def test_a_call_is_sent_at_most_five_times() -> None:
    script = [limited("memory_search")] + [lost("memory_search")] * 4
    transport = Scripted({"memory_search": script})
    sleeps = Sleeps()
    gw = gateway(transport, sleeps)
    with pytest.raises(TransportFailed):
        run(gw.recall_behavior("x"))
    assert len(transport.sent("memory_search")) == 5
    assert sleeps.waits == [60.0, 10.0, 60.0, 300.0]


def test_the_rate_limit_retry_is_one_per_call_not_one_per_retry() -> None:
    script = [limited("memory_search"), lost("memory_search"), limited("memory_search")]
    transport = Scripted({"memory_search": script})
    gw = gateway(transport)
    with pytest.raises(RateLimited):
        run(gw.recall_behavior("x"))
    assert len(transport.sent("memory_search")) == 3


def test_other_meko_errors_and_quota_refusals_are_not_retried() -> None:
    error = MekoError("memory_search", "Meko error (details withheld)")
    transport = Scripted(
        {
            "memory_search": [error],
            "context_search": [QuotaExhausted("context_search", "q", "free_tier_limit_reached")],
        }
    )
    gw = gateway(transport)
    with pytest.raises(MekoError):
        run(gw.recall_behavior("x"))
    assert run(gw.recall_pattern_candidates("x")).degraded
    assert len(transport.sent("memory_search")) == len(transport.sent("context_search")) == 1


def test_a_retry_after_degradation_is_not_sent() -> None:
    class Degrading(Scripted):
        def __init__(self) -> None:
            super().__init__({"memory_search": [lost("memory_search")]})
            self.gw: MemoryGateway | None = None

    transport = Degrading()
    sleeps = Sleeps()
    gw = gateway(transport, sleeps)

    async def degrade_while_waiting(seconds: float) -> None:
        sleeps.waits.append(seconds)
        gw.degraded = "ledger: test"

    gw._sleep = degrade_while_waiting
    assert run(gw.recall_behavior("x")).degraded
    assert len(transport.sent("memory_search")) == 1


def test_every_attempt_is_metered(tmp_path: Path) -> None:
    ledger = QuotaLedger(tmp_path / "ledger.jsonl", run_id="seed-0")
    transport = Scripted(
        {"memory_search": [lost("memory_search"), unsent("memory_search"), {"results": []}]},
        spends_quota=True,
    )
    gw = gateway(transport, ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))
    run(gw.recall_behavior("x"))
    assert ledger.used("memory_search") == 3  # each attempt reserved before it was handed over
    attempts = [a for a in gw.attempt_log.attempts if a.tool == "memory_search"]
    assert [a.metered for a in attempts] == [True, True, True]


# ----- logged turns (F5) and writes in doubt (F4) ------------------------------------------------


def test_a_turn_with_a_lost_acknowledgement_is_retried_under_its_seed() -> None:
    transport = Scripted({"conversation_add_message": [lost("conversation_add_message")]})
    gw = gateway(transport)
    message = run(gw.log_turn("case", "hold", seed="seed-0:case-1"))
    sent = transport.sent("conversation_add_message")
    assert len(sent) == 2
    assert sent[0] == sent[1]
    assert sent[0]["seed"] == "seed-0:case-1"
    assert message is not None
    assert len(transport.fake.messages) == 1
    assert gw.in_doubt() == []  # it was stored once, whatever the first attempt did


def test_a_turn_whose_retries_run_out_after_a_lost_acknowledgement_is_in_doubt() -> None:
    transport = Scripted({"conversation_add_message": [lost("conversation_add_message")] * 4})
    gw = gateway(transport)
    with pytest.raises(TransportFailed):
        run(gw.log_turn("case", "hold", seed="s-1"))
    pending = gw.in_doubt()
    assert pending == [InDoubt("turn", str(PACKS.signals), "s-1")]
    assert retired_datapacks([gw]) == {str(PACKS.signals), str(PACKS.patterns)}  # a turn retires both
    with pytest.raises(WritesInDoubt) as failed:
        fail_if_in_doubt([gw])
    assert failed.value.pending == tuple(pending)
    assert "s-1" not in str(failed.value)  # the message gives only the number
    assert [asdict(doubt) for doubt in failed.value.pending] == [
        {"kind": "turn", "datapack_id": str(PACKS.signals), "key": "s-1"}
    ]


def test_a_turn_refused_after_an_attempt_in_doubt_stays_in_doubt() -> None:
    script = [
        lost("conversation_add_message"),
        limited("conversation_add_message"),
        limited("conversation_add_message"),
    ]
    gw = gateway(Scripted({"conversation_add_message": script}))
    with pytest.raises(RateLimited):
        run(gw.log_turn("case", "hold", seed="s-1"))
    assert [doubt.kind for doubt in gw.in_doubt()] == ["turn"]


def test_a_turn_refused_every_time_was_never_stored() -> None:
    script = [limited("conversation_add_message"), unsent("conversation_add_message")]
    script += [unsent("conversation_add_message")] * 3
    gw = gateway(Scripted({"conversation_add_message": script}))
    with pytest.raises(ConnectFailed):
        run(gw.log_turn("case", "hold", seed="s-1"))
    assert gw.in_doubt() == []
    fail_if_in_doubt([gw])  # nothing in doubt: the error itself fails the run


def test_a_turn_in_doubt_then_stored_under_its_seed_is_resolved() -> None:
    transport = Scripted({"conversation_add_message": [lost("conversation_add_message")] * 4})
    gw = gateway(transport)
    with pytest.raises(TransportFailed):
        run(gw.log_turn("case", "hold", seed="s-1"))
    assert gw.in_doubt()
    run(gw.log_turn("case", "hold", seed="s-1"))
    assert gw.in_doubt() == []


def test_a_turn_in_doubt_when_the_gateway_degrades_is_kept(tmp_path: Path) -> None:
    ledger = QuotaLedger(tmp_path / "l.jsonl", run_caps={"turns": 1}, run_id="seed-0")
    transport = Scripted({"conversation_add_message": [lost("conversation_add_message")]}, spends_quota=True)
    gw = gateway(transport, ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))
    assert run(gw.log_turn("case", "hold", seed="s-1")) is None  # the retry is refused by the run cap
    assert gw.degraded is not None
    assert [doubt.kind for doubt in gw.in_doubt()] == ["turn"]


def test_in_doubt_lists_only_this_runs_keys_in_its_datapacks(tmp_path: Path) -> None:
    writes = WriteIndex(tmp_path / "w.jsonl")
    writes.claim(str(PACKS.signals), "seed-9/other-run")
    writes.claim("11111111-0000-4000-8000-000000000003", "seed-0/other-pack")
    writes.claim(str(PACKS.patterns), "seed-0/P-1")
    gw = gateway(Scripted({}), writes=writes)
    twin = gateway(Scripted({}), writes=writes)
    assert gw.in_doubt() == [InDoubt("write", str(PACKS.patterns), "seed-0/P-1")]
    assert in_doubt_of([gw, twin]) == gw.in_doubt()  # a shared index lists each key once


def test_a_turn_in_doubt_is_recorded_and_replayed(tmp_path: Path) -> None:
    script = [
        lost("conversation_add_message"),
        limited("conversation_add_message"),
        limited("conversation_add_message"),
    ]
    tape = Cassette(tmp_path / "arm-c.jsonl")
    recorder = gateway(RecordingTransport(Scripted({"conversation_add_message": script}), tape))
    with pytest.raises(RateLimited):
        run(recorder.log_turn("case", "hold", seed="s-1"))
    replay = gateway(ReplayTransport(Cassette(tape.path)))
    with pytest.raises(RateLimited):
        run(replay.log_turn("case", "hold", seed="s-1"))
    assert replay.in_doubt() == recorder.in_doubt() == [InDoubt("turn", str(PACKS.signals), "s-1")]


# ----- the attempt log (F3) ----------------------------------------------------------------------


def test_an_attempt_log_is_shared_by_a_runs_gateways_and_holds_no_arguments(tmp_path: Path) -> None:
    log = AttemptLog()
    fake = FakeMeko()
    first = MemoryGateway(fake, PACKS, agent_id="login", run_id="seed-0", attempt_log=log, clock=lambda: NOW)
    second = MemoryGateway(
        fake, PACKS, agent_id="decider", run_id="seed-0", attempt_log=log, clock=lambda: NOW
    )
    run(first.write_signal("evt-1", "secret text of a signal"))
    run(second.recall_behavior("secret query"))
    assert {a.agent_id for a in log.attempts} == {"login", "decider"}
    assert log.counts()[("memory_add", "answered")] == 1
    assert log.counts()[("memory_search", "answered")] == 1
    path = tmp_path / "runs" / "meko-attempts.jsonl"
    log.write_jsonl(path)
    text = path.read_text(encoding="utf-8")
    assert "secret" not in text
    records = [json.loads(line) for line in text.splitlines()]
    assert records[0] == {
        "agent_id": "login",
        "run_id": "seed-0",
        "call": 1,
        "attempt": 1,
        "tool": "conversation_create",
        "pack": "signals",
        "at": "2026-12-14T09:30:00.000+00:00",
        "sent_at": "2026-12-14T09:30:00.000+00:00",
        "waited": 0.0,
        "metered": False,
        "outcome": "answered",
        "code": None,
    }


def test_an_attempt_log_that_cannot_be_written_has_a_fixed_message(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(StorageFailed) as failed:
        AttemptLog().write_jsonl(blocker / "log.jsonl")
    assert str(failed.value) == "the Meko attempt log could not be written"
    assert failed.value.__context__ is None
    assert failed.value.__cause__ is None


def test_refusals_are_logged_with_their_outcome_and_code(tmp_path: Path) -> None:
    ledger = QuotaLedger(tmp_path / "l.jsonl", run_caps={"memory_search": 0}, run_id="seed-0")
    transport = Scripted(
        {"context_search": [limited("context_search"), {"results": {"memory": []}}]}, spends_quota=True
    )
    gw = gateway(transport, ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))
    run(gw.recall_pattern_candidates("x"))
    assert run(gw.recall_behavior("x")).degraded
    outcomes = [
        (a.tool, a.outcome, a.code) for a in gw.attempt_log.attempts if a.tool != "conversation_create"
    ]
    assert outcomes == [
        ("context_search", "rate_limited", "PAT_RATE_LIMITED"),
        ("context_search", "answered", None),
    ]  # the refused search never reached the attempt loop: the ledger refused it first


# ----- every degradation reason (B12) ------------------------------------------------------------


def test_every_degradation_is_kept_with_its_bucket_and_time(tmp_path: Path) -> None:
    ledger = QuotaLedger(tmp_path / "l.jsonl", run_caps={"memory_search": 0}, run_id="seed-0")
    gate = asyncio.Event()

    class Slow(Scripted):
        async def call(self, tool: str, args: Mapping[str, Any], *, reservation: Any = None) -> Any:
            if tool == "memory_add":
                await gate.wait()
                raise QuotaExhausted(tool, "q", "free_tier_limit_reached")
            return await super().call(tool, args)

    gw = gateway(Slow({}, spends_quota=True), ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100))

    async def scenario() -> None:
        write = asyncio.create_task(gw.write_signal("k", "x"))
        while not [a for a in gw.attempt_log.attempts if a.tool == "conversation_create"]:
            await asyncio.sleep(0)
        await asyncio.sleep(0.01)  # the write is in flight
        assert (await gw.recall_behavior("x")).degraded  # the run cap degrades the gateway
        gate.set()
        assert await write is None

    run(scenario())
    assert gw.degraded is not None
    assert gw.degraded.startswith("ledger: run budget for memory_search")
    assert [(d.tool, d.bucket, d.at) for d in gw.degradations] == [
        ("memory_search", "memory_search", NOW),
        ("memory_add", "memory_add", NOW),
    ]
    assert gw.degradations[1].reason == "meko: free_tier_limit_reached"


# ----- tools of the measurement and of fresh datapacks (L4, W5) ----------------------------------


def test_the_new_tools_are_registered() -> None:
    assert {"datapack_create", "datapack_describe", "memory_get_all"} <= SUPPORTED_TOOLS
    assert {"datapack_describe", "memory_get_all"} <= REPEATABLE_TOOLS
    assert "datapack_create" not in REPEATABLE_TOOLS  # a write: Meko may have created it
    assert "memory_add" not in REPEATABLE_TOOLS
    # Neither a read nor the turn: the protocol retries nothing else whose outcome is unknown.
    assert not {"conversation_create", "artifact_put", "track_token_usage"} & REPEATABLE_TOOLS
    assert {"datapack_create", "datapack_describe"} <= AGENTLESS_TOOLS


def test_count_and_list_memories_on_fake_meko() -> None:
    fake = FakeMeko()
    gw = gateway(fake)

    async def scenario() -> tuple[int | None, Any, int | None]:
        empty = await gw.count_memories()
        for number in range(5):
            await gw.write_signal(f"evt-{number}", f"signal {number}")
        return empty, await gw.list_memories(page_size=2), await gw.count_memories()

    empty, listing, count = run(scenario())
    assert empty == 0
    assert count == 5
    assert listing.total == 5
    assert listing.pages == 3
    assert [memory.text for memory in listing.memories] == [f"signal {n}" for n in range(4, -1, -1)]
    pages = [args["page"] for tool, args in fake.calls if tool == "memory_get_all"]
    assert pages == [1, 2, 3]
    describes = [args for tool, args in fake.calls if tool == "datapack_describe"]
    assert all("agent_id" not in args for args in describes)  # its schema has none


def test_an_empty_listing_takes_one_call() -> None:
    fake = FakeMeko()
    listing = run(gateway(fake).list_memories("patterns"))
    assert listing.memories == ()
    assert listing.pages == 1
    with pytest.raises(ValueError, match="page_size"):
        run(gateway(fake).list_memories(page_size=101))


def test_fresh_datapacks_are_created_with_unique_names() -> None:
    fake = FakeMeko()
    gw = gateway(fake)
    packs = run(gw.create_datapacks("rta-seed-2-c-r1"))
    assert packs is not None
    assert packs.signals != packs.patterns
    assert set(fake.datapacks) == {"rta-seed-2-c-r1-signals", "rta-seed-2-c-r1-patterns"}
    created = [args for tool, args in fake.calls if tool == "datapack_create"]
    assert all(args["datapack_id"] == str(PACKS.signals) for args in created)  # routed, not targeted
    assert all("agent_id" not in args for args in created)
    with pytest.raises(MekoError):
        run(gw.create_datapack("rta-seed-2-c-r1-signals"))  # names are unique
    fresh = MemoryGateway(fake, packs, agent_id="arm-c", run_id="seed-2")
    assert run(fresh.count_memories()) == 0


def test_a_datapack_creation_in_doubt_is_not_sent_again() -> None:
    transport = Scripted({"datapack_create": [lost("datapack_create")]})
    gw = gateway(transport)
    with pytest.raises(TransportFailed):
        run(gw.create_datapack("rta-x"))
    assert len(transport.sent("datapack_create")) == 1


def test_poll_reads_are_retried() -> None:
    transport = Scripted(
        {
            "datapack_describe": [lost("datapack_describe"), {"memory_count": 3}],
            "memory_get_all": [unsent("memory_get_all"), {"memories": [], "total": 0, "total_pages": 0}],
        }
    )
    gw = gateway(transport)
    assert run(gw.count_memories()) == 3
    assert run(gw.list_memories()).pages == 1


@pytest.mark.parametrize(
    ("tool", "answer", "kept"),
    [
        ("datapack_describe", {"memory_count": 2, "user_id": "u", "datapack_name": "n"}, {"memory_count": 2}),
        (
            "memory_get_all",
            {
                "memories": [{"id": "m1", "data": "t", "user_email": "owner@corp.example", "user_name": "o"}],
                "total": 1,
                "total_pages": 1,
                "page": 1,
            },
            {"memories": [{"id": "m1", "data": "t"}], "total": 1, "total_pages": 1},
        ),
        (
            "datapack_create",
            {"datapack_id": str(PACKS.signals), "user_id": "u"},
            {"datapack_id": str(PACKS.signals)},
        ),
        (
            "datapack_create",
            {"data": {"datapack_id": str(PACKS.signals)}},
            {"datapack_id": str(PACKS.signals)},
        ),
    ],
)
def test_new_answers_are_cut_to_the_fields_read(
    tool: str, answer: dict[str, Any], kept: dict[str, Any]
) -> None:
    assert check_reply(tool, answer) == kept
    assert check_reply(tool, kept) == kept  # a checked answer passes again unchanged


@pytest.mark.parametrize(
    ("tool", "answer"),
    [
        ("datapack_describe", {}),
        ("datapack_describe", {"memory_count": -1}),
        ("datapack_describe", {"memory_count": "3"}),
        ("datapack_describe", {"memory_count": True}),
        ("memory_get_all", {"memories": [], "total": 0}),
        ("memory_get_all", {"memories": None, "total": 0, "total_pages": 0}),
        ("memory_get_all", {"memories": [{"data": "t"}], "total": 1, "total_pages": 1}),
        ("memory_get_all", {"memories": [{"id": "m", "data": 3}], "total": 1, "total_pages": 1}),
        ("memory_get_all", {"memories": [{"id": "m", "data": "\ud800"}], "total": 1, "total_pages": 1}),
        ("datapack_create", {"datapack_id": "not-a-uuid"}),
        ("datapack_create", {"status": "ok"}),
    ],
)
def test_new_answers_outside_their_form_are_refused(tool: str, answer: dict[str, Any]) -> None:
    with pytest.raises(TransportFailed) as refused:
        check_reply(tool, answer)
    assert str(refused.value) == f"{tool} failed: unexpected reply (details withheld)"


def test_a_listing_records_and_replays_without_account_fields(tmp_path: Path) -> None:
    page = {
        "memories": [{"id": "m1", "data": "t", "user_email": "owner@corp.example"}],
        "total": 1,
        "total_pages": 1,
    }
    tape = Cassette(tmp_path / "arm-c.jsonl")
    recorded = run(gateway(RecordingTransport(Scripted({"memory_get_all": [page]}), tape)).list_memories())
    assert "owner@corp.example" not in tape.path.read_text(encoding="utf-8")
    replayed = run(gateway(ReplayTransport(Cassette(tape.path))).list_memories())
    assert replayed == recorded


def test_an_artifact_in_doubt_is_not_sent_again() -> None:
    transport = Scripted({"artifact_put": [lost("artifact_put")]})
    gw = gateway(transport)
    with pytest.raises(TransportFailed):
        run(gw.put_case_file("case.json", {"id": 1}))
    assert len(transport.sent("artifact_put")) == 1


def test_a_turn_in_doubt_when_the_gateway_degrades_is_replayed(tmp_path: Path) -> None:
    ledger = QuotaLedger(tmp_path / "l.jsonl", run_caps={"turns": 1}, run_id="seed-0")
    transport = Scripted({"conversation_add_message": [lost("conversation_add_message")]}, spends_quota=True)
    tape = Cassette(tmp_path / "arm-c.jsonl")
    recorder = gateway(
        RecordingTransport(transport, tape), ledger=ledger, throttle=TokenBucket(per_minute=6000, burst=100)
    )
    assert run(recorder.log_turn("case", "hold", seed="s-1")) is None
    replay = gateway(ReplayTransport(Cassette(tape.path)))
    assert run(replay.log_turn("case", "hold", seed="s-1")) is None
    assert replay.in_doubt() == recorder.in_doubt() == [InDoubt("turn", str(PACKS.signals), "s-1")]
    assert [(d.reason, d.bucket) for d in replay.degradations] == [
        (d.reason, d.bucket) for d in recorder.degradations
    ]


def test_every_degradation_is_replayed(tmp_path: Path) -> None:
    ledger = QuotaLedger(tmp_path / "l.jsonl", run_caps={"memory_search": 0}, run_id="seed-0")
    gate = asyncio.Event()

    class Slow(Scripted):
        async def call(self, tool: str, args: Mapping[str, Any], *, reservation: Any = None) -> Any:
            if tool == "memory_add":
                await gate.wait()
                raise QuotaExhausted(tool, "q", "free_tier_limit_reached")
            return await super().call(tool, args)

    tape = Cassette(tmp_path / "arm-c.jsonl")
    recorder = gateway(
        RecordingTransport(Slow({}, spends_quota=True), tape),
        ledger=ledger,
        throttle=TokenBucket(per_minute=6000, burst=100),
    )

    async def scenario() -> None:
        write = asyncio.create_task(recorder.write_signal("k", "x"))
        await asyncio.sleep(0.01)
        assert (await recorder.recall_behavior("x")).degraded
        gate.set()
        assert await write is None
        assert (await recorder.recall_behavior("y")).degraded  # skipped: no new refusal

    run(scenario())

    async def replayed() -> MemoryGateway:
        replay = gateway(ReplayTransport(Cassette(tape.path)))
        write = asyncio.create_task(replay.write_signal("k", "x"))
        await asyncio.sleep(0.01)
        await replay.recall_behavior("x")
        await write
        await replay.recall_behavior("y")
        return replay

    replay = run(replayed())
    expected = [("memory_search", "memory_search"), ("memory_add", "memory_add")]
    assert sorted((d.tool, d.bucket) for d in recorder.degradations) == sorted(expected)
    assert sorted((d.tool, d.bucket) for d in replay.degradations) == sorted(expected)
    assert replay.degraded is not None


def test_an_attempt_whose_session_cannot_be_opened_has_no_send_time() -> None:
    class Opening(Scripted):
        def __init__(self) -> None:
            super().__init__({"memory_search": [{"results": []}]})
            self.opens = [True, False, True]  # the conversation, then the search twice

        async def connect(self) -> Opening:
            if not self.opens.pop(0):
                raise ConnectFailed("connect", "transport error (refused)")
            return self

    clock = iter([NOW.replace(second=s) for s in range(60)])
    gw = MemoryGateway(
        Opening(), PACKS, agent_id="arm-c", run_id="seed-0", sleep=Sleeps(), clock=lambda: next(clock)
    )
    run(gw.recall_behavior("x"))
    searches = [a for a in gw.attempt_log.attempts if a.tool == "memory_search"]
    assert [a.outcome for a in searches] == ["not_sent", "answered"]
    assert searches[0].sent_at is None
    assert searches[1].sent_at is not None
    assert searches[1].sent_at > searches[1].at  # taken when handed over, not when it started


def test_replayed_degradations_match_the_recording_when_an_earlier_call_is_skipped(tmp_path: Path) -> None:
    gate = asyncio.Event()

    class Racing(Scripted):
        async def call(self, tool: str, args: Mapping[str, Any], *, reservation: Any = None) -> Any:
            if tool == "memory_search":
                await gate.wait()
                raise lost(tool)  # its retry finds the gateway degraded and is skipped
            if tool == "context_search":
                raise QuotaExhausted(tool, "q", "free_tier_limit_reached")
            return await super().call(tool, args)

    tape = Cassette(tmp_path / "arm-c.jsonl")
    recorded_at = datetime(2026, 12, 14, 9, 30, tzinfo=UTC)
    recorder = MemoryGateway(
        RecordingTransport(Racing({}), tape),
        PACKS,
        agent_id="arm-c",
        run_id="seed-0",
        sleep=Sleeps(),
        clock=lambda: recorded_at,
    )

    async def record() -> None:
        search = asyncio.create_task(recorder.recall_behavior("x"))  # started first
        await asyncio.sleep(0.01)
        assert (await recorder.recall_pattern_candidates("y")).degraded
        gate.set()
        assert (await search).degraded

    run(record())
    assert [(d.tool, d.bucket) for d in recorder.degradations] == [("context_search", "context_search")]

    replay = MemoryGateway(
        ReplayTransport(Cassette(tape.path)),
        PACKS,
        agent_id="arm-c",
        run_id="seed-0",
        clock=lambda: datetime(2027, 3, 1, tzinfo=UTC),
    )

    async def replayed() -> None:
        assert (await replay.recall_behavior("x")).degraded  # skipped: adds no degradation
        assert (await replay.recall_pattern_candidates("y")).degraded

    run(replayed())
    assert replay.degradations == recorder.degradations  # same tool, bucket, reason and time
    assert replay.degraded == recorder.degraded


def test_a_refusal_while_creating_the_conversation_is_replayed(tmp_path: Path) -> None:
    quota = QuotaExhausted("conversation_create", "q", "free_tier_limit_reached")
    tape = Cassette(tmp_path / "arm-c.jsonl")
    recorder = gateway(RecordingTransport(Scripted({"conversation_create": [quota]}), tape))
    assert run(recorder.recall_behavior("x")).degraded
    replay = gateway(ReplayTransport(Cassette(tape.path)))
    assert run(replay.recall_behavior("x")).degraded
    assert replay.degradations == recorder.degradations
    assert [(d.tool, d.reason) for d in replay.degradations] == [
        ("conversation_create", "meko: free_tier_limit_reached")
    ]
