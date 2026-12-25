# Live runs: memory arms on live Meko

`rta run` can run a memory arm (`--memory signals` or `patterns`) on live Meko, in `record` or
`live` mode, and can take the same path as a **dry run** on FakeMeko. The code is
`rta/detect/live.py` (the run), `rta/detect/live_log.py` (the live-run log), `rta/commands/_live.py`
(the options of `rta run`), `rta/commands/live.py` (`rta live`), `rta/detect/preflight.py` (the
checks right before a run) and `rta/detect/replication.py` (the live replication on the reported
worlds). `rta showcase`, `rta library`, `rta noreuse` and `rta secondlive`, all outside the study, take the same
path with refusals of their own ([`docs/live-showcase-runbook.md`](live-showcase-runbook.md),
[`docs/pattern-library.md`](pattern-library.md), [`docs/no-reuse.md`](no-reuse.md),
[`docs/live-second-detector-runbook.md`](live-second-detector-runbook.md)). The live path implements items L1, L2, W5, F4, F8, F9, B3, B6,
B7, B11, G11 and L12 of [`docs/tuning-freeze.md`](tuning-freeze.md), under the
[evaluation protocol](evaluation-protocol.md): "What each arm sees" (State), "Live runs call the
model one call at a time", "Runs and reruns" and "How many worlds run live" (steps 2, 3, 6 and 7).

## Live tuning runs: guided

A live run of a tuning world (seeds 0 and 1) is a **guided run**: the time-to-searchable
measurement, its tuning waits and the derived settle time (L3, L4-L7, L10-L13) run inside it, as
[`docs/live-tuning.md`](live-tuning.md) describes. It needs M from a development run that measured
time-to-searchable first (`--measure-searchable` on seeds 100-119). The development worlds also
run live without it: the live development measurement of step 4 of the freeze plan. The dry run
takes any of these seeds.
Live runs also refuse `--fit`, `--poisoning` and `--store postgres`: τ(C, live) is fitted from
live tuning runs' records afterwards (`rta tau`, [`docs/live-tau.md`](live-tau.md)), and the
poisoning arms run on FakeMeko, as does `rta run` on the event store. Only
[the showcase](live-showcase.md) can use the event store beside live Meko.

## The live replication on the reported worlds (step 6)

The commands of the January days, in order, are in [the runbook](live-january.md).

After the tuning freeze, arm C runs live on the reported worlds that the freeze record's
`live_replication` names (from seed 3 on, in seed order; `rta budget plan` chooses them), as a
descriptive replication. `rta run --seed <3-22> --live-confirm` takes such a seed only when **all** of these
hold, and refuses it otherwise before anything is made, logged or spent (`rta.detect.replication.gate`):

- a valid freeze record exists (`rta.freeze.load_record`; a record that is not valid refuses);
- the seed is in the record's live replication list;
- the arm is arm C, the one step 6 names: `--memory patterns --agents model`, with no
  `--measure-searchable` (reported runs make no time-to-searchable searches) and no
  `--live-rerun` (one run per arm, backend and world, and its one repeat);
- the cutoff is τ(C, live) read from the record; `--cutoff` may be left out, and any other value
  is refused (`--fit` is refused on every live run);
- the run starts in the record's named month (January 2027), from 00:10 UTC of its first day on
  and before its end date (a repeat too: none starts from the end date on). In the month's first
  ten minutes the quota ledger counts a call in the month before as well, so a search cap used up in
  December would stop the run's first probe;
- `--cost` gives the record's costs, so the run's allocation is the record's;
- the `study` pool holds a reservation for the named month of at least (replication worlds + 2)
  allocations in every bucket the run spends (`rta live reserve`, below). The run's gateways meter
  into the `study` pool.

The burned seed 2 is refused always, and every other refusal of the live path still holds. The
run then takes the path below: the live-run log's one-repeat rule, new datapacks, probes and the
datapack registry. Three more rules hold for the replication:

- **Two repeats in all.** All repeats of reported runs together draw on the two repeat
  allocations ("Runs and reruns"): once the live-run log holds two repeats of reported worlds, a
  third failed run is not repeated (its pair is missing), and a `no_repeat` line records it so no
  later command repeats it.
