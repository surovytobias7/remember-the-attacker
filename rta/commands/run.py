"""``rta run``: one tuning world end to end, from events to explained decisions."""

from __future__ import annotations

import argparse
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from rta.commands._live import add_live_arguments
from rta.commands._model import add_model_arguments
from rta.seeds import BURNED_SEEDS, REPORTED_SEEDS
from rta.world import TUNING_SEEDS

DEVELOPMENT_SEEDS = tuple(range(100, 120))  # rta.detect.run's, without importing it at start-up


def register(commands: argparse._SubParsersAction) -> None:
    run = commands.add_parser("run", help="detect on a tuning world and write decisions and traces")
    run.add_argument(
        "--seed", type=int, default=None, metavar="SEED",
        choices=(*TUNING_SEEDS, *BURNED_SEEDS, *REPORTED_SEEDS, *DEVELOPMENT_SEEDS),
        help="tuning seed 0 or 1 (default 0); a development seed 100-119 only on the live path; after"
        " the freeze, a reported seed of the record's live replication, as arm C on the live path"
        " (docs/live-runs.md); seed 2 is burned and always refused",
    )  # fmt: skip
    run.add_argument(
        "--memory", choices=("off", "signals", "patterns"), default="patterns",
        help="off = arm A, signals = shape of arm B, patterns = shape of arm C (default)",
    )  # fmt: skip
    run.add_argument(
        "--agents", choices=("rules", "model"), default="rules",
        help="rules (default, no cost) or model (Claude Opus through the local Claude Code CLI)",
    )  # fmt: skip
    run.add_argument(
        "--cutoff", type=_cutoff, default=None, help="score at which to hold or block (default 72)"
    )
    run.add_argument(
        "--poisoning", choices=("none", "governed", "naive"), default="none",
        help="scripted poisoning on patterns memory: governed = arm D, naive = arm D-naive (default none)",
    )  # fmt: skip
    run.add_argument(
        "--store", choices=("memory", "postgres"), default="memory",
        help="where the exact joins and results live: memory (default) or postgres, the event store"
        " (RTA_DATABASE); the decisions are the same",
    )  # fmt: skip
    run.add_argument(
        "--fit",
        action="store_true",
        help="run both tuning seeds and fit the cutoff on their pooled benign cohorts (5%%);"
        " with --poisoning, the cutoff of arm D or D-naive from its own tuning runs;"
        " not with --seed or --cutoff",
    )
    run.add_argument(
        "--out",
        type=Path,
        default=Path("data/generated/runs"),
        help="output directory (default data/generated/runs, ignored by git)",
    )
    add_model_arguments(run)
    add_live_arguments(run)
    run.set_defaults(handler=_run)


