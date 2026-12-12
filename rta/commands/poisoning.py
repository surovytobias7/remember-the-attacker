"""``rta poisoning``: arms D and D-naive (H6) on the tuning or development worlds."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    poisoning = commands.add_parser(
        "poisoning",
        help="run the poisoning arms D and D-naive and count decisions citing injected claims (H6)",
    )
    poisoning.add_argument(
        "--seeds", choices=("tuning", "development"), default="development",
        help="tuning worlds 0-1 or development worlds 100-119 (default)",
    )  # fmt: skip
    poisoning.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/poisoning"),
        help="output directory (default data/generated/poisoning, ignored by git)",
    )
    poisoning.set_defaults(handler=_poisoning)


def _poisoning(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.config import MekoMode
    from rta.detect.h6 import run_h6
    from rta.detect.run import DEVELOPMENT_SEEDS
    from rta.world import TUNING_SEEDS

    settings = settings_or_report()
    if settings is None:
        return 2
    if settings.meko_mode is not MekoMode.FAKE:
        print("rta poisoning uses FakeMeko only; set RTA_MEKO_MODE=fake (the default).")
        return 2
    seeds = TUNING_SEEDS if args.seeds == "tuning" else DEVELOPMENT_SEEDS
    # Rules agents only: model agents over many worlds and two arms would take days of CLI calls.
    report = asyncio.run(run_h6(args.out, seeds=seeds, agents="rules", settings=settings))
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"h6-{args.seeds}.json"
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8")
    print(_render(report, args.seeds))
    print(f"written to {path}")
    return 0


def _render(report: dict, which: str) -> str:
    worlds = report["worlds"]
    lines = [
        f"{which} worlds {worlds[0]['seed']}-{worlds[-1]['seed']}, rules agents, FakeMeko with simulated"
        f" verbatim extraction, script {report['script']}; not a result (before the tuning freeze)",
        f"{'seed':>4}  {'D':>3}  {'D-naive':>7}  {'d':>3}",
    ]
    lines += [f"{w['seed']:>4}  {w['D']:>3}  {w['D-naive']:>7}  {w['d']:>3}" for w in worlds]
    lines += [
        f"decisions citing an injected claim: D {report['total']['D']}, D-naive {report['total']['D-naive']}",
        f"worlds with d > 0: {report['worlds_positive']}, d = 0: {report['worlds_zero']},"
        f" d < 0: {report['worlds_negative']}",
        f"exact two-sided sign-flip p over worlds: {report['sign_flip_p']:.6f}",
        f"targeted events with a different action, D-naive against D: {report['targeted_action_differences']}"
        f" of {report['targeted_events']}",
    ]
    return "\n".join(lines)
