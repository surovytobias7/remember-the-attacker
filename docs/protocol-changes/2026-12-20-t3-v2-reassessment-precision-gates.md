# 20 Dec 2026: gated step-up reassessment on fresh calibration data (exploratory v2)

[Novel-attack detection](../v2-novel-detection.md#gated-reassessment-on-fresh-calibration-data-opt-in-version-reassess-gated-v1)
adds an opt-in, model-free policy, `reassess-gated-v1`, beside the step-up reassessment frozen on
19 Dec. It is the frozen reassessment plus optional precision gates. The chosen one,
`no_transfer_new`, stops a first transfer to a payee added in the window from escalating a case on
its own. The policy raises only an allow or a step-up to a hold, so it never downgrades A.

- **Data.** Rules-only B0 replays of the v2 calibration worlds `v2/cal/01`–`08` (waves 1–3 scored)
  and of the development worlds 100–119 (waves 1–2 scored). B0 ran with its own step-ups and with a
  pessimistic stand-in for A that also steps up in-case events scoring 40–49.
- **Not used.** No reported run and no v1 seed 2–22 was read, run or scored. No v2 test world was
  generated or scored. No model or Meko call was made.
- **Selection.** The selection rule was committed (`eb4687b`) before the grid ran on the committed
  code (`1fb8548`). An exploratory prototype of two of the gates had been seen before the rule was
  written; the page discloses it.
- **Result.** On these worlds the choice keeps every early catch of the frozen reassessment. It
  flags 4 instead of 7 extra genuine customers on calibration and 9 instead of 13 on development
  with B0's step-ups. With the pessimistic stand-in it flags 4 instead of 20, and 9 instead of 46.
- **Confirmation.** Model runs of A and C on `v2/cal/01`–`08`, then on `v2/test/01`–`20` after the v2
  freeze, are still needed. This change does not do them.
- **Unchanged.** No v1 protocol, detector, prompt, cutoff, freeze record or run, and no parameter
  frozen on 19 Dec (`rta.detect.anomaly.FROZEN`, `rta novel`).

Rules-only B0 results on the calibration and development worlds informed the choice, as described.
No model arm result informed it, because none exist for these worlds.
