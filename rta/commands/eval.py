"""``rta eval``: the evaluation harness on the development worlds (before the tuning freeze), and
``rta eval --frozen``, which scores the reported worlds from the freeze record and existing runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rta.commands._model import add_model_arguments


def register(commands: argparse._SubParsersAction) -> None:
    ev = commands.add_parser(
        "eval",
        help="fit every arm on the tuning worlds, run the evaluation worlds and run the protocol's tests",
    )
    ev.add_argument(
        "--arms", default="B0,A,B,C,D,D-naive",
        help="comma-separated arms (default all six: B0, A, B, C, D, D-naive; D and D-naive run for H6 only)",
    )  # fmt: skip
    ev.add_argument(
        "--seeds", type=_seeds, default=None,
        help="evaluation worlds, e.g. 100-119 or 100,101 (default the development worlds 100-119)",
    )  # fmt: skip
    ev.add_argument(
        "--agents", choices=("rules", "arm"), default=None,
        help="rules (default): every arm uses the rules agents, its development shape, at no cost;"
        " arm: each arm's own agents (A-D call Claude Opus through the local Claude Code CLI)",
    )  # fmt: skip
    ev.add_argument(
        "--frozen", action="store_true",
        help="after the tuning freeze: score the reported worlds from the freeze record's tau and the"
        " existing run records under --runs, with no replay, no refit and no model or Meko call",
    )  # fmt: skip
    ev.add_argument(
        "--runs", type=Path, default=None,
        help="with --frozen: the directory holding every arm's run of every reported world"
        " (docs/evaluation-harness.md)",
    )  # fmt: skip
    ev.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/eval"),
        help="output directory for eval.json and eval.md (default data/generated/eval, ignored by git);"
        " the replays run in memory and write nothing else",
    )
    add_model_arguments(ev)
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

    if args.frozen or args.runs is not None:
        from rta.commands._eval_frozen import eval_frozen

        return eval_frozen(args, _publish)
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
    from rta.commands._model import client_from_args
    from rta.detect.claude_cli import ModelRunFailed

    client = None
    args.agents = args.agents or "rules"
    if args.agents == "arm" and any(arm_by_name(name).agents == "model" for name in arms):
        client = client_from_args(args)
        if client is None:
            return 3
    try:
        report = asyncio.run(
            run_eval(
                arms=arms,
                seeds=seeds,
                agents="rules" if args.agents == "rules" else None,
                settings=settings,
                runner=client,
            )
        )
    except ModelRunFailed as exc:
        print(f"model run failed (infrastructure failure): {exc}")
        print("Start the same command again: answered calls are kept and not asked again.")
        print("Every attempt is logged under data/generated/model-calls/.")
        return 3
    if client is not None:
        report["model_calls"] = client.summary()
    text = render(report)
    _publish(
        args.out, {"eval.json": json.dumps(report, indent=2, sort_keys=True) + "\n", "eval.md": text + "\n"}
    )
    print(text)
    print(f"written to {args.out / 'eval.json'} and {args.out / 'eval.md'}")
    return 0


def _publish(out: Path, files: dict[str, str]) -> None:
    """Write the report's files as one generation: either all of them are replaced, or, if any
    replacement fails, the previous files are put back, so the pair never describes two runs."""
    import os

    out.mkdir(parents=True, exist_ok=True)
    staged = {}
    for name, text in files.items():
        staged[name] = out / f".{name}.new"
        staged[name].write_text(text, "utf-8")
    backups: dict[str, Path] = {}
    replaced: list[str] = []
    try:
        for name in files:
            target = out / name
            if target.exists():
                backups[name] = out / f".{name}.old"
                os.replace(target, backups[name])
            os.replace(staged[name], target)
            replaced.append(name)
    except OSError:
        # Put the previous generation back. A backup that cannot be restored stays on disk, next
        # to the report, rather than being deleted.
        for name in reversed(list(files)):
            if name in replaced:
                (out / name).unlink(missing_ok=True)
            if name in backups and backups[name].exists():
                os.replace(backups[name], out / name)
        raise
    else:
        for path in backups.values():
            path.unlink(missing_ok=True)
    finally:
        for path in staged.values():
            path.unlink(missing_ok=True)
