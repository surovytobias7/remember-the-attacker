"""Command-line entry point: ``rta`` or ``python -m rta``."""

from __future__ import annotations

import argparse
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from rta import __version__
from rta.config import DEFAULT_MCP_URL, DatabaseTarget, Settings, env_files, load_settings, secrets_file
from rta.memory.errors import LedgerCorrupt
from rta.memory.ledger import MONTHLY_CAPS, QuotaLedger


def _url_summary(url: str) -> str:
    """Scheme and host only: a custom URL could carry a token in its path or query.

    Settings already rejected URLs without a scheme and host."""
    parts = urlsplit(url)
    hostname = parts.hostname or ""
    # An IPv6 literal needs its brackets back, or it reads as host:port.
    host = f"{parts.scheme}://{f'[{hostname}]' if ':' in hostname else hostname}"
    return host if url == DEFAULT_MCP_URL else f"{host} (custom)"


def _settings() -> Settings | None:
    """Load the settings, or report why not (by setting name only) and return None."""
    try:
        return load_settings()
    except ValidationError as exc:
        # Report only the setting names. exc.errors() still holds the input values (a secret,
        # possibly), so nothing but each error's ``loc`` may be printed.
        names = sorted({str(err["loc"][0]) for err in exc.errors() if err.get("loc")})
        # Errors without a location come from cross-field checks, whose messages name settings
        # only; pydantic leaves the input out (hide_input_in_errors).
        names += [str(err["msg"]).removeprefix("Value error, ") for err in exc.errors() if not err.get("loc")]
        print(f"Invalid settings: {', '.join(names) if names else 'see the settings files'}")
    except (OSError, UnicodeDecodeError):
        files = ", ".join(str(path) for path in env_files() if path.exists())
        print(f"Could not read a settings file ({files}); it must be readable UTF-8 text.")
    return None


def _config(_: argparse.Namespace) -> int:
    """Report which settings are present. Values of secrets are never printed."""
    settings = _settings()
    if settings is None:
        return 2

    def short(value: object | None) -> str:
        return f"{str(value)[:8]}..." if value is not None else "missing"

    rows = [
        ("Meko mode", settings.meko_mode.value),
        ("Secrets file", "found" if secrets_file().is_file() else "not found"),
        ("./.env", "found" if Path(".env").is_file() else "not found"),
        ("MEKO_API_KEY", "set" if settings.meko_api_key is not None else "missing"),
        ("RTA_DATAPACK_SIGNALS", short(settings.datapack_signals)),
        ("RTA_DATAPACK_PATTERNS", short(settings.datapack_patterns)),
        ("Meko MCP URL", _url_summary(settings.meko_mcp_url)),
        ("Database", settings.database.value),
        ("Database schema", settings.database_schema),
    ]
    if settings.database is DatabaseTarget.URL:
        rows.append(("RTA_DATABASE_URL", "set" if settings.database_url is not None else "missing"))
    else:
        rows.append(("AMP_ADDRESS", "set" if settings.amp_address is not None else "missing"))
        rows.append(("AMP_PASSWORD", "set" if settings.amp_password is not None else "missing"))
    width = max(len(name) for name, _ in rows)
    for name, value in rows:
        print(f"{name:<{width}}  {value}")
    missing = settings.missing_for_mode()
    if missing:
        print(f"Mode '{settings.meko_mode.value}' needs: {', '.join(missing)}")
        return 2
    return 0


def _usage(_: argparse.Namespace) -> int:
    """Meko quota used this month according to the ledger, against the budgeted caps."""
    settings = _settings()
    if settings is None:
        return 2
    ledger = QuotaLedger(settings.ledger_file)
    print(f"Ledger: {settings.ledger_file}{'' if settings.ledger_file.exists() else ' (no calls yet)'}")
    try:
        used = {bucket: ledger.used(bucket) for bucket in MONTHLY_CAPS}
    except LedgerCorrupt:
        print("The ledger has a record it cannot read; every metered call is refused until it is repaired.")
        return 2
    print(f"{'Bucket':<16}{'Used':>8}{'Cap':>8}")
    for bucket, cap in MONTHLY_CAPS.items():
        print(f"{bucket:<16}{used[bucket]:>8}{cap:>8}")
    print("Counts only calls made through the gateway; the Meko portal shows the account total.")
    return 0


