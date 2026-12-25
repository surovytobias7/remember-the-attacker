"""``rta ask``: an investigator agent answers one of five questions from the detectors' memory, or a recorded
session is shown again (docs/investigator.md). ``rta.investigate`` does the work."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rta.commands._outside import add_options, print_calls, print_check


def register(commands: argparse._SubParsersAction) -> None:
    ask = commands.add_parser(
        "ask",
        help="ask an investigator agent that knows nothing but the question and looks up the rest in Meko"
        " (docs/investigator.md)",
        conflict_handler="resolve",  # its own --out, below
    )
    what = ask.add_mutually_exclusive_group(required=True)
    what.add_argument("--session", type=Path, metavar="FILE", help="show a recorded session; calls no model")
    what.add_argument(
        "--question", type=int, choices=(1, 2, 3, 4, 5),
        help="run one question: 1 a block, 2 a planted pattern, 3 a genuine customer, 4 a block that another"
        " bank's lesson made, 5 the cases that a withdrawn lesson touched. Calls Claude.",
    )  # fmt: skip
    ask.add_argument(
        "--memory", choices=("fake", "live"), default="fake",
        help="what it reads: a development world replayed on FakeMeko (default %(default)s); or for"
        " question 4 a live run of the exchange, which stays a dry run on FakeMeko without --live-confirm",
    )  # fmt: skip
    ask.add_argument(
        "--run", type=Path, default=None, metavar="FOLDER",
        help="with --memory live: the folder of the completed live run of rta exchange that is asked about",
    )  # fmt: skip
    ask.add_argument(
        "--dry-run", action="store_true",
        help="with --question: build the memory and print the question; call no model. With --memory live it"
        " is the dry run, which also makes its fixed lookups",
    )  # fmt: skip
    add_options(ask, "question", again="a failed one", new_datapacks=False)
    ask.add_argument(
        "--out", type=Path, default=Path("data/generated/investigate"),
        help="where a new session or a live run's folder is written (default %(default)s, ignored by git)",
    )  # fmt: skip
    ask.set_defaults(handler=_ask)


def _ask(args: argparse.Namespace) -> int:
    import sys

    # The words of the model may hold any character: a console or a file that cannot encode one (cp1250 on
    # Windows) must not end a session before it is written.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="replace")
    if refusal := _refusal(args):
        print(refusal)
        return 2
    if args.session is not None:
        return _show(args.session)
    return _live(args) if args.memory == "live" else _run(args)


def _refusal(args: argparse.Namespace) -> str | None:
    """What does not go together."""
    if args.memory != "live":
        if args.run or args.check or args.live_confirm or args.portal or args.again:
            return "--run, --check, --live-confirm, --portal and --again go with --memory live"
        return None
    if args.question != 4:
        return "--memory live goes with --question 4: it asks about a live run of the exchange"
    if args.check and args.live_confirm:
        return "--check only looks; give it without --live-confirm"
    if args.dry_run and (args.check or args.live_confirm):
        return "--dry-run goes without --check and --live-confirm"
    if (args.check or args.live_confirm) and args.run is None:
        return "give --run: the folder of the completed live run of rta exchange"
    return None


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
    from rta.investigate import agent, touched, two_banks, world
    from rta.investigate.lookups import MAX_LOOKUPS
    from rta.investigate.session import answer_text, lookup_text, save

    async def run() -> int:
        makers = {two_banks.NUMBER: two_banks.build, touched.NUMBER: touched.build}
        memory = await makers.get(args.question, world.build)()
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


def _live(args: argparse.Namespace) -> int:
    import asyncio

    from pydantic import ValidationError

    from rta.commands import settings_or_report
    from rta.detect.claude_cli import ModelRunFailed
    from rta.detect.live import LiveRunFailed
    from rta.detect.live_log import LiveRunRefused
    from rta.detect.showcase import ShowcaseOptions, report
    from rta.investigate import live
    from rta.investigate.session import answer_text, lookup_text

    settings = settings_or_report()
    if settings is None:
        return 2
    options = ShowcaseOptions(confirmed=args.live_confirm, portal=dict(args.portal) or None, again=args.again)
    try:
        if args.check:
            kind = live.source_of(args.run).kind
            return print_check(report(kind, settings, options, live.MOST), "question", live.MINUTES)
        record = asyncio.run(
            live.run_ask(
                args.run, args.out, options, settings,
                tell=lambda lookup: print(f"\n{lookup_text(lookup)}", flush=True),
            )
        )  # fmt: skip
    except LiveRunRefused as exc:
        print(f"question refused (nothing was spent): {exc}")
        return 2
    except LiveRunFailed as exc:
        where = exc.runs[0]["directory"] if exc.runs else "rta live runs"
        print(f"question failed: {exc}. It is not repeated; what it did is in {where}")
        return 3
    except ValidationError as exc:  # setting names only, never their values
        print(f"wrong settings: {', '.join(str(e['loc'][0]) for e in exc.errors() if e['loc'])}")
        return 2
    except ModelRunFailed as exc:  # the pin of the model, checked before the run began
        print(f"not started (nothing was spent): {exc}")
        return 2
    if record["answer"] is not None:
        print(f"\n{answer_text(record['answer'])}\n")
    _print_live(record, live=args.live_confirm)
    return 0


def _print_live(record: Mapping[str, Any], *, live: bool) -> None:
    from rta.investigate.lookups import MAX_LOOKUPS

    print_calls(record, live=live)
    for line in record["incomplete"]:
        print(f"  INCOMPLETE: {line}")
    if live:
        print(f"written to {record['directory']}")
        return
    print(
        f"\nNo model was called: the {len(record['lookups'])} lookups were fixed ones. A live run asks the"
        f" model up to {MAX_LOOKUPS + 1} times, plus retries, and never spends more than the allocation."
    )
