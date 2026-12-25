# 2026-12-25: a shadow run on a bank's own past events

- **What.** `rta shadow` ([page](../shadow.md)) reads past events from CSV files, replays them with the rules agents,
  without memory and with arm C's memory on FakeMeko, and writes a report. Its sample files are development world 102
  up to its third wave, exported by a script.
- **Why.** A bank had no way to try the detector on events of its own.
- **What stays.** The detector is used as it is, with no hook in it. On the sample both replays give the decisions of
  the normal replay of world 102, event by event, and a test compares them.
- **What informed it.** World 102 was chosen as the first development world that no page tells a story about, before
  its result was looked at. Afterwards the export was compared with the normal replay on all twenty development
  worlds, and the decisions were the same; each world's catches and false alarms were seen then. No arm result.

No arm, prompt, rule, cutoff, freeze record or published number changed, and no reported world is read or run.
