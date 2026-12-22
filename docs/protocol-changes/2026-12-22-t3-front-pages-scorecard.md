# 2026-12-22: each walkthrough starts with a short table

No protocol rule, arm, prompt, memory, cutoff, score or saved run changes, and no number.

- **What is new.** `rta walkthrough` writes an "At a glance" table at the top of each walkthrough: what
  happened, what memory gave, the score against the cutoff, the action, the time before the harm, and
  the same event in the memory-off run. Code fills it from the runs and the labels.
- **Labels.** The table uses the ground truth, so it is the evaluator's. It has a heading of its own, and
  the detector's view still names no label (`test_no_label_in_the_detector_view`).
- **The cases are the same.** The rules that pick them did not change. The rule that picks the one event
  in the table is written in [`docs/walkthroughs.md`](../walkthroughs.md), "What each walkthrough shows".
- **The published pages** were generated again with the commands they give: the example of development
  world 100 and the walkthroughs of the reported world 3. The tables and the sentence that announces them
  are new; every other generated line is the same, byte for byte. World 3 was rebuilt from its seed for
  rendering only, as on 21 Dec 2026 ([that entry](2026-12-21-t3-reported-run-walkthroughs.md)), and gave
  the same `events.jsonl`. No arm was run on it, and no model or Meko was called.
- **The demo** shows and offers the same command's text, so its walkthroughs have the table too. Its
  decisions and traces do not change.

Whether an arm result informed this: no. A reader of the published pages asked for a summary of each
decision.
