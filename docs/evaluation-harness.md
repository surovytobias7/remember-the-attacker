# Evaluation harness: `rta eval`

`rta eval` runs the [evaluation protocol](evaluation-protocol.md) end to end. It fits every arm's
cutoff on the tuning worlds, runs every arm on the evaluation worlds, and computes the primary
test, the family H2-H6 and the descriptive results. Before the tuning freeze it runs the
development worlds 100-119 only, so nothing it prints is a result.

```
uv run rta eval                          # arms B0, A, B, C in the rules shape on worlds 100-119
uv run rta eval --seeds 100-104          # fewer worlds
uv run rta eval --arms B0,C              # some arms (the tests that need others enter with p = 1)
uv run rta eval --agents arm             # each arm's own agents: A-D call Claude Opus (slow)
uv run rta eval --agents arm --parallel 4   # as the protocol runs them (docs/model-mode.md)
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
| D | model | C plus scripted poisoning, governed | built ([`docs/poisoning.md`](poisoning.md), `rta poisoning`) but not run by the harness yet: reported as unavailable, H6 enters with p = 1 |
| D-naive | model | C plus scripted poisoning, raw transcripts logged | built, not run by the harness yet |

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
worlds, arms A, B and C need 17,844 calls on top of their fits, about 10 hours at 4 at a time.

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
   cannot run (a missing or infeasible arm, the poisoning arms, which the harness does not run yet, or a withheld wave)
   enters with p = 1, so the family always has five members.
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

   Three of the protocol's descriptive rows come in a later change: step-ups per 100 benign
   sessions, ring accounts flagged after the first confirmation, and cost and latency per 1,000
   events.

Two parts of the protocol are not covered yet: the live-Meko machinery (allocations, probes,
and Meko's retries) and the poisoning arms. Retries and usage-limit pauses of model calls are in
place ([`docs/model-mode.md`](model-mode.md)).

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

The reported seeds 2-21 are refused before any run starts until the freeze record unlocks them,
and reported and development worlds are never evaluated together. The tuning seeds are always
refused: they fit τ and are never evaluation worlds. The `rta eval` command still takes the
development worlds only.

## Measured on the development worlds (rules shape, FakeMeko)

`rta eval` with the defaults, `world-v1.1`, worlds 100-119, since behaviour-level recall
([`docs/detection.md`](detection.md), "Behaviour-level recall") and FakeMeko's tie order by write
order ("Tied hits" there; before it, B caught 83 wave-2 campaigns, H3 sum d = 3, p = 0.25, H4 sum
d = 27, and B's descriptive numbers were 16.4 minutes, 1.90 steps and 4.15 ± 1.09). Every
arm's τ is 72.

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
  p (Holm) = 0.000038. H5 is zero by construction in the rules shape. H2 is withheld and H6 cannot
  run in the harness yet.
- **Descriptive:** time early on wave 2 is 53.4 minutes and 3.74 steps for C, 16.5 and 1.91 for B,
  against 16.3 and 1.88 for A. Arm A needs a benign rate of 7.8% to match C's wave-2 count. Per
  world, C catches 5.50 ± 0.61 wave-2 campaigns early, B 4.20 ± 1.01 and A 4.00 ± 1.12. Analyst load
  is the same for every arm: 2.47 cases per day, of which 13.1% touch campaign events, on the mean
  day. On wave 1, C's campaigns are caught 27.4 ± 12.9 minutes early per world, against 11.3 ± 2.7
  for A.

Before behaviour-level recall (the first run of the harness, which reproduced `rta pilot` of
PR #27 exactly): B equalled A, and C caught 51/100 and 102/120 at 98/2680 (3.7%); lift +18.3 pp, p
= 0.000015, world 103 over the guard margin, H4 = the primary contrast (p Holm 0.000076).

These are development worlds, in the rules shape on FakeMeko: not the confirmatory setup, and not
a result.
