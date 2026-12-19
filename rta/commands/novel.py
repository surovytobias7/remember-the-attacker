"""Opt-in novel-attack policies: calibration on worlds 100-119 and 0-1, or the saved-run diagnostic."""

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    cmd = commands.add_parser(
        "novel", help="exploratory v2 anomaly and step-up reassessment policies (offline)"
    )
    mode = cmd.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--runs", type=Path, help="directory written by rta reported (read only, frozen parameters)"
    )
    mode.add_argument(
        "--calibrate",
        action="store_true",
        help="rerun the threshold grid on rules-only replays of worlds 100-119 and 0-1",
    )
    cmd.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    try:
        if args.calibrate:
            from rta.eval.novel_calibration import calibrate

            report = calibrate()
        else:
            from rta.eval.novel import compare

            report = compare(args.runs)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"rta novel refused: {exc}")
        return 2
    print(json.dumps(report, indent=2))
    return 0
