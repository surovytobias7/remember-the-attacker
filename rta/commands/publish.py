"""``rta publish``: the public results file and the page's block of a completed live run outside the study
(docs/publishing-live-runs.md). ``rta.detect.publish_live`` does the work, and calls nothing."""

from __future__ import annotations

import argparse
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "publish",
        help="write the public results file and the page's block of a completed rta showcase, rta"
        " secondlive or"
        " rta library run; offline (docs/publishing-live-runs.md)",
    )
    parser.add_argument(
        "run", type=Path, metavar="RUN", help="the run's own folder, which holds its live.json"
    )
    parser.add_argument(
        "--rehearsal", type=Path, default=None, metavar="FOLDER",
        help="take a dry run on FakeMeko instead, and write into this folder, marked as a rehearsal",
    )  # fmt: skip
    parser.set_defaults(handler=_publish)


def _publish(args: argparse.Namespace) -> int:
    from rta.detect.publish_live import EARLIER, Refused, publish

    docs = Path(__file__).resolve().parents[2] / "docs"
    try:
        done = publish(args.run, docs, args.rehearsal)
    except Refused as exc:
        print(f"not published, and nothing was written: {exc}")
        return 2
    for line in done.public["incomplete"]:
        print(f"INCOMPLETE: {line}")
    if done.public["earlier_start"] == EARLIER:
        print("It was not the first start of this run: the page says so, and an earlier failed run is"
              " reported by"
              " hand (docs/publishing-live-runs.md)")  # fmt: skip
    print(f"written: {done.results}")
    print(f"written: {done.page}")
    if args.rehearsal is None:
        print("next: read both, change the sentences that docs/publishing-live-runs.md names, and open a PR")
    else:
        print("a rehearsal on FakeMeko: never publish these files")
    return 0
