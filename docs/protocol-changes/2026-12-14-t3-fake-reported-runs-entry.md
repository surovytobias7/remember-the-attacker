# 2026-12-14: rta reported makes the reported FakeMeko runs; degraded worlds in the frozen report

Tuning-freeze items W5, F8, R5, R6, G6 and B12 ([`docs/tuning-freeze.md`](../tuning-freeze.md)).
No protocol rule changes: this implements what "What each arm sees" (State), "Runs and reruns",
"Operating point" and step 7 of "How many worlds run live" already require. No arm result informed
it, and no arm's code, prompt or decision changes.

- **Entry point (R6).** `rta reported --runs <dir>` (`rta/detect/reported.py`,
  [`docs/reported-runs.md`](../reported-runs.md)) runs every arm once on each reported world of the
  freeze record on FakeMeko, at the record's frozen τ, never refitted. Before any world is built it
  refuses a missing or invalid record, a `tuning-freeze` tag that holds another record, the burned
  seed 2, any seed outside the record's primary list, an unknown arm, two arms that share a run but
  not a τ, a model client that is not strict and a shared answer cache.
- **State (W5, G6).** Every run and repeat gets a new run id (the arm's fixed id, the UTC start
  and a random suffix), a new FakeMeko instance with new datapacks made in it with
  `datapack_create` and probed empty, a new empty write index in every gateway, and no cached model
  answers (the answer cache is keyed by the run id). The run id and datapack ids are in each
  summary. Tuning and development runs (`rta run`, `rta eval`, pilots) keep their fixed run ids.
- **Repeats (F8, R5).** A crash, a failed probe, a rules-only fallback or a write in doubt is
  repeated once, at once, before anything else, under `<dir>/repeat/<arm id>`. The failed run
  keeps `failure.json` (run id, reason), the repeat names it (`repeat_of`, `repeat_reason`), and
  `<dir>/reported-runs.jsonl` logs every start, failure, completion and skip. A failed repeat leaves
  the pair missing and stops the call. A run whose process stopped is repeated by the next call,
  before anything else; a completed run is never run again. A runs directory holding runs of
  another freeze is refused, and a model client's pin is checked once before any run (no call).
- **`rta eval --frozen` reads these runs.** A run's summary must carry a new run id of its arm and
  world (the fixed id `run_id_for` alone is refused), a list of degradations and an empty list of
  writes in doubt (`in_doubt`); a first run with a `failure.json` or writes in doubt is failed (the
  report gives `failure.json`'s reason), a repeat with either is refused, and a repeat must have
  another run id than the failed run and name it in `repeat_of`. The report lists the directory and
  run id used per arm and world, and the failed run's own run id. This replaces the interim rule of
  `2026-12-14-build-eval-from-frozen-records.md` that named a repeat by its path until F8.
- **`rta agreement` reads these runs too (R4).** Its FakeMeko side now also takes a reported run
  of `rta reported`: the arm's id plus its UTC stamp and random suffix, named by the run's own
  `run.json`. A reported run that failed (`failure.json`, or writes in doubt) is refused; its
  repeat is the one to compare. Without this, step 6's hit@3 and decision agreement could not be
  computed on the reported worlds.
- **Degraded worlds (B12).** Each reported run's summary lists its gateways' degradations (agent,
  reason, tool, bucket, time), and the frozen report states the number of degraded worlds, overall
  and per arm, with each degraded gateway's bucket and time (`rta/eval/degraded.py`).
- `docs/tuning-freeze.md`: rows W5, F8, B12, R5 and R6 and gap G6 updated. The dated plan row of
  15-18 Dec is left as written.
