"""Produce the two replays the demo shows, if they are missing or stale.

Both arms run with rules agents on FakeMeko through ``rta.detect.run.run_world``, exactly as
``rta run`` and ``rta pilot`` do, at the default cutoff (72, the pilot's fitted cutoff for both
arms). The settings are built here, not read: FakeMeko needs no other setting, so the demo reads
no settings file, needs no key and can never spend Meko quota, whatever ``RTA_MEKO_MODE`` says.
"""

from __future__ import annotations

import json
from pathlib import Path

from rta.config import MekoMode, Settings
from rta.detect.pipeline import DEFAULT_CUTOFF
from rta.detect.run import run_world
from rta.ui.data import AGENTS, ARMS, run_directory
from rta.world.generator import GENERATOR_VERSION

OUTPUTS = ("decisions.jsonl", "trace.jsonl", "summary.json", "world/manifest.json")


def demo_settings() -> Settings:
    """FakeMeko settings built without reading the environment or any settings file."""
    return Settings.model_construct(meko_mode=MekoMode.FAKE)


def is_current(directory: Path) -> bool:
    """Whether a run directory holds a complete run of this generator at the default cutoff.
    ``summary.json`` is written last, so a run that stopped half-way has none."""
    if not all((directory / name).is_file() for name in OUTPUTS):
        return False
    try:
        manifest = json.loads((directory / "world" / "manifest.json").read_text("utf-8"))
        summary = json.loads((directory / "summary.json").read_text("utf-8"))
    except (OSError, ValueError):
        return False
    return (
        manifest.get("generator_version") == GENERATOR_VERSION
        and summary.get("agents") == AGENTS
        and summary.get("stats", {}).get("cutoff") == DEFAULT_CUTOFF
    )


async def prepare(runs: Path, seed: int, *, refresh: bool = False) -> list[str]:
    """Run each arm whose replay is missing or stale (every arm with ``refresh``); returns the
    arms that ran."""
    ran = []
    for arm in ARMS:
        if refresh or not is_current(run_directory(runs, seed, arm)):
            await run_world(seed, Path(runs), memory=arm, agents=AGENTS, settings=demo_settings())
            ran.append(arm)
    return ran
