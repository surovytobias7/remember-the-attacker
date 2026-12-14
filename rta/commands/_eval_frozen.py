"""``rta eval --frozen``: the command line of ``rta.eval.frozen``. It replays nothing, so it takes
none of the replay options: no worlds (the freeze record names them), no rules shape and no model
client (each arm's own agents' runs are read)."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from pathlib import Path


def eval_frozen(args: argparse.Namespace, publish: Callable[[Path, dict[str, str]], None]) -> int:
    from rta.eval import arm_by_name
    from rta.eval.frozen import FrozenEvalError, run_frozen_eval
    from rta.eval.report import render

    if not args.frozen:
        print("--runs is read only with --frozen")
        return 2
    if args.runs is None:
        print("rta eval --frozen needs --runs: the directory of every arm's run of every reported world")
        return 2
    if args.seeds is not None:
        print("rta eval --frozen takes no --seeds: the freeze record names the reported worlds")
        return 2
    if args.agents is not None:
        print("rta eval --frozen takes no --agents: it reads the runs of each arm's own agents")
        return 2
    try:
        arms = [arm_by_name(name.strip()).name for name in args.arms.split(",") if name.strip()]
        report = run_frozen_eval(args.runs, arms=arms)
    except FrozenEvalError as exc:
        print(f"rta eval --frozen refused: {exc}")
        return 2
    except ValueError as exc:  # an unknown arm
        print(exc)
        return 2
    text = render(report)
    publish(
        args.out, {"eval.json": json.dumps(report, indent=2, sort_keys=True) + "\n", "eval.md": text + "\n"}
    )
    print(text)
    print(f"written to {args.out / 'eval.json'} and {args.out / 'eval.md'}")
    return 0
