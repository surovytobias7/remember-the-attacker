# 2026-12-24: the v2 calibration failed its budget check (exploratory v2)

Step 1 of the [v2 plan](../v2-protocol.md) was run with `rta v2cal` as merged on 20 December: arms A and C once on
each of `v2/cal/01`-`08`, with model agents on FakeMeko.

- **Result.** The combined action flags 54 of 1,072 genuine customers, and the plan allows 53.6. So the plan stops
  before any test world, as it says, with no other candidate ([V2 calibration](../v2-calibration.md#the-result)).
- **Not used.** No v2 test world, no v1 seed and no reported run.
- **Unchanged.** The v1 protocol, detector, prompts, pinned model, cutoffs, freeze record, runs and results, and the
  code of `rta v2cal`. The refusal of a v2 test world stays; one of its messages says now that there is no verifier.
