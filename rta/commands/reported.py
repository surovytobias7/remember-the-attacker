"""``rta reported``: after the tuning freeze, every arm once on every reported world, on FakeMeko
(``rta.detect.reported``, docs/reported-runs.md). ``rta eval --frozen --runs <dir>`` then scores
the runs it wrote."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rta.commands._model import add_model_arguments

ALL_ARMS = "B0,A,B,C,D,D-naive"


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "reported",
        help="after the tuning freeze: every arm on the reported worlds on FakeMeko (primary test, H2-H6)",
    )
    parser.add_argument(
        "--runs", type=Path, required=True,
        help="the runs directory: <runs>/<arm id>/ per arm and world, <runs>/repeat/<arm id>/ for a repeat;"
        " rta eval --frozen --runs reads it",
    )  # fmt: skip
    parser.add_argument(
        "--seeds", type=_seeds, default=None,
        help="comma-separated reported worlds of the freeze record (default: all of them); seed 2 is burned",
    )  # fmt: skip
    parser.add_argument("--arms", default=ALL_ARMS, help=f"comma-separated arms (default {ALL_ARMS})")
    add_model_arguments(parser)
    parser.set_defaults(handler=_run)


def _seeds(text: str) -> list[int]:
    try:
        return [int(part) for part in text.split(",") if part.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError(f"seeds are comma-separated integers, got {text!r}") from None


def _run(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands._model import client_from_args
    from rta.detect.reported import ReportedRunRefused, plan, run_reported

    arms = [name.strip() for name in args.arms.split(",") if name.strip()]
    try:
        *_, runs_plan = plan(arms, args.seeds, None)
    except ReportedRunRefused as exc:
        print(f"rta reported refused: {exc}")
        return 2
    client = None
    if any(arm.agents == "model" for arm, _, _ in runs_plan):
        if args.model_cache == "shared":
            print("rta reported refused: a reported run starts with no cached model answers;"
                  " use --model-cache run or off")  # fmt: skip
            return 2
        client = client_from_args(args)
        if client is None:
            return 2

    def show(entry: dict) -> None:
        tail = f" ({entry['failure']})" if entry.get("failure") else ""
        print(f"world {entry['seed']}, arms {', '.join(entry['arms'])}: {entry['status']}{tail}")

    try:
        result = asyncio.run(run_reported(args.runs, arms=arms, seeds=args.seeds, runner=client, on_run=show))
    except ReportedRunRefused as exc:
        print(f"rta reported refused: {exc}")
        return 2
    print(json.dumps({"missing": result["missing"], "tuning_freeze_commit": result["tuning_freeze_commit"]},
                     indent=2, sort_keys=True))  # fmt: skip
    print(f"log: {args.runs / 'reported-runs.jsonl'}; score with rta eval --frozen --runs {args.runs}")
    return 3 if result["missing"] else 0
