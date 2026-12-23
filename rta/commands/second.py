"""``rta second``: what a second detector gets from the first one when Meko's datapacks are all they share,
counted on FakeMeko (docs/second-detector.md). ``rta.detect.second`` does the work."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

KINDS = {
    "normal": "normal worlds: the returning attackers reuse a part of their identifiers",
    "no_reuse": "no reuse: they reuse none",
}
ROWS = {
    "one_detector": "one detector that ran all the time",
    "without_meko": "(a) second detector, without Meko",
    "no_rebuild": "(c) with Meko, no rebuild",
    "rebuild": "(b) with Meko and the rebuild",
    "rebuild_and_identifiers": "(d) as (b), and the exact identifiers",
    "plain_list": "(e) as (b), a plain list for Meko",
}


def register(commands: argparse._SubParsersAction) -> None:
    second = commands.add_parser(
        "second",
        help="a second detector that shares only Meko's datapacks with the first one, counted on FakeMeko"
        " (docs/second-detector.md)",
    )
    second.add_argument(
        "--processes", type=int, default=None, metavar="N",
        help="how many worlds to replay at once (default: one per processor core, at most 4)",
    )  # fmt: skip
    second.add_argument(
        "--out", type=Path, default=Path("data/generated/second"),
        help="output directory (default %(default)s, ignored by git)",
    )  # fmt: skip
    second.set_defaults(handler=_second)


def _second(args: argparse.Namespace) -> int:
    import os

    from rta.detect import second
    from rta.world.generator import dumps_json

    processes = args.processes if args.processes is not None else min(4, os.cpu_count() or 1)
    if processes < 1:
        print("--processes needs at least 1")
        return 2
    print(f"replaying {len(second.SEEDS)} development worlds of two kinds in six ways ...", flush=True)
    counted = second.study(processes=processes)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "second-detector.json").write_bytes(dumps_json(counted))
    _print(counted)
    print(f"written to {args.out / 'second-detector.json'}")
    return 0


def _print(counted: Mapping[str, Any]) -> None:
    for kind, words in KINDS.items():
        total = counted["kinds"][kind]["total"]
        caught = f"caught of {total['campaigns']}"
        flagged = f"genuine flagged of {total['genuine_customers']}"
        print(f"\n{words}\n{'after the handover':<40}{caught:>15}{flagged:>28}")
        for row, name in ROWS.items():
            print(f"{name:<40}{total['caught'][row]:>15}{total['genuine_flagged'][row]:>28}")
    found = counted["example"]
    who, scores = found["patterns"][0], found["scores"]
    lines = (
        f"example: world {found['seed']}, no reuse, campaign {found['campaign_id']} at {found['event_id']}",
        f"the second detector recalled {who['pattern_id']}: {who['confirmed_by']['feed_id']}, signed by"
        f" {who['confirmed_by']['run']}",
        f"{found['action']} at score {scores['rebuild']}, {found['minutes_before_the_harm']} minutes before"
        " the harm",
        f"the same event: {scores['no_rebuild']} without the rebuild, {scores['without_meko']} without Meko;"
        f" {counted['cutoff']} flags",
    )
    print("\n" + "\n".join(lines))
    print("\nExploratory, on development worlds with rules agents and FakeMeko: not a result of the study.")
