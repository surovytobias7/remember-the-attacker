# Running the tests

```bash
uv run pytest -m "not live" -q          # the whole suite, one process
uv run pytest -m "not live" -q -n auto  # the same tests, one worker per CPU core (pytest-xdist)
```

Both commands run the same tests and must give the same result. The tests that open the demo app or
draw the result charts need the optional `ui` extra and are skipped without it; with it installed
(`uv sync --extra ui`) the same commands run them too. CI does both: the suite without the extra, then
these test files with it, where a skipped test fails the step. Nothing in either calls Meko, AMP or
the Claude CLI: tests marked `live` run only with `--live` (tests/conftest.py).

## Where the time goes

The suite has over 3,200 tests (23 Dec 2026). Measured on 14 Dec 2026, when it had about 2,000, with
`--durations=0` on the 4-core development server, almost all of the time is in real replays of
worlds through the detector and the memory gateway (`rta/detect/pipeline.py`), spread over many
tests of one to twenty seconds each. World generation, fixtures and sleeps are small. The tests that
replay most are in `tests/test_live_tuning.py`, `tests/test_world.py`, `tests/test_live_runs.py`,
`tests/test_detect.py`, `tests/test_eval.py` and `tests/test_eval_frozen.py`.

Some test modules already share their replays through module-scoped fixtures (for example
`small_eval` in tests/test_eval.py, `built` in tests/test_eval_frozen.py and tests/test_agreement.py,
`runs` in tests/test_poisoning.py and tests/test_ui.py). Those fixtures stay as they are; the other
tests check a replay of their own, and nothing new is shared or cached. Two changes make the suite
faster without changing what any test checks:

- **Workers in parallel.** CI runs `pytest -n auto`, one worker per core. The GitHub runners have
  4 cores. With the default distribution, the tests of one file can run on several workers, and each
  of them builds the file's module-scoped fixtures once. `--dist loadfile` would build each only once,
  but it keeps a whole file on one worker: on the development server, with 2 workers, it took
  18 min 14 s against 6 min 47 s for the default under a similar load, so CI keeps the default.
- **No disk flush in tests.** The quota ledger, the write index and the run logs call `os.fsync` so
  that they survive a crash of the machine. No test can crash the machine, and a test sees the same
  file contents with or without the flush, yet `fsync` took about a sixth of the time on Linux and much
  more on the Windows runners. `tests/fast_fsync.py` replaces it for the whole session, so also in
  module-scoped fixtures, with a check that the descriptor is open: a closed or invalid descriptor
  still raises `OSError`. The check is more lenient than the real call for a read-only descriptor
  (rejected on Windows) or a pipe (rejected on Linux); every `fsync` in `rta/` passes a file opened
  for writing. Tests that make `fsync` fail or stall wrap the replacement in the same way.
  Subprocesses started by a test use the real call. Set `RTA_TEST_REAL_FSYNC=1` to run the suite
  with the real call.

## Why the tests are safe in parallel

pytest-xdist starts separate processes, so each worker has its own environment, its own module state
and its own temporary directory under the base temporary directory (`<basetemp>/popen-gw0`, ...).

- The autouse fixture in tests/conftest.py gives every test a clean environment, its own `tmp_path`
  as the working directory, its own secrets file and its own quota ledger. Tests and fixtures write
  under the base temporary directory: `tmp_path`, or `tmp_path_factory.mktemp(...)` in the
  module-scoped fixtures. Each worker has its own base temporary directory. The one exception is
  the code under test itself: `rta` creates a few uniquely named directories with `tempfile` (for
  example `rta-searchable-*` in rta/detect/tuning.py and `rta-demo-*` in rta/commands/demo.py) and
  deletes them when it is done. They go to the system temporary directory (`TMPDIR`), and their
  unique names keep workers apart there too. So no two workers share a file.
- No test opens a network port. Most tests that start subprocesses give them files under
  `tmp_path`. The ones in tests/test_memory_gateway.py that check the live tests are skipped run an
  inner pytest from the repository root with `-p no:cacheprovider`; it only collects and skips
  tests/test_memory_live.py and writes nothing to the repository.
- The event store tests against PostgreSQL share one database, so the "Event store on PostgreSQL 16"
  CI job runs them in one process, without `-n`.

## Running the suite locally

Agents on the shared server should give the run a private temporary directory. `--basetemp`
covers the tests' own files; `TMPDIR` also moves the directories that `rta` creates with
`tempfile` out of the shared `/tmp`:

```bash
W=$(mktemp -d -p "$HOME")
TMPDIR="$W" uv run pytest -m "not live" -q -n auto --basetemp="$W/bt"
rm -rf -- "${W:?}"
```

Each worker takes about 400 MB. On a machine that is short of memory or already busy, use fewer
workers (`-n 2`) or none: when the memory runs out, workers wait on the disk and the parallel run
takes longer than the serial one.

## Timings

Measured on 14 Dec 2026. The CI "before" is the run on `main` at cd79fbd, the commit this change
started from; the "after" is the first run of PR #68 (`-n auto`, default distribution, fsync replaced
per test). The test counts are the same before and after: 2009 passed and 56 skipped on Linux, 2008
passed and 57 skipped on Windows (one more test is skipped there by design); pytest-xdist does not
print the one deselected live test.

| Where | Before (one process) | After |
|---|---|---|
| CI, Lint and test (windows-latest), pytest step | 21 min 30 s (job 22 min 0 s) | 8 min 15 s (job 8 min 47 s) |
| CI, Lint and test (ubuntu-latest), pytest step | 5 min 21 s (job 5 min 34 s) | 2 min 43 s (job 2 min 56 s) |
| Development server, 4 cores, pytest only | 7 min 5 s to 7 min 29 s | 3 min 33 s with `-n 2` |

The development server is shared, so its timings vary with the load of other work: the same
`-n 2` run took 6 min 47 s when other agents' test runs were using the cores.

On 25 Dec 2026 the suite had about twice as many tests as on 14 Dec (4,272 passed on Windows). The
Windows jobs that passed that morning took 12 to 25 minutes. One slow runner needed 27 min 23 s for the first
pytest step alone, with all its tests passed, and the job was cut off at its limit of 30 minutes.
The limit has been 45 minutes since then.
