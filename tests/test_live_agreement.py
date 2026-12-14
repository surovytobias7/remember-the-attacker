"""The live path's run identity (rta.detect.live) as ``rta agreement`` reads it: a live-path run on
FakeMeko (the dry run) records the same summary fields as ``run_world`` (memory, poisoning, cutoff,
generator version, decisions digest), so the comparison accepts it as the live side.

No live Meko call, no quota and no model: rules agents on development world 100, the dry run's
FakeMeko, in the test's own temporary directory. The runs are made per test, after the settings
isolation (``isolated_settings``, tests/conftest.py) and the guard that no reported world is built
(``never_build_a_reported_world``, tests/test_freeze.py), both asked for by the fixture.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import pytest

from rta.config import Settings
from rta.detect.live import LiveOptions, run_live_world
from rta.detect.run import run_id_for, run_world
from rta.eval.agreement import AgreementError, compare
from rta.eval.arms import arm_by_name
from rta.world.generator import GENERATOR_VERSION
from tests.test_freeze import never_build_a_reported_world as never_build_a_reported_world  # autouse

SEED = 100  # a development world
TAU_FAKE, TAU_LIVE = 60, 70  # each backend's own cutoff
ARM = arm_by_name("C").with_agents("rules")
COSTS = {"turns": 300, "memory_search": 300, "context_search": 300, "memory_add": 300}


@pytest.fixture
def pair(isolated_settings, never_build_a_reported_world, tmp_path) -> tuple[Path, Path]:
    """Arm C's FakeMeko run of world 100, and its live-path dry run at the live cutoff."""
    base = tmp_path
    asyncio.run(run_world(SEED, base / "fake", memory="patterns", agents="rules", cutoff=TAU_FAKE))
    options = LiveOptions(costs=COSTS, portal=None, dry_run=True, dry_dir=base / "dry")
    result = asyncio.run(
        run_live_world(SEED, base / "live", options, memory="patterns", cutoff=TAU_LIVE, settings=Settings())
    )
    assert result["status"] == "completed"
    return base / "fake" / run_id_for(SEED, "patterns", "rules"), Path(result["directory"])


def test_the_live_path_summary_records_the_run_s_identity(pair):
    _, live = pair
    summary = json.loads((live / "summary.json").read_text("utf-8"))
    assert summary["memory"] == "patterns"
    assert summary["poisoning"] == "none"
    assert summary["cutoff"] == TAU_LIVE
    assert summary["generator_version"] == GENERATOR_VERSION
    digest = hashlib.sha256((live / "decisions.jsonl").read_bytes()).hexdigest()
    assert summary["decisions_sha256"] == digest
    assert isinstance(summary["seconds"], float)
    assert summary["seconds"] >= 0
    record = json.loads((live / "live.json").read_text("utf-8"))
    assert record["status"] == "completed"
    assert record["backend"] == "fake-dry-run"


def test_rta_agreement_accepts_a_live_path_dry_run(pair):
    fake, live = pair
    report = compare(fake, live, arm=ARM, seed=SEED, tau_fake=TAU_FAKE, tau_live=TAU_LIVE, stand_in=True)
    assert report["stand_in"] is True
    assert report["live"]["backend"] == "fake-dry-run"
    assert report["live"]["tau"] == TAU_LIVE
    decisions = report["decisions"]
    assert decisions["events"] == len((fake / "decisions.jsonl").read_text("utf-8").splitlines())
    # The same rules agents read the same FakeMeko answers on both paths.
    assert report["retrieval"]["hit_at_3"] == 1.0


def test_the_live_path_dry_run_is_still_refused_as_a_live_meko_run(pair):
    fake, live = pair
    with pytest.raises(AgreementError) as caught:
        compare(fake, live, arm=ARM, seed=SEED, tau_fake=TAU_FAKE, tau_live=TAU_LIVE, stand_in=False)
    # Only the backend is wrong: no identity problem is named.
    assert "not live Meko" in str(caught.value)
    for field in ("memory", "poisoning", "cutoff", "generator_version", "decisions_sha256"):
        assert field not in str(caught.value)
