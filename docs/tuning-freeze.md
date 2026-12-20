# Tuning freeze: checklist and plan (completed)

The [evaluation protocol](evaluation-protocol.md) asks for many things to be frozen, pinned,
measured or recorded at or before the tuning freeze commit. After that commit, the reported worlds
(seeds 3-22; seed 2 is burned, see the protocol's "Worlds") may be generated and the confirmatory
runs made. This page lists those items, the runs
that must come first, a dated plan to the 17 Jan 2027 deadline, the owner's decisions and the gaps
found in the protocol on the way. It changes nothing: the protocol stays binding, and where this
page and the protocol disagree, the protocol wins. The owner made every decision of section 4 on
13 Dec 2026, and the protocol's Changes entry of that date ("the owner's decisions before the
tuning freeze") amended the protocol for them and for the gaps of section 5 it closes; where this
page quotes the protocol, it quotes the amended text.

**Current state:** the tuning freeze was made on 17 Dec 2026 by PR #81 (tag `tuning-freeze`, merge
commit `bebcd298`), which added the [freeze record](freeze-record.md),
[`rta/tuning-freeze.json`](../rta/tuning-freeze.json). All 120 reported runs (six arms on worlds
3-22) then ran on FakeMeko and are scored in [the results](results.md). The descriptive live
replication of arm C on worlds 3-5 is planned for January 2027. The rest of this page is the plan
as it was written before the freeze, with the inventory's status column brought up to date; see
also [tuning results](tuning-results.md) and the state note in section 3.

When this plan was written, on 14 Dec 2026 (`main` at `cd79fbd`), nothing was frozen and no arm had run on live Meko.
Every arm run between 12 and 14 Dec 2026 used rules agents on FakeMeko. One earlier run used model agents:
seed 0 in arm C's shape, at commit `0c7234a`, before the pinned configuration existed (protocol,
Changes, 12 Dec 2026, the wave-3 disclosure and "how model arms run"). After that run, model mode
([`docs/model-mode.md`](model-mode.md)) had made one 20-call smoke run and had run no world. `rta run`
can now run arm B's and arm C's shapes on live Meko for the tuning and development worlds
([`docs/live-runs.md`](live-runs.md), [`docs/live-tuning.md`](live-tuning.md)); the owner's steps for
the first live session are in [`docs/live-day.md`](live-day.md).

## Summary

1. **No N_live fits the quota at today's call counts.** Arm C makes one `memory_search` and one
   `context_search` per case update with a signal: 226 and 272 of each on tuning worlds 0 and 1
   (below, "Measured for this plan"). The research report's estimate was about 100. An allocation is
   then about ⌈1.25 × 273⌉ = 342 per bucket, and even N_live = 8 needs about 3,920 calls against a
   cap of 2,500. Under step 6 of "How many worlds run live", the primary test then runs on FakeMeko,
   and arm C runs live on about 3 worlds as a descriptive replication. A live primary test would
   have needed the per-world cost cut to about 160 per bucket, or more quota; on 13 Dec 2026 the
   owner fixed the primary test on FakeMeko instead (decision 2).
2. **The live tuning path, the live replication, τ(C, live)'s fit and the FakeMeko entry point for the reported runs exist.**
   `rta run --live-confirm` runs a guided live tuning run of seed 0 or 1 (the time-to-searchable
   measurement, the tuning waits, a refused poll failing the run) and a live development run
   (seeds 100-119; `--measure-searchable` gives M), with new datapacks, probes, allocations,
   reconciliation, repeats and the live-run log; `rta searchable` and `rta budget` derive what the
   freeze records. After the freeze, `rta run --seed <3-22> --live-confirm` runs arm C on the record's
   live replication worlds with their settle waits (L1, L12; `rta/detect/replication.py`), and `rta tau` fits τ(C, live) from the two live tuning runs' records
   (A8). After the freeze, `rta reported` runs every arm on the
   reported worlds on FakeMeko, with a new run id and new datapacks per run and one immediate
   repeat of a failed run (W5, F8, R6, G6; [`docs/reported-runs.md`](reported-runs.md)), and the
   frozen report states the number of degraded worlds (B12). Whether the ledger meters the poll
   tools decides the poll budget (L8). The isolated test could not tell, so both are left unmetered
   on Meko's documentation ([change of 15 Dec 2026](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md)):
   S comes out as 1 on the balance of that day, and the live tuning runs measure
   time-to-searchable (about 6-10 hours per world). Only if `memory_get_all` had to be metered
   would S be 0 (section 2): the runs would then measure nothing, wait 10 minutes per case update
   (about 38 and 46 hours per world), and `rta searchable --final` would report that the settle-time
   assumption failed.
3. **Live tuning should finish in December, from code that no longer changes.** The protocol on
   `main` (Poll budget, "Polls and the named month", since 13 Dec 2026) plans the polling live
   tuning runs for December 2026, makes no poll from 31 Dec 2026 23:50 UTC, and never names a month
   in which a poll was made or counted. A live tuning run in January is still allowed, but without
   polls; if none was measured in December, the settle-time assumption has failed. Its own cost
   (about 500 calls per search bucket for both worlds) would also leave January, the named month
   that follows from December polls, room for at most two live worlds. December's balance covers
   the immediate repeats an infrastructure failure needs, or about one rerun of both worlds after a
   change. Any change to arm code after them requires rerunning them (step 1). So all arm code, and
   the code that unlocks the reported worlds, should merge before the tuning runs.
   The freeze commit itself should then only record values. If the settle-time assumption fails in
   tuning, the live runs wait 20 minutes per case update, about 75-91 hours per world, and three
   descriptive live worlds may not finish by an early-January end date.
4. **The calendar is tight, and one rule conflicts with the deadline.** With the polls in December,
   as the protocol plans, the named month is January 2027 (step 3). December could be named only if
   no poll were made in it, and at the estimated durations it would also leave too little time
   (decision 1).
   The protocol let a run complete until 23:59 UTC on 31 Jan (step 8), two weeks after the
   submission is due. On 13 Dec 2026 the owner chose January as the named month and an early-January
   end date (proposed: 10 Jan) that is also the missing-pair cutoff (decisions 1 and 3), and the
   protocol was amended before the freeze to say so.
5. **Model usage is large and its limit is unknown.** Tuning and confirmatory runs need about
   34,500 Opus calls through the subscription, D's and D-naive's tuning runs included (step 4 needs
   their usage): about 19 hours of calls at 4 at a time, plus usage-limit pauses nobody had measured
   yet (the reported runs later had some; see [results](results.md), "Limitations"). The protocol also requires a τ for every arm; under decision 4 (a), which the owner
   accepted, `rta run --fit --poisoning` fits D's and D-naive's from their tuning runs, at no
   extra call.
6. **`rta eval --frozen` evaluates frozen runs** (R6): it reads the frozen cutoffs and the existing
   run records, with no replay and no refit, so the single-replay rule holds. The records it reads
   are those `rta reported` writes (point 2).

## 1. Inventory

