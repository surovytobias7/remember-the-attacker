# 2026-12-24: exploratory, the second detector prepared for the study's model agents

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule,
cutoff, search limit, test or published number changes, and no reported world is read or run. No model has been
called for it.

- **Why.** What a second detector learns through Meko alone was counted with rules agents only. The study's detector
  uses model agents.
- **What.** `rta secondmodel` runs the same six rows on the same 40 development worlds (seeds 100 to 119, normal and
  without reused identifiers, up to the first day of wave 3) with the pinned model agents on FakeMeko. A strict
  client, no choice of worlds or rows, and no count before all 20 runs are complete. The rule is in
  [`docs/second-detector-model.md`](../second-detector-model.md), "The rule", committed before the code of the count
  and before any model call.
- **One answer per question.** Within a world every row uses the same answer to the same question, and the finished
  runs of `rta noreusemodel` with memory answer what they were already asked. The arms of the study never share
  answers; this is not a run of an arm.
- **Cutoffs.** The frozen ones of arms A and C: 88 without memory, 89 with it. No new fit.
- **What informed it.** The result with rules agents on the same 40 worlds and the finished runs of
  `rta noreusemodel` are known, campaign by campaign.
