"""Datapack names stay within Meko's limit (rta/memory/pack_names.py)."""

from __future__ import annotations

import asyncio
from uuid import UUID

import pytest

from rta.detect import live, reported
from rta.detect.memory import MemoryMode
from rta.memory import FakeMeko, MekoError, MemoryGateway
from rta.memory.factory import FAKE_DATAPACKS
from rta.memory.pack_names import MAX_NAME_LENGTH, PACKS, pack_prefix

REFUSED = "seed-100-memory-patterns-rules-20261215T115954Z-914bb1"  # the run live Meko refused


def _gateway(fake: FakeMeko) -> MemoryGateway:
    return MemoryGateway(fake, FAKE_DATAPACKS, agent_id="rta-setup", run_id="t")


@pytest.mark.parametrize("agents", ["rules", "model"])
@pytest.mark.parametrize("memory", [mode.value for mode in MemoryMode])
def test_every_run_id_gives_names_within_the_limit(memory: str, agents: str) -> None:
    for run_id in (
        live.new_run_id(100, memory, agents),
        reported.new_run_id(100, memory, agents),
        reported.new_run_id(100, memory, agents, "governed"),
        reported.new_run_id(100, memory, agents, "naive"),
    ):
        assert all(len(f"{pack_prefix(run_id)}-{pack}") <= MAX_NAME_LENGTH for pack in PACKS)


def test_a_long_run_id_is_shortened_and_stays_unique() -> None:
    prefix = pack_prefix(REFUSED)
    assert prefix.startswith("rta-seed-100-")
    assert pack_prefix(REFUSED) == prefix
    assert pack_prefix(REFUSED[:-1] + "2") != prefix  # only the random suffix differs


def test_a_short_run_id_is_kept_whole() -> None:
    longest = "r" * (MAX_NAME_LENGTH - len("rta-") - len("-patterns"))
    assert pack_prefix(longest) == f"rta-{longest}"
    assert pack_prefix(longest + "r") != f"rta-{longest}r"


def test_the_fake_refuses_a_name_over_the_limit_as_live_meko_does() -> None:
    fake = FakeMeko()
    with pytest.raises(MekoError):
        asyncio.run(_gateway(fake).create_datapack(f"rta-{REFUSED}-signals"))
    assert not fake.datapacks
    assert isinstance(asyncio.run(_gateway(fake).create_datapack("r" * MAX_NAME_LENGTH)), UUID)


def test_the_gateway_makes_exactly_the_names_the_limit_is_computed_for() -> None:
    fake = FakeMeko()
    prefix = pack_prefix(REFUSED)
    assert asyncio.run(_gateway(fake).create_datapacks(prefix)) is not None
    assert set(fake.datapacks) == {f"{prefix}-{pack}" for pack in PACKS}
