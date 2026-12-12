"""``rta recall``: arms A, B and C side by side, with memory's extra catches split by evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    recall = commands.add_parser(
        "recall",
        help="compare memory off, signals and patterns and split memory's extra catches by evidence",
    )
    recall.add_argument(
        "--seeds", choices=("tuning", "development"), default="tuning",
        help="tuning worlds 0-1 (default) or development worlds 100-119 (a pilot: observe only)",
    )  # fmt: skip
    recall.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/recall"),
        help="output directory (default data/generated/recall, ignored by git)",
    )
    recall.set_defaults(handler=_recall)


def _recall(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.config import MekoMode
    from rta.detect.recall_report import measure, render
    from rta.detect.run import DEVELOPMENT_SEEDS
    from rta.world import TUNING_SEEDS

    settings = settings_or_report()
    if settings is None:
        return 2
    if settings.meko_mode is not MekoMode.FAKE:
        print("rta recall uses FakeMeko only; set RTA_MEKO_MODE=fake (the default).")
        return 2
    seeds = TUNING_SEEDS if args.seeds == "tuning" else DEVELOPMENT_SEEDS
    report = asyncio.run(measure(list(seeds), settings=settings))
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"recall-{args.seeds}.json"
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8")
    print(render(report))
    print(f"written to {path}")
    return 0
