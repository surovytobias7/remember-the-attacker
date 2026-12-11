"""Command-line entry point: ``rta`` or ``python -m rta``. The commands are in ``rta.commands``."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from rta import __version__
from rta.commands import register_all


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rta", description="Remember the Attacker")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    register_all(commands)
    args = parser.parse_args(argv)
    return args.handler(args)
