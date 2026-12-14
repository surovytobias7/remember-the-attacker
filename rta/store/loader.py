"""Load a generated world into the event store.

Only ``manifest.json``, ``accounts.jsonl`` and ``events.jsonl`` are opened. The ground-truth
files (``labels.jsonl``, ``campaigns.json``) are never read, and every row is checked against
the published shape, so a label that slipped into an event is refused instead of stored.

Both data files must match the SHA-256 digests in the manifest. A world loads in one
transaction: it is either fully there or not at all.
"""

from __future__ import annotations

import dataclasses
import decimal
import hashlib
import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from rta.store.db import WORLD_ID, StoreError, advisory_key, describe

DETECTOR_FILES = ("accounts.jsonl", "events.jsonl")
ACCOUNT_FIELDS = frozenset(
    {
        "account_id",
        "home_country",
        "home_city",
        "mfa_method",
        "registered_phone_hash",
        "email_hash",
        "known_devices",
        "payees",
    }
)
ENVELOPE = (
    "event_id",
    "ts",
    "channel",
    "event_type",
    "account_id",
    "session_id",
    "device_fp",
    "ip",
    "asn",
    "asn_type",
    "geo_country",
    "geo_city",
    "ua_family",
    "os",
)
EVENT_FIELDS = frozenset((*ENVELOPE, "payload"))
CHANNELS = frozenset({"login", "device", "transaction", "support"})
# The published payload of each channel (docs/world.md): exactly these fields, with these types.
# Anything else is refused, so a ground-truth field cannot reach the store under any name or at
# any depth. Types: str, int, num (int or float), bool, strs (list of strings); "?" allows null.
PAYLOADS: dict[str, dict[str, str]] = {
    "login": {
        "result": "str",
        "auth_method": "str",
        "mfa_prompts_count": "int",
        "failed_attempts_last_hour": "int",
        "rtt_ms": "int",
    },
    "device": {"action": "str", "old_value_hash": "str?", "new_value_hash": "str?", "initiated_via": "str"},
    "transaction": {
        "type": "str",
        "amount_eur": "num?",
        "payee_id": "str?",
        "payee_is_new": "bool",
        "merchant_category": "str?",
        "country": "str",
    },
    "support": {
        "medium": "str",
        "intent": "str",
        "kba_passed": "bool?",
        "caller_number_hash": "str?",
        "agent_id": "str",
        "transcript": "strs",
    },
}
# Ground-truth fields of labels.jsonl and campaigns.json. No table has a column for one (a test
# checks the schema); the payload whitelist above keeps them out of the JSONB.
LABEL_FIELDS = frozenset(
    {
        "is_attack",
        "campaign_id",
        "playbook",
        "wave",
        "step_idx",
        "is_completion_event",
        "ring_id",
        "benign_lookalike_type",
        "crew",
        "victim",
        "victim_account_id",
        "label",
        "analyst_confirmed",
        "confirmed_at",
        "completion",
        "indicators",
        "reused_indicators",
        "attacker_factors",
    }
)
# ASCII digits only: a str pattern's \d (and strptime) also accept other scripts' digits, which
# the timestamptz column refuses.
TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")


ACCOUNT_COLUMNS = (
    "account_id",
    "home_country",
    "home_city",
    "mfa_method",
    "registered_phone_hash",
    "email_hash",
)
# Seeds are stored as bigint.
SEED_RANGE = range(0, 2**63)
# JSON integers a payload may hold: exactly representable as a double, like any JSON consumer.
SAFE_INT = 2**53


