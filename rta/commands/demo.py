"""``rta demo``: replay a development world with memory off and on, then open the demo UI."""

from __future__ import annotations

import argparse
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "ui" / "app.py"


def register(commands: argparse._SubParsersAction) -> None:
    demo = commands.add_parser(
        "demo",
        help="replay a development world with memory off and on (rules agents, FakeMeko) and open the UI",
    )
    demo.add_argument(
        "--seed", type=_seed, default=None, help="development world 100-119 to show (default 100)"
    )
    demo.add_argument(
        "--runs",
        type=Path,
        default=Path("data/generated/demo"),
        help="where the two replays are kept (default data/generated/demo, ignored by git)",
    )
    demo.add_argument("--refresh", action="store_true", help="replay both arms again even if current")
    demo.add_argument(
        "--prepare-only", action="store_true", help="produce the replays and exit (no Streamlit needed)"
    )
    demo.add_argument("--port", type=int, default=8501, help="port of the UI (default 8501)")
    demo.add_argument("--no-browser", action="store_true", help="start the UI without opening a browser")
    demo.set_defaults(handler=_demo)


def _seed(text: str) -> int:
    from rta.detect.run import DEVELOPMENT_SEEDS

    try:
        value = int(text)
    except ValueError:
        value = -1
    if value not in DEVELOPMENT_SEEDS:
        raise argparse.ArgumentTypeError(f"the demo shows development worlds 100-119, got {text!r}")
    return value


def _demo(args: argparse.Namespace) -> int:
    import asyncio
    import importlib.util
    import subprocess
    import sys

    from rta.ui.data import DEFAULT_SEED, DemoDataError, load_demo
    from rta.ui.runs import prepare

    seed = DEFAULT_SEED if args.seed is None else args.seed
    ran = asyncio.run(prepare(args.runs, seed, refresh=args.refresh))
    print(
        f"world {seed}: replayed {', '.join(ran)} (rules agents, FakeMeko)"
        if ran
        else f"world {seed}: both replays are current"
    )
    try:
        load_demo(args.runs, seed)
    except DemoDataError as exc:
        print(f"The replays cannot be shown: {exc}")
        return 2
    if args.prepare_only:
        print(f"replays in {args.runs}")
        return 0
    if importlib.util.find_spec("streamlit") is None:
        print("The UI needs the ui extra: uv run --extra ui rta demo")
        return 2
    command = [
        sys.executable, "-m", "streamlit", "run", str(APP),
        "--server.port", str(args.port),
        "--server.headless", "true" if args.no_browser else "false",
        # Streamlit sends usage statistics unless told not to; the demo sends nothing anywhere.
        "--browser.gatherUsageStats", "false",
        "--theme.base", "light",
        "--", "--runs", str(args.runs.resolve()), "--seed", str(seed),
    ]  # fmt: skip
    try:
        return subprocess.call(command)  # noqa: S603 - our own interpreter and app, no shell
    except KeyboardInterrupt:
        return 0
