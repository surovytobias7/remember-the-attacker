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

The knowledge base takes an upload in Meko's two steps (``knowledgebase_upload_document`` answers a
presigned form; the file then goes to :meth:`FakeMeko.upload_file` instead of storage), indexes a
markdown file at once by its ``#`` and ``##`` sections, and returns each section as Meko does, as
``chunk_text`` that starts with the breadcrumb ``Section: <title> > <heading>``, from
``knowledgebase_search`` and in ``context_search``'s ``knowledge_base`` bucket. A datapack without
documents answers that bucket empty, as before.

Every ``context_search`` is also logged for the self-learning tools ``selflearning_query_log`` and
``selflearning_verify`` (``rta.memory.fake_selflearning``); the log changes no answer and no id.

With ``every_word`` (opt-in, off in every arm and every reported number; ``rta.memory.fake_ranking``) a
memory that holds every word of the question gets the lower score that live Meko gave it on 24 December 2026.

Ranking is a plain bag-of-words cosine, so FakeMeko measures the pipeline, not Meko's retrieval. It was
never fitted to live Meko, and the study's reported runs use it as it is. How their searches
differ on the detector's own questions is known from the two counted live tuning runs only
(docs/live-evidence.md). With the model's answers held, live Meko's evidence gave the same action on every
event there. But live Meko almost never returned a signal that holds every word of the question, and
FakeMeko always returned one. The comparison on reported worlds (3-5) is planned for January 2027
(docs/live-january.md).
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
from rta.memory.fake_ranking import Ranking
from rta.memory.fake_selflearning import SearchLog
from rta.memory.ledger import TOOL_BUCKETS, Reservation
from rta.memory.pack_names import MAX_NAME_LENGTH
from rta.memory.transport import RAW_SCORE, require_datapack

_WORD = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")
_NAMESPACE = uuid.UUID("6f1c2a52-4a8e-4f4e-9a55-2f0a8c3e1b77")
SEARCH_FLOOR = 0.2  # memory_search drops weaker rows, like Meko's memory_search_min_score
FAKE_UPLOAD_URL = "https://fake-meko.invalid/upload"  # never fetched: FakeMeko takes the file itself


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
class _Document:
    key: str
    filename: str
    size: int
    content_hash: str
    order: int  # upload order in the datapack, for ties
    chunks: list[tuple[str, str, Counter[str]]] = field(default_factory=list)  # (id, text, vector)
    state: str = "pending"


def _chunks(text: str) -> list[tuple[str, str]]:
    """``(heading path, body)`` per section of a markdown file: the ``#`` title alone holds the text
    before the first ``##`` heading (left out when empty), each ``##`` section is
    ``<title> > <heading>``."""
    title, heading, body = "", None, []
    found: list[tuple[str, str]] = []

    def close() -> None:
        content = "\n".join(body).strip()
        if heading is not None:
            found.append((f"{title} > {heading}" if title else heading, content))
        elif content and title:
            found.append((title, content))

    for line in text.replace("\r\n", "\n").split("\n"):
        if line.startswith("## "):
            close()
            heading, body = line[3:].strip(), []
        elif line.startswith("# ") and not title:
            title, body = line[2:].strip(), []
        else:
            body.append(line)
    close()
    return found


