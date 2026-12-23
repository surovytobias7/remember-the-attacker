# 2026-12-23: exploratory, the variant without reused identifiers prepared for the study's model agents

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule,
cutoff, search limit, test or published number changes, and no reported world is read or run. No model has been
called for it.

- **Why.** The stress study's variant `reuse-0-shown-ring-0` is where memory matters most, and it was counted with
  rules agents only. The study's detector uses model agents.
- **What.** `rta noreusemodel` runs the variant's development worlds 100 to 119, up to the first day of wave 3, once
  without memory and once with arm C's, with the pinned model agents on FakeMeko. A strict client, no shared
  answers, no choice of worlds or arms, and no count before all 40 runs are complete. The rule is in
  [`docs/no-reuse-model.md`](../no-reuse-model.md), "The rule", committed before any model call.
- **Cutoffs.** The frozen ones of arms A and C, 88 and 89. No new fit: on the variant's tuning worlds 0 and 1 the
  genuine customers' case updates ask the agents the same questions as in the main world.
- **What informed it.** The result with rules agents on the same 20 worlds is known, campaign by campaign.
