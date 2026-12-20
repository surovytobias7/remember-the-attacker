# Reported runs on FakeMeko: `rta reported`

After the tuning freeze, the primary test and H2-H6 run on FakeMeko over the reported worlds 3-22
(the freeze record's confirmatory lists; owner's decision 2 of 13 Dec 2026). `rta reported`
(`rta/detect/reported.py`) makes those runs: every arm once on every reported world, at the arm's
frozen τ. `rta eval --frozen --runs <dir>` then scores them without replaying anything
([`docs/evaluation-harness.md`](evaluation-harness.md), "Frozen mode"). It covers items W5, F8, R5,
R6, G6 and B12 of [`docs/tuning-freeze.md`](tuning-freeze.md). All 120 reported runs were made after
the freeze of 17 Dec 2026 and are scored in [`docs/results.md`](results.md).

```bash
uv run rta reported --runs data/generated/reported            # every arm, every reported world
uv run rta reported --runs data/generated/reported --seeds 3,4 --arms B0,A,C
uv run rta eval --frozen --runs data/generated/reported --out data/generated/eval
```

`--seeds` takes reported worlds of the record (default: all of them) and `--arms` any of B0, A, B,
C, D, D-naive (default: all six). Each arm runs with its own agents; the model arms use the model
client of [`docs/model-mode.md`](model-mode.md) (`--parallel`, `--model-cache run` or `off`). The
command never calls Meko, whatever `RTA_MEKO_MODE` says: every run has its own FakeMeko.

## What it refuses, before any world is built

- No freeze record (`rta/tuning-freeze.json`), or a record that is not valid
  ([`docs/freeze-record.md`](freeze-record.md)).
- A `tuning-freeze` tag that is missing or holds another record than the one in use (the check of
  `rta eval --frozen`).
- The burned seed 2, always, and any seed that the record's primary list does not name.
- An unknown arm, and two arms that would share one run but have different τ.
- A model client that is not strict (a reported run never falls back to the rules),
  `--model-cache shared` (a run starts with no cached answers), and a model client whose isolated
  configuration or pin check fails: before any run it restores the configuration and checks the
  pin once, with no model call.
- A runs directory holding a run that was not made by `rta reported` under this freeze (another
  run id form, freeze commit or τ): a runs directory serves one freeze.
- A selection (`--seeds`, `--arms`) that leaves out a failed run still owed its repeat.

## State per run (W5)

Each run and each repeat gets:

- a **new run id**: the arm's fixed id (`run_id_for`, for example `seed-3-memory-patterns-model`),
  the UTC start and a random suffix, as `seed-3-memory-patterns-model-20261230T101500Z-3fa9c1`;
- a **new FakeMeko instance**, with new datapacks made in it with `datapack_create` and probed
  empty (`datapack_describe`'s memory count must be 0), never used by another run;
- a **new, empty write index** in every gateway;
- **no cached model answers**: the model client keys its answer cache by the run id, so a new run
  id finds none.

The run id and the datapack ids are recorded in the run's `summary.json`.

## Where the runs are written

| Path | What |
|---|---|
| `<runs>/<arm id>/` | The arm's run of the world: `run.json` first (run id and how it runs), then `summary.json`, `decisions.jsonl`, `trace.jsonl` and, for D and D-naive, `injected_decisions.jsonl` |
| `<runs>/<arm id>/failure.json` | A failed run's run id and reason |
| `<runs>/repeat/<arm id>/` | Its one repeat, if it failed; the repeat's summary names the failed run (`repeat_of`, `repeat_reason`) |
| `<runs>/reported-runs.jsonl` | One line per start, failure, completion, skip and missing pair |

Each `summary.json` holds what `run_world` writes (`memory`, `poisoning`, `cutoff`,
`generator_version`, `seconds`, `decisions_sha256`, `stats`), plus `run_id`, `backend`,
`tuning_freeze_commit`, `datapacks`, `degradations`, `in_doubt` (memory writes whose outcome is
unknown), `repeat_of` and `repeat_reason`. It holds no
score: `rta eval --frozen` scores the runs.

## Failures and repeats (F8)

A run fails on a crash (any exception, for example a model call whose retries ran out or a pin
mismatch), a failed probe, a rules-only fallback or a memory write in doubt (listed in the
summary's `in_doubt`). It is then repeated **once, at once**, before the next arm or world, with
all of the state above new. The reason recorded drops the model client's advice to resume from
cached answers, which does not hold here. A failed repeat leaves the pair missing: nothing is
repeated a second time, and the command **stops** there, ends with status 3 and lists the missing
pairs, so that a fault in the set-up cannot use up the repeats of every other pair. Check the
set-up before calling it again.

Called again on the same runs directory, the command skips every completed run and repeat, so a
long study can continue where it stopped. A run whose process stopped (a `run.json` without
`summary.json` or `failure.json`) counts as failed: it gets a `failure.json` ("the run did not
finish") and is repeated before anything else, as the protocol counts a run started again after a
failure as a repeat. `rta eval --frozen` reads the same failures: `failure.json` and `in_doubt`
mark a run failed, and a repeat with either is refused. Run one process at a time per runs
directory.

## Degraded gateways (B12)

A gateway that degrades is kept as it ran (protocol, "How many worlds run live", step 7). Each
summary lists its degradations (agent, reason, tool, bucket, time), and the report of
`rta eval --frozen` states the number of degraded worlds, overall and per arm, and lists each
degraded gateway with its bucket and time (`rta/eval/degraded.py`).

## Tests

`tests/test_reported_runs.py` never builds a reported world: development world 100 stands in for
them (`reported_worlds` is replaced), the record is the synthetic one of `tests/test_freeze.py`,
and the generator's builder is guarded (`tests/reported_guard.py`). Each refusal is checked to come
before any world is built or any run directory is written. Only the rules agents and a stub runner
run.
