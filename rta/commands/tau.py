"""``rta tau``: τ(C, live) from the guided live tuning runs' records (item A8 of
docs/tuning-freeze.md; ``rta.eval.live_tau``, docs/live-tau.md). It reads two existing run
directories and the live-run log next to the quota ledger, and makes no Meko or model call."""

from __future__ import annotations

import argparse
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    tau = commands.add_parser(
        "tau",
        help="fit τ(C, live) from the live tuning runs' records of seeds 0 and 1 (no Meko or model call)",
    )
    tau.add_argument(
        "--run", type=Path, action="append", default=[], required=True, metavar="DIR",
        help="a completed live tuning run's directory (rta run --seed <0,1> --memory patterns --agents"
        " model --live-confirm); give it once for seed 0 and once for seed 1",
    )  # fmt: skip
    tau.add_argument(
        "--ledger", type=Path, default=None,
        help="the quota ledger whose live-run log decides which run of a world counts (default:"
        " RTA_LEDGER_FILE; a dry run's is <out>/live-dry-run/ledger.jsonl)",
    )  # fmt: skip
    tau.add_argument(
        "--dry-run-records", action="store_true",
        help="a rehearsal: also take live-path dry runs on FakeMeko; the result says so and has no"
        " entry for the freeze record",
    )  # fmt: skip
    tau.add_argument(
        "--out", type=Path, default=Path("data/generated/runs"),
        help="where to write fit-memory-patterns-model-live.json (a rehearsal: ...-live-dry-run.json;"
        " default data/generated/runs, ignored by git)",
    )  # fmt: skip
    tau.set_defaults(handler=_tau)


def _tau(args: argparse.Namespace) -> int:
    from rta.detect.live_log import LiveLog, LiveRunRefused
    from rta.eval.live_tau import LiveTauRefused, fit_live_tau

    ledger = args.ledger
    if ledger is None:
        from rta.commands import settings_or_report

        settings = settings_or_report()
        if settings is None:
            return 2
        ledger = settings.ledger_file
    try:
        log_runs = LiveLog.beside(ledger).runs()
    except LiveRunRefused as exc:  # fixed text
        print(f"τ(C, live) refused: {exc}")
        return 2
    except OSError as exc:  # the log's folder or lock: the category only
        print(f"τ(C, live) refused: the live-run log next to {ledger} cannot be read ({type(exc).__name__})")
        return 2
    try:
        result = fit_live_tau(args.run, args.out, log_runs=log_runs, dry_run_records=args.dry_run_records)
    except LiveTauRefused as exc:  # fixed text: paths, fields and values only
        print(f"τ(C, live) refused: {exc}")
        return 2
    worlds = ", ".join(
        f"seed {w['seed']} {w['benign_fp_customers']} of {w['benign_cohort']}" for w in result["worlds"]
    )
    print(f"τ(C, live) = {result['cutoff']}: {result['benign_fp_customers']} of {result['benign_cohort']}"
          f" benign customers flagged in the pooled tuning worlds ({worlds})")  # fmt: skip
    if result["freeze_entry"] is None:
        print("dry-run records: a rehearsal, no entry for the freeze record")
    else:
        print("freeze record taus entry: freeze_entry in the file below")
    print(f"written to {result['file']}")
    return 0
