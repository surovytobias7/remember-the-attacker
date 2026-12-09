"""Small helper for the Meko research spikes.

- Loads MEKO_API_KEY from the local secrets file (never prints, logs or writes it).
- Talks to the Meko MCP server (streamable HTTP) and the Datapack REST API.
- Throttles calls (Meko: 60 req/min per key, burst 10).
- Records every metered call in out/.ledger.local.jsonl *before* sending it and refuses
  calls past the research budget, so free-tier one-time quotas are not burned by
  accident.
- Refuses to make any live call unless RTA_SPIKES_LIVE=1 is set.

Run one script at a time: throttling and the budget ledger are per process.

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
# Budget ledger for your own runs (gitignored). out/ledger_snapshot.jsonl is the research run.
LEDGER = OUT / ".ledger.local.jsonl"
LEDGER_SNAPSHOT = OUT / "ledger_snapshot.jsonl"
# Runtime state (ids created by your own runs). Gitignored: it belongs to one Meko account.
# out/state_snapshot.json is the committed, scrubbed record of the original research run.
STATE = OUT / ".state.local.json"

# Research budget (hard caps). Free-tier quotas are one-time and never reset; the account has
# been on Standard (monthly reset) since 2026-12-09, but these research caps stay as safety limits.
BUDGET = {
    "context_search": 60,
    "memory_search": 60,
    "knowledgebase_search": 30,
    "conversation_turn": 40,     # conversation_add_message
    "memory_add": 450,           # cap; used so far: 10 in phase 1 + 181 (test_11 noise-v1); noise-v2 needs 185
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
    "selflearning_verify": "context_search",  # replays a search, so it is metered as one
}

_MIN_INTERVAL = 1.1  # seconds between requests -> < 60/min
_last_call = 0.0


def _require_live() -> None:
    if os.environ.get("RTA_SPIKES_LIVE") != "1":
        raise SystemExit("Refusing to call Meko: these spikes spend one-time free-tier quota. "
                         "Set RTA_SPIKES_LIVE=1 to run them on purpose.")


_KEY: str | None = None


def _key() -> str:
    """Load the API key on first live use (so offline tools like ledger_report work)."""
    global _KEY
    if _KEY is None:
        _require_live()
        if not SECRETS_FILE.exists():
            raise SystemExit(f"Secrets file not found: {SECRETS_FILE}")
        for line in SECRETS_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith("MEKO_API_KEY="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'").strip()
                if value:
                    _KEY = value
                    break
        if not _KEY:
            raise SystemExit(f"MEKO_API_KEY missing or empty in {SECRETS_FILE}")
    return _KEY


def redact(text: Any) -> Any:
    """Remove the API key from any string (defensive; Meko never echoes it)."""
    if isinstance(text, str) and _KEY:
        return text.replace(_KEY, "<REDACTED>")
    return text


def _reserve_slot() -> float:
    """Claim the next send slot and return how long to wait for it.

    Claiming happens without awaiting, so concurrent coroutines in one process get
    distinct slots instead of waking together.
    """
    global _last_call
    now = time.monotonic()
    slot = max(now, _last_call + _MIN_INTERVAL)
    _last_call = slot
    return slot - now


def _throttle_sync() -> None:
    time.sleep(_reserve_slot())


async def _throttle() -> None:
    await asyncio.sleep(_reserve_slot())


# ---------------------------------------------------------------- ledger
def usage(ledger: Path = LEDGER) -> dict[str, int]:
    """Count metered attempts. Every attempt counts, whatever its outcome, to stay safe."""
    counts = {k: 0 for k in BUDGET}
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            b = json.loads(line).get("bucket")
            if b in counts:
                counts[b] += 1
    return counts


def _reserve_budget(kind: str, name: str, bucket: str | None) -> None:
    """Check the cap and record the attempt before the request is sent."""
    if not bucket:
        return
    if usage()[bucket] >= BUDGET[bucket]:
        raise RuntimeError(f"research budget exhausted for {bucket} ({BUDGET[bucket]})")
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "name": name,
           "bucket": bucket, "attempt": True}
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def _log(kind: str, name: str, bucket: str | None, ms: float, ok: bool, note: str = "") -> None:
    """Record a call's outcome. Metered calls were already counted by _reserve_budget."""
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "name": name,
           "metered_as": bucket, "ms": round(ms, 1), "ok": ok, "note": redact(_scrub_text(note))[:300]}
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def latencies(ledger: Path = LEDGER) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec.get("ok"):
                out.setdefault(rec["name"], []).append(rec["ms"])
    return out


# ---------------------------------------------------------------- state
def load_state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def require(st: dict, key: str, made_by: str) -> Any:
    if not st.get(key):
        raise SystemExit(f"Missing '{key}' in {STATE.name}; run {made_by} first.")
    return st[key]


def fill_ids(obj: Any, st: dict) -> Any:
    """Replace "<mem_...>" placeholders with memory ids that test_03 saved in the local state."""
    if isinstance(obj, dict):
        return {k: fill_ids(v, st) for k, v in obj.items()}
    if isinstance(obj, list):
        return [fill_ids(v, st) for v in obj]
    if isinstance(obj, str) and re.fullmatch(r"<mem_[a-z_]+>", obj):
        return require(st, obj[1:-1], "test_03_memory_add.py")
    return obj


