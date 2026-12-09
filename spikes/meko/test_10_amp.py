"""10 - AMP spike: can Meko's serverless Postgres (AMP) be the project's event store?

Steps (each is idempotent; re-running continues where the last run stopped):
  1. Read the account's AMP vCPU budget.
  2. Create a cluster with a public endpoint allow-listed to this machine's public IP (/32).
     The one-time `cloud_admin_password` goes straight into the secrets file, never to output.
  3. Read the endpoint address.
  4. Connect with psycopg (sslmode=require), create an `events` table, load 2,000 synthetic
     events, and time a few queries the detector will need.
  5. `--check`: reconnect only (for the next-day uptime check), no Meko calls.

Metered quota: none (amp_* tools are not metered). Uses the free-tier 0.5 vCPU budget.

Output: out/10_amp.json. The password, endpoint host and your IP are never written there.
"""
from __future__ import annotations

import json
import random
import sys
import time
from datetime import datetime, timedelta, timezone

import httpx
import psycopg

from meko_client import OUT, SECRETS_FILE, MekoMCP, _key, dump, load_state, p, require, run, save_state

CLUSTER_NAME = "rta-events-spike"
N_EVENTS = 2000


# ---------------------------------------------------------------- secrets file helpers
def _read_secrets() -> dict[str, str]:
    out = {}
    for line in SECRETS_FILE.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _write_secret(name: str, value: str) -> None:
    lines = [l for l in SECRETS_FILE.read_text(encoding="utf-8-sig").splitlines()
             if not l.startswith(f"{name}=")]
    lines.append(f"{name}={value}")
    SECRETS_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _public_ip() -> str:
    ip = httpx.get("https://ifconfig.me/ip", headers={"User-Agent": "curl/8"}, timeout=20).text.strip()
    parts = ip.split(".")
    if len(parts) != 4 or not all(x.isdigit() and 0 <= int(x) <= 255 for x in parts):
        raise SystemExit(f"Could not read a public IPv4 address (got {ip[:40]!r}).")
    return ip


# ---------------------------------------------------------------- Meko side
async def provision() -> None:
    st = load_state()
    dp = require(st, "dp_signals", "test_02_datapacks.py")
    cid = require(st, "conv_admin", "test_02_datapacks.py")
    out: dict = {}
    async with MekoMCP("rta-amp-spike") as m:
        base = {"datapack_id": dp, "conversation_id": cid}
        budget = await m.call("amp_core_budget", base)
        print("amp_core_budget:"); p(budget)
        out["budget_before"] = budget

        clusters = await m.call("amp_cluster_list", base)
        rows = clusters.get("clusters", clusters) if isinstance(clusters, dict) else clusters
        existing = [c for c in (rows or []) if isinstance(c, dict) and c.get("name") == CLUSTER_NAME]

        if existing:
            cluster = existing[0]
            print(f"Cluster {CLUSTER_NAME} already exists; reusing it.")
        else:
            ip = _public_ip()
            _write_secret("AMP_ALLOWED_IP", ip)
            print("Allow-listing this machine's public IP as /32 (stored in the secrets file).")
            t0 = time.perf_counter()
            cluster = await m.call("amp_cluster_create", {
                **base, "name": CLUSTER_NAME, "with_writer": True, "cpu": "0.5", "memory": "4Gi",
                "connectivity_mode": "ingress_external", "allowed_cidrs": [f"{ip}/32"]},
                raise_on_error=False)
            out["create_seconds"] = round(time.perf_counter() - t0, 1)
            pw = cluster.get("cloud_admin_password") if isinstance(cluster, dict) else None
            if pw:
                _write_secret("AMP_PASSWORD", pw)
                print("Saved the one-time cloud_admin_password to the secrets file.")
            safe = {k: v for k, v in cluster.items() if k != "cloud_admin_password"} \
                if isinstance(cluster, dict) else cluster
            print(f"amp_cluster_create ({out['create_seconds']} s):"); p(safe)
            out["create_response"] = safe
            if not isinstance(cluster, dict) or cluster.get("error"):
                dump("10_amp", out)
                raise SystemExit("amp_cluster_create failed; see out/10_amp.json. "
                                 "Check amp_cluster_list before retrying (a failed call may still create it).")

        cluster_id = cluster.get("cluster_id") or cluster.get("id")
        branch = cluster.get("default_branch") or {}
        branch_id = branch.get("branch_id") or cluster.get("default_branch_id")
        if not branch_id:
            branches = await m.call("amp_branch_list", {**base, "cluster_id": cluster_id})
            brows = branches.get("branches", branches) if isinstance(branches, dict) else branches
            branch_id = next(b.get("branch_id") or b.get("id") for b in brows if isinstance(b, dict))
        computes = await m.call("amp_compute_list", {**base, "cluster_id": cluster_id, "branch_id": branch_id})
        crow = computes.get("computes", computes.get("compute", computes)) if isinstance(computes, dict) else computes
        writer = next((c for c in (crow or []) if isinstance(c, dict)), {})
        address = writer.get("address") or ""
        save_state(amp_cluster_id=cluster_id, amp_branch_id=branch_id, amp_compute_id=writer.get("compute_id"))
        if address:
            _write_secret("AMP_ADDRESS", address)
        if writer.get("login_user"):
            _write_secret("AMP_USER", writer["login_user"])
        out["endpoint"] = {k: v for k, v in writer.items() if k not in ("address", "allowed_cidrs", "tailnet_address")}
        out["endpoint"]["address_present"] = bool(address)
        budget = await m.call("amp_core_budget", base)
        out["budget_after"] = budget
    dump("10_amp", out)
    print("Endpoint fields (address and allow-list hidden):"); p(out["endpoint"])


