"""10 - AMP spike: can Meko's serverless Postgres (AMP) be the project's event store?

    RTA_SPIKES_LIVE=1 python test_10_amp.py           provision (once) + load + time queries
    RTA_SPIKES_LIVE=1 python test_10_amp.py --recreate-endpoint   after a home IP change: retire the
                                                      writer endpoint, create one for the current IP,
                                                      then run --check
    RTA_SPIKES_LIVE=1 python test_10_amp.py --check   reconnect only (uptime check): no Meko calls,
                                                      no database writes; appends one
                                                      entry to out/10_amp.json

Provisioning (idempotent; reuses the cluster if it exists):
  1. Read the account's AMP vCPU budget.
  2. Create a cluster with a public endpoint allow-listed to this machine's public IP (/32).
     The one-time `cloud_admin_password` goes straight into the secrets file.
  3. Find the default branch's read_write endpoint and store its address in the secrets file.
Load: create `spike.events` (its own schema, so a project table is never touched), load 2,000
synthetic events, time three detector-style queries.

Metered quota: none (amp_* tools are not metered). The writer uses 0.5 vCPU of the AMP core budget.

The password, endpoint host and your IP are kept only in the secrets file. Output files and
console lines carry an allow-list of safe fields; errors are reduced to codes.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import pathlib
import random
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

import httpx
import psycopg

from meko_client import OUT, SECRETS_FILE, MekoMCP, _key, _require_live, dump, load_state, p, require, run, \
    save_state

CLUSTER_NAME = "rta-events-spike"
N_EVENTS = 2000
SAFE_CLUSTER_KEYS = ("id", "cluster_id", "name", "created_at", "password_required")
SAFE_ENDPOINT_KEYS = ("id", "compute_id", "cluster_id", "branch_id", "role", "login_user", "resources",
                      "created_at", "connectivity_mode", "state", "status")
ADDRESS = re.compile(r"^[A-Za-z0-9.-]+:\d{1,5}$")


# ---------------------------------------------------------------- secrets file helpers
def _read_secrets() -> dict[str, str]:
    out = {}
    for line in SECRETS_FILE.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _write_secret(name: str, value: str | None) -> None:
    """Set (or with None, remove) one entry."""
    _write_secrets({name: value})


def _write_secrets(updates: dict[str, str | None]) -> None:
    """Set (or with None, remove) several entries in one atomic replacement of the file."""
    lines = [l for l in SECRETS_FILE.read_text(encoding="utf-8-sig").splitlines()
             if l.split("=", 1)[0].strip() not in updates]
    lines += [f"{name}={value}" for name, value in updates.items() if value is not None]
    fd, tmp = tempfile.mkstemp(dir=SECRETS_FILE.parent, prefix=".tmp-", text=True)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    try:
        os.replace(tmp, SECRETS_FILE)
    except OSError:
        # e.g. the file is open in an editor on Windows: keep the new copy where it can be found
        recovery = SECRETS_FILE.with_name(SECRETS_FILE.name + ".recovery")
        try:
            os.replace(tmp, recovery)
        except OSError:
            raise SystemExit(f"Could not update {SECRETS_FILE.name} or write a recovery copy. The updated "
                             f"secrets, including any new AMP password, are in {pathlib.Path(tmp).name} in "
                             f"the same folder; rename it to {SECRETS_FILE.name}.") from None
        raise SystemExit(f"Could not update {SECRETS_FILE.name} (is it open elsewhere?). The updated "
                         f"secrets, including any new AMP password, are in {recovery.name} next to it; "
                         "close the other program and rename that file back.") from None


async def _amp(m: MekoMCP, tool: str, args: dict) -> object:
    """Call an amp_* tool; on any failure exit with a fixed error code, never the raw message."""
    try:
        r = await m.call(tool, args, raise_on_error=False)
    except Exception:  # transport / protocol error; the ledger keeps a scrubbed note
        raise SystemExit(f"{tool} failed (transport error).") from None
    if not isinstance(r, (dict, list)) or (isinstance(r, dict) and r.get("error")):
        raise SystemExit(f"{tool} failed ({_error_code(r)}).")
    return r


def _public_ip() -> str:
    """Public IPv4 of this machine. api.ipify.org answers over IPv4 only; ifconfig.me may return an
    IPv6 address on dual-stack networks, so it is only the second choice. A non-200 answer is
    ignored even if its body looks like an address."""
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            r = httpx.get(url, headers={"User-Agent": "curl/8"}, timeout=20)
        except httpx.HTTPError:
            continue
        if r.status_code != 200:
            continue
        try:
            ip = ipaddress.IPv4Address(r.text.strip())
        except ValueError:
            continue
        if ip.is_global and not ip.is_multicast:
            return str(ip)
    raise SystemExit("Could not read a public IPv4 address (IPv6-only connection?). Nothing was changed. "
                     "Set it up manually; see meko-skills AMP workflow.")


def _pick(d: dict, keys: tuple) -> dict:
    return {k: d[k] for k in keys if k in d}


def _error_code(r) -> str:
    """A short machine code only (e.g. AMP_ERROR, NOT_FOUND); messages can carry hosts or IPs."""
    code = r.get("error") or r.get("code") if isinstance(r, dict) else None
    if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_]{1,60}", code):
        return code
    return "unrecognised error (see the scrubbed ledger note)"


def _rows(res, *keys) -> list[dict]:
    if isinstance(res, list):
        return [x for x in res if isinstance(x, dict)]
    if isinstance(res, dict):
        for k in keys:
            if isinstance(res.get(k), list):
                return [x for x in res[k] if isinstance(x, dict)]
    return []


# ---------------------------------------------------------------- Meko side
async def provision() -> None:
    st = load_state()
    dp = require(st, "dp_signals", "test_02_datapacks.py")
    cid = require(st, "conv_admin", "test_02_datapacks.py")
    out: dict = {}
    async with MekoMCP("rta-amp-spike") as m:
        base = {"datapack_id": dp, "conversation_id": cid}
        budget = await _amp(m, "amp_core_budget", base)
        print("amp_core_budget:"); p(budget)
        out["budget_before"] = budget

        clusters = await _amp(m, "amp_cluster_list", base)
        existing = [c for c in _rows(clusters, "clusters", "items") if c.get("name") == CLUSTER_NAME]

        if existing:
            cluster = existing[0]
            print(f"Cluster {CLUSTER_NAME} already exists; reusing it.")
            if not _read_secrets().get("AMP_PASSWORD"):
                raise SystemExit("The cluster exists but no AMP_PASSWORD is saved, and AMP shows the password "
                                 "only once. Delete the cluster (amp_cluster_delete) and run again, or reset the "
                                 "password from a session that is still logged in.")
        else:
            ip = _public_ip()
            _write_secret("AMP_ALLOWED_IP", ip)
            print("Allow-listing this machine's public IP as /32 (stored in the secrets file).")
            t0 = time.perf_counter()
            # raise_on_error=False: errors are reduced to a code below, never printed raw
            try:
                cluster = await m.call("amp_cluster_create", {
                    **base, "name": CLUSTER_NAME, "with_writer": True, "cpu": "0.5", "memory": "4Gi",
                    "connectivity_mode": "ingress_external", "allowed_cidrs": [f"{ip}/32"]},
                    raise_on_error=False)
            except Exception:
                raise SystemExit("amp_cluster_create failed (transport error). Check amp_cluster_list "
                                 "before retrying: a failed call may still have created the cluster.") from None
            out["create_seconds"] = round(time.perf_counter() - t0, 1)
            pw = cluster.get("cloud_admin_password") if isinstance(cluster, dict) else None
            if pw:
                _write_secret("AMP_PASSWORD", pw)
                print("Saved the one-time cloud_admin_password to the secrets file.")
            if not isinstance(cluster, dict) or cluster.get("error"):
                out["create_error"] = _error_code(cluster)
                dump("10_amp", out)
                raise SystemExit(f"amp_cluster_create failed ({out['create_error']}). Check amp_cluster_list "
                                 "before retrying: a failed call may still have created the cluster.")
            out["create_response"] = _pick(cluster, SAFE_CLUSTER_KEYS)
            print(f"amp_cluster_create ({out['create_seconds']} s):"); p(out["create_response"])

        cluster_id = cluster.get("cluster_id") or cluster.get("id")
        branch_id = (cluster.get("default_branch") or {}).get("branch_id") or cluster.get("default_branch_id")
        if not branch_id:
            branches = _rows(await _amp(m, "amp_branch_list", {**base, "cluster_id": cluster_id}),
                             "branches", "items")
            main = [b for b in branches if b.get("is_default") or b.get("name") == "main"]
            if len(main) != 1:
                raise SystemExit(f"Could not identify the default branch ({len(branches)} branches found).")
            branch_id = main[0].get("branch_id") or main[0].get("id")
        computes = _rows(await _amp(m, "amp_compute_list", {**base, "cluster_id": cluster_id,
                                                            "branch_id": branch_id}),
                         "computes", "compute", "items")
        writers = [c for c in computes if c.get("role") == "read_write"]
        if len(writers) != 1 or not writers[0].get("address"):
            _write_secret("AMP_ADDRESS", None)  # never leave a stale address behind
            raise SystemExit(f"Expected one read_write endpoint with an address on the default branch, "
                             f"found {len(writers)}.")
        writer = writers[0]
        _write_secret("AMP_ADDRESS", writer["address"])
        _write_secret("AMP_USER", writer.get("login_user") or "admin")
        save_state(amp_cluster_id=cluster_id, amp_branch_id=branch_id,
                   amp_compute_id=writer.get("compute_id") or writer.get("id"))
        out["endpoint"] = _pick(writer, SAFE_ENDPOINT_KEYS)
        out["endpoint"]["address_present"] = True
        out["budget_after"] = await _amp(m, "amp_core_budget", base)
    dump("10_amp", out)
    print("Endpoint (safe fields only):"); p(out["endpoint"])


async def _amp_try(m: MekoMCP, tool: str, args: dict) -> object | None:
    """Like _amp, but returns None on failure, for calls whose outcome is then checked by listing."""
    try:
        r = await m.call(tool, args, raise_on_error=False)
    except Exception:
        return None
    return None if not isinstance(r, (dict, list)) or (isinstance(r, dict) and r.get("error")) else r


def _compute_id(c: dict) -> str | None:
    cid = c.get("compute_id") or c.get("id")
    return cid if isinstance(cid, str) and cid else None


async def _writers(m: MekoMCP, base: dict) -> list[dict]:
    """The read_write endpoints, from a listing that is trusted only if every row is well formed:
    a malformed row could otherwise hide a writer and look like a confirmed deletion."""
    res = await _amp(m, "amp_compute_list", base)
    if isinstance(res, list):
        rows = res
    else:
        rows = next((res[k] for k in ("computes", "compute", "items") if isinstance(res.get(k), list)), None)
    if rows is None or not all(isinstance(c, dict) and isinstance(c.get("role"), str) and _compute_id(c)
                               for c in rows):
        raise SystemExit("amp_compute_list returned no well-formed endpoint list; stopping before any "
                         "further endpoint change (the local address stays removed if it already was).")
    return [c for c in rows if c["role"] == "read_write"]


def _forget_endpoint() -> None:
    """Drop the local endpoint settings before anything that may retire the endpoint."""
    _write_secret("AMP_ADDRESS", None)
    save_state(amp_compute_id=None)


def _verified(writer: dict, ip: str, expected_id: str | None, retired: frozenset = frozenset()) -> bool:
    """A writer may be published only if it has an address, is not a retired compute, and either
    is the expected compute or (with no expected id) positively shows this IP's allow-list. If the
    listing shows an allow-list at all, it must be exactly this IP."""
    if not writer.get("address") or _compute_id(writer) in retired:
        return False
    cidrs = writer.get("allowed_cidrs")  # a missing or null allow-list counts as "not shown"
    if cidrs is not None and cidrs != [f"{ip}/32"]:
        return False
    if expected_id is not None:
        return _compute_id(writer) == expected_id
    return cidrs is not None


def _publish_endpoint(writer: dict, ip: str) -> None:
    """Store the verified endpoint settings: the compute id first, then address, login and
    allow-listed IP in one atomic replacement, so the address never appears with stale fields."""
    save_state(amp_compute_id=_compute_id(writer), amp_pending_compute=None)
    _write_secrets({"AMP_ADDRESS": writer["address"], "AMP_USER": writer.get("login_user") or "admin",
                    "AMP_ALLOWED_IP": ip})


async def recreate_endpoint() -> None:
    """Recovery after a home IP change: the allow-list is fixed at creation, so retire the writer
    endpoint and create a new one for this machine's current public IP. The data lives on the
    branch, not the endpoint, and per the AMP docs a re-created writer keeps the original password.

    Safe to rerun after a partial failure: the live endpoint list is checked first, the local
    address is removed before any deletion, and the new settings are stored together only once
    the new endpoint is listed with an address. The output records safe fields only."""
    st = load_state()
    dp = require(st, "dp_signals", "test_02_datapacks.py")
    cid = require(st, "conv_admin", "test_02_datapacks.py")
    cluster_id = require(st, "amp_cluster_id", "test_10_amp.py")
    branch_id = require(st, "amp_branch_id", "test_10_amp.py")
    ip = _public_ip()
    out: dict = {"mode": "recreate_endpoint"}
    async with MekoMCP("rta-amp-spike") as m:
        base = {"datapack_id": dp, "conversation_id": cid, "cluster_id": cluster_id, "branch_id": branch_id}
        writers = await _writers(m, base)
        if len(writers) > 1:
            _forget_endpoint()
            raise SystemExit(f"Expected at most one read_write endpoint, found {len(writers)}. The local "
                             "address was removed; resolve this in the AMP console.")
        allowed = _read_secrets().get("AMP_ALLOWED_IP")
        pending = st.get("amp_pending_compute") if isinstance(st.get("amp_pending_compute"), dict) else {}
        if (writers and ip == allowed and isinstance(st.get("amp_compute_id"), str)
                and _verified(writers[0], ip, st["amp_compute_id"])):
            # This exact writer was published for this IP by an earlier run: keep it and just
            # republish its settings instead of recreating it.
            out["reconciled_existing"] = True
            writer = writers[0]
        elif (writers and pending.get("ip") == ip and isinstance(pending.get("id"), str)
              and _verified(writers[0], ip, pending["id"])):
            # An earlier run created this writer for this IP but stopped before its address was
            # listed: adopt it now instead of deleting it.
            out["reconciled_pending"] = True
            writer = writers[0]
        elif (len(writers) == 1 and pending.get("ip") == ip and _compute_id(writers[0]) == pending.get("id")
              and not writers[0].get("address")
              and writers[0].get("allowed_cidrs") in (None, [f"{ip}/32"])):
            # The writer an earlier run created for this IP is still starting: keep it.
            raise SystemExit("The endpoint created by an earlier run is still starting (no address yet). "
                             "Nothing was changed; rerun --recreate-endpoint in a few minutes. If it still has no "
                             "address after about 15 minutes, check it in the AMP console.")
        else:
            _forget_endpoint()  # never leave a stale address behind, whatever happens next
            retired = frozenset(x for x in ([_compute_id(w) for w in writers] + [st.get("amp_compute_id")])
                                if isinstance(x, str))
            if writers:
                t0 = time.perf_counter()
                deleted = await _amp_try(m, "amp_compute_delete", {**base, "compute_id": _compute_id(writers[0])})
                out["delete_seconds"] = round(time.perf_counter() - t0, 1)
                if await _writers(m, base):  # the delete outcome is checked against a fresh list
                    raise SystemExit("The old endpoint is still listed after amp_compute_delete"
                                     f"{'' if deleted else ' (the call failed)'}; rerun later.")
            t0 = time.perf_counter()
            created = await _amp_try(m, "amp_compute_create", {
                **base, "role": "read_write", "cpu": "0.5", "memory": "4Gi",
                "connectivity_mode": "ingress_external", "allowed_cidrs": [f"{ip}/32"]})
            out["create_seconds"] = round(time.perf_counter() - t0, 1)
            # the create response's id (compute_id or id; recorded AMP endpoints carry `id`), when it
            # has one, pins which listed writer is ours; remember it so a rerun adopts, not deletes, it
            new_id = _compute_id(created) if isinstance(created, dict) else None
            if new_id is not None:
                save_state(amp_pending_compute={"id": new_id, "ip": ip})
            writers = []
            for _ in range(6):  # the address can appear shortly after creation
                writers = await _writers(m, base)
                if len(writers) == 1 and _verified(writers[0], ip, new_id, retired):
                    break
                await asyncio.sleep(10)
            if len(writers) != 1 or not _verified(writers[0], ip, new_id, retired):
                wrong_list = any(_compute_id(w) == new_id and w.get("allowed_cidrs") is not None
                                 and w["allowed_cidrs"] != [f"{ip}/32"] for w in writers)
                if wrong_list:  # the new writer shows another allow-list: a rerun must not adopt it
                    save_state(amp_pending_compute=None)
                    new_id = None
                # A rerun can adopt the new writer only if the listing shows it under the id the
                # create call returned and no other writer is listed; otherwise a rerun stops or deletes it.
                listed = new_id is not None and len(writers) == 1 and _compute_id(writers[0]) == new_id
                raise SystemExit(f"amp_compute_create {'returned' if created else 'failed'}, and "
                                 f"{len(writers)} read_write endpoint(s) are listed, none verified as the new "
                                 "endpoint for this IP (an address, not a retired compute, and a matching "
                                 "id or a listed allow-list for this IP). No endpoint settings were saved. "
                                 + ("Rerun --recreate-endpoint in a few minutes from the same public IP: it keeps "
                                    "the new endpoint while it starts and adopts it once its address is listed." if listed else
                                    "Check the endpoint in the AMP console before rerunning: a rerun would "
                                    "delete it and create another."))
            writer = writers[0]
        _publish_endpoint(writer, ip)
        out["endpoint"] = _pick(writer, SAFE_ENDPOINT_KEYS)
        budget = await _amp_try(m, "amp_core_budget", {"datapack_id": dp, "conversation_id": cid})
        out["budget_after"] = budget if budget is not None else {"unavailable": True}
    path = OUT / "10_amp.json"
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    saved.setdefault("endpoint_recreations", []).append(
        {**out, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    dump("10_amp", saved)
    print("Endpoint (safe fields only):"); p(out["endpoint"])


# ---------------------------------------------------------------- Postgres side
def _conninfo() -> dict:
    s = _read_secrets()
    if not s.get("AMP_ADDRESS") or not s.get("AMP_PASSWORD"):
        raise SystemExit("AMP_ADDRESS / AMP_PASSWORD missing from the secrets file; run without --check first.")
    if not ADDRESS.match(s["AMP_ADDRESS"]):
        raise SystemExit("AMP_ADDRESS in the secrets file is not in the expected host:port form.")
    host, port = s["AMP_ADDRESS"].rsplit(":", 1)
    if not 1 <= int(port) <= 65535:
        raise SystemExit("AMP_ADDRESS has an invalid port.")
    # The AMP certificate does not verify against the system CAs (tested 2026-12-09), so the
    # default is sslmode=require: encrypted, but the server's identity is not checked. Set
    # AMP_SSLMODE=verify-full and AMP_SSLROOTCERT=<CA file> once Meko publishes its CA.
    tls = {"sslmode": s.get("AMP_SSLMODE") or os.environ.get("AMP_SSLMODE") or "require"}
    if root := s.get("AMP_SSLROOTCERT") or os.environ.get("AMP_SSLROOTCERT"):
        tls["sslrootcert"] = root
    return {"host": host, "port": int(port), "dbname": "postgres", **tls,
            "user": s.get("AMP_USER") or "admin", "password": s["AMP_PASSWORD"], "connect_timeout": 20}


def _resolve_public(host: str) -> str | None:
    """Look the host up with nslookup against a public resolver (1.1.1.1, then 8.8.8.8).

    A new AMP endpoint's DNS record appears a few minutes after creation, and Windows caches
    the earlier "does not exist" answer for up to 15 minutes; flushing that cache needs admin.
    (DNS-over-HTTPS was blocked on the developer's network, so plain DNS is used.)
    """
    for server in ("1.1.1.1", "8.8.8.8"):
        try:
            text = subprocess.run(["nslookup", host, server], capture_output=True, text=True,
                                  timeout=15).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        # nslookup prints the resolver first (two lines, labels vary by Windows language)
        answer = " ".join(text.splitlines()[2:])
        ips = [ip for ip in re.findall(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", answer)
               if ip != server]
        if ips:
            return ips[0]
    return None


def _try_connect(info: dict, note: dict, persist: bool) -> psycopg.Connection:
    try:
        return psycopg.connect(**info)
    except psycopg.OperationalError as e:
        msg = str(e).lower()
        # The local resolver may still cache NXDOMAIN: connect by IP, keep `host` for TLS.
        if "resolve host" in msg and "hostaddr" not in info and (addr := _resolve_public(info["host"])):
            info["hostaddr"] = addr
            note["resolved_via"] = "public-dns-nslookup"
            return _try_connect(info, note, persist)
        # Legacy endpoints log in as cloud_admin (see meko-skills AMP workflow).
        if info["user"] == "admin" and ("password authentication failed" in msg or "does not exist" in msg):
            info["user"] = "cloud_admin"
            conn = _try_connect(info, note, persist)
            note["login_fallback"] = "cloud_admin"
            if persist:
                _write_secret("AMP_USER", "cloud_admin")
            return conn
        raise


def _connect_error_category(e: psycopg.Error) -> str:
    """A fixed category (plus SQLSTATE when the server sent one); the raw message is never shown,
    because it can carry the host, an IP or connection parameters."""
    msg = str(e).lower()
    if getattr(e, "sqlstate", None):
        return f"SQLSTATE {e.sqlstate}"
    for needle, category in (("resolve host", "dns"), ("timeout expired", "timeout"),
                             ("timed out", "timeout"), ("connection refused", "refused"),
                             ("password authentication failed", "authentication"),
                             ("ssl", "tls"), ("no pg_hba.conf entry", "not allow-listed")):
        if needle in msg:
            return category
    return "unrecognised connection error"


def _connect(persist: bool, attempts: int = 6, wait_s: int = 30) -> tuple[psycopg.Connection, float, str, dict]:
    """Connect, retrying while a new endpoint's DNS record is still being published."""
    for attempt in range(1, attempts + 1):
        info = _conninfo()
        note: dict = {}
        t0 = time.perf_counter()
        try:
            conn = _try_connect(info, note, persist)
            if attempt > 1:
                note["connect_attempts"] = attempt
            return conn, round((time.perf_counter() - t0) * 1000, 1), info["user"], note
        except psycopg.OperationalError as e:
            category = _connect_error_category(e)
            if category == "dns" and attempt < attempts:
                print(f"DNS not ready (attempt {attempt}/{attempts}); retrying in {wait_s} s.")
                time.sleep(wait_s)
                continue
            raise SystemExit(f"Could not connect to the AMP endpoint ({category}).") from None
    raise SystemExit("Could not connect to the AMP endpoint.")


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


def _timed(conn, sql: str) -> tuple[list, float]:
    t0 = time.perf_counter()
    rows = conn.execute(sql).fetchall()
    return rows, round((time.perf_counter() - t0) * 1000, 1)


def exercise_db(check_only: bool) -> None:
    path = OUT / "10_amp.json"
    out = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    conn, connect_ms, user, note = _connect(persist=not check_only)
    res: dict = {"mode": "check" if check_only else "load", "connect_ms": connect_ms, "login_user": user,
                 "at": datetime.now(timezone.utc).isoformat(), **note}
    try:
        _exercise(conn, res, check_only)
    except psycopg.Error as e:
        raise SystemExit(f"AMP query failed ({_connect_error_category(e)}).") from None
    out.setdefault("db_checks", []).append(res)
    dump("10_amp", out)
    p(res)


def _exercise(conn: psycopg.Connection, res: dict, check_only: bool) -> None:
    with conn:
        res["server_version"] = conn.execute("show server_version").fetchone()[0]
        if check_only:
            # independent of the benchmark schema: works even if the load never happened
            exists = conn.execute("select to_regclass('spike.events') is not null").fetchone()[0]
            res["events_rows"] = conn.execute("select count(*) from spike.events").fetchone()[0] if exists else None
        else:
            conn.execute("create schema if not exists spike")
            conn.execute("""create table if not exists spike.events (
                event_id text primary key, customer_id text not null, kind text not null,
                ts timestamptz not null, payload jsonb not null)""")
            conn.execute("create index if not exists events_customer_ts on spike.events (customer_id, ts)")
            conn.execute("truncate spike.events")
            t0 = time.perf_counter()
            with conn.cursor() as cur:
                with cur.copy("copy spike.events (event_id, customer_id, kind, ts, payload) from stdin") as cp:
                    for r in _synthetic_events(N_EVENTS):
                        cp.write_row(r)
            res["load_2000_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            rows, ms = _timed(conn, "select count(*) from spike.events")
            res["queries"] = {"count": {"ms": ms, "value": rows[0][0]}}
            rows, ms = _timed(conn, """select customer_id, kind, ts,
                count(*) over (partition by customer_id order by ts
                               range between interval '30 minutes' preceding and current row) as burst
                from spike.events where customer_id = 'C-1042' order by ts""")
            res["queries"]["per_customer_window"] = {"ms": ms, "rows": len(rows)}
            rows, ms = _timed(conn, """select a.customer_id, b.kind, a.ts as device_ts, b.ts as change_ts
                from spike.events a join spike.events b on a.customer_id = b.customer_id
                 and b.kind in ('password_reset','email_change')
                 and b.ts between a.ts and a.ts + interval '1 hour'
                where a.kind = 'device_seen' limit 50""")
            # a device *sighting* followed by a credential change (the spike does not model first-seen)
            res["queries"]["reset_or_email_change_after_device_sighting_1h"] = {
                "ms": ms, "rows": len(rows), "kinds": sorted({r[1] for r in rows})}


if __name__ == "__main__":
    args = sys.argv[1:]
    if args not in ([], ["--check"], ["--recreate-endpoint"]):
        raise SystemExit("Usage: test_10_amp.py [--check | --recreate-endpoint]")
    check = args == ["--check"]
    _require_live()  # opt-in gate (RTA_SPIKES_LIVE=1) before any request
    if args == ["--recreate-endpoint"]:  # after a home IP change; then verify with a read-only check
        _key()
        run(recreate_endpoint())
        exercise_db(check_only=True)
    else:
        if not check:
            _key()  # provisioning talks to Meko; --check only needs the database credentials
            run(provision())
        exercise_db(check_only=check)