def save_state(**kv: Any) -> dict:
    """Store raw values locally (the file is gitignored); scrubbing happens on publication."""
    st = load_state()
    st.update(kv)
    scrub(kv)  # learn account ids so later public output hides them
    if _ACCOUNT_IDS:
        st["_account_ids"] = sorted(_ACCOUNT_IDS)  # local only; used to scrub ids from output
    STATE.write_text(json.dumps(st, indent=2), encoding="utf-8")
    return st


PII_KEYS = {"user_email", "user_name", "datapack_owner_email_id", "datapack_owner_name",
            "owner_email", "owner_name", "email"}
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Account user ids seen in responses; also replaced wherever they appear inside strings
# (e.g. knowledge-base S3 object keys start with the user id).
_ACCOUNT_IDS: set[str] = set(load_state().get("_account_ids", []))


def _is_pii_key(k: str) -> bool:
    k = k.lower()
    return (k in PII_KEYS or k.endswith("_email") or k.endswith("_email_id")
            or k.endswith("by_name") or k.endswith("user_id") or k == "owner_id")


def scrub(obj: Any) -> Any:
    """Replace account identifiers (owner name/email, account user ids) that Meko returns."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(k, str) and _is_pii_key(k):
                if isinstance(v, str) and _UUID.match(v):
                    _ACCOUNT_IDS.add(v)
                out[k] = "<scrubbed>"
            else:
                out[k] = scrub(v)
        return out
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    if isinstance(obj, str):
        for uid in _ACCOUNT_IDS:
            obj = obj.replace(uid, "<scrubbed-user-id>")
    return obj


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NAME_FIELD = re.compile(
    r"""(["']?(?:user_name|owner_name|datapack_owner_name)["']?\s*[:=]\s*)(["'])[^"']*(["'])""")


# Quotes may arrive escaped (\") when a JSON string is embedded in an error message.
_SECRET_FIELD = re.compile(r"""((?:\\?["'])?\w*password(?:\\?["'])?\s*[:=]\s*)((?:\\?["'])?)[^"'\\,\s}]+""", re.I)
_DB_HOST = re.compile(r"[\w-]+\.db\.mekodata\.ai|[\w.-]+\.ts\.net", re.I)
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?(?!\.?\d)")


def _scrub_text(text: str) -> str:
    """Scrub free text such as error messages, where PII or secrets arrive inside a string."""
    text = scrub(text)
    text = _EMAIL.sub("<scrubbed-email>", text)
    text = _NAME_FIELD.sub(r"\g<1>\g<2><scrubbed>\g<3>", text)
    text = _SECRET_FIELD.sub(r"\g<1>\g<2><scrubbed>", text)
    text = _DB_HOST.sub("<scrubbed-host>", text)
    return _IPV4.sub("<scrubbed-ip>", text)


def _public_text(obj: Any) -> str:
    scrubbed = scrub(obj)
    scrubbed = scrub(scrubbed)  # second pass: ids learned late in the first pass
    return redact(json.dumps(scrubbed, indent=2, ensure_ascii=False, default=str))


def dump(name: str, obj: Any) -> Path:
    """Write a result to out/<name>.json (key-redacted, PII-scrubbed)."""
    p = OUT / f"{name}.json"
    p.write_text(_public_text(obj), encoding="utf-8")
    return p


# ---------------------------------------------------------------- REST
def rest(method: str, path: str, *, bucket: str | None = None, **kw: Any) -> tuple[int, Any]:
    """Call the Datapack REST API. Returns (status, parsed json or text)."""
    route = re.sub(r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}", "{id}",
                   path.split("?")[0])
    headers = {"Authorization": f"Bearer {_key()}", "User-Agent": USER_AGENT}
    _reserve_budget("rest", f"{method} {route}", bucket)
    _throttle_sync()
    headers.update(kw.pop("headers", {}))
    t0 = time.perf_counter()
    r = httpx.request(method, REST_BASE + path, headers=headers, timeout=60, **kw)
    ms = (time.perf_counter() - t0) * 1000
    try:
        body = r.json()
    except ValueError:
        body = redact(r.text)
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
            "Authorization": f"Bearer {_key()}",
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
        _reserve_budget("mcp", tool, bucket)
        await _throttle()
        t0 = time.perf_counter()
        try:
            res = await self.session.call_tool(tool, args or {})
        except Exception as e:  # transport / protocol error
            self.last_ms = (time.perf_counter() - t0) * 1000
            _log("mcp", tool, bucket, self.last_ms, False,
                 "transport_error" if tool.startswith("amp_") else repr(e))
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
        note = text if is_err else ""
        if is_err and tool.startswith("amp_"):
            # AMP errors can carry passwords, hosts and IPs: log only the machine code
            code = data.get("error") if isinstance(data, dict) else None
            note = code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_]{1,60}", code) else "amp_error"
        _log("mcp", tool, bucket, self.last_ms, not is_err, note)
        if is_err and raise_on_error:
            raise MekoError(f"{tool} failed: {redact(text)[:800]}")
        return data


def run(coro):  # convenience for scripts
    return asyncio.run(coro)


def p(obj: Any, limit: int = 4000) -> None:
    s = _public_text(obj)
    print(s if len(s) <= limit else s[:limit] + f"\n... [{len(s) - limit} more chars]")


async def ensure_conversation(m: MekoMCP, key: str, datapack_id: str, agent_id: str | None,
                              title: str, metadata: dict | None = None) -> str:
    """Create a conversation once and remember its id in the local state under `key`."""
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
