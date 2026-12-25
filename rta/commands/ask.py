"""``rta ask``: an investigator agent answers one of four questions from Meko alone, or a recorded session is
shown again (docs/investigator.md). ``rta.investigate`` does the work."""

from __future__ import annotations

import argparse
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    ask = commands.add_parser(
        "ask",
        help="ask an investigator agent that knows nothing but the question and looks up the rest in Meko"
        " (docs/investigator.md)",
    )
    what = ask.add_mutually_exclusive_group(required=True)
    what.add_argument("--session", type=Path, metavar="FILE", help="show a recorded session; calls no model")
    what.add_argument(
        "--question", type=int, choices=(1, 2, 3, 4),
        help="run one question: 1 a block, 2 a planted pattern, 3 a genuine customer, 4 a block that another"
        " bank's lesson made. Calls Claude.",
    )  # fmt: skip
    ask.add_argument(
        "--memory", choices=("fake",), default="fake",
        help="what it reads: a development world replayed on FakeMeko (default %(default)s)",
    )  # fmt: skip
    ask.add_argument(
        "--dry-run", action="store_true",
        help="with --question: build the memory and print the question; call no model",
    )  # fmt: skip
    ask.add_argument(
        "--out", type=Path, default=Path("data/generated/investigate"),
        help="where a new session is written (default %(default)s, ignored by git)",
    )  # fmt: skip
    ask.set_defaults(handler=_ask)


def _ask(args: argparse.Namespace) -> int:
    import sys

    # The words of the model may hold any character: a console or a file that cannot encode one (cp1250 on
    # Windows) must not end a session before it is written.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="replace")
    return _show(args.session) if args.session is not None else _run(args)


def _show(path: Path) -> int:
    from rta.investigate.session import NotASession, as_text, load_session

    try:
        session = load_session(path)
    except (OSError, NotASession) as exc:
        print(f"cannot be shown: {exc if isinstance(exc, NotASession) else type(exc).__name__}")
        return 2
    print("A recorded session. Nothing is asked again: no model and no Meko is called.\n")
    print(as_text(session))
    print("\nThe check of the answer was made again now and says the same as when it was recorded.")
    return 0


def _run(args: argparse.Namespace) -> int:
    import asyncio

    from pydantic import ValidationError

    from rta.detect.claude_cli import ModelRunFailed
    from rta.investigate import agent, two_banks, world
    from rta.investigate.lookups import MAX_LOOKUPS
    from rta.investigate.session import answer_text, lookup_text, save

    async def run() -> int:
        memory = await (two_banks if args.question == two_banks.NUMBER else world).build()
        question = memory.questions[args.question]
        print(f"Memory: development world {memory.about['world']} on FakeMeko, not live Meko.")
        print(f"Question {question.number}: {question.text}", flush=True)
        if args.dry_run:
            print(
                "Dry run: no model was called. A run makes up to"
                f" {MAX_LOOKUPS + 1} model calls, plus retries."
            )
            return 0
        client = agent.open_client()
        session = await agent.investigate(
            question, memory, client, tell=lambda lookup: print(f"\n{lookup_text(lookup)}", flush=True)
        )
        path = args.out / f"{session['session']}.json"
        save(session, path)
        print(f"\n{answer_text(session)}\n\nwritten to {path}")
        return 0 if session["outcome"] == "answered" else 1

    try:
        return asyncio.run(run())
    except ValidationError as exc:  # setting names only, never their values
        print(f"wrong settings: {', '.join(str(e['loc'][0]) for e in exc.errors() if e['loc'])}")
    except ModelRunFailed as exc:
        print(f"not started: {exc}")
    return 2
