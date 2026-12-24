"""``rta secondmodel``: the second detector of ``rta second`` with the study's model agents, on FakeMeko
(docs/second-detector-model.md). ``rta.detect.second_model`` runs, ``rta.eval.second_model`` counts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rta.commands._modelruns import add_parallel, make_runs, print_states

DEFAULT_OUT = Path("data/generated/second-model")
FINISHED = Path("data/generated")


def register(commands: argparse._SubParsersAction) -> None:
    cmd = commands.add_parser(
        "secondmodel",
        help="a second detector with model agents that shares only Meko's datapacks with the first one,"
        " on FakeMeko (docs/second-detector-model.md)",
    )
    sub = cmd.add_subparsers(dest="action", required=True)
    for name, text in (
        ("plan", "count the model calls of the 20 runs; makes none"),
        ("run", "make every run that is not complete, in order (spends model usage); resumes by itself"),
        ("status", "which runs are complete; shows no outcome"),
        ("score", "count the 20 complete runs; makes no call"),
    ):
        p = sub.add_parser(name, help=text)
        if name != "plan":
            p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="folder of the runs (%(default)s)")
        if name in ("plan", "run"):
            p.add_argument(
                "--finished", type=Path, default=FINISHED if name == "run" else None, metavar="DIR",
                help="the folder with noreuse-model and model-cache of the finished runs of rta noreusemodel;"
                + (" only read (%(default)s)" if name == "run" else " with it, plan also checks them"),
            )  # fmt: skip
        if name == "run":
            add_parallel(p)
        if name == "score":
            p.add_argument("--publish", type=Path, metavar="DOCS",
                           help="also write results/second-detector-model.json and the page's result under"
                           " this docs folder")  # fmt: skip
    cmd.set_defaults(handler=_secondmodel)


def _secondmodel(args: argparse.Namespace) -> int:
    from rta.detect.claude_cli import PinMismatch

    try:
        return {"plan": _plan, "run": _run, "status": _status, "score": _score}[args.action](args)
    except (OSError, ValueError, KeyError, PinMismatch) as exc:
        print(f"rta secondmodel refused: {type(exc).__name__}: {exc}")
        return 2


async def _check(seeds: list[int], finished: Path) -> None:
    from rta.detect.second_model import check_finished

    for seed in seeds:
        await check_finished(seed, finished)
    print(
        f"{len(seeds)} finished runs replayed from their saved answers: every decision as saved", flush=True
    )


def _plan(args: argparse.Namespace) -> int:
    import asyncio

    from rta.detect import second_model as runs

    if args.finished is not None:
        asyncio.run(_check(list(runs.SEEDS), args.finished))
    rows = asyncio.run(runs.plan())
    print(f"{'run':<26}{'questions':>11}{'answered in the finished run':>30}{'calls':>8}")
    for row in rows:
        print(f"{row['run_id']:<26}{row['questions']:>11}{row['finished']:>30}{row['calls']:>8}")
    all_of = {key: sum(row[key] for row in rows) for key in ("questions", "finished", "calls")}
    print(f"all {len(rows)} runs: {all_of['questions']:,} different questions,"
          f" {all_of['finished']:,} answered in the finished runs,"
          f" {all_of['calls']:,} calls before retries; none was made now")  # fmt: skip
    return 0


def _run(args: argparse.Namespace) -> int:
    import asyncio
    from functools import partial

    from rta.commands._model import client_from_args
    from rta.detect import second_model as runs
    from rta.detect.model_launch import SUMMARY, one_at_a_time

    args.model_cache = "run"  # each run keeps its own answers: a stopped one resumes, and none are shared
    client = client_from_args(args)
    if client is None:
        return 2
    todo = [(runs.run_id_for(s), partial(runs.run, s, client, args.out, args.finished)) for s in runs.SEEDS]
    with one_at_a_time(args.out):
        still = [s for s in runs.SEEDS if not (args.out / runs.run_id_for(s) / SUMMARY).is_file()]
        if still:
            asyncio.run(_check(still, args.finished))  # all of them, before the first call
        return asyncio.run(make_runs(args.out, todo, "rta secondmodel score"))


def _status(args: argparse.Namespace) -> int:
    from rta.detect.second_model import status

    print_states(status(args.out))
    return 0


def _score(args: argparse.Namespace) -> int:
    from rta.eval import second_model as count

    report = count.score(args.out)
    print(count.result(report))
    path = args.out / count.RESULT.name
    path.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    written = [path, *(count.publish(report, args.publish) if args.publish else [])]
    print(f"\nwritten to {', '.join(map(str, written))}")
    return 0
