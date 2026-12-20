# The first live session: the owner's checklist

This page was written as the owner's runbook for the first live Meko session, run from the owner's
own computer. Since 14 Dec 2026 the owner's server holds the Meko key instead, and steps 1 to 5 ran
there on 15-16 Dec ([results](tuning-results.md)). So **the quota ledger and the live-run log are on
the server**. Step 6's freeze was made on 17 Dec 2026 (PR #81, tag `tuning-freeze`,
[`rta/tuning-freeze.json`](../rta/tuning-freeze.json)); its reservation (item 5) and step 7, the
live replication of arm C on worlds 3-5 planned for January 2027, run on the server too, on the
owner's go. Where a step says
"the owner's computer", read the server. The steps follow the [evaluation protocol](evaluation-protocol.md) and items L5-L8, B1-B2 and B11 of
[`docs/tuning-freeze.md`](tuning-freeze.md). The code is described in
[`docs/live-runs.md`](live-runs.md) (live runs), [`docs/live-tuning.md`](live-tuning.md) (the
guided tuning runs), [`docs/time-to-searchable.md`](time-to-searchable.md) and
[`docs/budget.md`](budget.md). Where this page and the protocol disagree, the protocol wins.

Run the steps in order. Each step names the commands, the readings to write down, and what to send
the coordinator. Send outputs and the named files only: never the secrets file, a Meko key, a
Claude token or a whole `~/.rta` folder (it also holds the isolated Claude login). Every command
is one line; type it in the repository folder of an up-to-date checkout of `main`.

Times are UTC. A **portal reading** means: open the Meko portal's usage page, and write down the
UTC time and every counter it shows, with its exact label. The four counters of a live run are
given to `rta run` and `rta budget reconcile` as `--portal turns=N --portal memory_search=N
--portal context_search=N --portal memory_add=N`. If the portal shows one counter for both kinds of
search (it is not known whether its "memory searches" include context searches, gap G8 of
`docs/tuning-freeze.md`), give that count for both `memory_search` and `context_search`, and say so
in the readings: the ledger takes the larger count, so it may overcount but never undercounts.
The portal may update with a delay. A reading **after** a run is two readings at least 15 minutes
apart that agree; if they differ, read again 15 minutes later.

## 1. Before the day

1. **Checkout.** `git pull` on `main`, then `uv sync`.
2. **Secrets file.** `~/.secrets/remember-the-attacker.env` (or the file `RTA_ENV_FILE` names; see
   `.env.example`) holds:
   - `RTA_MEKO_MODE=live`, `MEKO_API_KEY`, and `RTA_DATAPACK_SIGNALS` and `RTA_DATAPACK_PATTERNS`:
     the development datapacks. Live runs use them only to create each run's new datapacks; never
     point them at a datapack a run made (`uv run rta live runs` lists those).
   - `RTA_LEDGER_FILE` only if the ledger should not be the default `~/.rta/meko-ledger.jsonl`.
     Every checkout on the computer must use the same ledger.
   - For model runs only (the live tuning runs, step 5, and the January replication, step 7): `RTA_CLAUDE_OAUTH_TOKEN`, from
     `claude setup-token` (run once, in a terminal with a browser), and `RTA_CLAUDE_EXECUTABLE`,
     the path of the pinned copy of the Claude Code CLI 2.1.346
     ([`docs/model-mode.md`](model-mode.md), "Keeping the CLI fixed during the study").
   - Not `RTA_MEKO_METER_DATAPACK_DESCRIBE` or `RTA_MEKO_METER_MEMORY_GET_ALL`: leave both unset
     (metered) until step 3 says otherwise (since 15 Dec 2026 it does: both `false`).
3. **Check the settings:** `uv run rta config` shows the Meko mode, whether `MEKO_API_KEY` is set
   (never its value) and the first characters of each datapack id. It does not show the
   `RTA_CLAUDE_*`, `RTA_LEDGER_FILE` or `RTA_MEKO_METER_*` entries: check those in the secrets file.
4. **Check the model pin** (no model call): `uv run rta model check`. Then, once, the smoke test
   (about 20 model calls on the subscription, no Meko call): `uv run rta model smoke --calls 20`.
5. **Meko paid overage is off.** The owner confirmed on 14 Dec 2026 that overage is off and no card
   is on file, so Meko cannot charge anything. Nothing to do; if the portal ever shows a card or
   overage turned on, stop and tell the coordinator.
6. **Optional rehearsal, offline** (FakeMeko, no quota, rules agents, a folder of its own):
   `uv run rta run --seed 100 --memory patterns --live-dry-run --measure-searchable --out data/generated/rehearsal --cost turns=300 --cost memory_search=300 --cost context_search=300 --cost memory_add=300`,
   then `uv run rta run --seed 0 --memory patterns --live-dry-run --out data/generated/rehearsal --cost turns=272 --cost memory_search=275 --cost context_search=273 --cost memory_add=275`.
   The dry run skips its waits on a virtual clock, so it takes only as long as its calls.

