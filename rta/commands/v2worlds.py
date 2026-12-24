"""``rta v2worlds``: check the v2 scenario manifests and generate v2 calibration worlds.

Only calibration worlds (v2/cal/01-08) can be generated. Every v2 test world is refused before
anything is built or written (rta.world.v2.gate): the v2 plan stopped at its calibration, so
there is no v2 freeze record and no test world opens. See docs/v2-worlds.md.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    v2 = commands.add_parser(
        "v2worlds", help="check the v2 scenario manifests and generate v2 calibration worlds"
    ).add_subparsers(dest="v2worlds_command", required=True)
    check = v2.add_parser("check", help="the overlap check of the committed v2 manifests (builds nothing)")
    check.set_defaults(handler=_check)
    listing = v2.add_parser("list", help="every v2 scenario with its seed, pool and wave-3 families")
    listing.set_defaults(handler=_list)
    generate = v2.add_parser("generate", help="write v2 calibration worlds (test worlds are refused)")
    which = generate.add_mutually_exclusive_group(required=True)
    which.add_argument("--scenarios", type=_ids, help="scenario list, e.g. v2/cal/01,v2/cal/02")
    which.add_argument("--all-calibration", action="store_true", help="every calibration world, v2/cal/01-08")
    generate.add_argument("--out", type=Path, default=Path("data/generated/v2"), help="output directory")
    generate.set_defaults(handler=_generate)


def _ids(text: str) -> list[str]:
    from rta.world.v2.scenarios import UnknownScenarioError, parse_id

    ids = [part.strip() for part in text.split(",")]
    try:
        for sid in ids:
            parse_id(sid)
    except UnknownScenarioError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
    return list(dict.fromkeys(ids))


def _check(args: argparse.Namespace) -> int:
    from rta.world.v2.scenarios import ManifestError, load_scenarios

    try:
        scenarios = load_scenarios()
    except ManifestError as exc:
        print(f"v2 manifests FAIL the overlap check: {exc}")
        return 1
    cal = [s for s in scenarios if s.split == "cal"]
    test = [s for s in scenarios if s.split == "test"]
    print(
        f"v2 manifests pass the overlap check: {len(cal)} calibration and {len(test)} test scenarios share "
        "no world, seed, novel family or infrastructure pool."
    )
    return 0


def _list(args: argparse.Namespace) -> int:
    from rta.world.v2.scenarios import load_scenarios

    for s in load_scenarios():
        print(f"{s.id}  seed {s.seed}  pool {s.pool}  wave 3: {', '.join(s.wave3_families)}")
    return 0


def _generate(args: argparse.Namespace) -> int:
    from rta.world.generator import write_world
    from rta.world.v2.gate import ScenarioNotAllowedError, check_generation_allowed
    from rta.world.v2.generator import generate
    from rta.world.v2.scenarios import calibration_scenarios

    ids = [s.id for s in calibration_scenarios()] if args.all_calibration else args.scenarios
    # Every scenario is checked before any is built, so a refused one leaves no partial output.
    try:
        for sid in ids:
            check_generation_allowed(sid)
    except ScenarioNotAllowedError as exc:
        print(exc)
        return 2
    for sid in ids:
        world = generate(sid)
        directory = args.out / sid.removeprefix("v2/").replace("/", "-")
        write_world(world, directory)
        manifest = world.manifest
        print(
            f"{sid}: {manifest['events']} events ({manifest['attack_events']} attack), "
            f"{manifest['campaigns']} campaigns -> {directory}"
        )
    return 0
