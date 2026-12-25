"""Reads of what the detectors stored for people: conversations, their turns, and case files.

The investigator uses them (docs/investigator.md), and so do the review list and the record of the two banks
(docs/exchange.md). No arm and no run of the detector does, so they are functions beside the gateway. Each
call goes through it as any other: checked, throttled, retried and, if Meko meters the tool, metered. All
return ``None`` once the gateway is degraded.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

from rta.memory.errors import TransportFailed
from rta.memory.gateway import MemoryGateway, Pack, _Degraded

CONVERSATIONS_PER_CALL = 100
TURNS_PER_CALL = 20


@dataclass(frozen=True)
class ListedConversation:
    """One conversation of a datapack (``conversation_list``)."""

    id: str
    title: str
    agent_id: str  # whom it says it belongs to: any agent of the account can open one under any name


async def case_file_bytes(gateway: MemoryGateway, sha256: str) -> bytes | None:
    """The bytes of the file that the signals datapack holds under this sha256 (``artifact_get``), as Meko
    returned them: whether they have that hash is the caller's check. A file that is not there raises Meko's
    error (``ARTIFACT_NOT_FOUND``)."""
    try:
        data = await gateway._call(
            "artifact_get", "signals", {"content_hash": sha256}, with_conversation=True
        )
    except _Degraded:
        return None
    try:
        return base64.b64decode(data["content_base64"], validate=True)
    except ValueError:
        pass
    raise TransportFailed("artifact_get", "the file's content is not base64")


async def list_conversations(
    gateway: MemoryGateway, pack: Pack = "signals"
) -> tuple[ListedConversation, ...] | None:
    """Every conversation of the datapack, in Meko's order (``conversation_list``, every page)."""
    found: list[ListedConversation] = []
    while True:
        args = {"limit": CONVERSATIONS_PER_CALL, "offset": len(found)}
        try:
            data = await gateway._call("conversation_list", pack, args, with_conversation=True)
        except _Degraded:
            return None
        rows = data["conversations"]
        found += [ListedConversation(r["id"], r["title"] or "", r["agent_id"] or "") for r in rows]
        if not rows or not data["has_more"]:
            return tuple(found)


async def read_turns(
    gateway: MemoryGateway,
    conversation: ListedConversation,
    pack: Pack = "signals",
    *,
    page_size: int = TURNS_PER_CALL,
) -> tuple[dict[str, Any], ...] | None:
    """Every stored turn of a conversation, in its order (``conversation_get`` with its messages). Meko
    returns a conversation only to the agent it belongs to, so the call names that agent."""
    turns: list[dict[str, Any]] = []
    while True:
        args = {"conversation_id": conversation.id, "agent_id": conversation.agent_id,
                "include_messages": True, "limit": page_size, "offset": len(turns)}  # fmt: skip
        try:
            data = await gateway._call("conversation_get", pack, args, with_conversation=False)
        except _Degraded:
            return None
        turns += data["messages"]
        if len(data["messages"]) < page_size:
            return tuple(turns)
