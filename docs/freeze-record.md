# The tuning freeze record

The [evaluation protocol](evaluation-protocol.md) asks the tuning freeze commit to fix many values,
and [`docs/tuning-freeze.md`](tuning-freeze.md) lists them (section 1). Under its decision 5 (a),
which the owner accepted, the freeze commit is the merge commit on `main` of a record-only PR,
tagged `tuning-freeze`. That PR adds one file, [`rta/tuning-freeze.json`](../rta/tuning-freeze.json),
and nothing else. The code that reads it is already on `main`: the loader and the gate
([`rta/freeze.py`](../rta/freeze.py)), which unlock the reported seeds 2-21 and wave 3. So no code
changes after the tuning runs. The file does not exist before the freeze.

The record cannot hold the freeze commit's own SHA, because a commit cannot name itself. The
`tuning-freeze` tag names it. The result header (R1) prints the tag's commit.

## What the record unlocks

| Before the freeze (no record) | After the freeze (a valid record) |
|---|---|
| Every reported seed (2-21) is refused | The reported seeds that the record's world lists name may be generated and run. The others stay refused |
| Waves 1 and 2 are scored on every world | Every wave is scored on the unlocked reported worlds. Tuning and development worlds keep waves 1 and 2 |

A record that exists but is **not valid** unlocks nothing: every reported seed stays refused, with
the reason. A hand edit that breaks the record therefore locks the seeds again. No environment
variable or option can point the code at another file.

The gate is one function, `rta.freeze.unlocked_seeds()`. `rta.world.generator.check_seed` asks
it for every reported seed, and every refusal of a reported seed goes through `check_seed`.
`shown_waves` asks it before it shows wave 3:

| Where | What it refuses |
|---|---|
| `rta.world.generate` and `check_seed` (also `rta world generate` and `rta world oracle`) | A reported seed that the record does not unlock |
| `rta.detect.run.check_runnable`, used by `replay_world` and `run_world` (so `run_world_model` and the poisoning arms) and by `rta model plan` | Any seed other than 0-1 and 100-119, unless it is an unlocked reported seed |
| `rta.eval.harness.run_eval` | A reported seed that the record does not unlock, and reported and development worlds in one evaluation |
| `rta.detect.score.shown_waves` | Wave 3 on any world other than an unlocked reported one |

Some paths still refuse the reported seeds after the freeze. `rta run` takes only the tuning
seeds. `rta eval` takes only the development worlds. Stress variants and pilots run on tuning and
development seeds only. `rta eval` still fits τ on the tuning worlds. Reading the frozen τ from
the record instead is item R6, in a PR of its own.

## Loader API

```python
from rta.freeze import FreezeRecordError, load_record, unlocked_seeds

record = load_record()          # FreezeRecord, or None while no record exists
record.tau("C", "fake")         # the frozen τ of an arm on a backend ("fake" or "live")
record.tau("A", "live")         # B0 and A make no Meko call: their one τ serves both backends
record.reported_seeds           # the seeds that the world lists name
record.n_live, record.end_date, record.confirmatory["primary"].seeds, ...
unlocked_seeds()                # the gate: frozenset() before the freeze
```

`load_record` raises `FreezeRecordError` (a `ValueError`) for a record that is not valid.
`tau` raises `KeyError` for an arm and backend the record has no τ for. Records that passed
validation are kept in a cache keyed by their bytes, so each process generates the two tuning
worlds for the digest check only once.

## Validation

A record is valid only when all of these hold. They are checked in this order, and the first
failure is reported:

1. **Shape.** The file is UTF-8 JSON with no repeated key. pydantic validates it in strict mode
   with `extra="forbid"`. A missing field, an unknown field at any depth, or a wrong type is
   refused. Strict mode refuses a string `"72"`, a float `20.0` and `true` where a count is
   expected.
