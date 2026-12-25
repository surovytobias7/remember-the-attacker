"""The reads of ``rta.memory.reads``: the two conversation tools against Meko's recorded replies
(spikes/meko/out), and all three on FakeMeko. The spike recorded no ``artifact_get`` reply with its file."""

import asyncio
import json
from pathlib import Path

import pytest

from rta.memory import FakeMeko, MekoError, MemoryGateway, TransportFailed
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.gateway import case_file_content
from rta.memory.reads import ListedConversation, case_file_bytes, list_conversations, read_turns
from rta.memory.transport import REPLY_FORMS

OUT = Path(__file__).parents[1] / "spikes" / "meko" / "out"
CASE = {"version": 1, "case_id": "case-0001"}


def gateway(store, agent="rta-decider", run="r1"):
    return MemoryGateway(store, FAKE_DATAPACKS, agent_id=agent, run_id=run)


def test_a_recorded_conversation_keeps_its_turns_and_nothing_about_the_account():
    recorded = json.loads((OUT / "07_conversations_traces.json").read_text("utf-8"))["conversation_get"]
    read = REPLY_FORMS["conversation_get"](recorded)
    assert read.keys() == {"messages"}
    assert [m["message_id"] for m in read["messages"]] == [m["message_id"] for m in recorded["messages"]]
    first = read["messages"][0]
    assert first.keys() == {"message_id", "input", "output", "reasoning", "plan", "metadata"}
    assert (first["plan"], first["metadata"]) == (
        recorded["messages"][0]["plan"], recorded["messages"][0]["metadata"],
    )  # fmt: skip
    assert REPLY_FORMS["conversation_get"](read) == read  # a replayed reply is checked again


def test_a_recorded_list_keeps_whose_conversations_they_are_and_nothing_else():
    recorded = json.loads((OUT / "07_conversations_traces.json").read_text("utf-8"))["conversation_list"]
    read = REPLY_FORMS["conversation_list"](recorded)
    row = recorded["conversations"][0]
    assert read == {
        "conversations": [{"id": row["id"], "title": row["title"], "agent_id": "decision_agent"}],
        "has_more": False,
    }
    assert REPLY_FORMS["conversation_list"](read) == read


@pytest.mark.parametrize(
    ("tool", "reply"),
    [
        ("conversation_get", {}),
        ("conversation_get", {"messages": [{"input": "x"}]}),
        ("conversation_get", {"messages": ["x"]}),
        ("conversation_list", {"conversations": None}),
        ("conversation_list", {"conversations": [{"title": "no id"}]}),
        ("conversation_list", {"conversations": [{"id": "c", "title": 3}]}),
        ("conversation_list", {"conversations": [], "has_more": "yes"}),
        ("artifact_get", {"artifact_id": "a"}),
        ("artifact_get", {"content_base64": ""}),
    ],
)
def test_a_reply_in_another_form_is_refused(tool, reply):
    assert REPLY_FORMS[tool](reply) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"plan": "not a list"},
        {"output": 3},
        {"metadata": 3},
        {"input": "\ud800"},
        {"metadata": {"a": float("nan")}},
        {"input": "x" * 30_001},
        {"plan": json.loads("[" * 30 + "]" * 30)},
    ],
)
def test_a_turn_in_another_form_costs_only_itself(bad):
    good = {
        "message_id": "g",
        "input": "in",
        "output": "out",
        "reasoning": None,
        "plan": ["a"],
        "metadata": {},
    }
    read = REPLY_FORMS["conversation_get"]({"messages": [{"message_id": "m", **bad}, good]})
    empty = dict.fromkeys(("input", "output", "reasoning", "plan", "metadata"))
    assert read == {"messages": [{"message_id": "m", **empty, "unreadable": True}, good]}
    assert REPLY_FORMS["conversation_get"](read) == read  # a replayed reply is checked again


def test_every_turn_of_every_conversation_is_read_in_pages():
    async def go():
        store = FakeMeko()
        for run in ("r1", "r2"):
            writer = gateway(store, run=run)
            for n in range(5):
                await writer.log_turn(
                    f"in {n}", f"{run} {n}", seed=f"s{n}", metadata={"n": n}, plan=["a", "b"]
                )
        reader = gateway(store, "rta-investigator", "r3")
        found = await list_conversations(reader)
        theirs = [c for c in found if c.agent_id == "rta-decider"]
        return store, [await read_turns(reader, c, page_size=2) for c in theirs]

    store, turns = asyncio.run(go())
    assert sorted([m["output"] for m in t] for t in turns) == [
        [f"{run} {n}" for n in range(5)] for run in ("r1", "r2")
    ]
    assert (turns[0][3]["metadata"], turns[0][3]["plan"]) == ({"n": 3}, ["a", "b"])
    # Meko gives a conversation to its own agent only, so the call names that one.
    owners = {args["agent_id"] for tool, args in store.calls if tool == "conversation_get"}
    assert owners == {"rta-decider"}
    assert [args["offset"] for tool, args in store.calls if tool == "conversation_get"] == [0, 2, 4] * 2


def test_a_conversation_is_not_given_to_another_agent():
    async def go():
        store = FakeMeko()
        await gateway(store).log_turn("in", "out", seed="s")
        reader = gateway(store, "rta-investigator")
        (found,) = [c for c in await list_conversations(reader) if c.agent_id == "rta-decider"]
        await read_turns(reader, ListedConversation(found.id, found.title, "rta-investigator"))

    with pytest.raises(MekoError):
        asyncio.run(go())


def test_a_case_file_comes_back_byte_for_byte():
    async def go():
        writer = gateway(FakeMeko())
        stored = await writer.put_case_file("case-0001.json", CASE)
        return await case_file_bytes(gateway(writer.transport, "rta-investigator"), stored.sha256)

    assert asyncio.run(go()) == case_file_content(CASE)


def test_a_missing_case_file_is_an_error_with_its_code():
    with pytest.raises(MekoError) as failed:
        asyncio.run(case_file_bytes(gateway(FakeMeko()), "0" * 64))
    assert failed.value.code == "ARTIFACT_NOT_FOUND"


def test_a_file_that_is_no_base64_is_refused(monkeypatch):
    store = FakeMeko()
    monkeypatch.setattr(store, "_artifact_get", lambda args: {"content_base64": "%%%"})
    with pytest.raises(TransportFailed):
        asyncio.run(case_file_bytes(gateway(store), "0" * 64))
