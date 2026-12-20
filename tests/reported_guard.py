"""The guard that stops every test from building a reported or burned world (seeds 2-22), or a
v2 test world (v2/test/01-20, internal seeds -21001 to -21020; docs/v2-worlds.md).

``tests/conftest.py`` installs it for every test. It replaces the generator's builder, so that a
world for any of these seeds raises ``ReportedWorldBuilt`` before anything of it exists, even when
a synthetic freeze record lets the seed through the gate. A test that wants to show the gate let a
reported seed through expects that exception.
"""

from __future__ import annotations

import pytest

import rta.world.generator
from rta.seeds import BURNED_SEEDS, REPORTED_SEEDS
from rta.world.v2.scenarios import held_out_seeds

# Never built in a test: the reported seeds 3-22, the burned seed 2 and every v2 test world (the
# v2 generator builds through the same Builder, so the guard covers it too).
NEVER_BUILT = frozenset({*BURNED_SEEDS, *REPORTED_SEEDS, *held_out_seeds()})


class ReportedWorldBuilt(Exception):
    """Raised instead of building a reported world: the gate let the seed through."""


def guard_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    real = rta.world.generator.Builder

    def guarded(config, seed, *args, **kwargs):
        if seed in NEVER_BUILT:
            raise ReportedWorldBuilt(seed)
        return real(config, seed, *args, **kwargs)

    monkeypatch.setattr(rta.world.generator, "Builder", guarded)
