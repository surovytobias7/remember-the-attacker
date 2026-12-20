# 20 Dec 2026: launcher for the v2 calibration runs (exploratory v2)

[V2 calibration](../v2-calibration.md) adds `rta v2cal`, the launcher for step 1 of the
[v2 plan](../v2-protocol.md): model runs of arms A and C on `v2/cal/01`–`08` on FakeMeko with a
strict client (no rules-only fallback), then each arm's cutoff fitted on the pooled benign cohort
of those eight worlds and the 5% budget check of the combined action (`profiled`, with `hybrid`
reported beside it).

- **Not used.** No v2 test world, no reported run and no v1 seed 2–22. The v2 generator's gate
  still refuses every test world.
- **Unchanged.** The v1 protocol, detector, prompts, pinned model, cutoffs, freeze record and runs.
- **Results.** None informed this change: it adds the launcher only. Its runs and fit are reported
  separately.