@dataclass(frozen=True)
class WorldFiles:
    """A world directory whose detector files have been checked against its manifest.

    The rows are kept as immutable tuples of scalars and payload JSON text, prepared when they
    were checked; ``accounts`` and ``events`` hand out fresh copies. Changing a copy cannot change
    what is loaded, and the loader checks every payload again before it is written."""

    directory: Path
    seed: int
    generator_version: str
    start: datetime
    days: int
    accounts_sha256: str
    events_sha256: str
    account_rows: tuple[tuple[Any, ...], ...]  # ACCOUNT_COLUMNS
    device_rows: tuple[tuple[str, str], ...]  # (account_id, device_fp)
    payee_rows: tuple[tuple[str, str], ...]  # (account_id, payee_id)
    event_rows: tuple[tuple[Any, ...], ...]  # ENVELOPE, then the payload as JSON text

    @property
    def default_world_id(self) -> str:
        return f"seed-{self.seed}"

    @property
    def accounts(self) -> list[dict[str, Any]]:
        devices: dict[str, list[str]] = {}
        payees: dict[str, list[str]] = {}
        for account, fp in self.device_rows:
            devices.setdefault(account, []).append(fp)
        for account, payee in self.payee_rows:
            payees.setdefault(account, []).append(payee)
        return [
            {
                **dict(zip(ACCOUNT_COLUMNS, row, strict=True)),
                "known_devices": devices.get(row[0], []),
                "payees": payees.get(row[0], []),
            }
            for row in self.account_rows
        ]

    @property
    def events(self) -> list[dict[str, Any]]:
        return [
            {**dict(zip(ENVELOPE, row[:-1], strict=True)), "payload": json.loads(row[-1])}
            for row in self.event_rows
        ]


@dataclass(frozen=True)
class LoadReport:
    world_id: str
    accounts: int
    events: int
    loaded: bool  # False when the same world was already in the store


def _bounded_float(token: str) -> float:
    """A JSON number with a fraction or exponent, checked on its exact decimal value before it is
    rounded to a double: a value beyond the exact range becomes infinity, which every payload
    check refuses (``9007199254740993.0`` would otherwise round into range).

    Only comparisons are used: they are exact, while arithmetic such as ``abs`` would round to the
    context's 28 digits (``2**53`` plus a tiny fraction would pass) or trap on a huge exponent."""
    try:
        exact = decimal.Decimal(token)
    except ArithmeticError:  # an exponent beyond what Decimal can hold: far outside the range
        return math.inf
    return float(token) if exact.is_finite() and -SAFE_INT <= exact <= SAFE_INT else math.inf


# The events.asn column is a PostgreSQL integer.
MAX_ASN = 2**31 - 1


