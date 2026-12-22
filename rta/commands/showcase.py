"""``rta showcase``: one development world on live Meko with every opt-in extra on, or its dry run on
FakeMeko (docs/live-showcase.md). ``rta.detect.showcase`` does the work."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rta.commands._live import _reading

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
    showcase.add_argument(
        "--check", action="store_true",
        help="only say what would refuse the live run now: no Meko call, and no record written",
    )  # fmt: skip
    showcase.add_argument(
        "--live-confirm", action="store_true",
        help="run on live Meko (RTA_MEKO_MODE=live): spends quota. Without it nothing leaves the machine",
    )  # fmt: skip
    showcase.add_argument(
        "--datapacks", type=_count, default=None, metavar="N",
        help="how many datapacks the Meko portal lists now (needed for the live run)",
    )  # fmt: skip
    showcase.add_argument(
        "--portal", action="append", default=[], type=_reading, metavar="BUCKET=N",
        help="the portal's count this month for a bucket, if it shows one: the ledger takes the larger",
    )  # fmt: skip
    showcase.add_argument(
        "--again", default=None, metavar="REASON", help="why the showcase runs once more after an earlier one"
    )
    showcase.add_argument(
        "--without-gaps", action="store_true",
        help="leave the retrieval gaps out: some 100 context searches less",
    )  # fmt: skip
    showcase.add_argument(
        "--out", type=Path, default=Path("data/generated/showcase"),
        help="the folder of the run's own folder (default %(default)s, ignored by git)",
    )  # fmt: skip
    showcase.set_defaults(handler=_showcase)


def _count(text: str) -> int:
    return _reading(f"N={text}")[1]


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
        again=args.again, gaps=not args.without_gaps,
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

    from rta.detect.live_log import LiveRunRefused
    from rta.detect.showcase import rehearse, report

    try:
        with tempfile.TemporaryDirectory(prefix="rta-showcase-") as folder:  # the calls, counted offline
            offline = asyncio.run(rehearse(seed, Path(folder), options, settings))
    except LiveRunRefused as exc:
        print(f"NO    {exc}")
        return 1
    lines = report(seed, settings, options, offline["allocation"])
    for line in lines:
        print(f"{line.state:<6}{line.name}: {line.detail}")
    refused = any(line.state == "NO" for line in lines)
    if refused:
        print("The live showcase would be refused; nothing would be spent.")
        return 1
    print(f"The live showcase may start now. It takes about {offline['live_minutes']} minutes.")
    return 0


def _print(record: dict[str, Any], *, live: bool) -> None:
    from rta.memory.ledger import MONTHLY_CAPS, TOOL_BUCKETS

    print(f"{record['run_id']}: {record['status']} on {'live Meko' if live else 'FakeMeko (a dry run)'}")
    print(f"\n{'quota bucket':<16}{'calls':>7}{'allocation':>12}{'monthly cap':>13}")
    for bucket, cap in MONTHLY_CAPS.items():
        print(f"{bucket:<16}{record['used'][bucket]:>7}{record['allocation'][bucket]:>12}{cap:>13}")
    free = {tool: n for tool, n in record["calls"].items() if tool not in TOOL_BUCKETS}
    print("not metered:    " + ", ".join(f"{tool} {n}" for tool, n in free.items()))
    print("\nstored on Meko" if live else "\nstored on FakeMeko")
    for name, value in record["stored"].items():
        print(f"  {name.replace('_', ' ')}: {value}")
    counts = ", ".join(f"{pack} {'unknown' if n is None else n}" for pack, n in record["memories"].items())
    print(f"  memories the datapacks hold after the run: {counts}")
    for line in record["incomplete"]:
        print(f"  INCOMPLETE: {line}")
    print("\nwhat the run did with it (from its own records)")
    for name, value in record["seen"].items():
        print(f"  {name.replace('_', ' ')}: {value}")
    if live:
        print(f"events decided otherwise than offline on FakeMeko: {record['decided_otherwise']}")
        print(f"it took {record['minutes']} minutes")
    else:
        print(f"a live run would take about {record['live_minutes']} minutes")
    print(f"\nin the portal: datapacks {' and '.join(record['datapack_names'].values())}")
    print("cases stopped on a recalled pattern alone, waves 1 and 2:")
    for case in record["look_at"]:
        print(f"  {case['case_id']}, {case['attack'] or 'no attack: a genuine customer'}: {case['action']}"
              f" at score {case['score']}, {', '.join(case['patterns'])}, {case['playbook']}")  # fmt: skip
        print(f"    decision turn {case['turn']} of {record['stats']['case_updates']}, artifact"
              f" {case['case_file']}, card {', '.join(case['cards']) or 'none'}")  # fmt: skip
    print("\nOne development world with rules agents: a demonstration, not a result.")
    print(f"written to {record['directory']}")
