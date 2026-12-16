"""A call Meko refuses because it lost the agent's conversation moves to a new conversation."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from rta.memory import Datapacks, FakeMeko, MekoError, MemoryGateway, TransportFailed
from rta.memory.errors import classify
from rta.memory.gateway import fail_if_in_doubt
from rta.memory.transport import Cassette, RecordingTransport, ReplayTransport, decode

PACKS = Datapacks(UUID("37849a1a-0000-4000-8000-000000000001"), UUID("6ee5ba35-0000-4000-8000-000000000002"))
TURN = "conversation_add_message"


def mismatch(tool: str) -> MekoError:
    """Meko's answer of 15 Dec 2026, classified as the live transport does."""
    detail = "Conversation 43417037 belongs to agent 'None', not 'rta-decider'."
    return classify(tool, {"error": "agent_id_mismatch", "detail": detail})


def missing(tool: str) -> MekoError:
    """Meko's other answer, of 16 Dec 2026, for a conversation it no longer finds."""
    detail = "Conversation 0123456789abcdef0123456789abcdef not found"
    return classify(tool, {"error": "not_found", "detail": detail})


class Forgetful:
    """FakeMeko, except that the scripted errors are raised first, per tool, and that a
    conversation in ``lost`` is refused as live Meko refused one."""

    spends_quota = False

    def __init__(self, errors: Mapping[str, list[Exception]] | None = None) -> None:
        self.errors = {tool: list(items) for tool, items in (errors or {}).items()}
        self.lost: set[str] = set()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fake = FakeMeko()

    async def call(self, tool: str, args: Mapping[str, Any], *, reservation: Any = None) -> Any:
        self.calls.append((tool, dict(args)))
        await asyncio.sleep(0)
        if self.errors.get(tool):
            raise self.errors[tool].pop(0)
        if args.get("conversation_id") in self.lost:
            raise mismatch(tool)
        return await self.fake.call(tool, args)

    def sent(self, tool: str) -> list[dict[str, Any]]:
        return [args for name, args in self.calls if name == tool]

    async def aclose(self) -> None:
        return None


def gateway(transport: Any, waits: list[float] | None = None) -> MemoryGateway:
    async def sleep(seconds: float) -> None:
        if waits is not None:
            waits.append(seconds)

    return MemoryGateway(
        transport, PACKS, agent_id="rta-decider", run_id="seed-100", sleep=sleep,
        clock=lambda: datetime(2026, 12, 15, tzinfo=UTC),
    )  # fmt: skip


def test_a_turn_moves_to_a_new_conversation_and_later_turns_stay_there() -> None:
    async def scenario() -> None:
        meko, waits = Forgetful(), []
        gw = gateway(meko, waits)
        await gw.log_turn("a", "b", seed="t1")
        first = meko.sent(TURN)[0]["conversation_id"]
        meko.lost.add(first)
        assert await gw.log_turn("a", "b", seed="t2")
        await gw.log_turn("a", "b", seed="t3")
        used = [args["conversation_id"] for args in meko.sent(TURN)]
        assert used[:2] == [first, first]
        assert used[2] == used[3] != first
        assert len(meko.fake.messages) == 3
        sessions = [args["session_id"] for args in meko.sent("conversation_create")]
        assert sessions[1] == f"{sessions[0]}:2"
        assert waits == []
        fail_if_in_doubt([gw])
        counts = gw.attempt_log.counts()
        assert (counts[TURN, "answered"], counts[TURN, "error"]) == (3, 1)

    asyncio.run(scenario())


def test_a_memory_write_moves_too_and_is_stored_once() -> None:
    async def scenario() -> None:
        meko = Forgetful({"memory_add": [mismatch("memory_add")]})
        gw = gateway(meko)
        assert await gw.write_signal("k", "a new device logged in")
        assert len(meko.sent("memory_add")) == 2
        assert await gw.count_memories("signals") == 1
        assert gw.unresolved_writes() == []

    asyncio.run(scenario())


def test_calls_refused_together_share_one_new_conversation() -> None:
    async def scenario() -> None:
        meko = Forgetful()
        gw = gateway(meko)
        await gw.log_turn("a", "b", seed="t0")
        meko.lost.add(meko.sent(TURN)[0]["conversation_id"])
        await asyncio.gather(*(gw.log_turn("a", "b", seed=f"t{i}") for i in range(1, 5)))
        assert len(meko.sent("conversation_create")) == 2
        assert len(meko.fake.messages) == 5

    asyncio.run(scenario())


def test_a_conversation_is_replaced_again_if_it_is_lost_too() -> None:
    async def scenario() -> None:
        meko = Forgetful()
        gw = gateway(meko)
        for i in range(3):
            await gw.log_turn("a", "b", seed=f"t{i}")
            meko.lost.add(meko.sent(TURN)[-1]["conversation_id"])
        assert len({args["session_id"] for args in meko.sent("conversation_create")}) == 3

    asyncio.run(scenario())


def test_one_call_moves_only_once() -> None:
    meko = Forgetful({TURN: [mismatch(TURN), mismatch(TURN)]})
    gw = gateway(meko)
    with pytest.raises(MekoError, match="agent_id_mismatch"):
        asyncio.run(gw.log_turn("a", "b", seed="t"))
    assert len(meko.sent(TURN)) == 2
    fail_if_in_doubt([gw])  # Meko refused every attempt: nothing was stored


