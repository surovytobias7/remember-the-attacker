"""``rta exchange``: two detectors that teach each other over Meko, told on one world, or counted on all
(docs/exchange.md). FakeMeko only."""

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
    "alone": "each detector alone",
    "a_to_b": "one way, A to B",
    "b_to_a": "one way, B to A",
    "exchange": "exchange",
    "plain_list": "the exchange with a plain list for Meko",
    "one_detector": "one detector for both banks",
    "wrong_confirmation": "the exchange with a wrong confirmation",
    "withdrawn": "the same, withdrawn and planted again",
}


def register(commands: argparse._SubParsersAction) -> None:
    exchange = commands.add_parser(
        "exchange",
        help="two detectors that teach each other over Meko and take back what was wrong, on FakeMeko"
        " (docs/exchange.md)",
    )
    exchange.add_argument(
        "--count", action="store_true", help="count it on all development worlds, instead of one as a story"
    )
    exchange.add_argument(
        "--complete-turns", action="store_true",
        help="with the story: each detector also keeps its whole decisions in Meko, with who taught it, and"
        " the one of point 3 is read back from there",
    )  # fmt: skip
    exchange.add_argument(
        "--processes", type=int, default=None, metavar="N",
        help="with --count: how many worlds to replay at once (default: one per processor core, at most 4)",
    )  # fmt: skip
    exchange.add_argument(
        "--out", type=Path, default=Path("data/generated/exchange"),
        help="with --count: output directory (default %(default)s, ignored by git)",
    )  # fmt: skip
    exchange.set_defaults(handler=_exchange)


def _exchange(args: argparse.Namespace) -> int:
    if args.count:
        if args.complete_turns:
            print("--complete-turns goes with the story, not with --count")
            return 2
        return _count(args)
    from rta.detect import exchange_story as story

    print(f"world {story.SEED}, no reuse; two banks, two detectors, a process for each", flush=True)
    kept = None
    if args.complete_turns:
        told, processes, kept = story.run_whole()
    else:
        told, processes = story.run()
    print(
        "the two processes: " + ", ".join(f"{story.BANKS[name]} {pid}" for name, pid in processes.items())
        + ". They share only Meko (here FakeMeko, over a local pipe).\n"
    )  # fmt: skip
    print("\n".join(story.lines(told)))
    if kept is not None:
        print("\n" + "\n".join(story.kept_lines(kept)))
    print("\nOne chosen development world, with rules agents. What it brings on all: docs/exchange.md")
    return 0


def _count(args: argparse.Namespace) -> int:
    import os

    from rta.detect import exchange_count
    from rta.detect.noreuse import SEEDS
    from rta.world.generator import dumps_json

    processes = args.processes if args.processes is not None else min(4, os.cpu_count() or 1)
    if processes < 1:
        print("--processes needs at least 1")
        return 2
    print(f"replaying {len(SEEDS)} development worlds of two kinds in eight ways ...", flush=True)
    counted = exchange_count.study(processes=processes)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "exchange.json").write_bytes(dumps_json(counted))
    _print(counted)
    print(f"written to {args.out / 'exchange.json'}")
    return 0


def _print(counted: Mapping[str, Any]) -> None:
    for kind, words in KINDS.items():
        total = counted["kinds"][kind]["total"]
        caught = f"caught of {total['campaigns']}"
        flagged = f"genuine flagged of {total['genuine_customers']}"
        print(f"\n{words}\n{'':<40}{caught:>15}{flagged:>28}")
        for row, name in ROWS.items():
            print(f"{name:<40}{total['caught'][row]:>15}{total['genuine_flagged'][row]:>28}")
        wrong = total["wrong_confirmation"]
        after = wrong["genuine_flagged_after"]
        print(
            f"a wrong confirmation in {wrong['worlds']} worlds; genuine customers flagged after the time of"
            f" its withdrawal: {after['exchange']} without it, {after['wrong_confirmation']} if it stands,"
            f" {after['withdrawn']} if it is withdrawn"
        )
    if found := counted["example"]:
        print(f"\nexample: world {found['seed']}, {found['kind']}, campaign {found['campaign_id']}")
    print("\nExploratory, on development worlds with rules agents and FakeMeko: not a result of the study.")
