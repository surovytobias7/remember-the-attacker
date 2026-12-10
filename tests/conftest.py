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
    "RTA_DATABASE",
    "RTA_DATABASE_URL",
    "RTA_DATABASE_SCHEMA",
    "AMP_ADDRESS",
    "AMP_USER",
    "AMP_PASSWORD",
    "AMP_SSLMODE",
    "AMP_SSLROOTCERT",
)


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
