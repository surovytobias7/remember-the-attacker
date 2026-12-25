"""The three read tools that the investigator needs of the gateway, against the form of Meko's recorded
replies (spikes/meko/out) and on FakeMeko."""

import asyncio
import json
from pathlib import Path

import pytest

from rta.memory import FakeMeko, MekoError, MemoryGateway, TransportFailed
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.gateway import case_file_content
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


@pytest.mark.parametrize(
    ("tool", "reply"),
    [
        ("conversation_get", {}),
        ("conversation_get", {"messages": [{"input": "x"}]}),
        ("conversation_get", {"messages": [{"message_id": "m", "plan": "not a list"}]}),
        ("conversation_get", {"messages": [{"message_id": "m", "output": 3}]}),
        ("conversation_get", {"messages": [{"message_id": "m", "metadata": 3}]}),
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
        found = await reader.list_conversations()
        theirs = [c for c in found if c.agent_id == "rta-decider"]
        return store, [await reader.read_turns(c, page_size=2) for c in theirs]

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
        (found,) = [c for c in await reader.list_conversations() if c.agent_id == "rta-decider"]
        await reader.read_turns(type(found)(found.id, found.title, "rta-investigator"))

    with pytest.raises(MekoError):
        asyncio.run(go())


def test_a_case_file_comes_back_byte_for_byte():
    async def go():
        writer = gateway(FakeMeko())
        stored = await writer.put_case_file("case-0001.json", CASE)
        return await gateway(writer.transport, "rta-investigator").get_case_file(stored.sha256)

    assert asyncio.run(go()) == case_file_content(CASE)


def test_a_missing_case_file_is_an_error_with_its_code():
    with pytest.raises(MekoError) as failed:
        asyncio.run(gateway(FakeMeko()).get_case_file("0" * 64))
    assert failed.value.code == "ARTIFACT_NOT_FOUND"


def test_a_file_that_is_no_base64_is_refused(monkeypatch):
    store = FakeMeko()
    monkeypatch.setattr(store, "_artifact_get", lambda args: {"content_base64": "%%%"})
    with pytest.raises(TransportFailed):
        asyncio.run(gateway(store).get_case_file("0" * 64))