def _store(args: argparse.Namespace) -> int:
    """Event store commands. Errors are printed by category; hosts and passwords never are."""
    import psycopg  # loaded only when the store is used

    from rta import store

    settings = _settings()
    if settings is None:
        return 2
    world_id = getattr(args, "world_id", None)
    if args.store_command == "bench" and (world_id is None) == (args.load is None):
        print("Give either a loaded world id or --load DIRECTORY.")
        return 2
    if world_id is not None and not store.WORLD_ID.fullmatch(world_id):
        # Checked before connecting, and never echoed: a mistyped argument could be a URL.
        print("A world id may use letters, digits, '.', '_' and '-' (at most 64 characters).")
        return 2
    try:
        if args.store_command == "load":
            world = store.read_world(Path(args.directory))  # checked before any connection
            with store.session(settings) as conn:
                store.migrate(conn)
                started = time.perf_counter()
                report = store.load_world(conn, world, world_id=args.world_id, replace=args.replace)
                seconds = time.perf_counter() - started
            state = f"loaded in {seconds * 1000:.0f} ms" if report.loaded else "already loaded (same files)"
            print(f"World {report.world_id}: {report.accounts} accounts, {report.events} events {state}.")
            return 0
        if args.store_command == "bench" and args.load is not None:
            world = store.read_world(Path(args.load))
            with store.session(settings) as conn:
                store.migrate(conn)
                gate = store.time_gate(conn, world)
            print(
                f"Load {gate.load_seconds * 1000:.0f} ms + first window query over {gate.events} events "
                f"{gate.query_seconds * 1000:.0f} ms = {gate.seconds * 1000:.0f} ms "
                f"(gate {store.GATE_LIMIT_S * 1000:.0f} ms: {'pass' if gate.passed else 'FAIL'})."
            )
            return 0 if gate.passed else 1
        with store.session(settings) as conn:
            if args.store_command == "migrate":
                applied = store.migrate(conn)
                done = ", ".join(f"{m.version:04d}_{m.name}" for m in applied) or "nothing to apply"
                print(f"Schema {settings.database_schema} at version {store.schema_version(conn)} ({done}).")
                return 0
            if args.store_command == "status":
                return _store_status(conn, settings)
            if args.store_command == "bench":
                if not store.world_exists(conn, args.world_id):
                    print(f"World {args.world_id} is not loaded.")
                    return 2
                timing = store.time_account_windows(conn, args.world_id)
                # Query only, best of three; `--load` times the whole gate.
                print(f"Window query over {timing.rows} events: {timing.seconds * 1000:.0f} ms (best of 3).")
                return 0
            if args.store_command == "drop":
                gone = store.delete_world(conn, args.world_id)
                print(f"World {args.world_id} {'deleted' if gone else 'was not loaded'}.")
                return 0 if gone else 2
    except store.StoreError as exc:
        print(str(exc))
        return 2
    except psycopg.Error as exc:  # a query failed after connecting, e.g. before `rta store migrate`
        print(f"Database: {store.describe(exc)}.")
        return 2
    raise AssertionError(f"unhandled store command {args.store_command}")  # argparse requires one


def _store_status(conn: Any, settings: Settings) -> int:
    from rta import store

    version = store.schema_version(conn)
    print(f"Database {settings.database.value}, schema {settings.database_schema}, version {version}.")
    if version == 0:
        print("Not migrated yet: run `rta store migrate`.")
        return 0
    worlds = conn.execute(
        """
        SELECT w.world_id, w.seed, w.generator_version,
               (SELECT count(*) FROM events AS e WHERE e.world_id = w.world_id)
        FROM worlds AS w ORDER BY w.world_id
        """
    ).fetchall()
    if not worlds:
        print("No worlds loaded.")
    for world_id, seed, generator, events in worlds:
        print(f"  {world_id}: seed {seed}, generator {generator}, {events} events")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rta", description="Remember the Attacker")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("config", help="show which settings are present (never their values)").set_defaults(
        handler=_config
    )
    commands.add_parser("usage", help="show this month's Meko quota use from the ledger").set_defaults(
        handler=_usage
    )
    store_parser = commands.add_parser("store", help="event store in PostgreSQL (local, CI or AMP)")
    store_parser.set_defaults(handler=_store)
    store_commands = store_parser.add_subparsers(dest="store_command", required=True)
    store_commands.add_parser("migrate", help="create the schema or bring it up to date")
    store_commands.add_parser("status", help="schema version and loaded worlds")
    load = store_commands.add_parser("load", help="load a world directory (accounts and events only)")
    load.add_argument("directory", help="a directory written by `rta world generate`")
    load.add_argument("--world-id", help="id to store it under (default: seed-<seed>)")
    load.add_argument("--replace", action="store_true", help="reload a world id that holds other files")
    bench = store_commands.add_parser(
        "bench", help="time the window query over a loaded world, or the whole gate with --load"
    )
    bench.add_argument("world_id", nargs="?", help="a loaded world: time its window query")
    bench.add_argument(
        "--load",
        metavar="DIRECTORY",
        help="load this world under a temporary id and time load plus first query, rolled back afterwards",
    )
    drop = store_commands.add_parser("drop", help="delete a world and every run derived from it")
    drop.add_argument("world_id")
    args = parser.parse_args(argv)
    return args.handler(args)
