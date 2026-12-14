"""MemoryGateway: the only way the project talks to Meko.

Promoted from the research spike's ``meko_client.py``. The rules it enforces come from the hands-on
tests (research report, "Meko gateway"):

1. every result is unwrapped and in-band errors are raised (the transports do this);
2. a conversation exists before anything else, one per datapack, reconnected after a restart;
3. calls without a valid ``datapack_id`` are refused, because Meko would silently use the
   account's default datapack;
4. ``free_tier_limit_reached`` is never retried; ``PAT_RATE_LIMITED`` is retried once after 60 s;
5. account identifiers are scrubbed from everything returned.

On top of that it meters every live call in the quota ledger before sending it, keeps live calls
under the rate limit, and makes signal and pattern writes idempotent by the caller's key (Meko's
``memory_add`` is not). When a quota runs out, from Meko or from the ledger, the gateway switches
to **degraded mode**: searches return empty results marked ``degraded`` and writes are skipped,
so an arm keeps running without memory instead of failing mid-run (a model-mode arm keeps calling
the model; nothing switches to rules-only). Persistence is decided by code, not by a model
("persistence is control flow, not reasoning").
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Literal, NoReturn
from uuid import UUID

from rta.memory.errors import (
    BudgetExceeded,
    ConnectFailed,
    MekoError,
    QuotaExhausted,
    RateLimited,
    StorageFailed,
    TransportFailed,
    rejected,
)
from rta.memory.ledger import QuotaLedger, Reservation, file_lock, heal_torn_tail
from rta.memory.scrub import scrub
from rta.memory.throttle import TokenBucket
from rta.memory.transport import (
    WRITE_CLAIM,
    Cassette,
    Transport,
    check_reply,
    rebuild,
    require_datapack,
    send,
)

Pack = Literal["signals", "patterns"]
RETRY_AFTER_SECONDS = 60.0
# How much of a knowledge-base file goes into its upload request (as the research spike sent it).
HEAD_BYTES = 3072
UPLOAD_TIMEOUT_SECONDS = 60.0


@dataclass(frozen=True)
class Datapacks:
    """The two datapacks: raw channel signals and confirmed patterns, kept apart as the challenge
    asks."""

    signals: UUID
    patterns: UUID

    def __post_init__(self) -> None:
        if self.signals == self.patterns:
            raise ValueError("signals and patterns must be different datapacks")

    def id(self, pack: Pack) -> str:
        return str(self.signals if pack == "signals" else self.patterns)


@dataclass(frozen=True)
class MemoryHit:
    id: str
    text: str
    score: float | None
    metadata: Mapping[str, Any]
    source: str  # "memory", "knowledge_base" or "conversation"


@dataclass(frozen=True)
class Recall:
    hits: tuple[MemoryHit, ...] = ()
    degraded: bool = False


@dataclass(frozen=True)
class CaseFile:
    sha256: str
    artifact_id: str | None


@dataclass(frozen=True)
class KnowledgeDocument:
    key: str  # what knowledgebase_document_status takes
    already_uploaded: bool  # Meko had these bytes already, so nothing was sent to its storage


# Sends a file to the presigned upload form Meko answered: (url, fields, filename, data,
# content type). Raises on failure; the error must not hold the url or the fields.
Uploader = Callable[[str, Mapping[str, str], str, bytes, str], Awaitable[None]]


Claim = Literal["claimed", "done", "pending"]


@dataclass
class WriteIndex:
    """Keys already written, per datapack, so a rerun or a repeated call never writes twice.

    A key is claimed (marked *pending*) before its write is sent and marked *done* (with the
    memory id) when the answer arrives. A write whose outcome is unknown stays pending: Meko may
    have stored it, so it is never sent again until someone checks (see :meth:`unresolved`).

    With a ``path`` the index survives restarts (one JSONL line per change) and can be shared by
    any number of gateways, in one process or many: every claim, completion and :meth:`forget`
    takes an exclusive lock on ``<file>.lock``, rereads the file and only then decides, so two
    gateways can never both claim one key. The lock is the ledger's (also held by the OS).

    A file that cannot be read or written, or holds a line it cannot read, raises
    :class:`StorageFailed` with a fixed message, neither caused by nor in the context of the
    original error: that one names the path or quotes the line, and with them run ids and keys,
    which may hold anything."""

    path: Path | None = None
    _ids: dict[tuple[str, str], str] = field(default_factory=dict, init=False)
    _pending: set[tuple[str, str]] = field(default_factory=set, init=False)
    # Where this index wrote the pending line of each key it claimed and has not resolved yet.
    _claims: dict[tuple[str, str], _Line] = field(default_factory=dict, init=False, repr=False)
    _guard: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    def __post_init__(self) -> None:
        self._locked(lambda: None)

    @property
    def lock_path(self) -> Path | None:
        return None if self.path is None else self.path.with_name(self.path.name + ".lock")

    def get(self, datapack_id: str, key: str) -> str | None:
        return self._locked(lambda: self._ids.get((datapack_id, key)))

    def is_pending(self, datapack_id: str, key: str) -> bool:
        return self._locked(lambda: (datapack_id, key) in self._pending)

    def unresolved(self) -> list[tuple[str, str]]:
        """Writes whose outcome is unknown: check Meko for their ``rta_key`` before resolving."""
        return self._locked(lambda: sorted(self._pending))

    def claim(
        self,
        datapack_id: str,
        key: str,
        record: Callable[[Claim, str | None], None] | None = None,
    ) -> tuple[Claim, str | None]:
        """Atomically: ``("done", memory id)`` if the key was written, ``("pending", None)`` if a
        write of it is in flight or unresolved, else mark it pending and return ``("claimed",
        None)``: the caller then owns the write.

        ``record``, if given, is called with the outcome while the index is locked, after the key
        is marked pending (a recording keeps the outcome in its cassette). So a claim the index
        could not mark (:class:`StorageFailed`) is never recorded: a replay cannot mistake it for
        one that went on to send. If ``record`` raises (a cassette on a full disk), the key is
        released again (see :meth:`abandon`) and its error is raised as it is: a claim that
        could not be recorded never leaves a key pending that nobody sends."""

        def claim() -> tuple[Claim, str | None]:
            outcome: tuple[Claim, str | None]
            if (datapack_id, key) in self._ids:
                outcome = ("done", self._ids[(datapack_id, key)])
            elif (datapack_id, key) in self._pending:
                outcome = ("pending", None)
            else:
                outcome = ("claimed", None)
            line: _Line | None = None
            if outcome[0] == "claimed":
                line = self._record({"datapack_id": datapack_id, "key": key, "state": "pending"})
            if record is not None:
                try:
                    record(*outcome)
                except Exception as error:
                    if outcome[0] == "claimed":
                        # Left pending only if neither releasing line can be written (see abandon).
                        with contextlib.suppress(OSError):
                            self._release(datapack_id, key, line)
                    raise _Passed(error) from None
            if line is not None:
                self._claims[(datapack_id, key)] = line
            return outcome

        return self._locked(claim)

    def add(self, datapack_id: str, key: str, memory_id: str) -> None:
        entry = {"datapack_id": datapack_id, "key": key, "state": "done", "memory_id": memory_id}

        def add() -> None:
            self._record(entry)
            self._claims.pop((datapack_id, key), None)

        self._locked(add)

    def abandon(self, datapack_id: str, key: str) -> None:
        """The write was not sent, or Meko refused it before acting: it may be sent again later.

        If this index wrote the key's pending line and the file still holds it, the line is
        rewritten in place as ``dropped`` (the same length), which needs no free space: the
        write may never have left because the disk is full (its ledger record or cassette entry
        could not be written), and a new line could then not be added. That holds wherever the
        line is, also when other claims were appended after it. Otherwise (the file was
        rewritten by :meth:`forget` since) an ``abandoned`` line is appended."""

        def abandon() -> None:
            self._release(datapack_id, key, self._claims.get((datapack_id, key)))

        self._locked(abandon)

    def forget(self, datapack_id: str) -> None:
        """Drop a datapack's keys, after its memories were cleared between seeds."""

        def forget() -> None:
            self._ids = {k: v for k, v in self._ids.items() if k[0] != datapack_id}
            self._pending = {k for k in self._pending if k[0] != datapack_id}
            self._claims = {k: v for k, v in self._claims.items() if k[0] != datapack_id}
            if self.path is not None and self.path.exists():
                kept = [line for line in _lines(self.path) if _entry(line)["datapack_id"] != datapack_id]
                fresh = self.path.with_name(self.path.name + ".new")
                fresh.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8", newline="\n")
                os.replace(fresh, self.path)

        self._locked(forget)

    def _locked[T](self, action: Callable[[], T]) -> T:
        """``action`` under the locks, once the file is reread. Failures to read or write it are
        raised after the except block (see the class); an error ``action`` passes on
        (:class:`_Passed`) is raised as it is, also after the except block."""
        error: BaseException
        with self._guard:
            if self.path is None or self.lock_path is None:
                try:
                    return action()
                except _Passed as passed:
                    error = passed.error
            else:
                path, lock_path = self.path, self.lock_path
                try:
                    with file_lock(lock_path):
                        heal_torn_tail(path)
                        self._reload()
                        return action()
                except _Passed as passed:
                    error = passed.error
                except (OSError, _UnreadableIndex):
                    error = StorageFailed("the write index cannot be read or written")
        raise error

    def _reload(self) -> None:
        # The whole file each time: it is small (one line per write), and forget() rewrites it.
        ids: dict[tuple[str, str], str] = {}
        pending: set[tuple[str, str]] = set()
        if self.path is not None and self.path.exists():
            for line in _lines(self.path):
                entry = _entry(line)
                try:
                    _apply(entry, ids, pending)
                except (LookupError, TypeError, AttributeError):
                    raise _UnreadableIndex from None
        self._ids, self._pending = ids, pending

    def _record(self, entry: dict[str, str]) -> _Line | None:
        """Append ``entry`` (synced to disk) and apply it; where its line was written, if there
        is a file."""
        written: _Line | None = None
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = (json.dumps(entry) + "\n").encode("ascii")  # ASCII: json.dumps escapes the rest
            with self.path.open("ab", buffering=0) as handle:
                # Under the lock nobody else writes, so the line starts where the file ends.
                found = os.fstat(handle.fileno())
                if not _append_synced(handle, data, found.st_size):
                    raise OSError("the write index could not be written")  # see _locked
            written = _Line((found.st_dev, found.st_ino), found.st_size, data)
        _apply(entry, self._ids, self._pending)
        return written

    def _release(self, datapack_id: str, key: str, line: _Line | None) -> None:
        """Release a key this index claimed (see :meth:`abandon`); ``line`` is its pending line."""
        if line is not None and self._drop(line):
            self._pending.discard((datapack_id, key))
        else:
            self._record({"datapack_id": datapack_id, "key": key, "state": "abandoned"})
        self._claims.pop((datapack_id, key), None)

    def _drop(self, line: _Line) -> bool:
        """Rewrite the pending line ``line`` in place as ``dropped``, if the file still holds it:
        the same file (``forget`` replaces it) with the line's bytes where it was written. The
        new line has the same length, so overwriting it needs no free space. Whether it was."""
        if self.path is None or not line.data.endswith(_PENDING_TAIL) or not self.path.exists():
            return False
        dropped = line.data[: -len(_PENDING_TAIL)] + _DROPPED_TAIL
        with self.path.open("r+b") as handle:
            found = os.fstat(handle.fileno())
            if (found.st_dev, found.st_ino) != line.file or found.st_size < line.start + len(line.data):
                return False
            handle.seek(line.start)
            if handle.read(len(line.data)) != line.data:
                return False
            handle.seek(line.start)
            handle.write(dropped)
            handle.flush()
            os.fsync(handle.fileno())
        return True


