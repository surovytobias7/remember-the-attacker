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
        "--seed", type=_seed, default=None, help="development world 100-119 to show (default 105)"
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


# Loopback only: the demo is for this machine, and a set address also keeps Streamlit from looking
# up the machine's external IP address online when it runs headless.
ADDRESS = "127.0.0.1"
# Streamlit reads secrets files (~/.streamlit/secrets.toml, ./.streamlit/secrets.toml) at start-up
# and copies their top-level values into the environment. The demo needs none, so it points the
# search at a file name in a new private temporary directory, which is empty and removed when the
# app stops.
NO_SECRETS = "no-secrets.toml"


def streamlit_command(runs: Path, seed: int, *, port: int, headless: bool, secrets: Path) -> list[str]:
    """The command that starts the app: our own interpreter, no shell, no usage statistics, no
    secrets file (``secrets`` must not exist), loopback only."""
    import sys

    runs = runs.resolve()
    return [
        sys.executable, "-m", "streamlit", "run", str(APP),
        "--server.address", ADDRESS,
        "--server.port", str(port),
        "--server.headless", "true" if headless else "false",
        # On a machine where Streamlit never ran, a start with a browser asks for an email address
        # in the terminal and serves nothing until it is answered (and would send the address).
        "--server.showEmailPrompt", "false",
        "--browser.serverAddress", ADDRESS,
        # Streamlit sends usage statistics unless told not to; the demo sends nothing anywhere.
        "--browser.gatherUsageStats", "false",
        # No "Deploy" button and no developer menu: they are Streamlit's, not the demo's.
        "--client.toolbarMode", "minimal",
        # No pop-up "Help agents write better apps" over the page's buttons: Streamlit shows it where a
        # coding agent is installed. This also hides the page's address, so ``_demo`` prints it.
        "--logger.hideWelcomeMessage", "true",
        "--secrets.files", str(secrets),
        "--theme.base", "light",
        "--", "--runs", str(runs), "--seed", str(seed),
    ]  # fmt: skip


def _demo(args: argparse.Namespace) -> int:
    import asyncio
    import importlib.util
    import subprocess
    import tempfile

    from rta.ui.data import DEFAULT_SEED, DemoDataError, load_demo
    from rta.ui.runs import prepare

    seed = DEFAULT_SEED if args.seed is None else args.seed
    try:
        ran = asyncio.run(prepare(args.runs, seed, refresh=args.refresh))
        print(
            f"world {seed}: replayed {', '.join(ran)} (rules agents, FakeMeko)"
            if ran
            else f"world {seed}: both replays are current"
        )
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
    with tempfile.TemporaryDirectory(prefix="rta-demo-", ignore_cleanup_errors=True) as private:
        secrets = Path(private) / NO_SECRETS
        command = streamlit_command(
            args.runs, seed, port=args.port, headless=args.no_browser, secrets=secrets
        )
        print(f"Starting the demo at http://{ADDRESS}:{args.port} (Ctrl+C stops it)", flush=True)
        try:
            return subprocess.call(command)  # noqa: S603 - our own interpreter and app, no shell
        except KeyboardInterrupt:
            return 0
