"""``rta pilot``: the protocol's primary comparison on the development worlds 100-119."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    pilot = commands.add_parser(
        "pilot",
        help="compare two memory modes on the development worlds as the protocol's primary test does",
    )
    pilot.add_argument(
        "--baseline", choices=("off", "signals", "patterns"), default="off",
        help="arm compared against (default off, the shape of arm A)",
    )  # fmt: skip
    pilot.add_argument(
        "--treatment", choices=("off", "signals", "patterns"), default="patterns",
        help="arm tested (default patterns, the shape of arm C)",
    )  # fmt: skip
    pilot.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/pilot"),
        help="output directory (default data/generated/pilot, ignored by git)",
    )
    pilot.set_defaults(handler=_pilot)


def _pilot(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.config import MekoMode
    from rta.detect.pilot import run_pilot

    if args.baseline == args.treatment:
        print("--baseline and --treatment must differ")
        return 2
    settings = settings_or_report()
    if settings is None:
        return 2
    if settings.meko_mode is not MekoMode.FAKE:
        print("rta pilot uses FakeMeko only; set RTA_MEKO_MODE=fake (the default).")
        return 2
    # Rules agents only: model agents over 22 worlds and two arms would take days of CLI calls.
    report = asyncio.run(
        run_pilot(
            args.out, baseline=args.baseline, treatment=args.treatment, agents="rules", settings=settings
        )
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "pilot.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8")
    print(_render(report))
    print(f"written to {args.out / 'pilot.json'}")
    return 0


def _render(report: dict) -> str:
    a, c = report["baseline"], report["treatment"]
    cut = report["cutoffs"]
    lines = [
        f"development worlds {report['worlds'][0]['seed']}-{report['worlds'][-1]['seed']},"
        " rules agents, FakeMeko; not a result (development worlds, before the tuning freeze)",
        f"cutoffs fitted on seeds 0-1 at 5%: {a} {cut[a]}, {c} {cut[c]}",
        f"{'seed':>4}  {a:>8}  {c:>8}  {'d':>3}  {'FP ' + a:>10}  {'FP ' + c:>10}",
    ]
    for r in report["worlds"]:
        lines.append(
            f"{r['seed']:>4}  {r[a]:>6}/{r['campaigns']}  {r[c]:>6}/{r['campaigns']}  {r['d']:>3}"
            f"  {r[a + '_benign_fp']:>10}  {r[c + '_benign_fp']:>10}"
        )
    rate = report["benign_fp_rate"]
    cells = report["cells"]
    lines += [
        f"wave 2 caught before completion: {a} {report['caught'][a]}, {c} {report['caught'][c]}"
        f" of {report['campaigns']} (lift {report['lift_pp']:+.1f} pp)",
        f"campaign cells: both {cells.get('both', 0)}, only {c} {cells.get('only_treatment', 0)},"
        f" only {a} {cells.get('only_baseline', 0)}, neither {cells.get('neither', 0)}",
        f"exact two-sided sign-flip p over worlds: {report['sign_flip_p']:.6f}",
        f"pooled benign false positives: {a} {rate[a] * 100:.1f}%, {c} {rate[c] * 100:.1f}%;"
        f" false-alarm guard (at most 1 pp more) {'passes' if report['guard_passes'] else 'fails'}",
        f"worlds where {c} is more than 1 pp above {a}: "
        f"{', '.join(map(str, report['worlds_over_guard_margin'])) or 'none'}",
        f"worlds over {report['budget'] * 100:g}%: {a} {report['worlds_over_budget'][a]},"
        f" {c} {report['worlds_over_budget'][c]}",
    ]
    return "\n".join(lines)
