"""Transports: how the gateway reaches Meko (live MCP, recorded cassettes, replay).

Every transport takes a tool name and arguments and returns the decoded, unwrapped payload, or
raises a :class:`~rta.memory.errors.MekoError`. FakeMeko (``rta.memory.fake``) implements the
same interface without any network.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from rta.memory.errors import (
    BudgetExceeded,
    CassetteMiss,
    MekoError,
    MissingDatapack,
    TransportFailed,
    classify,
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
# Loggers that see raw MCP traffic at DEBUG (full requests and SSE messages, before scrubbing).
WIRE_LOGGERS = ("mcp", "httpx", "httpcore", "httpx2", "httpcore2")


class Transport(Protocol):
    spends_quota: bool

    async def call(self, tool: str, args: Mapping[str, Any]) -> Any: ...

    async def aclose(self) -> None: ...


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
    if isinstance(data, dict) and data.get("error") and not data.get("results"):
        is_error = True
    if is_error:
        raise classify(tool, data, text if isinstance(data, str) else json.dumps(data, default=str))
    return scrub(data, secrets)


class McpTransport:
    """Live calls over Meko's MCP endpoint (streamable HTTP). One session per transport, owned by
    one background task from opening to closing (AnyIO requires the task that enters the
    transport's contexts to exit them); calls from any task go through that session."""

    spends_quota = True

    def __init__(self, url: str, api_key: str, client_name: str, user_agent: str = "rta/0.1") -> None:
        self._url = url
        self._key = api_key
        self._client_name = client_name
        self._user_agent = user_agent
        self._session: Any = None
        self._owner: asyncio.Task[None] | None = None
        self._closing: asyncio.Event | None = None
        self._opening = asyncio.Lock()

    async def _open(self) -> None:
        async with self._opening:  # concurrent first calls share one session
            if self._session is not None:
                return
            quiet_wire_loggers()
            ready, closing = asyncio.Event(), asyncio.Event()
            failure: list[BaseException] = []
            self._closing = closing
            self._owner = asyncio.create_task(self._own_session(ready, closing, failure))
            await ready.wait()
            if failure:
                self._owner = None
                raise TransportFailed("connect", f"transport error ({type(failure[0]).__name__})") from None

    async def _own_session(
        self, ready: asyncio.Event, closing: asyncio.Event, failure: list[BaseException]
    ) -> None:
        from contextlib import AsyncExitStack

        from mcp import ClientSession, types
        from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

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
        if self._owner is not None and self._closing is not None:
            self._closing.set()
            await self._owner
            self._owner = None


def quiet_wire_loggers() -> None:
    """Keep the SDK's wire loggers at INFO or above: at DEBUG they log whole requests (agent
    turns) and responses (account identifiers) before the gateway can scrub them."""
    for name in WIRE_LOGGERS:
        logger = logging.getLogger(name)
        if logger.getEffectiveLevel() < logging.INFO:
            logger.setLevel(logging.INFO)


def _protocol_error(tool: str, exc: Exception) -> MekoError:
    error = getattr(exc, "error", None)
    if error is not None and hasattr(error, "message"):
        detail = {"error": {"code": getattr(error, "data", None)}}
        text = f"{getattr(error, 'message', '')} {getattr(error, 'data', '')}"
        return classify(tool, detail if isinstance(detail["error"]["code"], str) else {}, text)
    return TransportFailed(tool, f"transport error ({type(exc).__name__})")


# ----- cassettes ---------------------------------------------------------------------------------


def cassette_key(tool: str, args: Mapping[str, Any]) -> str:
    """The key of a call: the tool and its arguments in canonical JSON. The datapack is part of
    the arguments, so the same call against another datapack is another key."""
    canonical = json.dumps({"tool": tool, "args": args}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Cassette:
    """Recorded answers in a JSONL file, keyed by :func:`cassette_key`. The same call made twice
    gets its recorded answers in order, so a replayed run sees exactly what the live run saw."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._answers: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._next: dict[str, int] = defaultdict(int)
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    entry = json.loads(line)
                    self._answers[entry["key"]].append(entry)

    def append(
        self,
        tool: str,
        args: Mapping[str, Any],
        *,
        response: Any = None,
        error: MekoError | BudgetExceeded | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "key": cassette_key(tool, args),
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
            entry["error"] = {"type": type(error).__name__, "code": error.code, "message": str(error)}
        else:
            entry["response"] = scrub(response)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")
        self._answers[entry["key"]].append(entry)

    def take(self, tool: str, args: Mapping[str, Any]) -> dict[str, Any]:
        key = cassette_key(tool, args)
        index = self._next[key]
        answers = self._answers.get(key, [])
        if index >= len(answers):
            raise CassetteMiss(f"no recorded answer for {tool} (call {index + 1} with these arguments)")
        self._next[key] = index + 1
        return answers[index]


class RecordingTransport:
    """Live calls through ``inner``, each answer (or error) also written to a cassette."""

    def __init__(self, inner: Transport, cassette: Cassette) -> None:
        self.inner = inner
        self.cassette = cassette
        self.spends_quota = inner.spends_quota

    async def call(self, tool: str, args: Mapping[str, Any]) -> Any:
        try:
            response = await self.inner.call(tool, args)
        except MekoError as error:
            self.cassette.append(tool, args, error=error)
            raise
        self.cassette.append(tool, args, response=response)
        return scrub(response)

    def record_refusal(self, tool: str, args: Mapping[str, Any], refusal: BudgetExceeded) -> None:
        """Note a call the quota ledger refused, so a replay refuses it too."""
        self.cassette.append(tool, args, error=refusal)

    async def aclose(self) -> None:
        await self.inner.aclose()


class ReplayTransport:
    """Answers from a cassette; never touches the network or spends quota."""

    spends_quota = False

    def __init__(self, cassette: Cassette) -> None:
        self.cassette = cassette

    async def call(self, tool: str, args: Mapping[str, Any]) -> Any:
        require_datapack(tool, args)
        entry = self.cassette.take(tool, args)
        if "error" in entry:
            error = entry["error"]
            raise _rebuild(tool, error)
        return entry["response"]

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
