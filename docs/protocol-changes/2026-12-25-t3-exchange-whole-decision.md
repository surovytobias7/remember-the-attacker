# 2026-12-25: the exchange can keep its whole decisions in Meko

- **What.** With `rta exchange --complete-turns` both detectors of the
  [exchange](../exchange.md#the-whole-decision-in-meko) write complete decision turns and case files, as the live
  showcase does. The turn also names the signer, the parents and the withdrawals of the patterns that the decision used
  or refused.
- **Why.** The exchange refused complete decision turns before, so Meko did not hold why a detector decided.
- **What stays.** It is off unless asked for, in every arm, in the count and in the demo. With it on, the detectors
  decide the same (a test compares both). FakeMeko only.
- **What informed it.** The exchange's story on development world 101. No arm result.

No arm, prompt, rule, cutoff, freeze record or published number changed, and no reported world is read or run.
