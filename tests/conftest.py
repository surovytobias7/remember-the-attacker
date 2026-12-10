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
    "RTA_DATABASE",
    "RTA_DATABASE_URL",
    "RTA_DATABASE_SCHEMA",
    "AMP_ADDRESS",
    "AMP_USER",
    "AMP_PASSWORD",
    "AMP_SSLMODE",
    "AMP_SSLROOTCERT",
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


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help="run the tests marked live: they call Meko and spend quota",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Live tests spend Meko quota: they run only with the explicit ``--live`` option. A marker
    expression alone never selects them, whatever it says (``-m live``, ``-m "not (live and
    slow)"``), so no selector can spend quota by accident."""
    if config.getoption("live"):
        return
    skip = pytest.mark.skip(reason="spends Meko quota; run with --live -m live")
    for item in items:
        if item.get_closest_marker("live") is not None:
            item.add_marker(skip)
