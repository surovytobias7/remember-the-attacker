"""Transports: how the gateway reaches Meko (live MCP, recorded cassettes, replay).

Every transport takes a tool name and arguments and returns the decoded, unwrapped payload, or
raises a :class:`~rta.memory.errors.MekoError`. FakeMeko (``rta.memory.fake``) implements the
same interface without any network.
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
    BudgetExceeded,
    CassetteMiss,
    MekoError,
    MissingDatapack,
    TransportFailed,
    classify,
    error_code,
)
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
# the tracebacks of parse errors at ERROR (``logger.exception``), all before scrubbing.
WIRE_LOGGERS = ("mcp", "httpx", "httpcore", "httpx2", "httpcore2")


class Transport(Protocol):
    spends_quota: bool

    async def call(self, tool: str, args: Mapping[str, Any]) -> Any: ...

    async def aclose(self) -> None: ...


class SlottedTransport(Transport, Protocol):
    """A transport that records or replays: each invocation gets an ordinal before it can suspend,
    so the same call made twice is matched by invocation order, not completion order."""

    def claim_slot(self, tool: str, args: Mapping[str, Any]) -> int: ...

    async def call(self, tool: str, args: Mapping[str, Any], *, slot: int | None = None) -> Any: ...

    def record_refusal(
        self, tool: str, args: Mapping[str, Any], refusal: BudgetExceeded, *, slot: int | None = None
    ) -> None: ...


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
    as ``{"error": ...}`` inside a result that MCP marks successful.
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
    return data


class McpTransport:
    """Live calls over Meko's MCP endpoint (streamable HTTP). One session per transport, owned by
    one background task from opening to closing (AnyIO requires the task that enters the
    transport's contexts to exit them); calls from any task go through that session. Opening is
    one shared task too, so a caller cancelled while the session opens does not start a second
    one, and :meth:`aclose` waits for an opening in progress before closing it."""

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
        ready, closing = asyncio.Event(), asyncio.Event()
        failure: list[BaseException] = []
        self._closing = closing
        self._owner = asyncio.create_task(self._own_session(ready, closing, failure))
        await ready.wait()
        if failure or self._session is None:
            await self._owner
            self._owner = None
            name = type(failure[0]).__name__ if failure else "closed"
            raise TransportFailed("connect", f"transport error ({name})") from None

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
        except Exception as exc:  # reported by type only: the error may quote the request
            failure.append(exc)
        finally:
            self._session = None
            ready.set()

    async def call(self, tool: str, args: Mapping[str, Any]) -> Any:
        require_datapack(tool, args)
        if self._session is None:
            await self._open()
        try:
            result = await self._session.call_tool(tool, dict(args))
        except Exception as exc:
            # A JSON-RPC error may carry a quota or rate-limit code; anything else is reported by
            # type only, because the error may quote the request.
            raise _protocol_error(tool, exc) from None
        content = getattr(result, "content", None) or []
        text = "".join(getattr(part, "text", "") for part in content)
        structured = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
        is_error = bool(getattr(result, "is_error", False) or getattr(result, "isError", False))
        return decode(tool, text, structured, is_error, secrets=(self._key,))

    async def aclose(self) -> None:
        opening = self._opening
        if opening is not None and not opening.done():
            with contextlib.suppress(Exception):
                await asyncio.shield(opening)
        if self._owner is not None and self._closing is not None:
            self._closing.set()
            await self._owner
            self._owner = None


def _retrieve(task: asyncio.Future[None]) -> None:
    # A failed opening nobody awaits any more must not be reported as "never retrieved".
    if not task.cancelled():
        task.exception()


class _WithheldWireRecord(logging.Handler):
    """Passes on a wire logger's records as fixed text: the original message and traceback can
    quote requests, responses, account identifiers or the API key."""

    def emit(self, record: logging.LogRecord) -> None:
        safe = logging.LogRecord(
            record.name,
            record.levelno,
            record.pathname,
            record.lineno,
            "%s message withheld: it may quote MCP traffic",
            (record.levelname,),
            None,
        )
        logging.getLogger().handle(safe)


def guard_wire_loggers() -> None:
    """Keep the SDK's wire loggers at INFO or above (at DEBUG they log whole requests and
    responses), and pass their records on without message or traceback: parse errors log the
    raw response body with ``logger.exception``. Their records reach the application's handlers
    only through this guard, which replaces their text."""
    for name in WIRE_LOGGERS:
        logger = logging.getLogger(name)
        if logger.getEffectiveLevel() < logging.INFO:
            logger.setLevel(logging.INFO)
        if not any(isinstance(handler, _WithheldWireRecord) for handler in logger.handlers):
            logger.addHandler(_WithheldWireRecord())
        logger.propagate = False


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


def cassette_key(tool: str, args: Mapping[str, Any]) -> str:
    """The key of a call: the tool and its arguments in canonical JSON. The datapack is part of
    the arguments, so the same call against another datapack is another key."""
    canonical = json.dumps({"tool": tool, "args": args}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Cassette:
    """Recorded answers in a JSONL file, keyed by :func:`cassette_key` and an ordinal: the n-th
    invocation of the same call gets the n-th answer, whatever order the answers arrived in, so a
    replayed run sees exactly what the live run saw."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._answers: dict[tuple[str, int], dict[str, Any]] = {}
        self._issued: dict[str, int] = defaultdict(int)
        if path.exists():
            seen: dict[str, int] = defaultdict(int)
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    entry = json.loads(line)
                    ordinal = entry.get("ordinal", seen[entry["key"]])
                    seen[entry["key"]] += 1
                    self._answers[(entry["key"], int(ordinal))] = entry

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
        error: MekoError | BudgetExceeded | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "key": cassette_key(tool, args),
            "ordinal": ordinal,
            "tool": tool,
            "datapack_id": args.get("datapack_id"),
        }
        if isinstance(error, BudgetExceeded):
            # The ledger refused the call before it was sent. Recorded so the replay degrades at the
            # same call instead of missing the answers the live run never got.
            entry["error"] = {
                "type": "BudgetExceeded",
                "bucket": error.bucket,
                "scope": error.scope,
                "cap": error.cap,
            }
        elif error is not None:
            # Errors carry fixed text and a known code only (errors.classify), never server text.
            entry["error"] = {"type": type(error).__name__, "code": error.code, "message": str(error)}
        else:
            entry["response"] = scrub(response)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        self._answers[(entry["key"], ordinal)] = entry

    def take(self, tool: str, args: Mapping[str, Any], ordinal: int) -> dict[str, Any]:
        entry = self._answers.get((cassette_key(tool, args), ordinal))
        if entry is None:
            raise CassetteMiss(f"no recorded answer for {tool} (call {ordinal + 1} with these arguments)")
        return entry


