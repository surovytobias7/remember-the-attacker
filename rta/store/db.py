"""Connections and schema migrations for the event store.

The store is plain PostgreSQL: version 16 locally and in CI, Meko AMP in production. Every
table lives in one schema (``RTA_DATABASE_SCHEMA``, default ``rta``), so tests can use a
throwaway schema in the same database.

Errors are reported by category only. A driver message can name the host, the user or the
client address, and a URL can carry a password, so neither is ever printed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import resources
from typing import Any

import psycopg
from psycopg import sql

from rta.config import SCHEMA_NAME, DatabaseTarget, Settings

CONNECT_TIMEOUT_S = 20


class StoreError(Exception):
    """A store failure with a message that is safe to print."""


class StoreNotConfigured(StoreError):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


def migrations() -> list[Migration]:
    """The bundled migrations, in order. Files are named ``NNNN_name.sql``."""
    found = []
    for entry in resources.files("rta.store.migrations").iterdir():
        if entry.name.endswith(".sql"):
            number, _, rest = entry.name.partition("_")
            found.append(Migration(int(number), rest.removesuffix(".sql"), entry.read_text(encoding="utf-8")))
    found.sort(key=lambda m: m.version)
    if [m.version for m in found] != list(range(1, len(found) + 1)):
        raise StoreError("Store migrations must be numbered 1, 2, 3, ... without gaps.")
    return found


def advisory_key(name: str) -> int:
    """A stable signed 64-bit key for ``pg_advisory_xact_lock``, derived from a name."""
    return int.from_bytes(hashlib.sha256(f"rta-store:{name}".encode()).digest()[:8], "big", signed=True)


def conninfo(settings: Settings) -> dict[str, Any]:
    """Connection parameters for the configured target. The result holds the password."""
    missing = settings.missing_for_database()
    if missing:
        raise StoreNotConfigured(
            f"Database '{settings.database.value}' needs: {', '.join(missing)} (see .env.example)."
        )
    if settings.database is DatabaseTarget.URL and settings.database_url is not None:
        return {"conninfo": settings.database_url.get_secret_value()}
    if settings.amp_address is None or settings.amp_password is None:  # unreachable: checked above
        raise StoreNotConfigured("AMP_ADDRESS and AMP_PASSWORD are needed.")
    host, _, port = settings.amp_address.rpartition(":")
    params: dict[str, Any] = {
        "host": host,
        "port": int(port),
        "dbname": "postgres",
        "user": settings.amp_user,
        "password": settings.amp_password.get_secret_value(),
        "sslmode": settings.amp_sslmode,
    }
    if settings.amp_sslrootcert is not None:
        params["sslrootcert"] = str(settings.amp_sslrootcert.expanduser())
    return params


def describe(exc: BaseException) -> str:
    """A printable category for a driver error: never its message, which can name the host."""
    if isinstance(exc, psycopg.OperationalError) and not getattr(exc, "sqlstate", None):
        return "could not connect (server down, wrong address, firewall or AMP allow-list?)"
    state = getattr(exc, "sqlstate", None)
    if state == "28P01" or state == "28000":
        return "authentication failed"
    if state:
        return f"database error {state} ({type(exc).__name__})"
    return f"database error ({type(exc).__name__})"


def connect(settings: Settings, *, schema: str | None = None) -> psycopg.Connection:
    """Open a connection whose ``search_path`` is the store schema. The schema may not exist
    yet; :func:`migrate` creates it.

    The connection is in autocommit mode, so every ``conn.transaction()`` block is a real
    transaction rather than a savepoint inside an implicit one."""
    name = schema or settings.database_schema
    if not SCHEMA_NAME.match(name):
        raise StoreError("The schema name must be a lower-case SQL identifier.")
    params = conninfo(settings)
    try:
        conn = psycopg.connect(
            **params, connect_timeout=CONNECT_TIMEOUT_S, application_name="rta-store", autocommit=True
        )
    except psycopg.Error as exc:
        raise StoreError(f"Database: {describe(exc)}.") from None
    try:
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(name)))
        # 'GMT' is built into every server; 'UTC' needs time zone files that some builds
        # (such as the pgserver binaries used for local development) do not ship.
        conn.execute("SET TIME ZONE 'GMT'")
    except psycopg.Error as exc:
        conn.close()
        raise StoreError(f"Database: {describe(exc)}.") from None
    return conn


@contextmanager
def session(settings: Settings, *, schema: str | None = None) -> Iterator[psycopg.Connection]:
    conn = connect(settings, schema=schema)
    try:
        yield conn
    finally:
        conn.close()


def current_schema(conn: psycopg.Connection) -> str:
    row = conn.execute("SELECT current_setting('search_path')").fetchone()
    name = str(row[0]).strip().strip('"') if row else ""
    if not SCHEMA_NAME.match(name):
        raise StoreError("The connection's search_path is not a single store schema.")
    return name


def schema_version(conn: psycopg.Connection) -> int:
    """The highest applied migration, or 0 for an empty schema."""
    exists = conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = %s AND table_name = 'schema_version'",
        (current_schema(conn),),
    ).fetchone()
    if exists is None:
        return 0
    row = conn.execute("SELECT coalesce(max(version), 0) FROM schema_version").fetchone()
    return int(row[0]) if row else 0


def migrate(conn: psycopg.Connection) -> list[Migration]:
    """Create the schema if needed and apply the missing migrations, all in one transaction.
    Returns the migrations applied now. Safe to run from several processes at once."""
    schema = current_schema(conn)
    bundled = migrations()
    applied: list[Migration] = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (advisory_key("migrate"),))
        conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_version (
                version    integer PRIMARY KEY,
                name       text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        done = {row[0] for row in conn.execute("SELECT version FROM schema_version")}
        unknown = done - {m.version for m in bundled}
        if unknown:
            raise StoreError(
                f"The database has schema version {max(unknown)}, newer than this code knows "
                f"({len(bundled)}). Update the code instead of migrating down."
            )
        for migration in bundled:
            if migration.version in done:
                continue
            conn.execute(migration.sql)  # type: ignore[arg-type]  # trusted, bundled with the package
            conn.execute(
                "INSERT INTO schema_version (version, name) VALUES (%s, %s)",
                (migration.version, migration.name),
            )
            applied.append(migration)
    return applied
