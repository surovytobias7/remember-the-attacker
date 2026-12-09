"""Command-line entry point: ``rta`` or ``python -m rta``."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import ValidationError

from rta import __version__
from rta.config import DEFAULT_MCP_URL, env_files, load_settings, secrets_file


def _url_summary(url: str) -> str:
    """Scheme and host only: a custom URL could carry a token in its path or query.

    Settings already rejected URLs without a scheme and host."""
    parts = urlsplit(url)
    host = f"{parts.scheme}://{parts.hostname}"
    return host if url == DEFAULT_MCP_URL else f"{host} (custom)"


def _config(_: argparse.Namespace) -> int:
    """Report which settings are present. Values of secrets are never printed."""
    try:
        settings = load_settings()
    except ValidationError as exc:
        # Report only the setting names; values never appear (see Settings.model_config).
        names = sorted({str(err["loc"][0]) for err in exc.errors() if err.get("loc")})
        print(f"Invalid settings: {', '.join(names) if names else 'see the settings files'}")
        return 2
    except (OSError, UnicodeDecodeError):
        files = ", ".join(str(path) for path in env_files() if path.exists())
        print(f"Could not read a settings file ({files}); it must be readable UTF-8 text.")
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
    ]
    width = max(len(name) for name, _ in rows)
    for name, value in rows:
        print(f"{name:<{width}}  {value}")
    missing = settings.missing_for_mode()
    if missing:
        print(f"Mode '{settings.meko_mode.value}' needs: {', '.join(missing)}")
        return 2
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rta", description="Remember the Attacker")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("config", help="show which settings are present (never their values)").set_defaults(
        handler=_config
    )
    args = parser.parse_args(argv)
    return args.handler(args)
