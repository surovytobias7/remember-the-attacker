# Live tuning: the guided run

Code: [`rta/detect/tuning.py`](../rta/detect/tuning.py), called through short hooks from
[`rta/detect/live.py`](../rta/detect/live.py) (the live run) and `replay_world` in
[`rta/detect/run.py`](../rta/detect/run.py) (the model-call hook), and `rta searchable`
([`rta/commands/searchable.py`](../rta/commands/searchable.py)). Tests:
`tests/test_live_tuning.py`, through the dry run on FakeMeko only, with rules agents and a virtual
clock. It wires the measurement of [`docs/time-to-searchable.md`](time-to-searchable.md) into a
live run's replay, and builds items L3, L5-L7 and L10-L12 of
[`docs/tuning-freeze.md`](tuning-freeze.md), under the [evaluation protocol](evaluation-protocol.md)'s
"Measuring time-to-searchable", "Poll budget" and "How many worlds run live" (step 6).

A live run of a tuning world (seeds 0 and 1) is no longer refused: `rta run --live-confirm` on a
tuning seed is a guided run that measures, logs and waits as below, with nothing more to give than
for a development world ([`docs/live-runs.md`](live-runs.md)). The dry run (`--live-dry-run`)
takes the same path on FakeMeko.

## Order of the runs

1. **M from development (L5).** `rta run --seed <100-119> --live-confirm --measure-searchable ...`
   measures a development world the same way (without the waits) and logs it in
   `meko-searchable-development.jsonl`, next to the quota ledger. M is the largest number of
   memories one of its logged turns produced (a measurement that failed or stopped after a listing
   found memories counts too), and at least 10. A live tuning run is refused until a
   development run has measured at least one turn.
2. **The first live tuning run sets S (L6).** Before its replay, S is lowered from 20 until the
   worst case of both tuning worlds' polls (`worst_case`), plus their own cost, fits the month's
   unreserved balance (the cap, less what the ledger counted, less what the pools' reservations
   still hold). Each world's shape comes from the run's `--cost`: neither datapack the arm reads
   holds more explicit writes than the cost of `memory_add`, and the world logs no more turns than
   the cost of `turns`; the own cost of both worlds is twice `--cost`. S and M go into the run's
   `sample` line, and the first `sample` line of the tuning log is frozen: S is never raised or
   lowered after it.
3. **Every later live tuning run** (a repeat, a rerun, a run after a change) checks that S for its
   own world, with its own cost, on the balance left now, with the largest turn of live tuning in
   place of M when it is larger. If it no longer fits, the run makes no polls (its `sample` line
   says S 0) and only takes the waits, using the measurements so far.

## What a guided run does

Everything of a live run ([`docs/live-runs.md`](live-runs.md)) stays as it was. In addition:

- **A measurement gateway** of its own, on the run's new datapacks, with the run id
  `<run id>-searchable` and no allocation of the run: its polls spend the month's unreserved
  balance (which the check above covers), never the arm's allocation, and the ledger counts them
  apart from the run's cost.
- **The sample, in replay order.** Each agent's gateway is wrapped (`HeldGateway`). The first S
  new explicit writes to each datapack the arm reads and the first S logged turns are measured
  (`measure_write`, `measure_turn`) inside the arm's own write or turn call. The replay asks one
  call at a time, so the arm makes no model call, memory read, write or turn, and no other traffic
  reaches its datapacks, until the measurement returns; nothing the measurement returns reaches the
  arm. A key the run wrote before is not a new write.
- **The polls' top-k** is the arm's `RECALL_LIMIT` (3), with which it reads both datapacks; the
  signals search asks for more only when a case can be corroborated, so 3 is the stricter.
- **The listings.** Just before each sampled turn, the signals datapack is listed; the turn's
  memories are the ids listed after it that were not in that listing. Before each sampled turn
  after the first, that listing is compared with the last listing of the previous turn's
  measurement: an id that appeared in between and is not the memory id of an explicit write made in
  between is a late memory. The final listing comes 600 seconds after the last sampled turn's
  measurement ended (the S-th turn, or at the end of the replay if the world has fewer), while the
  replay is held, and is compared the same way. A turn whose measurement stopped is no baseline:
  no poll follows it.