**Send:** the output of `uv run rta config` and `uv run rta model check`, and the smoke test's
summary lines.

## 2. Pause all other Meko traffic

The protocol allows no other Meko traffic on the account between the readings of an isolated run
(step 1 of "How many worlds run live"). During each of steps 3, 4 and 5, from its first reading to
its last:

- no other checkout, script, agent or computer uses the Meko key (other branches, the demo UI,
  `pytest --live`);
- nobody uses the portal's own tools (a playground, a search box);
- nothing but the run itself uses the Meko key on the server, where it has been since 14 Dec 2026:
  no agent, test or second run.

Before each of those steps, take two portal readings 15 minutes apart. They must agree; if not,
find the traffic first.

**Send:** both readings, with the step's other readings.

## 3. Which poll tools the portal meters (L8)

An isolated test, before any tuning run: does the portal meter `datapack_describe` and
`memory_get_all`? `rta meter` makes only the calls it prints, on the signals development
datapack (it reads, never writes), and the ledger meters both tools during the test.

1. Portal reading **P0**, and `uv run rta usage`.
2. `uv run rta meter --tool datapack_describe --calls 10 --live-confirm`
3. Portal reading after (**P1**: two readings 15 minutes apart that agree).
4. `uv run rta meter --tool memory_get_all --calls 10 --live-confirm`
   (its output gives the number of pages: each page is one call).
5. Portal reading after (**P2**), and `uv run rta usage`.

If a command ends with `stopped early` (Meko or the ledger refused a call, or a call failed), stop
and send its output as it is: it still names the calls answered and the ledger's counts.

Write down, per counter: P0, P1, P2, and the increases P1 − P0 and P2 − P1. Each test also opens one
conversation (`conversation_create`) before its first call, which some counter may show as one.

**Send:** P0, P1 and P2 with their times, both command outputs and both `rta usage` outputs. **Wait
for the coordinator's answer before step 4.** A tool the portal does not meter may then be set to
`false` (`RTA_MEKO_METER_MEMORY_GET_ALL=false`, `RTA_MEKO_METER_DATAPACK_DESCRIBE=false`) in the
secrets file, and that setting decides the poll budget S. While `memory_get_all` stays metered, S
comes out as 0 for the live tuning runs at the planned costs (PR #66; `docs/tuning-freeze.md`,
section 2): they then make no polls, wait 10 minutes per case update, and the settle-time
assumption fails at the freeze.

**Result, 15 Dec 2026** (it replaces the wait for an answer and the S = 0 case above). The test could
not tell: no portal counter moved, not even after whole live
worlds. Both settings are `false` for the live tuning runs on the strength of Meko's documentation
([the change](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md)). While the portal's counters
stay at 0, its readings add nothing and the ledger's counts are the ones that hold.

## 4. The development measurement of M (L5): in December

M, the most memories one logged turn produces, comes from a live development world, measured the
same way as a tuning run but without the waits. A live tuning run is refused until it exists. It
polls, so it must run in December: no poll is made from 31 Dec 2026 23:50 UTC.

1. Portal reading before (the four counters), and `uv run rta usage`.
2. Rules agents (no model call; a turn holds ids and structured facts, so the agents do not change
   how many memories Meko extracts from it):
   `uv run rta run --seed 100 --memory patterns --live-confirm --measure-searchable --out data/generated/live-runs --cost turns=300 --cost memory_search=300 --cost context_search=300 --cost memory_add=300 --portal turns=<t> --portal memory_search=<s> --portal context_search=<c> --portal memory_add=<a>`
   with the four counters of the reading in place of `<t>`, `<s>`, `<c>` and `<a>`. Keep the costs
   at 300 or below: while `memory_get_all` is metered, a larger cost leaves no room for a single
   sampled turn.
3. Check its line `time-to-searchable: S ..., M ..., measured ...`: S must be at least 1 and a turn
   must be measured. If S is 0, or no turn was measured, stop and tell the coordinator.
4. Portal reading after, `uv run rta usage`, `uv run rta live runs` and `uv run rta searchable`.
   The `M` in the run's own line is always the floor of 10; the measured M is `development_m` in
   the output of `rta searchable`.

**Send:** the readings, the command's output, `rta usage`, `rta live runs` and `rta searchable`, and the run's folder
`data/generated/live-runs/<run id>/` (it holds `live.json`, `summary.json`, `decisions.jsonl`, `trace.jsonl` and
`meko-attempts.jsonl`).

## 5. Live tuning runs: world 0, then world 1

Only after the coordinator says that the arm code is frozen (a change to arm code afterwards
requires both runs again) and after step 4. Each world is one isolated run with model agents,
called one at a time. The first run sets S for both worlds and freezes it with M. A run takes long:
about 6-10 hours if polls fit and Meko is fast, about 38 (world 0) and 46 (world 1) hours with S = 0,
and up to 75-91 hours if a time near 600 seconds is measured. Keep the computer awake, on power and
online for the whole run; do not interrupt it. An infrastructure failure is repeated once, at once,
by the same command.

