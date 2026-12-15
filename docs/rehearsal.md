# Rehearsal of the first live session

`tests/test_live_day_rehearsal.py` runs the owner's first live session end to end on FakeMeko, in
the order of [`docs/tuning-freeze.md`](tuning-freeze.md) ("In order", steps 4, 6 and 7) and
[`docs/live-tuning.md`](live-tuning.md) ("Order of the runs"). It calls the real `rta` commands and
checks that each command's output is exactly what the next one accepts. It runs twice, once for
each answer to whether Meko meters the poll tools (L8; the live runs use the first):

- **unmetered** (`RTA_MEKO_METER_DATAPACK_DESCRIBE=false`, `RTA_MEKO_METER_MEMORY_GET_ALL=false`):
  the tuning runs poll (S = 2 at these costs) and the settle-time assumption holds;
- **metered** (the ledger's default): the poll budget leaves S = 0, so no tuning run polls,
  nothing is measured and the assumption fails. The settle time is then the first wait
  (600 s), and the replication waits 20 minutes. The freeze record still has to be valid.

Both runs are offline. Every live run is a dry run, the agents are the rules agents, and a virtual
clock skips the waits. The test moves the clock to 15 Dec 2026 whatever the real date, since no
poll is sent from 31 Dec 2026 23:50 UTC (L13). The test makes no Meko or model call, spends no quota and builds no seed
2-22. Together the two runs take about 40 seconds.

## The commands

`<day>` is one folder for the whole session. In the dry run, the ledger and the logs sit under
`<day>/live-dry-run/`. On live Meko they sit next to `RTA_LEDGER_FILE`. `COSTS` stands for the four
`--cost` options. Before step 1 is measured, they hold the plan's FakeMeko estimate:
`--cost turns=272 --cost memory_search=275 --cost context_search=273 --cost memory_add=275`.

```sh
# (a) M from a development world (L5): the measurement, without the waits.
rta run --seed 100 --memory patterns --live-dry-run --out <day> --measure-searchable COSTS

# (b) The live tuning runs of arm C, world 0 then world 1. Read `rta usage` (and on live Meko the
#     portal) just before and just after each world: the increase is the world's reading for (d).
rta usage
rta run --seed 0 --memory patterns --live-dry-run --out <day> COSTS
rta usage
rta run --seed 1 --memory patterns --live-dry-run --out <day> COSTS
rta usage

# (c) What the freeze reads from the logs (L3, L5, L6, L11, L12).
rta searchable --final --ledger <day>/live-dry-run/ledger.jsonl --out searchable.json

# (d) The budget, from readings built from (b) and (c) (docs/budget.md).
rta budget plan readings.json --out budget.json

# (e) The freeze record (docs/freeze-record.md), assembled by hand or by a script and checked
#     before the record-only PR. The test validates its copy with rta.freeze.load_record(path) and
#     never installs it.

# (f) Before a live world: the reconciliation. When it says the world may start, the last line it
#     prints holds the --cost and --portal options for that world's rta run.
rta budget reconcile --budget budget.json --ledger <day>/live-dry-run/ledger.jsonl \
  --portal turns=12 --portal memory_search=40 --portal context_search=40 --portal memory_add=60 \
  --at 2027-01-03T09:00:00Z --out reconcile.json
rta run --seed 101 --memory patterns --live-dry-run --out <day> --cutoff <τ(C, live)> <printed options>

# (g) FakeMeko's agreement with the live tuning run of world 0, read at each run's own cutoff.
rta run --seed 0 --memory patterns --out fake
rta agreement --fake fake/seed-0-memory-patterns-rules --live <day>/<run id of world 0 in (b)> \
  --seed 0 --agents rules --tau-fake <its cutoff> --tau-live <its cutoff> --stand-in
```

On live Meko, `--live-dry-run` becomes `--live-confirm` with the four `--portal` options read just
before each world ([`docs/live-runs.md`](live-runs.md)). `rta searchable` without `--ledger` reads
`RTA_LEDGER_FILE`. In the test, the dry run's ledger stands in for it, and both give the same
answer. A live run with model agents adds `--agents model`. Then `rta agreement` needs no
`--agents`, and without `--stand-in` it takes the real live run.

## How the outputs feed the next step

| Input | From |
|---|---|
| (d) `start`, `end_date` | the owner's choice in the named month (the test: 2027-01-01T00:00:00Z and 2027-01-10T23:59:00Z) |
| (d) `used_at_freeze` | the ledger's and the portal's counts in January 2027 at the freeze (0 before January) |
| (d) `settle` | (c) `settle`, unchanged |
| (d) `tuning."0"`, `tuning."1"`: `ledger` per bucket | (b) the `rta usage` increase over that world |
| (d) `polls_ledger` per bucket | (c) `polls_ledger[<run id of that world>]` (missing bucket: 0) |
| (d) `portal`, `polls_portal` | the portal's increase over the world, and the polls of tools the portal meters (L8). The test uses the ledger's numbers, as FakeMeko's portal would count the same calls |
| (d) `time` | the owner's measurements. The test invents them, since rules agents make no model call. It sets `settle_waits` to the world's case updates, as `docs/budget-example.toml` does |
| (e) `costs`, `allocation`, `budget`, `n_live`, `named_month`, `end_date`, `live_replication`, `live_world_hours` | (d) `freeze_record`, unchanged |
| (e) `settle` | (c) `settle`, plus `tuning.longest_seconds` and `tuning.last_wait_seconds`, unchanged (fractions kept) |
| (e) `poll.S`, `poll.M` | (c) `frozen.s`, `frozen.m` |
| (e) `poll.worst_case_per_bucket` | the first tuning run's `live.json`, `searchable.worst_case` (`rta searchable` does not show it) |
| (e) `poll.writes_measured`, `poll.turns_measured` | (c) `tuning.measured`, summed over the runs (both datapacks for writes) |
| (e) `poll.portal_meters` | item L8: per poll tool, whether Meko meters it, from the isolated test or, as the [change of 15 Dec 2026](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md) decided, Meko's documentation. The same answer sets `RTA_MEKO_METER_*` before the runs |
| (e) `probes` | the tuning run's `live.json` `probes` (datapack, top-k), with the query from `rta.detect.live.PROBE_QUERIES` |
| (f) `--budget` | (d) `budget.json` |
| (f) the live world's `--cost` | (f)'s printed options, equal to (d)'s `commands.run_costs` |

## What the rehearsal found

- **Fixed:** `rta searchable` shows the last tuning wait in fractional seconds (twice a measured
  time), but the freeze record took only a whole number, so the copied value was refused. The
  record now takes the value as the log holds it.
- **Fixed:** with the poll tools metered, the poll budget gives S = 0, which the protocol allows
  ("S is lowered until the worst case ... fits"). The record refused `poll.S = 0`, so that session
  could never be frozen. The record now takes S = 0, but only with nothing measured and the
  settle-time assumption failed.
- **Wired since:** `rta run --live-confirm` takes the live replication worlds that `rta budget
  plan` names (here seeds 3-5 unmetered, and seed 3 only metered, where the 20-minute replication
  waits leave time for one), after the freeze and in January 2027 only
  ([`docs/live-runs.md`](live-runs.md), "The live replication on the reported worlds"). The
  rehearsal checks that a dry run of one is refused (`--live-dry-run` is refused on seeds 2-22
  always); in (f), a development world stands in for them.
- **A choice in (g):** `rta run` makes a FakeMeko run of a tuning world only. The FakeMeko run of
  a development world comes from `rta pilot --out <folder>` (its `seed-101-memory-patterns-rules`
  folder, say), which replays all twenty development worlds in two modes. That is too slow for the
  test, so (g) compares tuning world 0. The live world of (f) can be compared the same way:
  `rta agreement --fake <folder>/seed-101-memory-patterns-rules --live <its run> --seed 101 ...`.
- **For the freeze PR (owner):** the protocol has the freeze commit report "the number of writes
  and turns actually measured per datapack and run". The record holds one total each
  (`writes_measured`, `turns_measured`). The per-run counts are in `searchable.json` (c), so they
  belong in the freeze PR's description, unless the record's shape is changed first.