def _append_synced(handle: BinaryIO, data: bytes, start: int) -> bool:
    """Write ``data`` to ``handle`` (opened unbuffered, for appending, at size ``start``) and
    sync it. If either fails, cut off whatever part of it reached the file (a truncation needs
    no free space), so that a line that failed has no effect: a key whose claim failed is not
    left pending, and none is left that the next line would be glued to. Whether it was
    written."""
    try:
        rest = memoryview(data)
        while rest:
            count = handle.write(rest)
            if not count:
                raise OSError("nothing was written")
            rest = rest[count:]
        os.fsync(handle.fileno())
    except OSError:
        with contextlib.suppress(OSError):
            os.ftruncate(handle.fileno(), start)
        return False
    return True


# How a pending line ends (``json.dumps`` writes ``state`` last), and the same-length end that
# releases it in place (see WriteIndex._drop).
_PENDING_TAIL = b'"state": "pending"}\n'
_DROPPED_TAIL = b'"state": "dropped"}\n'


@dataclass(frozen=True)
class _Line:
    """A line the write index wrote: its file (device and inode), where it starts and its bytes."""

    file: tuple[int, int]
    start: int
    data: bytes


class _UnreadableIndex(Exception):
    pass


class _Passed(Exception):
    """Carries an error that :meth:`WriteIndex._locked` raises as it is."""

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error