2. **The protocol's rules** ("How many worlds run live", "Poll budget", "Operating point"):
   - each bucket's allocation is ⌈1.25 × cost⌉. The cost is the larger of the two tuning worlds'
     counts, in exactly the ledger's buckets (`context_search`, `kb_search`, `memory_add`,
     `memory_search`, `turns`; step 1);
   - each bucket's available budget is the cap, minus the calls used at the freeze, minus the
     reserve of 500, minus two allocations. N_live allocations fit in it (steps 2-4);
   - N_live is 0 (none fits), 8, 10, 15 or 20;
   - the named month is no later than January 2027. The end date is a UTC time within that month
     (step 4, decision 3 (a));
   - a settle-time assumption that held needs the longest time-to-searchable. The settle time is
     then at least twice it, and at least the last tuning wait (L3, L11);
   - the primary test runs live exactly when N_live is set and the assumption held, over seeds 2
     to N_live + 1, with no descriptive replication (step 5). Otherwise it runs on FakeMeko over
     all of seeds 2-21 (step 6). Then arm C's live replication, if any, runs from seed 2 in seed
     order and fits in the available budget. A secondary list may be live only when the primary
     test is;
   - B0 and A have one τ each (backend `none`). B, C, D and D-naive each have a FakeMeko τ
     (decision 4 (a)). Every memory arm of a live list has a live τ, and so does C when a
     replication runs. τ lies on the grid 1-101, and each arm has at most one τ per backend;
   - every world list is non-empty, names reported seeds only, each once, in seed order. Each of
     primary and H2-H6 has a list;
   - M is at least 10. There is at least one probe and at least one part left out of the hash.
     The Meko retry schedule has three waits.
3. **The code.** The generator version is `GENERATOR_VERSION`, and the golden digests of seeds 0
   and 1 match the worlds generated now (SHA-256 of the canonical JSON of the manifest's file
   digests, as in `tests/test_world.py`). The model pin digest is the SHA-256 of
   `rta/detect/model_pin.json`'s canonical JSON (sorted keys, no spaces, so a change of line
   endings does not alter it). The model retry schedule equals the pin's `retry`.

## Fields

Schema `rta-tuning-freeze-v1`. Every field is required. A field marked "or null" must still be
present.

| Field | Item | Content |
|---|---|---|
| `schema` | | `"rta-tuning-freeze-v1"` |
| `generator` | W2 | `version`, and `golden_digests` with keys `"0"` and `"1"` |
| `model_pin_sha256` | M1-M4, M6 | Digest of the pin (see above). The pin holds the model id, CLI version, prompts, flags, settings and hashes |
| `taus` | A4-A9 | List of `{arm, backend, tau, tuning_benign_fp_customers, tuning_benign_cohort}`. `arm` is one of B0, A, B, C, D, D-naive. `backend` is `none`, `fake` or `live` |
| `settle` | L3, L11, L12 | `seconds`, `assumption_held`, `longest_time_to_searchable_seconds` (or null), `last_tuning_wait_seconds` (or null) |
| `poll` | L5, L6, L8 | `S`, `M`, `worst_case_per_bucket`, `writes_measured`, `turns_measured`, and `portal_meters`: per poll tool, whether the portal meters it |
| `probes` | L2 | List of `{datapack, tool, query, top_k}` |
| `costs` | B1 | Per bucket, `{world_0, world_1}`: each tuning world's count (the larger of the ledger's and the portal's increase, with the polls subtracted) |
| `allocation` | B3 | Per bucket |
| `budget` | B5 | Per bucket, `{cap, used_at_freeze, reserve, available}` |
| `n_live` | B7 | 0, 8, 10, 15 or 20 |
| `named_month` | B4 | `"YYYY-MM"` |
| `end_date` | B9 | ISO 8601 UTC, for example `"2027-01-10T23:59:00Z"`. It is also the missing-pair cutoff (decision 3 (a)) |
| `confirmatory` | B10 | `{primary, H2, H3, H4, H5, H6}`, each `{backend, seeds}` |
| `live_replication` | B10, step 6 | `{backend: "live", seeds}`, or null |
| `model_usage` | A12, B8 | List of `{arm, seed, calls, input_tokens, output_tokens, usage_limit_pauses}` per model-using arm and tuning world |
| `live_world_hours` | B9 | Wall-clock estimate per live world, or null |
| `retry` | F1, F2 | `model` (equal to the pin's `retry`), and `meko`: `{waits_seconds, rate_limit_wait_seconds, retried, not_retried}` |
| `hash_exclusions` | M5 | `left_out` (the parts left out of the configuration hash), and `no_backend_value_in_prompts: true` |

The `taus` entries also record each arm's tuning false positives, so the result header can print
them next to τ.

## Writing the record

The freeze PR writes the file by hand, or with a script, from the tuning runs' records. To check
it before the PR, put the file at `rta/tuning-freeze.json` and run
`uv run pytest tests/test_freeze.py -q`. `test_committed_record_if_present_is_valid` then loads
it, and any failure names the field and the reason. The tests use their own records in temporary
directories, so they pass with or without the committed file.
