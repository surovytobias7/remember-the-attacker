# The event store

The event store keeps the raw facts in PostgreSQL: the generated worlds that detectors read
(the day-0 account snapshot and the event stream), and the results of detection runs (cases,
decisions, learned patterns), which `rta run --store postgres` writes while it answers the
detector's exact joins from here ([below](#detection-runs)). Meko holds what SQL cannot: behaviour-level memory shared between
agents. Exact-entity questions belong here instead. Examples: which other accounts used this
device, address, payee or caller number? They are exact, cheap and spend no Meko quota (see section "Architecture keeps exact joins in SQL and semantic recall in Meko"
of the [research report](research/reports/Meko%20výskum%20Remember%20the%20Attacker.md)).

The SQL is plain PostgreSQL, so the same schema runs in three places:

| Where | Used for | How |
|---|---|---|
| Local PostgreSQL 16 | development | `scripts/dev_postgres.py` (no Docker, no installer) |
| CI service container (`postgres:16`) | the store tests on every push | `.github/workflows/ci.yml`, job `store` |
| Meko AMP | the load benchmark of 11 Dec 2026 ([below](#tests-and-the-gate)); no detection run yet | `RTA_DATABASE=amp`, decision 2 of the research report |

## Tables

All tables live in one schema (`RTA_DATABASE_SCHEMA`, default `rta`). `schema_version` records
the applied migrations ([`rta/store/migrations/`](../rta/store/migrations/)).

| Table | Content |
|---|---|
| `worlds` | One generated world: seed, generator version, start, length, SHA-256 of both detector files |
| `accounts` | Day-0 snapshot: home country and city, second factor, phone and email hashes |
| `devices`, `payees` | Devices and payees each account had on day 0 |
| `events` | The event stream: the common envelope as columns, the channel's fields as `payload` (JSONB) |
| `runs` | One detection run: an evaluation arm over one world, with its Meko mode and configuration |
| `cases`, `case_events` | Activity the prefilter escalated, grouped per account, and the events in each case |
| `decisions` | `allow`, `step_up`, `hold` or `block` for an event, with risk score, rationale and evidence |
| `pattern_registry` | Learned patterns: candidate, confirmed or revoked; revoked ones stay for the trace |

One more table, `shared_identifiers`, is opt-in: there a detector leaves the identifiers of confirmed attacks for other
detectors, signed and hashed ([how, and what it gives](shared-identifiers.md)).

Deleting a world deletes everything derived from it. Constraints keep results consistent: a
closed case has a closing time, a revoked pattern a revocation time, and only a step-up names a
step-up method. Cases, case events and decisions carry their run's `world_id`, and foreign keys
tie every event they name to an event of that world; a case's trigger event must also belong to
the case's account. Times in events and results are world (simulated) time.

## Ground truth stays out

`labels.jsonl` and `campaigns.json` are never opened. The loader checks every row against the
published shape before it connects. The envelope and each channel's payload must have exactly
the published fields with the published types (`PAYLOADS` in
[`rta/store/loader.py`](../rta/store/loader.py)), so a ground-truth field (`is_attack`,
`campaign_id`, `analyst_confirmed`, ...), a nested object or a stray field is refused wherever it
appears, and no table has a column for one. Error messages count unexpected fields instead of
naming them and never repeat an input value. Each data file is read once: the bytes that are
hashed are the bytes that are parsed, and both must match the SHA-256 digests in
`manifest.json`, so a world in the store is exactly the world the generator wrote. The checked
rows are kept as immutable tuples (payloads as JSON text), so changing the dictionaries that
`accounts` or `events` hand out cannot change what is loaded, and the loader checks every
payload against `PAYLOADS` once more right before it writes, whatever built the rows, and writes
the values it checked rather than the text it read. Numbers must fit a double exactly (at most
2**53 in magnitude, compared exactly on the decimal value before it is rounded), seeds must fit
the `bigint` column (0 to 2**63 - 1) and an event's `asn` must be null or fit the `integer`
column (0 to 2**31 - 1; a boolean is not a number). Every string must be storable as PostgreSQL
text: valid UTF-8 (no lone surrogate such as `"\ud800"`) without a NUL character (`"\u0000"`); a string
that is not is refused before anything is written, and its value is never repeated. A world
loads in one transaction: all of it or none.

## Features without look-ahead

[`rta/store/queries.py`](../rta/store/queries.py) computes features *as of* an event:

- `account_windows`: for every event, the account's events and failed logins in the hour
  before, logins, transfer volume and added payees in the 24 hours before, credential changes
  in the 7 days before, and whether the event's device was registered on day 0. Windows count
  only strictly earlier timestamps, so an event never sees itself, the future, or another event
  of the same second. A cut-off (`until`) therefore never changes a value, and a test checks
  every value against a plain Python implementation on a 2,000-event world.
- `sightings`: the accounts that used a device, address, payee or caller number before a point
  in time, including day-0 devices and payees (a shared family laptop is registered to both
  accounts).
- `reuse_as_of`: the detector's cross-account joins for a batch of events in replay order: whether
  another account had the event's device (on day 0 or in an earlier event), added its payee
  earlier (`payee_add` only) or was the subject of a call from its caller number earlier.
  "Earlier" is replay order, timestamp then event id (`COLLATE "C"`, byte order, as Python
  sorts the ids in `rta/replay.py`), so unlike the windows an event sees earlier events of its own
  second, exactly as the detector's in-process dictionaries do; never itself or a later event.
- `indicator_hits`: for a batch of events, the identifiers (a device not on the account's day-0
  list, a payee, a caller number, a hosting IP) that a pattern the run confirmed before the event
  lists as an indicator in `pattern_registry`.

## Detection runs

`rta run --store postgres` ([`docs/detection.md`](detection.md#on-the-event-store---store-postgres),
[`rta/detect/store_backend.py`](../rta/detect/store_backend.py)) migrates the schema, loads the
world under `seed-<n>-<first 12 hex digits of the events' SHA-256>` (a no-op when it is there),
creates the run in `runs` under a staging id, records each confirmed pattern in
`pattern_registry` with its provenance as the analyst feed confirms it, answers the prefilter's
joins with the two queries above, and at the end, in one transaction, replaces the finished run
of the same id with the staged one and copies `cases`, `case_events` and `decisions`
([`rta/store/results.py`](../rta/store/results.py)). The stored run id carries the world's
digest (`seed-0-memory-patterns-rules.22f899f6a920`), so a run over another world never
replaces it, and a run that fails leaves the previous finished run as it was. Its decisions and traces
are byte-identical to the in-process run. No migration was needed: the provenance (who
confirmed, the feed item, signals, indicators, events) is in `pattern_registry.evidence`, the
integer score and the evidence ids in `decisions.evidence`. The run on Meko AMP is still to be
measured (the endpoint is down); local timings are in the detection docs.

**Which worlds.** A detection run on the store is one of the tuning worlds 0 and 1 or of the development
worlds 100-119 (`check_store_seed`), before any connection is made. The burned seed 2, the reported worlds
3-22 and v2's scenarios are refused, whatever the freeze record unlocks. `rta run --store postgres` takes the
tuning worlds, and `rta showcase --store postgres` the development worlds.

**Beside live Meko.** Only [the showcase](live-showcase.md) uses the store in a run on live Meko, and only when
asked with `--store postgres` ([`rta/detect/showcase_store.py`](../rta/detect/showcase_store.py)). Such a run is
paid for, so it does not end with its database: it is refused before the start without a ready one, and from a
failure in the middle on the in-process joins answer. `rta run` still fails when its database does.

**One connection** serves a run from its start to its end. It sends TCP keepalives after a minute of silence,
because a live run can go many minutes between two statements, and a dead connection is noticed within about
two minutes. Keepalive settings in `RTA_DATABASE_URL` win over these.

## Commands

```sh
uv run rta store migrate                     # create the schema or bring it up to date
uv run rta store load out/seed-0             # load a world (accounts and events only)
uv run rta store status                      # schema version and loaded worlds
uv run rta store bench --load out/seed-0     # the gate: load plus first window query under 1 s
uv run rta store bench seed-0                # window query over a loaded world (best of 3)
uv run rta store drop seed-0                 # delete a world and its runs
```

`bench --load` loads the directory under a temporary id and times the load and the first window
query in one span, inside a transaction that is always rolled back: nothing is deleted
afterwards, and an id that is already taken is refused, so worlds in the store are never touched.
Because nothing is committed, the timing excludes the commit (the WAL flush to disk) that a real
`rta store load` pays on top.
`load` keeps a world under `seed-<seed>` unless `--world-id` says otherwise. Loading the same
files again does nothing. Loading different files under an existing id needs `--replace`.
`load` and `bench --load` refuse a world of the burned seed 2, and of a reported seed (3-22) until
the tuning freeze record unlocks it, before reading any file but its manifest.

Errors are reported by category only ("could not connect", "authentication failed", an SQL
state). A driver message can name the host or the client address, and a URL can carry a
password, so none of them is printed, and the driver's own log messages are silenced. A world id
is checked before connecting and never repeated, since a mistyped argument could be a URL.

`RTA_DATABASE` picks the target: `url` (default, `RTA_DATABASE_URL`) or `amp` (`AMP_ADDRESS`,
`AMP_PASSWORD`, `AMP_SSLMODE` = `require`, `verify-ca` or `verify-full`). `AMP_ADDRESS` is one
`host:port`, with one DNS name or IP address (IPv6 in brackets): no host list and no socket path,
where libpq would not enforce TLS. `PGHOSTADDR` and `PGSERVICE` are refused for AMP, because
libpq would let them redirect the connection. The AMP entries are
only checked when `RTA_DATABASE=amp`, so an older entry in the secrets file does not block local
work.

## Local PostgreSQL

```sh
uv run --no-project --python 3.12 --with pgserver python scripts/dev_postgres.py start
```

This starts PostgreSQL 16 from the `pgserver` wheel, with data in `~/.rta/pgdata`, and prints a
URL for `RTA_DATABASE_URL` (or `RTA_TEST_DATABASE_URL` for the tests). `pgserver` has wheels for
Python 3.12 only, hence `--python 3.12` outside the project environment. On Windows the server
listens on a loopback TCP port (127.0.0.1); on Linux and macOS `pgserver` uses a Unix socket in
the data directory instead. Either way, use the URL the script prints. The server trusts local
connections without a password, like a default developer install: use it on a single-user
machine and for synthetic data only. `stop` stops it.

## Tests and the gate

`tests/test_store.py` needs no database (settings, file checks, migrations, error messages).
`tests/test_store_db.py`, `tests/test_detect_store_db.py` (the detector on the store) and
`tests/test_showcase_store_db.py` (the showcase on it) run when `RTA_TEST_DATABASE_URL` is set and names a server on this
machine (a numeric loopback address or a socket; the tests create and drop schemas, so they
skip a remote URL). The check follows libpq: a `hostaddr` (or `PGHOSTADDR`) must be a loopback
address, `PGHOST` counts when the URL names no host (a value the URL gives, even an empty one,
is never filled from the environment), a name such as `localhost` is refused because the resolver
decides where it points (use `127.0.0.1`), and a service (in the URL or `PGSERVICE`) is refused
because it could name any server. The checked host and address are then pinned in the URL every
test connection uses, set-up and teardown alike. The tests build their settings only from that URL
and a schema name, never from the environment or the secrets files, and each run uses a
throwaway schema that the same settings drop afterwards. CI
runs them against a `postgres:16` container and fails if any database test was skipped; it also
runs `rta run --seed 0 --store postgres` there.

Gate of build sub-problem 3: load 2,000 events and run the first window query in under a
second, timed in one span (`rta store bench --load` and `test_load_and_first_query_meet_the_gate`).
Three runs each, except the CI row (one run):

| Where | Events | Load (COPY) | First window query | Total |
|---|---|---|---|---|
| Local PostgreSQL 16.2 (pgserver, Windows laptop) | 2,000 synthetic | 253-310 ms | 62-70 ms | 324-372 ms |
| Local PostgreSQL 16.2 (pgserver, Windows laptop) | 1,952 (generator seed 0) | 416-589 ms | 69-162 ms | 485-700 ms |
| CI `postgres:16` (GitHub Actions, Ubuntu) | 2,000 synthetic | 61 ms | 20 ms | 81 ms |
| Meko AMP (0.5 vCPU writer, from a home connection) | 2,000 synthetic | 1,944-2,518 ms | 587-624 ms | 2,531-3,115 ms (gate fails) |
| Meko AMP (0.5 vCPU writer, from a home connection) | 2,063 (generator seed 0) | 1,997-2,640 ms | 583-627 ms | 2,587-3,268 ms (gate fails) |

The CI row is one `rta store bench --load` run (CI run for commit 4e35d9b); each CI run prints
its own timing in the `store` job log. The local load times vary with the laptop's load: the same code measured 60-112 ms in an
earlier session. The checks added for exact payloads and world-bound results cost about 15%
in a side-by-side run.

The AMP rows were measured on 2026-12-11 with `RTA_DATABASE=amp` in a scratch schema that was
dropped afterwards, three `rta store bench --load` runs per world, after
`spikes/meko/test_10_amp.py --recreate-endpoint` moved the endpoint to the current home address
(the endpoint only accepts the address it was created for). The gate fails on AMP from this
connection. A `select 1` round trip to AMP took 108 ms (median of 10), so the time is probably
mostly network round trips for the statements of one load rather than server work (not profiled
further). The other rows are not a like-for-like comparison: they were measured earlier, and
the CI row on an earlier version of the benchmark (the run at 4e35d9b timed a committed load,
before the payload checks were added and before the load and first query were timed inside one
transaction that is rolled back). They took 81 ms on CI and 324-700 ms on the laptop's local
server. The
1 s gate holds for those local and CI measurements; on AMP, a load costs about 2-2.6 s and the
first window query about 0.6 s. The seed-0 world had 2,063 events here, because the generator changed after the local
rows were measured (1,952 events).
