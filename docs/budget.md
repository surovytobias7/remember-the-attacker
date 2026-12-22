# The live study's budget: `rta budget`

The evaluation protocol fixes, before any reported world runs, how many calls each live world may
make and how many live worlds run ("How many worlds run live", steps 1-7, and "Poll budget" in
[`docs/evaluation-protocol.md`](evaluation-protocol.md)). `rta budget` does that arithmetic from
the owner's readings, so the freeze and the live days need no hand arithmetic. It implements items
B1, B3, B5-B7, B9 and B11 of [`docs/tuning-freeze.md`](tuning-freeze.md). The code is
`rta/eval/budget.py` (pure functions, each citing the protocol step it implements) and
`rta/commands/budget.py` (the command). **It makes no Meko call** and reads no settings: the owner
types the portal's counts.

## `rta budget plan`: the numbers for the freeze record

```sh
rta budget plan readings.toml --out budget.json
```

The readings are one TOML or JSON file. [`docs/budget-example.toml`](budget-example.toml) shows
every field with comments. In short:

| Field | What it holds | Protocol |
|---|---|---|
| `start`, `end_date` | When the first live run of a reported world can start, and the end date (UTC, both in the named month, January 2027) | Steps 3, 4 and 8 |
| `settle` | The frozen settle time in seconds, and whether the settle-time assumption held in tuning | Steps 4 and 6 |
| `caps` | Optional: a lower cap for a bucket (default: the ledger's `MONTHLY_CAPS`). A cap above `MONTHLY_CAPS` is refused: the ledger, `rta live reserve` and `rta run` enforce those, so a larger allowance from Meko (step 5) needs `MONTHLY_CAPS` in `rta/memory/ledger.py` raised first, in a change of its own before the freeze | Steps 3 and 5 |
| `used_at_freeze` | Per bucket, the calls already used in the named month at the freeze, by the ledger and by the portal | Step 3 |
| `tuning."0"`, `tuning."1"` | Per tuning world and bucket: the ledger's and the portal's increase over the isolated live run of arm C, and the polls to take out (`polls_ledger`: every poll, with its retries, in the bucket the ledger counted it in; `polls_portal`: only those of tools the isolated test showed the portal meters, so none after the test of 15 Dec 2026) | Step 1 and "Poll budget" |
| `time."0"`, `time."1"` | Per tuning world: arm C's model time (one call at a time, above 0), pauses, Meko call time and number of settle waits; arm A's model time (above 0) and pauses (seconds, finite) | Step 4 |
| `model_usage` | Optional, per tuning world, arms A and C: calls, input and output tokens, usage-limit pauses | Step 4 |

Every bucket of `rta.freeze.BUCKETS` must be given (0 where nothing was used), and exactly the
tuning worlds of `rta.world.TUNING_SEEDS`. The readings are validated strictly: a missing or
unknown field, a fraction, a boolean or a negative count, a model time of 0 or a time that is not
finite, a cap above `MONTHLY_CAPS`, polls larger than the increase they come out of, a time without
a UTC offset, a start outside the named month or after the end date, and an end date outside the
named month are refused with exit code 2. The message names every problem the readings' shape
shows; the dates are checked once the shape is right. So is a plan whose wall-clock estimate per
world would round to 0 hours, which the freeze record cannot take.

What it computes, per bucket where the protocol says so:

| Item | Rule | Protocol |
|---|---|---|
| B1 cost | Each tuning world's count is max(ledger increase − `polls_ledger`, portal increase − `polls_portal`); the cost is the larger of the two worlds | Step 1 |
| B3 allocation | ⌈1.25 × cost⌉, by the ledger's own `allocation_for` | Step 2 |
| B5 available budget | cap − max(ledger, portal used at the freeze) − 500 − 2 × allocation; may be negative | Step 3 |
| B7 N_live | The largest of 20, 15, 10, 8 whose allocations fit the available budget in every bucket **and** whose live runs, with arm A's run of each world and two repeats of arm C, finish between `start` and `end_date`; else none (0). Reported only: the primary test runs on FakeMeko (step 5) | Steps 4, 5 |
| B7 live replication | As many worlds as fit the budget at the same allocation and finish by the end date, with arm A's run of each and one repeat of arm C for each (at most two); seeds are the first of `rta.world.REPORTED_SEEDS`, in seed order. Settle waits use the frozen settle time, or 20 minutes if the assumption failed | Step 6 |
| B6 reservation | (replication worlds + 2) × allocation per bucket for pool `study` in the named month; nothing when no world runs | Step 3 |
| B9 wall clock | A world's time is the larger tuning world's: arm C's model time + pauses + Meko time + settle waits × settle time, and arm A's model time + pauses. One live world runs at a time (the run lock), so the times add up | Step 4 |

Two choices the protocol leaves open are made conservatively and listed in
[`docs/protocol-changes/2026-12-14-t3-live-study-budget-arithmetic.md`](protocol-changes/2026-12-14-t3-live-study-budget-arithmetic.md):
the two tuning worlds' wall-clock times combine by the larger, like their costs, and a repeat is
counted as one more run of arm C. The estimate has no slack for the owner's own time between
worlds: choose `start` to allow for it.

The output file has three parts:

- **`freeze_record`**: the record's fields in its own shape (`costs`, `allocation`, `budget`,
  `n_live`, `named_month`, `end_date`, `live_replication`, `live_world_hours`; see
  [`docs/freeze-record.md`](freeze-record.md)), checked against the record's own models. They are
  copied into the freeze record as they are. `live_world_hours` is one replication world with arm
  A's run, at the replication's settle time.
