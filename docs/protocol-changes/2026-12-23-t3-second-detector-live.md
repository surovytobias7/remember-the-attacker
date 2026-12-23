# 2026-12-23: exploratory, one live run with two detectors prepared, in place of a no-reuse world

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule, cutoff,
search limit, test or published number changes, and no reported world is read or run. Nothing has run on live Meko.

- **What.** `rta secondlive` runs row (b) of [`docs/second-detector.md`](../second-detector.md) on development world
  100 without reused identifiers: a dry run on FakeMeko, or once on live Meko with `--live-confirm`. Then it plants an
  unsigned pattern and shows what a detector does with it. The rule is in
  [`docs/live-second-detector.md`](../live-second-detector.md), written before any live run.
- **Its decision turns** hold the whole decision, as in `rta showcase`
  ([`2026-12-23-t3-complete-decision-trace.md`](2026-12-23-t3-complete-decision-trace.md)). That opt-in refused the
  opt-in signed patterns. Now it takes them, and names the confirmation of a signed pattern and why another was
  rejected. Both stay off in every arm, and the showcase's turns are unchanged.
- **A changed plan.** It takes the place of the December run of `rta noreuse` on world 100
  ([`2026-12-22-t3-live-recall-only.md`](2026-12-22-t3-live-recall-only.md)). That series is now worlds 101 to 104,
  four instead of five. Its rule said that no world is left out or replaced; [the page](../no-reuse.md) names the
  change.
- **Why.** December holds one run of this size, and with one detector it could not show what a shared memory is for.
- **What informed it.** The offline counts of both pages, world 100's among them. On FakeMeko the five worlds of the
  old plan have the same three catches each. No live run informed it.