def _lines(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # not an OSError; it holds the bytes it could not decode
        raise _UnreadableIndex from None
    return [line for line in text.splitlines() if line.strip()]


def _entry(line: str) -> dict[str, Any]:
    try:
        entry = json.loads(line)
    except ValueError:  # it quotes the line, keys and all
        raise _UnreadableIndex from None
    if not isinstance(entry, dict):
        raise _UnreadableIndex
    return entry


def _apply(entry: Mapping[str, str], ids: dict[tuple[str, str], str], pending: set[tuple[str, str]]) -> None:
    key = (entry["datapack_id"], entry["key"])
    state = entry.get("state", "done")
    if state == "pending":
        pending.add(key)
    elif state == "done":
        pending.discard(key)
        ids[key] = entry["memory_id"]
    else:
        pending.discard(key)


class _Degraded(Exception):
    pass


@dataclass
class _Attempt:
    """Whether the current attempt of a call left the gateway with its outcome still unknown: set
    when it is sent, cleared when Meko refuses it and the gateway waits to retry, or when the
    session could not be opened or closed before the call was sent, or its reservation expired
    first (:class:`ConnectFailed`: nothing was sent)."""

    in_doubt: bool = False


class MemoryGateway:
    def __init__(
        self,
        transport: Transport,
        datapacks: Datapacks,
        *,
        agent_id: str,
        run_id: str | None = None,
        ledger: QuotaLedger | None = None,
        throttle: TokenBucket | None = None,
        writes: WriteIndex | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        retry_after: float = RETRY_AFTER_SECONDS,
    ) -> None:
        if transport.spends_quota and ledger is None:
            raise ValueError("a transport that spends Meko quota needs a quota ledger")
        self.transport = transport
        self.datapacks = datapacks
        self.agent_id = agent_id
        self.run_id = run_id
        self.ledger = ledger
        self.throttle = (
            throttle if throttle is not None else (TokenBucket() if transport.spends_quota else None)
        )
        self.writes = writes if writes is not None else WriteIndex()
        self.degraded: str | None = None  # why the gateway stopped calling Meko, if it did
        self._sleep = sleep
        self._retry_after = retry_after
        self._conversations: dict[Pack, str] = {}
        self._conversation_locks: dict[Pack, asyncio.Lock] = {}
        self._write_locks: dict[tuple[str, str], asyncio.Lock] = {}

    # ----- public API ----------------------------------------------------------------------------

    async def write_signal(
        self, key: str, text: str, metadata: Mapping[str, Any] | None = None
    ) -> str | None:
        """Store one channel signal in the signals datapack. Returns the memory id, or ``None`` in
        degraded mode. A key this run wrote before is not written again."""
        return await self._write("signals", key, text, metadata)

    async def write_pattern(
        self, key: str, text: str, metadata: Mapping[str, Any] | None = None
    ) -> str | None:
        """Store one confirmed pattern in the patterns datapack (idempotent by key)."""
        return await self._write("patterns", key, text, metadata)

    async def recall_behavior(self, query: str, limit: int = 5) -> Recall:
        """Similar past signals (``memory_search`` in the signals datapack). Optional per case."""
        try:
            data = await self._call(
                "memory_search", "signals", {"query": query, "limit": limit}, with_conversation=True
            )
        except _Degraded:
            return Recall(degraded=True)
        return Recall(tuple(_hit(row, "memory") for row in data["results"]))

    async def recall_pattern_candidates(self, query: str, limit: int = 5) -> Recall:
        """Candidate confirmed patterns and playbook passages (``context_search`` in the patterns
        datapack). Candidates only: a verification step accepts or rejects them, because scores
        did not separate matches from non-matches (research phase 2)."""
        try:
            data = await self._call(
                "context_search", "patterns", {"query": query, "limit": limit}, with_conversation=True
            )
        except _Degraded:
            return Recall(degraded=True)
        buckets = data["results"]  # a bucket Meko did not search is None
        hits = [_hit(row, source) for source in ("memory", "knowledge_base") for row in buckets[source] or []]
        return Recall(tuple(hits))

    async def log_turn(
        self,
        input: str,
        output: str,
        *,
        seed: str,
        reasoning: str | None = None,
        plan: Sequence[str] | None = None,
        metadata: Mapping[str, Any] | None = None,
        pack: Pack = "signals",
    ) -> str | None:
        """Append one decision turn to the run's conversation. ``seed`` makes the message id
        deterministic, so a repeated turn is not stored twice. Pass ids and structured facts, not
        raw transcripts: Meko extracts durable memories from a turn's text (poisoning risk)."""
        args: dict[str, Any] = {"input": input, "output": output, "seed": seed}
        if reasoning:
            args["reasoning"] = reasoning
        if plan:
            args["plan"] = list(plan)
        if metadata:
            args["metadata"] = _json(metadata)
        try:
            data = await self._call("conversation_add_message", pack, args, with_conversation=True)
        except _Degraded:
            return None
        message_id: str = data["message_id"]
        return message_id

    async def put_case_file(self, filename: str, case: Mapping[str, Any]) -> CaseFile | None:
        """Store a case as canonical JSON. The sha256 identifies it and can go into a decision
        turn's metadata; storing the same case again returns the same artifact."""
        content = (
            json.dumps(case, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
        ).encode()
        digest = hashlib.sha256(content).hexdigest()
        args = {
            "filename": filename,
            "content_base64": base64.b64encode(content).decode(),
            "content_type": "application/json",
        }
        try:
            data = await self._call("artifact_put", "signals", args, with_conversation=True)
        except _Degraded:
            return None
        return CaseFile(digest, data["artifact_id"])

    async def track_tokens(
        self,
        name: str,
        input_tokens: int,
        output_tokens: int,
        *,
        model: str | None = None,
        message_id: str | None = None,
    ) -> None:
        """Attribute LLM token spend to the run's conversation."""
        args: dict[str, Any] = {"name": name, "input_tokens": input_tokens, "output_tokens": output_tokens}
        if model:
            args["model"] = model
        if message_id:
            args["message_id"] = message_id
        try:
            await self._call("track_token_usage", "signals", args, with_conversation=True)
        except _Degraded:
            return

    async def upload_document(
        self, filename: str, data: bytes, *, content_type: str = "text/markdown"
    ) -> KnowledgeDocument | None:
        """Upload one file to the knowledge base of the patterns datapack, where
        ``context_search`` finds its passages next to the confirmed patterns
        (``knowledgebase_upload_document``, then the file to the presigned form it answers, as the
        research spike did). Meko indexes it afterwards: poll :meth:`document_status`. ``None``
        in degraded mode.

        Never through a transport that records or replays: the presigned form is a short-lived
        credential that no cassette may hold, and an upload cannot be replayed. A transport with
        ``upload_file`` (FakeMeko) takes the file itself; any other gets an HTTPS POST."""
        if getattr(self.transport, "cassette", None) is not None:
            raise ValueError("a knowledge-base upload is never recorded or replayed; use live mode")
        args = {
            "filename": filename,
            "size": len(data),
            "content_hash": hashlib.sha256(data).hexdigest(),
            "content_head_base64": base64.b64encode(data[:HEAD_BYTES]).decode(),
        }
        try:
            reply = await self._call(
                "knowledgebase_upload_document", "patterns", args, with_conversation=True
            )
        except _Degraded:
            return None
        already = bool(reply.get("already_uploaded"))
        if "url" in reply and not already:
            upload: Uploader = getattr(self.transport, "upload_file", None) or post_form
            await upload(reply["url"], reply["fields"], filename, data, content_type)
        return KnowledgeDocument(reply["key"], already)

    async def document_status(self, key: str) -> str | None:
        """The indexing state of an uploaded document, in lower case (``completed`` once it is
        searchable; Meko also answers ``failed``, ``abandoned`` and ``oversized``). ``None`` in
        degraded mode. Metered as a knowledge-base search, to be safe."""
        try:
            reply = await self._call(
                "knowledgebase_document_status", "patterns", {"document_key": key}, with_conversation=True
            )
        except _Degraded:
            return None
        state: str = reply["state"]
        return state

    async def search_knowledge(self, query: str, limit: int = 5) -> Recall:
        """Knowledge-base passages of the patterns datapack (``knowledgebase_search``), best
        first. Each hit's text starts with Meko's breadcrumb, ``Section: <title> > <heading>``."""
        try:
            data = await self._call(
                "knowledgebase_search", "patterns", {"query": query, "limit": limit}, with_conversation=True
            )
        except _Degraded:
            return Recall(degraded=True)
        return Recall(tuple(_hit(row, "knowledge_base") for row in data["results"]))

    async def aclose(self) -> None:
        await self.transport.aclose()

    async def __aenter__(self) -> MemoryGateway:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # ----- internals -----------------------------------------------------------------------------

    async def _write(self, pack: Pack, key: str, text: str, metadata: Mapping[str, Any] | None) -> str | None:
        datapack_id = self.datapacks.id(pack)
        # Scoped by run: a restarted run skips its own writes, another run with the same keys does not.
        scoped = f"{self.run_id or 'session'}/{key}"
        tape: Cassette | None = getattr(self.transport, "cassette", None)
        claim = {"datapack_id": datapack_id, "key": scoped}
        # Numbered before anything can suspend, like every call (see _call).
        slot = tape.claim(WRITE_CLAIM, claim) if tape is not None else 0
        # The lock lets concurrent callers of this gateway wait for the id; the claim in the shared
        # index keeps every other gateway (and process) from sending the same key.
        async with self._write_locks.setdefault((datapack_id, scoped), asyncio.Lock()):
            if tape is not None and self._replays:
                # The claim's outcome as recorded: it depended on other gateways sharing the index.
                state, existing = tape.take(WRITE_CLAIM, claim, slot)["response"]
                if state == "claimed":
                    self.writes.claim(datapack_id, scoped)  # so this index ends as the recording's did
            else:
                # A recording keeps the claim's outcome in its cassette, written while the index
                # is locked and after the key is marked pending: a claim the cassette cannot take
                # (a full disk) raises here, and the index tries to release the key, as nothing
                # was sent (if the release cannot be written either, it stays pending: rule 4).
                state, existing = self.writes.claim(datapack_id, scoped, _claim_recorder(tape, claim, slot))
            attempt = _Attempt()
            try:
                if state == "done":
                    return existing or None
                if state == "pending":
                    return None  # in flight elsewhere, or an earlier attempt may have been stored
                payload = {"text": text, "metadata": _json({**(metadata or {}), "rta_key": key})}
                data = await self._call("memory_add", pack, payload, with_conversation=True, attempt=attempt)
            except _Degraded:
                self.writes.abandon(datapack_id, scoped)  # refused before sending, or Meko's quota
                return None
            except BaseException as exc:
                # Only a key this call claimed is released, and only when no attempt is in doubt
                # (none was sent, as when a recording could not record the conversation or the
                # ledger could not record the attempt, or Meko refused the last one and the retry
                # never left, as when cancelled while waiting for it) or the error says Meko
                # never got it (the session could not be opened) or refused it. Otherwise (lost
                # connection, an unknown error or an answer in an unexpected form, a cancellation
                # in flight) it may be stored: it stays pending.
                if state == "claimed" and (not attempt.in_doubt or rejected(exc)):
                    self.writes.abandon(datapack_id, scoped)
                raise
            # The answer was checked before anything recorded it: it names the new memory.
            memory_id: str = data["results"][0]["id"]
            self.writes.add(datapack_id, scoped, memory_id)
            return memory_id

    def unresolved_writes(self) -> list[tuple[str, str]]:
        """Writes that failed in transit and are not sent again until checked."""
        return self.writes.unresolved()

    async def _conversation(self, pack: Pack) -> str:
        async with self._conversation_locks.setdefault(pack, asyncio.Lock()):
            if pack not in self._conversations:
                args: dict[str, Any] = {
                    "agent_id": self.agent_id,
                    "title": f"{self.agent_id} {self.run_id or 'session'}",
                    # Stable, so a restarted run reconnects to its conversation instead of a new one.
                    "session_id": f"rta:{self.agent_id}:{self.run_id or 'session'}:{pack}",
                }
                if self.run_id:
                    args["run_id"] = self.run_id
                data = await self._call("conversation_create", pack, args, with_conversation=False)
                self._conversations[pack] = data["id"]  # checked: a non-empty string
            return self._conversations[pack]

    @property
    def _replays(self) -> bool:
        return bool(getattr(self.transport, "replays", False))

    async def _call(
        self,
        tool: str,
        pack: Pack,
        args: Mapping[str, Any],
        *,
        with_conversation: bool,
        attempt: _Attempt | None = None,
    ) -> Any:
        """One logical invocation of ``tool``: its outcome is Meko's answer, a Meko error, or
        ``_Degraded`` when it was not sent (or Meko's quota refused it).

        A recording numbers the invocation before anything can suspend and records exactly one
        outcome for it; a replay returns that outcome without suspending. So overlapping calls
        replay as they ran, including one that was still in flight when another degraded the
        gateway, and one skipped because the gateway already was."""
        attempt = attempt if attempt is not None else _Attempt()
        # The conversation is not part of the key: a replay never creates one.
        key_args = {**args, "datapack_id": self.datapacks.id(pack), "agent_id": self.agent_id}
        require_datapack(tool, key_args)
        tape: Cassette | None = getattr(self.transport, "cassette", None)
        if tape is None:
            return await self._live(tool, pack, key_args, with_conversation, attempt)
        slot = tape.claim(tool, key_args)
        if self._replays:
            return self._replayed(tool, tape.take(tool, key_args, slot), attempt)
        try:
            response = await self._live(tool, pack, key_args, with_conversation, attempt)
        except _Degraded:
            tape.append(tool, key_args, slot, skipped=self.degraded or "degraded")
            raise
        except MekoError as error:
            tape.append(tool, key_args, slot, error=error, sent=attempt.in_doubt)
            raise
        # Anything else (a cancellation, a bug) is not recorded: a replay cannot reproduce it.
        tape.append(tool, key_args, slot, response=response)
        return response

    def _replayed(self, tool: str, entry: Mapping[str, Any], attempt: _Attempt) -> Any:
        if "skipped" in entry:
            if self.degraded is None:
                self.degraded = str(entry["skipped"])
            raise _Degraded
        attempt.in_doubt = bool(entry.get("sent", True))
        if "error" in entry:
            raise rebuild(tool, entry["error"])
        # Checked as a live answer is: a recording made before answers were checked this way may
        # hold one the gateway cannot read, or more fields than it reads.
        return scrub(check_reply(tool, entry["response"]))

    async def _live(
        self, tool: str, pack: Pack, key_args: Mapping[str, Any], with_conversation: bool, attempt: _Attempt
    ) -> Any:
        self._check_degraded()
        full = dict(key_args)
        if with_conversation:
            self._check_budget(tool)  # no conversation is opened for a call the ledger refuses
            full["conversation_id"] = await self._conversation(pack)
        connect = getattr(self.transport, "connect", None)
        for retry in (False, True):
            try:
                # A ledger that refuses the call already (a cap reached, Meko's quota error, an
                # unreadable file) degrades the gateway before a session is opened, so a session
                # that cannot be opened does not hide it.
                self._check_budget(tool)
                # Opened before the call is throttled and metered: a session that cannot be
                # opened costs no quota and leaves nothing in doubt.
                connection = self.transport if connect is None else await connect()
                reservation: Reservation | None = None
                if self.transport.spends_quota:
                    if self.throttle is not None:
                        await self.throttle.acquire()
                    # Another call may have hit the quota while this one waited.
                    self._check_degraded()
                    assert self.ledger is not None  # noqa: S101 - checked in __init__
                    # Checks the caps again and records, in one step.
                    reservation = self.ledger.reserve(tool)
                attempt.in_doubt = True
                # Sent on the session opened above or not at all: it is never reopened after
                # the reservation, so nothing slow (a rate-limit wait, a reconnect) comes between
                # the reservation and the send. And the connection checks the reservation again
                # just before the call leaves, in case the process was paused in between.
                reply = await send(connection, tool, full, reservation)
                # Checked whatever the transport, before anything scrubs, records or reads it:
                # an answer in another form raises TransportFailed (the call stays in doubt).
                return scrub(check_reply(tool, reply))
            except ConnectFailed:
                # Never sent: the session could not be opened, the one opened for this attempt
                # closed (or began closing) while it waited, or the reservation no longer covered
                # the month when the call was about to leave (ReservationExpired). A reservation
                # already made stays counted (the ledger may overcount, never undercount); a new
                # attempt opens a session again before it takes a new reservation.
                attempt.in_doubt = False
                raise
            except BudgetExceeded as exc:
                self._degrade(f"ledger: {exc}")
            except QuotaExhausted as exc:
                if self.ledger is not None:
                    # Stops every other gateway on this ledger too. An unreadable ledger refuses
                    # every metered call anyway, so its error does not replace Meko's.
                    with contextlib.suppress(BudgetExceeded):
                        self.ledger.mark_exhausted(tool)
                self._degrade(f"meko: {exc.code}")
            except RateLimited:
                if retry:
                    raise
                attempt.in_doubt = False  # Meko refused it; the retry has not left yet
                await self._sleep(self._retry_after)
                self._check_degraded()
        raise AssertionError("unreachable")  # pragma: no cover

    def _degrade(self, reason: str) -> NoReturn:
        # The first reason stays: it is why the gateway stopped, and what every later skip records.
        if self.degraded is None:
            self.degraded = reason
        raise _Degraded from None

    def _check_degraded(self) -> None:
        if self.degraded is not None:
            raise _Degraded

    def _check_budget(self, tool: str) -> None:
        """Degrade now if the ledger would refuse ``tool``; the reservation checks again."""
        if self.transport.spends_quota and self.ledger is not None:
            try:
                self.ledger.check(tool)
            except BudgetExceeded as exc:
                self._degrade(f"ledger: {exc}")


def _claim_recorder(
    tape: Cassette | None, claim: Mapping[str, Any], slot: int
) -> Callable[[Claim, str | None], None] | None:
    """What records a write's claim in a recording's cassette (see :meth:`WriteIndex.claim`)."""
    if tape is None:
        return None

    def record(state: Claim, existing: str | None) -> None:
        tape.append(WRITE_CLAIM, claim, slot, response=[state, existing])

    return record


async def post_form(
    url: str, fields: Mapping[str, str], filename: str, data: bytes, content_type: str
) -> None:
    """POST ``data`` to a presigned upload form (multipart, the file last, as S3 requires).
    Only HTTPS. A failure raises :class:`TransportFailed` with a fixed message that holds at most
    the HTTP status: the url and the fields are a credential."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise TransportFailed("knowledgebase_upload_document", "the upload form is not HTTPS")
    body, boundary = multipart(fields, filename, data, content_type)
    request = urllib.request.Request(  # noqa: S310 - HTTPS checked above
        url, data=body, method="POST", headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}
    )
    status = await asyncio.to_thread(_send_form, request)
    if not 200 <= status < 300:
        raise TransportFailed("knowledgebase_upload_document", f"the file upload failed (HTTP {status})")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses every redirect: urllib would follow one after a POST as a GET (possibly to an
    ``http:`` address), and its final 200 would look like a stored file."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # the 3xx answer is then raised as an HTTPError, a failed upload


def _send_form(request: urllib.request.Request) -> int:
    """The HTTP status of ``request``; 0 when no answer could be read. Nothing of the error is
    kept: it names the url or quotes the server (``http.client`` errors such as ``BadStatusLine``
    are neither ``OSError`` nor ``ValueError``, so every exception is caught)."""
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=UPLOAD_TIMEOUT_SECONDS) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as error:
        return int(error.code)
    except Exception:  # every one: see the docstring
        return 0


def multipart(fields: Mapping[str, str], filename: str, data: bytes, content_type: str) -> tuple[bytes, str]:
    """A multipart/form-data body with ``fields`` and then the file (as ``file``), and its
    boundary: one that occurs nowhere in the parts."""
    boundary = "rta-" + hashlib.sha256(data).hexdigest()[:32]
    parts = [*fields.values(), *fields.keys(), filename]
    while any(boundary in part for part in parts) or boundary.encode() in data:
        boundary += "x"
    lines: list[bytes] = []
    for name, value in fields.items():
        lines += [f"--{boundary}".encode(), f'Content-Disposition: form-data; name="{name}"'.encode(), b"",
                  value.encode()]  # fmt: skip
    lines += [
        f"--{boundary}".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"'.encode(),
        f"Content-Type: {content_type}".encode(),
        b"",
        data,
        f"--{boundary}--".encode(),
        b"",
    ]
    return b"\r\n".join(lines), boundary


def _json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _hit(row: Mapping[str, Any], source: str) -> MemoryHit:
    metadata = row.get("metadata")
    # Memories carry their text as ``memory`` (or ``text``/``content``), knowledge-base passages as
    # ``chunk_text`` (context_search's knowledge_base bucket).
    text = row.get("memory") or row.get("text") or row.get("content") or row.get("chunk_text") or ""
    score = row.get("score")
    return MemoryHit(
        id=str(row.get("id", "")),
        text=str(text),
        score=float(score) if isinstance(score, int | float) else None,
        metadata=metadata if isinstance(metadata, Mapping) else {},
        source=source,
    )
