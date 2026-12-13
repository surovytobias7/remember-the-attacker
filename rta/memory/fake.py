"""FakeMeko: a local stand-in for the Meko tools the gateway uses. No network, no quota.

It mirrors the behaviour the research spikes measured, not Meko's internals:

- results come back in Meko's shapes (``{"results": [...]}`` for memories, one bucket per source
  for ``context_search``);
- ``memory_add`` is *not* idempotent (Meko stored the same text twice under two ids), while
  ``conversation_add_message`` with the same ``seed`` returns the same message id and
  ``artifact_put`` with the same bytes returns the same artifact;
- calls without ``datapack_id`` are refused, and a missing conversation is an in-band error;
- ``quota`` limits the metered calls, after which the tool answers ``free_tier_limit_reached``.

With ``verbatim_extraction`` on (for the protocol's H6 only), every new conversation turn's
``input`` is also stored verbatim as a memory of the turn's datapack, attributed to the user, as
the worst case of Meko's server-side extraction: live Meko extracts memories from a turn's text,
splitting and rewriting it (spike test_13), and FakeMeko otherwise extracts nothing.

Ranking is a plain bag-of-words cosine, so FakeMeko measures the pipeline, not Meko's retrieval.
Results from FakeMeko must be calibrated against live Meko before they are reported (research
report, "Evaluation").
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import uuid
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from rta.memory.errors import MekoError, QuotaExhausted
from rta.memory.ledger import TOOL_BUCKETS, Reservation
from rta.memory.transport import require_datapack

_WORD = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")
_NAMESPACE = uuid.UUID("6f1c2a52-4a8e-4f4e-9a55-2f0a8c3e1b77")
SEARCH_FLOOR = 0.2  # memory_search drops weaker rows, like Meko's memory_search_min_score


def _vector(text: str) -> Counter[str]:
    return Counter(_WORD.findall(text.lower()))


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    dot = sum(count * b[word] for word, count in a.items())
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0


@dataclass
class _Memory:
    id: str
    text: str
    metadata: dict[str, Any]
    agent_id: str | None
    conversation_id: str
    vector: Counter[str] = field(repr=False, default_factory=Counter)
    attributed_to: str | None = None  # "user" on a memory extracted from a turn, as on live Meko
    seq: int = 0  # write order (add or update) across the whole FakeMeko; ties go to the newest


@dataclass
class FakeMeko:
    """In-memory Meko. ``quota`` maps a ledger bucket (``memory_search``, ``turns``, ...) to the
    number of calls allowed before Meko-style quota errors start."""

    quota: Mapping[str, int] = field(default_factory=dict)
    spends_quota: bool = False
    verbatim_extraction: bool = False  # store each new turn's input as a memory (H6 only)
    memories: dict[str, dict[str, _Memory]] = field(default_factory=dict)  # datapack -> id -> memory
    conversations: dict[str, dict[str, Any]] = field(default_factory=dict)
    messages: dict[str, dict[str, Any]] = field(default_factory=dict)
    artifacts: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    tokens: list[dict[str, Any]] = field(default_factory=list)
    datapacks: dict[str, str] = field(default_factory=dict)  # name -> id, made by datapack_create
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    _used: Counter[str] = field(default_factory=Counter)
    _counter: int = 0

    async def call(
        self, tool: str, args: Mapping[str, Any], *, reservation: Reservation | None = None
    ) -> Any:
        if reservation is not None:
            reservation.confirm()  # in memory, a call leaves the moment it is made
        args = dict(args)
        self.calls.append((tool, args))
        require_datapack(tool, args)
        bucket = TOOL_BUCKETS.get(tool)
        if bucket is not None and bucket in self.quota:
            if self._used[bucket] >= self.quota[bucket]:
                raise QuotaExhausted(tool, '{"error": "free_tier_limit_reached"}', "free_tier_limit_reached")
            self._used[bucket] += 1
        handler = getattr(self, f"_{tool}", None)
        if handler is None:
            raise MekoError(tool, "not supported by FakeMeko", "unsupported_tool")
        if tool != "conversation_create":
            conversation = args.get("conversation_id")
            if conversation not in self.conversations:
                raise MekoError(tool, '{"error": "conversation_id_required"}', "conversation_id_required")
        return handler(args)

    async def aclose(self) -> None:
        return None

    def _new_id(self, *parts: str) -> str:
        self._counter += 1
        return str(uuid.uuid5(_NAMESPACE, ":".join((*parts, str(self._counter)))))

    # ----- tools ---------------------------------------------------------------------------------

    def _conversation_create(self, args: dict[str, Any]) -> dict[str, Any]:
        session = args.get("session_id") or ""
        cid = (
            uuid.uuid5(_NAMESPACE, f"session:{args['datapack_id']}:{session}").hex
            if session
            else uuid.UUID(self._new_id("conversation")).hex
        )
        record = self.conversations.setdefault(
            cid,
            {
                "id": cid,
                "agent_id": args.get("agent_id"),
                "run_id": args.get("run_id"),
                "title": args.get("title"),
                "metadata": json.loads(args["metadata"]) if args.get("metadata") else {},
                "datapack_id": args["datapack_id"],
            },
        )
        return dict(record)

    def _conversation_add_message(self, args: dict[str, Any]) -> dict[str, Any]:
        seed = args.get("seed")
        mid = (
            hashlib.md5(f"{args['conversation_id']}:{seed}".encode(), usedforsecurity=False).hexdigest()
            if seed
            else uuid.UUID(self._new_id("message")).hex
        )
        if mid not in self.messages:  # a repeated turn (same seed) is stored, and extracted, once
            self.messages[mid] = {**args, "message_id": mid}
            if self.verbatim_extraction:
                self._extract(args)
        return {"status": "accepted", "message_id": mid, "conversation_id": args["conversation_id"]}

    def _extract(self, args: dict[str, Any]) -> None:
        """Simulated extraction: the turn's input, verbatim, as a memory of the turn's datapack. Like
        an extracted memory on live Meko, it keeps none of the turn's metadata."""
        datapack = args["datapack_id"]
        mid = self._new_id("memory", datapack)
        agent = args.get("agent_id") or self.conversations[args["conversation_id"]].get("agent_id")
        text = args["input"]
        self.memories.setdefault(datapack, {})[mid] = _Memory(
            mid, text, {}, agent, args["conversation_id"], _vector(text), "user", self._counter
        )

    def _memory_add(self, args: dict[str, Any]) -> dict[str, Any]:
        mid = self._new_id("memory", args["datapack_id"])
        metadata = json.loads(args["metadata"]) if args.get("metadata") else {}
        text, agent = args["text"], args.get("agent_id")
        memory = _Memory(
            mid, text, metadata, agent, args["conversation_id"], _vector(text), None, self._counter
        )
        self.memories.setdefault(args["datapack_id"], {})[mid] = memory
        return {
            "results": [{"id": mid, "memory": args["text"], "event": "ADD", "actor_id": None, "role": "user"}]
        }

    def _memory_update(self, args: dict[str, Any]) -> dict[str, Any]:
        memory = self.memories.get(args["datapack_id"], {}).get(args["memory_id"])
        if memory is None:
            raise MekoError("memory_update", '{"error": "memory_not_found"}', "memory_not_found")
        memory.text, memory.vector = args["text"], _vector(args["text"])
        self._counter += 1  # an update is the memory's newest write, for the tie order
        memory.seq = self._counter
        return {"message": "Memory updated successfully!"}

    def _memory_get_by_id(self, args: dict[str, Any]) -> dict[str, Any]:
        memory = self.memories.get(args["datapack_id"], {}).get(args["memory_id"])
        if memory is None:
            raise MekoError("memory_get_by_id", '{"error": "memory_not_found"}', "memory_not_found")
        return self._row(memory, None)

    def _ranked(self, args: dict[str, Any], floor: float) -> list[dict[str, Any]]:
        query = _vector(args["query"])
        ranked: list[tuple[float, _Memory]] = []
        for memory in self.memories.get(args["datapack_id"], {}).values():
            if args.get("run_id") and memory.conversation_id != args["run_id"]:
                continue
            score = _cosine(query, memory.vector)
            if score >= floor:
                ranked.append((round(score, 6), memory))  # ranked by the score a row shows
        # Ties (many signal memories share one text) go to the newest write. Not by id: ids come
        # from a counter that every write moves, in any datapack, so any other memory (an
        # extracted turn, an injected claim) would reorder tied hits and change which come back.
        # The write order of the tied memories themselves does not depend on other memories.
        # Newest first, because a memory older than the corroboration window can never verify.
        ranked.sort(key=lambda pair: (-pair[0], -pair[1].seq))
        return [self._row(memory, score) for score, memory in ranked[: int(args.get("limit") or 10)]]

    def _memory_search(self, args: dict[str, Any]) -> dict[str, Any]:
        return {"results": self._ranked(args, SEARCH_FLOOR)}

    def _context_search(self, args: dict[str, Any]) -> dict[str, Any]:
        source = args.get("force_source") or "auto"
        memory = (
            self._ranked(args, SEARCH_FLOOR if source == "memory" else 0.0)
            if source in ("auto", "memory")
            else []
        )
        return {"results": {"conversation": [], "memory": memory, "knowledge_base": []}}

    def _artifact_put(self, args: dict[str, Any]) -> dict[str, Any]:
        content = base64.b64decode(args["content_base64"])
        digest = hashlib.sha256(content).hexdigest()
        key = (args["datapack_id"], digest)
        if key not in self.artifacts:
            self.artifacts[key] = {
                "artifact_id": self._new_id("artifact", digest),
                "content_hash": digest,
                "filename": args["filename"],
                "content_type": args["content_type"],
                "size_bytes": len(content),
                "stored_in": "db",
            }
        return dict(self.artifacts[key])

    def _datapack_create(self, args: dict[str, Any]) -> dict[str, Any]:
        name = args.get("name")
        if not isinstance(name, str) or not name:
            raise MekoError("datapack_create", "a datapack needs a name")
        if name in self.datapacks:  # names are unique across the platform
            raise MekoError("datapack_create", "a datapack with this name exists")
        datapack = self.datapacks[name] = self._new_id("datapack", name)
        return {"datapack_id": datapack, "datapack_name": name, "memory_count": 0}

    def _datapack_describe(self, args: dict[str, Any]) -> dict[str, Any]:
        datapack = args["datapack_id"]
        return {"datapack_id": datapack, "memory_count": len(self.memories.get(datapack, {}))}

    def _memory_get_all(self, args: dict[str, Any]) -> dict[str, Any]:
        """One page of the datapack's memories, newest write first; ``page_size`` defaults to 20 and
        is capped at 100, as on Meko."""
        page = int(args.get("page") or 1)
        size = min(int(args.get("page_size") or 20), 100)
        rows = sorted(self.memories.get(args["datapack_id"], {}).values(), key=lambda memory: -memory.seq)
        chosen = rows[(page - 1) * size : page * size]
        return {
            "memories": [
                {"id": memory.id, "data": memory.text, "conversation_id": memory.conversation_id}
                for memory in chosen
            ],
            "total": len(rows),
            "page": page,
            "page_size": size,
            "total_pages": -(-len(rows) // size),
        }

    def _track_token_usage(self, args: dict[str, Any]) -> dict[str, Any]:
        self.tokens.append(args)
        return {"recorded": True}

    @staticmethod
    def _row(memory: _Memory, score: float | None) -> dict[str, Any]:
        row: dict[str, Any] = {
            "id": memory.id,
            "memory": memory.text,
            "metadata": memory.metadata,
            "agent_id": memory.agent_id,
            "run_id": memory.conversation_id,
        }
        if memory.attributed_to is not None:
            row["attributed_to"] = memory.attributed_to
        if score is not None:
            row["score"] = score
        return row