# ---------------------------------------------------------------- Postgres side
def _conninfo() -> dict:
    s = _read_secrets()
    if not s.get("AMP_ADDRESS") or not s.get("AMP_PASSWORD"):
        raise SystemExit("AMP_ADDRESS / AMP_PASSWORD missing from the secrets file; run without --check first.")
    addr = s["AMP_ADDRESS"].replace("postgresql://", "").split("/")[0]
    host, _, port = addr.rpartition(":") if ":" in addr else (addr, "", "5432")
    return {"host": host, "port": int(port or 5432), "dbname": "postgres", "sslmode": "require",
            "user": s.get("AMP_USER", "admin"), "password": s["AMP_PASSWORD"], "connect_timeout": 20}


def _connect() -> tuple[psycopg.Connection, float, str]:
    info = _conninfo()
    t0 = time.perf_counter()
    try:
        conn = psycopg.connect(**info)
    except psycopg.OperationalError as e:
        if info["user"] != "admin" or "password" not in str(e).lower():
            raise
        info["user"] = "cloud_admin"  # legacy endpoints (see meko-skills AMP workflow)
        conn = psycopg.connect(**info)
        _write_secret("AMP_USER", "cloud_admin")
    return conn, round((time.perf_counter() - t0) * 1000, 1), info["user"]


def _synthetic_events(n: int) -> list[tuple]:
    rng = random.Random(7)
    start = datetime(2027, 1, 1, tzinfo=timezone.utc)
    kinds = ["login", "device_seen", "password_reset", "email_change", "payee_added", "transfer", "support_call"]
    rows = []
    for i in range(n):
        cust = f"C-{1000 + rng.randrange(150)}"
        kind = rng.choices(kinds, weights=[40, 15, 5, 3, 7, 25, 5])[0]
        payload = {"device": f"fp-{rng.randrange(400):03x}", "amount_eur": round(rng.uniform(5, 5000), 2)
                   if kind == "transfer" else None}
        rows.append((f"ev-{i:05d}", cust, kind, start + timedelta(minutes=21 * i + rng.randrange(20)),
                     json.dumps(payload)))
    return rows


def exercise_db(check_only: bool) -> None:
    out = json.loads((OUT / "10_amp.json").read_text(encoding="utf-8")) \
        if (OUT / "10_amp.json").exists() else {}
    conn, connect_ms, user = _connect()
    res: dict = {"connect_ms": connect_ms, "login_user": user, "at": datetime.now(timezone.utc).isoformat()}
    with conn:
        res["server_version"] = conn.execute("show server_version").fetchone()[0]
        if not check_only:
            conn.execute("""create table if not exists events (
                event_id text primary key, customer_id text not null, kind text not null,
                ts timestamptz not null, payload jsonb not null)""")
            conn.execute("create index if not exists events_customer_ts on events (customer_id, ts)")
            conn.execute("truncate events")
            rows = _synthetic_events(N_EVENTS)
            t0 = time.perf_counter()
            with conn.cursor() as cur:
                with cur.copy("copy events (event_id, customer_id, kind, ts, payload) from stdin") as cp:
                    for r in rows:
                        cp.write_row(r)
            res["load_2000_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        timings = {}
        for name, sql in {
            "count": "select count(*) from events",
            "per_customer_window": """select customer_id, kind, ts,
                count(*) over (partition by customer_id order by ts
                               range between interval '30 minutes' preceding and current row) as burst
                from events where customer_id = 'C-1042' order by ts""",
            "reset_after_new_device_1h": """select a.customer_id, a.ts as device_ts, b.ts as reset_ts
                from events a join events b on a.customer_id = b.customer_id
                 and b.kind in ('password_reset','email_change')
                 and b.ts between a.ts and a.ts + interval '1 hour'
                where a.kind = 'device_seen' limit 50""",
        }.items():
            t0 = time.perf_counter()
            rows = conn.execute(sql).fetchall()
            timings[name] = {"ms": round((time.perf_counter() - t0) * 1000, 1), "rows": len(rows)}
        res["queries"] = timings
    out.setdefault("db_checks", []).append(res)
    dump("10_amp", out)
    p(res)


if __name__ == "__main__":
    check = "--check" in sys.argv
    _key()  # opt-in gate (RTA_SPIKES_LIVE=1) before any request
    if not check:
        run(provision())
    exercise_db(check_only=check)
