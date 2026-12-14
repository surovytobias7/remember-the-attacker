# 2026-12-14: rta eval --frozen scores the reported worlds from the freeze record and existing runs

Tuning-freeze items R6 and R1 ([`docs/tuning-freeze.md`](../tuning-freeze.md)).

- **R6.** `rta eval --frozen --runs <dir>` (`rta/eval/frozen.py`) reads every arm's τ from the
  freeze record and each arm's run of each reported world from the outputs `run_world` and
  `run_world_model` write, with no replay, no refit and no model or Meko call ("One replay serves
  every cutoff"; "Operating point": τ is never refitted on reported worlds). A run is located by its
  run id (`<dir>/<run id>`), its one repeat at `<dir>/repeat/<run id>`. Following "Runs and reruns",
  a first run that is incomplete, shows a rules-only fallback or ran under another model pin is
  replaced by its repeat, once its summary shows it is this arm's run of this world; a repeat of a
  run that did not fail, a failed repeat, a missing run and any mismatch (run id, seed, arm, τ,
  model pin, generator version, decisions digest, strictness, a shared answer cache, missing or non-
  zero fallback and cache counts, missing model or memory-call statistics, decisions that are
  incomplete, out of range or not the policy's action at τ, poisoning counts that are not the arm's
  or not those of its recorded citing decisions) refuse the evaluation, as does a missing or invalid
  record. The report lists the run used per arm and world. Until F8 gives repeats run ids of their
  own, a repeat is named by its path. Frozen mode refuses where step 8 would report a missing pair;
  handling missing pairs is left to a later change.
- **R1.** In frozen mode the result header's frozen values come from the record: the commit of the
  `tuning-freeze` tag (`refs/tags/tuning-freeze`, refused unless the record at that tag is the
  record in use), the model id and CLI version of the pin whose digest the record holds, N_live and
  every arm's τ, all six whichever arms are evaluated. Outside
  frozen mode they still print "not frozen".
- `run_world` and `run_world_model` add `memory`, `poisoning`, `cutoff`, `generator_version`,
  `seconds` and `decisions_sha256` to each run's `summary.json`, so frozen mode can check them. No decision, score or
  other output changes.
- `docs/freeze-record.md`'s list of paths that still refuse the reported seeds now names
  `rta eval --frozen`.

No arm, detector, memory, scoring or fitting code changed, and development mode (`rta eval`
without `--frozen`) computes exactly what it did. No arm result informed the change; the tests
build frozen mode on development worlds standing in for the reported ones, with a synthetic record
in a temporary directory, and check that it reproduces a direct `run_eval` on the same worlds and τ.
Summary item 6 of `docs/tuning-freeze.md` describes the state of 13 Dec 2026 and is left as it is.
