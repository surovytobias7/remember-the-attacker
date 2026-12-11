"""``rta config``: which settings are present, never their values."""

from __future__ import annotations

import argparse
from pathlib import Path
from urllib.parse import urlsplit

from rta.commands import settings_or_report
from rta.config import DEFAULT_MCP_URL, DatabaseTarget, secrets_file


def register(commands: argparse._SubParsersAction) -> None:
    commands.add_parser("config", help="show which settings are present (never their values)").set_defaults(
        handler=_config
    )


def _url_summary(url: str) -> str:
    """Scheme and host only: a custom URL could carry a token in its path or query.

    Settings already rejected URLs without a scheme and host."""
    parts = urlsplit(url)
    hostname = parts.hostname or ""
    # An IPv6 literal needs its brackets back, or it reads as host:port.
    host = f"{parts.scheme}://{f'[{hostname}]' if ':' in hostname else hostname}"
    return host if url == DEFAULT_MCP_URL else f"{host} (custom)"


def _config(_: argparse.Namespace) -> int:
    """Report which settings are present. Values of secrets are never printed."""
    settings = settings_or_report()
    if settings is None:
        return 2

    def short(value: object | None) -> str:
        return f"{str(value)[:8]}..." if value is not None else "missing"

    rows = [
        ("Meko mode", settings.meko_mode.value),
        ("Secrets file", "found" if secrets_file().is_file() else "not found"),
        ("./.env", "found" if Path(".env").is_file() else "not found"),
        ("MEKO_API_KEY", "set" if settings.meko_api_key is not None else "missing"),
        ("RTA_DATAPACK_SIGNALS", short(settings.datapack_signals)),
        ("RTA_DATAPACK_PATTERNS", short(settings.datapack_patterns)),
        ("Meko MCP URL", _url_summary(settings.meko_mcp_url)),
        ("Database", settings.database.value),
        ("Database schema", settings.database_schema),
    ]
    if settings.database is DatabaseTarget.URL:
        rows.append(("RTA_DATABASE_URL", "set" if settings.database_url is not None else "missing"))
    else:
        rows.append(("AMP_ADDRESS", "set" if settings.amp_address is not None else "missing"))
        rows.append(("AMP_PASSWORD", "set" if settings.amp_password is not None else "missing"))
    width = max(len(name) for name, _ in rows)
    for name, value in rows:
        print(f"{name:<{width}}  {value}")
    missing = settings.missing_for_mode()
    if missing:
        print(f"Mode '{settings.meko_mode.value}' needs: {', '.join(missing)}")
        return 2
    return 0
