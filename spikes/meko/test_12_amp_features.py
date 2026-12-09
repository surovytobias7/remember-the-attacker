"""12 - AMP Postgres features the build plan depends on. No Meko calls, no quota.

Checks on the existing AMP endpoint (from test_10):
  - LISTEN/NOTIFY between two connections (event-driven agents instead of polling)
  - available and installable extensions (pgvector, pg_trgm, pgcrypto, ...)
  - role privileges: can admin create a schema, a role and a table?
  - JSONB + GIN index and a partial index (feature tables)
  - server settings that matter for the app (max_connections, statement_timeout, timezone)

Run: RTA_SPIKES_LIVE=1 python test_12_amp_features.py
"""
from __future__ import annotations

import json
import time

import psycopg

from meko_client import _require_live, dump
from test_10_amp import _connect

WANTED_EXT = ["vector", "pg_trgm", "pgcrypto", "btree_gin", "pg_stat_statements", "postgis", "uuid-ossp"]


def main() -> None:
    _require_live()
    out: dict = {}
    a, connect_ms, user, _ = _connect(persist=False)
    b, _, _, _ = _connect(persist=False)
    a.autocommit = b.autocommit = True
    out["connect_ms"] = connect_ms
    out["server_version"] = a.execute("show server_version").fetchone()[0]

    # LISTEN/NOTIFY across two sessions
    a.execute("LISTEN rta_spike")
    t0 = time.perf_counter()
    b.execute("SELECT pg_notify('rta_spike', 'case:C-3007')")
    got = None
    for n in a.notifies(timeout=10, stop_after=1):
        got = {"channel": n.channel, "payload": n.payload,
               "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
    out["listen_notify"] = got or {"received": False}
    a.execute("UNLISTEN *")

    # extensions
    avail = dict(a.execute("SELECT name, default_version FROM pg_available_extensions").fetchall())
    out["extensions_available"] = {e: avail.get(e) for e in WANTED_EXT}
    out["extensions_available_count"] = len(avail)
    out["extensions_available_names"] = sorted(avail)
    installed = {}
    for e in ("vector", "pg_trgm"):
        if e not in avail:
            installed[e] = "not available"
            continue
        try:
            a.execute(f'CREATE EXTENSION IF NOT EXISTS "{e}"')
            installed[e] = "ok"
        except psycopg.Error as exc:
            installed[e] = f"error: {str(exc).splitlines()[0][:160]}"
    out["extension_install"] = installed

    # privileges and DDL
    out["role"] = dict(zip(("rolname", "rolsuper", "rolcreaterole", "rolcreatedb"), a.execute(
        "SELECT rolname, rolsuper, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = current_user"
    ).fetchone()))
    ddl = {}
    for name, sql in [
        ("create_schema", "CREATE SCHEMA IF NOT EXISTS spike12"),
        ("jsonb_table", "CREATE TABLE IF NOT EXISTS spike12.features (id bigserial primary key, "
                        "customer text not null, ts timestamptz not null default now(), doc jsonb not null)"),
        ("gin_index", "CREATE INDEX IF NOT EXISTS features_doc_gin ON spike12.features USING gin (doc)"),
        ("partial_index", "CREATE INDEX IF NOT EXISTS features_risky ON spike12.features (customer, ts) "
                          "WHERE (doc->>'risk')::numeric > 0.7"),
        ("insert_query", "INSERT INTO spike12.features (customer, doc) VALUES "
                         "('C-1', '{\"risk\": 0.9, \"kind\": \"device\"}'), ('C-2', '{\"risk\": 0.1}')"),
        ("create_role", "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rta_spike_reader') "
                        "THEN CREATE ROLE rta_spike_reader NOLOGIN; END IF; END $$"),
        ("grant_select", "GRANT USAGE ON SCHEMA spike12 TO rta_spike_reader; "
                         "GRANT SELECT ON ALL TABLES IN SCHEMA spike12 TO rta_spike_reader"),
    ]:
        try:
            a.execute(sql)
            ddl[name] = "ok"
        except psycopg.Error as exc:
            ddl[name] = f"error: {str(exc).splitlines()[0][:160]}"
    if "vector" in installed and installed["vector"] == "ok":
        try:
            a.execute("CREATE TABLE IF NOT EXISTS spike12.emb (id int primary key, v vector(3))")
            a.execute("INSERT INTO spike12.emb VALUES (1,'[1,0,0]'),(2,'[0,1,0]') ON CONFLICT DO NOTHING")
            ddl["vector_knn"] = a.execute("SELECT id FROM spike12.emb ORDER BY v <=> '[0.9,0.1,0]' LIMIT 1"
                                          ).fetchone()[0]
        except psycopg.Error as exc:
            ddl["vector_knn"] = f"error: {str(exc).splitlines()[0][:160]}"
    out["ddl"] = ddl
    out["jsonb_query"] = a.execute("SELECT customer FROM spike12.features WHERE doc @> '{\"kind\": \"device\"}' "
                                   "LIMIT 1").fetchone()
    # clean up so the cluster only holds the spike.events table from test_10
    a.execute("DROP SCHEMA spike12 CASCADE")
    a.execute("DROP ROLE IF EXISTS rta_spike_reader")
    for e, status in installed.items():
        if status == "ok":
            a.execute(f'DROP EXTENSION IF EXISTS "{e}"')
    out["settings"] = {k: a.execute(f"show {k}").fetchone()[0]
                       for k in ("max_connections", "statement_timeout", "idle_in_transaction_session_timeout",
                                 "TimeZone", "shared_buffers", "work_mem")}
    out["databases"] = [r[0] for r in a.execute("SELECT datname FROM pg_database WHERE NOT datistemplate")]
    a.close(); b.close()
    dump("12_amp_features", out)
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