For each world, seed 0 first:

1. Portal reading before, and `uv run rta usage`.
2. `uv run rta run --seed 0 --memory patterns --agents model --live-confirm --out data/generated/live-runs --cost turns=272 --cost memory_search=275 --cost context_search=273 --cost memory_add=275 --portal turns=<t> --portal memory_search=<s> --portal context_search=<c> --portal memory_add=<a>`
   The costs are the plan's FakeMeko estimate of the larger tuning world (`docs/budget-example.toml`).
   Use the same costs for both worlds and for any later start of a world: a repeat of an
   interrupted run is refused with other costs.
3. Portal reading after, `uv run rta usage`, `uv run rta live runs` and `uv run rta searchable`.

Then the same with `--seed 1` and a new reading. If a command was interrupted or the computer
stopped, run the same command again before anything else: the next start of that world is its
repeat, but only if no other live run started in between. A world that has run needs a declared
rerun (`--live-rerun REASON`) after a change to prompts, rules or code; do that only when the
coordinator asks.

**Send, per world:** the readings before and after with their times, the command's output,
`rta usage`, `rta live runs` and `rta searchable`, and every run folder `data/generated/live-runs/<run id>/` the
command wrote (a failed run and its repeat both).

## 6. The freeze: `rta searchable`, `rta budget plan`, the record-only PR

**Done on 17 Dec 2026** for items 1-4: the record-only freeze PR is PR #81, tagged
`tuning-freeze`. Whether the reservation of item 5 was made is not recorded in the repository;
check it in January with `rta usage`, which shows the month's reservations, before the first live
world. The items are kept as they were planned.

After the last live tuning run (its repeat or a rerun included), when no live tuning run will be
measured any more:

1. `uv run rta searchable --final --out searchable.json` reads the ledger's logs (no Meko call):
   the settle time, S and M, whether the settle-time assumption held, the replication's settle time
   and every run's polls per bucket.
2. The readings file for `rta budget plan` (shape: `docs/budget-example.toml`): the end date, the
   settle time from `searchable.json`, the ledger's and the portal's increase over each tuning
   world from step 5, its polls (`polls_ledger` from `searchable.json`; `polls_portal` only for the
   tools step 3 showed the portal meters), the times, and `used_at_freeze` (0 for January when the
   freeze is in December). The coordinator can write it from what step 5 sent.
3. `uv run rta budget plan readings.toml --out budget.json` (no Meko call; it can run on any
   computer). It prints the costs, the allocation, N_live, the replication's worlds and seeds, and
   the reservation command.
4. The coordinator opens the record-only freeze PR ([`docs/freeze-record.md`](freeze-record.md))
   from `budget.json`, `searchable.json` and the τ of every arm. τ(C, live) comes from step 5's
   two completed runs, with no Meko or model call: `uv run rta tau --run data/generated/live-runs/<seed 0's run id> --run data/generated/live-runs/<seed 1's run id> --out data/generated/live-runs`
   ([`docs/live-tau.md`](live-tau.md)).
5. Once it is merged and tagged, on the owner's server (the ledger is there), the reservation
   that `budget.json` prints under `commands.reserve`, of the form
   `uv run rta live reserve --month 2027-01 --worlds <n> --repeats 2 --cost turns=... --cost memory_search=... --cost context_search=... --cost memory_add=...`

**Send:** `searchable.json`, and the output of `rta live reserve` and `rta usage` after it.

## 7. In January 2027: before each live world

The freeze record names the replication: arm C on worlds 3-5, planned for January 2027, before
the end date 10 Jan 2027, 23:59 UTC. Before each live world of the replication, with no other Meko
traffic:

1. Portal reading.
2. `uv run rta budget reconcile --budget budget.json --ledger <ledger file> --portal turns=<t> --portal memory_search=<s> --portal context_search=<c> --portal memory_add=<a> --worlds-done <worlds already run> --repeats-used <repeat allocations spent> --out reconcile-<seed>.json`
   with the ledger file `~/.rta/meko-ledger.jsonl` (or `RTA_LEDGER_FILE`). It writes nothing to the
   ledger.
3. If it prints `Do not start the world.`, stop and tell the coordinator. Otherwise it prints the
   `--cost` and `--portal` options for the world's run.

4. Run the world (arm C, model agents; the cutoff is read from the freeze record):
   `uv run rta run --seed <n> --memory patterns --agents model --live-confirm --out data/generated/live-runs <the --cost and --portal options that reconcile printed>`
   It is refused before anything is spent unless the freeze record lists the seed, the run starts
   in January 2027 before the end date, the costs are the record's and the `study` reservation
   holds ([`docs/live-runs.md`](live-runs.md), "The live replication on the reported worlds (step 6)"). It waits the record's
   settle time (or 20 minutes) after each write and turn, so one world takes many hours.

**Send:** each `reconcile-<seed>.json` and the command's output.