Status values: **done** (exists on `main` and was frozen by the commit as it is), **partly**
(some of it exists), **missing**. "Freeze record" means the committed record of
[decision 5](#4-owner-decisions), [`rta/tuning-freeze.json`](../rta/tuning-freeze.json) (PR #81). Quotes are from the protocol, with its section.

### Worlds and what the arms see

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| W1 | Reported seeds refused until the freeze, then unlocked | Worlds: "the generator refuses them until then" | That seeds 3-22 were never generated before (seed 2 was, by tests, so it is burned and refused forever); the unlock | `rta/world/generator.py` `check_seed`; refusals in `rta/detect/run.py`, `rta/eval/harness.py` `run_eval`, `rta/commands/model.py` | done: every refusal, and the unlock gated on the freeze record (`rta.freeze.unlocked_seeds`) |
| W2 | Generator version | Runs and reruns: "The world generator version ... printed with every result table" | `world-v1.1` and the golden digests of seeds 0-1 | `GENERATOR_VERSION` in `generator.py`; freeze record | done (version and report header, R1) |
| W3 | Wave 3 shown after the freeze | Worlds; Secondary results (H2) | Switch from waves 1-2 to all waves for reported worlds only | `shown_waves` in `rta/detect/score.py` (`PRE_FREEZE_WAVES` for tuning and development worlds; every wave for reported worlds the valid record unlocks); `run_eval` selects the waves with `shown_waves(seeds)` | done: waves 1-2 before the freeze; all waves for the reported worlds the record unlocks (`shown_waves`) |
| W4 | Inputs, labels kept out, open-loop replay, same-time order | What each arm sees: "Inputs", "Labels", "Open-loop replay", "Same-time order" | Nothing new; frozen by the commit | `rta/detect/feed.py`, `rta/replay.py`, `rta/detect/pipeline.py` | done |
| W5 | State reset per run: new datapacks made with `datapack_create`, never reused (decision 6), write index cleared, new run id, no cached answers (decision 7) | What each arm sees: "Each arm starts each world empty"; "A datapack is never cleared and used again" | Datapack ids and run id per run | FakeMeko: a new instance per replay. Live: the live path (`rta/detect/live.py`) makes new datapacks with `datapack_create` (`MemoryGateway.create_datapack`) and a new run id per run and per repeat (`new_run_id`: the arm's id, the UTC start and a random suffix), and refuses the shared answer cache. Reported runs on FakeMeko: `rta reported` (`rta/detect/reported.py`, [`docs/reported-runs.md`](reported-runs.md)) gives every run and repeat a new run id (the arm's id `run_id_for`, the UTC start and a random suffix), a new FakeMeko instance with new datapacks made in it with `datapack_create` and probed empty, a new empty write index per gateway and no cached answers (the answer cache is keyed by the run id; a shared cache or a client that is not strict is refused), and records the run id and datapack ids in each summary. Other FakeMeko runs (`rta run`, `rta eval`, pilots) keep fixed run ids (`seed-<n>-memory-<mode>-<agents>`, plus `-poisoning-<governed|naive>`; `run_id_for` in `rta/detect/run.py`) | done: live path and reported FakeMeko runs; all 120 reported runs made ([results](results.md)) |

### Model and CLI

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| M1 | Full model id | Model calls: "pins the full model id (never an alias such as `opus`)" | `claude-opus-5-5` | `rta/detect/model_pin.json` `model` | done |
| M2 | CLI version | Model calls: "the CLI version" | `2.1.346` | `model_pin.json` `cli_version`; owner's pinned copy via `RTA_CLAUDE_EXECUTABLE` | done (pin); the pinned copy is an owner step |
| M3 | System prompts and tool settings | Model calls: "the system prompts and the tool settings" | Prompt and schema hashes, flags | `rta/detect/agents.py`; `model_pin.json` `system_prompt_sha256`, `schema_sha256`, `flags` | done |
| M4 | Isolated CLI configuration and one hash per agent | Isolated CLI configuration: "pinned in the tuning freeze commit, together with one expected hash per agent" | Settings, variables, init message, `config_sha256` per agent | `rta/detect/claude_cli.py`; `model_pin.json` | done |
| M5 | The parts left out of the hash, named | Isolated CLI configuration: "the freeze commit names them all" | Case input, both directories' paths, session id, login, date; that no backend value (run id, datapack ids, address) enters a prompt | Listed in [`docs/model-mode.md`](model-mode.md); freeze record | done: freeze record `hash_exclusions` |
| M6 | Effort | (model-mode Changes entry of 12 Dec 2026) | `medium` | `model_pin.json` `effort` | done |
| M7 | Version and hash checked and logged at every run's start | Isolated CLI configuration: "Every run checks the CLI version and the hash at its start and logs both" | Per run | `rta/detect/model_client.py`; `summary.json` `stats.model.pin` | done |
| M8 | Answering model logged; another model fails the run | Model calls | Per call | `claude_cli.py`, attempt log | done |
| M9 | The structured-answer-only prompt tried live | (not a protocol item; model-mode "Caveats") | Token counts and call time with the current prompt | `rta model smoke` | done: smoke run of 15 Dec 2026 and every tuning run ([results](tuning-results.md), "Model usage") |
| M10 | Setup-token login | (not a protocol item; model-mode "The login") | Nothing; an owner step | Secrets file `RTA_CLAUDE_OAUTH_TOKEN` | done: every tuning run used it |

### Arms, policy and cutoffs

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| A1 | Prefilter | Operating point: "prompts, prefilter, step-up rule ... are frozen" | Frozen by the commit | `rta/detect/features.py` | done |
| A2 | Step-up rule, the same for A and C | Decisions and flags: "The step-up rule is part of the frozen policy" | A score of 50 or more in an open case, below τ | `STEP_UP_AT` in `rta/detect/pipeline.py` | done |
| A3 | Memory reads and verification | What each arm sees; Measuring time-to-searchable: "the arm's frozen top-k" | Top-k 3, 10 when a corroboration is possible; tempo 1.5× plus 30 min; 4 steps over 3 channels; corroboration weight 2 and window 7 days | `RECALL_LIMIT` defined and used in `rta/detect/memory.py`; `CORROBORATION_LIMIT` and `CORROBORATION_SECONDS` defined in `rta/detect/behaviour.py`, imported and used by `memory.py`; tempo and minimum match in `behaviour.py`; weights in `pipeline.py` | done (but see gap G3) |
| A4 | τ(B0) | Operating point: "every arm's τ per backend" | τ and tuning FP | `rta run --memory off --fit` (rules); 72 | frozen: 72 ([results](tuning-results.md)) |
| A5 | τ(A), model | as A4 | τ, both worlds' benign counts, usage | `rta run --fit --memory off --agents model --no-fallback`; `fit-memory-off-model.json` (ignored by git) | frozen: 88 ([results](tuning-results.md)) |
| A6 | τ(B, FakeMeko), model | as A4 | as A5 | `--memory signals` | frozen: 88 ([results](tuning-results.md)) |
| A7 | τ(C, FakeMeko), model | as A4 | as A5 | `--memory patterns` | frozen: 89 ([results](tuning-results.md)) |
| A8 | τ(C, live), model | Operating point: "τ(C, live) is fitted on live replays"; step 1 | as A5, plus the live run's ledger and portal counts | The guided live tuning runs (`rta run --seed <0,1> --memory patterns --agents model --live-confirm`, [`docs/live-tuning.md`](live-tuning.md)) write each world's decisions, summary and `live.json` (the live path refuses `--fit`); `rta tau --run <seed 0's run> --run <seed 1's run>` (`rta/eval/live_tau.py`, [`docs/live-tau.md`](live-tau.md)) fits τ from those records by `fit_cutoff`, with no Meko or model call: completed live runs of arm C on tuning seeds 0-1 only (any other seed refused before a world is built), the last run of each world in the live-run log, strict under the pin; it writes `fit-memory-patterns-model-live.json` with the counts, each run's ledger and portal counts and the freeze record's `taus` entry | frozen: 89 ([results](tuning-results.md)) |
| A9 | τ(D, FakeMeko) and τ(D-naive, FakeMeko) | Operating point: "each gets its own cutoff, τ(D, FakeMeko) and τ(D-naive, FakeMeko), fitted by this procedure from its own tuning runs" | τ per arm | `rta run --fit --poisoning <governed,naive> --agents model` fits each from the tuning runs of A12, with no extra call (decision 4 (a)); `fit-memory-patterns-model-poisoning-<arm>.json` | frozen: 89 for both ([results](tuning-results.md)) |
| A12 | Model usage of D and D-naive on the tuning worlds | Step 4: "records each model-using arm's model usage per world from its tuning runs" | Calls, input and output tokens, pauses per tuning world | `rta run --seed <0,1> --poisoning <governed,naive> --agents model` writes a model record per run, and so does the fit of A9, which is the same two runs; `rta model plan --poisoning governed,naive` counts them (640 calls per arm) | done: freeze record `model_usage` |
| A10 | Test that no arm's state depends on τ | One replay serves every cutoff: "a test in the tuning freeze commit checks this for every arm" | Test per arm | `tests/test_detect.py` `test_state_does_not_depend_on_the_cutoff` and `test_model_state_does_not_depend_on_the_cutoff`: every arm shape (B0/A, B, C, D, D-naive), both tuning seeds, rules agents and model agents on a fake CLI | done (in the freeze commit) |
| A11 | No rules-only fallback in tuning and reported runs | No rules-only fallback | Fallback count per run (must be 0) | `rta run` and `rta eval` always build a strict client (`rta/commands/_model.py`); every model replay of a tuning world (`replay_world`) and `run_eval` with a model arm refuse any other before a call; a tuning run's record must show 0 fallbacks and is marked `no_fallback` | done |

### Failed calls, failures and repeats

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| F1 | Model retry schedule | Failed calls and usage limits: "The retry schedule is frozen in the tuning freeze commit" | 10, 60, 300 s; timeout 300 s; usage-limit rules | `model_pin.json` `retry`; `model_client.py` | done |
| F2 | Meko retry schedule for transport errors, timeouts and HTTP 5xx | Failed calls and usage limits: "retried with the same input up to 3 times" | Waits; which calls: reads, calls that were never sent, and calls Meko refused (writes included); never a write whose outcome is unknown after it was sent ("Memory writes in doubt") | `rta/memory/gateway.py`: a rate-limit refusal (`PAT_RATE_LIMITED`, `RATE_LIMITED`) is retried once after 60 s, writes included; a transport error, a timeout or a server error is retried up to 3 times (`RETRY_WAITS`, 10, 60 and 300 s) for reads and logged turns (`REPEATABLE_TOOLS`), and a call never sent (`ConnectFailed`) whatever the tool; any other write whose outcome is unknown is not sent again, and a `memory_add` in doubt stays pending (F4) | done |
| F3 | Every attempt logged and counted | Failed calls and usage limits | Per attempt | Ledger records every metered attempt (`rta/memory/ledger.py`); model attempt log; the gateway's `AttemptLog`, one per live run shared by its gateways, written to `<out>/<run id>/meko-attempts.jsonl` by the live path (`rta/detect/live.py`), failed runs included | done |
| F4 | A write in doubt fails the run; pending keys logged | Memory writes in doubt | Pending keys per run | `fail_if_in_doubt` and `in_doubt_of` in `rta/memory/gateway.py`; the live path fails the run after a complete replay or any failure, and writes the keys to `live.json`, `writes-in-doubt.json` and the live-run log's `end` line, with the datapacks they retire ([`docs/live-runs.md`](live-runs.md)) | done |
| F5 | A turn with a lost acknowledgement retried under its seed | Memory writes in doubt | Attempts | `MemoryGateway.log_turn` passes a seed and is retried under it (as F2); a turn whose retries run out after an attempt in doubt is a write in doubt (F4) | done |
| F6 | Usage-limit pauses logged | Usage-limit pauses | Start, end, reason | `model_client.py` | done |
| F7 | Run failure reasons | When a run fails | Reason per failed run | Model reasons done; the live path records a refusal by Meko's account cap, a failed probe, a Meko call whose retries ran out, a write in doubt and a crash as the reason in `live.json` and the live-run log; a guided live tuning run also fails when a time-to-searchable poll was refused by Meko or the ledger before the cutoff, or degraded the measurement gateway (`a time-to-searchable poll was refused or degraded the gateway`, `rta/detect/live.py` and `rta/detect/tuning.py`) | done |
| F8 | At most one repeat, at once, with new datapacks, a new run id and no cached answers (decisions 6 and 7) | Runs and reruns: "it gets a new run id and starts with no cached model answers" | Failed run, reason, repeat | The live path (`rta/detect/live.py`, `rta/detect/live_log.py`) repeats an infrastructure failure once, at once, with a new run id, new datapacks, probes again and no cached answer; the live-run log keeps the failed run, its reason and the repeat (`repeat_of`), and each run's folder keeps its `live.json` when it can be written. `rta reported` (`rta/detect/reported.py`) does the same for the FakeMeko runs of the primary test and H2-H6: a crash, a rules-only fallback, a failed probe or a write in doubt is repeated once, at once, before the next run, under `<runs>/repeat/<arm id>` with all state new; the failed run keeps `failure.json` (run id, reason), the repeat's summary names it (`repeat_of`, `repeat_reason`), `<runs>/reported-runs.jsonl` logs every start, failure, completion and skip, a run whose process stopped is repeated by the next call, and a failed repeat leaves the pair missing (no second repeat) | done: one reported run was repeated after an infrastructure failure ([results](results.md)) |
| F9 | No datapack is used by a second run | What each arm sees: "it serves one run only, and no later run ... and no development work, uses it after that run" | Every datapack id used, with its run | The live-run log `meko-live-runs.jsonl` (next to the quota ledger; a dry run's under its own `<out>/live-dry-run/`) holds every datapack id with its run, written as soon as Meko returns it, and refuses a datapack it already holds and set-up datapacks that served a run (`LiveLog.add_datapack`, `retired`) | done |

### Live Meko: probes, settle time and time-to-searchable

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| L1 | Live mode for the arms | How many worlds run live | Nothing; code | `rta run --memory <signals,patterns>` in `record` or `live` mode (or `--live-dry-run`) takes the live path (`rta/detect/live.py`, [`docs/live-runs.md`](live-runs.md)): the development seeds 100-119, the tuning seeds 0-1 as guided live tuning runs ([`docs/live-tuning.md`](live-tuning.md)), and after the freeze arm C on the reported worlds of the record's live replication only, never as a dry run (`rta/detect/replication.py`: valid record, listed seed, arm C, τ(C, live) from the record, the named month before the end date, the record's allocation and the `study` reservation; seed 2 never; `--live-dry-run` refused on seeds 2-22, `refuse_dry_run`); `rta/commands/eval.py`, `pilot.py` and `poisoning.py` refuse non-fake modes always | done: live tuning made; the live replication (worlds 3-5) is planned for January 2027 |
| L2 | Probes: searches and the memory count | What each arm sees: "fixed probes, frozen in the tuning freeze commit": searches with zero hits and a memory count (`datapack_describe`) of zero (gap G4) | Queries, tools, top-k per datapack; results and counts per run | `PROBE_QUERIES`, `PROBE_TOP_K` and `probe` in `rta/detect/live.py`: a `memory_search` of the signals datapack and (arm C's shape) a `context_search` of the patterns datapack, top-k 10, and each datapack's memory count; results in `live.json` and the live-run log | done |
| L3 | Settle time | Usage-limit pauses: "frozen in the tuning freeze commit and is at least twice the longest time-to-searchable" | Seconds; the longest time measured per source | `rta searchable` (`settle`: twice the longest time-to-searchable over every live tuning run, at least the last tuning wait, in whole seconds, with `assumption_held`; `derive` in `rta/detect/tuning.py`); freeze record `settle` | frozen: 14 s, the assumption held (freeze record `settle`) |
| L4 | Time-to-searchable measurement | Measuring time-to-searchable: "both calls are added to the gateway before the freeze" | Every poll, its send time and outcome; times per write and turn; non-extracting turns; late memories | The gateway has both calls (`MemoryGateway.count_memories` for `datapack_describe`, `list_memories` for `memory_get_all`; `transport.DATAPACK_TOOLS`); `rta/detect/searchable.py` measures one write or turn (polls at 5-600 s, listings, late memories, refused polls; [`docs/time-to-searchable.md`](time-to-searchable.md)) and `rta/detect/tuning.py` runs it inside every live tuning run and every development run with `--measure-searchable`, holding the replay | done: 11 writes and 5 turns measured over the live tuning runs ([results](tuning-results.md)) |
| L5 | M, memories per turn | Poll budget: "Before the first live tuning run, a number M ... is frozen" | M (at least 10) and the development run it came from | `rta run --seed <100-119> --memory patterns --live-confirm --measure-searchable` logs a development measurement in `meko-searchable-development.jsonl`; M is the most memories one of its turns produced, at least 10 (`development_m` in `rta/detect/tuning.py`), frozen with S by the first live tuning run, and a live tuning run is refused until a development run has measured a turn | measured: 10, the floor (development world 100) |
| L6 | S, sample size | Poll budget: "S is lowered until the worst case ... fits"; "S is set once"; Measuring time-to-searchable: "The freeze commit reports S, and the number of writes and turns actually measured" | S, the worst-case sum per bucket, and the writes and turns measured per datapack and run | The first live tuning run fits S (`plan_tuning`, `fit_sample_size`) for both tuning worlds, shaped by its `--cost`, on the month's unreserved balance, and the tuning log's first `sample` line freezes it; a later run checks it (`fits`) and makes no polls if it no longer fits; `rta searchable` reports S and the writes and turns measured | measured: S = 1 ([results](tuning-results.md)) |
| L7 | Tuning waits | Measuring time-to-searchable: "Every explicit write and logged turn of a tuning run that is not measured needs a wait"; "10 minutes before the first measurement" | Every wait, also after unmeasured writes and turns while a sample is open and after measured ones not found | `Waits` in `rta/detect/searchable.py`, taken by the guided run before each memory read and each model call (`rta/detect/tuning.py`, through `replay_world`'s `on_agents` hook); each wait is logged in the tuning log | done |
| L13 | No poll in the named month | Poll budget: "No time-to-searchable poll is made in the month named for the reported runs"; none from 31 Dec 2026 23:50 UTC | Every poll's month; measurements stopped at the month end | `polls_allowed`, the measurement ledger's `refuse_months`, the cutoff guard on its throttle and the last check before each send (`rta/detect/searchable.py`); every sent attempt's month is logged, and a measurement open at the cutoff stops | done (code) |
| L8 | Which tools the portal meters | How many worlds run live, step 1: "an isolated test before tuning showed that the portal meters that tool" | Per poll tool: metered or not, with the readings | `rta meter` made 10 calls of each tool on 15 Dec 2026; no portal counter moved, but none moved after some 600 turns and 600 memory adds either, so the test could not tell. Meko's documentation names `memory_search` alone as what counts as a memory search, so both tools are taken as not metered ([change](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md)) | done: both taken as not metered, on documentation; the portal test was inconclusive |
| L9 | Ledger buckets of the poll tools | Poll budget ("per bucket") | Bucket of `datapack_describe` and `memory_get_all`; metered by the ledger before the first live tuning run if the portal meters them | `POLL_BUCKETS` in `rta/memory/ledger.py` meters both as `memory_search` by default; the live tuning runs leave both unmetered (`QuotaLedger.unmetered`, from `RTA_MEKO_METER_*=false`, L8) | done |
| L10 | Measurements and failures kept over every live tuning run, superseded ones included | Measuring time-to-searchable: "in any live tuning run (superseded ones included ...)"; "The longest time-to-searchable is taken over all live tuning runs" | Every live tuning run's polls, times, non-extracting turns and late memories, also of runs a repeat or a rerun replaced; whether the assumption failed in any of them | `meko-searchable.jsonl` next to the quota ledger, append-only, keeps every live tuning run's polls, measurements, late memories and waits, failed and superseded runs included; `SearchableLog.longest` and `assumption_failed` read all of them (`rta/detect/searchable.py`) | done |
| L11 | Settle time at least the last tuning wait | Measuring time-to-searchable: "the frozen settle time is at least the last of them" | The last wait of the live tuning runs, next to twice the longest time measured; the settle time is the larger | `settle_time()` in `rta/detect/searchable.py` (twice the longest time, at least the last logged wait); `rta searchable` reports both and the result | done: last wait 13.05 s, twice the longest time 13.05 s, so 14 s in whole seconds |
| L12 | The 20-minute wait of the descriptive live replication, and its cap by the end date | How many worlds run live, step 6: "or, if the assumption failed, 20 minutes, twice the measurement's limit"; "The number of its worlds is lowered ... until all its live runs ... finish by the end date" (gap G13) | Which settle time the replication used, and why; the number of its worlds and their seeds | `rta searchable` `replication_settle` (the frozen settle time, or 20 minutes if the assumption failed, with the reason); `rta budget plan` lowers the replication's worlds until they finish by the end date and names their seeds (B7); a replication run waits the record's frozen settle time, or 20 minutes if the assumption failed, before each model call or memory read after its writes and turns, and starts (its repeat too) only before the end date (`rta/detect/replication.py`; `live.json`'s `replication`) | done (code); at 226-272 case updates the 20-minute wait alone takes 75-91 hours per world (section 3) |

### Cost, budget and the backend

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| B1 | Cost per world per bucket | Step 1: "the **larger** of the two tuning worlds' counts" | Per tuning world and bucket: ledger and portal increase, polls subtracted | `rta budget plan` computes it from the readings ([`docs/budget.md`](budget.md)); freeze record `costs` | frozen: up to 273 in `turns` and in each search bucket, 275 in `memory_add` ([results](tuning-results.md)); freeze record `costs` |
| B2 | Isolated tuning runs | Step 1: "no other Meko traffic on the account between the readings" | Portal readings before and after each run | none | done: read before every run and after every completed one, but the portal showed 0 every time, so it cannot show that the runs were isolated; no other Meko call of ours was made during them ([results](tuning-results.md)) |
| B3 | Allocation | Step 2: "⌈1.25 × that cost⌉" | Per bucket | `rta budget plan` computes it (`allocation_for`); `rta run --cost` sets it as the run's caps ([`docs/live-runs.md`](live-runs.md)) | done: freeze record `allocation` |
| B4 | Named month | Step 3: "named in the freeze commit" | The month: January 2027 (decision 1) | freeze record | done: January 2027 (freeze record `named_month`) |
| B5 | Available budget | Step 3 | Cap, used at the freeze (ledger and portal), reserve 500, two repeat allocations | `rta budget plan`; freeze record `budget` | done: freeze record `budget` |
| B6 | The study's reservation | Step 3: "the quota ledger holds the allocations of the reported runs' live worlds (the worlds of the descriptive replication, step 6) and the two repeat allocations as a reservation" | Reservation per bucket until the month's end | `rta budget plan` computes it and prints the `rta live reserve` command; `QuotaLedger.reserve_pool` holds it; the `study` pool of a reported world's live run, which is refused until the named month's reservation holds (replication worlds + 2) allocations in every bucket it spends ([`docs/live-runs.md`](live-runs.md)) | code done; the reservation is not recorded in the repository and is to be checked before the January replication |
| B7 | N_live, and the replication's worlds | Step 4: "written into the freeze commit with the measured costs and the allocation"; it no longer chooses the backend (step 5). Step 6: the replication's number of worlds "and its seeds are written into the freeze commit" | N_live, or that none fits; the replication's number of worlds and seeds | `rta budget plan` (by budget and by time, seeds from `rta.world.REPORTED_SEEDS`); freeze record `n_live`, `live_replication`; `rta run --live-confirm` takes only the seeds `live_replication` names (`rta/detect/replication.py`) | done: N_live 0; live replication on worlds 3-5 (freeze record `n_live`, `live_replication`; the 20-minute fallback is not needed, L3) |
| B8 | Model usage per world, and the fit in the month | Step 4: "records each model-using arm's model usage per world" | Calls, input and output tokens, pauses per arm and world | Run records (`stats.model`, `eval.json` `model_calls`) | done: freeze record `model_usage` |
| B9 | Wall-clock estimate and end date | Step 4: "an end date written into the freeze commit"; it is also the missing-pair cutoff (step 8, decision 3) | Per live world: model time with sequential model calls (gap G11), pauses, settle waits; the end date (10 Jan 2027, 23:59 UTC) | `rta budget plan` checks the runs against the end date; freeze record `end_date`, `live_world_hours` | done: 2.66 hours per live world and end date 10 Jan 2027, 23:59 UTC (freeze record `live_world_hours`, `end_date`) |
| B10 | Confirmatory backend and world list | Step 5: "written into the freeze commit and never change after it" | FakeMeko and seeds 3-22 for the primary test and H2 (decision 2; seed 22 replaced world 2 on 14 Dec 2026) | freeze record | done: FakeMeko, worlds 3-22 (freeze record `confirmatory`) |
| B11 | Ledger and portal reconciled before each live world | Step 7: "Meko's account cap" | Both counts, logged | `rta budget reconcile` checks them and refuses a world that cannot start; `rta run --portal` reconciles them (`QuotaLedger.reconcile`) and logs them in the live-run log's `start` line and `live.json` ([`docs/live-runs.md`](live-runs.md)) | done (code) |
| B12 | Degraded gateways reported | Step 7 | Bucket and time per gateway; number of degraded worlds | `MemoryGateway.degradations` keeps every refusal with its bucket and time; the live path writes them to `live.json` (`degradations`) and `rta reported` to each run's `summary.json` (`degradations`). `rta eval --frozen` requires that list, and its report (`rta/eval/degraded.py`, hooked into `rta/eval/report.py`) states the number of degraded worlds, overall and per arm, and lists each degraded gateway with its bucket and time | done (code) |

### H6 (poisoning)

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| H1 | Injection script | H6 in detail: "The injection script (claims, texts and times) ... frozen" | `poisoning-v1` | `rta/detect/poisoning.py`; [`docs/poisoning.md`](poisoning.md) | done |
| H2 | Citation-matching rule | H6 in detail: "the citation-matching rule are frozen" | Canary match and the text rule per claim | `rta/detect/poisoning.py` | done |
| H3 | H6 in the harness | Secondary results | Per-world counts | `rta/detect/h6.py`, `rta poisoning`; `rta eval` fits D's and D-naive's τ and runs them for H6; H6 enters with p = 1 when either is infeasible | done |

### Reporting

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| R1 | Result header | Runs and reruns: "the tuning freeze commit, the model id, the CLI version, N_live and every arm's τ are printed with every result table" | All six values | `rta/eval/report.py` prints all six with every result table; `rta eval --frozen` (`rta/eval/frozen.py`) fills them from the freeze record: the commit of the `tuning-freeze` tag (refused unless the record at that tag is the record in use), the model id and CLI version of the pin whose digest the record holds, N_live and every arm's τ; outside frozen mode they print "not frozen" | done: printed with every result table of the [results](results.md) |
| R2 | Descriptive rows | Descriptive results | Step-ups per 100 benign sessions; ring accounts flagged after the first confirmation; cost and latency per 1,000 events | `rta/eval/harness.py`, `rta/eval/runs.py`; defined in [`docs/evaluation-harness.md`](evaluation-harness.md) | done |
| R3 | Pauses, and tests on worlds without pauses | The settle-time assumption | Pauses per arm, backend and world | The report shows pauses per arm, backend and world (`rta/eval/runs.py`); no test reruns on worlds without pauses | partly |
| R4 | FakeMeko's agreement with live Meko | Step 6: "retrieval hit@3 and decision agreement on the same worlds" | Both, on the live worlds | `rta agreement` (`rta/eval/agreement.py`, [`docs/agreement.md`](agreement.md)) reads a FakeMeko and a live run of one arm and world and computes both as step 6 defines them (G7), with their counts; it refuses runs that do not match (run id, seed, agents, memory, poisoning, generator version, each backend's τ, decisions digest, policy actions, trace, model pin, a completed `live.json`) and makes no Meko or model call. The live path's summary records the same `run_fields` as `run_world` (`rta/detect/live.py`), so a live run or a live-path dry run is accepted | done (code); no live run of the replication exists yet |
| R5 | Failed runs and repeats next to the result | Runs and reruns | Failed run, reason, repeat | Run records (`status`, `failure`, `repeat_of`) and the report's "Runs" section; the harness repeats no run; `rta reported` repeats a failed reported run once and logs it (F8), and `rta eval --frozen` lists the failed run's id and reason and the repeat that replaces it | done: one repeat reported ([results](results.md)) |
| R6 | Evaluation from frozen cutoffs and existing run records | One replay serves every cutoff: "Every run of an arm, in tuning and on the reported worlds, is a single replay"; Operating point: τ "never refitted on reported worlds" | Which run record (run id, its decisions) each arm and world used; the τ read from the freeze record | `rta reported` (`rta/detect/reported.py`) runs each arm once per reported world at the record's frozen τ (never refitted), refusing while no valid record exists, when the `tuning-freeze` tag holds another record, and for the burned seed 2. `rta eval --frozen --runs <dir>` (`rta/eval/frozen.py`) reads every arm's τ from the record and each arm's run of each reported world from those outputs (`<dir>/<arm id>`, its one repeat `<dir>/repeat/<arm id>`), with no replay, refit, model or Meko call; it refuses a missing or invalid record and any run that is missing, mismatched (a run id that is not a new one of this arm and world, seed, arm, τ, pin, generator version, decisions digest, a repeat with the failed run's id or not naming it), incomplete or shows a fallback (a first run that failed, by a crash, a fallback or another pin, is replaced by its repeat), and lists the directory and run id used per arm and world and the failed run each repeat replaces ([`docs/evaluation-harness.md`](evaluation-harness.md), "Frozen mode") | done: all 120 saved runs scored at the frozen cutoffs, no replay or refit ([results](results.md)) |

### Process

| # | Item | Protocol | What must be recorded | Where | Status |
|---|---|---|---|---|---|
| P1 | Every change before the freeze in Changes, with whether an arm result informed it | Opening paragraph | One entry per change | `docs/evaluation-protocol.md`, Changes, continued one file per branch in [`docs/protocol-changes/`](protocol-changes/README.md) | done: the protocol changes made before the freeze merged before it; the freeze PR (#81) was record-only (decision 5) |
| P2 | The record itself | The tuning freeze commit: "a pull request that adds a committed freeze record and changes nothing else" | Every value above, in one place, read by code | `rta/tuning-freeze.json` | done: `rta/tuning-freeze.json`, PR #81, tag `tuning-freeze` (decision 5) |

## 2. Prerequisite runs

All model calls go through the local Claude Code CLI on the owner's subscription; nothing is paid.
Live Meko runs spend the Standard plan's monthly allowance (access until 1 Feb 2027), within the
ledger's caps (`memory_search` and `context_search` 2,500 each, `turns` 9,000, `memory_add` 30,000).
Meko AMP is not needed for any of these runs: the arms use the in-process joins, which give the same
answers as the event store. AMP's endpoint is down and Meko lists no `amp_*` tool, which matters for
the demo and the "Postgres inside the context" story, not for the freeze.

In order:

1. **Code first (no run).** The missing code of section 1 should merge before any tuning run,
   because a later change to arm code requires the tuning runs again (step 1; Operating point). That
   includes the unlock of the reported worlds, gated on the freeze record, so that the freeze commit
   itself holds only values.
2. **Owner set-up.** A `claude setup-token` token in the secrets file (decided 12 Dec 2026); the
   pinned CLI copy (`RTA_CLAUDE_EXECUTABLE`); confirmation in the Meko portal that paid overage is
   off; and a pause of all other Meko traffic on the account (other branches, `pytest --live`, the
   portal's own tools) during each isolated run.
3. **Model check and smoke run.** `rta model check`, then `rta model smoke --calls 20` with the
   current prompt and the setup token. About 20 calls. Measures output tokens and call time for the
   structured-answer-only prompt (M9, M10).
4. **Live development measurement on development datapacks.** Arm C's turns on part of a
   development world, to measure how many memories one turn produces (M, L5), and an isolated test
   of which poll tools the portal meters (L8). The metering test costs tens of calls; the development
   run costs about one world's calls in each bucket plus its polls, from December's balance. The
   code exists (`rta meter`, `rta run --measure-searchable`); the owner's steps and readings
   are in [`docs/live-day.md`](live-day.md). Both must happen in December, since no poll is made from
   31 Dec 2026 23:50 UTC.
5. **FakeMeko model fits and tuning runs.** B0 (rules, no model), then A, B and C with model agents,
   and D and D-naive with model agents on both tuning worlds. Step 4 records every model-using arm's
   usage per world from its tuning runs, so D's and D-naive's tuning runs are needed in any case
   (A12); under decision 4 (a) their fits are those same runs (`rta run --fit --poisoning
   <governed,naive> --agents model`). Counted with `rta model plan`: 608 + 608 + 640 calls for A, B
   and C, plus 640 + 640 for D and D-naive, 3,136 calls in all, close to 2 hours at 4 at a time,
   plus pauses. Records τ (A4-A7, A9) and the usage per world (B8, A12).
6. **Live tuning of arm C, seed 0 then seed 1.** Each in isolation, with the owner's portal reading
   before and after, with the time-to-searchable measurement, the tuning waits and no fallback.
   Model calls run one at a time, since the parallel prefetch would replay the world against live
   Meko a second time. Cost per world: about 226 and 272 calls in each search bucket and in `turns`,
   229 and 275 `memory_add` (FakeMeko counts), plus probes and polls. Wall-clock: with S = 2
   (only if `memory_get_all` is not metered; "Poll budget" below), about 30 minutes of measurement holds (each sampled turn holds the replay at least 600 s,
   and the final listing another 600 s; with the protocol's S = 20 it would be about 3.5 hours), then
   one settle wait per case update (at least twice the longest time measured; an unmeasured guess of
   30-60 s gives 4-8 hours), plus about 35 minutes of model calls. About 6-10 hours per world. If a
   time near the 600 s limit is measured, the tuning waits grow to almost 20 minutes per case update
   and a tuning world takes up to 75-91 hours. With S = 0 (no polls fit; see "Poll budget" below)
   nothing is measured, every case update waits the first wait of 10 minutes, and a tuning world
   takes about 38 (seed 0) and 46 (seed 1) hours. Records A8, B1, L3, L6, L7, L10, L11.

   Two kinds of second run must be kept apart. **A repeat** follows an infrastructure failure: at
   most one per world, run immediately after the failed run and before anything else of the study
   ("Runs and reruns"), so it belongs to the same slot as the failed run. **A rerun** follows a
   change to prompts, rules or code (step 1): both worlds run again, after the poll budget is
   checked again on what is left. Both keep every measurement and failure of the run they replace
   (L10). A repeat of a tuning run, like a rerun, draws on the unreserved balance of the UTC month
   in which it runs (December 2026 under the planned schedule) after the poll budget's check; the two repeat allocations held at the freeze serve the reported runs only
   ("Runs and reruns").
7. **Freeze computation (no run).** Settle time, costs, allocation, available budget, N_live (now
   descriptive, decision 2), the replication's worlds, model usage, wall-clock, end date, backend
   and world lists.

**Poll budget at December's balance.** The protocol counts every call of the measurement five
times (Poll budget), and the code's worst case (`worst_case` in `rta/detect/searchable.py`) also
counts every page of every listing: the listing before each sampled turn, its seven listings and
the final listing, of a signals datapack that could hold every explicit write and M memories per
turn, about 3,000 memories (30 pages) at the planned costs. With M = 10 and costs of about 275 per
bucket, at December's full balance (cap 2,500 per search bucket, both tuning worlds' own cost of
about 550 taken out), the code gives:

| Poll tools metered by the ledger (L8, L9) | S of the live tuning runs | S of a development measurement (one world) |
|---|---|---|
| Both (the ledger's default) | 0 | 1 |
| `memory_get_all` only | 0 | 1 |
| `datapack_describe` only, or neither | 2 | 5 |

The live tuning runs leave both unmetered ([change of 15 Dec 2026](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md)). On the
balance left on that day (1,840 of 2,500 memory searches), that gives S = 1, not the table's 2.

While `memory_get_all` is metered, the worst case at S = 1 is about 1,800 `memory_search`
calls, and no live tuning run makes a poll (PR #66). A development measurement still measures one
turn, enough for M, if its `--cost` stays at about 300 or below (at 350 its S is 0 too). The polls
actually made are far fewer, since a found write stops being polled, but the protocol sizes S on
the worst case. Whatever December spends before the first live tuning run (the metering test, the
development measurement) lowers its balance and can lower S. S is set once; a repeat or a rerun is
checked again with that S on what is left and may get no polls.

**Blocked on:**

- for the live tuning runs (step 6), the arm code freeze: a change to arm code after them requires
  them again. The rest of step 1's code (τ(C, live)'s fit, the reported runs' entry point and
  B12, all done) changes no arm and blocks only the freeze computation and the reported runs;
- the owner's set-up (steps 3-6) and the owner's presence for portal readings (steps 4 and 6),
  as [`docs/live-day.md`](live-day.md) lists them;
- not on decision 2 any more: on 13 Dec 2026 the owner chose not to change arm C's reads before
  tuning;
- not on AMP.

## 3. Timeline

**State on 17 Dec 2026:** steps 1 to 6 are done, about a week ahead of the table. The live steps ran
on the owner's server, which has held the Meko key since 14 Dec, not on the owner's computer.
Measured values are in [tuning results](tuning-results.md). Step 7, the freeze, followed the same
day (PR #81), and the 120 reported FakeMeko runs were then made and scored ([results](results.md)).
The table and the options below are kept as they were planned.

Today is Monday 14 Dec 2026. The deadline is 17 Jan 2027, 23:59 PT (07:59 UTC on 18 Jan); the plan
is to submit on Saturday 16 Jan. The README and the video need the last days. The table follows
the protocol's plan (the polling live tuning in December, so January 2027 is the named month) and
the owner's decisions 1-7 of 13 Dec 2026 (the recommended options), with the constraints below.
The live steps were planned as the owner's, from their own computer, with no Meko key on the server;
the state note above says what was done instead.

| Dates | Work | Depends on |
|---|---|---|
| Sun 13 - Mon 14 Dec | This plan; owner decisions 1-7 (made 13 Dec); the protocol PR for them; the live path, time-to-searchable, guided live tuning, `rta budget`, `rta agreement`, the run identity and seed 22 (PRs #56 and #61-#66, merged) | |
| Tue 15 - Fri 18 Dec | Code PRs still open: the reported runs' entry points: FakeMeko runs with a new run id per run and repeats (W5, F8, R6, G6); degraded worlds in the report (B12). **Arm code frozen on Fri 18 Dec** | Reviews of each PR |
| Tue 15 - Fri 18 Dec | Owner set-up (step 2); then, as soon as the owner can, the isolated metering test (L8) and the development measurement of M (L5) (step 4); they need none of the code above | Owner |
| Sat 19 Dec | Model check and smoke (step 3) | Owner's token |
| Sat 19 - Mon 21 Dec | FakeMeko model fits and tuning runs, D and D-naive included (step 5) | Step 3 |
| Mon 21 - Sat 26 Dec | Live tuning, seed 0 then seed 1 (step 6): about 6-10 hours per world if polls fit and the times are short, about 38 and 46 hours with S = 0; a repeat after an infrastructure failure runs at once, inside this slot | Arm code freeze, M (step 4), owner's portal readings |
| Sun 27 - Tue 29 Dec | Contingency for delays: code that merged late, longer waits, a repeat that pushed the runs back. A rerun of both worlds after a change to arm code would also have to fit here, and in December's balance | December's balance |
| Tue 29 - Wed 30 Dec | Freeze computation (`rta searchable --final`, `rta budget plan`) and the record-only freeze PR, with its review rounds; merge and tag | Step 6, A8's fit |
| Wed 30 Dec - Fri 8 Jan | Generate seeds 3-22; FakeMeko runs of B0, A, B, C, D, D-naive on 20 worlds (about 29,700 model calls, about 17 hours of calls plus pauses), each writing its run record | Freeze, the reported runs' entry point |
| Fri 1 - Fri 8 Jan | Live runs of the named month: arm C on the descriptive replication's worlds (decision 2), each world after arm A's run of it, with `rta budget reconcile` before each. Fits only if the settle time is near the estimate (5-10 hours per world); with the 20-minute fallback, one world (see below) | Freeze, January's balance, the live replication's entry point |
| Sun 10 Jan, 23:59 UTC | Proposed end date, also the missing-pair cutoff | Decision 3 |
| Sat 9 - Tue 12 Jan | `rta eval --frozen` reading the frozen cutoffs and the existing run records, with no replay or refit (R6); the report; its review | All runs |
| Tue 12 - Sat 16 Jan | README, video, submission | Report |

**Planning constraints and options.** These follow from the estimates above (call counts, balances
and durations), not from a rule of the protocol, unless a bullet says so. Measured values may move
them.

- **Live tuning in January** (protocol rules, Poll budget, and estimates). It is allowed only
  without polls: a month with a poll is never named, and the named month must end by 31 Jan. If no
  live tuning run was measured in December, the settle-time assumption has failed, the primary test
  runs on FakeMeko and the replication waits 20 minutes per case update. At the estimated cost the
  January runs would also spend about 500 calls per search bucket of the named month's balance,
  leaving 2,500 − 500 − 500 (reserve) − 684 (two repeat allocations) ≈ 800: two live worlds at
  most. If the code slips past about 26 Dec, the options are: (a) live tuning in early January
  without polls, with the fallback and a smaller live replication; (b) no live tuning, which step 1
  does not allow, so no live run at all. Recommendation: hold the 18 Dec code freeze; cut scope
  (R2's cost and latency row, for example, can come after the freeze, since it reads only run
  records) before moving the live tuning.
- **December as the named month** (rejected on 13 Dec 2026, decision 1). The protocol now fixes
  January 2027 as the named month, whether or not December polls are made. Before that, December
  could have been named only without any December poll; the assumption would then have failed, and
  at the estimated durations the freeze would have come at the earliest on 28 Dec, leaving three
  days for the live runs and their repeats.
- **Step 8's cutoff was after the deadline** (a protocol rule until 13 Dec 2026). A live world
  could complete on 31 Jan and still enter the test, after the submission. Decided on 13 Dec 2026
  (decision 3): the protocol now makes the end date written into the freeze commit the missing-pair
  cutoff.
- **The 20-minute fallback of the descriptive replication** (a protocol rule, step 6). If the
  settle-time assumption fails in tuning, every live world waits 20 minutes per case update:
  226-272 × 20 minutes ≈ 75-91 hours per world, plus about 35 minutes of model calls (the reported
  worlds' case updates are not known before they exist). Three worlds in seed order take about
  228-274 hours, against about 240 hours from 1 Jan 00:00 to 10 Jan 23:59 UTC. At the lower estimate
  they could just fit if the first starts at midnight on 1 Jan and no run fails; at the upper they do
  not, and arm A's runs and a repeat take time too. So their completion by the end date cannot be
  guaranteed. Step 6 sized the
  replication by the budget only, not by time (gap G13), and does not say whether its worlds may
  overlap (gap G14, still open). Options were: (a) amend step 6 before the freeze so the number of
  descriptive worlds is also capped by the end date, computed at the freeze from the settle time
  (with the fallback, one world, seed 3, from 1 Jan, done by about 5 Jan, or about 7-8 Jan with
  the time of its one repeat counted, as step 6 now counts it); (b) amend it to let the
  worlds run at the same time, each with its own datapacks, allocation and process (about 4 days
  from 1 Jan, sharing the rate limit of 50 calls per minute and the subscription); (c) let the
  replication run past the end date, up to 31 Jan, and report it after the submission. Adopted on
  13 Dec 2026: (a); step 6 now caps the replication by the end date, and it does not run past it.
  The primary test on FakeMeko does not depend on it.
- **A live primary test (8 worlds)** (ruled out on 13 Dec 2026, decision 2) would also have needed
  about 2-4 days of continuous live runs at the estimated settle time, at one settle wait per case
  update, plus arm A's runs and up to two repeats, and could not have run live at all with the
  20-minute fallback.
- **S = 0 slows the live tuning and fixes the fallback** (from the code's poll budget, section 2).
  This is the fallback only: since the [change of 15 Dec 2026](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md)
  the runs poll with S = 1. If `memory_get_all` had to be metered after all, the live
  tuning runs would make no poll: each world waits 10 minutes per case update, about 38 and 46 hours, so
  both take about four days of the slot above. No time-to-searchable is then measured, the
  settle-time assumption fails at the freeze, and the replication waits 20 minutes per case update:
  one world by the end date.
- **A long time-to-searchable also slows the live tuning.** At a measured time near 600 s, a
  tuning world takes up to 75-91 hours (section 2, step 6), and both worlds would not finish by
  27 Dec. The contingency days then go to the tuning, and the freeze moves towards 31 Dec.
- **Model usage limits are unknown.** If the subscription cannot carry about 30,000 calls between
  30 Dec and 8 Jan, the confirmatory FakeMeko runs slip. The protocol requires the freeze to confirm
  that the planned runs fit (step 4), from the usage of step 5. If they do not fit, the options are
  fewer model arms in the study (decision 4's fallback (c), a protocol change before the freeze) or
  an earlier start.

## 4. Owner decisions

On 13 Dec 2026 the owner took the recommended option of every decision below. The options are kept
as they were put. The protocol's Changes entry of 13 Dec 2026 ("the owner's decisions before the
tuning freeze") records them; no arm result informed them.

1. **Named month.** (a) January 2027, with the live tuning and its polls in December, as the
   protocol plans; (b) December 2026, which the protocol allows only if no poll is made in December
   (so no live tuning run is measured and the settle-time assumption fails), and which leaves at
   most three days after the freeze. **Recommended: (a).** **Decided 13 Dec 2026: (a).** January
   2027 is the named month; the polling live tuning runs are made in December 2026 (protocol,
   "Poll budget" and step 3).
2. **Backend of the primary test.** (a) Accept step 6: the primary test and H2 run on FakeMeko over
   20 worlds, and arm C runs live on about 3 worlds (seeds 3-5) as a descriptive replication with
   FakeMeko's agreement next to it. (b) Before tuning, cut arm C's Meko reads to about 160 per world
   per bucket (for example, search only when a case gains a new signal), so that N_live = 8 fits. It
   is an arm change made for cost, not for a result, but it needs a protocol entry, a rules re-tuning
   and a new development pilot, and could lower memory's catches. (c) Ask Meko for a larger
   allowance. **Recommended: (a)**, with (c) asked in parallel. (b) puts a redesign, its re-tuning and
   its reviews into the week before the code freeze, and 8 live worlds add days of settle waits in
   January. Decide by Tue 15 Dec, since (b) changes the code that step 1 freezes. **Decided
   13 Dec 2026: (a), with (c) in parallel.** Arm C's reads stay as they are. The protocol's step 5
   now fixes the primary test and H2 on FakeMeko over 20 worlds, whatever N_live turns out to be;
   arm C runs live on about 3 worlds (seeds 3-5) as the descriptive replication of step 6, whose
   worlds the ledger reserves (step 3). The owner asks Meko for a larger allowance; one granted
   before the freeze enters step 3 as the month's budgeted cap and enlarges only the replication.
   On 14 Dec 2026 the owner decided not to ask for more in December, since none of the standard
   allowance is spent yet; perhaps in January, if needed.
3. **End date and missing-pair cutoff.** (a) Amend step 8 so the end date in the freeze commit
   (proposed Sun 10 Jan 2027, 23:59 UTC) is the cutoff; (b) keep 31 Jan and report whatever has
   completed by the submission as preliminary. **Recommended: (a).** **Decided 13 Dec 2026: (a).**
   Steps 4 and 8 of the protocol now make the end date in the freeze commit the missing-pair cutoff
   on every backend; the end date is written also when step 6 applies.
4. **τ and agents of D and D-naive.** *Decided: the owner accepted (a); `rta run --fit` now
   accepts `--poisoning` (A9).* The protocol wants every arm's τ; the code refused their fit,
   because citations do not depend on τ. Their tuning runs on both worlds (about 1,300 calls) are
   needed in any case, for step 4's usage record (A12). (a) Fit their own τ from those same tuning
   runs: no extra call, but `rta run --fit` must accept `--poisoning` before the code freeze; (b)
   amend the protocol so they use τ(C, FakeMeko) for their descriptive actions, still with their
   tuning runs for the usage record; (c) amend the protocol to run D and D-naive with rules agents,
   which saves about 12,000 confirmatory calls and their tuning calls; by design their citations
   should not depend on the agents, since memory is searched with the case's rule signals, never
   with an answer (not checked with model runs). **Recommended: (a)**, which needs no protocol
   change. Keep (c) as the fallback if step 5 shows the usage does not fit. **Decided 13 Dec 2026:
   (a).** The protocol now names τ(D, FakeMeko) and τ(D-naive, FakeMeko) ("Operating point"), fitted
   from their own tuning runs, and `rta run --fit` now accepts `--poisoning` (A9; protocol, Changes,
   13 Dec 2026, "τ of the poisoning arms").
5. **What the freeze commit is.** (a) The merge commit on `main` of a record-only PR, tagged
   `tuning-freeze`, holding a committed record that code reads (τ per arm and backend, settle time,
   S, M, probes, costs, allocation, N_live, month, end date, backend and worlds), with the unlock of
   seeds 3-22 and wave 3 already merged and gated on that record; (b) a PR that also carries the
   unlock code. **Recommended: (a)**, because (b) changes code after the tuning runs. **Decided
   13 Dec 2026: (a).** The protocol's new section "The tuning freeze commit" defines it.
6. **Datapacks per world.** (a) A new pair per run, made with `datapack_create`, probed empty, never
   reused; (b) clear and reuse. **Recommended: (a).** `memory_delete_all` deletes only one
   `agent_id`'s rows, so clearing may leave extracted memories. The Standard plan holds 50
   datapacks (3 used on 10 Dec): tuning, reruns, development, 3-8 live worlds and repeats need about
   20-30. **Decided 13 Dec 2026: (a).** The protocol's "State" and "Runs and reruns" now require
   new datapacks for every run and never allow clearing for reuse.
7. **Repeats and the answer cache.** (a) A repeat gets a new run id and starts with no cached
   answers, so it is a fresh sample; (b) a repeat reuses the failed run's answers. **Recommended:
   (a).** The protocol left this open (gap G6). **Decided 13 Dec 2026: (a).** The protocol's
   "State" and "Runs and reruns" now say so; a run started again after a failure is a repeat.

## 5. Gaps found

Each gap the owner accepts needs a protocol entry before the freeze. The protocol's Changes entry
of 13 Dec 2026 ("the owner's decisions before the tuning freeze") adopted the recommendation or fix
this section gives for each gap that has one, and closed the gaps that the owner's decisions
settle. A closed gap below describes the protocol as it was before that entry.

- **Closed by that entry:** G1 (decision 3), G2 (decision 2), G4, G6
  (decision 7; the live path and `rta reported`, which makes the reported FakeMeko runs, make a new
  run id per run and repeat, W5 and F8), G9 (decision 4; the code now
  fits both, A9), G11, G12 (decision 6) and G13 (option (a) of section 3).
- **Closed earlier:** G5.
- **Still open, with no recommendation here:** G3, G7, G8, G10 and G14.

The gaps:

- **G1, step 8 against the deadline** ("How many worlds run live", steps 4 and 8). **Closed on
  13 Dec 2026 by decision 3.** The end date of step 4 had no stated consequence, while step 8
  accepted runs until the month's last day, after the submission. Steps 4 and 8 now make the end
  date the missing-pair cutoff.
- **G2, N_live is unreachable at the current design** (step 3). **Closed on 13 Dec 2026 by
  decision 2 (a).** The example uses the research report's estimate of about 100 searches per
  world; FakeMeko counts give 226-272. Not a contradiction, but step 5 cannot happen without a
  change to arm C or more quota. The owner chose step 6's backend instead: step 5 now fixes the
  primary test and H2 on FakeMeko, and the owner asks Meko for more quota in parallel, for the
  replication.
- **G3, the time-to-searchable sample for signals is ambiguous and tie-prone** ("Measuring
  time-to-searchable"). **Open.** "The arm's frozen top-k" is 3 or 10 for signals (A3). Many signal
  memories share one text, and how live Meko orders tied hits is not measured (Changes, 13 Dec
  2026). A poll with the write's own text could then miss a searchable write because older twins
  fill the top-k, which would count as a failure of the settle-time assumption.
- **G4, a probe with zero hits does not show an empty datapack** ("What each arm sees", State).
  **Closed on 13 Dec 2026.** Meko's memory search applies a relevance threshold (default 0.2 since
  v1.0.4, per the research notes), so an unrelated query can return nothing from a full datapack.
  `datapack_describe`'s memory count, which the gateway gains anyway, shows it: the probes now also
  read each datapack's memory count, which must be zero (L2).
- **G5, the poll worst case** ("Poll budget"). Resolved on `main` by the Changes entry of
  13 Dec 2026 ("clarifications deferred from the protocol's review"): the worst case now counts the
  memory-count reads, the listing before each turn, the final listing, every page and five attempts
  per call, and turns with more than M memories.
- **G6, repeats and cached answers** (Changes, 12 Dec 2026, "how model arms run": "which this
  protocol does not yet address"). **Closed in the protocol on 13 Dec 2026 by decision 7:** a
  repeat gets a new run id and starts with no cached answers, and a run started again after a
  failure is a repeat. The live path gives every run and repeat a new run id and refuses the
  shared answer cache (`rta/detect/live.py`). The reported FakeMeko runs of the primary test and
  H2-H6 now do the same: `rta reported` (`rta/detect/reported.py`) gives every run and repeat a new
  run id, so the answer cache, keyed by the run id, holds no answer for it, and refuses a shared
  cache (W5, F8). Other FakeMeko runs (`run_world`: tuning and development runs) keep a fixed run
  id per seed, memory mode, agents and poisoning arm (`seed-<n>-memory-<mode>-<agents>`, plus
  `-poisoning-<governed|naive>` for D and D-naive).
- **G7, "retrieval hit@3" is undefined** (step 6). **Closed in the protocol on 14 Dec 2026**
  (`docs/protocol-changes/2026-12-14-build-fake-live-agreement.md`): a live case update's relevant
  patterns are those verification accepted on live Meko, and it is a hit when all of them are in
  FakeMeko's top 3 for the same event; a live update without a FakeMeko update is a miss. Decision
  agreement is the share of world events with the same action, each run at its backend's τ.
  `rta agreement` computes both (R4).
- **G8, portal readings have no defined form** (steps 1, 3 and 7). **Open.** Meko answers every
  usage endpoint with 404, so each reading is the owner's, from the portal. It is also unknown
  whether the portal's "memory searches" (5,000 a month) counts `context_search`, which the ledger
  caps separately.
- **G9, τ for D and D-naive** (Operating point: "every arm's τ per backend"). **Closed in the
  protocol on 13 Dec 2026 by decision 4:** each gets its own τ on FakeMeko from its own tuning runs.
  `rta run --fit` refused `--poisoning` because citations do not depend on τ, but the descriptive
  actions of H6 need a cutoff (decision 4). Resolved by decision 4 (a), which the owner accepted:
  `rta run --fit` now accepts `--poisoning` and fits each arm's τ from the same tuning runs that give
  step 4 its usage.
- **G10, the month of FakeMeko runs** (step 4). **Open.** The freeze confirms that "all planned
  runs of the study ... fit the subscription's usage limits within the named month". The named
  month governs live runs only (step 3); it is not said whether FakeMeko runs must also fall in it.
- **G11, live runs and the parallel prefetch** ("Usage-limit pauses"; model-mode "Parallel calls").
  **Closed on 13 Dec 2026.** The prefetch replays the world once without the model. On live Meko
  that replay would send every memory call twice, and arm C's case inputs depend on live recall,
  so live runs must call the model one at a time. The protocol now requires that of every live
  run ("Live runs call the model one call at a time"), and step 4's wall-clock estimate assumes it.
- **G12, clearing datapacks** ("What each arm sees", State). **Closed on 13 Dec 2026 by decision
  6.** "Fresh or cleared" allowed clearing, but `memory_delete_all` deletes one `agent_id`'s rows
  only, and extracted memories are attributed to the user. Every run now uses new datapacks, and
  none is cleared for reuse.
- **G13, the descriptive replication is sized by budget only** (step 6: "as many worlds as the
  available budget allows"). **Closed on 13 Dec 2026 by option (a) of section 3.** Step 4 lowers
  N_live until the live runs finish by the end date; step 6 had no such cap. With the 20-minute
  fallback, one world takes 75-91 hours, so the budget's three worlds may or may not finish by an
  early-January end date. Step 6 now also lowers the number of descriptive worlds until they finish
  by the end date, and the replication does not run past it.
- **G14, overlapping live worlds** (step 6). **Open.** Step 5 ran a live primary test's arm C "in
  seed order", but it no longer applies (decision 2); step 6, which now governs every live run of a
  reported world, says only "starting at seed 3". It is not said whether live worlds may run at the
  same time, each with its own datapacks and allocation, while they share the rate limit and the
  subscription.

## Measured for this plan

To size the live cost without a live call, arm C's shape ran once on each tuning world with rules
agents on FakeMeko (`rta run --seed 0` and `--seed 1`, `--memory patterns`, `main` at `b60788e`,
output outside the repository and deleted afterwards). Only the run's memory counters were read
(`stats.memory_recalls`, `stats.memory_writes`, `stats.turns_logged`) and the number of trace lines;
no score, catch or false-positive count was looked at, and no wave-3 field exists in these files.

| Tuning world | Case updates (trace lines) | `memory_search` | `context_search` | `turns` | `memory_add` |
|---|---|---|---|---|---|
| 0 | 226 | 226 | 226 | 226 | 229 |
| 1 | 272 | 272 | 272 | 272 | 275 |

`memory_recalls` (452 and 544) is the sum of both searches, one of each per case update. `memory_add`
is one signal per case update plus the three confirmed wave-1 patterns. These counts follow from the
rules and the analyst feed alone: memory is written from rules and searched with the case's rule
signals, never with a model answer ([`docs/model-mode.md`](model-mode.md), "Parallel calls"). So a
model run on live Meko should make the same calls, plus retries, probes and polls. With one probe per
datapack, the larger world costs 273 per search bucket, and the allocation is ⌈1.25 × 273⌉ = 342.

| | Per search bucket |
|---|---|
| Cap | 2,500 |
| Reserve for development | 500 |
| Two repeat allocations | 684 |
| Available | 1,316 |
| Live worlds that fit | 3 (8 would need 2,736) |
| Largest cost per world at which N_live = 8 fits | about 160 |
