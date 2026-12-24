# 2026-12-23: the demo shows the signed shared patterns, in a tab of its own

This corrects one entry. [The signed patterns'](2026-12-22-t3-shared-pattern-memory.md) says that the demo does
not call `attach_shared`. The demo's saved replays, its what-if replays and its lesson still do not. Its new tab
[Why Meko? A second detector](../ui.md#why-meko-a-second-detector) does, on FakeMeko only.

- **What.** The tab replays the open development world with the two detectors of
  [`rta second`](../second-detector.md): rules agents, the cutoff 72, waves 1 and 2 only. Then it plants a
  forged pattern and shows that the second detector rejects it. The replays start when the viewer presses a
  button, and nothing of them is saved.
- **Why.** One detector could do without Meko. The demo did not show what a second one gets from it.
- **What informed it.** The counts of `rta second` on the development worlds were known when the rule for the
  tab's example was written. The example is an illustration, not a result.

In `rta/detect` only a docstring changed. No arm, prompt, rule, cutoff, freeze record, saved replay or published
number changed, and no reported world is read or run.
