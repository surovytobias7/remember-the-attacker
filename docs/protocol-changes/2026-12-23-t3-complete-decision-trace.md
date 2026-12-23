# 2026-12-23: the live showcase logs the whole decision in each decision turn

([`docs/live-showcase.md`](../live-showcase.md#the-decision-turn).) After the tuning freeze and the reported
results. The protocol does not ask for it, and no arm uses it.

- **What.** `rta.detect.decision_record`. In `rta showcase` a decision turn also holds the action, the cutoff,
  what each part gave to the score, every recalled memory with the reason code accepted or rejected it, the
  playbook, the cards and the case file, and what the analyst should look at. The turn's input and reasoning
  stay an arm's. `rta decision` reads a saved turn back. The run's own trace gets the same reasons.
- **Conversations.** The showcase's decider opens a new conversation every 40 decision turns, because live Meko
  has lost long ones. No quota counts that call.
- **Where it touches the detector.** A short hook in the pipeline before a turn is logged, one more field in
  `SharedMemory` (the hits of the last signals search, which nothing else reads), and a method of the gateway
  that only this module calls. All of it is off unless `replay_world(..., complete_turns=True)`. Without it the
  calls, the turns, the decisions and the traces are the same as before. With it the decisions and the metered
  calls are the same too.
- **What informed it.** No arm result. The 40 come from the sizes at which live Meko lost conversations on 15
  and 16 December.

No arm, prompt, rule, cutoff, freeze record or published number changed.