- **`reservation`** and **`commands`**: the reservation per bucket, and the `rta live reserve`
  command that makes it in the ledger at the freeze ([`docs/live-runs.md`](live-runs.md), B6), and
  the `--cost` options every live world's `rta run` takes.
- **`details`**: the working, for the record's notes: the cost per bucket, the window, a world's
  hours, the hours each N_live choice would need and whether its allocations fit, the replication's
  worlds by budget and by time, and the model usage of the planned live runs (B8 still needs the
  owner's check against the subscription's limits, which are not known).

## `rta budget reconcile`: before each live world (B11)

```sh
rta budget reconcile [--budget budget.json] --ledger <ledger file> \
  --portal turns=12 --portal memory_search=40 --portal context_search=40 --portal memory_add=60 \
  [--worlds-done 1] [--repeats-used 0] [--at 2027-01-03T09:00:00Z] [--out reconcile.json]
```

Step 7: "Before each live world, the ledger's and the portal's counts are reconciled (the ledger
takes the larger) and both are logged." For each of the live run's buckets (`turns`,
`memory_search`, `context_search`, `memory_add`) it shows the ledger's count this month, the
portal's reading, their difference and the larger. The ledger's counts come from the ledger file
(`--ledger`) or are typed (`--ledger-count BUCKET=N`). Reading the ledger writes no record: like
`rta usage`, it only takes the ledger's lock (creating its `.lock` file) and, as every ledger
read does, trims a torn last line that a crash left unfinished.

- **The plan.** Without `--budget`, the allocation, the caps, the end date and the replication's
  worlds are those of the committed freeze record (`rta/tuning-freeze.json`).
- **Tolerance.** The protocol allows none: any difference is shown, and the ledger takes the
  larger. `rta run --portal` records it (`QuotaLedger.reconcile`); this command writes nothing.
- **Refused** (exit code 1, "Do not start the world") when, after taking the larger, a bucket's
  balance under the cap is below one allocation (step 2; [`docs/live-runs.md`](live-runs.md), "The
  month's balance"), when the ledger file records that Meko reported a run bucket used up this
  month (as `rta run` refuses; typed `--ledger-count` cannot show this, so prefer `--ledger`), or
  when the start (`--at`, default now) is outside the named month, in its first ten minutes (as
  `rta run` refuses it: [`docs/live-runs.md`](live-runs.md)) or after the end date (step 6).
- **Warning** when a balance holds fewer allocations than the study may still need (this world,
  the replication's later worlds and the unused repeats): traffic outside the gateway has eaten
  into the reservation, and a later world may be refused.
- Otherwise it prints the `--cost` and `--portal` options to pass to `rta run` for the world.
- Bad input (a missing or unknown bucket, a time without a UTC offset, a file that is not a plan,
  a plan whose live replication names a seed that is not a reported world (3-22), an `--out`
  that cannot be written) exits with code 2.

## Worked example: FakeMeko's predicted costs

[`docs/budget-example.toml`](budget-example.toml) uses arm C's counts on FakeMeko (226 and 272
case updates on tuning worlds 0 and 1, [`docs/tuning-freeze.md`](tuning-freeze.md), "Measured for
this plan") plus the live run's probes: one probe search per datapack, and two memory-count probes
(`datapack_describe`) that the ledger meters as memory searches. It invents 300 polls per world in
`memory_search` that the portal does not meter, and the times. **None of it is measured.**

```text
Bucket            World 0  World 1   Cost  Alloc     Cap   Used   Avail  Reserve
context_search        227      273    273    342    2500      0    1316     1710
kb_search               0        0      0      0    2500      0    2000        0
memory_add            229      275    275    344   30000      0   28812     1720
memory_search         229      275    275    344    2500      0    1312     1720
turns                 226      272    272    340    9000      0    7820     1700
Avail: cap - used at the freeze - 500 - two allocations. Reserve: the study's reservation (B6).
Window 2027-01-01T00:00:00Z to 2027-01-10T23:59:00Z: 239.98 h. One world: arm C 12.37 h (frozen settle), 12.37 h (replication settle), arm A 2.5 h.
N_live: none (reported only; the primary test runs on FakeMeko).
Live replication: 3 world(s) (by budget 3, by time 14): seeds 3, 4, 5; 69.33 h with arm A and repeats, fits by the end date.
```

The 300 polls come out of the ledger's `memory_search` increase (529 − 300 = 229), so the portal's
229 and the ledger's agree. The search buckets limit the study: an allocation of 344, two held for
repeats, leaves 1,312 calls, room for three worlds (1,032) but not four (1,376), and N_live = 8
would need 2,752. With `assumption_held = false` the settle waits take 20 minutes each, a world of
arm C takes about 94 hours, and only one replication world (with its repeat, about 190 hours)
finishes by 10 Jan 2027.