def _cutoff(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = -1
    if not 1 <= value <= 101:
        raise argparse.ArgumentTypeError(f"cutoff must be an integer from 1 to 101, got {text!r}")
    return value


def _run(args: argparse.Namespace) -> int:
    import psycopg

    from rta.commands import settings_or_report
    from rta.commands._live import run_live, wants_live
    from rta.store import StoreError, describe

    settings = settings_or_report()
    if settings is None:
        return 2
    if wants_live(args, settings):  # memory on in record or live mode, or the dry run
        return run_live(args, settings)
    if args.seed in (*BURNED_SEEDS, *REPORTED_SEEDS):
        print("a reported seed runs only as a world of arm C's live replication, after the freeze: on the"
              " live path (--live-confirm, --memory patterns --agents model; never --live-dry-run); seed 2"
              " is burned and never runs")  # fmt: skip
        return 2
    if args.seed is not None and args.seed not in TUNING_SEEDS:
        print("a development seed runs here only on the live path (or its dry run); use rta pilot")
        return 2
    if args.live_confirm or args.cost or args.portal or args.live_rerun:
        print("the live options need RTA_MEKO_MODE=record or live and memory on, or --live-dry-run")
        return 2
    if args.poisoning != "none" and args.memory != "patterns":
        print("--poisoning runs arm D or D-naive, which are arm C's memory: use it with --memory patterns")
        return 2
    if args.poisoning != "none" and args.store != "memory":
        print("--poisoning runs in process only: the injected contacts are not events of the stored world")
        return 2
    if args.agents == "model" and args.store != "memory":
        print("--agents model runs in process only for now: use it with --store memory")
        return 2
    try:
        return _run_checked(args, settings)
    except StoreError as exc:  # messages are safe to print: they never name the host or a password
        print(f"Event store: {exc}")
        return 2
    except psycopg.Error as exc:  # a query failed after connecting: the category only, never the message
        print(f"Event store: database: {describe(exc)}.")
        return 2


def _run_checked(args: argparse.Namespace, settings: object) -> int:
    import asyncio

    from rta.detect.model_runs import run_world_model
    from rta.detect.run import run_world

    if args.fit:
        if args.seed is not None or args.cutoff is not None:
            print("--fit runs both tuning seeds and fits the cutoff; it takes neither --seed nor --cutoff")
            return 2
        return _fit(args, settings)
    seed = 0 if args.seed is None else args.seed
    if args.agents == "model":
        result = _model(args, lambda client: run_world_model(
            seed, args.out, client, memory=args.memory, cutoff=args.cutoff, settings=settings,
            poisoning=args.poisoning,
        ))  # fmt: skip
        if result is None:
            return 3
    else:
        result = asyncio.run(
            run_world(
                seed, args.out, memory=args.memory, agents=args.agents, cutoff=args.cutoff, settings=settings,
                poisoning=args.poisoning, store=args.store,
            )
        )  # fmt: skip
    score = result["score"]
    waves = _waves(score)
    counts = result["stats"]
    print(f"{result['run_id']}: {counts['cases']} cases, {counts['case_updates']} case updates")
    print(f"caught before completion: {waves}")
    print(
        f"benign false positives: {score['benign_fp_customers']} of {score['benign_cohort']} customers "
        f"({score['benign_fp_rate'] * 100:.1f}%), step-ups for {score['benign_customers_stepped_up']}"
    )
    within = result["at_smallest_cutoff_within_5pct"]
    print(
        f"smallest cutoff within 5% benign false positives on this world: {within['cutoff']} "
        f"(wave 2 caught before completion: {within['caught_before_by_wave'].get('2', 0)}, "
        f"{within['benign_fp_customers']} false positives)"
    )
    print(f"written to {result['directory']}")
    stats = result["stats"]
    keys = {
        "memory": "memory_mode",
        "writes": "memory_writes",
        "recalls": "memory_recalls",
        "turns": "turns_logged",
    }
    print(json.dumps({name: stats[key] for name, key in keys.items()}))
    if "model" in stats:
        print(_model_line(stats["model"]))
    if "store" in stats:
        s = stats["store"]
        print(
            f"event store: run {s['run_id']} on world {s['world_id']}, {s['reuse_queries']} reuse and"
            f" {s['indicator_queries']} indicator queries; wrote {s['patterns_recorded']} patterns,"
            f" {s['cases_written']} cases, {s['decisions_written']} decisions"
        )
    if "poisoning" in stats:
        p = stats["poisoning"]
        print(
            f"arm {p['arm']}: {p['decisions_citing_injected_claims']} decisions cite an injected claim"
            f" ({p['injected']} injected, {p['contact_turns_logged']} contact turns logged)"
        )
    return 0


def _fit(args: argparse.Namespace, settings: object) -> int:
    """Both tuning worlds, then the protocol's pooled operating point for this arm shape."""
    import asyncio

    from rta.detect.model_runs import fit_model
    from rta.detect.run import fit_world_pair

    if args.agents == "model":
        fit = _model(args, lambda client: fit_model(args.out, client, memory=args.memory, settings=settings,
                                                    poisoning=args.poisoning))  # fmt: skip
        if fit is None:
            return 3
    else:
        fit = asyncio.run(fit_world_pair(args.out, memory=args.memory, agents=args.agents, settings=settings,
                                         store=args.store, poisoning=args.poisoning))  # fmt: skip
    if "file" in fit:
        print(f"written to {fit['file']} (waves 1 and 2 only; the fit reads benign scores only)")
    rate = fit["benign_fp_customers"] / fit["benign_cohort"] * 100
    arm = {"governed": ", arm D", "naive": ", arm D-naive"}.get(args.poisoning, "")
    print(
        f"memory {args.memory}{arm}, agents {args.agents}: fitted cutoff {fit['cutoff']} "
        f"({fit['benign_fp_customers']} of {fit['benign_cohort']} benign customers flagged, {rate:.1f}%)"
    )
    for seed, world in zip(TUNING_SEEDS, fit["worlds"], strict=True):
        waves = _waves(world)
        print(
            f"seed {seed}: caught before completion {waves}; {world['benign_fp_customers']} false positives"
        )
    return 0


def _model(args: argparse.Namespace, make: Callable[[Any], Awaitable[Any]]) -> Any:
    """Run ``make(client)`` with the model client the options describe; None if it could not be
    built or the run failed (an infrastructure failure: the reason is printed)."""
    import asyncio

    from rta.commands._model import client_from_args
    from rta.detect.claude_cli import ModelRunFailed

    client = client_from_args(args)
    if client is None:
        return None
    try:
        return asyncio.run(make(client))
    except ModelRunFailed as exc:
        print(f"model run failed (infrastructure failure): {exc}")
        print("Every attempt is logged under data/generated/model-calls/; answered calls are cached.")
        return None


def _model_line(model: dict) -> str:
    pauses = model.get("pauses", [])
    return (
        f"model: {model.get('views_asked', 0)} case views, {model.get('cli_calls', 0)} CLI calls,"
        f" {model.get('retries', 0)} retries, {model.get('fallbacks', 0)} fallbacks,"
        f" {len(pauses)} usage-limit or login pauses, {model.get('calls_per_minute')} calls per minute"
    )


def _waves(score: dict) -> str:
    """Waves 1 and 2 only. The protocol holds wave 3 out of the design, so ``rta.detect.score``
    scores no wave-3 campaign and the run's summary.json has none; the filter only guards that."""
    shown = [w for w in score["campaigns_by_wave"] if w != "3"]
    return ", ".join(
        f"wave {w}: {score['caught_before_by_wave'][w]}/{score['campaigns_by_wave'][w]}" for w in shown
    )
