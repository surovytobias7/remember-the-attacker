"""Build a :class:`MemoryGateway` for the configured Meko mode."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from uuid import UUID

from rta.config import MekoMode, Settings, load
from rta.memory.errors import guarded_io
from rta.memory.fake import FakeMeko
from rta.memory.gateway import Datapacks, MemoryGateway, WriteIndex
from rta.memory.ledger import QuotaLedger
from rta.memory.metering import MeteringSettings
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
    run_caps: Mapping[str, int] | None = None,
    pool: str | None = None,
    metering: MeteringSettings | None = None,
) -> MemoryGateway:
    """A gateway for ``settings.meko_mode``.

    - ``fake``: FakeMeko (pass ``fake`` to share one store between agents of a run);
    - ``replay``: answers from ``<cassette dir>/<run>/<agent>.jsonl``, with the datapack ids the
      recording used, so a replay needs neither a key nor the recorder's datapacks;
    - ``record`` and ``live``: Meko over MCP, metered by the quota ledger and throttled per API
      key; ``record`` also writes the cassette, and publishes the run's manifest once (a later
      recorder of the run with other datapacks is refused).

    A recording is never extended: the cassette is created exclusively when the gateway opens,
    and recording a run whose cassette exists, even an empty one, is refused (use a new run
    id). ``record`` and ``live`` both send real writes, so both claim them in the persistent
    write index next to the ledger, shared by every gateway and process: two agents of one run
    never send the same key. A recording keeps each claim's outcome in the cassette, and its
    replay takes them from there instead of from an index.

    In ``record`` and ``live`` mode the gateway's quota ledger takes ``run_caps`` (the run's
    allocation per bucket, see ``rta.memory.ledger.allocation_for``; they need ``run_id``) and
    ``pool`` (the traffic it meters, which may draw on that pool's reservation, see
    ``QuotaLedger.reserve_pool``), and meters the poll tools as ``metering`` says (default: the
    ``RTA_MEKO_METER_*`` settings, see ``rta.memory.metering``). The other modes spend no quota
    and have no ledger, so they ignore all three.

    Every error has a fixed message. A file system failure (a missing permission, a file where a
    folder belongs) raises :class:`~rta.memory.errors.StorageFailed`, without the original error
    as its cause or context: that one names the path, and with it the run and agent ids.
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
        if not guarded_io(manifest.is_file, "the recording of this run could not be read"):
            # Fixed text: the run id and the path are the caller's and may hold anything.
            raise FileNotFoundError("no recording of this run in the cassette directory")
        recorded = _read_manifest(manifest)
        if recorded is None:
            raise ValueError("the manifest of this recording is unreadable")
        return MemoryGateway(
            ReplayTransport(Cassette(cassette_path)), recorded, agent_id=agent_id, run_id=run_id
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
    unmetered = (metering if metering is not None else load(MeteringSettings)).unmetered()
    ledger = QuotaLedger(
        settings.ledger_file, run_caps=dict(run_caps or {}), run_id=run_id, pool=pool, unmetered=unmetered
    )
    if mode is MekoMode.RECORD:
        # The cassette last, so that a failure above (another recording's datapacks, say) leaves
        # no empty cassette behind to block the run id.
        _publish_manifest(folder / MANIFEST, datapacks)
        _create_cassette(cassette_path)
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


_SETUP_FAILED = "the recording could not be set up in the cassette directory"


def _create_cassette(path: Path) -> None:
    """Create the cassette now, exclusively, so that two recorders of one agent and run can never
    both number their calls from 0 into one file. The file exists from here on, even before the
    first call, so an empty cassette (left by a recorder that stopped before its first call) is
    refused too: it cannot be told apart from one whose recorder is still running."""
    if not guarded_io(lambda: _create_exclusively(path), _SETUP_FAILED):
        # Raised outside any except block, so the original error (which names the path, and
        # with it the caller's run and agent ids) is neither this one's cause nor its context;
        # the message is fixed for the same reason.
        raise FileExistsError(
            "this run already has a recording for this agent (an empty one if its recorder "
            "stopped before its first call); use a new run id"
        )


def _create_exclusively(path: Path) -> bool:
    """Create ``path``, or return False if it exists."""
    try:
        path.open("x", encoding="utf-8").close()
    except FileExistsError:
        return False
    return True


def _publish_manifest(path: Path, datapacks: Datapacks) -> None:
    """Publish the run's manifest once, whole, or check the one already published.

    Every recorder of a run shares the manifest, and a replay of any of their cassettes needs
    it, so it is never written in place: it is written to a temporary file and moved into place
    in one step that fails if a manifest exists, so a crash leaves either no manifest or a whole
    one, and two recorders starting together cannot both publish theirs. A later recorder of the
    run (and the loser of such a race) only checks the published one and is refused if it names
    other datapacks, because the first recording could no longer be replayed. Error messages are
    fixed: the run id, the path and the ids are not repeated."""
    published = guarded_io(lambda: _publish(path, datapacks), _SETUP_FAILED)
    if published is None:
        raise ValueError("the manifest of this run is unreadable; use a new run id")
    if published != datapacks:
        raise ValueError("this run was recorded with other datapacks; use a new run id")


def _publish(path: Path, datapacks: Datapacks) -> Datapacks | None:
    """The datapacks of the run's manifest: ``datapacks`` if this call published it, else the
    published one's (None if it cannot be read)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        body = {"signals": str(datapacks.signals), "patterns": str(datapacks.patterns)}
        handle, name = tempfile.mkstemp(prefix=".manifest-", suffix=".tmp", dir=path.parent)
        temp = Path(name)
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(body, indent=2) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            if _move_unless_exists(temp, path):
                return datapacks
        finally:
            with contextlib.suppress(OSError):  # a leftover temporary file is harmless
                temp.unlink(missing_ok=True)
    return _read_manifest(path)


def _move_unless_exists(source: Path, target: Path) -> bool:
    """Move ``source`` to ``target`` in one step, unless ``target`` exists (then False)."""
    try:
        if os.name == "nt":
            os.rename(source, target)  # refuses an existing target on Windows
        else:
            os.link(source, target)  # refuses an existing target; ``source`` is removed after
    except FileExistsError:
        return False
    return True


def _read_manifest(path: Path) -> Datapacks | None:
    """The datapacks a manifest names, or None if it cannot be read."""
    try:
        packs = json.loads(path.read_text(encoding="utf-8"))
        return Datapacks(UUID(packs["signals"]), UUID(packs["patterns"]))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
