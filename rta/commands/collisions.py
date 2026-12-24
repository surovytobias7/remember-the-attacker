"""``rta collisions``: genuine customers who meet a remembered attacker identifier, counted on development
worlds with rules agents and FakeMeko (docs/shared-identifier-stress.md)."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

NAMES = {"off": "without memory", "memory": "with memory", "blocklist": "with a blocklist"}


def register(commands: argparse._SubParsersAction) -> None:
    collisions = commands.add_parser(
        "collisions",
        help="genuine customers who use a remembered attacker's account, server or device: how many are"
        " flagged (development worlds, FakeMeko, docs/shared-identifier-stress.md)",
    )
    collisions.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/collisions"),
        help="output directory (default %(default)s, ignored by git)",
    )
    collisions.set_defaults(handler=_collisions)


def _collisions(args: argparse.Namespace) -> int:
    import asyncio

    from rta.detect.collisions import study
    from rta.world.generator import dumps_json

    # Rules agents and FakeMeko only, built without settings: nothing here spends quota.
    report = asyncio.run(study())
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "collisions.json"
    path.write_bytes(dumps_json(report))
    print(render(report))
    print(f"written to {path}")
    return 0


def render(report: Mapping[str, Any]) -> str:
    lines = [
        f"development worlds {report['seeds'][0]}-{report['seeds'][-1]}, rules agents, FakeMeko, cutoff"
        f" {report['cutoff']}; exploratory, not a result of the study",
        f"{'collisions':<12}{'detector':<18}{'wave 2':>9}{'wave 1':>9}{'genuine flagged':>17}"
        f"{'colliding':>11}{'flagged':>9}{'blocked':>9}{'step-up':>9}{'anyway':>8}"
        "  wave 2 at most 1% / 2% / 5% flagged",
    ]
    for row in report["settings"]:
        for name, words in NAMES.items():
            found = row["detectors"][name]
            own = found["colliding"]
            stricter = " / ".join(
                f"{s['wave2_caught']} ({s['cutoff']})" if s["possible"] else "none"
                for s in found["stricter"].values()
            )
            lines.append(
                f"{row['name']:<12}{words:<18}{found['wave2_caught']:>9}{found['wave1_caught']:>9}"
                f"{found['genuine_flagged']:>17}{row['colliding']['customers']:>11}{own['flagged']:>9}"
                f"{own['blocked']:>9}{own['stepped_up_only']:>9}{own['flagged_anyway']:>8}  {stricter}"
            )
    return "\n".join(lines)
