"""``rta v2cal``: step 1 of the v2 plan, model runs of arms A and C on v2/cal/01-08 on FakeMeko,
then the fit of their cutoffs and the budget check of the combined action. See
docs/v2-calibration.md."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rta.commands._model import add_model_arguments

DEFAULT_OUT = Path("data/generated/v2-calibration")


def register(commands: argparse._SubParsersAction) -> None:
    cmd = commands.add_parser(
        "v2cal", help="v2 calibration: model runs of A and C on v2/cal/01-08, then the fit"
    )
    sub = cmd.add_subparsers(dest="action", required=True)
    for name, text in (
        ("plan", "count the case views and distinct model inputs of the runs; no call"),
        ("run", "run the given calibration worlds and arms with model agents (spends model usage)"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--scenarios", default="all", help="comma-separated v2/cal/NN, or all (default)")
        p.add_argument("--arms", default="A,C", help="comma-separated A and C (default A,C)")
        p.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"run directory (default {DEFAULT_OUT})")
        if name == "run":
            add_model_arguments(p)
            p.add_argument("--skip-done", action="store_true", help="skip runs that already have a summary")
    for name, text in (
        ("status", "list which runs exist"),
        ("fit", "fit A and C and check the combined action"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"run directory (default {DEFAULT_OUT})")
    cmd.set_defaults(handler=_run)


# The model client's advice to resume from the cached answers (rta.detect.model_client) does not
# hold with --model-cache off, so it is dropped there, as rta.detect.live and rta.detect.reported do.
_RESUME_ADVICE = " Start it again to resume from the cached answers."


def failure_message(run_id: str, exc: BaseException, cache_mode: str) -> str:
    """What a failed run prints: the client's reason, then how a restart behaves in this cache mode."""
    reason = str(exc)
    if cache_mode == "off":
        reason = reason.replace(_RESUME_ADVICE, "")
        advice = "No answer was kept (--model-cache off): running again repeats every call."
    else:
        advice = "Answered calls are cached; run the same command again to resume."
    return f"{run_id}: model run failed (infrastructure failure): {reason}\n{advice}"


def _selection(args: argparse.Namespace) -> tuple[list[str], list[str]]:
    from rta.eval.v2_calibration import ARMS, CALIBRATION, check_scenario

    scenarios = (
        list(CALIBRATION) if args.scenarios == "all" else [s.strip() for s in args.scenarios.split(",")]
    )
    arms = [a.strip() for a in args.arms.split(",")]
    for scenario in scenarios:
        check_scenario(scenario)
    for arm in arms:
        if arm not in ARMS:
            raise ValueError(f"arms are A and C, not {arm!r}")
    return scenarios, arms


def _run(args: argparse.Namespace) -> int:
    import asyncio

    from rta.eval import v2_calibration as v2

    try:
        if args.action == "status":
            print(json.dumps(v2.status(args.out), indent=2))
            return 0
        if args.action == "fit":
            report = v2.fit(args.out)
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / "fit.json").write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            print(json.dumps(report, indent=2, sort_keys=True))
            print(f"written to {args.out / 'fit.json'}")
            return 0 if report["passed"] else 1
        scenarios, arms = _selection(args)
        if args.action == "plan":
            rows = asyncio.run(v2.plan(scenarios, arms))
            print(json.dumps(rows, indent=2))
            print(f"total distinct inputs (calls before retries): {sum(r['distinct_inputs'] for r in rows)}")
            return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"rta v2cal refused: {exc}")
        return 2
    return _runs(args, scenarios, arms)


def _runs(args: argparse.Namespace, scenarios: list[str], arms: list[str]) -> int:
    import asyncio

    from rta.commands import settings_or_report
    from rta.commands._model import client_from_args
    from rta.detect.claude_cli import ModelRunFailed
    from rta.eval import v2_calibration as v2

    if args.model_cache == "shared":
        print("rta v2cal refused: calibration runs share no answers; use --model-cache run (default) or off")
        return 2
    settings = settings_or_report()
    if settings is None:
        return 2
    client = client_from_args(args)
    if client is None:
        return 3

    async def all_runs() -> int:
        for scenario in scenarios:
            for arm in arms:
                run_id = v2.run_id_for(scenario, arm)
                if args.skip_done and (args.out / run_id / "summary.json").is_file():
                    print(f"{run_id}: already done, skipped")
                    continue
                try:
                    result = await v2.run(scenario, arm, client, args.out, settings)
                except ModelRunFailed as exc:
                    print(failure_message(run_id, exc, args.model_cache))
                    return 3
                except (OSError, ValueError) as exc:
                    print(f"{run_id}: refused: {exc}")
                    return 2
                model = result["model"]
                print(
                    f"{run_id}: {model.get('views_asked')} case views, {model.get('cli_calls')} CLI calls,"
                    f" {model.get('retries')} retries, {result['seconds']} s;"
                    f" written to {result['directory']}",
                    flush=True,
                )
        return 0

    return asyncio.run(all_runs())
