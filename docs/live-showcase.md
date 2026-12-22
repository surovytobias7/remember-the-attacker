# The live showcase: the FakeMeko-only features, once, on live Meko

For the owner. `rta showcase` runs one development world on live Meko with everything on that has so far
run on FakeMeko only: the fraud playbooks and the pattern cards in the knowledge base, a case file per
decision as an artifact, the token-usage calls and the retrieval gaps, next to the shared signals, the
confirmed patterns and the decision turns of arm C. The agents are the rules, so no model is called.
**It has not run yet. Every number on this page is counted on FakeMeko or calculated.** The code is
[`rta/detect/showcase.py`](../rta/detect/showcase.py). All times are UTC.

## When

- **In December, before 31 December 18:00.** What is left of the month's quota expires that night, and the
  January replication has not started.
- Or after the replication's worlds 3, 4 and 5 are complete, or after 10 January 23:59. In between the
  command refuses.

## What it costs

World 105, counted by the dry run with both `RTA_MEKO_METER_*` settings `false`, as in the earlier live
runs. A run may use at most its allocation: a quarter more than its count, except `kb_search`, which gets a
quarter more than its maximum of 108. Its calls are status polls, at most 12 for each of the nine documents;
the dry run needs one for each.

| Bucket | Calls | Allocation | Our monthly cap |
|---|---|---|---|
| `turns` | 233 | 292 | 9,000 |
| `memory_search` | 234 | 293 | 2,500 |
| `context_search` | 332 | 415 | 2,500 |
| `kb_search` | 9 | 135 | 2,500 |
| `kb_upload` | 9 | 12 | 50 |
| `memory_add` | 236 | 295 | 30,000 |

It also stores 233 artifacts and makes two datapacks; the ledger does not meter those. Two datapacks of
the plan's 50 stay used.

**What December has left** is in the ledger on the server; the `balance` line of `--check` prints it. By
the published counts, about 580 memory searches and 625 context searches are left after the tuning runs
(1,840 and 1,886 [before them](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md), less about 1,260
of each in [their six runs](tuning-results.md)). So the run takes about 40% and 53% of what is left, and
fits once. A second run in December would probably be refused. `--without-gaps` needs 98 fewer context
searches.

**What fits beside it in December:** [the pattern library](pattern-library.md), 60 patterns in one datapack
and 53 context searches, about 3 minutes. It asks what this run cannot: whether a search over more patterns
than it returns still finds one that code accepts. And, after this run and before the library, one world
[whose returning attackers reuse no identifier](no-reuse.md): 183 searches of each kind, about an hour.

**About 80 minutes**, by calculation: some 230 settle waits of 14 seconds and some 1,300 calls of about 1.2
seconds. Plan two hours.

## The commands

On the server, whose ledger and live-run log the command reads. The secrets file is the one of the
earlier live runs; the key never goes on a command line.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git ~/live-showcase
cd ~/live-showcase && git checkout --detach <commit> && uv sync --frozen
RUNS="$PWD/data/generated/showcase"; mkdir -p "$RUNS"

uv run rta showcase                            # the dry run on FakeMeko: a few seconds, no quota
# Now count the datapacks that the Meko portal lists. That number is <n>. If its usage page shows any
# count above 0 this month, add it to the next two commands: --portal memory_search=<count>
RTA_MEKO_MODE=live uv run rta showcase --check --datapacks <n>   # no Meko call; every line must say ok

systemd-run --user --collect --unit=rta-showcase --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_MEKO_MODE=live --property=RuntimeMaxSec=6h \
  --property=StandardOutput=append:"$RUNS/showcase.log" --property=StandardError=append:"$RUNS/showcase.log" \
  "$PWD/.venv/bin/rta" showcase --live-confirm --datapacks <n> --out "$RUNS"
