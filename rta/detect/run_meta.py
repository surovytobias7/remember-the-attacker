"""What a run's ``summary.json`` records about how it was run, so that a later evaluation can check
that it read the run it meant to (``rta.eval.frozen``): the arm's memory and poisoning, the cutoff
its actions used, the world generator version and the wall-clock seconds of the replay."""

from __future__ import annotations

from typing import Any

from rta.detect.memory import MemoryMode
from rta.detect.poisoning import Poisoning
from rta.world.generator import GENERATOR_VERSION


def run_fields(*, memory: str, poisoning: str, cutoff: int, seconds: float) -> dict[str, Any]:
    """The fields ``run_world`` and ``run_world_model`` add to a run's summary."""
    return {
        "memory": MemoryMode(memory).value,
        "poisoning": Poisoning(poisoning).value,
        "cutoff": cutoff,
        "generator_version": GENERATOR_VERSION,
        "seconds": round(seconds, 2),
    }
