"""``rta eval``: the evaluation harness on the development worlds (before the tuning freeze)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    ev = commands.add_parser(
        "eval",
        help="fit every arm on the tuning worlds, run the evaluation worlds and run the protocol's tests",
    )
    ev.add_argument(
        "--arms", default="B0,A,B,C",
        help="comma-separated arms (B0, A, B, C, D, D-naive; default B0,A,B,C)",
    )  # fmt: skip
    ev.add_argument(
        "--seeds", type=_seeds, default=None,
        help="evaluation worlds, e.g. 100-119 or 100,101 (default the development worlds 100-119)",
    )  # fmt: skip
    ev.add_argument(
        "--agents", choices=("rules", "arm"), default="rules",
        help="rules (default): every arm uses the rules agents, its development shape, at no cost;"
        " arm: each arm's own agents (A-D call Claude Opus through the local Claude Code CLI)",
    )  # fmt: skip
    ev.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/eval"),
        help="output directory for eval.json and eval.md (default data/generated/eval, ignored by git);"
        " the replays themselves run in a temporary directory that is deleted afterwards",
    )
    ev.set_defaults(handler=_eval)


def _seeds(text: str) -> tuple[int, ...]:
    seeds: list[int] = []
    try:
        for part in text.split(","):
            if "-" in part:
                lo, hi = (int(x) for x in part.split("-", 1))
                if lo > hi:
                    raise argparse.ArgumentTypeError(f"a range must go up, like 100-119; got {part!r}")
                seeds.extend(range(lo, hi + 1))
            else:
                seeds.append(int(part))
    except ValueError:
        raise argparse.ArgumentTypeError(f"seeds must look like 100-119 or 100,101; got {text!r}") from None
    if not seeds:
        raise argparse.ArgumentTypeError("no seeds given")
    repeated = sorted({s for s in seeds if seeds.count(s) > 1})
    if repeated:
        # Worlds are the independent units of every test: a world counted twice is refused.
        raise argparse.ArgumentTypeError(
            f"each world may appear only once; repeated: {', '.join(map(str, repeated))}"
        )
    return tuple(seeds)


def _eval(args: argparse.Namespace) -> int:
    import asyncio
    import sys

    # The report is ASCII, but a path or an argument echoed back may not be: never let a console
    # that cannot encode a character (cp1250 on Windows) crash the command.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="replace")

    from rta.commands import settings_or_report
    from rta.config import MekoMode
    from rta.detect.run import DEVELOPMENT_SEEDS
    from rta.eval import arm_by_name, run_eval
    from rta.eval.report import render

    try:
        arms = [arm_by_name(name.strip()).name for name in args.arms.split(",") if name.strip()]
    except ValueError as exc:
        print(exc)
        return 2
    seeds = args.seeds or DEVELOPMENT_SEEDS
    outside = [s for s in seeds if s not in DEVELOPMENT_SEEDS]
    if outside:
        print(
            "rta eval runs the development worlds 100-119 only until the tuning freeze; "
            f"not allowed: {', '.join(map(str, outside))}"
        )
        return 2
    settings = settings_or_report()
    if settings is None:
        return 2
    if settings.meko_mode is not MekoMode.FAKE:
        print("rta eval uses FakeMeko only for now; set RTA_MEKO_MODE=fake (the default).")
        return 2
    report = asyncio.run(
        run_eval(
            arms=arms,
            seeds=seeds,
            agents="rules" if args.agents == "rules" else None,
            settings=settings,
        )
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "eval.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8")
    text = render(report)
    (args.out / "eval.md").write_text(text + "\n", "utf-8")
    print(text)
    print(f"written to {args.out / 'eval.json'} and {args.out / 'eval.md'}")
    return 0
