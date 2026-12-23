"""``rta noreusemodel``: the study's model agents on worlds whose returning attackers reuse no exact
identifier, without memory and with arm C's, on FakeMeko (docs/no-reuse-model.md).
``rta.detect.noreuse_model`` runs, ``rta.eval.noreuse_model`` counts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DEFAULT_OUT = Path("data/generated/noreuse-model")


def register(commands: argparse._SubParsersAction) -> None:
    cmd = commands.add_parser(
        "noreusemodel",
        help="model agents on worlds without reused identifiers, memory off and on, on FakeMeko"
        " (docs/no-reuse-model.md)",
    )
    sub = cmd.add_subparsers(dest="action", required=True)
    for name, text in (
        ("plan", "count the model calls of the 40 runs; makes none"),
        ("run", "make every run that is not complete, in order (spends model usage); resumes by itself"),
        ("status", "which runs are complete; shows no outcome"),
        ("score", "count the 40 complete runs; makes no call"),
    ):
        p = sub.add_parser(name, help=text)
        if name != "plan":
            p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder of the runs (%(default)s)")
        if name == "run":
            from rta.commands._model import DEFAULT_PARALLEL, _positive

            p.add_argument("--parallel", type=_positive, default=DEFAULT_PARALLEL,
                           help="model calls at a time (default %(default)s)")  # fmt: skip
        if name == "score":
            p.add_argument("--publish", type=Path, metavar="DOCS",
                           help="also write results/no-reuse-model.json and the page's result under this"
                           " docs folder")  # fmt: skip
    cmd.set_defaults(handler=_noreusemodel)


def _noreusemodel(args: argparse.Namespace) -> int:
    try:
        return {"plan": _plan, "run": _run, "status": _status, "score": _score}[args.action](args)
    except (OSError, ValueError, KeyError) as exc:
        print(f"rta noreusemodel refused: {type(exc).__name__}: {exc}")
        return 2


def _plan(_: argparse.Namespace) -> int:
    import asyncio

    from rta.detect.noreuse_model import plan

    rows = asyncio.run(plan())
    print(f"{'run':<34}{'case views':>12}{'calls':>8}")
    for row in rows:
        print(f"{row['run_id']:<34}{row['views']:>12}{row['calls']:>8}")
    for arm, words in (("A", "memory off"), ("C", "memory on")):
        print(f"arm {arm}, {words}: {sum(r['calls'] for r in rows if r['arm'] == arm):,} calls")
    print(f"all {len(rows)} runs: {sum(r['calls'] for r in rows):,} calls before retries; none was made now")
    return 0


def _run(args: argparse.Namespace) -> int:
    import asyncio

    from rta.commands._model import client_from_args
    from rta.detect import noreuse_model as runs
    from rta.detect.claude_cli import IsolationError, ModelRunFailed, PinMismatch

    args.model_cache = "run"  # each run keeps its own answers: a stopped one resumes, and none are shared
    client = client_from_args(args)
    if client is None:
        return 2

    async def all_runs() -> int:
        for seed, arm in runs.pairs():
            run_id = runs.run_id_for(seed, arm)
            if (args.out / run_id / runs.SUMMARY).is_file():
                print(f"{run_id}: complete, not run again", flush=True)
                continue
            try:
                done = await runs.run(seed, arm, client, args.out)
            except (PinMismatch, IsolationError) as exc:  # starting again would not help
                print(f"{run_id}: refused: {exc}")
                return 2
            except ModelRunFailed as exc:  # an infrastructure failure; nothing of the run was written
                print(f"{run_id}: failed: {exc}\nIts answers so far are kept; the same command goes on.")
                return 3
            answers = done["model"].get("answers", {})
            print(f"{run_id}: complete, {done['model'].get('cli_calls')} calls,"
                  f" {answers.get('from_cache')} answers from an earlier start", flush=True)  # fmt: skip
        print("every run is complete: rta noreusemodel score")
        return 0

    with runs.one_at_a_time(args.out):
        return asyncio.run(all_runs())


def _status(args: argparse.Namespace) -> int:
    from rta.detect.noreuse_model import status

    rows = status(args.out)
    for row in rows:
        print(f"{row['run_id']:<34}{row['answered']:>6} answers  {row['state']}")
    print(f"{sum(row['state'] == 'complete' for row in rows)} of {len(rows)} runs are complete")
    return 0


def _score(args: argparse.Namespace) -> int:
    from rta.eval import noreuse_model as count

    report = count.score(args.out)
    print(count.result(report))
    path = args.out / "no-reuse-model.json"
    path.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    written = [path, *(count.publish(report, args.publish) if args.publish else [])]
    print(f"\nwritten to {', '.join(map(str, written))}")
    return 0
