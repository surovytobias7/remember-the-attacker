"""What the live runs outside the study have in common on the command line: ``rta showcase``, ``rta
library``, ``rta noreuse``, ``rta secondlive`` and ``rta searchprobe`` (their frame is
``rta.detect.showcase``). A helper module, not a command."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rta.commands._live import _reading

if TYPE_CHECKING:
    from rta.detect.preflight import Line


def add_options(
    parser: argparse.ArgumentParser, name: str, *, again: str = "an earlier one", new_datapacks: bool = True
) -> None:
    parser.add_argument(
        "--check", action="store_true",
        help="only say what would refuse the live run now: no Meko call, and no record written",
    )  # fmt: skip
    parser.add_argument(
        "--live-confirm", action="store_true",
        help="run on live Meko (RTA_MEKO_MODE=live): spends quota. Without it nothing leaves the machine",
    )  # fmt: skip
    if new_datapacks:
        parser.add_argument(
            "--datapacks", type=_count, default=None, metavar="N",
            help="how many datapacks the Meko portal lists now (needed for the live run)",
        )  # fmt: skip
    parser.add_argument(
        "--portal", action="append", default=[], type=_reading, metavar="BUCKET=N",
        help="the portal's count this month for a bucket, if it shows one: the ledger takes the larger",
    )  # fmt: skip
    parser.add_argument(
        "--again", default=None, metavar="REASON", help=f"why the {name} runs once more after {again}"
    )
    parser.add_argument(
        "--out", type=Path, default=Path("data/generated") / name,
        help="the folder of the run's own folder (default %(default)s, ignored by git)",
    )  # fmt: skip


def _count(text: str) -> int:
    return _reading(f"N={text}")[1]


def print_check(lines: Sequence[Line], name: str, minutes: int) -> int:
    for line in lines:
        print(f"{line.state:<6}{line.name}: {line.detail}")
    if any(line.state == "NO" for line in lines):
        print(f"The live {name} would be refused; nothing would be spent.")
        return 1
    print(f"The live {name} may start now. It takes about {minutes} minutes.")
    return 0


def print_calls(record: Mapping[str, Any], *, live: bool) -> None:
    from rta.memory.ledger import MONTHLY_CAPS, TOOL_BUCKETS

    print(f"{record['run_id']}: {record['status']} on {'live Meko' if live else 'FakeMeko (a dry run)'}")
    print(f"\n{'quota bucket':<16}{'calls':>7}{'allocation':>12}{'monthly cap':>13}")
    for bucket, cap in MONTHLY_CAPS.items():
        if record["used"][bucket] or record["allocation"][bucket]:
            print(f"{bucket:<16}{record['used'][bucket]:>7}{record['allocation'][bucket]:>12}{cap:>13}")
    free = {tool: n for tool, n in record["calls"].items() if tool not in TOOL_BUCKETS}
    print("not metered:    " + ", ".join(f"{tool} {n}" for tool, n in free.items()))
