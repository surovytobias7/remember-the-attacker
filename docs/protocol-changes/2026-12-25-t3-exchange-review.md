# 2026-12-25: a review list after a withdrawal

- **What.** `rta exchange --review` lists, for each bank, the cases in which a withdrawn pattern counted, with the action
  and the score of then, both again without the pattern, and advice by a fixed rule
  ([page](../exchange.md#the-review-list)). `--review --count` counts it on the 20 development worlds.
- **Why.** The exchange stops a wrong pattern, but nobody was told whom it had touched before.
- **What it reads.** The complete decision turns and the withdrawals in Meko, and the bank's own case list. It opens a
  conversation of its own, as every reader does, and stores nothing.
- **What stays.** Everything a detector decides. `docs/results/exchange.json` is unchanged; the new numbers are in
  `docs/results/exchange-review.json`. The advice uses no label.
- **What informed it.** The decisions of the development worlds were seen before the rule of the advice was final. It has
  no number to tune.

Exploratory, rules agents and FakeMeko. No arm, prompt, rule, cutoff, freeze record or published number changed, and no
reported world is read or run.
