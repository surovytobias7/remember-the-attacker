"""Transports: how the gateway reaches Meko (live MCP, recorded cassettes, replay).

Every transport takes a tool name and arguments and returns the decoded, unwrapped payload, or
raises a :class:`~rta.memory.errors.MekoError`. A payload that is not in the documented form of
the tool's answer raises :class:`~rta.memory.errors.TransportFailed` (see :func:`check_reply`).
FakeMeko (``rta.memory.fake``) implements the same interface without any network.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import math
import os
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from rta.memory.errors import (
    REJECTED_CODES,
    CassetteMiss,
    ConnectFailed,
    MekoError,
    MissingDatapack,
    StorageFailed,
    TransportFailed,
    classify,
    error_code,
    guarded_io,
)
from rta.memory.ledger import Reservation
from rta.memory.scrub import scrub

# The tools the project may call. All of them act on a datapack, and without ``datapack_id`` Meko
# silently uses the account's default datapack, so a call without one is refused (research report,
# "Meko gateway"). Any other tool is refused outright: a new tool joins this list, with its quota
# bucket in ``ledger.TOOL_BUCKETS`` if it is metered, before it can be used.
# ``datapack_create`` names a datapack too: the gateway's own, which Meko uses only to route the
# call's trace (the new datapack's id comes back in the answer).
DATAPACK_TOOLS = frozenset(
    {
        "artifact_get",
        "artifact_put",
        "context_search",
        "conversation_add_message",
        "conversation_create",
        "conversation_get",
        "conversation_list",
        "datapack_create",
        "datapack_describe",
        "knowledgebase_document_status",
        "knowledgebase_search",
        "knowledgebase_upload_document",
        "memory_add",
        "memory_get_all",
        "memory_get_by_id",
        "memory_search",
        "memory_update",
        "selflearning_query_log",
        "selflearning_verify",
        "track_token_usage",
    }
)
SUPPORTED_TOOLS = DATAPACK_TOOLS
# Tools whose call can be sent again with the same input after its outcome became unknown: the
# reads, and the logged turn, which Meko stores once under its ``seed`` ("Memory writes in doubt"
# in the evaluation protocol: "Retries apply only to calls that were not sent, or that Meko
# refused, and to reads", and the turn "is retried under the schedule above"). Every other tool
# (``memory_add``, ``memory_update``, ``datapack_create``, ``track_token_usage``, and also
# ``conversation_create`` and ``artifact_put``, although Meko deduplicates them) is sent again only
# when no attempt of it left the gateway.
REPEATABLE_TOOLS = frozenset(
    {
        "artifact_get",
        "context_search",
        "conversation_add_message",
        "conversation_get",
        "conversation_list",
        "datapack_describe",
        "knowledgebase_search",
        "memory_get_all",
        "memory_get_by_id",
        "memory_search",
        "selflearning_query_log",
        "selflearning_verify",
    }
)
# Tools whose input schema has no ``agent_id`` (and refuses unknown fields): the gateway keys their
# calls by its agent like every other call, but does not send it.
AGENTLESS_TOOLS = frozenset(
    {
        "datapack_create",
        "datapack_describe",
        "selflearning_query_log",
        "selflearning_verify",
        "track_token_usage",
    }
)
# Loggers that see raw MCP traffic: whole requests and SSE messages at DEBUG, and response bodies in
# the tracebacks of parse errors at ERROR (``logger.exception``), all before scrubbing. The MCP
# session logs under the bare name ``client`` (for example a notification that fails validation),
# so the project must not use that name for its own logs.
WIRE_LOGGERS = ("mcp", "client", "httpx", "httpcore", "httpx2", "httpcore2")
# A pseudo-tool under which a recording keeps each write's idempotency claim (never sent to Meko).
WRITE_CLAIM = "rta.write_claim"


class Connection(Protocol):
    """Sends calls over one open connection, or raises without sending.

    A metered call comes with its quota ``reservation``: the connection calls
    :meth:`~rta.memory.ledger.Reservation.confirm` immediately before the call leaves, with
    nothing that can suspend in between, and sends nothing if it raises. The gateway passes
    ``reservation`` only when there is one, so a transport that spends no quota need not take
    it."""

    async def call(
        self, tool: str, args: Mapping[str, Any], *, reservation: Reservation | None = None
    ) -> Any: ...


class Transport(Protocol):
    """A transport may also have ``async def connect() -> Connection``, which opens its
    connection (or raises :class:`~rta.memory.errors.ConnectFailed`) before a call is throttled,
    metered and sent. A call through the returned connection is sent over that connection or not
    at all: it never opens another one, so nothing slow comes between the gateway's reservation
    and the send. If the connection has closed or begun closing by then, it raises
    ``ConnectFailed``. A transport that spends quota takes ``reservation`` as a
    :class:`Connection` does."""

    spends_quota: bool

    async def call(
        self, tool: str, args: Mapping[str, Any], *, reservation: Reservation | None = None
    ) -> Any: ...

    async def aclose(self) -> None: ...


async def send(
    connection: Connection, tool: str, args: Mapping[str, Any], reservation: Reservation | None
) -> Any:
    """``connection.call``, with ``reservation`` when there is one (see :class:`Connection`)."""
    if reservation is None:
        return await connection.call(tool, args)
    return await connection.call(tool, args, reservation=reservation)


def require_datapack(tool: str, args: Mapping[str, Any]) -> None:
    """Refuse a tool outside :data:`SUPPORTED_TOOLS`, or a call without a valid datapack id."""
    if tool not in SUPPORTED_TOOLS:
        raise MekoError(tool, "not a supported Meko tool", "unsupported_tool")
    value = args.get("datapack_id")
    try:
        UUID(str(value))
    except ValueError:
        raise MissingDatapack(f"{tool} needs a valid datapack_id") from None


def decode(
    tool: str, text: str, structured: Any = None, is_error: bool = False, secrets: Sequence[str] = ()
) -> Any:
    """Decode one MCP tool result and raise its error, wherever Meko put it.

    Meko wraps many results as ``{"result": "<json string>"}`` and reports many errors in-band,
    as ``{"error": ...}`` inside a result that MCP marks successful. A successful result that is
    not in the documented form of ``tool``'s answer (text that is not JSON, a missing id, say)
    raises :class:`TransportFailed` with a fixed message; one that is comes back cut down to the
    fields the gateway reads, and scrubbed (see :func:`check_reply`). Every error is raised
    outside the except blocks, so a parsing error (which quotes the text) is not in its chain.
    """
    if structured is not None:
        data = structured
    else:
        try:
            data = json.loads(text) if text else None
        except ValueError:
            data = text
    if isinstance(data, dict) and set(data) == {"result"} and isinstance(data["result"], str):
        try:
            data = json.loads(data["result"])
        except ValueError:
            data = data["result"]
    if isinstance(data, dict) and data.get("error") and not data.get("results"):
        is_error = True
    if is_error:
        raise classify(tool, scrub(data, secrets))  # scrubbed before anything looks at it
    # Checked, and cut down to the fields the gateway reads, before it is scrubbed or recorded.
    return scrub(check_reply(tool, data), secrets)


_UNEXPECTED = "unexpected reply (details withheld)"
# The fields of a row (a memory, or a knowledge base passage) the gateway reads (``gateway._hit``).
ROW_FIELDS = ("id", "memory", "text", "content", "chunk_text", "score", "metadata")
RAW_SCORE = "raw_similarity_score"  # the cosine beside Meko's fused score; only ``rta searchprobe`` reads it
_SURROGATE = re.compile("[\ud800-\udfff]")


def check_reply(tool: str, data: Any) -> dict[str, Any]:
    """The fields the gateway reads from ``tool``'s answer ``data``, if it is in the documented
    form for that tool (see :data:`REPLY_FORMS`), and nothing else.

    Anything else (text that is not JSON, a list, a missing or mistyped field, a memory id that
    is not a non-empty string, a string that is not valid Unicode, such as a lone surrogate)
    raises :class:`TransportFailed` with a fixed message, before the answer is scrubbed, recorded,
    read or a write is marked done: it may be the server's own text, which no exception or
    cassette may hold, and the gateway would only fail on it after recording it. The tool may
    have acted on the call, so a write refused this way stays in doubt.

    Only the fields the gateway reads are returned (an allow-list), so a recording holds no
    other part of the answer, such as a hint or a status in the server's words. :func:`decode`
    checks every live answer, and the gateway checks every transport's answer, recorded ones
    included, again before it looks at it; the result of a check passes the check unchanged.
    A tool the gateway never calls (not in :data:`REPLY_FORMS`) needs a JSON object, which is
    returned whole: the gateway never records it."""
    read = REPLY_FORMS.get(tool)
    if read is None:
        if isinstance(data, dict):
            return data
        raise TransportFailed(tool, _UNEXPECTED)
    kept = read(data) if isinstance(data, dict) else None
    if kept is None:
        raise TransportFailed(tool, _UNEXPECTED)
    return kept


def _memory_add(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """``{"results": [{"id": ...}, ...]}``: at least one row, each with its memory id. Only the
    first id is kept: the gateway reads no other, so no other reaches a recording."""
    rows = data.get("results")
    if not isinstance(rows, list) or not rows:
        return None
    ids = [row.get("id") if isinstance(row, dict) else None for row in rows]
    if not all(_name(memory_id) for memory_id in ids):
        return None
    return {"results": [{"id": ids[0]}]}


def _memory_search(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """``{"results": [row, ...]}`` (see :func:`_rows`); an empty list is no match."""
    rows = _rows(data.get("results"))
    return None if rows is None else {"results": rows}


def _context_search(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """``{"results": {"memory": [row, ...], "knowledge_base": [row, ...], ...}}``. A bucket Meko
    did not search is ``null`` (or missing); the gateway does not read the others. A
    knowledge-base passage without ``score`` takes its ``rerank_score`` (see
    :func:`_knowledgebase_search`); memory rows are read as they come."""
    buckets = data.get("results")
    if not isinstance(buckets, dict):
        return None
    kept: dict[str, Any] = {}
    for source in ("memory", "knowledge_base"):
        value = buckets.get(source)
        if source == "knowledge_base" and isinstance(value, list):
            value = _rerank_as_score(value)
        rows = None if value is None else _rows(value)
        if value is not None and rows is None:
            return None
        kept[source] = rows
    return {"results": kept}


def _conversation_create(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The conversation's id, as ``id`` (or ``conversation_id``): a non-empty string."""
    conversation = data.get("id") or data.get("conversation_id")
    return {"id": conversation} if _name(conversation) else None