- **A waiting repeat comes first.** While the last live run in the log is a reported world's failed
  run that may still be repeated, a live run of any other world is refused. The protocol gives a
  repeat only "immediately after the failed run", so the other run would take it away and leave the
  world without a complete run. The refusal ends when the repeat has started, or can no longer run
  (from the end date on, or when the two repeats are used).
- **The end date.** No run or repeat starts from the end date on, and a run that reaches it
  (checked before each model call or memory read, and before the run is logged complete) fails
  and is not repeated: its world is incomplete (step 6). Every check reads the run's one clock.

Its **settle wait** (L12): after the arm's memory writes and logged turns, it
waits the replication's settle time, counted from the last of them, before its next model call or
memory read; consecutive writes and turns do not wait for each other. A write or turn that stored
nothing (skipped by a degraded gateway, refused, or in doubt, which fails the run anyway) starts
no wait. The settle time is the
record's frozen one, or 20 minutes if the settle-time assumption failed in tuning. `live.json`
and the run's `start` line in the live-run log keep a `replication` block: τ(C, live), the settle
time and why, the named month, the end date and the replication's worlds; `live.json` also counts
the waits taken (`waits`, `waited_seconds`).

**No dry run of a reported world.** `--live-dry-run` is refused on every reported seed (3-22) and on the burned seed 2, before or after the freeze, before anything is read, made or spent and
before any world is built (`rta.detect.replication.refuse_dry_run`, the owner's decision of 14 Dec
2026): a dry run would replay and score a reported world on FakeMeko, an extra look at it outside
the study's one run per arm, backend and world. Rehearse the path on a development world (100-119)
instead ([`docs/rehearsal.md`](rehearsal.md)). The tests run the replication's checks through the
dry-run path with this one refusal lifted, and never build a reported world.
`tests/test_live_january.py` rehearses the January days with development worlds 100-102 in the
places of worlds 3-5: a failure and its repeat, a killed process, the window's first and last
minutes, and a model or a Meko that does not answer.

```sh
# January 2027, after the freeze and rta live reserve: the record's costs, the portal before.
rta run --seed 3 --memory patterns --agents model --live-confirm \
  --cost turns=<record> --cost memory_search=<record> --cost context_search=<record> --cost memory_add=<record> \
  --portal turns=... --portal memory_search=... --portal context_search=... --portal memory_add=...
```

## Running one

```sh
# The whole path on FakeMeko: no Meko quota, no key; with rules agents, fully offline.
rta run --seed 100 --memory patterns --live-dry-run --out <folder> \
  --cost turns=300 --cost memory_search=300 --cost context_search=300 --cost memory_add=300

# Live Meko (RTA_MEKO_MODE=live or record, MEKO_API_KEY, and the development datapacks in
# RTA_DATAPACK_SIGNALS and RTA_DATAPACK_PATTERNS). The owner reads the portal just before.
rta run --seed 100 --memory patterns --live-confirm \
  --cost turns=300 --cost memory_search=300 --cost context_search=300 --cost memory_add=300 \
  --portal turns=12 --portal memory_search=40 --portal context_search=40 --portal memory_add=60
```

- **`--live-confirm`** is required for real Meko: a live run spends quota. Real Meko is also
  refused inside a test run (`PYTEST_CURRENT_TEST`), whatever the options; the tests use the dry
  run only.
