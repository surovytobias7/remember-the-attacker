"""The live-run log: every run on live Meko, its datapacks and how it ended (F8, F9 and W5 of
docs/tuning-freeze.md; docs/live-runs.md).

One append-only JSONL file next to the quota ledger (``meko-live-runs.jsonl``), shared by every
process under the ledger's file lock, with three kinds of line:

- ``start``: a run began (its run id, its world key, and whether it is a repeat or a rerun);
- ``datapacks``: the datapacks made for it, written as soon as they exist;
- ``end``: it ended, ``completed`` or ``failed``, with the reason, whether a repeat may follow,
  the writes still in doubt and the datapacks they retire.

Every datapack named in the file served one run and is **retired**: no later run uses it again
("What each arm sees", State: "it serves one run only"), whether its run completed, failed or
never ended. :meth:`LiveLog.check_new` refuses a datapack the file already holds.

It also decides what a new run of a world is (``slot``), under "Runs and reruns": the first run,
the one repeat of a failed run (only immediately after it, before any other run starts), or a
rerun the owner declares after a change. A run that started and never ended (a crash) is a failed
run, so the next start of its world is its repeat. Nothing in the file is secret: run ids,
datapack ids, reasons and the pending writes' keys.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rta.memory.ledger import file_lock, heal_torn_tail

LIVE_LOG = "meko-live-runs.jsonl"  # next to the ledger


class LiveRunRefused(RuntimeError):
    """A run the live-run log does not allow (nothing was created or spent). The message is
    fixed text plus run ids, which are ours."""


@dataclass
class RunEntry:
    """One run as the log holds it."""

    run_id: str
    world: str
    repeat_of: str | None
    rerun: str | None
    started: str
    datapacks: list[str] = field(default_factory=list)
    status: str | None = None  # None while running (or after a crash), else completed or failed
    reason: str | None = None
    repeatable: bool = False


@dataclass(frozen=True)
class Slot:
    """What a new run of a world is: ``repeat_of`` the failed run it repeats, or None."""

    repeat_of: str | None
    rerun: str | None


class LiveLog:
    def __init__(self, path: Path, *, clock: Any = None) -> None:
        self.path = path
        self._clock = clock or (lambda: datetime.now(UTC))

    @classmethod
    def beside(cls, ledger_file: Path) -> LiveLog:
        return cls(ledger_file.with_name(LIVE_LOG))

    @property
    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    # ----- reading ---------------------------------------------------------------------------------

    def runs(self) -> list[RunEntry]:
        """Every run, in the order they started."""
        with file_lock(self.lock_path):
            return self._runs()

    def retired(self) -> set[str]:
        """Every datapack a run used: none may be used again."""
        return {pack for run in self.runs() for pack in run.datapacks}

    def _runs(self) -> list[RunEntry]:
        if not self.path.exists():
            return []
        heal_torn_tail(self.path)
        runs: dict[str, RunEntry] = {}
        for number, line in enumerate(self.path.read_text("utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                kind = entry["event"]
                run_id = entry["run"]
                if kind == "start":
                    runs[run_id] = RunEntry(
                        run_id, entry["world"], entry.get("repeat_of"), entry.get("rerun"), entry["ts"]
                    )
                elif kind == "datapacks":
                    runs[run_id].datapacks.extend(entry["ids"])
                elif kind == "end":
                    run = runs[run_id]
                    run.status, run.reason = entry["status"], entry.get("reason")
                    run.repeatable = bool(entry.get("repeatable"))
                else:
                    raise KeyError(kind)
            except (ValueError, KeyError, TypeError):
                # Fail closed, as the ledger does: a log that cannot be read cannot show which
                # datapacks are retired or which run may be repeated.
                raise LiveRunRefused(
                    f"the live-run log is unreadable at line {number}; repair it first"
                ) from None
        return list(runs.values())

    # ----- the rules ------------------------------------------------------------------------------

    def slot(self, world: str, *, rerun: str | None = None) -> Slot:
        """What a new run of ``world`` would be, or :class:`LiveRunRefused`. A crashed run (started,
        never ended) counts as failed and repeatable."""
        with file_lock(self.lock_path):
            return self._slot(self._runs(), world, rerun)

    @staticmethod
    def _slot(runs: list[RunEntry], world: str, rerun: str | None) -> Slot:
        if rerun is not None:
            if not rerun.strip():
                raise LiveRunRefused("a rerun needs its reason (the change it follows)")
            return Slot(None, rerun.strip())
        mine = [run for run in runs if run.world == world]
        # Only the runs since the last declared rerun count: a rerun starts the world afresh.
        starts = [i for i, run in enumerate(mine) if run.rerun is not None]
        current = mine[starts[-1] :] if starts else mine
        if not current:
            return Slot(None, None)
        last = current[-1]
        if last.status == "completed":
            raise LiveRunRefused(
                f"world {world} already has a complete live run ({last.run_id}); after a change to"
                " prompts, rules or code, declare a rerun (--live-rerun REASON)"
            )
        if last.repeat_of is not None:
            raise LiveRunRefused(
                f"world {world} has had its one repeat ({last.run_id} failed too): no further"
                " repeat, the pair is missing"
            )
        if last.status == "failed" and not last.repeatable:
            raise LiveRunRefused(
                f"run {last.run_id} of world {world} failed in a way that is not repeated"
                f" ({last.reason}): the pair is missing"
            )
        if runs[-1].run_id != last.run_id:
            raise LiveRunRefused(
                f"run {last.run_id} of world {world} failed, but another live run started after it:"
                " a repeat runs immediately after the failed run, before anything else"
            )
        return Slot(last.run_id, None)

    def check_new(self, packs: Iterable[str]) -> None:
        """Refuse datapacks the log already holds (they served a run and are retired)."""
        used = self.retired() & set(packs)
        if used:
            raise LiveRunRefused("a datapack of this run already served another run; it is never used again")

    # ----- writing ----------------------------------------------------------------------------------

    def start(self, run_id: str, world: str, slot: Slot, *, extra: Mapping[str, Any] | None = None) -> None:
        """Record a run's start, after checking under the same lock that its slot still holds (two
        processes cannot both take a world's one repeat)."""
        with file_lock(self.lock_path):
            runs = self._runs()
            if any(run.run_id == run_id for run in runs):
                raise LiveRunRefused("this run id is in the live-run log already; every run gets a new one")
            if self._slot(runs, world, slot.rerun) != slot:
                raise LiveRunRefused(
                    f"another process changed what a new run of world {world} is; start again"
                )
            for run in runs:
                if run.status is None and run.run_id == slot.repeat_of:
                    # A crashed run: it ends here, failed, before its repeat starts.
                    self._append({
                        "event": "end", "run": run.run_id, "status": "failed",
                        "reason": "crash: the run started and never ended", "repeatable": True,
                    })  # fmt: skip
            self._append({
                "event": "start", "run": run_id, "world": world, "repeat_of": slot.repeat_of,
                "rerun": slot.rerun, **dict(extra or {}),
            })  # fmt: skip

    def datapacks(self, run_id: str, ids: Iterable[str]) -> None:
        with file_lock(self.lock_path):
            self._append({"event": "datapacks", "run": run_id, "ids": sorted(ids)})

    def end(
        self,
        run_id: str,
        status: str,
        *,
        reason: str | None = None,
        repeatable: bool = False,
        pending: list[dict[str, str]] | None = None,
        retired_by_doubt: Iterable[str] = (),
    ) -> None:
        with file_lock(self.lock_path):
            self._append({
                "event": "end", "run": run_id, "status": status, "reason": reason, "repeatable": repeatable,
                "pending": pending or [], "retired_by_doubt": sorted(retired_by_doubt),
            })  # fmt: skip

    def _append(self, record: dict[str, Any]) -> None:
        stamp = self._clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as handle:
            handle.write((json.dumps({"ts": stamp, **record}, sort_keys=True) + "\n").encode())
            handle.flush()
            os.fsync(handle.fileno())