def _conversation_add_message(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The message's id, as ``message_id``: a non-empty string."""
    message = data.get("message_id")
    return {"message_id": message} if _name(message) else None


def _artifact_put(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The artifact's id, as ``artifact_id``: a non-empty string."""
    artifact = data.get("artifact_id")
    return {"artifact_id": artifact} if _name(artifact) else None


def _artifact_get(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The stored file, as ``content_base64`` (spike test_08): a non-empty string. Meko sends files under
    1 MB this way and answers a larger one with a local path, which is not read here."""
    content = data.get("content_base64")
    return {"content_base64": content} if _name(content) else None


def _conversation_list(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """``{"conversations": [row, ...], "has_more": bool}`` (spike test_07), each row with its ``id`` (a
    non-empty string), its ``title`` and its ``agent_id`` (a string or null). A row also names the account's
    user and quotes its first message: neither is kept."""
    rows, more = data.get("conversations"), data.get("has_more", False)
    if not isinstance(rows, list) or not isinstance(more, bool):
        return None
    kept: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not _name(row.get("id")):
            return None
        names = {key: row.get(key) for key in ("title", "agent_id")}
        if not all(value is None or _unicode(value) for value in names.values()):
            return None
        kept.append({"id": row["id"], **names})
    return {"conversations": kept, "has_more": more}


def _conversation_get(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """``{"messages": [turn, ...]}`` (spike test_07), each turn with its ``message_id`` (a non-empty string),
    ``input``, ``output`` and ``reasoning`` (a string or null), ``plan`` (a list or null) and ``metadata``
    (an object, its text, or null). Any agent of the account can add a turn to a conversation, so a turn with
    a field in another form, or too large to be one of ours, costs only itself: it comes back empty and marked
    ``unreadable``."""
    turns = data.get("messages")
    if not isinstance(turns, list):
        return None
    kept: list[dict[str, Any]] = []
    for turn in turns:
        if not isinstance(turn, dict) or not _name(turn.get("message_id")):
            return None
        fields = {key: turn.get(key) for key in TURN_FIELDS}
        if turn.get("unreadable") is True or not _turn_fields(fields):
            kept.append({"message_id": turn["message_id"], **dict.fromkeys(TURN_FIELDS), "unreadable": True})
        else:
            kept.append({"message_id": turn["message_id"], **fields})
    return {"messages": kept}


# What a turn holds, and how much of it is read. The longest turn that this project writes has about 12,000
# characters (``rta.detect.decision_record.MAX_CHARS``), and its metadata is nested two levels deep.
TURN_FIELDS = ("input", "output", "reasoning", "plan", "metadata")
MAX_TURN_CHARS = 30_000
MAX_TURN_DEPTH = 20


def _turn_fields(fields: Mapping[str, Any]) -> bool:
    texts, plan, metadata = [fields[k] for k in TURN_FIELDS[:3]], fields["plan"], fields["metadata"]
    return (
        all(value is None or isinstance(value, str) for value in texts)
        and (plan is None or isinstance(plan, list))
        and (metadata is None or isinstance(metadata, dict | str))
        and _limited(list(fields.values()))  # first: ``_plain`` follows any depth
        and _plain(list(fields.values()))
    )


def _limited(value: Any) -> bool:
    """Whether a JSON value stays within the size and the depth of a turn."""
    left, waiting = MAX_TURN_CHARS, [(value, 0)]
    while waiting:
        item, depth = waiting.pop()
        left -= len(item) if isinstance(item, str) else 1
        if left < 0 or depth > MAX_TURN_DEPTH:
            return False
        if isinstance(item, dict):
            waiting += [(part, depth + 1) for pair in item.items() for part in pair]
        elif isinstance(item, list):
            waiting += [(part, depth + 1) for part in item]
    return True


def _track_token_usage(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """Any JSON object: the gateway reads nothing from it."""
    return {}


def _datapack_create(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The new datapack's id, as ``datapack_id`` (or inside ``data``, as Meko's REST answer has
    it): a UUID. Meko's MCP answer to this tool has not been recorded yet; the forms accepted are
    those of its REST answer and of ``datapack_describe``."""
    inner = data.get("data")
    datapack = data.get("datapack_id")
    if datapack is None and isinstance(inner, dict):
        datapack = inner.get("datapack_id")
    if not _name(datapack):
        return None
    try:
        UUID(datapack)
    except ValueError:
        return None
    return {"datapack_id": datapack}


def _datapack_describe(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The datapack's ``memory_count``: a whole number, 0 or more (spike test_02)."""
    count = data.get("memory_count")
    if type(count) is not int or count < 0:
        return None
    return {"memory_count": count}


def _memory_get_all(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """One page of the datapack's memories: ``{"memories": [row, ...], "total": n, "total_pages":
    n}`` (spikes test_03, test_11), each row with its ``id`` (a non-empty string) and its text as
    ``data`` (a string or null). Only those are kept: a listed row also names the writing
    account's user and email, which no recording may hold."""
    rows, total, pages = data.get("memories"), data.get("total"), data.get("total_pages")
    if not isinstance(rows, list) or type(total) is not int or type(pages) is not int:
        return None
    if total < 0 or pages < 0:
        return None
    kept: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not _name(row.get("id")):
            return None
        text = row.get("data")
        if text is not None and not _unicode(text):
            return None
        kept.append({"id": row["id"], "data": text})
    return {"memories": kept, "total": total, "total_pages": pages}


def _knowledgebase_upload_document(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The document's key, as ``key`` (or ``document_key``): a non-empty string. Where present,
    ``already_uploaded`` (a boolean) and the presigned upload form: ``url`` (a non-empty string)
    and ``fields`` (an object of strings). An empty or missing ``url`` means no form, whatever
    ``fields`` holds: Meko answers a file it already has with ``already_uploaded=true``, an empty
    url and no fields (its tool description). The form is a short-lived credential: the gateway
    refuses to upload through a transport that records (see ``MemoryGateway.upload_document``)."""
    key = data.get("key") or data.get("document_key")
    if not _name(key):
        return None
    kept: dict[str, Any] = {"key": key}
    already = data.get("already_uploaded")
    if already is not None:
        if not isinstance(already, bool):
            return None
        kept["already_uploaded"] = already
    url, fields = data.get("url"), data.get("fields")
    if url is not None and url != "":
        if not _name(url) or not isinstance(fields, dict):
            return None
        if not all(_unicode(k) and _unicode(v) for k, v in fields.items()):
            return None
        kept["url"], kept["fields"] = url, dict(fields)
    return kept


def _knowledgebase_document_status(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """The indexing state, as ``state`` (or ``document_status`` or ``status``): a non-empty
    string, kept in lower case (Meko answered both ``completed`` and ``COMPLETED``)."""
    state = data.get("state") or data.get("document_status") or data.get("status")
    return {"state": state.lower()} if _name(state) else None


def _knowledgebase_search(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """``{"results": [row, ...]}`` (see :func:`_rows`). Meko scores a passage as
    ``rerank_score`` rather than ``score``; a row without ``score`` takes its ``rerank_score``."""
    rows = data.get("results")
    if not isinstance(rows, list):
        return None
    kept = _rows(_rerank_as_score(rows))
    return None if kept is None else {"results": kept}


def _selflearning_query_log(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """``{"rows": [row, ...]}`` (spike test_08), each row with its ``id``, ``query`` and ``band``
    (non-empty strings), its ``best_score`` (a finite number, or null for no result) and its
    ``reason`` (a string or null)."""
    rows = data.get("rows")
    if not isinstance(rows, list):
        return None
    kept: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not all(_name(row.get(f)) for f in ("id", "query", "band")):
            return None
        score, reason = row.get("best_score"), row.get("reason")
        if (score is not None and not _finite(score)) or (reason is not None and not _unicode(reason)):
            return None
        kept.append({f: row.get(f) for f in ("id", "query", "band", "best_score", "reason")})
    return {"rows": kept}


def _selflearning_verify(data: Mapping[str, Any]) -> dict[str, Any] | None:
    """``{"outcome": ..., "before": {...}, "after": {...}}`` (spike test_09): the verdict (a non-empty
    string) and, before and after the fix, the ``band`` (a non-empty string) and the ``best_score``
    (a finite number or null)."""
    if not _name(data.get("outcome")):
        return None
    kept: dict[str, Any] = {"outcome": data["outcome"]}
    for side in ("before", "after"):
        run = data.get(side)
        if not isinstance(run, dict) or not _name(run.get("band")):
            return None
        score = run.get("best_score")
        if score is not None and not _finite(score):
            return None
        kept[side] = {"band": run["band"], "best_score": score}
    return kept


def _rerank_as_score(rows: list[Any]) -> list[Any]:
    """Knowledge-base rows, each without ``score`` given its ``rerank_score`` as ``score``."""
    return [
        {**row, "score": row["rerank_score"]}
        if isinstance(row, dict) and "score" not in row and "rerank_score" in row
        else row
        for row in rows
    ]


# The documented form of the answer of each tool the gateway calls, as a function that returns
# the fields the gateway reads, or None when the answer is not in that form.
REPLY_FORMS: dict[str, Callable[[Mapping[str, Any]], dict[str, Any] | None]] = {
    "artifact_get": _artifact_get,
    "artifact_put": _artifact_put,
    "context_search": _context_search,
    "conversation_add_message": _conversation_add_message,
    "conversation_create": _conversation_create,
    "conversation_get": _conversation_get,
    "conversation_list": _conversation_list,
    "datapack_create": _datapack_create,
    "datapack_describe": _datapack_describe,
    "knowledgebase_document_status": _knowledgebase_document_status,
    "knowledgebase_search": _knowledgebase_search,
    "knowledgebase_upload_document": _knowledgebase_upload_document,
    "memory_add": _memory_add,
    "memory_get_all": _memory_get_all,
    "memory_search": _memory_search,
    "selflearning_query_log": _selflearning_query_log,
    "selflearning_verify": _selflearning_verify,
    "track_token_usage": _track_token_usage,
}


def _rows(value: Any) -> list[dict[str, Any]] | None:
    """A list of rows, each cut down to :data:`ROW_FIELDS`: an object with its id (a non-empty
    string), and where present its text (``memory``, ``text``, ``content`` or, for a
    knowledge-base passage, ``chunk_text``: a string or null), its ``score`` (a number that is
    finite as a float, or null) and its ``metadata`` (a JSON object or null). None if ``value``
    is anything else. Its :data:`RAW_SCORE` is kept if it is such a number; anything else there is
    left out and refuses nothing."""
    if not isinstance(value, list):
        return None
    rows: list[dict[str, Any]] = []
    for row in value:
        if not isinstance(row, dict) or not _name(row.get("id")):
            return None
        kept = {field: row[field] for field in ROW_FIELDS if field in row}
        texts = (kept.get(field) for field in ("memory", "text", "content", "chunk_text"))
        if not all(text is None or _unicode(text) for text in texts):
            return None
        score = kept.get("score")
        if score is not None and not _finite(score):
            return None
        metadata = kept.get("metadata")
        if metadata is not None and not (isinstance(metadata, dict) and _plain(metadata)):
            return None
        if _finite(row.get(RAW_SCORE)):
            kept[RAW_SCORE] = row[RAW_SCORE]
        rows.append(kept)
    return rows


def _name(value: Any) -> bool:
    """A non-empty string of valid Unicode (an id)."""
    return isinstance(value, str) and value != "" and _unicode(value)


def _unicode(value: Any) -> bool:
    """A string that can be encoded as UTF-8: no lone surrogate (JSON can escape one)."""
    return isinstance(value, str) and _SURROGATE.search(value) is None


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _finite(value: Any) -> bool:
    """A number the gateway can read as a finite float. JSON allows an integer of any length,
    and converting one of hundreds of digits raises ``OverflowError``: it is refused instead."""
    if not _number(value):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _plain(value: Any) -> bool:
    """A JSON value whose strings (keys included) are valid Unicode and whose numbers are finite."""
    if value is None or isinstance(value, bool | int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str):
        return _unicode(value)
    if isinstance(value, list):
        return all(_plain(item) for item in value)
    if isinstance(value, dict):
        return all(_unicode(key) and _plain(item) for key, item in value.items())
    return False


class McpTransport:
    """Live calls over Meko's MCP endpoint (streamable HTTP). One session per transport, owned by
    one background task from opening to closing (AnyIO requires the task that enters the
    transport's contexts to exit them); calls from any task go through that session. Opening is
    one shared task too, so a caller cancelled while the session opens does not start a second
    one, and :meth:`aclose` waits for an opening in progress before closing it.

    A session is retired the moment its closing begins, before the SDK tears anything down: a
    call on it from then on raises :class:`ConnectFailed` (not sent) instead of reaching an SDK
    session that may already refuse it, which would look like a failure in transit. A caller
    that needs a session meanwhile waits until the old one is torn down, then opens another."""

    spends_quota = True

    def __init__(self, url: str, api_key: str, client_name: str, user_agent: str = "rta/0.1") -> None:
        self._url = url
        self._key = api_key
        self._client_name = client_name
        self._user_agent = user_agent
        self._session: Any = None
        self._owner: asyncio.Task[None] | None = None
        self._closing: asyncio.Event | None = None
        self._opening: asyncio.Task[None] | None = None
        guard_wire_loggers()

    async def _open(self) -> None:
        if self._session is not None:
            return
        if self._opening is None or self._opening.done():
            self._opening = asyncio.ensure_future(self._start())
            self._opening.add_done_callback(_retrieve)
        # Shielded: cancelling one waiter leaves the opening to the others (and to aclose).
        await asyncio.shield(self._opening)

    async def _start(self) -> None:
        previous, previous_closing = self._owner, self._closing
        if previous is not None:
            # The previous session is closing (it was retired, so no call uses it): its contexts
            # are torn down before another session is opened. ``wait`` neither raises the owner's
            # error nor passes a cancellation of this task on to the teardown.
            if previous_closing is not None:
                previous_closing.set()
            await asyncio.wait([previous])
            if self._owner is previous:
                self._owner = None
        ready, closing = asyncio.Event(), asyncio.Event()
        failure: list[BaseException] = []
        self._closing = closing
        owner = self._owner = asyncio.create_task(self._own_session(ready, closing, failure))
        await ready.wait()
        if failure or self._session is None:
            await owner
            if self._owner is owner:
                self._owner = None
            name = type(failure[0]).__name__ if failure else "closed"
            raise ConnectFailed("connect", f"transport error ({name})") from None

    async def _own_session(
        self, ready: asyncio.Event, closing: asyncio.Event, failure: list[BaseException]
    ) -> None:
        from contextlib import AsyncExitStack

        from mcp import ClientSession, types
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

        guard_wire_loggers()  # again, now that the SDK's modules (and loggers) exist
        try:
            async with AsyncExitStack() as stack:
                http = await stack.enter_async_context(
                    create_mcp_http_client(
                        headers={
                            "Authorization": f"Bearer {self._key}",
                            "User-Agent": f"{self._user_agent} ({self._client_name})",
                        }
                    )
                )
                read, write, *_ = await stack.enter_async_context(
                    streamable_http_client(self._url, http_client=http)
                )
                session = await stack.enter_async_context(
                    ClientSession(
                        read, write, client_info=types.Implementation(name=self._client_name, version="0.1")
                    )
                )
                await session.initialize()
                self._session = session
                ready.set()
                await closing.wait()
                # Retired before the contexts are torn down (aclose has already done so).
                self._retire(session)
        except Exception as exc:  # reported by type only: the error may quote the request
            failure.append(exc)
        finally:
            self._session = None
            ready.set()

    async def connect(self) -> _OpenSession:
        """The open session, opened first if it is not. The gateway calls this before it
        throttles, meters and sends a call, so a session that cannot be opened costs no quota
        and leaves no write in doubt. A call through the returned connection is sent on this
        session or not at all (see :class:`Transport`). Raises :class:`ConnectFailed`."""
        if self._session is None:
            await self._open()
        session = self._session
        if session is None:  # closed again before this caller got it
            raise ConnectFailed("connect", "transport error (closed)")
        return _OpenSession(self, session)

    async def call(
        self, tool: str, args: Mapping[str, Any], *, reservation: Reservation | None = None
    ) -> Any:
        """A call outside the gateway: opens the session if needed, then sends on it."""
        require_datapack(tool, args)
        connection = await self.connect()
        return await connection.call(tool, args, reservation=reservation)

    async def _send(
        self, session: Any, tool: str, args: Mapping[str, Any], reservation: Reservation | None
    ) -> Any:
        require_datapack(tool, args)
        from mcp import types

        # The tools/call request alone, not ``ClientSession.call_tool``: that one may send
        # tools/list after the answer (to validate it against an output schema), and an error
        # there would look like the tool's own (a rate limit, say) although the tool has acted.
        # The answer is checked by ``decode`` instead, so nothing is sent after it.
        request = types.CallToolRequest(params=types.CallToolRequestParams(name=tool, arguments=dict(args)))
        if self._session is not session:
            # The session this call was prepared on has closed or begun closing (perhaps while
            # the call waited for the rate limit), and it is never reopened here: a reopening can
            # take long enough to send the call in another month than its reservation. Nothing
            # was sent.
            raise ConnectFailed("connect", "transport error (closed)")
        if reservation is not None:
            # As late as the gateway can check: if the process was paused since the reservation
            # (a suspended machine, a stalled disk) and its months no longer cover the clock, the
            # call is not sent (ReservationExpired, a ConnectFailed). What remains is the SDK
            # handing the request to its HTTP client, which may have to open a connection: well
            # inside the month-end margin, like the clocks' disagreement.
            reservation.confirm()
        # No await between the checks and the send, so neither can change in between.
        failure: MekoError | None = None
        try:
            result = await session.send_request(request, types.CallToolResult)
        except Exception as exc:
            # A JSON-RPC error may carry a quota or rate-limit code; anything else is reported by
            # type only, because the error may quote the request.
            failure = _protocol_error(tool, exc)
        if failure is not None:
            # Raised after the except block, so the SDK's exception is neither this one's cause
            # nor its context: its text can never be reached through the exception chain.
            raise failure
        content = getattr(result, "content", None) or []
        text = "".join(getattr(part, "text", "") for part in content)
        # By ``is None``, not truthiness: an empty object is an answer (``track_token_usage``'s).
        structured = getattr(result, "structured_content", None)
        if structured is None:
            structured = getattr(result, "structuredContent", None)
        is_error = bool(getattr(result, "is_error", False) or getattr(result, "isError", False))
        return decode(tool, text, structured, is_error, secrets=(self._key,))

    def _retire(self, session: Any) -> None:
        """No call is sent on ``session`` from now on (see the class)."""
        if self._session is session:
            self._session = None

    async def aclose(self) -> None:
        opening = self._opening
        if opening is not None and not opening.done():
            with contextlib.suppress(Exception):
                await asyncio.shield(opening)
        owner, closing = self._owner, self._closing
        if owner is None or closing is None:
            return
        # Retired before the owner starts tearing it down (see the class).
        self._retire(self._session)
        closing.set()
        # ``wait``: a cancelled aclose leaves the teardown to finish on its own.
        await asyncio.wait([owner])
        if self._owner is owner:
            self._owner = None


class _OpenSession:
    """One MCP session of a :class:`McpTransport`, as :meth:`McpTransport.connect` returned it."""

    def __init__(self, transport: McpTransport, session: Any) -> None:
        self._transport = transport
        self._session = session

    async def call(
        self, tool: str, args: Mapping[str, Any], *, reservation: Reservation | None = None
    ) -> Any:
        return await self._transport._send(self._session, tool, args, reservation)


def _retrieve(task: asyncio.Future[None]) -> None:
    # A failed opening nobody awaits any more must not be reported as "never retrieved".
    if not task.cancelled():
        task.exception()


_WITHHELD = "%s message withheld: it may quote MCP traffic"


def _is_wire(name: str) -> bool:
    return any(name == top or name.startswith(f"{top}.") for top in WIRE_LOGGERS)


class _WithholdWireText(logging.Filter):
    """Replaces a wire logger's record text in place, before any handler sees it: also handlers
    attached directly to an SDK logger, and every handler the record propagates to."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _WITHHELD
        record.args = (record.levelname,)
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


_WITHHOLD = _WithholdWireText()


class _WithheldWireRecord(logging.Handler):
    """Passes on a wire logger's records as fixed text: the original message and traceback can
    quote requests, responses, account identifiers or the API key."""

    def emit(self, record: logging.LogRecord) -> None:
        safe = logging.LogRecord(
            record.name, record.levelno, record.pathname, record.lineno, _WITHHELD, (record.levelname,), None
        )
        logging.getLogger().handle(safe)


def _withhold_at_creation() -> None:
    """Wrap the log record factory, once: a record of a wire logger (or of any logger below one,
    whenever it was created) is made with fixed text and without traceback or stack."""
    current = logging.getLogRecordFactory()
    if getattr(current, "withholds_wire_text", False):
        return

    def factory(
        name: str,
        level: int,
        fn: str,
        lno: int,
        msg: object,
        args: Any,
        exc_info: Any,
        func: str | None = None,
        sinfo: str | None = None,
        **kwargs: Any,
    ) -> logging.LogRecord:
        if _is_wire(name):
            msg, args, exc_info, sinfo = _WITHHELD, (logging.getLevelName(level),), None, None
        return current(name, level, fn, lno, msg, args, exc_info, func, sinfo, **kwargs)

    factory.withholds_wire_text = True  # type: ignore[attr-defined]
    logging.setLogRecordFactory(factory)


def guard_wire_loggers() -> None:
    """Keep the SDK's wire loggers at INFO or above (at DEBUG they log whole requests and
    responses), and pass their records on without message or traceback: parse errors log the
    raw response body with ``logger.exception``, and the MCP session (logger ``client``) logs
    a notification that fails validation with the validation error, which quotes the server's
    values.

    Three layers, each enough on its own for the cases it covers. The log record factory makes
    every wire logger's record with fixed text, so every handler anywhere sees only that. Every
    wire logger that exists now, and each of its handlers, also gets a filter that replaces the
    text before any handler sees it, in case the application replaces the record factory. And
    the top-level wire loggers do not propagate: a record reaches the application's handlers only
    through their withholding handler. Called again once the SDK is imported, when its loggers
    exist."""
    _withhold_at_creation()
    for name in WIRE_LOGGERS:
        logger = logging.getLogger(name)
        if logger.getEffectiveLevel() < logging.INFO:
            logger.setLevel(logging.INFO)
        if not any(isinstance(handler, _WithheldWireRecord) for handler in logger.handlers):
            logger.addHandler(_WithheldWireRecord())
        logger.propagate = False
    existing = [name for name in list(logging.root.manager.loggerDict) if isinstance(name, str)]
    for name in {*WIRE_LOGGERS, *filter(_is_wire, existing)}:
        logger = logging.getLogger(name)
        if _WITHHOLD not in logger.filters:
            logger.addFilter(_WITHHOLD)
        for handler in logger.handlers:
            if _WITHHOLD not in handler.filters:
                handler.addFilter(_WITHHOLD)


def _protocol_error(tool: str, exc: Exception) -> MekoError:
    """A JSON-RPC error raised by the SDK. Only a known code in an explicit field (``data``, or the
    message when it is exactly a code) can mark the call as refused; everything else, including
    errors the SDK makes up itself after the request was sent (connection closed, an HTTP error
    status, an unparsable answer), leaves the outcome unknown."""
    error = getattr(exc, "error", None)
    if error is not None and hasattr(error, "code"):
        message = getattr(error, "message", None)
        code = error_code(getattr(error, "data", None)) or error_code(
            message if isinstance(message, str) else None
        )
        if code in REJECTED_CODES:
            return classify(tool, code)
        number = error.code if isinstance(error.code, int) else None
        return TransportFailed(tool, f"JSON-RPC error {number}" if number is not None else "JSON-RPC error")
    return TransportFailed(tool, f"transport error ({type(exc).__name__})")


# ----- cassettes ---------------------------------------------------------------------------------

_UNREADABLE = "a cassette could not be read"
_UNWRITABLE = "a cassette could not be written"


def cassette_key(tool: str, args: Mapping[str, Any]) -> str:
    """The key of a call: the tool and its arguments in canonical JSON. The datapack is part of
    the arguments, so the same call against another datapack is another key."""
    canonical = json.dumps({"tool": tool, "args": args}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Cassette:
    """Recorded outcomes in a JSONL file, keyed by :func:`cassette_key` and an ordinal: the n-th
    invocation of the same call gets the n-th outcome, whatever order the outcomes arrived in.

    The gateway records one outcome per logical invocation, numbered when the invocation starts
    and before anything can suspend: Meko's answer or error, ``skipped`` (with the reason) when the
    call was not sent because the gateway was degraded or the quota ledger refused it, or Meko's
    quota error degraded the gateway, and each write's idempotency claim (:data:`WRITE_CLAIM`). A
    replay takes every invocation's outcome from here, so overlapping calls get what they got live,
    even when one of them degraded the gateway while another was still in flight.

    An answer is recorded as the gateway read it: only the fields it reads (see
    :func:`check_reply`), scrubbed. Lines are ASCII JSON (see :func:`_line`).

    A cassette that cannot be read or written, holds something that is not an entry (a line
    torn by an interrupted append, part of a UTF-8 character), or is given an entry that cannot
    be serialized, raises :class:`~rta.memory.errors.StorageFailed` with a fixed message, raised
    outside the except block: the file system's error names the path, and with it the run and
    agent ids, which may hold anything, and a decoding or encoding error holds the text or bytes
    it could not convert."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._issued: dict[str, int] = defaultdict(int)
        answers = guarded_io(lambda: _read_entries(path), _UNREADABLE)
        if answers is None:
            raise StorageFailed(_UNREADABLE)
        self._answers: dict[tuple[str, int], dict[str, Any]] = answers

    def claim(self, tool: str, args: Mapping[str, Any]) -> int:
        """The ordinal of a new invocation of this call."""
        key = cassette_key(tool, args)
        ordinal = self._issued[key]
        self._issued[key] = ordinal + 1
        return ordinal

    def append(
        self,
        tool: str,
        args: Mapping[str, Any],
        ordinal: int,
        *,
        response: Any = None,
        error: MekoError | None = None,
        sent: bool = True,
        skipped: str | None = None,
        refusals: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        """Record one invocation's outcome: ``response``, ``error`` or ``skipped``. With an error or
        a skip, ``sent`` says whether any of its attempts left the gateway with its outcome
        unknown (a write's, or a turn's, outcome is then in doubt). A skip also keeps the
        refusals that this invocation itself met (``refusals``: reason, tool, bucket and time,
        fixed text),
        so a replay keeps every degradation, not only the first."""
        entry: dict[str, Any] = {
            "key": cassette_key(tool, args),
            "ordinal": ordinal,
            "tool": tool,
            "datapack_id": args.get("datapack_id"),
        }
        if skipped is not None:
            # Not sent, or refused by Meko's quota: the gateway is degraded. The reason is fixed
            # text (a bucket, a scope, a known code), never server text.
            entry["skipped"] = skipped
            entry["sent"] = sent
            entry["refusals"] = [
                {
                    "reason": str(r["reason"]),
                    "tool": r.get("tool"),
                    "bucket": r.get("bucket"),
                    "at": r.get("at"),
                }
                for r in refusals
            ]
        elif error is not None:
            # Errors carry fixed text and a known code only (errors.classify), never server text.
            # The error's own tool is kept: a call fails with its conversation's error, say.
            entry["error"] = {
                "type": type(error).__name__,
                "tool": error.tool,
                "code": error.code,
                "message": str(error),
            }
            entry["sent"] = sent
        else:
            entry["response"] = scrub(response)
        line = _line(entry)
        if line is None:
            raise StorageFailed(_UNWRITABLE)
        guarded_io(lambda: self._write(line), _UNWRITABLE)
        self._answers[(entry["key"], ordinal)] = entry

    def _write(self, line: bytes) -> None:
        """Append ``line`` whole or not at all: if writing fails part-way (a full disk), cut off
        what reached the file (a truncation needs no free space), so no partial line is left for
        the next entry to be glued to."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab", buffering=0) as handle:
            start = handle.seek(0, os.SEEK_END)
            try:
                rest = memoryview(line)
                while rest:
                    count = handle.write(rest)
                    if not count:
                        raise OSError("nothing was written")
                    rest = rest[count:]
            except OSError:
                with contextlib.suppress(OSError):
                    os.ftruncate(handle.fileno(), start)
                raise

    def take(self, tool: str, args: Mapping[str, Any], ordinal: int) -> dict[str, Any]:
        entry = self._answers.get((cassette_key(tool, args), ordinal))
        if entry is None:
            raise CassetteMiss(f"no recorded answer for {tool} (call {ordinal + 1} with these arguments)")
        return entry


def _line(entry: Mapping[str, Any]) -> bytes | None:
    """``entry`` as one line of ASCII JSON, or None if it cannot be serialized (that error may
    quote the value). Every character outside ASCII is escaped, a lone surrogate included, so
    encoding the line cannot fail (a ``UnicodeEncodeError`` would hold the whole line, answer
    and all, in ``object``), and no string in it holds a line break of any kind. A replay reads
    the escapes back as the same strings."""
    try:
        return (json.dumps(entry, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")
    except (TypeError, ValueError):
        return None


def _read_entries(path: Path) -> dict[tuple[str, int], dict[str, Any]] | None:
    """The entries of the cassette at ``path`` by key and ordinal (none if there is no file), or
    None if it holds anything else. Raises ``OSError`` if it cannot be read."""
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
    except UnicodeDecodeError:  # not an OSError; it holds the bytes it could not decode
        return None
    answers: dict[tuple[str, int], dict[str, Any]] = {}
    # Lines end at "\n" only: a cassette recorded before its lines were ASCII may hold U+2028 or
    # U+0085 inside a string, which str.splitlines would split at.
    for line in text.split("\n"):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:  # it quotes the line
            return None
        if not _is_entry(entry):
            return None
        answers[(entry["key"], entry["ordinal"])] = entry
    return answers


def _is_entry(entry: Any) -> bool:
    """Whether ``entry`` is one :meth:`Cassette.append` writes: a key, an ordinal and one outcome."""
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("key"), str)
        and type(entry.get("ordinal")) is int
        and ("response" in entry or "skipped" in entry or isinstance(entry.get("error"), dict))
    )


class RecordingTransport:
    """Live calls through ``inner``. The gateway writes each invocation's outcome to
    ``cassette`` (see :class:`Cassette`)."""

    replays = False

    def __init__(self, inner: Transport, cassette: Cassette) -> None:
        self.inner = inner
        self.cassette = cassette
        self.spends_quota = inner.spends_quota

    async def connect(self) -> Connection:
        connect = getattr(self.inner, "connect", None)
        return self.inner if connect is None else await connect()

    async def call(
        self, tool: str, args: Mapping[str, Any], *, reservation: Reservation | None = None
    ) -> Any:
        return await send(self.inner, tool, args, reservation)

    async def aclose(self) -> None:
        await self.inner.aclose()


class ReplayTransport:
    """Outcomes from a cassette; never touches the network or spends quota. The gateway takes
    each invocation's recorded outcome itself (see :class:`Cassette`)."""

    spends_quota = False
    replays = True

    def __init__(self, cassette: Cassette) -> None:
        self.cassette = cassette

    async def call(self, tool: str, args: Mapping[str, Any]) -> Any:
        """A direct call outside the gateway: the next recorded outcome of this call."""
        require_datapack(tool, args)
        entry = self.cassette.take(tool, args, self.cassette.claim(tool, args))
        if "skipped" in entry:
            raise CassetteMiss(f"{tool} was not sent in the recording")
        if "error" in entry:
            raise rebuild(tool, entry["error"])
        return check_reply(tool, entry["response"])

    async def aclose(self) -> None:
        return None


def rebuild(tool: str, error: Mapping[str, Any]) -> MekoError:
    """A recorded error as the exception the live call raised (``tool`` unless the error names
    its own)."""
    from rta.memory import errors

    kind = getattr(errors, str(error.get("type")), MekoError)
    if not (isinstance(kind, type) and issubclass(kind, MekoError)):
        kind = MekoError
    tool = str(error.get("tool") or tool)
    message = str(error.get("message", ""))
    prefix = f"{tool} failed: "
    return kind(tool, message.removeprefix(prefix), error.get("code"))
