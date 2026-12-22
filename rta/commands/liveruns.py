"""``rta liveruns``: what the two live tuning runs of arm C show, next to FakeMeko
(``rta.eval.live_evidence``, docs/live-evidence.md). It reads four saved runs and makes no Meko or model
call."""

from __future__ import annotations

import argparse
from pathlib import Path


def register(commands: argparse._SubParsersAction) -> None:
    evidence = commands.add_parser(
        "liveruns",
        help="count the two live tuning runs of arm C next to FakeMeko (docs/live-evidence.md)",
    )
    evidence.add_argument(
        "--data", type=Path, default=Path("data/generated"),
        help="the folder with the saved runs in runs/ and live-runs/ (default data/generated)",
    )  # fmt: skip
    evidence.add_argument(
        "--out", type=Path, default=Path("data/generated/live-evidence"),
        help="where to write live-evidence.md and results/live-evidence.json (docs/ for the published ones;"
        " default data/generated/live-evidence, ignored by git)",
    )  # fmt: skip
    evidence.set_defaults(handler=_evidence)


def _evidence(args: argparse.Namespace) -> int:
    import asyncio

    from rta.eval.live_evidence import LIVE_RUNS, LiveEvidenceError, read_pair, report
    from rta.eval.live_evidence_page import render, summary
    from rta.freeze import FreezeRecordError, load_record
    from rta.world.generator import dumps_json

    async def pairs() -> list:
        runs, live = args.data / "runs", args.data / "live-runs"
        return [
            await read_pair(seed, runs / f"seed-{seed}-memory-patterns-model", live / name)
            for seed, name in LIVE_RUNS.items()
        ]

    try:
        record = load_record()
        if record is None:
            print("rta liveruns refused: there is no tuning freeze record, so no fitted cutoff")
            return 2
        cutoffs = {record.tau("C", backend) for backend in ("fake", "live")}
        if len(cutoffs) != 1:
            print("rta liveruns refused: the page reads both backends at one cutoff")
            return 2
        found = report(asyncio.run(pairs()), cutoffs.pop())
        page = render(found)
    except (FreezeRecordError, LiveEvidenceError, ValueError) as exc:
        print(f"rta liveruns refused: {exc}")
        return 2
    counts = args.out / "results" / "live-evidence.json"
    counts.parent.mkdir(parents=True, exist_ok=True)
    counts.write_bytes(dumps_json(found))
    (args.out / "live-evidence.md").write_bytes(page.encode())
    print("\n".join(f"- {line}" for line in summary(found)))
    print(f"written to {args.out / 'live-evidence.md'} and {counts}")
    return 0