- **`--cost BUCKET=N`** (all four buckets): the run's cost per bucket, the larger tuning world's
  count of step 1 (before it is measured, the plan's FakeMeko estimate). The run's allocation is
  ⌈1.25 × cost⌉ per bucket (`allocation_for`), set as its per-run caps in every gateway (B3).
- **`--portal BUCKET=N`** (all four buckets, live only): the Meko portal's count this month, read
  by the owner just before the world (B11). The dry run needs none.
- **`--live-rerun REASON`**: a declared rerun after a change to prompts, rules or code (step 1),
  for a world that already ran live. See "Repeats and reruns".
- **Model agents** (`--agents model`) are called one call at a time with no prefetch (G11): the
  client is built with `parallel` 1 whatever `--parallel` says, and the shared answer cache is
  refused, so a run starts with no cached answers (its own cache is keyed by its new run id).

## What one world does

1. **One live world at a time.** The command holds the live-run log's run lock
   (`meko-live-runs.jsonl.running`, held by the OS) for the whole world, its repeat included; a
   second live run on the same ledger is refused at once. So a run the log shows as started and
   never ended belongs to a process that died: as soon as it holds the lock, the command writes
   that run's `end` line (a crash, a failed run, with its pending writes) before anything else.
2. **What this run is.** The live-run log says whether it is the world's first run, its one
   repeat, or a declared rerun, or refuses it.
3. **Reconciliation** (B11). For each bucket the ledger's count this month and the owner's portal
   reading are logged, and the ledger takes the larger (every reading is checked first: a reading
   for a bucket that is not metered, or that is not a whole number, writes nothing; a ledger that
   cannot be read refuses the run): if the portal is ahead, one ledger record (`adjust`) adds the
   difference, and every ledger on the file counts it from then on (`QuotaLedger.reconcile`; a checkout from
   before this change reads it as one attempt, see [`docs/meko-gateway.md`](meko-gateway.md)). It
   belongs to no run and no pool. Both counts go into the run's `start` line in the live-run log,
   on disk before anything is made or spent. A repeat in the same command uses the
   reconciliation made before its world.
4. **The month's balance**, after the reconciliation: in every bucket the cap, less what the ledger
   counted, less other pools' unspent reservations, must hold the run's full allocation, and no
   bucket may be one that Meko reported used up this month; otherwise the run is not started. A
   repeat is checked again and gets a full allocation or none ("Runs and reruns"). Then the checks
   of [Ready to start](#ready-to-start) are made. Up to here the log has no `start` line for
   this run.
5. **A new run id** (W5): the arm's id, the UTC start and a random suffix, for example
   `seed-100-memory-patterns-rules-20261214T010424Z-550652`. No run id is ever used twice.
6. **New datapacks** (W5, decision 6 (a)), one for each datapack the arm uses ("State"):
   `datapack_create` makes `<prefix>-signals` and, for arm C's shape, `<prefix>-patterns`, where
   the prefix is `rta-<run id>`, shortened and ended with a hash of the run id when a name would
   pass Meko's limit of 60 characters (`rta/memory/pack_names.py`; the log's `datapack_prefix`),
   routed through a set-up gateway on the configured development datapacks (with its own run id,
   `<run id>-setup`, so a recording keeps the run's manifest). Arm B's shape (`--memory signals`)
   never calls a patterns datapack, so it gets none; its gateways hold a placeholder id derived
   from the run id in that slot, which is never created. Each datapack is checked (never used
   before, not a set-up datapack) and written into the live-run log in one locked step as soon as
   Meko returns it, so it stays retired even if the next one fails or the process dies. If they
   cannot be made, the run fails and is not repeated (the pair is missing).
7. **The run's gateways**, one per agent, on the new datapacks, with the run's allocation as per-run
   caps and the run's traffic pool (B6): `study` for a run of a reported world, which may spend
   the study's reservation; none for tuning and development worlds, which spend the unreserved
   balance. All of them share one attempt log, written with the run.
8. **Probes** (L2). Through the run's own gateway, so they count against its allocation: a
   `memory_search` of the signals datapack and (arm C's shape) a `context_search` of the patterns
   datapack, each with a fixed query and top-k 10 (`PROBE_QUERIES`, `PROBE_TOP_K`), must return no
   hit, and each new datapack's memory count (`datapack_describe`) must be zero. A hit, a count
   above zero, an error or a degraded gateway fails the run (an infrastructure failure). Each
   result is written to the live-run log as it comes (a `probes` line holding the results so
   far), so a process that dies later does not lose them, and all of them go into `live.json`,
   those of a failed probe included.
9. **The replay**, as on FakeMeko, through the hook of `replay_world` (`run_id`, `gateways`).
10. **The end.**
   - A **write in doubt** fails the run, after any failure as after a complete replay
     (`fail_if_in_doubt`, F4): its pending keys go into `live.json`, `writes-in-doubt.json` and
     the live-run log, with the datapacks they retire.
   - A **refusal by Meko's account cap** (Meko's quota error, or the ledger refusing a bucket
     that Meko reported used up) in a bucket where the run had not used its allocation fails the
     run (step 7). A refusal by the run's own allocation is a quota
     degradation and the run is kept as it ran; every refusal is kept with its bucket and time
     (`degradations` in `live.json`).
   - A Meko call whose retries ran out, a model run failure and a crash (an unexpected error in
     the process) fail the run too. An interruption (Ctrl-C, a cancellation) is logged as a failed
     run and stops the command.
   - Every datapack of the run is **retired**, whatever happened (F9).

The run writes `decisions.jsonl`, `trace.jsonl`, `summary.json` (with the shown waves' results
only, and the run's identity as `run_world` writes it: memory, poisoning, cutoff, generator
version, seconds of the replay and the digest of `decisions.jsonl`, which `rta agreement` checks),
`live.json` (run id, datapacks, probes, reconciliation, allocation, use per bucket,
degradations, failure and repeat) and `meko-attempts.jsonl` under `<out>/<run id>/`. The
live-run log decides how a run ended: a complete run's `live.json` says
`unconfirmed: see the live-run log` until the log holds its `completed` end, and is rewritten as
`completed` only then. If the process dies in between, or the log cannot be written, the run is
failed in the log and its folder never says it completed.

## Ready to start

A run that is in the live-run log counts, whatever stopped it. A fault that was there before the run
would therefore cost it: a run whose datapacks cannot be made is never repeated, and a run that
fails at its first model call is repeated at once, into the same fault. So right before a run, and
again before its repeat, the command checks what the run is about to need
(`rta.detect.preflight.check`) and refuses to start if anything is missing:

- the write index can be read, and the output folder can be written;
- the configured development datapacks served no run;
- with model agents: the CLI's isolated configuration is restored, the CLI and the code match the
  pin, and the pinned model answers one small made-up case, of no world. The call takes the same
  path as a run's calls, so it is retried on the same schedule, and it waits for a usage limit to
  reset or for a login about to run out to be renewed. It is no part of the run: it is not in the
  run's counts or its cache, and it has a model-call log of its own, named after an id made for the
  check alone (`…-preflight.jsonl`);
- Meko answers and takes the key: a set-up gateway opens a conversation in the signals development
  datapack. That is not metered and writes nothing into a datapack.

The replication's time window is read once more after these checks, because they can wait for long.

**Refused before the first run,** the world has lost nothing: no run is logged and no quota is spent.
Mend the fault and give the same command again. **Refused before the repeat,** the command ends with
the failed run in the log and says that the repeat is still to run. The next start of that world is
the repeat, as after a process that died, and it must come before any other live run.

**`rta live check --seed N`** goes through what the settings and the local records would refuse a
replication world for, ahead of time and all at once: the settings, the freeze record with the
study's reservation, the live-run log (which run this would be), the development datapacks and the
write index, the time window and the month's balance. It logs no run, writes no ledger record, makes
no Meko or model call, and can be given at any time, also while a live run goes on. Exit code 0 means
that nothing it looks at would refuse the world, or only that the window is not open yet; 1 that
`rta run` would refuse it; 2 that the settings cannot be read. The portal's reading is left to
`rta budget reconcile`.

With **`--connect`** it then makes the checks of this section for real, with no run after them: one
small model call, one Meko conversation, and the output folder (`--out`, default
`data/generated/live-runs`). It spends no Meko quota. So the login, the CLI and the key can be tried
days before the first world. It is refused while a live run goes on, because restoring the model
client's configuration would disturb that run. The other way round, a live run is refused while
`--connect` still waits for a login or a usage limit: stop it with Ctrl-C first, which costs nothing.
Like every live command, it logs the end of a run whose process died.

With **`--connect --try-datapacks`** it then also has Meko make two datapacks, through the same set-up gateway
as a run (`rta.detect.datapack_check`). None of the checks above tries `datapack_create`, so a run can pass them
all and still be lost at that call, for good. The two are named `rta-check-<time>-<id>-1` and `-2`. Nothing uses
them, no quota bucket counts them and no log keeps them, but each takes one of the plan's 50 datapacks. If Meko
makes fewer than two, the exit code is 1. It is a check that the operator gives; `rta run` does not make it.

## The live-run log and retired datapacks

`meko-live-runs.jsonl`, next to the quota ledger (in a dry run, next to the dry run's own ledger
under `<out>/live-dry-run/`), holds a `start`, `datapacks` and `probes` lines, an `end` line and perhaps a `no_repeat` line per run, appended
under a file lock and synced to disk (the `start` line also holds the run's pool, allocation and
reconciliation). If the write index cannot be read when a run fails, its pending writes are
unknown: its `end` line is not written, and no live run starts until the index is repaired (the
next one then logs it with its pending writes). Every datapack it names served one run and is retired: a run
refuses a new datapack that the log already holds, and refuses to use the configured development
datapacks for set-up once a run used them. The log fails closed: a line that cannot be read, a
second `start` or `end` of one run, or a line for a run that never started refuses every live run
until the file is repaired. `rta live runs` lists the runs, how they ended and their retired
datapacks; a run with no `end` line shows as `running` while a live run holds the lock, and
otherwise as `never ended (its process died: a failed run)`. Nothing in it is secret.

The configured development datapacks only route `datapack_create`; no run writes to them. Other
commands that use `RTA_DATAPACK_SIGNALS` and `RTA_DATAPACK_PATTERNS` (the live tests, for one)
do not read the log, so those settings must never be pointed at a retired datapack.

## Repeats and reruns (F8, decision 7 (a))

- An **infrastructure failure** (a write in doubt, a failed probe, an account-cap refusal, a Meko
  call whose retries ran out, a model run failure, an unexpected error in the process) is
  repeated **once, at once**, in the same command: a new run id, new datapacks, probes again and
  no cached answer. If the repeat fails too, or the month cannot give it a full allocation, or
  its datapacks cannot be made, the world has no complete run (the pair is missing) and the
  command fails. When the month cannot give the repeat a full allocation, in the same command or
  when a later command starts the repeat of an interrupted run, a `no_repeat` line in the
  live-run log records it, so no later command runs that repeat even if the balance recovers.
- A run whose command was **interrupted**, or that **started and never ended** (the process
  died), is a failed run. The next live command, of any world, writes the `end` line of a run that
  never ended as soon as it takes the run lock, with the writes the write index still holds
  pending for that run's datapacks (F4). The failed run is repeated by the next start of its
  world only if no other live run started in between (see below).
- A repeat has the **failed run's allocation**: a later command that starts the repeat of an
  interrupted run must give the same `--cost` values, or it is refused before the balance check
  (and nothing is logged, so the command with the right costs can still run the repeat).
- A repeat runs only **immediately after** the failed run: if another live run started after it,
  the failed run is not repeated. For a reported world's failed run the command refuses that other
  run instead ("A waiting repeat comes first", above).
- If a check of [Ready to start](#ready-to-start) fails before the repeat, the repeat has not
  started: the next start of the world, before any other live run, is still that repeat.
- A world with a complete run, or with a failed run and its failed repeat, takes no further run
  unless the owner declares a **rerun** (`--live-rerun REASON`) after a change to prompts, rules or
  code (step 1). A rerun starts the world afresh, with its own one repeat.
- A bad result is never a reason for a repeat or a rerun.

## The study's reservation (B6)

`rta live reserve --month 2027-01 --worlds 3 --cost turns=... --cost memory_search=... ...`
reserves, for the `study` pool in that UTC month, the reported runs' allocations and the two
repeat allocations (`--repeats`, default 2): (worlds + repeats) × ⌈1.25 × cost⌉ per bucket
(`QuotaLedger.reserve_pool`). A new reservation for the same month replaces the old one in every
bucket (a bucket that costs nothing is released). Only
runs of reported worlds use the `study` pool, and no reported world can run before the freeze. A
run of the live replication is refused until the reservation for the named month holds at least
(replication worlds + 2) allocations in every bucket it spends.

## The dry run

`--live-dry-run` takes every step above through the same code, against one FakeMeko that meters
into a ledger, write index and live-run log of its own under `<out>/live-dry-run/`, with no rate
limit to keep under. It spends no Meko quota and needs no Meko key or portal reading (its
reconciliation logs the ledger's own count). With `--agents model` it still calls the model
through the CLI, one call at a time, on the subscription's usage; `--agents rules` (the default)
makes it fully offline. Its repeat rules hold within that folder: a second dry run of a world
in the same folder needs `--live-rerun`, or a new `--out`.
