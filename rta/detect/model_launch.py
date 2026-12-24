"""What the exploratory model runs have in common (``rta noreusemodel`` and ``rta secondmodel``): what a
client must be, one process per folder, the commit a run was made with, and what its attempt log says about
all of its starts. ``rta.commands._modelruns`` has the loop over the runs."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import Any

from rta.detect.live_log import _try_lock
from rta.detect.model_client import CallLog
from rta.world.generator import dumps_json

SUMMARY = "summary.json"


class RunRefused(ValueError):
    """The run cannot start, or its record does not hold; nothing was called."""


def check_client(client: Any) -> None:
    if not getattr(client, "strict", False):
        raise RunRefused("these runs never fall back to the rules: the model client must be strict")
    if getattr(client, "cache_mode", None) != "run":
        raise RunRefused("each run keeps its own answers and shares none: the answer cache must be 'run'")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@cache
def code_version() -> str | None:
    """The commit this process started from, with ``-dirty`` if a file of ``rta`` differs from it."""
    commit = _git("rev-parse", "HEAD")
    changed = _git("--no-optional-locks", "status", "--porcelain", "--", ".")
    if not commit or changed is None:
        return None
    return f"{commit}-dirty" if changed else commit


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            ["git", *args],  # noqa: S607 - git from PATH, as every developer runs it
            cwd=Path(__file__).parents[1], capture_output=True, text=True, check=False,
        )  # fmt: skip
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


@contextmanager
def one_at_a_time(out: Path) -> Iterator[None]:
    """Refuse a second process on the same folder: both would ask the same questions. The operating
    system drops the lock when its process dies."""
    out.mkdir(parents=True, exist_ok=True)
    with (out / ".running").open("a+b") as handle:
        if not _try_lock(handle):
            raise RunRefused(f"another process runs in {out}")
        yield


def write_summary(directory: Path, summary: Mapping[str, Any]) -> None:
    """Written last and in one step: without it a run is not complete."""
    staged = directory / f".{SUMMARY}.tmp"
    staged.write_bytes(dumps_json(summary))
    os.replace(staged, directory / SUMMARY)


def log_counts(path: Path) -> dict[str, Any] | None:
    """The calls of all of a run's starts, from its attempt log; None without a log. A line that a kill
    cut short is left out and counted."""
    if not path.is_file():
        return None
    count: Counter[str] = Counter()
    failed: Counter[str] = Counter()
    tokens: Counter[str] = Counter()
    answered: Counter[tuple[str, str]] = Counter()
    call_seconds = pause_seconds = 0.0
    times: list[str] = []
    for line in path.read_text("utf-8", errors="replace").splitlines():
        try:
            entry = json.loads(line)
            event, at = entry["event"], entry["at"]
        except (ValueError, KeyError, TypeError):
            count["unreadable"] += 1
            continue
        times.append(at)
        count[event] += 1
        if event == "pause_end":
            pause_seconds += entry["seconds"]
        if event != "attempt":
            continue
        call_seconds += entry.get("seconds") or 0
        for used in (entry.get("usage") or {}).values():
            tokens.update({k: n for k, n in used.items() if k.endswith("Tokens")})
        if entry["kind"] == "ok" and entry.get("valid"):
            answered[entry["channel"], entry["input_sha256"]] += 1
        else:
            failed["invalid_answer" if entry["kind"] == "ok" else entry["kind"]] += 1
    return {
        "starts": count["run_start"],
        "calls": count["attempt_start"],
        "answered": answered.total(),
        "answered_more_than_once": sum(n > 1 for n in answered.values()),
        "without_a_valid_answer": dict(sorted(failed.items())),
        "cut_off": count["attempt_start"] - count["attempt"],  # still going when the process died
        "pauses": count["pause_end"],
        "pause_seconds": round(pause_seconds),
        "call_seconds": round(call_seconds),
        "tokens": dict(sorted(tokens.items())),
        "unreadable_lines": count["unreadable"],
        "first": min(times, default=None),
        "last": max(times, default=None),
    }


def states(out: Path, logs: Path, run_ids: Sequence[str]) -> list[dict[str, Any]]:
    """Which runs are complete, and how far the others are. No outcome of a run is read."""
    rows = []
    for run_id in run_ids:
        path = CallLog(logs).path(run_id)
        counts = log_counts(path)
        if (out / run_id / SUMMARY).is_file():
            state = "complete"
        elif counts is None:
            state = "not started"
        else:
            state = _last_state(path)
        rows.append({"run_id": run_id, "state": state, "answered": counts["answered"] if counts else 0})
    return rows


def _last_state(path: Path) -> str:
    """What an incomplete run's log ends with. A failure stands until the next start: the calls that were
    still going then end after it."""
    state = "started"
    for line in path.read_text("utf-8", errors="replace").splitlines():
        try:
            entry: Mapping[str, Any] = json.loads(line)
            event = entry["event"]
        except (ValueError, KeyError, TypeError):
            continue
        if event in ("pause_start", "pause_extended"):
            state = f"paused ({entry.get('reason')}) until {entry.get('planned_until')}"
        elif event in ("run_failed", "gave_up", "run_refused"):
            state = f"failed: {entry.get('reason')}"
        elif event == "run_start" or (event == "pause_end" and not state.startswith("failed")):
            state = "started"
    return state
