"""``rta budget``: the live study's budget arithmetic (``rta.eval.budget``, ``docs/budget.md``).

``rta budget plan READINGS --out FILE`` computes B1, B3, B5-B7 and B9 from the owner's readings
(JSON or TOML) and writes the freeze record's fields. ``rta budget reconcile`` is B11, the check
before each live world. Neither makes a Meko call; the owner types the portal's counts.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rta.detect.live import BUCKET_TOOLS
from rta.detect.replication import opens
from rta.eval.budget import RUN_BUCKETS, BudgetRefused, parse_readings, plan, reconcile
from rta.freeze import BUCKETS, NAMED_MONTH, REPEAT_ALLOCATIONS, FreezeRecordError, load_record
from rta.memory.errors import BudgetExceeded, LedgerCorrupt
from rta.memory.ledger import MONTH_END_MARGIN, QuotaLedger
from rta.seeds import REPORTED_RANGE, REPORTED_SEEDS


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "budget", help="the live study's budget: allocation, N_live, replication, B11"
    )
    steps = parser.add_subparsers(dest="step", required=True)

    p = steps.add_parser(
        "plan", help="compute the budget from the readings and write the freeze record's fields"
    )
    p.add_argument("readings", type=Path, help="the readings, a .json or .toml file (docs/budget.md)")
    p.add_argument("--out", type=Path, required=True, help="where to write the result (JSON)")
    p.set_defaults(handler=_plan)

    r = steps.add_parser("reconcile", help="before a live world: compare the ledger with the portal (B11)")
    r.add_argument(
        "--budget", type=Path, help="the result of `rta budget plan` (default: the tuning freeze record)"
    )
    r.add_argument("--portal", action="append", default=[], metavar="BUCKET=N", help="the portal's count")
    source = r.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--ledger",
        type=Path,
        help="the quota ledger file to read this month's counts from (writes no record)",
    )
    source.add_argument("--ledger-count", action="append", metavar="BUCKET=N", help="the ledger's count")
    r.add_argument("--worlds-done", type=int, default=0, help="replication worlds already run (default 0)")
    r.add_argument("--repeats-used", type=int, default=0, help="repeat allocations already spent (default 0)")
    r.add_argument("--at", help="the world's start, ISO 8601 UTC (default: now)")
    r.add_argument("--out", type=Path, help="also write the result here (JSON)")
    r.set_defaults(handler=_reconcile)


def _load(path: Path) -> Any:
    raw = path.read_bytes()
    if path.suffix.lower() == ".toml":
        return tomllib.loads(raw.decode("utf-8"))
    return json.loads(raw.decode("utf-8"))


def _write(path: Path, result: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _plan(args: argparse.Namespace) -> int:
    try:
        data = _load(args.readings)
        if not isinstance(data, dict):
            raise BudgetRefused("the readings are one JSON object or TOML table")
        result = plan(parse_readings(data))
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:  # BudgetRefused is a ValueError
        print(f"rta budget: {exc}", file=sys.stderr)
        return 2
    try:
        _write(args.out, result)
    except OSError as exc:
        print(f"rta budget: cannot write --out: {exc.strerror or exc}", file=sys.stderr)
        return 2
    _print_plan(result)
    commands = result["commands"]
    if commands["reserve"]:
        print(f"At the freeze, reserve the study's calls: {commands['reserve']}")
        print(f"Each live world's rta run takes: {commands['run_costs']}")
    print(f"Written to {args.out}")
    return 0


def _print_plan(result: dict[str, Any]) -> None:
    record, details = result["freeze_record"], result["details"]
    print(
        f"{'Bucket':<16}{'World 0':>9}{'World 1':>9}{'Cost':>7}{'Alloc':>7}{'Cap':>8}{'Used':>7}"
        f"{'Avail':>8}{'Reserve':>9}"
    )
    for b in BUCKETS:
        worlds = record["costs"][b]
        budget = record["budget"][b]
        print(
            f"{b:<16}{worlds['world_0']:>9}{worlds['world_1']:>9}{details['cost'][b]:>7}"
            f"{record['allocation'][b]:>7}{budget['cap']:>8}{budget['used_at_freeze']:>7}"
            f"{budget['available']:>8}{result['reservation']['allocations'][b]:>9}"
        )
    print("Avail: cap - used at the freeze - 500 - two allocations. Reserve: the study's reservation (B6).")
    hours = details["world_hours"]
    print(
        f"Window {details['start']} to {record['end_date']}: {details['window_hours']} h. One world: arm C "
        f"{hours['arm_c_frozen_settle']} h (frozen settle), {hours['arm_c_replication_settle']} h "
        f"(replication settle), arm A {hours['arm_a']} h."
    )
    print(f"N_live: {record['n_live'] or 'none'} (reported only; the primary test runs on FakeMeko).")
    replication = record["live_replication"]
    seeds = ", ".join(map(str, replication["seeds"])) if replication else "none"
    print(
        f"Live replication: {len(replication['seeds']) if replication else 0} world(s) (by budget "
        f"{details['replication_worlds_by_budget']}, by time {details['replication_worlds_by_time']}): "
        f"seeds {seeds}; {details['replication_hours']} h with arm A and repeats, "
        f"{'fits' if details['fits_by_end_date'] else 'does NOT fit'} by the end date."
    )


def _counts(pairs: list[str], what: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for pair in pairs:
        bucket, sep, value = pair.partition("=")
        if not sep or bucket not in RUN_BUCKETS or not value.isdigit():
            raise BudgetRefused(f"{what} takes BUCKET=N with a bucket of {', '.join(RUN_BUCKETS)}: {pair!r}")
        if bucket in out:
            raise BudgetRefused(f"{what} names {bucket} twice")
        out[bucket] = int(value)
    return out


def _moment(text: str | None) -> datetime:
    if text is None:
        return datetime.now(UTC)
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None or moment.utcoffset() != UTC.utcoffset(None):
        raise BudgetRefused("--at is a UTC time (with a Z or +00:00 offset)")
    return moment


def _meko_exhausted(ledger: QuotaLedger, bucket: str) -> bool:
    """Whether Meko has reported ``bucket`` used up this month, as the ledger recorded it (the same
    check ``rta run`` makes before a world). The ledger's other refusals are left to the balance."""
    try:
        ledger.check(BUCKET_TOOLS[bucket])
    except LedgerCorrupt:
        raise
    except BudgetExceeded as exc:
        return exc.scope == "meko"
    return False


