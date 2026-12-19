"""Compare the experimental hybrid policy against the frozen A and C runs."""

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    cmd = commands.add_parser("hybrid", help="exploratory v2 comparison on saved FakeMeko runs")
    cmd.add_argument("--runs", required=True, type=Path, help="directory written by rta reported")
    cmd.add_argument("--profiles", action="store_true", help="also measure the customer profile gate")
    cmd.set_defaults(handler=_compare)


def _compare(args: argparse.Namespace) -> int:
    from rta.eval.hybrid import compare

    try:
        report = compare(args.runs, profiles=args.profiles)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"rta hybrid refused: {exc}")
        return 2
    print(json.dumps(report, indent=2))
    return 0