def _asn_ok(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= MAX_ASN


def _loads(text: str) -> Any:
    return json.loads(text, parse_float=_bounded_float)


def _storable(value: Any) -> bool:
    """Whether every string in ``value`` (a scalar, or a list or object of them) can be stored as
    PostgreSQL text: encodable as UTF-8 (no lone surrogate such as ``"\\ud800"``) and without NUL,
    which neither text nor JSONB columns accept."""
    if isinstance(value, str):
        if "\x00" in value:
            return False
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return True
    if isinstance(value, list | tuple):
        return all(_storable(item) for item in value)
    if isinstance(value, dict):
        return all(_storable(item) for item in value.values())
    return True


UNSTORABLE = "holds text that cannot be stored (a NUL character or invalid Unicode); refusing to load"


def _bad(directory: Path, why: str) -> StoreError:
    # The directory argument is not repeated: a mistyped argument could be a URL with a password.
    return StoreError(f"World directory: {why}")


def _read_checked(directory: Path, name: str, digest: str) -> str:
    """The file's text, read once: the bytes that match the manifest digest are the bytes parsed."""
    path = directory / name
    try:  # the metadata check can fail too (a link into a directory this user cannot read)
        if not path.is_file():
            raise _bad(directory, f"{name} is missing")
        data = path.read_bytes()
    except OSError:
        raise _bad(directory, f"{name} cannot be read") from None
    if hashlib.sha256(data).hexdigest() != digest:
        raise _bad(directory, f"{name} does not match the SHA-256 in manifest.json")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise _bad(directory, f"{name} is not UTF-8 text") from None


def _rows(directory: Path, name: str, text: str) -> list[dict[str, Any]]:
    rows = []
    # Split on newlines only: str.splitlines() would also split inside a JSON string that holds
    # a raw U+2028 or a form feed.
    for number, line in enumerate(text.removesuffix("\n").split("\n") if text else [], start=1):
        try:
            row = _loads(line)
        except (ValueError, RecursionError, ArithmeticError):
            # ValueError also covers integers beyond Python's digit limit; RecursionError, deep nesting;
            # ArithmeticError is a safety net for the decimal checks of numbers.
            raise _bad(directory, f"{name} line {number} is not JSON") from None
        if not isinstance(row, dict):
            raise _bad(directory, f"{name} line {number} is not an object")
        rows.append(row)
    return rows


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not TIMESTAMP.match(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def _fields(where: str, row: dict[str, Any], expected: frozenset[str] | set[str]) -> str | None:
    """Why ``row`` does not have exactly ``expected``. Unexpected field names are input and could
    hold anything, so only their number is reported."""
    extra, missing = set(row) - set(expected), sorted(set(expected) - set(row))
    if not extra and not missing:
        return None
    parts = [f"{len(extra)} unexpected field(s)"] if extra else []
    parts += [f"missing {', '.join(missing)}"] if missing else []
    return f"{where}: {'; '.join(parts)}"


def _type_ok(value: Any, kind: str) -> bool:
    if kind.endswith("?"):
        if value is None:
            return True
        kind = kind[:-1]
    if kind == "str":
        return isinstance(value, str)
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "int":
        return isinstance(value, int) and not isinstance(value, bool) and -SAFE_INT <= value <= SAFE_INT
    if kind == "num":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return -SAFE_INT <= value <= SAFE_INT  # math.isfinite overflows on a huge int
        return isinstance(value, float) and math.isfinite(value) and abs(value) <= SAFE_INT
    if kind == "strs":
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    raise ValueError(kind)


def _check_account(directory: Path, number: int, row: dict[str, Any]) -> None:
    where = f"accounts.jsonl line {number}"
    if why := _fields(where, row, ACCOUNT_FIELDS):
        raise _bad(directory, why)
    for name in ("account_id", "home_country", "home_city", "mfa_method"):
        if not isinstance(row[name], str) or not row[name]:
            raise _bad(directory, f"{where}: {name} must be a non-empty string")
    for name in ("registered_phone_hash", "email_hash"):
        if not _type_ok(row[name], "str?"):
            raise _bad(directory, f"{where}: {name} must be a string or null")
    for name in ("known_devices", "payees"):
        values = row[name]
        if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
            raise _bad(directory, f"{where}: {name} must be a list of strings")
    for name in sorted(ACCOUNT_FIELDS):
        if not _storable(row[name]):
            raise _bad(directory, f"{where}: {name} {UNSTORABLE}")


def _check_event(directory: Path, number: int, row: dict[str, Any], accounts: set[str]) -> None:
    where = f"events.jsonl line {number}"
    if why := _fields(where, row, EVENT_FIELDS):
        raise _bad(directory, why)
    for name in ("event_id", "event_type", "account_id"):
        if not isinstance(row[name], str) or not row[name]:
            raise _bad(directory, f"{where}: {name} must be a non-empty string")
    if not isinstance(row["channel"], str) or row["channel"] not in CHANNELS:
        raise _bad(directory, f"{where}: unknown channel")
    if _parse_ts(row["ts"]) is None:
        raise _bad(directory, f"{where}: ts must be an ISO 8601 UTC time like 2026-11-02T00:08:03Z")
    if row["account_id"] not in accounts:
        raise _bad(directory, f"{where}: account_id is not in accounts.jsonl")
    if row["asn"] is not None and not _asn_ok(row["asn"]):
        raise _bad(directory, f"{where}: asn must be an integer from 0 to {MAX_ASN} or null")
    for name in ENVELOPE:
        if name not in ("asn", "ts") and row[name] is not None and not isinstance(row[name], str):
            raise _bad(directory, f"{where}: {name} must be a string or null")
    payload = row["payload"]
    if not isinstance(payload, dict):
        raise _bad(directory, f"{where}: payload must be an object")
    schema = PAYLOADS[row["channel"]]
    if why := _fields(f"{where} ({row['channel']} payload)", payload, set(schema)):
        raise _bad(directory, f"{why}; refusing to load")
    for name, kind in schema.items():
        if not _type_ok(payload[name], kind):
            raise _bad(directory, f"{where}: payload field {name} must be {kind}")
    for name in ENVELOPE:
        if not _storable(row[name]):
            raise _bad(directory, f"{where}: {name} {UNSTORABLE}")
    for name in schema:
        if not _storable(payload[name]):
            raise _bad(directory, f"{where}: payload field {name} {UNSTORABLE}")


def _check_seed(directory: Path, seed: int) -> None:
    """Refuse the burned seed 2 always, and a reported seed (3-22) unless the valid tuning freeze
    record unlocks it (``rta.world.check_seed``), as every run entry point does."""
    from rta.world import BURNED_SEEDS, REPORTED_SEEDS, SeedNotAllowedError, check_seed

    if seed in REPORTED_SEEDS or seed in BURNED_SEEDS:
        try:
            check_seed(seed)
        except SeedNotAllowedError as exc:
            raise _bad(directory, f"not loaded: {exc}") from None


def read_world(directory: Path) -> WorldFiles:
    """Read and check the detector files of one world directory. No database needed."""
    directory = Path(directory)
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise _bad(directory, "manifest.json is missing; is this a world directory?") from None
    except OSError:  # e.g. a pasted URL is not a valid path on Windows; the error would name it
        raise _bad(directory, "manifest.json cannot be read; is this a world directory?") from None
    except (ValueError, RecursionError):  # also covers UnicodeDecodeError
        raise _bad(directory, "manifest.json is not valid JSON") from None
    try:
        seed = manifest["seed"]
        version = manifest["generator_version"]
        start = _parse_ts(manifest["start"])
        days = manifest["days"]
        digests = {name: manifest["sha256"][name] for name in DETECTOR_FILES}
    except (KeyError, TypeError):
        raise _bad(directory, "manifest.json lacks seed, generator_version, start, days or sha256") from None
    if not isinstance(seed, int) or isinstance(seed, bool) or not isinstance(version, str) or not version:
        raise _bad(directory, "manifest.json has an invalid seed or generator_version")
    if not _storable(version):
        raise _bad(directory, f"manifest.json: generator_version {UNSTORABLE}")
    if seed not in SEED_RANGE:
        raise _bad(directory, "manifest.json has a seed outside 0 to 2**63 - 1")
    _check_seed(directory, seed)  # before any other file of the world is read
    if start is None or not isinstance(days, int) or isinstance(days, bool) or days <= 0:
        raise _bad(directory, "manifest.json has an invalid start or days")
    texts = {name: _read_checked(directory, name, digests[name]) for name in DETECTOR_FILES}
    accounts = _rows(directory, "accounts.jsonl", texts["accounts.jsonl"])
    for number, row in enumerate(accounts, start=1):
        _check_account(directory, number, row)
    ids = [row["account_id"] for row in accounts]
    if len(set(ids)) != len(ids):
        raise _bad(directory, "accounts.jsonl repeats an account_id")
    events = _rows(directory, "events.jsonl", texts["events.jsonl"])
    known = set(ids)
    for number, row in enumerate(events, start=1):
        _check_event(directory, number, row, known)
    event_ids = [row["event_id"] for row in events]
    if len(set(event_ids)) != len(event_ids):
        raise _bad(directory, "events.jsonl repeats an event_id")
    return WorldFiles(
        directory=directory,
        seed=seed,
        generator_version=version,
        start=start,
        days=days,
        accounts_sha256=digests["accounts.jsonl"],
        events_sha256=digests["events.jsonl"],
        account_rows=tuple(tuple(a[name] for name in ACCOUNT_COLUMNS) for a in accounts),
        device_rows=tuple(
            (a["account_id"], fp) for a in accounts for fp in dict.fromkeys(a["known_devices"])
        ),
        payee_rows=tuple((a["account_id"], p) for a in accounts for p in dict.fromkeys(a["payees"])),
        event_rows=tuple(
            (*(e[name] for name in ENVELOPE), json.dumps(e["payload"], separators=(",", ":"))) for e in events
        ),
    )


@dataclass(frozen=True)
class _Rows:
    accounts: tuple[tuple[Any, ...], ...]
    devices: tuple[tuple[Any, ...], ...]
    payees: tuple[tuple[Any, ...], ...]
    events: tuple[tuple[Any, ...], ...]


def _snapshot(world: WorldFiles) -> _Rows:
    """Copy the rows to be loaded into new tuples and check them once more, whatever built the
    WorldFiles (a hand-built one may hold lists). Only this snapshot is written, so nothing can
    change between the check and the COPY: every event's channel and payload must have the
    published shape, so no other field can reach the store."""
    rows = _Rows(
        accounts=tuple(tuple(row) for row in world.account_rows),
        devices=tuple(tuple(row) for row in world.device_rows),
        payees=tuple(tuple(row) for row in world.payee_rows),
        events=tuple(tuple(row) for row in world.event_rows),
    )
    channel = ENVELOPE.index("channel")
    events: list[tuple[Any, ...]] = []
    for number, row in enumerate(rows.events, start=1):
        where = f"event row {number}"
        if len(row) != len(ENVELOPE) + 1 or not isinstance(row[-1], str):
            raise StoreError(f"{where} does not have the published columns; refusing to load")
        if not all(
            value is None or (isinstance(value, str | int) and not isinstance(value, bool))
            for value in row[:-1]
        ):
            raise StoreError(f"{where} has a non-scalar envelope value; refusing to load")
        asn = row[ENVELOPE.index("asn")]
        if asn is not None and not _asn_ok(asn):
            raise StoreError(f"{where}: asn must be an integer from 0 to {MAX_ASN}; refusing to load")
        if not isinstance(row[channel], str) or row[channel] not in CHANNELS:
            raise StoreError(f"{where}: unknown channel; refusing to load")
        if not _storable(row[:-1]):
            raise StoreError(f"{where}: an envelope value {UNSTORABLE}")
        try:
            payload = _loads(row[-1])
        except (ValueError, RecursionError, ArithmeticError):
            raise StoreError(f"{where}: payload is not JSON; refusing to load") from None
        if not isinstance(payload, dict):
            raise StoreError(f"{where}: payload must be an object; refusing to load")
        schema = PAYLOADS[row[channel]]
        if why := _fields(where, payload, set(schema)):
            raise StoreError(f"{why}; refusing to load")
        for name, kind in schema.items():
            if not _type_ok(payload[name], kind):
                raise StoreError(f"{where}: payload field {name} must be {kind}; refusing to load")
            if not _storable(payload[name]):
                raise StoreError(f"{where}: payload field {name} {UNSTORABLE}")
        # The values that passed are the values written, not the text they were read from.
        events.append((*row[:-1], json.dumps(payload, separators=(",", ":"))))
    if any(len(row) != len(ACCOUNT_COLUMNS) for row in rows.accounts) or any(
        len(row) != 2 for row in (*rows.devices, *rows.payees)
    ):
        raise StoreError("a snapshot row does not have the published columns; refusing to load")
    scalar = (*rows.accounts, *rows.devices, *rows.payees)
    if not all(value is None or isinstance(value, str | int) for row in scalar for value in row):
        raise StoreError("a snapshot row has a non-scalar value; refusing to load")
    if not _storable(scalar):
        raise StoreError(f"an account, device or payee row {UNSTORABLE}")
    if not _storable((world.generator_version, world.accounts_sha256, world.events_sha256)):
        raise StoreError(f"the world's generator_version or digests {UNSTORABLE}")
    return dataclasses.replace(rows, events=tuple(events))


def _copy(
    cursor: psycopg.Cursor, table: str, columns: tuple[str, ...], rows: Iterable[tuple[Any, ...]]
) -> None:
    # Table and column names are constants of this module, never input.
    statement = f"COPY {table} ({', '.join(columns)}) FROM STDIN"
    with cursor.copy(statement) as copy:  # type: ignore[arg-type]
        for row in rows:
            copy.write_row(row)


def load_world(
    conn: psycopg.Connection, world: WorldFiles, *, world_id: str | None = None, replace: bool = False
) -> LoadReport:
    """Load a checked world. Loading the same files again under the same id is a no-op; other
    files under an existing id are refused unless ``replace`` is set."""
    wid = world_id or world.default_world_id
    if not WORLD_ID.fullmatch(wid):
        raise StoreError("A world id may use letters, digits, '.', '_' and '-' (at most 64 characters).")
    rows = _snapshot(world)
    report = LoadReport(wid, len(rows.accounts), len(rows.events), loaded=True)
    try:
        with conn.transaction():
            # Two loaders of the same id wait for each other instead of failing on the key.
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (advisory_key(f"world:{wid}"),))
            existing = conn.execute(
                "SELECT accounts_sha256, events_sha256 FROM worlds WHERE world_id = %s", (wid,)
            ).fetchone()
            if existing is not None:
                if tuple(existing) == (world.accounts_sha256, world.events_sha256):
                    return LoadReport(wid, len(rows.accounts), len(rows.events), loaded=False)
                if not replace:
                    raise StoreError(
                        f"World '{wid}' is already loaded from different files; "
                        "use --replace to reload it or --world-id to keep both."
                    )
                conn.execute("DELETE FROM worlds WHERE world_id = %s", (wid,))
            conn.execute(
                """
                INSERT INTO worlds
                    (world_id, seed, generator_version, start_ts, days, accounts_sha256, events_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    wid,
                    world.seed,
                    world.generator_version,
                    world.start,
                    world.days,
                    world.accounts_sha256,
                    world.events_sha256,
                ),
            )
            with conn.cursor() as cursor:
                _copy(
                    cursor,
                    "accounts",
                    ("world_id", *ACCOUNT_COLUMNS),
                    ((wid, *row) for row in rows.accounts),
                )
                _copy(
                    cursor,
                    "devices",
                    ("world_id", "account_id", "device_fp"),
                    ((wid, *r) for r in rows.devices),
                )
                _copy(
                    cursor,
                    "payees",
                    ("world_id", "account_id", "payee_id"),
                    ((wid, *r) for r in rows.payees),
                )
                _copy(
                    cursor,
                    "events",
                    ("world_id", *ENVELOPE, "payload"),
                    ((wid, *row) for row in rows.events),
                )
    except psycopg.Error as exc:
        raise StoreError(f"Loading world '{wid}' failed: {describe(exc)}.") from None
    return report


def world_exists(conn: psycopg.Connection, world_id: str) -> bool:
    """Whether a world is loaded under ``world_id`` (it may have no events)."""
    return conn.execute("SELECT 1 FROM worlds WHERE world_id = %s", (world_id,)).fetchone() is not None


def delete_world(conn: psycopg.Connection, world_id: str) -> bool:
    """Remove a world with everything derived from it (runs, cases, decisions, patterns)."""
    with conn.transaction():
        deleted = conn.execute("DELETE FROM worlds WHERE world_id = %s", (world_id,)).rowcount
    return deleted > 0