@dataclass
class FakeMeko:
    """In-memory Meko. ``quota`` maps a ledger bucket (``memory_search``, ``turns``, ...) to the
    number of calls allowed before Meko-style quota errors start."""

    quota: Mapping[str, int] = field(default_factory=dict)
    spends_quota: bool = False
    verbatim_extraction: bool = False  # store each new turn's input as a memory (H6 only)
    every_word: Ranking | None = None  # the opt-in score of rta.memory.fake_ranking; None in every arm
    memories: dict[str, dict[str, _Memory]] = field(default_factory=dict)  # datapack -> id -> memory
    conversations: dict[str, dict[str, Any]] = field(default_factory=dict)
    messages: dict[str, dict[str, Any]] = field(default_factory=dict)
    artifacts: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    files: dict[tuple[str, str], bytes] = field(default_factory=dict)  # an artifact's bytes, by the same key
    documents: dict[str, dict[str, _Document]] = field(default_factory=dict)  # datapack -> key -> doc
    tokens: list[dict[str, Any]] = field(default_factory=list)
    datapacks: dict[str, str] = field(default_factory=dict)  # name -> id, made by datapack_create
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    searches: SearchLog = field(default_factory=SearchLog)  # each context_search, for self-learning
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

    async def upload_file(
        self, url: str, fields: Mapping[str, str], filename: str, data: bytes, content_type: str
    ) -> None:
        """The second step of an upload: the file, sent to the form ``knowledgebase_upload_document``
        answered. Indexed at once if its size and hash are the ones announced; else it fails."""
        datapack, key = fields.get("datapack_id", ""), fields.get("key", "")
        document = self.documents.get(datapack, {}).get(key)
        if url != FAKE_UPLOAD_URL or document is None:
            raise MekoError("knowledgebase_upload_document", "unknown upload form", None)
        if len(data) != document.size or hashlib.sha256(data).hexdigest() != document.content_hash:
            document.state = "failed"
            return
        text = data.decode("utf-8", errors="replace")
        document.chunks = [
            (str(uuid.uuid5(_NAMESPACE, f"chunk:{datapack}:{key}:{i}")), body, _vector(body))
            for i, body in enumerate(f"Section: {path}\n\n{content}" for path, content in _chunks(text))
        ]
        document.state = "completed"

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

    def _conversation_list(self, args: dict[str, Any]) -> dict[str, Any]:
        """One page of the datapack's conversations, the newest first (live Meko: the last used first)."""
        rows = [c for c in self.conversations.values() if c["datapack_id"] == args["datapack_id"]][::-1]
        start, size = int(args.get("offset") or 0), int(args.get("limit") or 20)
        page = [{"id": c["id"], "agent_id": c["agent_id"], "title": c["title"]} for c in rows]
        return {"conversations": page[start : start + size], "has_more": start + size < len(rows)}

    def _conversation_get(self, args: dict[str, Any]) -> dict[str, Any]:
        """A conversation of the datapack, for the agent it belongs to, with its turns in the order they were
        stored: what the recorded reply holds, but no time and no account."""
        record = self.conversations[args["conversation_id"]]
        owner = args.get("agent_id")
        if record["datapack_id"] != args["datapack_id"] or owner not in (None, record["agent_id"]):
            raise MekoError("conversation_get", '{"error": "not_found"}', "not_found")
        turns = [m for m in self.messages.values() if m["conversation_id"] == record["id"]]
        answer = {key: record[key] for key in ("id", "agent_id", "run_id", "title")}
        if not args.get("include_messages"):
            return {**answer, "message_count": len(turns)}
        start, size = int(args.get("offset") or 0), int(args.get("limit") or 100)
        fields = ("message_id", "conversation_id", "input", "output", "reasoning", "plan")
        return {
            **answer,
            "message_count": len(turns),
            "messages": [
                {**{key: m.get(key) for key in fields}, "metadata": json.loads(m.get("metadata") or "{}")}
                for m in turns[start : start + size]
            ],
        }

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

    def _ranked(self, args: Mapping[str, Any], floor: float) -> list[dict[str, Any]]:
        query = _vector(args["query"])
        ranked: list[tuple[float, _Memory]] = []
        for memory in self.memories.get(args["datapack_id"], {}).values():
            if args.get("run_id") and memory.conversation_id != args["run_id"]:
                continue
            score = _cosine(query, memory.vector)
            if score >= floor:
                if self.every_word is not None:
                    score = self.every_word(query, memory.vector, score)
                ranked.append((round(score, 6), memory))  # ranked by the score a row shows
        # Ties (many signal memories share one text) go to the newest write. Not by id: ids come
        # from a counter that every write moves, in any datapack, so any other memory (an
        # extracted turn, an injected claim) would reorder tied hits and change which come back.
        # The write order of the tied memories themselves does not depend on other memories.
        # Newest first, because a memory older than the corroboration window can never verify.
        ranked.sort(key=lambda pair: (-pair[0], -pair[1].seq))
        rows = [self._row(memory, score) for score, memory in ranked[: int(args.get("limit") or 10)]]
        if self.every_word is not None:  # as live Meko's replies: the similarity beside the score
            for row, (_, memory) in zip(rows, ranked, strict=False):
                row[RAW_SCORE] = round(_cosine(query, memory.vector), 6)
        return rows

    def _memory_search(self, args: dict[str, Any]) -> dict[str, Any]:
        return {"results": self._ranked(args, SEARCH_FLOOR)}

    def _context_search(self, args: dict[str, Any]) -> dict[str, Any]:
        results = self._buckets(args)
        self.searches.record(args, results)
        return {"results": results}

    def _selflearning_query_log(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.searches.query_log(args)

    def _selflearning_verify(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.searches.verify(args, self._buckets)  # a replay is not logged

    def _buckets(self, args: Mapping[str, Any]) -> dict[str, Any]:
        source = args.get("force_source") or "auto"
        memory = (
            self._ranked(args, SEARCH_FLOOR if source == "memory" else 0.0)
            if source in ("auto", "memory")
            else []
        )
        knowledge = self._passages(args) if source in ("auto", "knowledge_base") else []
        return {"conversation": [], "memory": memory, "knowledge_base": knowledge}

    def _passages(self, args: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Indexed passages of the datapack by cosine with the query, best first; ties keep upload
        and section order. Passages that share no word with the query are left out."""
        query = _vector(args["query"])
        ranked: list[tuple[float, int, int, str, str]] = []
        for document in self.documents.get(args["datapack_id"], {}).values():
            if document.state != "completed":
                continue
            for index, (cid, text, vector) in enumerate(document.chunks):
                score = round(_cosine(query, vector), 6)
                if score > 0:
                    ranked.append((score, document.order, index, cid, text))
        ranked.sort(key=lambda row: (-row[0], row[1], row[2]))
        return [
            {"id": cid, "chunk_text": text, "score": score}
            for score, _, _, cid, text in ranked[: int(args.get("limit") or 10)]
        ]

    def _knowledgebase_search(self, args: dict[str, Any]) -> dict[str, Any]:
        rows = self._passages(args)
        return {"results": rows, "count": len(rows)}

    def _knowledgebase_upload_document(self, args: dict[str, Any]) -> dict[str, Any]:
        datapack, filename, digest = args["datapack_id"], args["filename"], args["content_hash"]
        key = f"{datapack}/{digest}/{filename}"
        documents = self.documents.setdefault(datapack, {})
        if key in documents and documents[key].state == "completed":
            # As Meko answers it (its tool description): an empty url and no fields.
            return {"datapack_id": datapack, "key": key, "already_uploaded": True, "url": ""}
        order = documents[key].order if key in documents else len(documents)  # a retry keeps its place
        documents[key] = _Document(key, filename, int(args["size"]), digest, order)
        return {
            "datapack_id": datapack,
            "key": key,
            "already_uploaded": False,
            "url": FAKE_UPLOAD_URL,
            "fields": {"key": key, "datapack_id": datapack},
        }

    def _knowledgebase_document_status(self, args: dict[str, Any]) -> dict[str, Any]:
        document = self.documents.get(args["datapack_id"], {}).get(args["document_key"])
        if document is None:
            raise MekoError("knowledgebase_document_status", '{"error": "document_not_found"}', None)
        return {"document_key": document.key, "filename": document.filename, "state": document.state}

    def _artifact_put(self, args: dict[str, Any]) -> dict[str, Any]:
        content = base64.b64decode(args["content_base64"])
        digest = hashlib.sha256(content).hexdigest()
        key = (args["datapack_id"], digest)
        if key not in self.artifacts:
            self.artifacts[key] = {
                # Content-addressed, as on Meko, and off the id counter: storing a case file
                # leaves every later memory's id (and tie order) as it would be without it.
                "artifact_id": str(uuid.uuid5(_NAMESPACE, f"artifact:{args['datapack_id']}:{digest}")),
                "content_hash": digest,
                "filename": args["filename"],
                "content_type": args["content_type"],
                "size_bytes": len(content),
                "stored_in": "db",
            }
            self.files[key] = content
        return dict(self.artifacts[key])

    def _artifact_get(self, args: dict[str, Any]) -> dict[str, Any]:
        key = (args["datapack_id"], args["content_hash"])
        if key not in self.artifacts:
            raise MekoError("artifact_get", '{"error": "ARTIFACT_NOT_FOUND"}', "ARTIFACT_NOT_FOUND")
        return {**self.artifacts[key], "content_base64": base64.b64encode(self.files[key]).decode()}

    def _datapack_create(self, args: dict[str, Any]) -> dict[str, Any]:
        name = args.get("name")
        if not isinstance(name, str) or not name:
            raise MekoError("datapack_create", "a datapack needs a name")
        if len(name) > MAX_NAME_LENGTH:  # as live Meko does (VALIDATION_ERROR)
            raise MekoError("datapack_create", f"a name has at most {MAX_NAME_LENGTH} characters")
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
