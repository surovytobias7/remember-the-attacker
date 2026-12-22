# 2026-12-21: trace walkthroughs of the reported runs, one of them a wave-3 miss

No protocol rule changes, and no arm, prompt, memory, cutoff, score or saved run changes.
`rta walkthrough` reads finished runs only. [`docs/walkthroughs-reported.md`](../walkthroughs-reported.md)
is a description of four single cases, not a result; [`docs/results.md`](../results.md) stays the only
source of result numbers.

- **The selection rule came first.** The protocol does not name a world for the walkthroughs, so a
  rule was committed on its own, before any reported decision, trace, event or label was read for
  this work: the first reported world in seed order in which the built-in pick finds all three kinds
  of case, and in it the first wave-3 campaign that arm C missed and searched Meko on. World 3 met it.
  The published results were already known.
- **World 3 was rebuilt for rendering only,** with `rta world generate --seeds 3`, because a reported
  run saves no world. `rta eval --frozen` rebuilds the reported worlds for their labels in the same
  way. No arm was run or replayed, and no model or Meko was called. World 3 is also in the live
  replication planned for January 2027; the page shows its labels to readers, never to an arm.
- **Wave 3.** `rta walkthrough` holds wave 3 out by default, as before. The new `--missed-wave-3`
  shows one missed wave-3 campaign. The protocol allows this after the freeze and for the unlocked
  reported worlds only ("Wave 3 is shown only for unlocked reported worlds (`shown_waves`). Tuning and
  development worlds keep waves 1-2", Changes, 13 Dec 2026), and the option asks that same gate. The
  ban on examining wave-3 campaign events ("Worlds") concerns the tuning worlds during tuning.
- **Checks and header.** A world given with `--world` is now compared with the run (generator version,
  every event's id, time and account, and, for a reported run, the channels the model was asked about
  at every update shown, the wave-3 case included).
  A reported run prints the result header of "Runs and reruns". The demo's walkthroughs are unchanged,
  byte for byte. For other runs two rare lines read better: an update of arm D that recalled nothing
  says so, and a model agent that gave a risk but named no signal is shown that way.

Whether an arm result informed this: the choice to show a miss came from the published wave-3 result;
nothing in the detector or the evaluation was set on it.
