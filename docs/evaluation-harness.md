# Evaluation harness: `rta eval`

`rta eval` runs the [evaluation protocol](evaluation-protocol.md) end to end. It fits every arm's
cutoff on the tuning worlds, runs every arm on the evaluation worlds, and computes the primary
test, the family H2-H6 and the descriptive results, under the protocol's result header and next to
the failed runs, repeats and pauses of its run records. Before the tuning freeze it runs the
development worlds 100-119 only, so nothing it prints is a result. After the freeze,
`rta eval --frozen` scores the reported worlds from the frozen cutoffs and the existing runs,
with no replay (see "Frozen mode" below).

```
uv run rta eval                          # all six arms in the rules shape on worlds 100-119
uv run rta eval --seeds 100-104          # fewer worlds
uv run rta eval --arms B0,C              # some arms (the tests that need others enter with p = 1)
uv run rta eval --agents arm             # each arm's own agents: A-D call Claude Opus (slow)
uv run rta eval --agents arm --parallel 4   # as the protocol runs them (docs/model-mode.md)
uv run rta eval --frozen --runs <dir>    # after the freeze: reported worlds, frozen τ, no replay
```

Output goes to `data/generated/eval/` (ignored by git): `eval.json` with every number, and
`eval.md` with the tables printed to the console. Both are published as one generation: if
replacing either fails (a file open in another program, say), the previous pair is put back, so
the two never describe different runs. Nothing else is written, except that model agents
(`--agents arm`) keep their validated answers in the answer cache under
`data/generated/model-cache`, so a stopped run resumes, and log every attempt (no input, answer or
identifier) under `data/generated/model-calls` ([`docs/model-mode.md`](model-mode.md)).
The replays run in memory (`rta.detect.run.replay_world`), so even a run that is stopped halfway
leaves no decision or score on disk: a replay's decisions and unfiltered counts, next to the
world's labels, would let a withheld wave's results be worked out (see "Wave 3 is withheld before
the freeze"). The cache holds only what the model saw (safe event fields) and what it answered per
agent, never a decision, score, label or campaign. Code is in [`rta/eval/`](../rta/eval/).

## Arms

| Arm | Channel agents | Shared memory | Status |
|---|---|---|---|
| B0 | rules | none | built |
| A | model | none | built |
| B | model | raw signals | built |
| C | model | signals plus confirmed patterns | built |
| D | model | C plus scripted poisoning, governed | built ([`docs/poisoning.md`](poisoning.md)); in no test but H6, see below |
| D-naive | model | C plus scripted poisoning, raw transcripts logged | built; in no test but H6 |

**D and D-naive enter no test but H6.** Each is fitted on both tuning worlds like every arm (decision 4
of the protocol: its own τ on FakeMeko from its own tuning runs, the same fit as `rta run --fit
--poisoning governed|naive`) and replays every evaluation world once at that τ. For H6 the harness
reads only the count of decisions citing an injected claim (`rta.detect.poisoning`, the same count as
`rta poisoning`). No citation depends on τ, but an arm
infeasible at the budget (τ = 101) makes H6 enter the family with p = 1. Their τ is in the result
header. For a description it also reads the actions on the targeted events and the arms' detection
rows (both below). The count reads no label and covers every decision of the world, as the
protocol defines it; it is not a campaign outcome, so the wave-3 rule below does not apply to it.

**Actions on the targeted events.** Next to H6 the report describes the actions each of the two arms
took on the events the claims target (`rta/eval/targeted.py`; `descriptive.targeted_actions` in
`eval.json`), as the protocol asks. A claim targets the world events of its account after its
injection, by the definition in the freeze commit (`rta.detect.poisoning.targeted_actions`). Per arm
and claim the report counts the actions recorded at the arm's own τ (allow, step-up, hold, block),
and it counts the events on which the two arms' actions differ, paired by world and event as in
`rta poisoning`. It is a description: no test, no p-value, and no statement about why an action
differs. On development worlds, wave-3 attack events and every event of a customer who is a victim in
wave 3 only are left out (see "Wave 3 is withheld before the freeze"), so the counts there can be
lower than those of `rta poisoning`; on the reported worlds nothing is left out. This part was added
after the freeze and after the reported results were known
([`docs/protocol-changes/`](protocol-changes/2026-12-22-t3-report-targeted-actions.md)).

**Detection and descriptive rows of D and D-naive.** The protocol's descriptive results are for every
arm unless a row names one, so the report has them for these two arms as well (`rta/eval/added_rows.py`;
`descriptive.poisoning_arms` in `eval.json`, in a section of its own in `eval.md`). The harness's own
functions score them, each arm at its own τ. The arms table, the tests and every other key stay as
they were, and no test compares these arms with arm C. Three things limit such a comparison:

- The six injected contacts are not world events. The replay decides them, but keeps those decisions
  apart, so no row counts them, and they open no case.
- They, and every other support contact, are logged as turns that these arms' FakeMeko stores as
  memories. D-naive's raw transcripts can take a recall slot from genuine evidence, and so act on
  later decisions. D's id-only turns share no words with the queries and take none on FakeMeko
  ([`docs/poisoning.md`](poisoning.md#limits)). Arm C logs no contact and extracts nothing.
- A model arm asks the model afresh in every run, so two runs of one arm would differ too. With rules
  agents D and D-naive decide every world event as arm C does, on the tuning and the development worlds.

These rows and the cost and latency per world were added after the reported results were known
([`docs/protocol-changes/`](protocol-changes/2026-12-22-t3-report-poisoning-arms.md)).

**Memory evidence of arm C's catches.** The report says what memory evidence arm C's case had when it
first flagged a wave-2 campaign early (`rta/eval/evidence.py`; `descriptive.memory_evidence` in
`eval.json`, a section of its own in `eval.md`): an exact identifier, a recalled pattern, a shared signal
or none. It is the split of `rta recall` ([`docs/detection.md`](detection.md), "Pilot on the development
worlds"), by that command's own functions, for the campaigns that only arm C caught early and for all
that it caught early. Three counts go with it: the catches that would be lost without the points that the
code adds to the score for memory (one that would only come later is not among them, see below),
the exact-identifier catches in which a recalled memory, or a recalled pattern, had been verified too,
and the events on which arm C asked its agents and arm A did not (on development worlds without wave 3's,
as for the targeted actions above). It needs arms A and C and arm C's traces; `rta eval --frozen` reads
them from `trace.jsonl`, and refuses traces of another run or that do not belong to the run's decisions.
It is a description without a test, added after the reported results were known
([`docs/protocol-changes/`](protocol-changes/2026-12-22-t3-report-evidence-split.md)).

**Arm C's flags without the points for memory.** When the code has verified a memory match in a case, it
adds points to the case's score. The report says what they do to arm C's wave-2 flags
(`rta/eval/weight.py`; `descriptive.memory_weight` in `eval.json`, a section of its own in `eval.md`). It
scores every decision of arm C again from the same recorded channel risks without them, and compares the
two scores: at how many of the catches the first flag stays, comes later or is gone, how much later in
steps and minutes, the mean time early of both, and, at every cutoff, the campaigns caught early and the
genuine customers flagged. It also splits the later first flags by the strongest memory evidence at arm
C's own flag, and counts at how many of them the points for an exact identifier alone put the flag where arm
C had it, and how many genuine customers had an exact match with a confirmed attack. The model had been
told the verified patterns when it gave those risks, so this is not arm C without memory. It needs arm C
only, with its traces, read and checked as above. It is a
description without a test, added after the reported results were known
([`docs/protocol-changes/`](protocol-changes/2026-12-22-t3-results-weight-and-strict-cutoffs.md)).

**What arm C's memory searches had to choose from.** When a search returns everything that is stored, its
ranking decides nothing about what the code gets to verify. The report counts how often that was so
(`rta/eval/searches.py`; `descriptive.memory_searches` in `eval.json`, a section of its own in `eval.md`):
the case updates whose search returned at least one memory, on how many of them it returned every memory
stored by then, and how many of the returned ones the code accepted. It does so for the confirmed patterns and for the signals of
other cases. It needs arm C only, with its traces, which are read and checked as above, and refuses a
trace that names a memory which its run did not have by then. On development worlds the events of wave 3
and the signals stored on them are left out. It is a description without a test, added after the reported
results were known
([`docs/protocol-changes/`](protocol-changes/2026-12-22-t3-report-memory-searches.md)).

**Rules shape (the default).** Model agents run through the developer's Claude Code subscription
and take hours over twenty worlds, so by default every arm uses the rules agents instead
(`--agents rules`). Such a run keeps each arm's memory but not its agents. A then replays exactly
like B0, so the harness runs that replay once and H5 is zero by construction. B no longer equals A:
a recalled raw signal counts once code verifies it as a corroboration by another account's case
([`docs/detection.md`](detection.md), "Behaviour-level recall"), so H4 (C − B) is its own contrast.
Nothing in the rules shape describes the arms as the protocol defines them; the report says so in
its header.

**Model calls that fail.** With `--agents arm`, model calls go through the pinned, isolated CLI
of [`docs/model-mode.md`](model-mode.md): the pin is checked before every replay, a failed or
invalid answer is retried after 10, 60 and 300 seconds, and a usage-limit stop pauses the replay
until the window resets, then retries the same call. A call whose retries ran out ends the whole
command (exit code 3): every arm is fitted on the tuning worlds, where the protocol allows no
rules-only fallback, so `rta eval` always builds a strict client, and `run_eval` refuses a model
client that is not strict before any call (`--no-fallback` is still accepted and changes
nothing). The harness still counts fallbacks (`rules-fallback` in the trace) in every tuning and
evaluation replay of an arm, which only a test's runner can produce: the arms table shows the count
for every arm, an arm with any fallback is named in a warning under the report's header, its
descriptive rows are marked "(fallbacks)", and every test that uses it enters the family with p = 1
(for the primary test: unavailable). Answered calls are cached under
`data/generated/model-cache`, so the same command started again resumes where it stopped. That
is for development: the protocol counts a tuning run started again after a failure as a repeat,
with a new run id and no cached answers ([`docs/model-mode.md`](model-mode.md), "Resuming and the protocol").
`eval.json` gets every model run's record under `model_calls`: its pin, calls, retries, pauses,
fallbacks and calls per minute. The cache holds model inputs and answers, never a decision, score
or label. `--parallel N` (default 4) asks each replay's inputs N at a time; decisions stay
those of a sequential run. `rta eval --agents arm` has not been run live: on the 20 development
worlds, arms A, B and C need 17,844 calls on top of their fits, about 10 hours at 4 at a time. The
default arms add D and D-naive, each with its fit on both tuning worlds and its evaluation
worlds, about arm C's calls each (counted by `rta model plan --memory patterns --poisoning
governed,naive`); `--arms B0,A,B,C` leaves them out.

## What it computes

1. **Operating point.** For each arm, both tuning worlds are replayed once, and τ is the
   smallest cutoff from 1 to 100 at which at most 5% of the pooled benign cohort (268 customers)
   is flagged. τ = 101 never flags; an arm that needs it is infeasible at the budget, and every
   test that uses it enters with p = 1. The fit (`rta.eval.harness.fit_cutoff`) reads only the
   benign cohort's scores and scores no campaign; it picks the same τ as
   `rta.detect.score.pooled_cutoff`, which the tests check.
   The evaluation worlds must be distinct: worlds are the test's independent units, so a
   repeated seed is refused before any run, by `run_eval` and by the command line, which also
   refuses a descending range such as `102-100`. The report names the exact worlds it ran.
2. **Evaluation worlds.** Each arm replays every evaluation world once. No arm's state depends on
   τ, so one replay serves every cutoff. The sweep over the grid and "arm C at arm A's cutoff"
   are read from the same replays. Labels are read only after a world's runs end, to score them.
3. **Primary endpoint.** Wave 2, C − A. The report gives every world's d_s, the pooled lift, the
   four campaign cells, the exact two-sided sign-flip p over worlds, the false-alarm guard (C at
   most 1 percentage point above A, with the worlds over the margin listed) and the protocol's
   wording for the outcome.
4. **Family H2-H6.** The five sign-flip tests with Holm's step-down adjustment. A test that
   cannot run (a missing or infeasible arm, an arm with a model fallback, or a withheld wave)
   enters with p = 1, so the family always has five members. H6's per-world difference is D-naive's
   count of decisions citing an injected claim minus D's; it needs both arms, and the report gives
   every world's counts and the totals by claim.
5. **Descriptive results.**
   - The cutoff sweep: for every τ on the grid, campaigns caught early per shown wave against
     the benign rate.
   - Arm C at arm A's cutoff, and the smallest benign rate at which arm A matches arm C's
     wave-2 count.
   - False positives per campaign caught, time early (minutes and steps, with misses counted
     as zero) and potentially avoidable transfer value.
   - Analyst load: cases opened per day, and the mean over days of each day's share of cases
     that touch campaign events. A case is dated by its first decision.
   - The per-world spread: every metric per world (for each shown wave: campaigns caught early,
     and minutes and steps early), with its mean and standard deviation over worlds.

   - Step-ups per 100 benign sessions (friction for genuine customers): the step-up decisions on
     genuine events of benign-cohort customers (never a victim), per 100 of those customers'
     sessions, a session being a distinct session id on their genuine events. A step-up is the
     action the evaluation replay recorded at the arm's own τ (an open case scoring at least 50
     and below τ). Events without a session id (support calls, some transactions and device
     events) count in the step-ups but add no session.
   - Ring accounts flagged after the first confirmation (cross-account memory): a ring account is
     the victim of a ring campaign of a shown wave, and the first confirmation is the earliest
     analyst confirmation of a ring campaign in the world. An account counts when one of its ring
     campaigns still has an event after that time and before its completion, and it is flagged
     when one of those events scores at least τ. Worlds with no confirmed ring campaign add
     nothing. Shown as flagged of counted accounts, pooled over worlds.
   - Cost and latency per 1,000 events (feasibility), from the run records of the arm's
     evaluation worlds, divided by their world events: model CLI calls (retries included), input
     tokens (the CLI's input, cache-read and cache-write counts added up, with the cached part shown
     apart, since most input is cached), output tokens, memory calls (each signal or pattern write, search, conversation turn and
     logged contact is one Meko call), seconds of wall-clock replay time (the parallel prefetch
     included) less the pauses, and seconds spent in model calls. Answers read from the answer
     cache (a resumed run) cost no call here; their total is shown next to the row. On the subscription no call is
     paid, so cost is counted in calls and tokens, not money.
   - The per-world spread also covers step-ups and ring accounts. Cost and latency per world, with
     their mean and standard deviation, are under `cost_and_latency_per_world`: each world's figure is
     per 1,000 of its own events, so the mean can differ slightly from the pooled figure, which
     weighs a world by its events.
6. **Result header.** The protocol prints the world generator version, the tuning freeze commit,
   the model id, the CLI version, N_live and every arm's τ with every result table. `eval.md`
   opens with them and repeats them in one line under every result table; `eval.json` has them
   under `header`. Every value but the generator version comes from the freeze record, which
   `run_eval` takes as a plain input (`frozen`, keys `tuning_freeze_commit`, `model`,
   `cli_version`, `n_live` and `tau` by arm). `rta eval` without `--frozen` passes none, and each
   value prints as "not frozen"; `rta eval --frozen` fills every one (see "Frozen mode").
   The frozen values are checked before any run: unknown keys,
   a `tau` that is not a mapping from arm names to cutoffs, or an unknown arm are refused. Next to
   them the header shows what the run itself used: the τ it
   fitted on the tuning worlds (without `--frozen`, the tables use these),
   and the model and CLI version of the pin its model calls ran under ("no model called" in the
   rules shape). Where a frozen value differs from what the run used (a τ, the model or the CLI
   version), a warning under the header names it, since the tables use this run's values.
7. **Runs.** Failed runs and repeats are listed next to the result, from the run records below,
   with each failed run's reason. Pauses are shown per arm, backend and world, tuning worlds
   included, with their count and length.

## Run records

`eval.json` has one record per replay under `runs.records` (`rta.eval.runs`): an arm's run of one
world, tuning or evaluation; arms that share a replay share its record. Fields: `run_id`, `arms`,
`seed`, `role` (`tuning` or `evaluation`), `backend` (`FakeMeko`), `agents`, `memory`, `poisoning`,
`events` (the world's events), `memory_calls`, `seconds` (wall clock, the prefetch included),
`model` (the model record of [`docs/model-mode.md`](model-mode.md), or none), `model_fallbacks`,
`pauses` with `pause_seconds`, and three for the protocol's "Runs and reruns": `status`
(`completed` or `failed`), `failure` (the reason) and `repeat_of` (the run id of the failed run a
repeat replaces). A run with any rules fallback is failed, an infrastructure failure. The harness
repeats no run yet, so without `--frozen` `repeat_of` is always empty and `runs.repeats` lists
none (in frozen mode they come from the runs read, see "Frozen mode"); with
`--no-fallback`, the first fallback ends the command, which then writes no report. `runs.failed`,
`runs.repeats` and `runs.pauses` are read from the records. A record holds counts and timings
only: no decision, score, label or campaign.

Records live in memory and describe this process only. When a model run is stopped and started
again, the answers it already had come from the cache. Its earlier pauses and seconds are then
not in the record, so the pauses table can show 0, and the latency row less time, for a replay
that did pause. The attempt logs under `data/generated/model-calls` keep every pause of every
process. The report says so under the pauses table whenever an answer came from the cache.

The live-Meko machinery (allocations, probes and Meko's retries) is not covered yet. Retries and
usage-limit pauses of model calls are in place ([`docs/model-mode.md`](model-mode.md)).

## Frozen mode: `rta eval --frozen`

After the tuning freeze every arm's τ is fixed in the freeze record
([`docs/freeze-record.md`](freeze-record.md)) and every arm runs every reported world once ("One
replay serves every cutoff", "Runs and reruns"). Replaying the tuning worlds to refit τ, or the
reported worlds to score them, would break the single-replay rule and spend the model and Meko
calls twice. `rta eval --frozen --runs <dir>` (`rta.eval.frozen.run_frozen_eval`) therefore
replays nothing and fits nothing. It reads every arm's τ (FakeMeko) from the record and each arm's
run of each reported world from the outputs of `rta reported` (`rta.detect.reported`,
[`docs/reported-runs.md`](reported-runs.md)), then scores them with the same code as development mode
(`rta.eval.harness.evaluate`) and writes `eval.json` and `eval.md` as usual. It constructs no
model client, CLI, agent, FakeMeko or gateway. The worlds are the primary test's list in the
record (seeds 3-22, which every confirmatory list equals); `--seeds` and `--agents` are refused,
because each arm's own agents' runs are read. The development mode above is unchanged.

**Where a run is found.** Under `<dir>`, an arm's run of world `s` is the directory named by the
arm's fixed id, `run_id_for(s, memory, agents, poisoning)` (for example
`seed-3-memory-patterns-model`), holding `summary.json` and `decisions.jsonl` (each run writes a
`trace.jsonl` too; only arm C's is read, for the memory evidence). Its one allowed repeat is the same
arm's run written under `<dir>/repeat/<arm id>`. Every run and repeat has a run
id of its own (W5, F8 of [`docs/tuning-freeze.md`](tuning-freeze.md)): the arm's fixed id, the UTC
start and a random suffix; a failed run's `failure.json` (or `run.json`) names its run id and
reason. `summary.json` holds the arm's `memory` and `poisoning`, the `cutoff` its actions used, the
`generator_version`, the replay's `seconds`, its `degradations` and `decisions_sha256`, the SHA-256
of the `decisions.jsonl` written next to it, which binds those decisions to that summary. The report
lists, per arm and world, the directory and run id used and the run id of the failed run it
replaces, and the number of degraded worlds (B12) with each degraded gateway's bucket and time.

**Which run is used** (one run per arm, backend and world; at most one repeat, only after an
infrastructure failure, and the repeat replaces the failed run):

- A first run whose summary can be read must first be this arm's run of this world (a run id of
  this arm and world, seed, agents, memory, poisoning, generator version and cutoff), or the evaluation is refused: a
  wrong file is never taken for a failed run.
- The first run is **failed** when its outputs are incomplete (a crash: `summary.json` or
  `decisions.jsonl` missing or unreadable), `rta reported` recorded a failure for it
  (`failure.json`, whose reason the report then gives), its summary lists memory writes in doubt
  (`in_doubt`), its model record shows a rules-only fallback, or it ran
  under another model pin (another model, CLI version or configuration hash, which "Runs and
  reruns" counts as an infrastructure failure). Its
  repeat is then used and must pass every check below. With no repeat, or a repeat that fails too,
  the evaluation is refused: a second repeat is never allowed.
- Otherwise the first run is used, and a repeat next to it is refused: a run is repeated only after
  a failure, and choosing between two good runs would choose by result.

**Checks.** The evaluation is refused, naming the arm, world and run, when the record is missing
or not valid, or when the run used does not match: its run id is not a new run id of this arm and
world (for a repeat: it is the failed run's, or its `repeat_of` does not name the failed run); its
seed, agents, memory or poisoning are not the arm's; its summary has no list of `degradations` or
lists a write in doubt, or it has a `failure.json` (a repeat that failed too); its cutoff is not the arm's frozen τ; its generator version is not the code's;
its `decisions.jsonl` is not the file its summary's `decisions_sha256` names; arm C's `trace.jsonl`, if
there is one, is not of this run and its decisions; a model run's pin
(model, CLI version, effort, configuration, prompt and schema hashes) is not the pinned one (for
the run used: a repeat, or a first run whose pin is fine), its client was not strict
(`no_fallback`), its answer cache was not per run (`cache` must be `run` or `off`; `shared` lets a
run reuse another run's answers), its record lacks what the report reads (counts of fallbacks, answers from the
answer cache and CLI calls, call seconds, token counts, and its pauses with their seconds), or some
answers came from that cache (a run starts with no cached answers); a rules run has a model record;
its run statistics lack the counts of memory writes, recalls and logged turns; its decisions are not
exactly one per world event, each with its event's time and account, a case id (or none outside a
case), an integer score from 0 to 100 and the policy's action at τ (`hold` or `block` at τ or
more; below τ, `step_up` exactly in a case at 50 or more, otherwise `allow`); or a poisoning arm's
summary is not its own arm's (`arm`), is of another script, or lacks a count of logged contact turns
or counts of citing decisions and citations per scripted claim that are exactly those of its
recorded list of citing decisions (`citing_decisions`). It is also refused when the tag
`refs/tags/tuning-freeze` cannot be read (a branch of that name does not count) or the record at
that tag is not the record in use.

**Report.** The result header's frozen values are filled (item R1): the commit of the
`tuning-freeze` tag, the model id and CLI version of the pin (whose digest the record holds), N_live
and every arm's τ (all six, also when `--arms` evaluates only some); the header's "this run"
column shows the τ of the runs read, which equals the frozen one. The title says the τ was read from the freeze record and nothing was replayed. The
"Runs" section lists, for every arm and world, the run directory used and the failed run it
replaces (`runs_used` in `eval.json`); failed first runs are listed with their reason but enter no
analysis, and cost and latency come from the runs used. Each tuning false-positive count in the
arms table is the record's.

**The public copy.** The report of the reported runs is in the repository as
[`docs/results/eval.json`](results/eval.json), so that `rta charts` and the results page work without
the runs. `python -m rta.eval.published <eval.json> <copy>` (`rta/eval/published.py`) makes it: it
leaves out three fields of each model record (`attempt_log`, `login`, `init_seen`), changes no number,
and refuses a file that is not the complete frozen report or that has any key or text outside fixed
lists, such as a path, an address, a transcript, a customer or an event.
`tests/test_published_results.py` checks the copy the same way. It also rebuilds every table and every
statement with a result number of [`docs/results.md`](results.md) from the copy, so a new number on that
page needs a line in the test.

Not covered yet: arm C's live replication in the report (its runs come from the live path of
`rta run`, which after the freeze takes the replication's reported worlds, see
[`docs/live-runs.md`](live-runs.md); frozen mode does not read them) and a missing pair (the
protocol's step 8 reports it as missing; frozen mode refuses instead). The reported runs on
FakeMeko are written by `rta reported` ([`docs/reported-runs.md`](reported-runs.md)).

## Wave 3 is withheld before the freeze

The protocol holds the wave-3 playbooks out of the design ("Worlds"). Until the tuning freeze,
the harness therefore counts only waves 1 and 2. It computes and shows no wave-3 count, test or
description: `WorldRun` keeps only the campaigns of the shown waves, so a wave-3 campaign is never
scored, and the τ fit scores no campaign at all. Wave-3 campaigns are also left out of the summed
descriptive results (false positives per campaign caught and avoidable transfers). Analyst load
uses the labels to find wave-3 events only to leave out every case that touches one, from the
count and from every share. The replays write no decision or score (model agents cache only their
answers). The tests follow the same rule: they
compute all-wave outcomes only on synthetic scores, never on an arm's replay, and compare the
harness with the shared scoring on a copy of the run without the withheld campaigns, their
events and decisions (`shown_run`). The runs that `run_eval` hands to tests (`keep`) are cut down
the same way. H2 is reported as withheld
and enters the family with p = 1, which can only raise the other tests' adjusted p-values. The
switch is the `waves` argument of `rta.eval.harness.evaluate`. `run_eval` passes
`rta.detect.score.shown_waves(seeds)`: waves 1 and 2 for development worlds, and every wave only
for reported worlds that the tuning freeze record unlocks
([`docs/freeze-record.md`](freeze-record.md)).

The reported seeds 3-22 are refused before any run starts until the freeze record unlocks them,
and reported and development worlds are never evaluated together. The burned seed 2 is refused
before any run starts, before and after the freeze. The tuning seeds are always
refused: they fit τ and are never evaluation worlds. The `rta eval` command replays the
development worlds only; `rta eval --frozen` scores the reported worlds without a replay.

## Measured on the development worlds (rules shape, FakeMeko)

`rta eval` with the defaults, `world-v1.1`, worlds 100-119, since behaviour-level recall
([`docs/detection.md`](detection.md), "Behaviour-level recall") and FakeMeko's tie order by write
order ("Tied hits" there; before it, B caught 83 wave-2 campaigns, H3 sum d = 3, p = 0.25, H4 sum
d = 27, and B's descriptive numbers were 16.4 minutes, 1.90 steps and 4.15 ± 1.09). The τ of
B0, A, B and C is 72, and so is the τ fitted for D and D-naive.

| Arm | Tuning FP | Wave 1 caught early | Wave 2 caught early | Benign FP | Worlds over 5% |
|---|---|---|---|---|---|
| B0 = A | 10/268 | 49/100 | 80/120 | 93/2680 (3.5%) | 1 |
| B | 10/268 | 51/100 | 84/120 | 101/2680 (3.8%) | 2 |
| C | 11/268 | 53/100 | **110/120** | 102/2680 (3.8%) | 2 |

- **Primary shape (C − A, wave 2):** lift +25.0 pp, d_s positive in 18 worlds and zero in 2,
  sign-flip p = 0.000008. Cells: both 80, only C 30, only A 0, neither 10. Guard passes (3.5% →
  3.8%); world 106 has C more than 1 point above A. `rta recall --seeds development` gives the
  same counts from its own scoring.
- **Family:** H3 (B − A) sum d = 4, p = 0.125, positive but not confirmed. H4 (C − B) sum d = 26,
  p (Holm) = 0.000031. H5 is zero by construction in the rules shape. H2 is withheld. H6 (D-naive −
  D) sum d = 57, d positive in 19 worlds and zero in 1, p (Holm) = 0.000019: D cites no injected
  claim, D-naive 57 times, all the new-devices claim, the same counts as `rta poisoning`
  ([`docs/poisoning.md`](poisoning.md)). Before the harness ran D and D-naive, H6 entered with
  p = 1 and H4's adjusted p was 0.000038.
- **Descriptive:** time early on wave 2 is 53.4 minutes and 3.74 steps for C, 16.5 and 1.91 for B,
  against 16.3 and 1.88 for A. Arm A needs a benign rate of 7.8% to match C's wave-2 count. Per
  world, C catches 5.50 ± 0.61 wave-2 campaigns early, B 4.20 ± 1.01 and A 4.00 ± 1.12. Analyst load
  is the same for every arm: 2.47 cases per day, of which 13.1% touch campaign events, on the mean
  day. On wave 1, C's campaigns are caught 27.4 ± 12.9 minutes early per world, against 11.3 ± 2.7
  for A.
- **Rows added with the result header:** step-ups per 100 benign sessions are 22.20 for B0 and A
  (2,242 in 10,099 sessions), 22.04 for B and 21.97 for C. Ring accounts flagged after the first
  confirmation: 43 of 62 for B0 and A, 44 for B and 62 for C. Memory calls per 1,000 events: 344 for
  B, 460 for C and 525 for D and D-naive; no model call in the rules shape. No run failed or paused.

Before behaviour-level recall (the first run of the harness, which reproduced `rta pilot` of
PR #27 exactly): B equalled A, and C caught 51/100 and 102/120 at 98/2680 (3.7%); lift +18.3 pp, p
= 0.000015, world 103 over the guard margin, H4 = the primary contrast (p Holm 0.000076).

These are development worlds, in the rules shape on FakeMeko: not the confirmatory setup, and not
a result.
