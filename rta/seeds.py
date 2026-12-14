"""The world seeds the evaluation protocol names, in one place (docs/evaluation-protocol.md).

This module imports nothing, so ``rta.freeze`` and the world generator can both read it without
importing each other.

- ``TUNING_SEEDS``: the tuning worlds 0 and 1.
- ``REPORTED_SEEDS``: the twenty reported worlds, seeds 3-22. They must not be generated, examined
  or used for tuning before the tuning freeze commit, and are refused until its record unlocks
  them (``rta.world.generator.check_seed``).
- ``BURNED_SEEDS``: seed 2. It was a reported world, but tests generated and scored it before the
  freeze (PR #49), so the owner replaced it with seed 22 on 14 Dec 2026
  (docs/protocol-changes/2026-12-14-t3-replace-reported-world-seed-22.md). It is refused forever,
  before and after the freeze: it is never a tuning, development or reported world, and the
  freeze record may not name it.
- ``LIVE_REPLICATION_START``: arm C's descriptive live replication (step 6) runs on the reported
  worlds in seed order from this seed on.
"""

from __future__ import annotations

TUNING_SEEDS = (0, 1)
BURNED_SEEDS = (2,)
REPORTED_SEEDS = tuple(range(3, 23))
LIVE_REPLICATION_START = REPORTED_SEEDS[0]
# The text the refusals and documents use for the reported worlds.
REPORTED_RANGE = f"{REPORTED_SEEDS[0]}-{REPORTED_SEEDS[-1]}"
