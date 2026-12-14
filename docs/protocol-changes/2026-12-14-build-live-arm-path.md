# 2026-12-14: the live arm path (before any reported world existed)

([`docs/live-runs.md`](../live-runs.md).) Items L1, L2, W5, F4, F8, F9, B3, B6, B11 and G11 of
[`docs/tuning-freeze.md`](../tuning-freeze.md). Code only; the protocol's rules are unchanged, and
the code follows them as amended on 13 Dec 2026 ("the owner's decisions before the tuning freeze",
decisions 6 (a) and 7 (a)).

`rta run` can now run a memory arm on live Meko (`record` or `live` mode) when the owner confirms
it (`--live-confirm`), and never inside a test run; `--live-dry-run` takes the same path on
FakeMeko. Each run gets a new run id and new datapacks made with `datapack_create`, one for each
datapack the arm uses (both for arm C's shape, the signals datapack for arm B's), written into a
live-run log next to the quota ledger, probed with fixed searches (no hit allowed) and their
memory counts (zero required; gap G4), and never used again (F9). The run's allocation,
⌈1.25 × cost⌉ per bucket, is its per-run caps; a reported world's run would use the study's pool,
which `rta live reserve` reserves (B3, B6). Before each world the ledger's and the owner's portal
counts are logged, in the run's start line before anything is spent, and the ledger takes the
larger (B11). A write in doubt, a failed probe, a
refusal by Meko's account cap before the run's allocation is used, a Meko call whose retries ran
out, a model failure and a crash fail the run, with the pending keys logged (F4); such a failure is
repeated once, at once, with a new run id, new datapacks and no cached answers; a run that was
interrupted or never ended counts as failed (the next live run logs its end, with its pending
keys), and is repeated by its world's next start only if no other live run started in between;
only one live world runs at a time (F8). A further run of a world needs a declared rerun after a change. Live runs call the model one call at a time, with no prefetch, and
refuse the shared answer cache (G11).

Not yet: the time-to-searchable measurement, the tuning waits and the settle waits (L3, L4, L7,
L10-L13), so a live run of a tuning world is refused until they exist; only development worlds run
live. FakeMeko runs keep their fixed run ids (the new run id per run is done for live runs only;
W5's FakeMeko part and R5's report rows are left to later changes). The status rows of L1, L2, W5,
F4, F8, F9, B3, B6, B11 in `docs/tuning-freeze.md` should be updated by a later edit of that page.

No arm result informed this change: it is the bookkeeping the protocol already required. The dry
runs made while writing it used rules agents on development world 100 on FakeMeko, and only their
call and case counts were read (to check that the probes count against the allocation); no score,
catch or false-positive count was looked at.