def test_a_turn_with_an_attempt_in_doubt_is_not_moved() -> None:
    meko = Forgetful({TURN: [TransportFailed(TURN, "transport error (ReadTimeout)"), mismatch(TURN)]})
    gw = gateway(meko)
    with pytest.raises(MekoError, match="agent_id_mismatch"):
        asyncio.run(gw.log_turn("a", "b", seed="t"))
    assert len(meko.sent("conversation_create")) == 1
    assert [doubt.key for doubt in gw.in_doubt()] == ["t"]


def test_a_moved_call_keeps_the_limit_of_five_sends() -> None:
    lost = [TransportFailed(TURN, "transport error (ReadTimeout)") for _ in range(9)]
    limited = classify(TURN, "PAT_RATE_LIMITED")
    meko = Forgetful({TURN: [mismatch(TURN), limited, *lost]})
    gw = gateway(meko)
    with pytest.raises(TransportFailed):
        asyncio.run(gw.log_turn("a", "b", seed="t"))
    assert len(meko.sent(TURN)) == 5


def test_a_turn_an_earlier_call_left_in_doubt_is_not_moved() -> None:
    async def scenario() -> None:
        lost = [TransportFailed(TURN, "transport error (ReadTimeout)") for _ in range(4)]
        meko = Forgetful({TURN: [*lost, mismatch(TURN)]})
        gw = gateway(meko)
        with pytest.raises(TransportFailed):
            await gw.log_turn("a", "b", seed="t")
        with pytest.raises(MekoError, match="agent_id_mismatch"):
            await gw.log_turn("a", "b", seed="t")
        assert len(meko.sent("conversation_create")) == 1
        assert [doubt.key for doubt in gw.in_doubt()] == ["t"]
        assert await gw.log_turn("a", "b", seed="t")  # stored under its seed after all
        assert gw.in_doubt() == []

    asyncio.run(scenario())


def test_a_read_moves_too() -> None:
    meko = Forgetful({"memory_search": [mismatch("memory_search")]})
    recall = asyncio.run(gateway(meko).recall_behavior("a new device"))
    assert not recall.degraded
    assert len({args["conversation_id"] for args in meko.sent("memory_search")}) == 2


def test_a_moved_call_is_recorded_and_replayed_as_one_answer(tmp_path: Path) -> None:
    tape = Cassette(tmp_path / "decider.jsonl")
    recorder = gateway(RecordingTransport(Forgetful({TURN: [mismatch(TURN)]}), tape))
    recorded = asyncio.run(recorder.log_turn("a", "b", seed="t"))
    replay = gateway(ReplayTransport(Cassette(tape.path)))
    assert asyncio.run(replay.log_turn("a", "b", seed="t")) == recorded
    assert replay.in_doubt() == recorder.in_doubt() == []


def test_a_turn_moves_when_meko_does_not_find_the_conversation() -> None:
    meko = Forgetful({TURN: [missing(TURN)]})
    gw = gateway(meko)
    assert asyncio.run(gw.log_turn("a", "b", seed="t"))
    assert len({args["conversation_id"] for args in meko.sent(TURN)}) == 2
    assert len(meko.fake.messages) == 1
    fail_if_in_doubt([gw])


def test_a_turn_in_doubt_is_not_moved_when_the_conversation_is_not_found() -> None:
    meko = Forgetful({TURN: [TransportFailed(TURN, "transport error (ReadTimeout)"), missing(TURN)]})
    gw = gateway(meko)
    with pytest.raises(MekoError, match="conversation_not_found"):
        asyncio.run(gw.log_turn("a", "b", seed="t"))
    assert len(meko.sent("conversation_create")) == 1
    assert [doubt.key for doubt in gw.in_doubt()] == ["t"]


@pytest.mark.parametrize(
    "payload",
    [
        "not_found",
        {"error": "not_found"},
        {"error": "not_found", "detail": "Datapack 0123456789abcdef0123456789abcdef not found"},
        {"error": "not_found", "detail": "Conversation someone@example.com not found"},
        {"error": "not_found", "detail": f"Conversation {'-' * 32} not found"},
        {"error": "not_found", "detail": "Conversation 0123456789abcdef0123456789abcdef not found, stored"},
        {"error": "other", "detail": "Conversation 0123456789abcdef0123456789abcdef not found"},
    ],
)
def test_any_other_not_found_stays_unknown_and_leaves_the_turn_in_doubt(payload: object) -> None:
    error = classify(TURN, payload)
    assert error.code is None
    assert "details withheld" in str(error)
    meko = Forgetful({TURN: [error]})
    gw = gateway(meko)
    with pytest.raises(MekoError):
        asyncio.run(gw.log_turn("a", "b", seed="t"))
    assert len(meko.sent(TURN)) == 1
    assert [doubt.key for doubt in gw.in_doubt()] == ["t"]


def test_the_live_answer_is_read_as_a_lost_conversation() -> None:
    answer = '{"error": "not_found", "detail": "Conversation 0123456789abcdef0123456789abcdef not found"}'
    with pytest.raises(MekoError) as caught:
        decode(TURN, answer, {"result": answer})
    assert caught.value.code == "conversation_not_found"
    assert "0123456789abcdef" not in str(caught.value)
