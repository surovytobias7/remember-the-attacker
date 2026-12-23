"""``rta showcase``: one development world on live Meko with every opt-in extra on, or its dry run on
FakeMeko (docs/live-showcase.md). ``rta.detect.showcase`` does the work."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rta.commands._outside import add_options, print_calls, print_check

if TYPE_CHECKING:
    from rta.config import Settings
    from rta.detect.showcase import ShowcaseOptions

SEEDS = tuple(range(100, 120))  # rta.detect.run's DEVELOPMENT_SEEDS, without importing it at start-up


def register(commands: argparse._SubParsersAction) -> None:
    showcase = commands.add_parser(
        "showcase",
        help="one development world with playbooks, pattern cards, case files and token records on: a dry"
        " run on FakeMeko, or once on live Meko (docs/live-showcase.md)",
    )
    showcase.add_argument(
        "--seed", type=int, default=105, choices=SEEDS, metavar="SEED",
        help="the development world, 100-119 (default %(default)s, the demo's)",
    )  # fmt: skip
    add_options(showcase, "showcase")
    showcase.add_argument(
        "--without-gaps", action="store_true",
        help="leave the retrieval gaps out: some 100 context searches less",
    )  # fmt: skip
    showcase.add_argument(
        "--store", choices=("memory", "postgres"), default="memory",
        help="where the exact joins, cases, decisions and confirmed patterns live: in process (the default)"
        " or in the event store (RTA_DATABASE)",
    )  # fmt: skip
    showcase.set_defaults(handler=_showcase)


def _showcase(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.detect.live import LiveRunFailed
    from rta.detect.live_log import LiveRunRefused
    from rta.detect.showcase import ShowcaseOptions, run_showcase

    settings = settings_or_report()
    if settings is None:
        return 2
    if args.check and args.live_confirm:
        print("--check only looks; give it without --live-confirm")
        return 2
    options = ShowcaseOptions(
        confirmed=args.live_confirm, datapacks=args.datapacks, portal=dict(args.portal) or None,
        again=args.again, gaps=not args.without_gaps, postgres=args.store == "postgres",
    )  # fmt: skip
    if args.check:
        return _check(args.seed, settings, options)
    try:
        record = asyncio.run(run_showcase(args.seed, args.out, options, settings))
    except LiveRunRefused as exc:
        print(f"showcase refused (nothing was spent): {exc}")
        return 2
    except LiveRunFailed as exc:
        where = exc.runs[0]["directory"] if exc.runs else "rta live runs"
        print(f"showcase failed: {exc}. It is not repeated; see {where}")
        return 3
    _print(record, live=args.live_confirm)
    return 0


def _check(seed: int, settings: Settings, options: ShowcaseOptions) -> int:
    import asyncio
    import tempfile
    from dataclasses import replace

    from rta.detect.live_log import LiveRunRefused
    from rta.detect.showcase import kind_of, rehearse, report

    try:
        with tempfile.TemporaryDirectory(prefix="rta-showcase-") as folder:  # the calls, counted offline
            in_process = replace(options, postgres=False)
            offline = asyncio.run(rehearse(seed, Path(folder), in_process, settings))
    except LiveRunRefused as exc:
        print(f"NO    {exc}")
        return 1
    lines = report(kind_of(seed), settings, options, offline["allocation"])
    return print_check(lines, "showcase", offline["live_minutes"])


def _print(record: dict[str, Any], *, live: bool) -> None:
    print_calls(record, live=live)
    print("\nstored on Meko" if live else "\nstored on FakeMeko")
    for name, value in record["stored"].items():
        print(f"  {name.replace('_', ' ')}: {value}")
    counts = ", ".join(f"{pack} {'unknown' if n is None else n}" for pack, n in record["memories"].items())
    print(f"  memories the datapacks hold after the run: {counts}")
    if "event_store" in record:
        _print_store(record["event_store"], record["stats"]["store"])
    for line in record["incomplete"]:
        print(f"  INCOMPLETE: {line}")
    print("\nwhat the run did with it in the whole month (from its own records)")
    for name, value in record["seen"].items():
        print(f"  {name.replace('_', ' ')}: {value}")
    if live:
        print(f"events decided otherwise than offline on FakeMeko: {record['decided_otherwise']}")
        print(f"it took {record['minutes']} minutes")
    else:
        if "event_store" in record:
            print(f"events decided otherwise than in process: {record['decided_otherwise']}")
        print(f"a live run would take about {record['live_minutes']} minutes")
    print(f"\nin the portal: datapacks {' and '.join(record['datapack_names'].values())}")
    print("cases stopped on a recalled pattern alone, waves 1 and 2:")
    for case in record["look_at"]:
        print(f"  {case['case_id']}, {case['attack'] or 'no attack: a genuine customer'}: {case['action']}"
              f" at score {case['score']}, {', '.join(case['patterns'])}, {case['playbook']}")  # fmt: skip
        print(f"    decision turn {case['turn']} of {record['stats']['case_updates']}, artifact"
              f" {case['case_file']}, card {', '.join(case['cards']) or 'none'}")  # fmt: skip
        print(f"    in the conversation {case['conversation']}")
    print("\nOne development world with rules agents: a demonstration, not a result.")
    print(f"written to {record['directory']}")


def _print_store(database: dict[str, Any], stats: dict[str, Any]) -> None:
    from rta.detect.showcase_store import NAMES

    where = NAMES[database["database"]]
    print(f"\nin PostgreSQL {database['server_version']} ({where}), run {stats['run_id']}")
    print(f"  events of the world {stats['world_id']}: {stats['events']}"
          f" ({'loaded by this run' if stats['world_loaded_now'] else 'there before'})")  # fmt: skip
    print(f"  events whose exact joins SQL answered: {stats['events_answered']},"
          f" otherwise than in process: {stats['answered_otherwise']}")  # fmt: skip
    for name in ("patterns_recorded", "cases_written", "case_events_written", "decisions_written"):
        rows = "unknown" if stats[name] is None else stats[name]
        print(f"  {name.rpartition('_')[0].replace('_', ' ')}: {rows}")
    print(f"  the run waited {stats['seconds']} s for the database")