```

- `systemd-run` returns at once. A minute later `uv run rta live runs` lists the run, or the log says why it
  was refused. `loginctl show-user "$USER" -p Linger` must say `yes`, or the service can end with the
  login session.
- While it runs, nothing else uses the Meko account: no other run, no playground in the portal.
- At the end the log prints the counts, what is stored on Meko, anything `INCOMPLETE`, what the run did
  with it in the whole month (the retrieval gaps too, which stay in the run's own trace), and the cases to
  look at.

**It cannot disturb January.** It takes the live runs' lock, so two never run at once, and refuses while a
reported world waits for its repeat. It meters into its own pool, refuses when the month's balance beyond
the study's reservation does not hold its allocation, and leaves ten datapack slots for the replication. A
run still going on 31 December at 23:30 stops itself. No reported world is ever read.

| What you see | What to do |
|---|---|
| `showcase refused (nothing was spent)` | Mend what the line names and start again. |
| `showcase failed` | It is not repeated on its own, and its calls are spent. If the balance allows, start it again with `--again "<why>"`. |
| `INCOMPLETE: ...` in a completed run | That part was not stored on Meko, or Meko did not answer it. Do not claim it. |
| `never ended` in `rta live runs` | The process died. It counts as failed: as above. |

## What to look at in the portal

The two datapacks are named `rta-showcase-105-<start>-signals` and `-patterns`; the log prints both names.
The names of the pages below are from Meko's documentation of December 2026. Nobody has opened them for
such a run yet.

1. **Patterns datapack, knowledge base:** the six playbooks (`pb-*.md`) and the three cards
   (`pattern-1.md` to `pattern-3.md`). Screenshot: the list, with one card open.
2. **Signals datapack, Conversations, `rta-decider showcase-105-...`:** one decision turn per case update.
   Open the turn that the log names for `case-0046` (offline it is turn 140 of 233), and its **Decision
   trace**. Its metadata names the playbook, the card and the case file's SHA-256. Screenshot: this turn.
3. **Signals datapack, Artifacts:** `case-0046.ev-01299.json`. Its SHA-256 is the one in the turn.
   Screenshot: the artifact next to the turn's hash.
4. **Patterns datapack, Self-learning:** the logged pattern searches with Meko's own quality bands.
   Screenshot: one search of a case that the log names. Not the list: its newest searches are from wave 3's
   days.

If the log does not name `case-0046`, look for `INCOMPLETE` lines first: a gateway that stopped, for
example at a used-up quota, searches no more. Without one, live Meko did not bring its pattern back for
that update. Say which of the two it was, and show another case of the list or none.

Before anything is published, cut out the account's name, email address and ids. The four token records
say 0 in and 0 out, because rules agents call no model: they show that the call works, not a cost.

## What may be said afterwards

Only for a completed run, with the numbers of its own log, and without the parts it calls `INCOMPLETE`:

> On `<date>` one development world (105) ran on live Meko with rules agents: `<n>` decision turns, `<n>`
> memories, `<n>` case files stored as artifacts, six playbooks and `<n>` pattern cards indexed in the
> knowledge base. `<n>` of its 2,087 events were decided otherwise than in the same run on FakeMeko. It is a
> demonstration on one development world, not a result.

With it, wherever world 105 or its case W2-05 (`case-0046`) is shown: they were **chosen** because they
show a recalled pattern that counted. In the study, 30 of the 35 extra catches had an exact identifier in
the case, 3 a recalled pattern and no exact identifier, and 2 no memory evidence
([`docs/results.md`](results.md#what-memory-evidence-the-catches-had-description-no-test)). In the
development pilot, 22 of the 30 extra catches came from exact identifiers, 7 from recalled patterns and 1
from a shared signal ([`docs/detection.md`](detection.md)). The log's list also names any genuine customer
who was stopped on a recalled pattern. Do not say that live Meko finds the same memories in general, that
the reported results used it, or anything about cost.

## Once on Meko's PostgreSQL (AMP)

A separate step, in any order. It spends no metered quota. The event store has run on AMP only as a load
benchmark, on 11 December ([`docs/event-store.md`](event-store.md)); a whole detection run has not.

1. **An endpoint for the address you connect from.** AMP fixes the allowed addresses when an endpoint is
   made, and the old endpoint is down. Either
   - on the computer where the AMP spike ran (it has `spikes/meko/out/.state.local.json`): in `spikes/meko`,
     with its environment, `RTA_SPIKES_LIVE=1 python test_10_amp.py --recreate-endpoint` (in PowerShell:
     `$env:RTA_SPIKES_LIVE=1; python test_10_amp.py --recreate-endpoint`). It retires the old writer of the
     database `rta-events-spike`, makes one of 0.5 vCPU for this computer's public address, writes its
     address to the secrets file and connects. The password stays the old one, and step 2 is done; or
   - anywhere else, from an MCP client connected to Meko: **a second database**, beside
     `rta-events-spike`, which stays. `amp_core_budget` shows whether 0.5 vCPU is free. Then
     `amp_cluster_create` with a `name`, `datapack_id=<the development signals datapack>`,
     `with_writer=true`, `cpu="0.5"`, `memory="4Gi"`, `connectivity_mode="ingress_external"` and
     `allowed_cidrs=["<public IPv4 address>/32"]`. `amp_branch_list` with its `cluster_id`, and
     `amp_compute_list` with that and the `branch_id`, give the address. The answer of
     `amp_cluster_create` shows the new password **once**, and it stays in the client's transcript: keep
     that private.
2. **The settings**: `AMP_ADDRESS=<host>:<port>` (not a URL), `AMP_USER=admin`, `AMP_PASSWORD=<password>`,
   `AMP_SSLMODE=require`. For a second database, put them in a file of their own and name it with
   `RTA_ENV_FILE=<path>` before each command below. Do not write its password over the one in the usual
   secrets file: Meko does not show the first database's password again.
3. **Check, run, compare:**

   ```sh
   RTA_DATABASE=amp uv run rta store migrate      # creates the schema; a new address can need 2-5 minutes
   RTA_MEKO_MODE=fake RTA_DATABASE=amp uv run rta run --seed 0 --store postgres --out data/generated/amp
   RTA_MEKO_MODE=fake uv run rta run --seed 0 --out data/generated/amp-in-process
   diff -r -x summary.json data/generated/amp data/generated/amp-in-process   # prints nothing: the same decisions
   RTA_DATABASE=amp uv run rta store status       # the world's id, seed-0-<12 digits>, and its 2,159 events
   ```

   The commands are for a POSIX shell. In PowerShell, set each variable first, as in step 1, and compare
   with `git diff --no-index --stat <folder> <folder>`, which then names `summary.json` only.
4. **Remove it:** `RTA_DATABASE=amp uv run rta store drop <world id>` deletes the world and its run. Then
   retire the endpoint with the tool `amp_compute_delete`, or the whole database with `amp_cluster_delete`,
   which cannot be undone. `amp_cluster_list` shows every database: a second one does not remove
   `rta-events-spike`, which needs a delete of its own. Do this before 1 February 2027, when the Standard
   plan ends.

**Only a live try can show** whether `amp_cluster_create` works from another client (the spike also passed
a `conversation_id`, which the tool's schema does not require), whether a whole run gets through (it holds
one connection open), how long it takes
([a few seconds are expected](detection.md#on-the-event-store---store-postgres)), and whether AMP treats
every statement as PostgreSQL 16 does (it was 18.2). TLS is encrypted, but `require` does not check who the
server is: its certificate did not verify against public authorities.

**What the code does not have:** a command that makes or removes an AMP endpoint, one that drops the empty
schema, and the event store for any world but the tuning seeds 0 and 1, or together with live Meko. So
the showcase above and a run on AMP are two runs, on two worlds.
