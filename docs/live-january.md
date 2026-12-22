# January 2027: running arm C live on worlds 3, 4 and 5

The runbook for the live replication. Arm C runs once on live Meko on each of worlds 3, 4 and 5,
between 1 January 2027, 00:10 UTC, and 10 January 2027, 23:59 UTC, one world at a time, with at most
two repeats in all. The coordinator runs it on the owner's server, on the owner's go. The rules are
the [protocol](evaluation-protocol.md)'s ("How many worlds run live", "Runs and reruns"); the code is
described in [`docs/live-runs.md`](live-runs.md). Where this page and the protocol disagree, the
protocol wins. All times are UTC.

## Before the first world, in December

Give the commands in the new checkout, after `export RTA_CLAUDE_HOME="$HOME/.rta/claude-january"`: the
checks of the model empty that folder first, and the default one may serve another run.

| What must hold | The command that shows it |
|---|---|
| **A checkout of its own**, at one reviewed commit of `main` that has this page. All three worlds run from it, and nobody pulls, syncs or edits in it until the last one is done. | `git clone https://github.com/surovytobias7/remember-the-attacker.git ~/live-january`, `cd ~/live-january`, `git checkout --detach <commit>`, `uv sync --frozen`; then `git status --short` prints nothing |
| **The arm is the frozen one**, and the January path works offline | `uv run pytest -q tests/test_arm_c_drift.py tests/test_freeze.py tests/test_model_mode.py tests/test_live_january.py` passes |
| **The settings**: `RTA_MEKO_MODE=live`, the Meko key, the two development datapacks, both `RTA_MEKO_METER_*` settings `false`, and the Claude token ([`docs/live-day.md`](live-day.md), section 1) | `uv run rta config`; `uv run rta model check` prints `login: token` |
| **The study's reservation** is in the ledger. It writes only the local ledger; given again, it replaces the reservation with the same one. | `uv run rta live reserve --month 2027-01 --worlds 3 --repeats 2 --cost turns=273 --cost memory_search=273 --cost context_search=273 --cost memory_add=275` |
| **Nothing local would refuse the world** | `uv run rta live check --seed 3`: every line says `ok`, or `later` for the time |
| **The model and Meko answer** (one small model call, one Meko conversation, no quota) | `uv run rta live check --seed 3 --connect` |
| **A service outlives the login session.** Without lingering, systemd may end it when the last session closes. | `loginctl show-user "$USER" -p Linger` says `yes`; if not, `loginctl enable-linger` (no sudo) |
| **The server stays up**: clock synchronised, no reboot waiting, disk free | `timedatectl show -p NTPSynchronized`; `ls /var/run/reboot-required` finds nothing; `df -h ~` |

Run it from `main`, not from the tag `tuning-freeze`. The arm is the same in both, which
`tests/test_arm_c_drift.py` checks. The tag's live path lacks the checks that keep a dead login, an
unreachable Meko or a world started out of turn from costing a run.

## What must not run beside it

- **Any other Meko traffic** on the account: another checkout, a live test, the demo on live Meko, the
  portal's own tools.
- **Any other `rta` command that calls the model** with the same `RTA_CLAUDE_HOME`: each start empties
  that folder. The commands below give January a folder of its own.
- **Any other live run between a failed run and its repeat.** `rta run` refuses it.
- **Agents, test suites and recordings.** Everything started from a T3 session shares one memory
  limit. The service below is outside it, but it shares the processors, the disk and, with other
  Claude agents, the subscription's usage limit.

## Each world: 3, then 4, then 5