def _frozen_plan() -> dict[str, Any]:
    """The plan's fields as the tuning freeze record holds them (checked by ``rta.freeze``)."""
    try:
        record = load_record()
    except FreezeRecordError as exc:
        raise BudgetRefused(str(exc)) from None
    if record is None:
        raise BudgetRefused("there is no tuning freeze record: give the plan with --budget")
    return record.model_dump(mode="json")


def _reconcile(args: argparse.Namespace) -> int:
    try:
        record = _frozen_plan() if args.budget is None else _load(args.budget)["freeze_record"]
        alloc = {b: record["allocation"][b] for b in RUN_BUCKETS}
        caps = {b: record["budget"][b]["cap"] for b in RUN_BUCKETS}
        end_date = datetime.fromisoformat(record["end_date"])
        replication = record["live_replication"]
        if not replication:
            raise BudgetRefused(
                "the plan has no live replication world, so no live world of the study starts"
            )
        if not set(replication["seeds"]) <= set(REPORTED_SEEDS):  # a stale or edited plan
            raise BudgetRefused(
                f"the plan's live replication names seeds that are not reported worlds ({REPORTED_RANGE}):"
                f" {', '.join(str(s) for s in replication['seeds'] if s not in REPORTED_SEEDS)};"
                " plan again with `rta budget plan`"
            )
        worlds = len(replication["seeds"])
        at = _moment(args.at)
        portal = _counts(args.portal, "--portal")
        if args.ledger is not None:
            if not args.ledger.is_file():
                raise BudgetRefused("--ledger names no file; give the quota ledger's path")
            ledger_file = QuotaLedger(args.ledger, clock=lambda: at)
            ledger = {b: ledger_file.used(b) for b in RUN_BUCKETS}
            exhausted = frozenset(b for b in RUN_BUCKETS if _meko_exhausted(ledger_file, b))
        else:
            ledger = _counts(args.ledger_count, "--ledger-count")
            exhausted = frozenset()
        if not 0 <= args.worlds_done < worlds or not 0 <= args.repeats_used <= REPEAT_ALLOCATIONS:
            raise BudgetRefused(
                f"--worlds-done is 0 to {worlds - 1} and --repeats-used 0 to {REPEAT_ALLOCATIONS}"
            )
        needed = worlds - args.worlds_done + REPEAT_ALLOCATIONS - args.repeats_used
        result = reconcile(
            ledger=ledger,
            portal=portal,
            alloc=alloc,
            caps=caps,
            end_date=end_date,
            at=at,
            still_needed=needed,
            exhausted=exhausted,
        )
        first = opens(NAMED_MONTH)
        if first - MONTH_END_MARGIN <= at < first:  # as rta run refuses it (rta.detect.replication)
            result["refusals"].append(f"a live world of the study starts from {first:%Y-%m-%dT%H:%M:%SZ} on")
            result["start"] = False
    except LedgerCorrupt:
        print("rta budget: the ledger cannot be read; repair it before any live world", file=sys.stderr)
        return 2
    except (KeyError, TypeError):
        print("rta budget: --budget is not a result of `rta budget plan`", file=sys.stderr)
        return 2
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:  # BudgetRefused is a ValueError
        print(f"rta budget: {exc}", file=sys.stderr)
        return 2
    if args.out is not None:
        try:
            _write(args.out, result)
        except OSError as exc:
            print(f"rta budget: cannot write --out: {exc.strerror or exc}", file=sys.stderr)
            return 2
    print(
        f"{'Bucket':<16}{'Ledger':>8}{'Portal':>8}{'Diff':>7}{'Taken':>8}{'Cap':>8}{'Balance':>9}{'Alloc':>7}"
    )
    for b, entry in result["buckets"].items():
        print(
            f"{b:<16}{entry['ledger']:>8}{entry['portal']:>8}{entry['difference']:>7}{entry['reconciled']:>8}"
            f"{entry['cap']:>8}{entry['balance']:>9}{entry['allocation']:>7}"
        )
    print(
        "They agree."
        if result["agree"]
        else "They differ: the ledger takes the larger count (the protocol allows no tolerance)."
    )
    for warning in result["warnings"]:
        print(f"Warning: {warning}")
    if not result["start"]:
        for refusal in result["refusals"]:
            print(f"Refused: {refusal}")
        print("Do not start the world.")
        return 1
    portal_args = " ".join(f"--portal {b}={portal[b]}" for b in RUN_BUCKETS)
    cost_args = " ".join(f"--cost {b}={max(record['costs'][b].values())}" for b in RUN_BUCKETS)
    print("The world may start. Pass the same readings to rta run, which records the reconciliation:")
    print(f"  {cost_args} {portal_args}")
    return 0
