# 2026-12-23: the walkthroughs come first, and the front pages say what Meko adds

No protocol rule, arm, prompt, memory, cutoff, score, saved run or decision changes, and no number.

- **`rta walkthrough` writes the walkthroughs first.** The run outputs, the note on wave 3, the result header
  of "Runs and reruns" and the checks of the world follow them, under a heading of their own. The rules that
  pick the cases did not change.
- **[`docs/walkthroughs-reported.md`](../walkthroughs-reported.md)** opens with a chosen example, attack W2-05
  of development world 105, in which a recalled pattern decides. It is labelled as chosen and as no result.
  The study's four cases follow, and the method, the commands and the hashes stand below them. The four were
  generated again from the same saved runs, which were only read, and from world 3, rebuilt from its seed for
  rendering only, as on 21 Dec 2026 ([that entry](2026-12-21-t3-reported-run-walkthroughs.md)). It gave the
  same `events.jsonl`. The lines on the runs moved; every other generated line is the same, byte for byte. No
  arm was run on it, and no model or Meko was called.
- **[`docs/walkthroughs.md`](../walkthroughs.md)** no longer prints the example of development world 100; it
  links the new one.
- **The front pages** (README, [`docs/submission.md`](../submission.md), [`docs/meko-usage.md`](../meko-usage.md))
  no longer say that the detector remembers a help-desk script, whose words it never reads, or that the agents
  search the memory they share, which the decider does for them. Beside the stress test's 58 of 120 they give
  the 61 that code catches with no search, and beside "never flagged" the score of 71 under the cutoff of 72.
  They say what Meko adds over a list in the process.

Whether an arm result informed this: the example was chosen because of its outcome, and the page says so.
Nothing in the detector or the evaluation was set on it. A reader of the published pages found the other points.
