# 2026-12-14: τ(C, live) fitted from the live tuning runs' records; no dry run of seeds 2-22

Two changes, on branch `t3/live-tau-fit-and-dry-run-ban`.

**No `--live-dry-run` on the reported or burned seeds (the owner's decision of 14 Dec 2026).**
`rta run --live-dry-run` is refused on every reported seed (3-22) and on the burned seed 2, before
or after the tuning freeze. The refusal comes first in the live path
(`rta.detect.replication.refuse_dry_run`, called by `rta.detect.live.check_live_allowed` and by
`rta run` before it builds a model client), before the freeze record is read and before anything
is made, logged or spent or any world is built. Until now, after the freeze a dry run could take a
world of the live replication: it replayed and scored that reported world on FakeMeko, outside the
study's live-run log, as often as it was started. That was an extra look at a reported world
outside the one run per arm, backend and world ("Runs and reruns"). The live run of the replication
(`--live-confirm`) is unchanged. Before the freeze a dry run of these seeds was already refused
(seed 2 always, seeds 3-22 by the missing record); the refusal is now one rule with its own text.
The replication's tests still run its checks through the dry-run path on FakeMeko with this one
refusal lifted, and never build a reported world.

**τ(C, live) from records (item A8; code only, the protocol's rule is unchanged).** "Operating
point" fits τ(C, live) on live replays of the tuning worlds. The live path takes one world and
refuses `--fit`, so `rta tau` (`rta/eval/live_tau.py`, [`docs/live-tau.md`](../live-tau.md))
fits it afterwards from the two guided live tuning runs' records, by the procedure every τ uses
(`rta.eval.harness.fit_cutoff`), with no Meko or model call and no replay. It takes completed live
runs of arm C on the tuning seeds 0 and 1 only (any other seed is refused before any world is
built), the last run of each world in the live-run log, strict under the model pin, and writes
`fit-memory-patterns-model-live.json` with the freeze record's `taus` entry.

No arm result informed either change: no live tuning run exists yet. The tests use synthetic
records from FakeMeko runs of tuning worlds 0 and 1 with the rules agents, and one end-to-end test
takes the live path's dry run on FakeMeko: development world 100 (rules agents) to measure M, then
tuning worlds 0 and 1 with model agents on a fake in-process CLI (no program, no network, no model).
None of their results is examined beyond the checks of the fit.

In `docs/tuning-freeze.md`: rows A8 and L1, and the lines that listed τ(C, live)'s fit as missing
(section 2's item 2, "Blocked on" and the "Tue 15 - Fri 18 Dec" row of the timetable).
