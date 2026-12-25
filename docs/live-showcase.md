# The live showcase: the FakeMeko-only features, once, on live Meko

For the owner. `rta showcase` runs one development world on live Meko with everything on that had run on FakeMeko only before: the fraud playbooks and the pattern cards in the knowledge base, a case file per
decision as an artifact, the token-usage calls and the retrieval gaps, next to the shared signals, the
confirmed patterns and the decision turns of arm C, which here hold
[the whole decision](#the-decision-turn). The agents are the rules, so no model is called.
With `--store postgres` the same run also keeps its events, exact joins, confirmed patterns, cases and
decisions in PostgreSQL, on Meko's AMP or any other server: one run then shows both halves of the design
together.
**It <!-- live-status -->ran on live Meko on 24 December 2026 ([the live result](#the-live-result)). Every other number<!-- /live-status --> on this page is counted on FakeMeko, measured on a local database or
calculated, except what [Meko's portal](#what-to-look-at-in-the-portal) showed after the run.** The code is
[`rta/detect/showcase.py`](../rta/detect/showcase.py) and, for the database,
[`rta/detect/showcase_store.py`](../rta/detect/showcase_store.py). All times are UTC.

| | What runs | What it shows |
|---|---|---|
| **First choice** | [One run](#first-choice-one-run-with-both) of world 105 on live Meko and on AMP | Every part, together, all of it Meko's |
| **Without AMP** | The same one run, with [any other PostgreSQL](#without-amp-any-other-postgresql) | Every part, together, but the database is not Meko's |
| **Fallback** | [Two runs](#fallback-two-runs) of world 105: live Meko without a database, and, on any other day, a database with FakeMeko | Every part, but never together |

All three need the same quota, and all three need Meko to make two new datapacks. On 22 December 2026 it made
none ([yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589)), so the starts of 22 and 23 December
failed before anything was stored. On 24 December it made them again. Start only when that works: the
run makes them after its first line in the live-run log, so a failure there is a failed run, and the next
start needs `--again`.

<!-- live-result: `rta publish` writes this section, never by hand -->

## The live result

> On 24 December 2026 one development world (105) ran on live Meko with rules agents: 233 decision turns, 236 memories, 233 case files stored as artifacts, six playbooks and 3 pattern cards indexed in the knowledge base. 6 of its 2,087 events were decided otherwise than in the same run on FakeMeko. It is a demonstration on one development world, not a result.

| World 105, the whole month | Live Meko | FakeMeko |
| --- | --- | --- |
| Decision turns stored | 233 | 233 |
| Memories stored | 236 | 236 |
| Case files stored as artifacts | 233 | 233 |
| Playbooks indexed in the knowledge base | 6 | 6 |
| Pattern cards indexed in the knowledge base | 3 | 3 |
| Token-usage records taken (0 tokens each: rules agents call no model) | 4 | 4 |
| Case updates explained by a playbook that Meko returned | 225 | 233 |
| Case updates whose own search returned the card that they name | 25 | 20 |
| Searches of cases with a retrieval gap, found in Meko's search log | 33 | 88 |
| Gaps that a later confirmation changed | 5 | 5 |

Cases of waves 1 and 2 that were held or blocked on a recalled pattern alone, without an exact identifier or another case:

| Case | Live Meko | FakeMeko |
| --- | --- | --- |
| `case-0039`, attack W2-04 | not one of them | block at 92 |
| `case-0045`, attack W2-06 | not one of them | block at 81 |
| `case-0046`, attack W2-05 | block at 76 | block at 76 |

`case-0039` and `case-0045` were stopped this way on FakeMeko and not on live Meko: the run's file does not say why.

World 105 was chosen because it shows a recalled pattern that counted. In the study most extra catches had an exact identifier instead ([counted here](results.md#what-memory-evidence-the-catches-had-description-no-test)).

**INCOMPLETE, in the run's own words.** This is missing from the run or went wrong in it, and nothing above claims it:

- gap searches not found in the search log: 55 (not found)
- gap searches not verified by Meko: 2 (no logged search)

It took 74 minutes. It was not the first start of this run. Every number of this section is from [`results/showcase-live.json`](results/showcase-live.json).
<!-- /live-result -->

**Why two cases are missing from that table** (read by hand from the run's own trace, which is not in Git): both
attacks were blocked on live Meko too, `case-0039` at 93 and `case-0045` at 84. There live Meko also returned another
customer's case with the same steps, so the recalled pattern did not stand alone.

**What the 33 and the 55 mean** (read by hand on 24 December 2026 from the run's own files and Meko's search log, neither
in Git): the run asked the log too early. Meko's log holds all 239 pattern searches of the run, also all 88 behind the
gaps. But when the run looked, 2 to 4 seconds after the time that Meko gives a search, none of the 88 showed up yet. The 33 rows it
found belong to earlier searches with exactly the same words, at least 20 seconds old. Some took longer: one lookup did not
find a search with the same words that was 58 seconds old. So "found" and "not found" say
nothing about whether Meko logged a search. No decision used the log.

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

It also stores 233 artifacts, makes two datapacks and opens some more conversations; the ledger does not
meter those. Two datapacks of the plan's 50 stay used.

**What December has left** is in the ledger on the server; the `balance` line of `--check` prints it. By
the published counts, about 580 memory searches and 625 context searches are left after the tuning runs
(1,840 and 1,886 [before them](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md), less about 1,260
of each in [their six runs](tuning-results.md)). So the run takes about 40% and 53% of what is left, and
fits once. A second run in December would probably be refused. `--without-gaps` needs 98 fewer context
searches.

**What fits beside it in December:** [the pattern library](pattern-library.md), 60 patterns in one datapack
and 53 context searches, about 3 minutes. It asks what this run cannot: whether a search over more patterns
than it returns still finds one that code accepts. And, after this run and before the library, one world with
[two detectors that share only Meko](live-second-detector.md): 176 memory and 177 context searches, about an
hour.

**About 80 minutes**, by calculation: some 230 settle waits of 14 seconds and some 1,300 calls of about 1.2
seconds. Plan two hours.

**The database adds seconds, and no metered call.** The whole run makes **51 round trips** to it once
connected: one connection, joins asked for 512 events at a time, results copied at the end.

| Round trip to the database | 20 ms | 50 ms | 110 ms |
|---|---|---|---|
| The run waits for it, in all | 1.6 s | 3.3 s | 6.4 s |

Measured on 22 December 2026 on local PostgreSQL 16.2 behind a proxy that delays every message, with the
world's first load and without TLS. AMP's half a vCPU can be slower than that machine. A round trip to AMP
took 108 ms from a home connection; from the server nobody has measured it, and `--check` prints it.

## First choice: one run with both

### 1. The code

On the server, whose ledger and live-run log the command reads:

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git ~/live-showcase
cd ~/live-showcase && git checkout --detach <commit> && uv sync --frozen
RUNS="$PWD/data/generated/showcase"; mkdir -p "$RUNS"
```

### 2. A database that the server may reach

**First look whether Meko offers AMP at all:** the tool list of an MCP client connected to Meko (`tools/list`,
no quota) must hold the `amp_*` tools. On 22 December 2026 they were missing
([yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589)). While they are, no AMP database can be made
or reached this way: take [another PostgreSQL](#without-amp-any-other-postgresql) or the fallback.

AMP fixes the allowed addresses when an endpoint is made, and the old endpoint is down. So make a second
database, beside `rta-events-spike`, which stays. From that client:

- `amp_core_budget` shows whether 0.5 vCPU is free.
- `amp_cluster_create` with a `name`, `datapack_id=<the development signals datapack>`,
  `with_writer=true`, `cpu="0.5"`, `memory="4Gi"`, `connectivity_mode="ingress_external"` and
  `allowed_cidrs=["<the server's public IPv4 address>/32"]`. Its answer shows the new password **once**,
  and it stays in the client's transcript: keep that private.
- `amp_branch_list` with its `cluster_id`, and `amp_compute_list` with that and the `branch_id`, give the
  address.

On the server, put the settings in a file of their own, `~/.secrets/amp-showcase.env` (`chmod 600`). Leave
the usual secrets file as it is: Meko does not show the first database's password again.

```
RTA_DATABASE=amp
AMP_ADDRESS=<host>:<port>
AMP_USER=admin
AMP_PASSWORD='<password>'
AMP_SSLMODE=require
```

#### Without AMP: any other PostgreSQL

Any PostgreSQL that the server can reach will do (the tests use version 16), for example the local one of
[`docs/event-store.md`](event-store.md#local-postgresql). Put these two lines into the same file instead, and
the commands below stay as they are:

```
RTA_DATABASE=url
RTA_DATABASE_URL='<the URL>'
```

The log then says `(the server of RTA_DATABASE_URL)` in place of `(Meko AMP)`.

A local server started by hand can end with the login session that started it. This starts it as a service
of its own (its data goes to `~/.rta/pgdata`) and waits until it is up. The second command then prints the
URL:

```sh
systemd-run --user --collect --unit=rta-postgres \
  --property=Type=oneshot --property=RemainAfterExit=yes \
  --working-directory="$PWD" --setenv=PATH="$PATH" "$(command -v uv)" run --no-project --python 3.12 \
  --with pgserver python scripts/dev_postgres.py start &&
uv run --no-project --python 3.12 --with pgserver python scripts/dev_postgres.py start
```

`systemctl --user stop rta-postgres` ends it after the run.

### 3. The commands

In the shell of step 1. Meko's key is read from the secrets file of the earlier live runs. No key and no
password goes on a command line.

```sh
AMP="$HOME/.secrets/amp-showcase.env"; set -a; . "$AMP"; set +a   # for every command in this shell

uv run rta store migrate                       # makes the tables; a new address can need 2-5 minutes
uv run rta showcase --store postgres           # the dry run: FakeMeko, and the real database. No quota
uv run rta store drop seed-105-833ef7327576    # the live run starts only without a run of this world
# Now count the datapacks that the Meko portal lists. That number is <n>. If its usage page shows any
# count above 0 this month, add it to the next two commands: --portal memory_search=<count>
RTA_MEKO_MODE=live uv run rta showcase --check --store postgres --datapacks <n>   # every line must say ok

systemd-run --user --collect --unit=rta-showcase --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_MEKO_MODE=live --property=EnvironmentFile="$AMP" \
  --property=RuntimeMaxSec=6h \
  --property=StandardOutput=append:"$RUNS/showcase.log" --property=StandardError=append:"$RUNS/showcase.log" \
  "$PWD/.venv/bin/rta" showcase --live-confirm --store postgres --datapacks <n> --out "$RUNS"
```

`--check` calls no Meko tool and writes nothing. Its line `event store` says that the database answers and
takes writes, that its tables are there, that it holds no run of this world, and how long a round trip takes.

**A database that fails cannot cost the Meko side**, which is paid for and does not fit into December twice:

- **Before the start** the live run looks at the same things again. If one is missing, it is refused, and
  nothing was spent.
- **Then** it loads the world into the database and begins its run there, before it makes a datapack. If
  that fails, the run is logged as failed with nothing made on Meko.
- **In the middle** the first failure ends the database's part, not the run. The same joins in process, kept
  up to date all along, answer the rest, so the decisions stay the same. The run completes, and the log
  says `INCOMPLETE: the event store stopped answering after ...`. What the database then holds of the run is
  unfinished (confirmed patterns without cases or decisions) or, after a failure at the very end, unknown. So
  the log gives no counts of it, and nothing may be said of it. A statement that takes over 60 seconds counts
  as a failure.

The run keeps one connection for all of its 80 minutes, and by calculation up to 14 of them pass between two
statements. It sends a probe every minute, so that nothing on the way drops the connection as idle.

## Fallback: two runs

**Live Meko without the database.** After step 1:

```sh
uv run rta showcase                            # the dry run on FakeMeko: a few seconds, no quota
RTA_MEKO_MODE=live uv run rta showcase --check --datapacks <n>   # <n> and --portal as above

systemd-run --user --collect --unit=rta-showcase --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_MEKO_MODE=live --property=RuntimeMaxSec=6h \
  --property=StandardOutput=append:"$RUNS/showcase.log" --property=StandardError=append:"$RUNS/showcase.log" \
  "$PWD/.venv/bin/rta" showcase --live-confirm --datapacks <n> --out "$RUNS"
```

**The database without live Meko**, on any day and from any computer that the database allows. It spends no
quota. After steps 1 and 2, for AMP or another PostgreSQL:

```sh
set -a; . "$HOME/.secrets/amp-showcase.env"; set +a
uv run rta store migrate
uv run rta showcase --store postgres           # must say: events decided otherwise than in process: 0
uv run rta store status                        # the world's id and its 2,087 events
```

On the computer where the AMP spike ran (it has `spikes/meko/out/.state.local.json`), the AMP database of step
2 can be this instead, once the `amp_*` tools are back, in `spikes/meko` with its environment: `RTA_SPIKES_LIVE=1 python test_10_amp.py
--recreate-endpoint` (in PowerShell: `$env:RTA_SPIKES_LIVE=1; python test_10_amp.py --recreate-endpoint`).
It retires the old writer of `rta-events-spike`, makes one of 0.5 vCPU for this computer's public address,
writes its address to the usual secrets file and connects. The password stays the old one. Then leave the
first line out and set `RTA_DATABASE=amp` for the three commands instead.

## While it runs, and after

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
| `showcase refused (nothing was spent)` | Mend what the line names and start again. If it is the database and it cannot be mended, take the fallback. |
| `showcase failed` | It is not repeated on its own, and its calls are spent. If the balance allows, start it again with `--again "<why>"`. |
| `INCOMPLETE: the event store ...` in a completed run | This line takes nothing from the Meko side. Say nothing of the database from this run. Once it answers again, `rta store drop` as above, then the fallback's run on it, which spends no quota. |
| `INCOMPLETE: events whose exact joins SQL answered otherwise ...` | The two should never differ, and the run's decisions follow SQL's answer. Nothing of Meko's is missing. Say the number with every sentence about the database, and look for the cause before anything else runs on it. |
| Any other `INCOMPLETE: ...` in a completed run | That part was not stored on Meko, or Meko did not answer it. Do not claim it. |
| `never ended` in `rta live runs` | The process died. It counts as failed: as above. |

## What to look at in the portal

The two datapacks are named `rta-showcase-105-<start>-signals` and `-patterns`; the log prints both names.
After the run of 24 December 2026 these pages were opened, the same evening. "Seen" says what they showed.

1. **Patterns datapack, knowledge base:** the six playbooks (`pb-*.md`) and the three cards
   (`pattern-1.md` to `pattern-3.md`). Screenshot: the list, with one card open.
   *Seen:* nine files, and the first five of the list `INDEXED` ([picture](#two-pictures)). No card was opened.
2. **Signals datapack, Conversations, `rta-decider showcase-105-..., turns 121-160`:** one decision turn
   per case update, 40 to a conversation. The log names the conversation and the turn of `case-0046`
   (offline it is turn 140 of 233, the 20th of this one). Open it, and its **Decision trace**.
   [The turn](#the-decision-turn) holds the whole decision. Screenshot: this turn.
   *Seen:* six conversations, and the whole turn ([picture](#two-pictures)). Its Decision trace was not opened.
3. **Signals datapack, Artifacts:** `case-0046.ev-01299.json`. Its SHA-256 is the one in the turn.
   Screenshot: the artifact next to the turn's hash.
   *Seen:* 233 artifacts. This one was not opened, so its hash was not compared.
4. **Patterns datapack, Self-learning:** the logged pattern searches with Meko's own quality bands.
   Screenshot: one search of a case that the log names. Not the list: its newest searches are from wave 3's
   days.
   *Seen:* the summary, 239 searches, and the list, which [holds every search of the run](#the-live-result).
   No single search was opened.
5. **The database** has no page here that we know of. The log counts what this run committed there, from the
   line `in PostgreSQL ...` on. Screenshot: these lines.

If the log does not name `case-0046`, look for `INCOMPLETE` lines first: a gateway that stopped, for
example at a used-up quota, searches no more. Without one, live Meko did not bring its pattern back for
that update. Say which of the two it was, and show another case of the list or none.

Before anything is published, cut out the account's name, email address and ids. The four token records
say 0 in and 0 out, because rules agents call no model: they show that the call works, not a cost.

### Two pictures

![Meko's portal shows the block of case-0046 with score 76: it follows the confirmed pattern-2, and the turn names a playbook, a pattern card and a case file with its sha256](images/meko-portal-showcase.png)

_Live Meko, 24 December 2026: the decision turn of `case-0046`, a chosen example. Development world, fixed rules, not a
study result. Cropped: a torn edge marks lines that are left out. Account details are hidden._

![Meko's portal lists files of the knowledge base, three pattern cards and two playbooks, each with the status INDEXED](images/meko-portal-knowledge.png)

_The same run's knowledge base: the first five of its nine files. Development world, fixed rules, not a study result.
Cropped, account details hidden._

### Numbers of the portal that need an explanation

Do not show these without it:

- **Memories: 469**, 466 in the signals datapack and 3 in the patterns datapack. The run wrote 236. The other 233 are as
  many as its decision turns, and the portal notes "1 memory extracted" at both turns that we looked at. So Meko
  probably made them itself, [from the turns' input](#the-decision-turn).
- **"80 llm calls"** at a conversation of 40 turns. The run's agents call no model. These are probably Meko's own
  calls, for the same extraction.
- **"Strong-match searches 29%"**, with the advice to add context for 169 searches. This is Meko's own band by search
  score. It is no hit rate of the detector, whose code never uses that score: `case-0046` was blocked on a pattern with the
  score 0.422.
- **"No retrieval data yet"** in the signals datapack, although the run searched there at its case updates. The portal
  probably counts `context_search` only, and those searches are `memory_search`.
- **"84% saved"** in tokens is Meko's own estimate against a baseline of its own. We measured no saving.

## The decision turn

In every arm of the study a decision turn holds ids, signal names, the score, what the guard allows and a
short reasoning. In this run it holds the whole decision
([`rta/detect/decision_record.py`](../rta/detect/decision_record.py)), so that nobody needs our files to read
it:

| Part of the turn | What it holds |
|---|---|
| `input` | As in every arm: the case, the event, the evidence ids, the signals, the patterns counted |
| `output` | For a person: the action and why, the score against the cutoff, what each channel, pattern and other case gave to the score with the formula, every recalled memory with *accepted* or the reason of its rejection, the playbook, the cards and the case file |
| `reasoning` | As in every arm |
| `plan` | What the analyst should look at, two to four points. For a match by an exact identifier it names the event store, which a run without `--store postgres` does not have |
| `metadata` | The same decision for a program: strings, numbers and lists of strings, the only types in our [recorded reply](../spikes/meko/out/07_conversations_traces.json) |

- **Not in it:** the event's time, the agents' rationale, the text of a memory, any account, device, payee,
  phone or network identifier, any label. Run, event, case, pattern, memory and artifact ids are.
- **Meko extracts memories from a turn's `input`**, which is unchanged. In our hands-on test nothing came
  from an `output`. If Meko does that here, such a memory names no event of ours and code rejects it, but it
  can take a place in a search.
- **Length:** our own limit is 12,000 characters for output, plan and metadata together, since Meko documents
  none. The longest turn of world 105 has about 7,300. In a longer one the event ids of each part
  are cut first (the input has them all), then rejected memories, an accepted one never, and the turn says
  what was left out. The log counts such turns.
- **Forty turns to a conversation.** Live Meko has lost long conversations of ours
  ([why](meko-gateway.md#retries-the-attempt-log-and-writes-in-doubt)), and we do not know whether the portal
  still opens one. Counted on FakeMeko, they had grown to about 655 and 774 KB. With its case files this run
  would pass the smaller size before turn 140 even with the short turns. Forty complete turns stay below
  400 KB. If Meko does not open a new one, the turns go on in the one before, and the log says so. The gateway
  still replaces a conversation that Meko loses, under the same title. This is about the conversations with
  turns: the decider's searches in the patterns datapack stay in one conversation there, which grows larger.
  So far Meko has refused only turns for a lost conversation, no search.

**The proof that the turn is complete:** `rta decision` prints a decision from the stored turn and nothing
else, and compares it with the run's own trace. On FakeMeko all 233 turns hold the same decision as the trace
([test](../tests/test_decision_record.py)). After the live run, ask an MCP client connected to Meko for
`conversation_get` with the `conversation_id` (`conversation_list` shows it beside the title),
`agent_id="rta-decider"`, the signals `datapack_id` and `include_messages=true`, save the answer, and in the shell of step 1:

```sh
uv run rta decision conversation.json --event ev-01299                      # the decision, from the turn alone
uv run rta decision conversation.json --trace "$RUNS"/<run id>/trace.jsonl  # all its turns, against the trace
```

This reader calls nothing. One saved conversation normally holds 40 turns, so all 233 need the six of them (the
command takes several files). There are fewer and longer ones if Meko did not open a new one, and more if it lost
one: the turns after that are in another conversation with the same title. An answer of 40 turns is large: if the client
cuts it, ask for fewer with
`limit` and `offset`. A run started from a commit without this module logged the short turns in one
conversation: the command then says that they hold no complete decision, and nothing of this section
may be said of that run.

## What may be said afterwards

Only for a completed run, with the numbers of its own log, and without the parts it calls `INCOMPLETE`:

> On `<date>` one development world (105) ran on live Meko with rules agents: `<n>` decision turns, `<n>`
> memories, `<n>` case files stored as artifacts, six playbooks and `<n>` pattern cards indexed in the
> knowledge base. `<n>` of its 2,087 events were decided otherwise than in the same run on FakeMeko. It is a
> demonstration on one development world, not a result.

**If the same run used the database**, and the log says `(Meko AMP)` and no `INCOMPLETE: the event store`, add:

> The same run kept its events, `<n>` confirmed patterns, `<n>` cases and 2,087 decisions in Meko's PostgreSQL
> (AMP). SQL there answered the exact joins of all 2,087 events, for `<n>` of them otherwise than the code in
> process does.

**If they were two runs**, say so, and never "together" or "end to end":

> In a second run of the same world, with FakeMeko in place of Meko's memory, Meko's PostgreSQL (AMP) kept its
> events, confirmed patterns, cases and decisions and answered the exact joins.

**With another PostgreSQL** both sentences say "in PostgreSQL" and nothing of Meko or AMP beside it.

AMP is a database of its own. Our code brings its rows and Meko's memories together: do not say that Meko
joins them.

With any of these, wherever world 105 or its case W2-05 (`case-0046`) is shown: they were **chosen** because they
show a recalled pattern that counted. In the study, 30 of the 35 extra catches had an exact identifier in
the case, 3 a recalled pattern and no exact identifier, and 2 no memory evidence
([`docs/results.md`](results.md#what-memory-evidence-the-catches-had-description-no-test)). In the
development pilot, 22 of the 30 extra catches came from exact identifiers, 7 from recalled patterns and 1
from a shared signal ([`docs/detection.md`](detection.md)). The log's list also names any genuine customer
who was stopped on a recalled pattern. Do not say that live Meko finds the same memories in general, that
the reported results used it, or anything about cost.

## Remove the database

`uv run rta store drop seed-105-833ef7327576` deletes the world and every run of it. Then retire the
endpoint with the tool `amp_compute_delete`, or the whole database with `amp_cluster_delete`, which cannot be
undone. `amp_cluster_list` shows every database: a second one does not remove `rta-events-spike`, which needs
a delete of its own. Do this before 1 February 2027, when the Standard plan ends.

## What only a live try can show

The event store has run on AMP only as a load benchmark, on 11 December
([`docs/event-store.md`](event-store.md)); a whole detection run has not. So nobody knows yet whether
`amp_cluster_create` works from another client (the spike also passed a `conversation_id`, which the tool's
schema does not require), whether AMP keeps one connection open for 80 minutes, how long it takes, and
whether it treats every statement as PostgreSQL 16 does (it was 18.2). For the joins the run counts the last
one itself: `events whose exact joins SQL answered: 2087, otherwise than in process: 0`. TLS is encrypted, but `require`
does not check who the server is: its certificate did not verify against public authorities.

**What the code does not have:** a command that makes or removes an AMP endpoint, one that drops the empty
schema, and a run on the event store for any world but the tuning seeds 0 and 1 and the development worlds
100 to 119. Only `rta showcase` uses it together with live Meko.
