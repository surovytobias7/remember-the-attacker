# 2026-12-22: The demo can replay a development world without an analyst confirmation

`rta demo` ([`docs/ui.md`](../ui.md)) has a switch per analyst confirmation. Switching one off replays
memory on (rules agents, FakeMeko, the default cutoff) from an analyst feed without that item and shows
which catches of waves 1 and 2 are lost, which stay and why. It is an illustration for viewers of the
demo, not an ablation of the study, and it reports no result.

- **What the replay gets.** The same accounts and events as `rta run` and the shorter feed; nothing of
  the labels and no word of what was withheld. The labels are read after the run, as elsewhere in the
  demo.
- **Where it runs.** On development worlds (100-119) only, in the app's memory. It writes no run
  directory, and the demo's saved replays and their stamp stay as they are.
- **What was looked at.** Waves 1 and 2 of worlds 105 and 100, with each confirmation withheld in turn
  and with several withheld at once. No wave-3 event or outcome was looked at. Before the merge, the
  reviewer replayed all twenty development worlds with every set of confirmations withheld, to check that
  they equal the saved replays where they should and that the texts hold. Nothing was changed because of it.

**What informed it.** The reported results were known when this was written, and nothing was set from the
what-if replays. The demo only displays runs: no arm, detector, prompt, cutoff, search limit, harness,
protocol rule or published number changed.
