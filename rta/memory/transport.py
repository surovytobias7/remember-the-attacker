"""Transports: how the gateway reaches Meko (live MCP, recorded cassettes, replay).

Every transport takes a tool name and arguments and returns the decoded, unwrapped payload, or
raises a :class:`~rta.memory.errors.MekoError`. A payload that is not in the form the gateway
reads raises :class:`~rta.memory.errors.TransportFailed` (see :func:`check_reply`). FakeMeko
(``rta.memory.fake``) implements the same interface without any network.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import Mapping, Sequence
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
DATAPACK_TOOLS = frozenset(
    {
        "artifact_put",
        "context_search",
        "conversation_add_message",
        "conversation_create",
        "knowledgebase_search",
        "memory_add",
        "memory_get_by_id",
        "memory_search",
        "memory_update",
        "selflearning_verify",
        "track_token_usage",
    }
)
SUPPORTED_TOOLS = DATAPACK_TOOLS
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
    not in the form the gateway reads (text that is not JSON, say) raises
    :class:`TransportFailed` with a fixed message (see :func:`check_reply`). Every error is
    raised outside the except blocks, so a parsing error (which quotes the text) is not in its
    chain.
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
    data = scrub(data, secrets)  # before anything else looks at it
    if isinstance(data, dict) and data.get("error") and not data.get("results"):
        is_error = True
    if is_error:
        raise classify(tool, data)
    return check_reply(tool, data)


_UNEXPECTED = "unexpected reply (details withheld)"


def check_reply(tool: str, data: Any) -> dict[str, Any]:
    """``data``, if it is in the form the gateway reads from ``tool``'s answer: a JSON object
    whose fields the gateway reads have their types (rows are objects).

    Anything else (text that is not JSON, a list, rows that are text) raises
    :class:`TransportFailed` with a fixed message, before the answer is scrubbed, recorded or
    read: it may be the server's own text, which no exception or cassette may hold, and the
    gateway would only fail on it after recording it. The tool may have acted on the call, so a
    write refused this way stays in doubt. :func:`decode` checks every live answer, and the
    gateway checks every transport's answer again before it looks at it."""
    if not isinstance(data, dict) or not _readable(tool, data):
        raise TransportFailed(tool, _UNEXPECTED)
    return data


def _readable(tool: str, data: Mapping[str, Any]) -> bool:
    """Whether the fields of ``data`` that the gateway reads for ``tool`` have their types."""
    if tool in ("memory_search", "memory_add"):
        return _rows(data.get("results"))
    if tool == "context_search":
        # The gateway reads the memory and knowledge base buckets; ``conversation`` is an object.
        buckets = data.get("results")
        return buckets is None or (
            isinstance(buckets, dict)
            and _rows(buckets.get("memory"))
            and _rows(buckets.get("knowledge_base"))
        )
    if tool == "conversation_create":
        conversation = data.get("id") or data.get("conversation_id")
        return isinstance(conversation, str) and bool(conversation)
    if tool == "conversation_add_message":
        return _text(data.get("message_id"))
    if tool == "artifact_put":
        return _text(data.get("artifact_id"))
    return True


def _rows(value: Any) -> bool:
    """No rows (missing or null), or a list of objects."""
    return value is None or (isinstance(value, list) and all(isinstance(row, dict) for row in value))


def _text(value: Any) -> bool:
    return value is None or isinstance(value, str)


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
        structured = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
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

    A cassette that cannot be read or written, or holds something that is not an entry (a line
    torn by an interrupted append, part of a UTF-8 character), raises
    :class:`~rta.memory.errors.StorageFailed` with a fixed message, raised outside the except
    block: the file system's error names the path, and with it the run and agent ids, which may
    hold anything, and a decoding error holds the text or bytes it could not read."""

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
    ) -> None:
        """Record one invocation's outcome: ``response``, ``error`` (with ``sent``: whether its last
        attempt left the gateway, so a write's outcome is in doubt) or ``skipped``."""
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
        line = json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n"
        guarded_io(lambda: self._write(line), "a cassette could not be written")
        self._answers[(entry["key"], ordinal)] = entry

    def _write(self, line: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)

    def take(self, tool: str, args: Mapping[str, Any], ordinal: int) -> dict[str, Any]:
        entry = self._answers.get((cassette_key(tool, args), ordinal))
        if entry is None:
            raise CassetteMiss(f"no recorded answer for {tool} (call {ordinal + 1} with these arguments)")
        return entry


def _read_entries(path: Path) -> dict[tuple[str, int], dict[str, Any]] | None:
    """The entries of the cassette at ``path`` by key and ordinal (none if there is no file), or
    None if it holds anything else. Raises ``OSError`` if it cannot be read."""
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
    except UnicodeDecodeError:  # not an OSError; it holds the bytes it could not decode
        return None
    answers: dict[tuple[str, int], dict[str, Any]] = {}
    # Lines end at "\n" only: a recorded string may hold U+2028 or U+0085, which json.dumps leaves
    # as they are (ensure_ascii=False) and str.splitlines would split at.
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
        return entry["response"]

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
