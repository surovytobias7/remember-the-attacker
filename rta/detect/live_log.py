"""The live-run log: every run on live Meko, its datapacks and how it ended (F8, F9 and W5 of
docs/tuning-freeze.md; docs/live-runs.md).

One append-only JSONL file next to the quota ledger (``meko-live-runs.jsonl``), shared by every
process under a file lock, with five kinds of line:

- ``start``: a run began (its run id, its world key, and whether it is a repeat or a rerun);
- ``datapacks``: a datapack made for it, written as soon as ``datapack_create`` returned it;
- ``probes``: its probe results so far (L2), written as each one comes in;
- ``no_repeat``: a failed run whose repeat the month could not give a full allocation, so it is
  never repeated (its pair is missing);
- ``end``: it ended, ``completed`` or ``failed``, with the reason, whether a repeat may follow,
  the writes still in doubt and the datapacks they retire.

Every datapack named in the file served one run and is **retired**: no later run uses it again
("What each arm sees", State: "it serves one run only"), whether its run completed, failed or
never ended. :meth:`LiveLog.add_datapack` checks and records a new one in one locked step.

It also decides what a new run of a world is (``slot``), under "Runs and reruns": the first run,
the one repeat of a failed run (only immediately after it, before any other run starts), or a
rerun the owner declares after a change. Only one live run goes at a time per log
(:meth:`LiveLog.running`, an OS-held lock kept for the whole world, its repeat included), so a run
that started and never ended belongs to a process that died: the next live run, of any world,
ends it as a failed run (with the writes the write index still holds pending for its datapacks)
as soon as it takes the lock. Like any failed run, it is repeated only if no other run started
after it.

The file fails closed, like the ledger: a line that cannot be read, a second ``start`` or ``end``
of one run, or a line for a run that never started refuses every live run until it is repaired.
Nothing in the file is secret: run ids, datapack ids, reasons and the pending writes' keys.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rta.memory.errors import StorageFailed
from rta.memory.factory import WRITE_INDEX
from rta.memory.gateway import WriteIndex
from rta.memory.ledger import file_lock, heal_torn_tail

LIVE_LOG = "meko-live-runs.jsonl"  # next to the ledger
STATUSES = ("completed", "failed")


class LiveRunRefused(RuntimeError):
    """A run the live-run log does not allow (nothing was created or spent). The message is
    fixed text plus run ids, which are ours."""


class _Unreadable(Exception):
    pass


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
    probes: dict[str, Any] | None = None  # the latest probe results logged (L2)
    allocation: dict[str, int] | None = None  # its per-run caps, from its start line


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

    @property
    def running_path(self) -> Path:
        return self.path.with_name(self.path.name + ".running")

    @contextmanager
    def running(self) -> Iterator[None]:
        """Hold the log's run lock for one live world (its repeat included), or refuse at once if
        another process holds it. The OS releases it when the process dies, so an unfinished run
        found while holding it was left by a dead process."""
        path = self.running_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as handle:
            # Under the log's lock, so a listing (snapshot) sees the run lock taken only together
            # with the dead runs already ended.
            with file_lock(self.lock_path):
                if not _try_lock(handle):
                    raise LiveRunRefused("another live run is going on this ledger; one runs at a time")
                try:
                    self._end_dead_runs()
                except BaseException:
                    _unlock(handle)
                    raise
            try:
                yield
            finally:
                _unlock(handle)

    def _end_dead_runs(self, only: str | None = None) -> None:
        """With the run lock just taken, no other process is running a world: every run with no
        end belongs to a process that died, and ends here, failed (it may be repeated). Called
        under the log's lock.

        F4: the writes its process claimed and never saw answered are still pending in the write
        index beside the ledger (its datapacks served it alone); they are logged with its end, and
        the datapacks they touched as retired by them."""
        dead = [run for run in self._runs() if run.status is None and only in (None, run.run_id)]
        if not dead:
            return
        try:
            unresolved = WriteIndex(self.path.with_name(WRITE_INDEX)).unresolved()
        except StorageFailed:  # its message is fixed; a dead run's pending writes must not be lost
            raise LiveRunRefused(
                "the write index cannot be read, so a run that never ended cannot be logged with its"
                " pending writes; repair it first"
            ) from None
        for run in dead:
            pending = [
                {"kind": "write", "datapack_id": pack, "key": key}
                for pack, key in unresolved
                if pack in run.datapacks
            ]
            reason = "crash: the run started and never ended"
            if pending:
                reason += ", with a memory write in doubt"
            self._append({
                "event": "end", "run": run.run_id, "status": "failed", "reason": reason, "repeatable": True,
                "pending": pending, "retired_by_doubt": sorted({p["datapack_id"] for p in pending}),
            })  # fmt: skip

    def snapshot(self) -> tuple[list[RunEntry], bool]:
        """Every run and whether a live world is going, read together under the log's lock: a run
        writes its end under this lock before it lets go of the run lock, so an unfinished run
        seen here while no process holds the run lock was left by a process that died."""
        with file_lock(self.lock_path):
            return self._runs(), self.is_running()

    def is_running(self) -> bool:
        """Whether a process holds the run lock now (a live world is going)."""
        path = self.running_path
        if not path.exists():
            return False
        with path.open("a+b") as handle:
            if not _try_lock(handle):
                return True
            _unlock(handle)
            return False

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
                _apply(json.loads(line), runs)
            except (ValueError, KeyError, TypeError, _Unreadable):
                # Fail closed, as the ledger does: a log that cannot be read cannot show which
                # datapacks are retired or which run may be repeated.
                raise LiveRunRefused(
                    f"the live-run log is unreadable at line {number}; repair it first"
                ) from None
        return list(runs.values())

    # ----- the rules ------------------------------------------------------------------------------

    def slot(self, world: str, *, rerun: str | None = None) -> Slot:
        """What a new run of ``world`` would be, or :class:`LiveRunRefused`. A run that never ended
        counts as failed and repeatable (see :meth:`running`)."""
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
            if any(run.status is None and run.run_id == slot.repeat_of for run in runs):
                # A run whose process died (when no run lock was taken): it ends here, failed,
                # with its pending writes, before its repeat starts.
                self._end_dead_runs(only=slot.repeat_of)
            self._append({
                "event": "start", "run": run_id, "world": world, "repeat_of": slot.repeat_of,
                "rerun": slot.rerun, **dict(extra or {}),
            })  # fmt: skip

    def add_datapack(self, run_id: str, pack: str, *, forbidden: Iterable[str] = ()) -> None:
        """Record a datapack just made for ``run_id``, after checking, under the same lock, that no
        run used it before and that it is none of ``forbidden`` (the set-up datapacks). Refused
        datapacks are recorded too, so they stay retired; the run must then stop."""
        with file_lock(self.lock_path):
            runs = self._runs()
            used = {p for run in runs for p in run.datapacks}
            if not any(run.run_id == run_id and run.status is None for run in runs):
                raise LiveRunRefused("datapacks are recorded only for a run that started and is going")
            self._append({"event": "datapacks", "run": run_id, "ids": [pack]})
            if pack in used or pack in set(forbidden):
                raise LiveRunRefused(
                    "a datapack of this run already served another run; it is never used again"
                )

    def no_repeat(self, run_id: str, reason: str) -> None:
        """Record that a failed run is not repeated (the month cannot give its repeat a full
        allocation): its pair is missing, and no later command may run its repeat."""
        with file_lock(self.lock_path):
            self._append({"event": "no_repeat", "run": run_id, "reason": reason})

    def probes(self, run_id: str, results: Mapping[str, Any]) -> None:
        """Log a run's probe results so far (L2), each time one comes in: the latest line holds
        them all, so a process that dies during the probes or the replay cannot lose them."""
        with file_lock(self.lock_path):
            self._append({"event": "probes", "run": run_id, "results": json.loads(json.dumps(dict(results)))})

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


def _text(value: Any, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value:
        raise _Unreadable
    return value


def _apply(entry: Any, runs: dict[str, RunEntry]) -> None:
    """Apply one line to ``runs``, or raise for a line that is malformed or out of order."""
    if not isinstance(entry, dict):
        raise _Unreadable
    kind, run_id, stamp = entry["event"], _text(entry["run"]), _text(entry["ts"])
    if kind == "start":
        if run_id in runs:
            raise _Unreadable  # a second start would hide the first one's datapacks
        allocation = entry.get("allocation")
        if allocation is not None and (
            not isinstance(allocation, dict)
            or not all(isinstance(k, str) and type(v) is int and v >= 0 for k, v in allocation.items())
        ):
            raise _Unreadable
        runs[run_id] = RunEntry(
            run_id, _text(entry["world"]), _text(entry.get("repeat_of"), optional=True),
            _text(entry.get("rerun"), optional=True), stamp, allocation=allocation,
        )  # fmt: skip
        return
    run = runs[run_id]  # a line for a run that never started is unreadable (KeyError)
    if kind == "datapacks":
        ids = entry["ids"]
        if not isinstance(ids, list) or not ids:
            raise _Unreadable
        run.datapacks.extend(_text(pack) for pack in ids)  # type: ignore[misc]
    elif kind == "no_repeat":
        if run.status != "failed":
            raise _Unreadable  # only a failed run's repeat can be refused
        run.repeatable = False
        run.reason = f"{run.reason}; not repeated: {_text(entry['reason'])}"
    elif kind == "probes":
        if run.status is not None or not isinstance(entry["results"], dict):
            raise _Unreadable  # probes belong to a run that is going
        run.probes = entry["results"]
    elif kind == "end":
        status, repeatable = entry["status"], entry.get("repeatable", False)
        if run.status is not None or status not in STATUSES or not isinstance(repeatable, bool):
            raise _Unreadable  # a run ends once
        run.status, run.reason, run.repeatable = status, _text(entry.get("reason"), optional=True), repeatable
    else:
        raise _Unreadable


def _try_lock(handle: Any) -> bool:
    """Take an exclusive lock on ``handle`` without waiting; False if another process holds it."""
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(handle: Any) -> None:
    if sys.platform == "win32":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
