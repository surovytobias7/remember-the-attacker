"""12 - AMP Postgres features the build plan depends on. No Meko calls, no quota.

Checks on the existing AMP endpoint (from test_10):
  - LISTEN/NOTIFY between two connections (event-driven agents instead of polling)
  - available and installable extensions (pgvector, pg_trgm, pgcrypto, ...)
  - role privileges: can admin create a schema, a role and a table? (all inside a transaction that is
    always rolled back, so nothing is created or dropped for real)
  - JSONB + GIN index and a partial index (feature tables)
  - server settings that matter for the app (max_connections, statement_timeout, timezone)

Run: RTA_SPIKES_LIVE=1 python test_12_amp_features.py
"""
from __future__ import annotations

import json
import time
import uuid

import psycopg

from meko_client import _require_live, dump
from test_10_amp import _connect, _connect_error_category

WANTED_EXT = ["vector", "pg_trgm", "pgcrypto", "btree_gin", "pg_stat_statements", "postgis", "uuid-ossp"]


def main() -> None:
    _require_live()
    try:
        _probe()
    except psycopg.Error as exc:  # the raw message can name the host; report a category only
        raise SystemExit(f"AMP feature probe failed ({_connect_error_category(exc)}).") from None


def _probe() -> None:
    out: dict = {}
    a, connect_ms, user, _ = _connect(persist=False)
    b, _, _, _ = _connect(persist=False)
    a.autocommit = b.autocommit = True
    out["connect_ms"] = connect_ms
    out["server_version"] = a.execute("show server_version").fetchone()[0]

    # LISTEN/NOTIFY across two sessions, on a per-run channel with a per-run payload so a message
    # from any other session cannot count as success.
    channel, payload = f"rta_spike_{uuid.uuid4().hex[:12]}", f"case:{uuid.uuid4().hex}"
    a.execute(f"LISTEN {channel}")
    t0 = time.perf_counter()
    b.execute("SELECT pg_notify(%s, %s)", (channel, payload))
    got = {"received": False}
    for n in a.notifies(timeout=10, stop_after=1):
        got = {"received": n.channel == channel and n.payload == payload,
               "matched_channel_and_payload": n.channel == channel and n.payload == payload,
               "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
    out["listen_notify"] = got
    a.execute("UNLISTEN *")

    # extensions
    avail = dict(a.execute("SELECT name, default_version FROM pg_available_extensions").fetchall())
    out["extensions_available"] = {e: avail.get(e) for e in WANTED_EXT}
    out["extensions_available_count"] = len(avail)
    out["extensions_available_names"] = sorted(avail)
    # Everything below runs in ONE transaction that is always rolled back (Postgres DDL, CREATE
    # EXTENSION and CREATE ROLE are transactional), so the probe cannot drop or keep anything,
    # including objects that existed before. Each step gets its own savepoint so a failure is
    # recorded without aborting the rest.
    out["preexisting"] = {
        "extensions": [r[0] for r in a.execute("SELECT extname FROM pg_extension ORDER BY 1")],
        "schema_spike12": a.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'spike12'").fetchone() is not None,
        "role_rta_spike_reader": a.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = 'rta_spike_reader'").fetchone() is not None,
    }
    if out["preexisting"]["schema_spike12"] or out["preexisting"]["role_rta_spike_reader"]:
        raise SystemExit("spike12 schema or rta_spike_reader role already exists; refusing to probe.")
    out["role"] = dict(zip(("rolname", "rolsuper", "rolcreaterole", "rolcreatedb"), a.execute(
        "SELECT rolname, rolsuper, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = current_user"
    ).fetchone()))
    installed, ddl = {}, {}

    def step(name: str, sql: str, sink: dict) -> None:
        try:
            with a.transaction():  # savepoint
                a.execute(sql)
            sink[name] = "ok"
        except psycopg.Error as exc:
            sink[name] = f"error: SQLSTATE {exc.sqlstate}"  # no server text, which could name the host

    with a.transaction(force_rollback=True):
        for e in ("vector", "pg_trgm"):
            if e not in avail:
                installed[e] = "not available"
            elif e in out["preexisting"]["extensions"]:
                installed[e] = "already installed"
            else:
                step(e, f'CREATE EXTENSION "{e}"', installed)
        for name, sql in [
            ("create_schema", "CREATE SCHEMA spike12"),
            ("jsonb_table", "CREATE TABLE spike12.features (id bigserial primary key, "
                            "customer text not null, ts timestamptz not null default now(), doc jsonb not null)"),
            ("gin_index", "CREATE INDEX features_doc_gin ON spike12.features USING gin (doc)"),
            ("partial_index", "CREATE INDEX features_risky ON spike12.features (customer, ts) "
                              "WHERE (doc->>'risk')::numeric > 0.7"),
            ("insert_query", "INSERT INTO spike12.features (customer, doc) VALUES "
                             "('C-1', '{\"risk\": 0.9, \"kind\": \"device\"}'), ('C-2', '{\"risk\": 0.1}')"),
            ("create_role", "CREATE ROLE rta_spike_reader NOLOGIN"),
            ("grant_select", "GRANT USAGE ON SCHEMA spike12 TO rta_spike_reader; "
                             "GRANT SELECT ON ALL TABLES IN SCHEMA spike12 TO rta_spike_reader"),
        ]:
            step(name, sql, ddl)
        if ddl.get("insert_query") == "ok":
            out["jsonb_query"] = a.execute("SELECT customer FROM spike12.features "
                                           "WHERE doc @> '{\"kind\": \"device\"}' LIMIT 1").fetchone()
    out["extension_install"] = installed
    out["ddl"] = ddl
    out["rolled_back"] = (a.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'spike12'").fetchone() is None
                          and a.execute("SELECT 1 FROM pg_roles WHERE rolname = 'rta_spike_reader'").fetchone() is None
                          and [r[0] for r in a.execute("SELECT extname FROM pg_extension ORDER BY 1")]
                          == out["preexisting"]["extensions"])
    out["settings"] = {k: a.execute(f"show {k}").fetchone()[0]
                       for k in ("max_connections", "statement_timeout", "idle_in_transaction_session_timeout",
                                 "TimeZone", "shared_buffers", "work_mem")}
    out["databases"] = [r[0] for r in a.execute("SELECT datname FROM pg_database WHERE NOT datistemplate")]
    a.close(); b.close()
    dump("12_amp_features", out)
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
