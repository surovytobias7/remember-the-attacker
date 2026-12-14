# τ(C, live): the fit from the live tuning runs' records

Code: [`rta/eval/live_tau.py`](../rta/eval/live_tau.py) and the command `rta tau`
([`rta/commands/tau.py`](../rta/commands/tau.py)). Tests: `tests/test_live_tau.py`, on synthetic
records only. It builds item A8 of [`docs/tuning-freeze.md`](tuning-freeze.md), under the
[evaluation protocol](evaluation-protocol.md)'s "Operating point" ("τ(C, live) is fitted on live
replays of the tuning worlds") and step 1 of "How many worlds run live".

The guided live tuning runs (`rta run --seed <0,1> --memory patterns --agents model
--live-confirm`, [`docs/live-tuning.md`](live-tuning.md)) replay each tuning world once on live
Meko. A live run takes one world, so the live path refuses `--fit`. `rta tau` fits τ(C, live)
afterwards from those two runs' records. It reads files only: **no Meko call, no model call and no
replay.**

```sh
rta tau --run data/generated/live-runs/<seed 0's run id> \
        --run data/generated/live-runs/<seed 1's run id> \
        --out data/generated/live-runs          # --ledger <file>: default RTA_LEDGER_FILE
```

## The fit

The same procedure as every other τ (`rta.eval.harness.fit_cutoff`, which `rta run --fit` and
`rta eval` use for τ(C, FakeMeko) and the other arms): the smallest cutoff from 1 to 100 at which at
most 5% of the benign cohort, pooled over tuning worlds 0 and 1, is flagged, or 101 (never flags)
if none is. It reads the benign cohort's scores only; an arm's state does not depend on the cutoff
(A10), so the runs' own cutoff (72 by default) does not change the fit. The tuning worlds are
generated again from their seeds to know the benign cohort and the campaigns; nothing is read from
a label in the run.

## Which runs it takes

Exactly one run directory per tuning world. Every check refuses the whole fit and names the run:

1. **Tuning seeds only, checked first.** `summary.json` and `live.json` must name the same seed,
   and it must be 0 or 1 (`rta.seeds.TUNING_SEEDS`). A run of any other seed (a reported seed
   3-22, the burned seed 2, a development seed 100-119) is refused before any world is generated
   or any decision read, also when the other run is a good one.
2. **A completed live run of arm C's shape**: `live.json` says `completed` and backend `live` or
   `record`; the run id is arm C's (`seed-<n>-memory-patterns-model`) plus the live path's stamp
   and suffix; memory `patterns`, agents `model`, no poisoning, the code's generator version and a
   `decisions.jsonl` with the SHA-256 its summary records.
3. **The run that counts**, by the live-run log next to the quota ledger (`meko-live-runs.jsonl`):
   it holds the run as completed and as the last run of its world. A later run of that world (a
   declared rerun after a change, even one that failed) replaces it, so the fit never chooses
   between two runs by their result.
4. **The model record** as `rta eval --frozen` checks it: strict (no rules-only fallback), a
   per-run answer cache with no answer from it, the counts the report reads, and the model pin of
   `rta/detect/model_pin.json` (model, CLI version, effort, hashes).
5. **The decisions**: one per world event, with its time and account, a score from 0 to 100 and
   the policy's action at the run's cutoff.

`--dry-run-records` also takes live-path dry runs on FakeMeko (backend `fake-dry-run`), for a
rehearsal with the dry run's own ledger (`--ledger <out>/live-dry-run/ledger.jsonl`). Its result
says `dry_run_records: true`, has no freeze entry (a dry run is no live replay) and goes to its own
file, `fit-memory-patterns-model-live-dry-run.json`, so it never replaces a real fit.

## What it writes

`fit-memory-patterns-model-live.json` under `--out` (default `data/generated/runs`, ignored by git):

- the fit: `cutoff` (τ(C, live)), `benign_fp_customers` and `benign_cohort`, pooled;
- per tuning world, its run id and waves 1 and 2 counted at τ (no withheld campaign is scored);
- per run, its directory, backend, model record, allocation and `used_in_run`;
  `reconciliation_before_world`, the ledger's and the portal's counts per bucket as reconciled
  before the world (`live.json`'s `reconciliation`, not the run's cost); and `degradations`, the
  refusals that degraded a gateway in the run, if any;
- `freeze_entry`: `{arm: "C", backend: "live", tau, tuning_benign_fp_customers,
  tuning_benign_cohort}`, the freeze record's `taus` entry ([`docs/freeze-record.md`](freeze-record.md)),
  checked by its model (`rta.freeze.TauFit`). The record-only freeze PR copies it.
