"""FakeMeko behind a real MCP server on this machine's loopback address, so that a test can run the code of a
live run whole: the live settings, a connection of each process's own, HTTP, sessions and Meko's answers in
their wire form. Nothing leaves the machine, and the API key is made up."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from uuid import uuid4

import uvicorn
from mcp import types
from mcp.server.lowlevel import Server

from rta.memory import FakeMeko, MekoError

HOST, KEY = "127.0.0.1", "local-test-key"


class LocalMeko:
    """``ports``: where the calls came from. ``before`` is called with each tool."""

    def __init__(self, store: FakeMeko, before: Callable[[str], None] | None = None) -> None:
        self.store, self.before = store, before
        self.keys: set[str | None] = set()
        self.ports: set[int] = set()
        app = Server("local-meko", on_call_tool=self._call).streamable_http_app()
        self.socket = socket.create_server((HOST, 0))
        self.url = f"http://{HOST}:{self.socket.getsockname()[1]}/mcp"
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="on"))
        self.thread = threading.Thread(target=self.server.run, args=([self.socket],), daemon=True)

    async def _call(self, context: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        self.keys.add(context.request.headers.get("authorization"))
        self.ports.add(context.request.client.port)
        if self.before is not None:
            self.before(params.name)
        try:
            answer = await self.store.call(params.name, params.arguments or {})
        except MekoError as exc:  # as Meko says it: inside an answer that is marked as good
            answer = {"error": exc.code or "INTERNAL"}
        text = json.dumps({"result": json.dumps(answer)})
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)])

    def stop(self) -> None:
        self.server.should_exit = self.server.force_exit = True
        self.thread.join(10)


@contextmanager
def local_meko(
    monkeypatch: Any, before: Callable[[str], None] | None = None, store: FakeMeko | None = None
) -> Iterator[LocalMeko]:
    """The server, and the settings of a live run that lead to it and nowhere else. ``store``: what it holds
    already."""
    meko = LocalMeko(FakeMeko() if store is None else store, before)
    meko.thread.start()
    while not meko.server.started:
        time.sleep(0.01)
    monkeypatch.setenv("RTA_MEKO_MCP_URL", meko.url)
    monkeypatch.setenv("MEKO_API_KEY", KEY)
    monkeypatch.setenv("RTA_DATAPACK_SIGNALS", str(uuid4()))
    monkeypatch.setenv("RTA_DATAPACK_PATTERNS", str(uuid4()))
    monkeypatch.setenv("RTA_MEKO_MODE", "live")
    try:
        yield meko
    finally:
        monkeypatch.setenv("RTA_MEKO_MODE", "fake")
        meko.stop()
