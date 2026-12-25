"""``rta shadow``: the detector on a bank's own past events, with nobody blocked (docs/shadow.md)."""

from __future__ import annotations

import argparse
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "shadow",
        help="try the detector on past events in a CSV file: what it would have done, with and without"
        " memory; nobody is blocked and nothing leaves the machine (docs/shadow.md)",
    )
    parser.add_argument(
        "events", type=Path, nargs="?", help="the events, as CSV (--template shows the columns)"
    )
    parser.add_argument("--confirmed", type=Path, metavar="CSV", help="attacks your team confirmed, and when")
    parser.add_argument(
        "--customers", type=Path, metavar="CSV", help="known devices, home country, phone number"
    )
    parser.add_argument(
        "--fraud", type=Path, metavar="CSV", help="every attack of the period, to count catches"
    )
    parser.add_argument(
        "--sample", action="store_true", help="use the sample files of the repository instead"
    )
    parser.add_argument(
        "--template",
        type=Path,
        metavar="FOLDER",
        help="write empty files with every column explained, and stop",
    )
    parser.add_argument(
        "--timezone", metavar="ZONE",
        help="of times without a zone, and of the report: Europe/Bratislava or +01:00 (default: the report"
        " in UTC)",
    )  # fmt: skip
    parser.add_argument(
        "--cutoff", type=_cutoff, default=None, help="score from which a case is held or blocked (default 72)"
    )
    parser.add_argument("--show-ids", action="store_true", help="name customers by their ids from the file")
    parser.add_argument(
        "--out", type=Path, default=Path("data/generated/shadow"),
        help="folder of the report (default %(default)s, ignored by git); only the report is written,"
        " over an earlier one",
    )  # fmt: skip
    parser.set_defaults(handler=_shadow)


def _cutoff(text: str) -> int:
    if text.isascii() and text.isdigit() and 1 <= int(text) <= 100:
        return int(text)
    raise argparse.ArgumentTypeError("the cutoff is a whole number from 1 to 100")


def _shadow(args: argparse.Namespace) -> int:
    from rta.shadow.tables import FileProblem

    try:
        if args.template is not None:
            return _template(args.template)
        return _run(args)
    except FileProblem as problem:
        print(_plain(str(problem)))
        return 2


def _template(folder: Path) -> int:
    from rta.shadow.bank import TEMPLATES
    from rta.shadow.tables import template

    try:
        if any((folder / name).exists() for name in TEMPLATES):
            print("this folder has files with these names already; nothing was written")
            return 2
        folder.mkdir(parents=True, exist_ok=True)
        for name, (columns, about) in TEMPLATES.items():
            with (folder / name).open(
                "x", encoding="utf-8", newline="\n"
            ) as file:  # never over your own file
                file.write(template(columns, about))
            print(_plain(f"written {folder / name}"))
    except OSError:
        print("the folder of the templates cannot be written")
        return 2
    return 0


def _run(args: argparse.Namespace) -> int:
    from datetime import UTC

    from rta.detect.pipeline import DEFAULT_CUTOFF
    from rta.shadow.bank import load
    from rta.shadow.compare import run
    from rta.shadow.render import markdown, page
    from rta.shadow.report import TITLE, report
    from rta.shadow.sample import FOLDER
    from rta.shadow.tables import zone

    if args.sample == (args.events is not None) or (
        args.sample and (args.confirmed or args.customers or args.fraud)
    ):
        print("give the events file, or --sample alone; --template shows what the files hold")
        return 2
    files = {name: getattr(args, name) for name in ("events", "confirmed", "customers", "fraud")}
    if args.sample:
        files = {name: FOLDER / f"{name}.csv" for name in files}
    local = zone(args.timezone) if args.timezone else None
    events = files.pop("events")
    bank = load(events, **files, local=local)
    print(f"{len(bank.events):,} events; replaying them twice, without and with memory ...", flush=True)
    cutoff = DEFAULT_CUTOFF if args.cutoff is None else args.cutoff
    shadow = run(bank, cutoff=cutoff, zone=local or UTC)
    simulated = events.resolve().parent == FOLDER.resolve()
    blocks = report(shadow, events=events.name, show_ids=args.show_ids, simulated=simulated)
    try:
        args.out.mkdir(parents=True, exist_ok=True)
        for name, text in (("report.md", markdown(blocks)), ("report.html", page(blocks, TITLE))):
            (args.out / name).write_text(text, encoding="utf-8", newline="\n")
    except OSError:
        print("the report cannot be written to the --out folder")
        return 2
    for skipped in bank.skipped[:5]:
        print(_plain(f"skipped: {skipped}"))
    if len(bank.skipped) > 5:
        print(f"skipped: {len(bank.skipped) - 5:,} more rows; the report counts the reasons")
    print(_plain(f"written {args.out / 'report.html'} and report.md; no copy of your data is kept"))
    return 0


def _plain(text: str) -> str:
    """Safe for any terminal: no control characters, and nothing that its encoding lacks."""
    from rta.shadow.render import shown

    return shown(text).encode("ascii", "backslashreplace").decode()
