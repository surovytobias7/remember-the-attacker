"""``rta searchable``: what the live tuning runs measured, and what the freeze derives from it
(``rta.detect.tuning.derive``, docs/live-tuning.md): S and M, the writes and turns measured, the
waits, the settle time with whether the settle-time assumption held, the descriptive replication's
settle time, and every run's polls per bucket. It reads the time-to-searchable logs and a copy of
the quota ledger: no Meko call, and nothing written except ``--out`` (and the logs' lock files,
which every reader of the logs takes)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "searchable",
        help="what the live tuning runs measured: S, M, waits, settle time, assumption, polls",
    )
    parser.add_argument(
        "--ledger", type=Path, default=None,
        help="the quota ledger whose logs to read (default: RTA_LEDGER_FILE; a dry run's is"
        " <out>/live-dry-run/ledger.jsonl)",
    )  # fmt: skip
    parser.add_argument(
        "--final", action="store_true",
        help="for the freeze commit: no live tuning run can be measured any more, so no time"
        " measured at all means the settle-time assumption failed",
    )  # fmt: skip
    parser.add_argument("--out", type=Path, default=None, help="also write the result here (JSON)")
    parser.set_defaults(handler=_show)


def _show(args: argparse.Namespace) -> int:
    from rta.detect.searchable import SearchableLogUnreadable
    from rta.detect.tuning import TuningRefused, derive
    from rta.memory.errors import LedgerCorrupt

    ledger = args.ledger
    if ledger is None:
        from rta.commands import settings_or_report

        settings = settings_or_report()
        if settings is None:
            return 2
        ledger = settings.ledger_file
    try:
        result = derive(ledger, final=args.final)
    except (SearchableLogUnreadable, LedgerCorrupt, TuningRefused) as exc:  # fixed text, safe to show
        print(f"cannot read: {exc}")
        return 2
    text = json.dumps(result, indent=2, sort_keys=True)
    print(text)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0
