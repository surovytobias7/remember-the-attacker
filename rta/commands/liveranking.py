"""``rta liveranking``: what live Meko's lower score for a memory with every word of the question costs the
detector, and what one more word in the question gives back, counted on FakeMeko (docs/live-ranking.md).
``rta.detect.live_ranking`` does the work."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

KINDS = {"normal": "normal worlds", "no_reuse": "worlds without reused identifiers"}
DETECTORS = {
    "one_detector": "one detector",
    "second_detector": "the second detector, with the signed patterns",
}
SEARCHES = {
    "as_now": "(1) as now",
    "measured": "(2) the measured score",
    "measured_and_extra_word": "(3) and the extra word",
    "published": "(4) check: mem0's words and numbers",
}


def register(commands: argparse._SubParsersAction) -> None:
    ranking = commands.add_parser(
        "liveranking",
        help="what live Meko's search order costs the detector, and one more word in the question, counted on"
        " FakeMeko (docs/live-ranking.md)",
    )
    ranking.add_argument(
        "--processes", type=int, default=None, metavar="N",
        help="how many worlds to replay at once (default: one per processor core, at most 4)",
    )  # fmt: skip
    ranking.add_argument(
        "--out", type=Path, default=Path("data/generated/liveranking"),
        help="output directory (default %(default)s, ignored by git)",
    )  # fmt: skip
    ranking.set_defaults(handler=_ranking)


def _ranking(args: argparse.Namespace) -> int:
    import os

    from rta.detect import live_ranking
    from rta.world.generator import dumps_json

    processes = args.processes if args.processes is not None else min(4, os.cpu_count() or 1)
    if processes < 1:
        print("--processes needs at least 1")
        return 2
    print(
        f"replaying {len(live_ranking.SEEDS)} development worlds of two kinds in eight ways ...", flush=True
    )
    counted = live_ranking.study(processes=processes)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "live-ranking.json").write_bytes(dumps_json(counted))
    _print(counted)
    print(f"written to {args.out / 'live-ranking.json'}")
    return 0


def _print(counted: Mapping[str, Any]) -> None:
    print("signals that hold every word: questions with one stored, and answers that held one")
    for detector, who in DETECTORS.items():
        for kind, where in KINDS.items():
            total = counted["kinds"][kind]["total"][detector]
            caught = f"caught of {total['campaigns']}"
            flagged = f"genuine flagged of {total['genuine_customers']}"
            print(f"\n{who}, {where}, after the handover")
            print(f"{'':<38}{'every word':>14}{caught:>15}{flagged:>26}")
            for search, name in SEARCHES.items():
                found = total["every_word"][search]["signals"]
                back = f"{found['came_back']} of {found['one_stored']}"
                print(
                    f"{name:<38}{back:>14}{total['caught'][search]:>15}{total['genuine_flagged'][search]:>26}"
                )
    print(f"\nthe extra word: {counted['reading']['the_extra_word']}")
    print("Exploratory, on development worlds with rules agents and FakeMeko: not a result of the study.")
