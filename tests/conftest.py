from __future__ import annotations

import os

import pytest

# Every variable the settings read; tests start from a clean slate so the developer's real
# secrets file or shell never leaks into a test.
SETTINGS_ENV = (
    "RTA_ENV_FILE",
    "RTA_MEKO_MODE",
    "MEKO_API_KEY",
    "RTA_MEKO_MCP_URL",
    "RTA_DATAPACK_SIGNALS",
    "RTA_DATAPACK_PATTERNS",
    "RTA_LEDGER_FILE",
    "RTA_CASSETTE_DIR",
)

# The developer's own values, for live tests only (they restore them on purpose).
REAL_SETTINGS_ENV = {name: value for name, value in os.environ.items() if name.upper() in SETTINGS_ENV}


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # Settings are case-insensitive, so on Linux `rta_meko_mode` would count too: remove every
    # spelling, not just the upper-case one.
    for name in list(os.environ):
        if name.upper() in SETTINGS_ENV:
            monkeypatch.delenv(name, raising=False)
    # No ./.env and no real secrets file: point both at an empty temporary directory.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RTA_ENV_FILE", str(tmp_path / "no-secrets.env"))
    # Never touch the developer's real quota ledger.
    monkeypatch.setenv("RTA_LEDGER_FILE", str(tmp_path / "ledger" / "meko-ledger.jsonl"))


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Live tests spend paid quota: they run only when selected by name (``-m live``), never
    with a plain ``pytest``."""
    expression = config.getoption("markexpr") or ""
    if "live" in expression and "not live" not in expression:
        return
    skip = pytest.mark.skip(reason="spends Meko quota; run with -m live")
    for item in items:
        if item.get_closest_marker("live") is not None:
            item.add_marker(skip)
