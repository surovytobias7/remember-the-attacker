"""``rta novel-gated``: the opt-in gated step-up reassessment (v2), calibrated on v2/cal/01-08 and
worlds 100-119 with rules-only B0 replays only. See docs/v2-novel-detection.md."""

import argparse
import json


def register(commands: argparse._SubParsersAction) -> None:
    cmd = commands.add_parser(
        "novel-gated", help="exploratory gated step-up reassessment on v2 calibration worlds (offline)"
    )
    mode = cmd.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--calibrate",
        action="store_true",
        help="run the gate grid on rules-only replays of v2/cal/01-08 and worlds 100-119",
    )
    mode.add_argument(
        "--diagnose",
        action="store_true",
        help="count the reassessment holds on those worlds by what they hit (labels for scoring only)",
    )
    cmd.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    from rta.eval.novel_gated import calibrate, diagnose

    try:
        report = calibrate() if args.calibrate else diagnose()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"rta novel-gated refused: {exc}")
        return 2
    print(json.dumps(report, indent=2, default=str))
    return 0
