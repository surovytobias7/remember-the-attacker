"""Produce the two replays the demo shows, if they are missing or stale.

Both arms run with rules agents on FakeMeko through ``rta.detect.run.run_world``, as ``rta run``
and ``rta pilot`` do, at the default cutoff (72, the pilot's fitted cutoff for both arms), plus
the opt-in fraud-playbook explanation (docs/playbooks.md), which adds a section to each case view
and changes no decision, and the opt-in case-file artifacts (docs/detection.md, "Case files and
token usage"), which change no decision either. The memory arm also writes the opt-in pattern cards
(docs/playbooks.md, "Pattern cards") and records the opt-in retrieval gaps (docs/retrieval-gaps.md),
explanation only too. The settings are built here, not read: FakeMeko
needs no other setting, so the demo reads no settings file, needs no key and can never spend Meko
quota, whatever ``RTA_MEKO_MODE`` says.

A replay is written to a temporary directory next to its final place, stamped
(``rta.ui.data.run_stamp``) and only then moved into place, so a replay that stopped half-way is
never shown, and a replay made by other code (a changed detector, generator or FakeMeko) is
replayed again. The previous replay is kept until its replacement is in place, and a directory
without a demo stamp is never replaced: it is not the demo's to delete.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from rta.config import MekoMode, Settings
from rta.detect.run import run_world
from rta.ui.data import AGENTS, ARMS, ON, STAMP, DemoDataError, run_directory, run_stamp, stale_reason


def demo_settings() -> Settings:
    """FakeMeko settings built without reading the environment or any settings file."""
    return Settings.model_construct(meko_mode=MekoMode.FAKE)


def is_current(runs: Path, seed: int, arm: str) -> bool:
    """Whether ``runs`` holds a complete replay of ``seed`` by ``arm``, made by this code."""
    return stale_reason(run_directory(runs, seed, arm), seed, arm) is None


async def replay(runs: Path, seed: int, arm: str) -> Path:
    """Replay one arm into a temporary directory, stamp it, then move it into place."""
    runs = Path(runs)
    final = run_directory(runs, seed, arm)
    if final.exists() and not (final / STAMP).is_file():
        raise DemoDataError(f"{final} is not a demo replay; move it away or choose another --runs")
    partial = runs / f".partial-{final.name}-{os.getpid()}"
    previous = runs / f".previous-{final.name}-{os.getpid()}"
    for leftover in (partial, previous):  # from an earlier process that stopped half-way
        shutil.rmtree(leftover, ignore_errors=True)
    try:
        result = await run_world(
            seed,
            partial,
            memory=arm,
            agents=AGENTS,
            settings=demo_settings(),
            playbooks=True,
            meko_trace=True,
            pattern_cards=arm == ON,  # memory off learns no pattern, so it has no card to write
            retrieval_gaps=arm == ON,  # and searches nothing, so it has no gap
        )
        made = Path(result["directory"])
        (made / STAMP).write_text(json.dumps(run_stamp(seed, arm), indent=2) + "\n", "utf-8")
        if final.exists():
            final.rename(previous)
        try:
            made.rename(final)
        except BaseException:
            if previous.exists() and not final.exists():
                previous.rename(final)  # put the previous replay back
            raise
        shutil.rmtree(previous, ignore_errors=True)
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    return final


async def prepare(runs: Path, seed: int, *, refresh: bool = False) -> list[str]:
    """Replay each arm whose replay is missing or stale (every arm with ``refresh``); returns the
    arms that ran."""
    ran = []
    for arm in ARMS:
        if refresh or not is_current(runs, seed, arm):
            await replay(runs, seed, arm)
            ran.append(arm)
    return ran
