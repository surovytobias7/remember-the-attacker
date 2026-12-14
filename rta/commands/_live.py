"""``rta run`` on live Meko, and its dry run on FakeMeko (docs/live-runs.md). A helper module (its
name starts with ``_``), not a command: ``rta run`` adds these options and hands a live or dry run
here (``rta.detect.live`` does the work)."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

DRY_RUN_FOLDER = "live-dry-run"  # under --out: the dry run's ledger, write index and live-run log


def add_live_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("live Meko (docs/live-runs.md)")
    group.add_argument(
        "--live-confirm", action="store_true",
        help="run a memory arm on live Meko (RTA_MEKO_MODE=record or live): spends Meko quota",
    )  # fmt: skip
    group.add_argument(
        "--live-dry-run", action="store_true",
        help="take the whole live path (new datapacks, probes, allocation, reconciliation, repeat)"
        " against FakeMeko, metering into a ledger of its own under --out; spends no Meko quota"
        " (with --agents model it still makes real model calls: use --agents rules to stay offline)",
    )  # fmt: skip
    group.add_argument(
        "--cost", action="append", default=[], type=_reading, metavar="BUCKET=N",
        help="the run's cost per bucket (turns, memory_search, context_search, memory_add); its"
        " allocation is ceil(1.25 x cost); every bucket is needed",
    )  # fmt: skip
    group.add_argument(
        "--portal", action="append", default=[], type=_reading, metavar="BUCKET=N",
        help="the Meko portal's count this month per bucket, read by the owner just before the world;"
        " the ledger takes the larger (needed for a live run, not for the dry run)",
    )  # fmt: skip
    group.add_argument(
        "--measure-searchable", action="store_true",
        help="a development world (100-119) also measures time-to-searchable, which gives M for the"
        " live tuning runs (docs/live-tuning.md); a tuning world always measures",
    )  # fmt: skip
    group.add_argument(
        "--live-rerun", default=None, metavar="REASON",
        help="declare a rerun of a world that already ran live, after a change to prompts, rules or"
        " code (the change is the reason)",
    )  # fmt: skip


def _reading(text: str) -> tuple[str, int]:
    bucket, sep, value = text.partition("=")
    try:
        number = int(value)
    except ValueError:
        number = -1
    if not sep or not bucket or number < 0:
        raise argparse.ArgumentTypeError(f"expected BUCKET=N with N a whole number, got {text!r}")
    return bucket, number


def wants_live(args: argparse.Namespace, settings: Any) -> bool:
    """Whether ``rta run`` goes through the live path: a dry run, or memory on in record or live mode."""
    from rta.config import MekoMode

    return args.live_dry_run or (args.memory != "off" and settings.meko_mode is not MekoMode.FAKE)


def run_live(args: argparse.Namespace, settings: Any) -> int:
    import asyncio

    from rta.detect import replication
    from rta.detect.live import LiveOptions, LiveRunFailed, run_live_world
    from rta.detect.live_log import LiveRunRefused

    if args.fit or args.poisoning != "none" or args.store != "memory":
        print("live runs take one world (no --fit), no --poisoning and the in-process store only")
        return 2
    if args.live_dry_run and args.live_confirm:
        print("--live-dry-run spends no Meko quota; it takes no --live-confirm")
        return 2
    seed = 0 if args.seed is None else args.seed
    try:  # before the model client is built (rta.detect.live checks it again)
        replication.refuse_dry_run(seed, args.live_dry_run)
    except LiveRunRefused as exc:
        print(f"live run refused (nothing was spent): {exc}")
        return 2
    options = LiveOptions(
        costs=dict(args.cost),
        portal=dict(args.portal) if args.portal else None,
        confirmed=args.live_confirm,
        dry_run=args.live_dry_run,
        rerun=args.live_rerun,
        dry_dir=Path(args.out) / DRY_RUN_FOLDER,
        measure=args.measure_searchable,
    )
    runner = None
    if args.agents == "model":
        from rta.detect.model_client import ModelClient

        # One call at a time, no prefetch, and only this run's own cache (G11, decision 7 (a)).
        if args.model_cache == "shared":
            print("a live run starts with no cached answers: --model-cache shared is refused")
            return 2
        try:
            runner = ModelClient.from_settings(strict=True, parallel=1, cache_mode=args.model_cache)
        except Exception as exc:
            print(f"Could not build the model client: {type(exc).__name__}")
            return 3
    try:
        result = asyncio.run(run_live_world(
            seed, Path(args.out), options, memory=args.memory, agents=args.agents, cutoff=args.cutoff,
            settings=settings, runner=runner,
        ))  # fmt: skip
    except LiveRunRefused as exc:
        print(f"live run refused (nothing was spent): {exc}")
        return 2
    except LiveRunFailed as exc:
        print(f"live run failed: {exc}")
        for run in exc.runs:
            print(_where(run))
        return 3
    for run in result["runs"]:
        repeat = f", repeat of {run['repeat_of']}" if run["repeat_of"] else ""
        print(f"{run['run_id']}: {run['status']}{repeat}" + (f" ({run['reason']})" if run["reason"] else ""))
        if run["status"] != "completed":
            print(_where(run))
    stats = result["stats"]
    print(f"{result['run_id']}: {stats['cases']} cases, {stats['case_updates']} case updates")
    made = [pack for pack in result["datapacks"].values() if pack]
    print(f"datapacks {' and '.join(made)} (retired)")
    used = ", ".join(f"{b} {n} of {result['allocation'][b]}" for b, n in result["used_in_run"].items())
    print(f"used of the allocation: {used}")
    if result["degradations"]:
        print(f"degraded gateways: {len(result['degradations'])} refusals (see live.json)")
    if "searchable" in result:  # a guided run (docs/live-tuning.md)
        searchable = result["searchable"]
        measured = ", ".join(f"{where} {n}" for where, n in searchable["measured"].items())
        stopped = " (a measurement stopped: no poll after it)" if searchable["stopped"] else ""
        print(f"time-to-searchable: S {searchable['s']}, M {searchable['m']}, measured {measured}{stopped}")
        print("rta searchable shows the waits, the settle time and the assumption")
    print(f"written to {result['directory']}")
    if result.get("live_json_confirmed") is False:
        print("its live.json could not be marked completed; the live-run log holds the completed end")
    return 0


def _where(run: dict[str, Any]) -> str:
    """Where a failed run's files are, or that they could not be written."""
    if run["outputs_written"]:
        return f"{run['run_id']}: live.json, attempt log and pending writes in {run['directory']}"
    return (f"{run['run_id']}: its files could not be written; the live-run log holds its failure"
            " and pending writes (rta live runs)")  # fmt: skip
