# 2026-12-14: the live study's budget arithmetic as code (rta budget)

`rta budget plan` computes items B1, B3, B5-B7 and B9 of `docs/tuning-freeze.md` from the owner's
readings ("How many worlds run live", steps 1-6, and "Poll budget"), and `rta budget reconcile`
checks B11 before each live world (step 7). See [`docs/budget.md`](../budget.md). The rules are the
protocol's; three choices it leaves open are made as follows, each the conservative one:

- **The wall-clock estimate per world (step 4) is the larger tuning world's**, as the cost per
  world is (step 1). Step 4 says the estimate comes "from the tuning runs" without saying how the
  two combine.
- **A repeat counts as one more live run of arm C** in the time estimate (steps 4 and 6): a repeat
  is of the run that failed, and only arm C runs live.
- **Reconciliation has no tolerance** (step 7): any difference between the ledger and the portal
  is shown and the ledger takes the larger, as the protocol says. The tool refuses a world when,
  after that, a bucket's balance under the cap is below one allocation, when the ledger records
  that Meko reported a run bucket used up, or when the world would start outside the named month
  or after the end date; it warns when the balance holds fewer
  allocations than the study may still need.

No arm, detector, memory, scoring or protocol rule changed, and no arm result informed this: the
tests use synthetic numbers, and the worked example uses FakeMeko's predicted costs from
`docs/tuning-freeze.md`, "Measured for this plan".
