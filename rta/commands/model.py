"""``rta model``: the model agents' pinned configuration (check, pin), a call plan, and a smoke test."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rta.world import TUNING_SEEDS


def register(commands: argparse._SubParsersAction) -> None:
    model = commands.add_parser("model", help="pin, check, plan and smoke-test the model agents' CLI calls")
    actions = model.add_subparsers(dest="action", required=True)
    check = actions.add_parser(
        "check", help="restore the isolated configuration and check the pin (no model call)"
    )
    check.set_defaults(handler=_check)
    pin = actions.add_parser(
        "pin", help="rewrite rta/detect/model_pin.json from the code and the installed CLI (no model call)"
    )
    pin.set_defaults(handler=_pin)
    plan = actions.add_parser("plan", help="count the calls a model run would make (no model call)")
    plan.add_argument(
        "--seeds",
        default="0,1",
        help="tuning or development seeds, or reported seeds the freeze record names (default 0,1)",
    )
    plan.add_argument(
        "--memory", default="off,signals,patterns", help="memory modes (default off,signals,patterns)"
    )
    plan.add_argument(
        "--poisoning", default="none",
        help="none (arms A-C's shapes), governed (arm D) or naive (arm D-naive), comma-separated;"
        " the poisoning arms run on patterns memory only (default none)",
    )  # fmt: skip
    plan.add_argument(
        "--parallel", type=int, default=4, help="parallel calls for the time estimate (default 4)"
    )
    plan.add_argument(
        "--seconds-per-call", type=float, default=7.5,
        help="seconds per call for the time estimate (default 7.5, measured on seed 0)",
    )  # fmt: skip
    plan.set_defaults(handler=_plan)
    smoke = actions.add_parser(
        "smoke", help="a few real calls on tuning world 0: pin, retry and cache (spends subscription usage)"
    )
    smoke.add_argument("--calls", type=int, default=20, help="case inputs to ask (default 20)")
    smoke.add_argument("--parallel", type=int, default=4, help="calls at a time (default 4)")
    smoke.add_argument(
        "--out", type=Path, default=Path("data/generated/model-smoke"),
        help="where the smoke test's own answer cache and report go (default data/generated/model-smoke)",
    )  # fmt: skip
    smoke.set_defaults(handler=_smoke)


def _cli():
    from rta.config import load
    from rta.detect import model_pin
    from rta.detect.claude_cli import ClaudeCliSettings, IsolatedCli

    return IsolatedCli(load(ClaudeCliSettings), cli_version=model_pin.load()["cli_version"])


def _check(args: argparse.Namespace) -> int:
    from rta.detect.claude_cli import ModelRunFailed
    from rta.detect.model_client import ModelClient

    client = ModelClient(_cli(), cache_mode="off")
    try:
        client.begin_run("check")
    except ModelRunFailed as exc:
        print(f"refused: {exc}")
        return 3
    record = client.record("check")["pin"]
    print(f"pin holds: {record['model']}, Claude Code {record['cli_version']}, effort {record['effort']}")
    print(f"login: {client.cli.login if client.cli else '-'}; isolated configuration restored")
    print(json.dumps(record["config_sha256"], indent=2, sort_keys=True))
    return 0


def _pin(args: argparse.Namespace) -> int:
    from rta.detect import model_pin
    from rta.detect.claude_cli import ModelRunFailed

    cli = _cli()
    try:
        cli.restore()
        version = cli.version()
    except ModelRunFailed as exc:
        print(f"refused: {exc}")
        return 3
    before = model_pin.load() if model_pin.PIN_FILE.exists() else {}
    changed = model_pin.mismatches(before, version) if before else ["(new file)"]
    model_pin.write(version)
    print(f"wrote {model_pin.PIN_FILE} for Claude Code {version}; changed: {', '.join(changed) or 'nothing'}")
    return 0


def _plan(args: argparse.Namespace) -> int:
    import asyncio

    from rta.detect.answer_cache import AnswerCache
    from rta.detect.model_runs import plan_runs
    from rta.detect.run import check_runnable

    try:
        seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    except ValueError:
        print("--seeds must be comma-separated numbers")
        return 2
    try:
        for seed in seeds:
            check_runnable(seed)
    except ValueError as exc:
        print(exc)
        return 2
    memories = [m.strip() for m in args.memory.split(",") if m.strip()]
    if not set(memories) <= {"off", "signals", "patterns"}:
        print("--memory takes off, signals and patterns")
        return 2
    poisonings = [p.strip() for p in args.poisoning.split(",") if p.strip()]
    if not poisonings or not set(poisonings) <= {"none", "governed", "naive"}:
        print("--poisoning takes none, governed and naive")
        return 2
    rows = asyncio.run(plan_runs(seeds, memories, cache=AnswerCache(), poisonings=poisonings))
    total = 0
    for row in rows:
        todo = row["distinct_inputs"] - row["cached"]
        total += todo
        print(
            f"{row['run_id']}: {row['views']} case views, {row['distinct_inputs']} distinct inputs"
            f" ({row['cached']} cached): {todo} calls"
        )
    hours = total * args.seconds_per_call / max(args.parallel, 1) / 3600
    print(
        f"total {total} calls before retries; about {hours:.1f} h at {args.seconds_per_call:g} s per call"
        f" and {args.parallel} at a time, plus any usage-limit pauses"
    )
    if set(seeds) == set(TUNING_SEEDS):
        print(
            "(a model fit of one memory mode or poisoning arm, `rta run --fit --agents model`, runs both"
            " tuning seeds)"
        )
    return 0


def _smoke(args: argparse.Namespace) -> int:
    import asyncio
    from datetime import UTC, datetime

    from rta.detect.claude_cli import ModelRunFailed
    from rta.detect.model_runs import smoke

    if not 1 <= args.calls <= 50 or args.parallel < 1:
        print("--calls must be 1-50 and --parallel at least 1")
        return 2
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = args.out / stamp
    try:
        report = asyncio.run(smoke(calls=args.calls, parallel=args.parallel, cache_dir=out / "cache"))
    except ModelRunFailed as exc:
        print(f"refused or failed: {exc}")
        return 3
    out.mkdir(parents=True, exist_ok=True)
    (out / "smoke.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    first, second = report["first"], report["second"]
    print(
        f"pin: {report['pin']['model']}, Claude Code {report['pin']['cli_version']}, login {report['login']}"
    )
    print(
        f"first client: {first['answers']}/{report['inputs']} answers, {first['real_cli_calls']} CLI calls,"
        f" {first['retries']} retries ({first['injected_failures']} injected failure),"
        f" {first['fallbacks']} fallbacks, {len(first['pauses'])} pauses;"
        f" {first['wall_seconds']} s wall, {first['mean_call_seconds']} s per call,"
        f" {first['calls_per_minute']} calls per minute at {args.parallel} at a time"
    )
    print(
        f"second client (a restarted run): {second['from_cache']}/{report['inputs']} from the cache,"
        f" {second['cli_calls']} CLI calls; a changed input served from the cache:"
        f" {report['changed_input_served']}"
    )
    print(f"written to {out / 'smoke.json'}")
    ok = (
        first["answers"] == report["inputs"]
        and second["from_cache"] == report["inputs"]
        and second["cli_calls"] == 0
        and not report["changed_input_served"]
    )
    return 0 if ok else 1
