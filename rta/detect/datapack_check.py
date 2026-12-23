"""Whether Meko makes new datapacks now: ``rta live check --connect --try-datapacks``
(docs/live-runs.md, "Ready to start").

A live run makes its two datapacks after its ``start`` line, and a run whose datapacks cannot be made
is never repeated ("Runs and reruns" in the protocol). So one failed ``datapack_create`` loses a world,
and the checks right before a run (:mod:`rta.detect.preflight`) do not try that call. This one does,
outside every run: it makes two datapacks, as a run does, through the same set-up gateway, and nothing
ever uses them. Meko lists them as ``rta-check-…``. No quota bucket counts the call, but each datapack
takes one of the plan's datapacks for good. A pass says that Meko made two datapacks a moment ago, not
that it will make the next ones.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from rta.config import Settings
from rta.detect import live
from rta.detect.live_log import LiveRunRefused
from rta.memory import MekoError
from rta.memory.pack_names import PACKS

COUNT = len(PACKS)  # what an arm C run makes


async def try_datapacks(settings: Settings) -> list[str]:
    """Make :data:`COUNT` datapacks that nothing uses and return their names, or raise
    ``LiveRunRefused``. Not while a live run goes on. The caller has checked the settings
    (``rta.detect.live.connect`` does)."""
    backend = live._Backend(settings, None)
    prefix = f"rta-check-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:6]}"
    made: list[str] = []
    with backend.log().running():
        try:
            gateway = backend.open("rta-setup", prefix, backend.setup_datapacks())
        except (OSError, ValueError) as exc:
            raise LiveRunRefused(f"the set-up gateway cannot be opened: {type(exc).__name__}") from None
        try:
            for number in range(1, COUNT + 1):
                name = f"{prefix}-{number}"
                if await gateway.create_datapack(name) is None:
                    raise LiveRunRefused(f"{len(made)} of {COUNT} made: the set-up gateway degraded")
                made.append(name)
        except MekoError as exc:
            raise LiveRunRefused(f"{len(made)} of {COUNT} made: {exc.code or type(exc).__name__}") from None
        finally:
            await gateway.aclose()
    return made
