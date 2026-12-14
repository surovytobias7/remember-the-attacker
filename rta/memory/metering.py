"""Which of the time-to-searchable measurement's poll tools the quota ledger meters.

Whether Meko meters ``datapack_describe`` and ``memory_get_all`` is not known yet: the owner
measures it in an isolated test before tuning (item L8 of docs/tuning-freeze.md; the evaluation
protocol, "How many worlds run live", step 1). Until a test shows that Meko does not meter a tool,
the ledger meters it, in the bucket ``rta.memory.ledger.POLL_BUCKETS`` names (conservatively, as a
memory search). Set ``RTA_MEKO_METER_DATAPACK_DESCRIBE=false`` or
``RTA_MEKO_METER_MEMORY_GET_ALL=false`` only after such a test.
"""

from __future__ import annotations

from pydantic import Field

from rta.config import RtaSettings


class MeteringSettings(RtaSettings):
    """Whether the ledger meters each poll tool (both by default)."""

    meter_datapack_describe: bool = Field(default=True, validation_alias="RTA_MEKO_METER_DATAPACK_DESCRIBE")
    meter_memory_get_all: bool = Field(default=True, validation_alias="RTA_MEKO_METER_MEMORY_GET_ALL")

    def unmetered(self) -> frozenset[str]:
        """The poll tools the ledger does not meter (``QuotaLedger.unmetered``)."""
        tools = {
            "datapack_describe": self.meter_datapack_describe,
            "memory_get_all": self.meter_memory_get_all,
        }
        return frozenset(tool for tool, metered in tools.items() if not metered)
