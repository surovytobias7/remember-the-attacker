# V2 calibration runs

Step 1 of the [v2 plan](v2-protocol.md), "Evaluation and release gates": run arms A (no memory)
and C (patterns memory) once per calibration world with model agents on FakeMeko, fit each arm's
cutoff on the eight calibration worlds alone, then check the combined action against the pooled 5%
benign budget. If it exceeds the budget, the plan stops before any test world is generated.

This page covers the launcher, `rta v2cal`. It opens no test world, writes no v2 freeze record and
changes no v1 module, run, cutoff or record.

## The result

**The combined action failed the budget check, by one customer, so the v2 plan stops here.** It flags 54 of 1,072
genuine customers; 5% is 53.6. By the plan no test world is generated and no other candidate takes its place.
Exploratory, on FakeMeko: not a result of the frozen study.

All 16 runs were made on 24 December 2026 with commit `496ad4e`: 4,998 model calls, one retry, no fallback. The
cutoffs come out as in the study, 88 for A and 89 for C.

| Policy | Wave 1, first attacks / 40 | Wave 2, returning attackers / 48 | Wave 3, unseen behaviour / 40 | Genuine customers flagged / 1,072 | Within 53.6 |
|---|---:|---:|---:|---:|---|
| A, no memory | 15 | 32 | 20 | 49 | yes |
| C, patterns memory | 17 | 43 | 20 | 53 | yes |
| hybrid of A and C | 18 | 43 | 20 | 54 | **no** |
| profiled, the plan's candidate | 18 | 43 | 20 | 54 | **no** |

- **The profile gate changed none of these counts**, as in the
  [diagnostic on the study's runs](v2-protocol.md#retrospective-diagnostic-on-the-existing-v1-runs). It was meant to
  lower the false alarms of the hybrid.
- **In total the hybrid has one catch and one false alarm more than C.** It never lowers an action of A, which C does on 65
  events.
- **On returning attackers memory helps here as in the study:** with it 43 of 48 are caught before the harm,
  without it 32. C also catches two more first attacks (17 against 15) and the same 20 of 40 in wave 3, where in
  the study memory caught fewer than no memory (2 against 10 of 100). It flags four more genuine customers in
  total, where in the study it flagged one fewer. The cutoffs were fitted on these same worlds, so this is no
  test of it.

The output of `rta v2cal fit` is in [`results/v2-calibration.json`](results/v2-calibration.json).

## Commands

```bash
uv run rta v2cal plan                                   # case views and model inputs per run; no call
uv run rta v2cal run --scenarios v2/cal/01 --arms A,C   # model runs (spends Claude usage)
uv run rta v2cal run --skip-done                        # every run not written yet
uv run rta v2cal status                                 # which of the 16 runs exist
uv run rta v2cal fit                                    # cutoffs of A and C and the budget check
```

Runs go to `data/generated/v2-calibration/<run id>/` (ignored by git), for example
`v2-cal-01-arm-C-model`. The fit writes `fit.json` there and exits with 1 when the combined action
is over budget.

## Runs

- **Worlds.** Only `v2/cal/01`-`08`, built in memory by the v2 generator, which refuses every test
  world before building it ([v2 worlds](v2-worlds.md#the-test-world-gate)).
- **Arms.** A: memory off. C: patterns memory on a new FakeMeko per run. No poisoning, no
  playbooks, no event store. The detector, prompts and pinned model are v1's, unchanged
  (`rta model check`).
- **No fallback.** The model client is strict, as for the v1 tuning runs: a call whose retries ran
  out fails the run, and a run whose record shows a fallback is not written. A failed run resumes
  from its cached answers when the same command runs again (`--model-cache run`, the default).
- **No shared answers.** Each run is its own sample, so `--model-cache shared` (development only,
  [model mode](model-mode.md)) is refused, and the fit refuses a run recorded with it.
- **Calls.** `rta v2cal plan` counts 4,997 distinct model inputs for the 16 runs (about 307 for A
  and 320 for C per world), one call each before retries. At 4 calls at a time, a world (A and C)
  takes roughly 20-30 minutes.
- **What a run writes.** `decisions.jsonl`, `trace.jsonl` and `summary.json`. The summary holds the
  run's identity (scenario, arm, memory, generator version and the world's `config_sha256`), the
  digests of the two files, the cutoff its actions used (72) and the model record. It holds no score.

## Fit

`rta v2cal fit` reads the saved runs only and makes no call. It refuses unless all 16 runs exist
and each matches its identity, its file digests and the world built again, with no fallback, a
strict client, no shared cache and the pin of `rta/detect/model_pin.json`.

1. Each arm's cutoff is the smallest from 1 to 100 at which at most 5% of the pooled benign cohort
   of the eight worlds is flagged (`rta.eval.harness.fit_cutoff`). If none is, the cutoff is 101,
   which never flags, and the fit lists that arm under `infeasible`.
2. Each run's actions are re-derived at its arm's cutoff, as the pipeline would have written them:
   a case update's block guard comes from its trace line, and a standing decision keeps its case's
   last guard (`actions_at`). At the run's own cutoff this gives back the recorded actions.
3. The combined actions follow from A's and C's actions on the same events: `hybrid`
   (`rta.detect.hybrid`) and the plan's primary candidate `profiled`, which keeps A's action unless
   the profile gate passes (`rta.detect.profiles`).
4. Each policy is scored on waves 1-3 (calibration worlds show every wave): early catches per wave,
   benign customers flagged, and downgrades against A. `passed` is whether `profiled` stays within
   the pooled 5% budget.

The plan's other release gates (early capture in waves 2 and 3, no downgrade of A) apply to the
test worlds; the fit reports the calibration figures for them without deciding anything.

## Limitations

- The cutoffs and the budget check are calibration results, not a test. Nothing here is a v2 claim.
- The plan stopped at step 1, so there is no v2 freeze record, and the test worlds stay closed.
