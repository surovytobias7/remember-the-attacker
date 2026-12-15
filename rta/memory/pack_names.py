"""Names for a run's new datapacks, within Meko's length limit.

Meko refuses a ``datapack_create`` whose name is longer than 60 characters
(``VALIDATION_ERROR``, "Must have at most 60 characters"; seen live on 15 Dec 2026). A full run id,
for example ``seed-100-memory-patterns-rules-20261215T115954Z-914bb1``, leaves no room for ``rta-``
and ``-patterns``, so a long run id is shortened and a hash of the whole id keeps the name unique.
"""

from __future__ import annotations

import hashlib

MAX_NAME_LENGTH = 60
PACKS = ("signals", "patterns")
_MAX_PREFIX = MAX_NAME_LENGTH - max(len(f"-{pack}") for pack in PACKS)
_HASH_LENGTH = 16


def pack_prefix(run_id: str) -> str:
    """The prefix of the run's datapack names (``<prefix>-signals``, ``<prefix>-patterns``):
    ``rta-<run id>`` if both names fit Meko's limit, else the start of it and a hash of the run
    id. The same run id always gives the same prefix."""
    prefix = f"rta-{run_id}"
    if len(prefix) <= _MAX_PREFIX:
        return prefix
    digest = hashlib.sha256(run_id.encode()).hexdigest()[:_HASH_LENGTH]
    return f"{prefix[: _MAX_PREFIX - _HASH_LENGTH - 1].rstrip('-')}-{digest}"
