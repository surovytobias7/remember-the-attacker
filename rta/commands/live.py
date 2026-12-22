"""``rta live``: the study's reservation in the quota ledger, the check before a replication world,
and the live-run log (docs/live-runs.md). ``rta run --live-confirm`` runs a world live; this command
only books, checks and lists."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime


def register(commands: argparse._SubParsersAction) -> None:
    live = commands.add_parser("live", help="reserve the study's live quota, or list the live runs")
    sub = live.add_subparsers(dest="live_command", required=True)
    reserve = sub.add_parser(
        "reserve",
        help="hold the reported runs' allocations and the two repeat allocations for the study's pool"
        " in one UTC month (step 3 of 'How many worlds run live')",
    )
    reserve.add_argument("--month", required=True, help="the named month, YYYY-MM (UTC)")
    reserve.add_argument("--worlds", type=int, required=True, help="live worlds of the reported runs")
    reserve.add_argument(
        "--cost", action="append", default=[], metavar="BUCKET=N", required=True,
        help="cost per world per bucket (step 1); the allocation is ceil(1.25 x cost)",
    )  # fmt: skip
    reserve.add_argument("--repeats", type=int, default=2, help="repeat allocations held (default 2)")
    reserve.set_defaults(handler=_reserve)
    check = sub.add_parser(
        "check",
        help="whether a world of the live replication could start: every refusal that needs no Meko or"
        " model call, at once (writes nothing)",
    )
    check.add_argument("--seed", type=int, required=True, help="the world, one the freeze record names")
    check.set_defaults(handler=_check)
    runs = sub.add_parser("runs", help="list the live runs, how they ended and their retired datapacks")
    runs.set_defaults(handler=_runs)


def _reserve(args: argparse.Namespace) -> int:
    from rta.commands import settings_or_report
    from rta.commands._live import _reading
    from rta.detect.live import STUDY_POOL
    from rta.memory.errors import BudgetExceeded
    from rta.memory.ledger import QuotaLedger, allocation_for

    settings = settings_or_report()
    if settings is None:
        return 2
    if args.worlds < 0 or args.repeats < 0:
        print("--worlds and --repeats are 0 or more")
        return 2
    try:
        costs = dict(_reading(text) for text in args.cost)
        allocation = allocation_for(costs)
    except (argparse.ArgumentTypeError, ValueError) as exc:
        print(f"invalid --cost: {exc}")
        return 2
    # Every bucket, zeros included: a new reservation replaces the old one bucket by bucket, so a
    # bucket left out would keep what an earlier reservation held.
    held = {bucket: calls * (args.worlds + args.repeats) for bucket, calls in allocation.items()}
    try:
        QuotaLedger(settings.ledger_file).reserve_pool(STUDY_POOL, args.month, held)
    except BudgetExceeded as exc:
        print(f"not reserved: {exc}")
        return 2
    except ValueError as exc:
        print(f"not reserved: {exc}")
        return 2
    for bucket, calls in held.items():
        print(f"{bucket}: {calls} held for pool {STUDY_POOL} in {args.month}")
    return 0


def _check(args: argparse.Namespace) -> int:
    from rta.commands import settings_or_report
    from rta.detect.preflight import report

    settings = settings_or_report()
    if settings is None:
        return 2
    lines = report(args.seed, settings, datetime.now(UTC))
    for line in lines:
        print(f"{line.state:<6}{line.name}: {line.detail}")
    states = {line.state for line in lines}
    if "NO" in states:
        print(f"rta run would refuse world {args.seed}; nothing would be spent.")
        return 1
    print(f"World {args.seed} may start{' then' if 'later' in states else ''}. Still to check: the portal"
          " (rta budget reconcile) and the model (rta model check).")  # fmt: skip
    return 0


def _runs(_: argparse.Namespace) -> int:
    from rta.commands import settings_or_report
    from rta.detect.live_log import LiveLog, LiveRunRefused

    settings = settings_or_report()
    if settings is None:
        return 2
    try:
        runs, going = LiveLog.beside(settings.ledger_file).snapshot()
    except LiveRunRefused as exc:
        print(str(exc))
        return 2
    if not runs:
        print("no live run yet")
    for run in runs:
        kind = (
            f"repeat of {run.repeat_of}"
            if run.repeat_of
            else (f"rerun: {run.rerun}" if run.rerun else "first")
        )
        # Only the last run started can be the one going.
        status = run.status or _unfinished(run, going=going and run is runs[-1])
        print(
            f"{run.started} {run.run_id} [{run.world}] {kind}: {status}"
            + (f" ({run.reason})" if run.reason else "")
        )
        for pack in run.datapacks:
            print(f"  retired datapack {pack}")
    return 0


def _unfinished(run: object, *, going: bool) -> str:
    """The status of a run with no end line: going (its process holds the run lock), or left by a
    process that died, which makes it a failed run."""
    if going:
        return "running"
    # The next live run ends it as failed; whether it may be repeated is what rta run decides then.
    return "never ended (its process died: a failed run)"
