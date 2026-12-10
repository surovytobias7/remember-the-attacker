"""Live smoke test of the gateway against Meko. Spends a little quota (one memory add, one memory
search, one context search and one turn per run), so it runs only on request:
``uv run pytest --live -m live``."""

from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path

import pytest

from rta.config import MekoMode, load_settings
from rta.memory import Recall, open_gateway
from tests.conftest import REAL_SETTINGS_ENV

pytestmark = pytest.mark.live


def test_record_against_live_meko_then_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The autouse fixture hides the real settings and ledger; this test needs both, so that the
    # quota it spends is counted where every other gateway run counts it.
    monkeypatch.delenv("RTA_LEDGER_FILE")
    monkeypatch.delenv("RTA_ENV_FILE")
    for name, value in REAL_SETTINGS_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("RTA_MEKO_MODE", "record")
    monkeypatch.setenv("RTA_CASSETTE_DIR", str(tmp_path / "cassettes"))
    settings = load_settings()
    if settings.missing_for_mode():
        pytest.skip(f"live Meko needs {', '.join(settings.missing_for_mode())}")
    marker = uuid.uuid4().hex[:12]
    run_id = f"smoke-{marker}"
    # Semantically unusual, so older look-alike signals in a shared sandbox datapack do not outrank it.
    text = f"Smoke test {marker}: a zebra-striped hardware token paired from an Antarctic research station"

    async def scenario(mode: MekoMode) -> list[object]:
        current = settings.model_copy(update={"meko_mode": mode})
        # Reproduces spikes test_03 and test_04: memory_add stores the text verbatim, and another
        # agent finds it in the shared signals datapack.
        async with open_gateway(current, agent_id="rta-smoke-login", run_id=run_id) as login:
            written = await login.write_signal(run_id, text, {"signal_type": "login"})
            turn = await login.log_turn(f"case {marker}", "flag", seed=run_id)
            assert login.degraded is None, login.degraded
        async with open_gateway(current, agent_id="rta-smoke-device", run_id=run_id) as device:
            behavior = await device.recall_behavior("zebra-striped hardware token Antarctic station", limit=5)
            patterns = await device.recall_pattern_candidates("login from a never-seen device")
            assert device.degraded is None, device.degraded
        return [written, turn, behavior, patterns]

    recorded = asyncio.run(scenario(MekoMode.RECORD))
    written, turn, behavior, _ = recorded
    assert written, "memory_add returned no id"
    assert turn, "conversation_add_message returned no message id"
    assert isinstance(behavior, Recall)
    found = [hit for hit in behavior.hits if hit.id == written]
    assert found, "the device agent did not find the login agent's signal"
    assert found[0].text == text  # stored verbatim
    assert found[0].metadata.get("rta_key") == run_id
    replayed = asyncio.run(scenario(MekoMode.REPLAY))
    assert replayed == recorded
    cassettes = tmp_path / "cassettes" / run_id
    cassette = "".join(path.read_text(encoding="utf-8") for path in cassettes.glob("*.jsonl"))
    key = settings.meko_api_key
    assert key is not None
    assert key.get_secret_value() not in cassette
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", cassette)  # account email scrubbed
