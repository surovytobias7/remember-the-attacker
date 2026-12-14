# Running the tests

```bash
uv run pytest -m "not live" -q          # the whole suite, one process
uv run pytest -m "not live" -q -n auto  # the same tests, one worker per CPU core (pytest-xdist)
```

Both commands run the same tests and must give the same result. Nothing in either calls Meko, AMP or
the Claude CLI: tests marked `live` run only with `--live` (tests/conftest.py).

## Where the time goes

The suite has about 2,000 tests. Measured on 14 Dec 2026 with `--durations=0` on the 4-core
development server, almost all of the time is in real replays of worlds through the detector and the
memory gateway (`rta/detect/pipeline.py`), spread over many tests of one to twenty seconds each.
World generation, fixtures and sleeps are small. The tests that replay most are in
`tests/test_live_tuning.py`, `tests/test_world.py`, `tests/test_live_runs.py`, `tests/test_detect.py`,
`tests/test_eval.py` and `tests/test_eval_frozen.py`.

Each replay checks its own result, so the replays are not shared or cached between tests. Two changes
make the suite faster without changing what any test checks:

- **Workers in parallel.** CI runs `pytest -n auto`, one worker per core. The GitHub runners have
  4 cores.
- **No disk flush in tests.** The quota ledger, the write index and the run logs call `os.fsync` so
  that they survive a crash of the machine. No test can crash the machine, and a test sees the same
  file contents with or without the flush, yet `fsync` took about a sixth of the time on Linux and much
  more on the Windows runners. `tests/fast_fsync.py` replaces it in every test with a check that the
  descriptor is open, so a closed descriptor still raises `OSError`. Tests that make `fsync` fail or
  stall wrap the replacement in the same way. Subprocesses started by a test use the real call.
  Set `RTA_TEST_REAL_FSYNC=1` to run the suite with the real call.

## Why the tests are safe in parallel

pytest-xdist starts separate processes, so each worker has its own environment, its own module state
and its own temporary directory under the base temporary directory (`<basetemp>/popen-gw0`, ...).

- The autouse fixture in tests/conftest.py gives every test a clean environment, its own `tmp_path`
  as the working directory, its own secrets file and its own quota ledger. Tests write only under
  `tmp_path`.
- No test opens a network port. The tests that start subprocesses give them files under `tmp_path`.
- The event store tests against PostgreSQL share one database, so the "Event store on PostgreSQL 16"
  CI job runs them in one process, without `-n`.

## Running the suite locally

Agents on the shared server should give the run a private temporary directory:

```bash
W=$(mktemp -d -p "$HOME")
uv run pytest -m "not live" -q -n auto --basetemp="$W/bt"
rm -rf -- "${W:?}"
```

Each worker takes about 400 MB. On a machine that is short of memory or already busy, use fewer
workers (`-n 2`) or none: when the memory runs out, workers wait on the disk and the parallel run
takes longer than the serial one.

## Timings

| Where | Before (one process) | After |
|---|---|---|
| CI, Lint and test (windows-latest), whole job | 22 min 33 s | to be measured |
| CI, Lint and test (ubuntu-latest), whole job | 7 to 9 min | to be measured |
| Development server, 4 cores, `pytest` only | 7 min 5 s to 7 min 29 s | to be measured |
