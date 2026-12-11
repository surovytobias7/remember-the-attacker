"""Build a :class:`MemoryGateway` for the configured Meko mode."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import UUID

from rta.config import MekoMode, Settings
from rta.memory.fake import FakeMeko
from rta.memory.gateway import Datapacks, MemoryGateway, WriteIndex
from rta.memory.ledger import QuotaLedger
from rta.memory.throttle import TokenBucket
from rta.memory.transport import Cassette, McpTransport, RecordingTransport, ReplayTransport, Transport

# FakeMeko has no real datapacks; these fixed ids keep its calls valid and its cassettes stable.
FAKE_DATAPACKS = Datapacks(
    signals=UUID("00000000-0000-4000-8000-00000000005a"),
    patterns=UUID("00000000-0000-4000-8000-0000000000fa"),
)
MANIFEST = "manifest.json"
WRITE_INDEX = "meko-writes.jsonl"  # next to the ledger
# One token bucket per API key: Meko's rate limit is per key, so every gateway of a process that
# uses the same key draws from the same bucket.
_THROTTLES: dict[str, TokenBucket] = {}


def shared_throttle(api_key: str) -> TokenBucket:
    return _THROTTLES.setdefault(hashlib.sha256(api_key.encode()).hexdigest(), TokenBucket())


def datapacks_from(settings: Settings) -> Datapacks | None:
    if settings.datapack_signals is None or settings.datapack_patterns is None:
        return None
    return Datapacks(settings.datapack_signals, settings.datapack_patterns)


def open_gateway(
    settings: Settings,
    *,
    agent_id: str,
    run_id: str | None = None,
    fake: FakeMeko | None = None,
) -> MemoryGateway:
    """A gateway for ``settings.meko_mode``.

    - ``fake``: FakeMeko (pass ``fake`` to share one store between agents of a run);
    - ``replay``: answers from ``<cassette dir>/<run>/<agent>.jsonl``, with the datapack ids the
      recording used, so a replay needs neither a key nor the recorder's datapacks;
    - ``record`` and ``live``: Meko over MCP, metered by the quota ledger and throttled per API
      key; ``record`` also writes the cassette and its manifest.

    A recording is never extended: the cassette is created exclusively when the gateway opens,
    and recording a run whose cassette exists, even an empty one, is refused (use a new run
    id). ``record`` and ``live`` both send real writes, so both claim them in the persistent
    write index next to the ledger, shared by every gateway and process: two agents of one run
    never send the same key. A recording keeps each claim's outcome in the cassette, and its
    replay takes them from there instead of from an index.
    """
    mode = settings.meko_mode
    run = run_id or "session"
    folder = settings.cassette_dir / run
    cassette_path = folder / f"{agent_id}.jsonl"
    transport: Transport
    if mode is MekoMode.FAKE:
        return MemoryGateway(fake or FakeMeko(), FAKE_DATAPACKS, agent_id=agent_id, run_id=run_id)
    if mode is MekoMode.REPLAY:
        manifest = folder / MANIFEST
        if not manifest.is_file():
            raise FileNotFoundError(f"no recording for run {run!r} in {settings.cassette_dir}")
        packs = json.loads(manifest.read_text(encoding="utf-8"))
        datapacks = Datapacks(UUID(packs["signals"]), UUID(packs["patterns"]))
        return MemoryGateway(
            ReplayTransport(Cassette(cassette_path)), datapacks, agent_id=agent_id, run_id=run_id
        )

    missing = settings.missing_for_mode()
    if missing:
        raise ValueError(f"Meko mode {mode.value!r} needs: {', '.join(missing)}")
    datapacks = datapacks_from(settings)
    if datapacks is None or settings.meko_api_key is None:  # pragma: no cover - missing_for_mode checks
        raise ValueError(f"Meko mode {mode.value!r} needs both datapacks and an API key")
    key = settings.meko_api_key.get_secret_value()
    transport = McpTransport(settings.meko_mcp_url, key, client_name=agent_id)
    writes = WriteIndex(settings.ledger_file.with_name(WRITE_INDEX))
    ledger = QuotaLedger(settings.ledger_file, run_id=run_id)
    if mode is MekoMode.RECORD:
        # Last, so that a failure above leaves no empty cassette behind to block the run id.
        _create_cassette(cassette_path, run, agent_id)
        _write_manifest(folder / MANIFEST, datapacks)
        transport = RecordingTransport(transport, Cassette(cassette_path))
    return MemoryGateway(
        transport,
        datapacks,
        agent_id=agent_id,
        run_id=run_id,
        ledger=ledger,
        throttle=shared_throttle(key),
        writes=writes,
    )


def _create_cassette(path: Path, run: str, agent_id: str) -> None:
    """Create the cassette now, exclusively, so that two recorders of one agent and run can never
    both number their calls from 0 into one file. The file exists from here on, even before the
    first call, so an empty cassette (left by a recorder that stopped before its first call) is
    refused too: it cannot be told apart from one whose recorder is still running."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.open("x", encoding="utf-8").close()
    except FileExistsError:
        raise FileExistsError(
            f"run {run!r} already has a recording for {agent_id} (an empty one if its recorder "
            "stopped before its first call); use a new run id"
        ) from None


def _write_manifest(path: Path, datapacks: Datapacks) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"signals": str(datapacks.signals), "patterns": str(datapacks.patterns)}
    path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8", newline="\n")
