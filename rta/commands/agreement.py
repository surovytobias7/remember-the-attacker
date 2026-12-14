"""``rta agreement``: FakeMeko's agreement with live Meko on one arm's runs of one world (step 6 of
"How many worlds run live"; ``rta.eval.agreement``, docs/agreement.md). It reads two existing run
directories and makes no Meko or model call."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    agreement = commands.add_parser(
        "agreement",
        help="FakeMeko's agreement with live Meko (retrieval hit@3, decision agreement) from two runs",
    )
    agreement.add_argument("--fake", type=Path, required=True, help="the FakeMeko run's directory")
    agreement.add_argument("--live", type=Path, required=True, help="the live run's directory")
    agreement.add_argument("--seed", type=int, required=True, help="the world both runs replayed")
    agreement.add_argument("--arm", default="C", help="the arm both runs are of (default C)")
    agreement.add_argument(
        "--agents", choices=("rules", "model"), default=None,
        help="the runs' channel agents, if not the arm's own (rules shape: development only)",
    )  # fmt: skip
    agreement.add_argument("--tau-fake", type=int, default=None, help="the arm's τ on FakeMeko")
    agreement.add_argument("--tau-live", type=int, default=None, help="the arm's τ on live Meko")
    agreement.add_argument(
        "--frozen", action="store_true",
        help="read both τ from the freeze record; the world must be in its live replication",
    )  # fmt: skip
    agreement.add_argument(
        "--stand-in", action="store_true",
        help="let a FakeMeko run or dry run stand in for the live run (development, tests; says so)",
    )  # fmt: skip
    agreement.add_argument(
        "--out", type=Path, default=Path("data/generated/agreement"),
        help="output directory (default data/generated/agreement, ignored by git)",
    )  # fmt: skip
    agreement.set_defaults(handler=_agreement)


def _taus(args: argparse.Namespace, arm_name: str) -> tuple[int, int] | str:
    """Both τ, or why they cannot be had."""
    if not args.frozen:
        if args.tau_fake is None or args.tau_live is None:
            return "give --tau-fake and --tau-live, or --frozen after the tuning freeze"
        return args.tau_fake, args.tau_live
    if args.tau_fake is not None or args.tau_live is not None:
        return "--frozen reads both τ from the freeze record: give no --tau-fake or --tau-live"
    if args.stand_in or args.agents is not None:
        return "--frozen compares the arm's own runs on both backends: no --stand-in or --agents"
    if arm_name != "C":
        return "--frozen reports step 6's agreement, which is arm C's (the live replication's arm)"
    from rta import freeze

    try:
        record = freeze.load_record()
    except freeze.FreezeRecordError as exc:
        return str(exc)
    if record is None:
        return "there is no tuning freeze record yet"
    if record.live_replication is None or args.seed not in record.live_replication.seeds:
        return f"world {args.seed} is not in the freeze record's live replication"
    try:
        return record.tau(arm_name, "fake"), record.tau(arm_name, "live")
    except KeyError as exc:
        return str(exc.args[0])


def _agreement(args: argparse.Namespace) -> int:
    from rta.eval.agreement import AgreementError, compare, render
    from rta.eval.arms import arm_by_name

    try:
        arm = arm_by_name(args.arm).with_agents(args.agents)
    except ValueError as exc:
        print(exc)
        return 2
    taus = _taus(args, arm.name)
    if isinstance(taus, str):
        print(f"rta agreement refused: {taus}")
        return 2
    try:
        report = compare(
            args.fake, args.live, arm=arm, seed=args.seed, tau_fake=taus[0], tau_live=taus[1],
            stand_in=args.stand_in,
        )  # fmt: skip
    except (AgreementError, ValueError) as exc:  # ValueError: a seed no run may use
        print(f"rta agreement refused: {exc}")
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"agreement-seed-{args.seed}-{arm.name}-{arm.agents}.json"
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8")
    print(render(report))
    print(f"written to {path}")
    return 0