- **The waits (L7), tuning runs only.** Every write and turn that is not measured needs a wait:
  after the sample, while another sample is still open, after a measurement that stopped, and
  after a write or turn Meko did not store. So does a measured write not found, and a measured
  turn with a memory not found or with no memory. Before each memory read (every search the arm
  makes) and each model call (the agents' `observe`, through `replay_world`'s `on_agents` hook),
  the run waits, counted from the last of them, twice the longest time-to-searchable so far in any
  live tuning run (10 minutes before the first). Time in which the replay was held counts toward
  it. Each wait is logged.
- **The cutoff (L13).** From 31 Dec 2026 23:50 UTC no poll is sent. The measurement open at that
  time stops without a result, and the run makes no poll after it, only the waits.
- **A refused poll.** A poll that Meko or the ledger refused before the cutoff, or that degraded
  the measurement gateway, fails the run as an infrastructure failure (`a time-to-searchable poll
  was refused or degraded the gateway`), repeated once at once like the others. Its polls stay in
  the log.
- **`live.json`** gets a `searchable` object: the log, the measurement run id, S, the frozen S, M
  and its development run (in the run that froze it), whether the worst case fit, the worst case
  per bucket, the writes and turns measured, and whether a measurement stopped.

The dry run uses a virtual clock: real time plus every wait, which it skips, so a dry run of a
tuning world takes the whole path, waits and final listing included, in the time its calls take.
A live run keeps real time.

## The logs (L10)

`meko-searchable.jsonl` (tuning runs) and `meko-searchable-development.jsonl` (development
measurements) sit next to the quota ledger (in a dry run, next to its own ledger under
`<out>/live-dry-run/`). Both have the format of [`docs/time-to-searchable.md`](time-to-searchable.md)
and keep every run, failed and superseded ones included. Only the tuning log decides the longest
time-to-searchable, the waits, the settle time and the assumption; the development log only
gives M.

## What the freeze reads: `rta searchable` (L3, L11, L12)

```sh
rta searchable                 # the live ledger's logs (RTA_LEDGER_FILE)
rta searchable --ledger <out>/live-dry-run/ledger.jsonl
rta searchable --final --out searchable.json   # for the freeze commit
```

It prints, from the logs and a copy of the ledger (no Meko call; nothing is written next to the
ledger, and `--out` is the only file it writes besides the logs' lock files):

- `tuning`: the tuning log's report: S per run, the writes and turns measured per datapack and
  run, the poll attempts (logged and sent), the longest time, the last wait, the settle time, the
  late memories and whether the settle-time assumption failed;
- `frozen`: S and M as the first live tuning run set them, and that run; `development_m`: M as
  the development log gives it now, and its run;
- `settle`: the settle time to freeze (L3, L11), twice the longest time-to-searchable and at least
  the last tuning wait, rounded up to whole seconds, with `assumption_held`. It is `rta budget`'s
  `settle` reading ([`docs/budget.md`](budget.md));
- `replication_settle`: the descriptive replication's settle time and why (L12): the frozen settle
  time if the assumption held, 20 minutes if it failed. `rta budget plan` then lowers the number of
  replication worlds until they finish by the end date, and names their seeds;
- `polls_ledger`: every run's polls per bucket as the ledger counted them (its measurement run
  id), to take out of the run's increase (`rta budget`'s `polls_ledger`). If the ledger holds
  fewer polls in a bucket than a log shows were sent and metered (a missing ledger, or not the one
  the runs used), it refuses instead of showing too few.

`--final` is for the freeze commit: no live tuning run can be measured any more, so a log with
no time measured at all means the assumption failed.

## Not here

- τ(C, live) is fitted afterwards from the two live tuning runs' records, with no Meko or model
  call: `rta tau` ([`docs/live-tau.md`](live-tau.md), item A8).

- The settle wait of reported runs (the frozen settle time after every write and turn, or 20
  minutes if the assumption failed) is in `rta/detect/replication.py`
  ([`docs/live-runs.md`](live-runs.md), "The live replication on the reported worlds").
- Items L8 and L9 (which tools the portal meters, and their ledger buckets) are decided outside this
  module ([change of 15 Dec 2026](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md)) and set by `RTA_MEKO_METER_*`, read here through the ledger.
