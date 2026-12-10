"""Command-line entry point: ``rta`` or ``python -m rta``."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import ValidationError

from rta import __version__
from rta.config import DEFAULT_MCP_URL, Settings, env_files, load_settings, secrets_file
from rta.memory.errors import LedgerCorrupt
from rta.memory.ledger import MONTHLY_CAPS, QuotaLedger


def _url_summary(url: str) -> str:
    """Scheme and host only: a custom URL could carry a token in its path or query.

    Settings already rejected URLs without a scheme and host."""
    parts = urlsplit(url)
    hostname = parts.hostname or ""
    # An IPv6 literal needs its brackets back, or it reads as host:port.
    host = f"{parts.scheme}://{f'[{hostname}]' if ':' in hostname else hostname}"
    return host if url == DEFAULT_MCP_URL else f"{host} (custom)"


def _load() -> Settings | int:
    """Settings, or the exit code after reporting why they could not be loaded."""
    try:
        return load_settings()
    except ValidationError as exc:
        # Report only the setting names. exc.errors() still holds the input values (a secret,
        # possibly), so nothing but each error's ``loc`` may be printed.
        names = sorted({str(err["loc"][0]) for err in exc.errors() if err.get("loc")})
        print(f"Invalid settings: {', '.join(names) if names else 'see the settings files'}")
        return 2
    except (OSError, UnicodeDecodeError):
        files = ", ".join(str(path) for path in env_files() if path.exists())
        print(f"Could not read a settings file ({files}); it must be readable UTF-8 text.")
        return 2


def _config(_: argparse.Namespace) -> int:
    """Report which settings are present. Values of secrets are never printed."""
    settings = _load()
    if isinstance(settings, int):
        return settings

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
    ]
    width = max(len(name) for name, _ in rows)
    for name, value in rows:
        print(f"{name:<{width}}  {value}")
    missing = settings.missing_for_mode()
    if missing:
        print(f"Mode '{settings.meko_mode.value}' needs: {', '.join(missing)}")
        return 2
    return 0


def _usage(_: argparse.Namespace) -> int:
    """Meko quota used this month according to the ledger, against the budgeted caps."""
    settings = _load()
    if isinstance(settings, int):
        return settings
    ledger = QuotaLedger(settings.ledger_file)
    print(f"Ledger: {settings.ledger_file}{'' if settings.ledger_file.exists() else ' (no calls yet)'}")
    try:
        used = {bucket: ledger.used(bucket) for bucket in MONTHLY_CAPS}
    except LedgerCorrupt:
        print("The ledger has a record it cannot read; every metered call is refused until it is repaired.")
        return 2
    print(f"{'Bucket':<16}{'Used':>8}{'Cap':>8}")
    for bucket, cap in MONTHLY_CAPS.items():
        print(f"{bucket:<16}{used[bucket]:>8}{cap:>8}")
    print("Counts only calls made through the gateway; the Meko portal shows the account total.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rta", description="Remember the Attacker")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("config", help="show which settings are present (never their values)").set_defaults(
        handler=_config
    )
    commands.add_parser("usage", help="show this month's Meko quota use from the ledger").set_defaults(
        handler=_usage
    )
    args = parser.parse_args(argv)
    return args.handler(args)
