"""What a run's ``summary.json`` records about how it was run, so that a later evaluation can check
that it read the run it meant to (``rta.eval.frozen``): the arm's memory and poisoning, the cutoff
its actions used, the world generator version, the wall-clock seconds of the replay and the
SHA-256 of the ``decisions.jsonl`` written next to the summary, which binds those decisions to it."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from rta.detect.memory import MemoryMode
from rta.detect.poisoning import Poisoning
from rta.world.generator import GENERATOR_VERSION


def decisions_digest(path: Path) -> str:
    """SHA-256 of a run's ``decisions.jsonl``, as written."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_fields(
    *, memory: str, poisoning: str, cutoff: int, seconds: float, decisions: Path
) -> dict[str, Any]:
    """The fields ``run_world`` and ``run_world_model`` add to a run's summary; ``decisions`` is the
    run's ``decisions.jsonl``, already written."""
    return {
        "memory": MemoryMode(memory).value,
        "poisoning": Poisoning(poisoning).value,
        "cutoff": cutoff,
        "generator_version": GENERATOR_VERSION,
        "seconds": round(seconds, 2),
        "decisions_sha256": decisions_digest(decisions),
    }
