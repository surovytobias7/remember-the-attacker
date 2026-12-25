"""The live run's own code (rta.detect.exchange_live), executed as a live run executes it: live settings, and
each bank's process with connections of its own over HTTP. At the other end stands an MCP server of this test
with FakeMeko in it (tests/local_meko.py). No call leaves the machine, no quota, no model.

The gateway's rate limit is real here, so the test ends at an early event. The whole story over the same
server was run by hand (docs/exchange-record.md, "Before the live run")."""

from __future__ import annotations

import asyncio
import json
import os
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from rta.config import MekoMode, Settings, load_settings
from rta.detect import live, showcase
from rta.detect.exchange_live import LIVE, PARENT, body_of, tale
from rta.detect.live import LiveRunFailed
from rta.detect.showcase import ShowcaseOptions, guarded, rehearse_kind
from rta.freeze import load_record
from tests.local_meko import HOST, KEY, local_meko
from tests.test_live_january import RECORD

UNTIL = "ev-00136"  # one case update of Bank A and two of Bank B
MOVED = ("RTA_MEKO_MCP_URL", "MEKO_API_KEY", "RTA_DATAPACK_SIGNALS", "RTA_DATAPACK_PATTERNS", "RTA_MEKO_MODE",
         "RTA_LEDGER_FILE")  # fmt: skip


@pytest.fixture
def early(monkeypatch) -> Any:
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(showcase.replication, "settle_of", lambda _: (0, 0))  # real time: no wait
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")
    return replace(asyncio.run(tale()), until=UNTIL)


def run(told: Any, tmp_path: Path, monkeypatch: Any) -> dict[str, Any]:
    """As ``rta exchange --memory live`` does it: the settings are in the secrets file and not in the
    environment, and the dry run gives the allocation and its split."""
    monkeypatch.setenv("RTA_LEDGER_FILE", str(tmp_path / "ledger.jsonl"))
    secrets = tmp_path / "secrets.env"
    secrets.write_text("".join(f"{name}={os.environ[name]}\n" for name in MOVED), "utf-8")
    for name in MOVED:
        monkeypatch.delenv(name)
    monkeypatch.setenv("RTA_ENV_FILE", str(secrets))
    settings = load_settings()
    assert settings.meko_mode is MekoMode.LIVE
    assert settings.meko_mcp_url.startswith(f"http://{HOST}:")  # this machine, and nothing else
    assert settings.ledger_file == tmp_path / "ledger.jsonl"
    assert Settings().meko_mode is MekoMode.FAKE  # what a process sees that reads the environment only
    backend = live._Backend(settings, None)
    assert backend.dry_dir is None  # the way of a live run: nothing stands in for the connection
    options = ShowcaseOptions(confirmed=True)

    async def both() -> dict[str, Any]:
        dry = await rehearse_kind(LIVE, lambda one: body_of(told, one), tmp_path / "dry", options, settings)
        body, most = body_of(told, dry), dry["allocation"]
        return await guarded(LIVE, body, tmp_path / "out", backend, most, options, refuse=False)

    return asyncio.run(both())


def test_each_bank_reaches_meko_over_a_connection_of_its_own(early, monkeypatch, tmp_path):
    with local_meko(monkeypatch) as meko:
        record = run(early, tmp_path, monkeypatch)
    assert (record["status"], record["backend"], record["processes"]) == ("completed", "live", 2)
    # Three processes opened sessions, each with the key from its settings; the parent handed no call on.
    assert meko.keys == {f"Bearer {KEY}"}
    assert len(meko.ports) >= 3
    used = {name: {b: n for b, n in row.items() if n} for name, row in record["used_by"].items()}
    assert used["bank-a"] == {"turns": 1, "memory_search": 1, "context_search": 1, "memory_add": 1}
    assert used["bank-b"] == {"turns": 2, "memory_search": 2, "context_search": 2, "memory_add": 2}
    asked = Counter(tool for tool, _ in meko.store.calls)
    assert asked["memory_search"] == 5  # and a probe's of each bank's own datapack
    assert (asked["memory_add"], asked["conversation_add_message"], asked["artifact_put"]) == (3, 3, 3)
    # Meko kept each bank's notes in its own datapack, and gave the last decision back whole.
    kept = {name: len(meko.store.memories.get(pack, ())) for name, pack in record["datapacks"].items()}
    assert kept == {"bank-a": 1, "bank-b": 2, "patterns": 0}
    assert record["read_back"] == {"turn": True, "names_the_signers": True, "case_file": "matches"}
    assert record["degradations"] == []
    assert record["incomplete"] == ["no copy of the withdrawn pattern was planted"]  # that comes later
    # All of them counted in the ledger that the secrets file names.
    lines = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text("utf-8").splitlines()]
    assert {line["run"] for line in lines} == set(record["run_ids"].values())
    for path in tmp_path.rglob("*"):
        if path.is_file() and path.name != "secrets.env":
            assert KEY.encode() not in path.read_bytes()


def test_a_write_whose_answer_is_lost_ends_the_run_and_is_named(early, monkeypatch, tmp_path):
    seen = Counter[str]()

    def lose(tool: str) -> None:
        seen[tool] += 1
        if tool == "memory_add" and seen[tool] == 2:
            raise RuntimeError("the connection is gone")

    with local_meko(monkeypatch, lose), pytest.raises(LiveRunFailed) as failure:
        run(early, tmp_path, monkeypatch)
    (failed,) = failure.value.runs
    said = json.loads((Path(failed["directory"]) / "live.json").read_text("utf-8"))
    assert said["status"] == "failed"
    assert said["reason"].startswith("the detector of bank-a failed: a Meko call failed: ")
    assert said["reason"].endswith(", with a memory write in doubt")
    assert len(said["writes_in_doubt"]) == 1
    assert said["used_by"][PARENT]["memory_add"] == 0
    names = {path.name for path in Path(failed["directory"]).iterdir()}
    assert not any(name.endswith(".decisions.jsonl") for name in names)
    assert "bank-b.decisions.partial.jsonl" in names
