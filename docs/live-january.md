# January 2027: running arm C live on worlds 3, 4 and 5

The runbook for the live replication. Arm C runs once on live Meko on each of worlds 3, 4 and 5,
between 1 January 2027, 00:10 UTC, and 10 January 2027, 23:59 UTC, one world at a time, with at most
two repeats in all. The coordinator runs it on the owner's server, on the owner's go. The rules are
the [protocol](evaluation-protocol.md)'s ("How many worlds run live", "Runs and reruns"); the code is
described in [`docs/live-runs.md`](live-runs.md). Where this page and the protocol disagree, the
protocol wins. All times are UTC.

## On the day

Everything a world needs, in order, in one `bash` shell on the server. The table
["Before the first world"](#before-the-first-world-in-december) must hold first. If a step shows anything
else than what is said under it, stop there and look it up [below](#when-something-goes-wrong): before step 3
no run is logged and no quota is spent.

**0. The shell and the world.** The only lines that change from world to world:

```sh
cd ~/live-january
export RTA_CLAUDE_HOME="$HOME/.rta/claude-january"
RUNS="$PWD/data/generated/live-runs"; mkdir -p "$RUNS"
SEED=3; TRY=1        # the world: 3, then 4, then 5; its first start is 1, each new start of it the next number
DONE=0; REPEATS=0    # worlds that are over, completed or lost; repeats started, the automatic ones too
git rev-parse HEAD; git status --short
```

- The commit noted in December, and nothing after it.

**1. May it start?** About a minute. This makes two empty datapacks on Meko.

```sh
uv run rta live runs
uv run rta live check --seed "$SEED" --connect --try-datapacks
```

- The world before is `completed`, or lost for good (the table below), and no run is `running`.
- Every line says `ok`, also `connection` and `new datapacks`. The last line begins with `World 3 may start.`
- Only when the datapacks run short: leave out `--try-datapacks`, and there is no line `new datapacks`
  ([when, and what must hold then](#if-meko-makes-no-new-datapacks)).

**2. The portal.** Read January's four counters on the portal's usage page and put them in the places of
`<t>`, `<s>`, `<c>` and `<a>`.

```sh
uv run rta budget reconcile --ledger ~/.rta/meko-ledger.jsonl --worlds-done "$DONE" --repeats-used "$REPEATS" \
  --portal turns=<t> --portal memory_search=<s> --portal context_search=<c> --portal memory_add=<a> \
  --out "$RUNS/reconcile-$SEED-$TRY.json" | tee "$RUNS/reconcile-$SEED-$TRY.txt"
```

- `The world may start.` and, as the last line, the `--cost` and `--portal` options. Step 3 takes them from
  the file.

**3. Start it,** right after steps 1 and 2.

```sh
systemd-run --user --collect --unit="rta-live-$SEED-$TRY" --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_CLAUDE_HOME="$RTA_CLAUDE_HOME" \
  --property=StandardOutput=append:"$RUNS/live-$SEED-$TRY.log" \
  --property=StandardError=append:"$RUNS/live-$SEED-$TRY.log" \
  "$PWD/.venv/bin/rta" run --seed "$SEED" --memory patterns --agents model --live-confirm \
  --out "$RUNS" $(tail -n 1 "$RUNS/reconcile-$SEED-$TRY.txt")
```

- `Running as unit: rta-live-3-1.service`. That says only that the service began, not that the run did.

**4. Five minutes later, and whenever you like:**

```sh
uv run rta live runs
tail -n 5 "$RUNS/live-$SEED-$TRY.log"
```

- The world is listed as `running`, with two datapacks. If it is not listed, the log says why.

**5. When it has ended,** after about two hours, give step 4 again and keep a copy:

```sh
cp -r "$RUNS" "$HOME/live-january-copy-$SEED-$TRY"
```

- The world is `completed`, perhaps after one failed run and its repeat. If so, set `SEED`, `DONE` and `REPEATS`,
  and `TRY=1`, and go on with step 1 for the next world.

After the third world, read the portal once more and go to
["what to publish"](#the-same-day-what-to-publish).

## Before the first world, in December

Give the commands in the new checkout, after `export RTA_CLAUDE_HOME="$HOME/.rta/claude-january"`: the
checks of the model empty that folder first, and the default one may serve another run.

| What must hold | The command that shows it |
|---|---|
| **A checkout of its own**, at one reviewed commit of `main` that has this page. All three worlds run from it, and nobody pulls, syncs or edits in it until the last one is done. | `git clone https://github.com/surovytobias7/remember-the-attacker.git ~/live-january`, `cd ~/live-january`, `git checkout --detach <commit>`, `uv sync --frozen`; then `git status --short` prints nothing. Note what `git rev-parse HEAD` prints: before every world it must print the same |
| **The arm is the frozen one**, and the January path works offline | `uv run pytest -q tests/test_arm_c_drift.py tests/test_freeze.py tests/test_model_mode.py tests/test_live_january.py` passes (two to four minutes) |
| **The settings**: `RTA_MEKO_MODE=live`, the Meko key, the two development datapacks, both `RTA_MEKO_METER_*` settings `false`, and the Claude token ([`docs/live-day.md`](live-day.md), section 1) | `uv run rta config` shows the mode, the key and the datapacks; `uv run rta model check` prints `login: token`; `rta live check` (below) prints no `metering` note |
| **The study's reservation** is in the ledger. It writes only the local ledger; given again, it replaces the reservation with the same one. | `uv run rta live reserve --month 2027-01 --worlds 3 --repeats 2 --cost turns=273 --cost memory_search=273 --cost context_search=273 --cost memory_add=275` |
| **Nothing local would refuse the world** | `uv run rta live check --seed 3`: every line says `ok`, or `later` for the time |
| **The model and Meko answer** (one small model call, one Meko conversation, no quota) | `uv run rta live check --seed 3 --connect` |
| **Meko makes new datapacks** (two, which nothing uses; no quota) | `uv run rta live check --seed 3 --connect --try-datapacks`. If it says `NO`, see [the next section](#if-meko-makes-no-new-datapacks) |
| **There is room for them.** The plan holds 50 datapacks and never resets them. Five runs need ten, and one check before each world six. | The portal lists at most 34. That leaves none for a check that has to be given again. With more, tell the owner; the runs [come before the checks](#if-meko-makes-no-new-datapacks) |
| **A service outlives the login session.** Without lingering, systemd may end it when the last session closes. | `loginctl show-user "$USER" -p Linger` says `yes`; if not, `loginctl enable-linger` (no sudo) |
| **The server stays up**: clock synchronised, no reboot waiting, disk free | `timedatectl show -p NTPSynchronized` says `yes`; `ls /var/run/reboot-required` finds nothing; `df -h ~ /tmp` shows 2 GB free or more on both |
| **Nothing else of ours calls Meko**, such as a service that watches it or makes datapacks | `systemctl --user list-units --type=service --state=running` names no such service |

Take `<commit>` from `main`, not the tag `tuning-freeze`. The arm is the same in both, which
`tests/test_arm_c_drift.py` checks. The tag's live path lacks the checks that keep a dead login, an
unreachable Meko or a world started out of turn from costing a run, and the tag has no `rta live check`.

## If Meko makes no new datapacks

This is the likeliest way to lose a world that we know of. On 22 December 2026 Meko refused every new datapack
for hours, and the report of it was still open a day later
([yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589)). A run makes its own two after it is logged,
and the protocol gives a run whose datapacks cannot be made no repeat ("Runs and reruns"). So one refusal costs
the world its only run, and the check that `rta run` makes by itself does not try this call.

- **Start no world while `--try-datapacks` says `NO`.** Such a check costs no run and no quota, but if it says
  `1 of 2 made`, it has used up one datapack. Give it again some hours later, and tell the owner on the first day.
- **After a `NO`, one `ok` is not enough.** Wait an hour, check again, and go on with step 2 right after the second `ok`.
  Each `ok` takes two of the 50 datapacks. Keep two free for every run that may still come, repeats included.
- **When only those are left, try no more datapacks.** Give step 1 without `--try-datapacks`. Go on if the last
  such check said `ok` today or yesterday. After a `NO`, or a run that got no datapacks, the last two must have said
  it, an hour apart. If not, start nothing and tell the owner: nothing shows then that Meko makes datapacks.
- **An `ok` is no promise.** Meko may still refuse the run's own two a minute later. If it does, that world is
  lost: start no other world until the check has said `ok` twice, an hour apart.
- **The three worlds fit into one day,** without a repeat. So waiting costs little until 8 January. Start nothing after 20:00 on
  10 January. A world that never started is reported as incomplete, as the protocol says.

## What must not run beside it

- **Any other Meko traffic** on the account: another checkout, a live test, the demo on live Meko, the
  portal's own tools, a service that watches Meko.
- **Any `rta` command that empties the same `RTA_CLAUDE_HOME`.** That is every start of a model run, and
  also `rta model check`, `rta model pin` and `rta model smoke`, although the first two call no model.
  It would take the folder away from the run and fail it. January has a folder of its own for this
  reason; while a world runs, give no `rta model` command with it. (`rta live check --connect` empties
  the folder too, but it is refused while a live run goes on.)
- **Any other live run between a failed run and its repeat.** `rta run` refuses it.
- **Agents, test suites and recordings.** Everything started from a T3 session shares one memory
  limit. The service below is outside it, but it shares the processors, the disk and, with other
  Claude agents, the subscription's usage limit.

## About these commands

- **A refusal shows only in the log.** `systemd-run` returns at once. Before the run is listed, the log can also
  name a pause for the usage limit.
- **`TRY` names the files and the unit.** A new start of the same world takes the next number, a new check and
  a new portal reading, so nothing of the earlier start is overwritten.
- **The portal's counters** have shown 0 so far, whatever was called. Enter what January shows. Make sure that
  it is not December's count: a number above the ledger's is written into the ledger for the whole month.
- **The ledger file** is `~/.rta/meko-ledger.jsonl` unless `RTA_LEDGER_FILE` names another. A service
  does not see the shell's variables. Give a path such as `RTA_LEDGER_FILE` with a `--setenv` of its
  own. The Meko key and the Claude token belong in the secrets file, never on a command line.
- **Watching it** disturbs nothing: `systemctl --user status rta-live-3-1`, `uv run rta live runs`,
  `uv run rta usage`. The run's model calls so far are the lines with `"event": "attempt"` in
  `data/generated/model-calls/<run id>.jsonl`; the tuning worlds took 297 and 343.

## How long it takes

The live tuning runs took 1 h 53 min (world 0) and 2 h 10 min (world 1)
([`docs/tuning-results.md`](tuning-results.md)). Plan three hours per world. A failed run with its
repeat can take twice that, and a usage-limit pause some hours more.

| Day | Plan |
|---|---|
| Until Thu 31 Dec | The table above. |
| Fri 1 Jan | No run. The month's counters start again; read the portal. |
| Sat 2 Jan | World 3, started in the morning. |
| Sun 3 Jan | World 4. |
| Mon 4 Jan | World 5. |
| Tue 5 to Sat 9 Jan | Room for delays and for repeats that had to wait. |
| Sun 10 Jan | Start nothing after 20:00: that is three hours and a margin. At 23:59 a run that is not done fails and is not repeated. |

## When something goes wrong

Decide from `uv run rta live runs` and the end of the log, never from whether the service still
exists: systemd drops it after every ending, a good one too. Every new start goes through
[steps 0 to 3](#on-the-day) again, with the next `TRY`.

| What you see | What it means | What to do |
|---|---|---|
| `NO    new datapacks` from `rta live check` | No run started. If the line says `1 of 2 made`, one datapack is used up. A run started now would be lost. | [Wait](#if-meko-makes-no-new-datapacks). |
| Any other line with `NO` from `rta live check` | No run started and no quota is spent. `rta run` would refuse the world too. | If a row below has the line's message, do what it says. If not, mend what the line names and give step 1 again. |
| `Do not start the world.` from `rta budget reconcile` | The ledger is unchanged and nothing was spent. The `Refused:` line says why, and the `--out` file holds the refused result. | Do not start it. Check the reading and the time, and reconcile again. If a balance is short or a bucket is used up, tell the owner. |
| `live run refused (nothing was spent)`: the model is not ready, Meko does not answer, a file or a setting, another live run is going | No run started. The world still has its run or its repeat. | Mend what the line names, then start the same world again. |
| The same, before the world's **first** run, with `the month's balance in … is below the run's allocation` or `cannot be spent this month` | No run started. The world still has its run, but the month cannot pay for it. | Stop and tell the owner. |
| The same, with `failed and its repeat comes first` | Another world's repeat is waiting. | Start the world that the line names, not this one. |
| The same, with `already has a complete live run` | The world is done. | Go on with the next world. |
| The same, with `has had its one repeat`, `not repeated`, `another live run started after it`, `had their 2 repeats` or `does not run past the end date`; or, when a **repeat** was due, `the month's balance in … is below the run's allocation` or `cannot be spent this month` | Final. The world has no complete run and gets none. | Do not start it again. Go on with the next world, if there is time, and report this one as incomplete. |
| `differs from rta/detect/model_pin.json` | The installed CLI or the checkout is not the frozen one. | Put the pinned CLI ([`docs/model-mode.md`](model-mode.md), "Keeping the CLI fixed during the study") or the right commit back. Never `rta model pin`, whatever the message says: a new pin is not the frozen arm. |
| A failed run, then its repeat `completed` | The world is complete. One of the two repeats is used. | Go on. Add 1 to `REPEATS`. |
| `its repeat has not started and is still to run` | The model or Meko stopped answering. | Mend it, then start the same world again before any other live run. That is the repeat. |
| `never ended` in `rta live runs` | The process died: it was killed, or the server restarted. The run counts as failed. No lock is left behind. | Look at `df -h ~ /tmp` first, whatever the log says: a full disk also stops the log. Free space if one is full. If the line says `first`, start the same world again: that is its repeat. If it says `repeat of`, the world has no complete run. |
| `rta live runs` shows the world's `first` run as `failed` and no repeat after it, and neither it nor the log has a message of the next two rows | The run has had no repeat yet: it was interrupted, its process died during it or after it, or the repeat was refused before it started. | Mend what the log names, if it names anything, then start the same world again before any other live run. That is its repeat. If `rta run` refuses it, nothing is spent, and the rows above say whether the refusal is final. |
| A failed run with `new datapacks could not be made` | Final. The world has no complete run. | Do **not** go on yet: the next world would meet the same fault. [Wait](#if-meko-makes-no-new-datapacks), and report this world as incomplete. |
| In the log or in `rta live runs`, a failed run with `already served another run`, `the end date` or `not repeated:`; or a run and its repeat both `failed` | Final. The world has no complete run. | Go on with the next world, if there is time, and report this one as incomplete. |
| A failed run with `a Meko call failed:` or a write in doubt | Meko refused or lost a call. The command repeats the world once by itself, unless the log says `its repeat has not started` or `not repeated:`. | Nothing until the repeat has ended; with one of those two messages, see its row. A conversation that Meko loses is opened again without a failure and shows nowhere in the log. |
| A pause for the usage limit in the log | The run waits for the reset and goes on. | Nothing, if it can still finish: a pause that ends after 20:00 on 10 January probably costs the world, so tell the owner. |
| A refusal by Meko's own quota | Meko closed that bucket. The ledger keeps it closed for every world until the month ends. | Stop and tell the owner. |
| The portal shows **more** than the ledger | Something else used the account, or Meko counts something that the ledger does not. | Read the portal again, look for other traffic and tell the owner. If `rta budget reconcile` still says that the world may start, it may: the protocol takes the larger count. `rta run` writes that count into the ledger for the whole month and nothing takes it back, so never give it a number you have not checked. |
| `degraded gateways:` in the log, run `completed` | Some calls to Meko were refused here, and the run went on without them. The `reason` in `degradations` in the run's `live.json` says why. `ledger: run budget for …`: the world used up its own allocation. `the quota ledger is unreadable or cannot be written`: a fault of this server, such as a disk that was full for a moment. | The run is kept as it is and is not repeated, and the report says why it degraded. After a fault of the server, tell the owner and mend it before the next world. |
| A result nobody hoped for | A result. | Never a reason to repeat. `--live-rerun` is refused here. |

Never stop the service by hand: a stopped run is a failed run.

## The same day: what to publish

1. For each complete world, the agreement of live Meko and FakeMeko
   ([`docs/agreement.md`](agreement.md)), from the same checkout. It reads files only:

   ```sh
   uv run rta agreement --frozen --seed 3 --live data/generated/live-runs/<run id> \
     --fake <reported runs>/seed-3-memory-patterns-model
   ```

   `<reported runs>` is the folder of the 120 reported runs ([`docs/reported-runs.md`](reported-runs.md)).
   If that run's folder has a `failure.json`, take `<reported runs>/repeat/seed-3-memory-patterns-model`.
2. In one pull request, the numbers in [`docs/results.md`](results.md) first: retrieval hit@3 and
   decision agreement per world, degradations, repeats, and every world that has no complete run. They
   are descriptive. No test and no claim of the study rests on them. hit@3 cannot fail in these worlds
   ([why](agreement.md#what-hit3-cannot-say)): say so beside it, and give every measure of live Meko's
   own search that the same report prints, whatever it shows.
3. In the same pull request, the sentences that still call the replication planned:

   | Where | What |
   |---|---|
   | [`docs/submission.md`](submission.md) | one sentence |
   | [`docs/results.md`](results.md) | "Limitations" and the list of what was not run |
   | [`docs/meko-features.md`](meko-features.md) | "What has run where", the paragraph on live Meko |
   | [`docs/walkthroughs-reported.md`](walkthroughs-reported.md) | "World 3 is used again" |
   | [`docs/live-evidence.md`](live-evidence.md) and `rta/eval/live_evidence_page.py`, which writes it | "Limits": change both alike, a test compares them |
   | [`docs/video-script.md`](video-script.md) | the section "One more sentence after the January run" |
   | [`docs/live-day.md`](live-day.md) | its introduction and section 7 |
   | [`docs/tuning-freeze.md`](tuning-freeze.md) | "Current state" and row L1 |
   | [`docs/evaluation-harness.md`](evaluation-harness.md) | "Not covered yet", if the report now has these runs |
   | `rta/ui/results_app.py` | the results page of the demo |
   | `rta/memory/fake.py` | the text at its head |
   | this page | its introduction |

   `git grep -n "lanned for January\|January 2027"` finds them, and also lines that stay true.
   Judging is 18-24 January, so merge this before it.
4. Once the [live showcase](live-showcase.md) has run, these change too: the showcase's own page,
   [`docs/meko-usage.md`](meko-usage.md), [`docs/meko-features.md`](meko-features.md), [`docs/detection.md`](detection.md),
   [`docs/playbooks.md`](playbooks.md) and [`docs/retrieval-gaps.md`](retrieval-gaps.md)
   (`git grep -n "live-showcase.md"`). [Publishing live runs](publishing-live-runs.md) has the command that writes
   its result, and every sentence that changes.

The submission is due on 17 January, 23:59 PT (18 January, 07:59 UTC), a week after the end date.
