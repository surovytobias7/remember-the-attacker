"""The live run's own code (rta.detect.exchange_live), executed as a live run executes it: live settings, and
each bank's process with connections of its own over HTTP. At the other end stands an MCP server of this test
with FakeMeko in it (tests/local_meko.py). No call leaves the machine, no quota, no model.

The gateway's rate limit is real here, so the test ends at an early event. The whole story over the same
server was run by hand (docs/exchange.md, "The live run")."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from rta.config import MekoMode, Settings
from rta.detect import live, showcase
from rta.detect.exchange_live import LIVE, PARENT, body_of, tale
from rta.detect.live import LiveRunFailed
from rta.detect.showcase import ShowcaseOptions, guarded
from rta.freeze import load_record
from tests.local_meko import HOST, KEY, local_meko
from tests.test_live_january import RECORD

UNTIL = "ev-00136"  # one case update of Bank A and two of Bank B
ALLOWED = {**dict.fromkeys(("turns", "memory_search", "context_search", "memory_add"), 9), "kb_search": 0,
           "kb_upload": 0}  # fmt: skip


@pytest.fixture
def early(monkeypatch) -> Any:
    record = load_record(RECORD)
    monkeypatch.setattr(showcase, "load_record", lambda: record)
    monkeypatch.setattr(showcase.replication, "settle_of", lambda _: (0, 0))  # real time: no wait
    monkeypatch.setenv("RTA_MEKO_METER_DATAPACK_DESCRIBE", "false")
    monkeypatch.setenv("RTA_MEKO_METER_MEMORY_GET_ALL", "false")
    return replace(asyncio.run(tale()), until=UNTIL)


def run(told: Any, tmp_path: Path) -> dict[str, Any]:
    settings = Settings()
    assert settings.meko_mode is MekoMode.LIVE
    assert settings.meko_mcp_url.startswith(f"http://{HOST}:")  # this machine, and nothing else
    backend = live._Backend(settings, None)
    assert backend.dry_dir is None  # the way of a live run: nothing stands in for the connection
    options = ShowcaseOptions(confirmed=True)
    return asyncio.run(
        guarded(LIVE, body_of(told, None), tmp_path / "out", backend, ALLOWED, options, refuse=False)
    )


def test_each_bank_reaches_meko_over_a_connection_of_its_own(early, monkeypatch, tmp_path):
    with local_meko(monkeypatch) as meko:
        record = run(early, tmp_path)
    assert (record["status"], record["backend"], record["processes"]) == ("completed", "live", 2)
    # Three processes opened sessions, each with the key from its settings; the parent handed no call on.
    assert meko.keys == {f"Bearer {KEY}"}
    assert len(meko.ports) >= 3
    used = {name: {b: n for b, n in row.items() if n} for name, row in record["used_by"].items()}
    assert used["bank-a"] == {"turns": 1, "memory_search": 1, "context_search": 1, "memory_add": 1}
    assert used["bank-b"] == {"turns": 2, "memory_search": 2, "context_search": 2, "memory_add": 2}
    asked = Counter(tool for tool, _ in meko.store.calls)
    assert asked["memory_search"] == 4  # and the probe's
    assert (asked["memory_add"], asked["conversation_add_message"], asked["artifact_put"]) == (3, 3, 3)
    # Meko kept both banks' notes in one datapack, and gave the last decision back whole.
    assert len(meko.store.memories[record["datapacks"]["signals"]]) == 3
    assert record["read_back"] == {"turn": True, "names_the_signers": True, "case_file": "matches"}
    assert record["degradations"] == []
    assert record["incomplete"] == ["no copy of the withdrawn pattern was planted"]  # that comes later
    for path in tmp_path.rglob("*"):
        assert not path.is_file() or KEY.encode() not in path.read_bytes()


def test_a_write_whose_answer_is_lost_ends_the_run_and_is_named(early, monkeypatch, tmp_path):
    seen = Counter[str]()

    def lose(tool: str) -> None:
        seen[tool] += 1
        if tool == "memory_add" and seen[tool] == 2:
            raise RuntimeError("the connection is gone")

    with local_meko(monkeypatch, lose), pytest.raises(LiveRunFailed) as failure:
        run(early, tmp_path)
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
