"""Small helper for the Meko research spikes.

- Loads MEKO_API_KEY from the local secrets file (never prints, logs or writes it).
- Talks to the Meko MCP server (streamable HTTP) and the Datapack REST API.
- Throttles calls (Meko: 60 req/min per key, burst 10).
- Records every metered call in out/ledger.jsonl and refuses calls past the
  research budget, so free-tier one-time quotas are not burned by accident.

Usage:
    async with MekoMCP(client_name="login-agent") as m:
        res = await m.call("memory_search", {"query": "...", "datapack_id": dp})
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

MCP_URL = "https://mcp.mekodata.ai/mcp"
REST_BASE = "https://api.mekodata.ai/api/v1"
USER_AGENT = "rta-research/0.1"
SECRETS_FILE = Path(os.environ.get(
    "MEKO_ENV_FILE", Path.home() / ".secrets" / "remember-the-attacker.env"))

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
LEDGER = OUT / "ledger.jsonl"
STATE = OUT / "state.json"  # ids of datapacks / conversations created by the spikes

# Research budget (hard caps). Free-tier quotas are one-time and never reset.
BUDGET = {
    "context_search": 60,
    "memory_search": 60,
    "knowledgebase_search": 30,
    "conversation_turn": 40,     # conversation_add_message
    "memory_add": 200,
    "kb_upload": 5,              # knowledgebase_upload_document + REST upload-url
    "datapack_create": 3,
}
TOOL_TO_BUCKET = {
    "context_search": "context_search",
    "memory_search": "memory_search",
    "knowledgebase_search": "knowledgebase_search",
    "conversation_add_message": "conversation_turn",
    "memory_add": "memory_add",
    "knowledgebase_upload_document": "kb_upload",
    "datapack_create": "datapack_create",
}

_MIN_INTERVAL = 1.1  # seconds between requests -> < 60/min
_last_call = 0.0


def _load_key() -> str:
    for line in SECRETS_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("MEKO_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError(f"MEKO_API_KEY not found in {SECRETS_FILE}")


_KEY = _load_key()


def redact(text: Any) -> Any:
    """Remove the API key from any string (defensive; Meko never echoes it)."""
    if isinstance(text, str):
        return text.replace(_KEY, "<REDACTED>")
    return text


def _throttle_sync() -> None:
    global _last_call
    wait = _MIN_INTERVAL - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


async def _throttle() -> None:
    global _last_call
    wait = _MIN_INTERVAL - (time.monotonic() - _last_call)
    if wait > 0:
        await asyncio.sleep(wait)
    _last_call = time.monotonic()


# ---------------------------------------------------------------- ledger
def usage() -> dict[str, int]:
    counts = {k: 0 for k in BUDGET}
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            b = rec.get("bucket")
            # a failed datapack create creates nothing; everything else counts even on error
            if b == "datapack_create" and not rec.get("ok"):
                continue
            if b in counts:
                counts[b] += 1
    return counts


def _check_budget(bucket: str | None) -> None:
    if bucket and usage()[bucket] >= BUDGET[bucket]:
        raise RuntimeError(f"research budget exhausted for {bucket} ({BUDGET[bucket]})")


def _log(kind: str, name: str, bucket: str | None, ms: float, ok: bool, note: str = "") -> None:
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "name": name,
           "bucket": bucket, "ms": round(ms, 1), "ok": ok, "note": redact(note)[:300]}
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def latencies() -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec.get("ok"):
                out.setdefault(rec["name"], []).append(rec["ms"])
    return out


# ---------------------------------------------------------------- state
def load_state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def save_state(**kv: Any) -> dict:
    st = load_state()
    st.update(kv)
    STATE.write_text(json.dumps(st, indent=2), encoding="utf-8")
    return st


PII_KEYS = {"user_email", "user_name", "datapack_owner_email_id", "datapack_owner_name",
            "owner_email", "owner_name", "email", "user_id", "owner_id", "owner_user_id"}


def scrub(obj: Any) -> Any:
    """Drop account identifiers (owner name/email, account user id) that Meko returns."""
    if isinstance(obj, dict):
        return {k: ("<scrubbed>" if (k in PII_KEYS or "email" in k or k.endswith("by_name"))
                    else scrub(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    return obj


def dump(name: str, obj: Any) -> Path:
    """Write a result to out/<name>.json (key-redacted, PII-scrubbed)."""
    p = OUT / f"{name}.json"
    p.write_text(redact(json.dumps(scrub(obj), indent=2, ensure_ascii=False, default=str)), encoding="utf-8")
    return p


# ---------------------------------------------------------------- REST
def rest(method: str, path: str, *, bucket: str | None = None, **kw: Any) -> tuple[int, Any]:
    """Call the Datapack REST API. Returns (status, parsed json or text)."""
    _check_budget(bucket)
    _throttle_sync()
    headers = {"Authorization": f"Bearer {_KEY}", "User-Agent": USER_AGENT}
    headers.update(kw.pop("headers", {}))
    t0 = time.perf_counter()
    r = httpx.request(method, REST_BASE + path, headers=headers, timeout=60, **kw)
    ms = (time.perf_counter() - t0) * 1000
    try:
        body = r.json()
    except ValueError:
        body = redact(r.text)
    route = re.sub(r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}", "{id}",
                   path.split("?")[0])
    _log("rest", f"{method} {route}", bucket, ms, r.status_code < 400,
         "" if r.status_code < 400 else str(body))
    return r.status_code, body


# ---------------------------------------------------------------- MCP
class MekoError(RuntimeError):
    pass


class MekoMCP:
    """One MCP session. client_name is sent as MCP clientInfo.name."""

    def __init__(self, client_name: str = "rta-research", version: str = "0.1"):
        self.client_name = client_name
        self.version = version
        self.last_ms = 0.0

    async def __aenter__(self) -> "MekoMCP":
        self._http = create_mcp_http_client(headers={
            "Authorization": f"Bearer {_KEY}",
            "User-Agent": f"{USER_AGENT} ({self.client_name})",
        })
        self._stack = [self._http]
        await self._http.__aenter__()
        self._streams_cm = streamable_http_client(MCP_URL, http_client=self._http)
        streams = await self._streams_cm.__aenter__()
        self._session_cm = ClientSession(
            streams[0], streams[1],
            client_info=types.Implementation(name=self.client_name, version=self.version))
        self.session = await self._session_cm.__aenter__()
        await _throttle()
        t0 = time.perf_counter()
        self.init_result = await self.session.initialize()
        _log("mcp", "initialize", None, (time.perf_counter() - t0) * 1000, True)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._session_cm.__aexit__(*exc)
        await self._streams_cm.__aexit__(*exc)
        await self._http.__aexit__(*exc)

    async def list_tools(self) -> list[dict]:
        await _throttle()
        tools: list[dict] = []
        cursor = None
        while True:
            params = types.PaginatedRequestParams(cursor=cursor) if cursor else None
            res = await self.session.list_tools(params=params)
            tools += [t.model_dump(mode="json", exclude_none=True) for t in res.tools]
            cursor = getattr(res, "next_cursor", None) or getattr(res, "nextCursor", None)
            if not cursor:
                return tools

    async def call(self, tool: str, args: dict | None = None, *, raise_on_error: bool = True) -> Any:
        bucket = TOOL_TO_BUCKET.get(tool)
        _check_budget(bucket)
        await _throttle()
        t0 = time.perf_counter()
        try:
            res = await self.session.call_tool(tool, args or {})
        except Exception as e:  # transport / protocol error
            self.last_ms = (time.perf_counter() - t0) * 1000
            _log("mcp", tool, bucket, self.last_ms, False, repr(e))
            raise
        self.last_ms = (time.perf_counter() - t0) * 1000
        content = getattr(res, "content", []) or []
        text = "".join(getattr(c, "text", "") for c in content)
        structured = getattr(res, "structured_content", None) or getattr(res, "structuredContent", None)
        is_err = bool(getattr(res, "is_error", False) or getattr(res, "isError", False))
        if structured is not None:
            data = structured
        else:
            try:
                data = json.loads(text)
            except ValueError:
                data = text
        # Meko wraps many results as {"result": "<json string>"}; unwrap it.
        if isinstance(data, dict) and set(data) == {"result"} and isinstance(data["result"], str):
            try:
                data = json.loads(data["result"])
            except ValueError:
                data = data["result"]
        # Meko reports many tool errors in-band ({"error": ...}) with isError=false.
        if isinstance(data, dict) and data.get("error") and not data.get("results"):
            is_err = True
            text = json.dumps(data)
        _log("mcp", tool, bucket, self.last_ms, not is_err, text if is_err else "")
        if is_err and raise_on_error:
            raise MekoError(f"{tool} failed: {redact(text)[:800]}")
        return data


def run(coro):  # convenience for scripts
    return asyncio.run(coro)


def p(obj: Any, limit: int = 4000) -> None:
    s = redact(json.dumps(scrub(obj), indent=2, ensure_ascii=False, default=str))
    print(s if len(s) <= limit else s[:limit] + f"\n... [{len(s) - limit} more chars]")


async def ensure_conversation(m: MekoMCP, key: str, datapack_id: str, agent_id: str | None,
                              title: str, metadata: dict | None = None) -> str:
    """Create a conversation once and remember its id in out/state.json under `key`."""
    st = load_state()
    if st.get(key):
        return st[key]
    args = {"datapack_id": datapack_id, "title": title}
    if agent_id:
        args["agent_id"] = agent_id
    if metadata:
        args["metadata"] = json.dumps(metadata)
    res = await m.call("conversation_create", args)
    cid = res.get("conversation_id") or res.get("id") if isinstance(res, dict) else None
    if not cid:
        raise MekoError(f"conversation_create returned no id: {res}")
    save_state(**{key: cid, key + "_create_response": res})
    return cid
