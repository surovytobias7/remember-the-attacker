"""The loop over the runs that ``rta noreusemodel run`` and ``rta secondmodel run`` share, and the options and
the exit codes that go with it. A helper module, not a command."""

from __future__ import annotations

import argparse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any


async def make_runs(
    out: Path, runs: Sequence[tuple[str, Callable[[], Awaitable[Mapping[str, Any]]]]], then: str
) -> int:
    """Make every run of ``runs`` (its id, and what makes it) that is not complete, in order, and print how
    each went, never an outcome. The exit code: 0 when all are complete, 2 for a refusal that starting again
    would not change, 3 for a failure that may pass."""
    from rta.detect.claude_cli import ModelRunFailed, PinMismatch
    from rta.detect.model_launch import SUMMARY

    for run_id, make in runs:
        if (out / run_id / SUMMARY).is_file():
            print(f"{run_id}: complete, not run again", flush=True)
            continue
        try:
            done = await make()
        except PinMismatch as exc:  # starting again would not help
            print(f"{run_id}: refused: {exc}")
            return 2
        except (ModelRunFailed, OSError) as exc:  # a call, the CLI's folder or the disk; may pass
            print(f"{run_id}: failed: {exc}\nIts answers so far are kept; the same command goes on.")
            return 3
        kept = done["model"].get("answers", {}).get("from_cache")
        finished = done.get("finished_run", {}).get("answers_used")  # ``rta secondmodel`` only
        if finished is not None:
            kept -= finished
        print(f"{run_id}: complete, {done['model'].get('cli_calls')} calls,"
              f" {kept} answers from an earlier start"
              + ("" if finished is None else f", {finished} from the finished run"), flush=True)  # fmt: skip
    print(f"every run is complete: {then}")
    return 0


def print_states(rows: Sequence[Mapping[str, Any]]) -> None:
    for row in rows:
        print(f"{row['run_id']:<34}{row['answered']:>6} answers  {row['state']}")
    print(f"{sum(row['state'] == 'complete' for row in rows)} of {len(rows)} runs are complete")


def add_parallel(parser: argparse.ArgumentParser) -> None:
    from rta.commands._model import DEFAULT_PARALLEL, _positive

    parser.add_argument("--parallel", type=_positive, default=DEFAULT_PARALLEL,
                        help="model calls at a time (default %(default)s)")  # fmt: skip
