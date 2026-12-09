"""Command-line entry point: ``rta`` or ``python -m rta``."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from pydantic import ValidationError

from rta import __version__
from rta.config import load_settings, secrets_file


def _config(_: argparse.Namespace) -> int:
    """Report which settings are present. Values of secrets are never printed."""
    try:
        settings = load_settings()
    except ValidationError as exc:
        # Report only the setting names; pydantic's message can echo the input value.
        names = sorted({str(err["loc"][0]) for err in exc.errors() if err.get("loc")})
        print(f"Invalid settings: {', '.join(names)}")
        return 2
    path = secrets_file()

    def short(value: object | None) -> str:
        return f"{str(value)[:8]}..." if value is not None else "missing"

    rows = [
        ("Meko mode", settings.meko_mode.value),
        ("Secrets file", "found" if path.is_file() else "not found"),
        ("MEKO_API_KEY", "set" if settings.meko_api_key else "missing"),
        ("RTA_DATAPACK_SIGNALS", short(settings.datapack_signals)),
        ("RTA_DATAPACK_PATTERNS", short(settings.datapack_patterns)),
        ("Meko MCP URL", settings.meko_mcp_url),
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