```sh
cd ~/live-january
export RTA_CLAUDE_HOME="$HOME/.rta/claude-january"
RUNS="$PWD/data/generated/live-runs"; mkdir -p "$RUNS"

uv run rta live runs                       # the world before is completed, and nothing is running
uv run rta live check --seed 3             # every line ok; the run itself asks the model and Meko
# Now read the four counters in the Meko portal.
uv run rta budget reconcile --ledger ~/.rta/meko-ledger.jsonl --worlds-done 0 --repeats-used 0 \
  --portal turns=<t> --portal memory_search=<s> --portal context_search=<c> --portal memory_add=<a> \
  --out "$RUNS/reconcile-3.json"           # its last line is <options>

systemd-run --user --collect --unit=rta-live-3-1 --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_CLAUDE_HOME="$RTA_CLAUDE_HOME" \
  --property=StandardOutput=append:"$RUNS/live-3.log" --property=StandardError=append:"$RUNS/live-3.log" \
  "$PWD/.venv/bin/rta" run --seed 3 --memory patterns --agents model --live-confirm \
  --out "$RUNS" <options>
```

- **The next worlds:** change the seed, `--worlds-done` and the 3 in each file and unit name. Count
  every repeat so far in `--repeats-used`.
- **The ledger file** is `~/.rta/meko-ledger.jsonl` unless `RTA_LEDGER_FILE` names another. A service
  does not see the shell's variables: give each `RTA_` variable that is not in the secrets file with
  its own `--setenv`.
- **Watching it** disturbs nothing: `systemctl --user status rta-live-3-1`, `tail "$RUNS/live-3.log"`,
  `uv run rta live runs`, `uv run rta usage`. The run's model calls so far are the lines with
  `"event": "attempt"` in `data/generated/model-calls/<run id>.jsonl`; the tuning worlds took 297 and
  343.
- **When it ends:** the log says `completed`, `uv run rta live runs` agrees, and the portal is read
  again. Copy the folder `data/generated/live-runs` to a second place.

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
| Sun 10 Jan | The last start that can finish is at about 20:00. At 23:59 a run that is not done fails and is not repeated. |

## When something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| `live run refused (nothing was spent)` | No run started. The world still has its run, or its repeat. | Mend what the line names. Start the same world again. |
| `differs from rta/detect/model_pin.json` | The installed CLI or the checkout is not the frozen one. | Put the pinned CLI ([`docs/model-mode.md`](model-mode.md), "Keeping the CLI fixed during the study") or the right commit back. Never `rta model pin`, whatever the message says: a new pin is not the frozen arm. |
| A failed run, then its repeat `completed` | The world is complete. One of the two repeats is used. | Go on. Add 1 to `--repeats-used`. |
| `its repeat has not started and is still to run` | The model or Meko stopped answering. | Mend it, then start the same world again before any other live run. That is the repeat. |
| The service is gone, the server restarted, or `rta live runs` says `never ended` | The run counts as failed. No lock is left behind. | Start the same world again, with the same costs and a new unit name (`rta-live-3-2`). That is the repeat. |
| `no further repeat`, or a run and its repeat both `failed` | The world has no complete run. | Do not try again. Go on with the next world and report this one as incomplete. |
| `not repeated: the reported runs had their 2 repeats` | Both repeats of the study are used. | The same. |
| A pause for the usage limit in the log | The run waits for the reset and goes on. | Nothing. |
| A refusal by Meko's own quota | Meko closed that bucket. The ledger keeps it closed for every world until the month ends. | Stop and tell the owner. |
| The portal shows **more** than the ledger | Something else used the account. | Stop before `rta run`: it writes the larger count into the ledger for the whole month, and that cannot be undone. |
| Degraded gateways in the output, run `completed` | The world used up its own allocation. | Nothing. The run is kept as it is, and the report says so. |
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
   are descriptive. No test and no claim of the study rests on them.
3. In the same pull request, the sentences that still call the replication planned: `README.md`
   ("Results"), [`docs/submission.md`](submission.md) (three places),
   [`docs/results.md`](results.md) ("Limitations" and the list of what was not run),
   [`docs/walkthroughs-reported.md`](walkthroughs-reported.md), [`docs/video-script.md`](video-script.md)
   (the narration), [`docs/live-day.md`](live-day.md) (its introduction and section 7),
   [`docs/tuning-freeze.md`](tuning-freeze.md) ("Current state") and
   [`docs/meko-usage.md`](meko-usage.md). `git grep -n "lanned for January\|January 2027"` finds them.

The submission is due on 17 January, a week after the end date.