class RecordingTransport:
    """Live calls through ``inner``, each answer (or error) also written to a cassette."""

    def __init__(self, inner: Transport, cassette: Cassette) -> None:
        self.inner = inner
        self.cassette = cassette
        self.spends_quota = inner.spends_quota

    def claim_slot(self, tool: str, args: Mapping[str, Any]) -> int:
        return self.cassette.claim(tool, args)

    async def call(self, tool: str, args: Mapping[str, Any], *, slot: int | None = None) -> Any:
        ordinal = self.cassette.claim(tool, args) if slot is None else slot
        try:
            response = await self.inner.call(tool, args)
        except MekoError as error:
            self.cassette.append(tool, args, ordinal, error=error)
            raise
        self.cassette.append(tool, args, ordinal, response=response)
        return scrub(response)

    def record_refusal(
        self, tool: str, args: Mapping[str, Any], refusal: BudgetExceeded, *, slot: int | None = None
    ) -> None:
        """Note a call the quota ledger refused, so a replay refuses it too."""
        ordinal = self.cassette.claim(tool, args) if slot is None else slot
        self.cassette.append(tool, args, ordinal, error=refusal)

    async def aclose(self) -> None:
        await self.inner.aclose()


class ReplayTransport:
    """Answers from a cassette; never touches the network or spends quota."""

    spends_quota = False

    def __init__(self, cassette: Cassette) -> None:
        self.cassette = cassette

    def claim_slot(self, tool: str, args: Mapping[str, Any]) -> int:
        return self.cassette.claim(tool, args)

    async def call(self, tool: str, args: Mapping[str, Any], *, slot: int | None = None) -> Any:
        require_datapack(tool, args)
        ordinal = self.cassette.claim(tool, args) if slot is None else slot
        entry = self.cassette.take(tool, args, ordinal)
        if "error" in entry:
            raise _rebuild(tool, entry["error"])
        return entry["response"]

    def record_refusal(
        self, tool: str, args: Mapping[str, Any], refusal: BudgetExceeded, *, slot: int | None = None
    ) -> None:
        return None

    async def aclose(self) -> None:
        return None


def _rebuild(tool: str, error: Mapping[str, Any]) -> MekoError | BudgetExceeded:
    from rta.memory import errors

    if error.get("type") == "BudgetExceeded":
        return BudgetExceeded(str(error.get("bucket")), str(error.get("scope")), int(error.get("cap", 0)))
    kind = getattr(errors, str(error.get("type")), MekoError)
    if not (isinstance(kind, type) and issubclass(kind, MekoError)):
        kind = MekoError
    message = str(error.get("message", ""))
    prefix = f"{tool} failed: "
    return kind(tool, message.removeprefix(prefix), error.get("code"))
