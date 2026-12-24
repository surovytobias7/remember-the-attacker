"""``rta identifiers``: what a second detector gets when Meko carries the first one's behaviour patterns and
PostgreSQL its exact identifiers (docs/shared-identifiers.md). ``rta.detect.second_identifiers`` does the
work."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rta.commands.second import KINDS
from rta.commands.second import ROWS as OLD_ROWS

ROWS = {
    **OLD_ROWS,
    "postgres_only": "(f) shared identifiers, without Meko",
    "meko_and_postgres": "(g) as (b), and shared identifiers",
}


def register(commands: argparse._SubParsersAction) -> None:
    command = commands.add_parser(
        "identifiers",
        help="a second detector that reads the first one's signed identifiers from a shared table, counted on"
        " FakeMeko (docs/shared-identifiers.md)",
    )
    command.add_argument(
        "--store", choices=("memory", "postgres"), default="memory",
        help="postgres: run the new rows on the PostgreSQL of RTA_DATABASE_URL too, in a schema of their own"
        " that is dropped afterwards, and compare (default: the table in memory only)",
    )  # fmt: skip
    command.add_argument(
        "--processes", type=int, default=None, metavar="N",
        help="how many worlds to replay at once (default: one per processor core, at most 4)",
    )  # fmt: skip
    command.add_argument(
        "--out", type=Path, default=Path("data/generated/identifiers"),
        help="output directory (default %(default)s, ignored by git)",
    )  # fmt: skip
    command.set_defaults(handler=_identifiers)


def _identifiers(args: argparse.Namespace) -> int:
    import os

    from rta import commands
    from rta.detect import second_identifiers
    from rta.store import StoreError
    from rta.world.generator import dumps_json

    processes = args.processes if args.processes is not None else min(4, os.cpu_count() or 1)
    if processes < 1:
        print("--processes needs at least 1")
        return 2
    settings = None
    if args.store == "postgres" and (settings := commands.settings_or_report()) is None:
        return 2
    print(f"replaying {len(second_identifiers.SEEDS)} development worlds of two kinds ...", flush=True)
    try:
        counted = second_identifiers.study(processes=processes, settings=settings)
    except StoreError as exc:
        print(exc)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "shared-identifiers.json").write_bytes(dumps_json(counted))
    same = _print(counted)
    print(f"written to {args.out / 'shared-identifiers.json'}")
    return 0 if same else 1


def _print(counted: Mapping[str, Any]) -> bool:
    """Print the counts; False if PostgreSQL and the table in memory gave different runs."""
    differ = 0
    for kind, words in KINDS.items():
        total = counted["kinds"][kind]["total"]
        caught = f"caught of {total['campaigns']}"
        flagged = f"genuine flagged of {total['genuine_customers']}"
        print(f"\n{words}\n{'after the handover':<40}{caught:>15}{flagged:>28}")
        for row, name in ROWS.items():
            print(f"{name:<40}{total['caught'][row]:>15}{total['genuine_flagged'][row]:>28}")
        for row, found in (total["postgres_against_memory"] or {}).items():
            differ += found["decisions_that_differ"] + found["traces_that_differ"]
            print(
                f"{ROWS[row][:3]} on PostgreSQL {counted['postgres_version']} and in memory:"
                f" {found['decisions_that_differ']} of {found['decisions']} decisions and"
                f" {found['traces_that_differ']} of {found['traces']} trace lines differ"
            )
    print("\nExploratory, on development worlds with rules agents and FakeMeko: not a result of the study.")
    return not differ
