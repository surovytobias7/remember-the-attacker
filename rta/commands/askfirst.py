"""``rta askfirst``: ask for more proof instead of blocking when an exact match is all the detector has,
counted on development worlds with rules agents and FakeMeko (docs/ask-on-exact-match.md)."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

NAMES = {
    "memory": "today, with memory",
    "variant": "variant",
    "variant_without_point_4": "  without point 4",
    "variant_own_weight_4": "  own weight 4 enough",
    "off": "without memory",
    "blocklist": "with a blocklist",
}


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "askfirst",
        help="ask for more proof instead of blocking when only an exact match speaks: attacks lost and"
        " customers spared (development worlds, FakeMeko, docs/ask-on-exact-match.md)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/askfirst"),
        help="output directory (default %(default)s, ignored by git)",
    )
    parser.set_defaults(handler=_askfirst)


def _askfirst(args: argparse.Namespace) -> int:
    import asyncio

    from rta.detect.asking import study
    from rta.world.generator import dumps_json

    # Rules agents and FakeMeko only, built without settings: nothing here spends quota.
    report = asyncio.run(study())
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "ask-on-exact-match.json"
    path.write_bytes(dumps_json(report))
    print(render(report))
    print(f"written to {path}")
    return 0


def render(report: Mapping[str, Any]) -> str:
    lines = [
        f"development worlds {report['seeds'][0]}-{report['seeds'][-1]}, rules agents, FakeMeko, cutoff"
        f" {report['cutoff']}; exploratory, on the worlds that suggested the variant",
        f"{'share':<7}{'detector':<22}{'returning':>10}{'all':>5}{'best case':>11}"
        f"{'genuine flagged':>17}{'blocked':>9}{'held':>6}{'asked':>7}"
        f"{'colliding flagged':>19}{'blocked':>9}{'asked':>7}",
    ]
    for share, row in report["shares"].items():
        for name, words in NAMES.items():
            found = row["detectors"][name]
            attacks, genuine, own = found["attacks"], found["genuine"], found["colliding"]
            lines.append(
                f"{share:<7}{words:<22}{attacks['returning_caught']:>10}{attacks['all_caught']:>5}"
                f"{attacks['best_case']['returning']:>11}"
                f"{genuine['flagged']:>17}{genuine['blocked']:>9}{genuine['held_only']:>6}{genuine['asked']:>7}"
                f"{own['flagged']:>19}{own['blocked']:>9}{own['asked']:>7}"
            )
    lines.append("returning attacks (of 120) that the variant loses at 5%:")
    for r in report["shares"]["5%"]["detectors"]["variant"]["lost"]:
        if r["wave"] == 2:
            lines.append(
                f"  world {r['seed']} {r['campaign_id']} {r['playbook']}: {', '.join(r['identifiers'])};"
                f" own signs: {', '.join(r['own_signals_before_the_harm']) or 'none'};"
                f" first flag now: {r['first_flag_now']}; attacker can answer: {r['attacker_can_answer']}"
            )
    return "\n".join(lines)
