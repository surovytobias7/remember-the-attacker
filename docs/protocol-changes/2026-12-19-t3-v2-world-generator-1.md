# 19 Dec 2026: the world-v2 generator, scenario manifests and the test-world gate

Step 1 of the [v2 plan](../v2-protocol.md) ("Scope and separation") asks for a separate generator
version, disjoint scenario manifests and an overlap check before calibration. This change adds
them ([V2 worlds](../v2-worlds.md)):

- `world-v2` in `rta/world/v2/`, beside `world-v1.1`. It changes no v1 module; a test pins all
  five files of seeds 0, 1 and 100 to their hashes from before the change.
- Scenarios `v2/cal/01`-`08` and `v2/test/01`-`20` with negative internal seeds (−20001 … and
  −21001 …), which no v1 command accepts and no v1 seed equals, and infrastructure pools 1-8 and
  101-120 whose identifiers and addresses never overlap.
- Committed manifests and an overlap check (`rta v2worlds check`) that fails if calibration and
  test share a world, seed, novel family or infrastructure pool.
- Novel wave-3 families: `cal-mfa-downgrade` and `cal-chat-recovery` for calibration only;
  `test-remote-access`, `test-sleeper-enrol` and `test-mule-fanout` for test only. Waves 1 and 2
  repeat v1's known playbooks. Six genuine customers per world open their account during the month.
- `rta v2worlds generate` writes calibration worlds only. Every test world is refused before
  anything is built, until a verified v2 freeze record exists; none exists, and neither does its
  verifier, so a record file alone is refused too. The tests' builder guard also stops every v2
  test seed.

No arm result informed this change. No v2 test world was generated, and no v1 seed 2-22 was
generated, run or scored. Only a rules-only B0 smoke check ran, on `v2/cal/01`, and it checks only
that every event gets one decision. The v1 protocol, arms, prompts, rules, cutoffs, freeze record
and results are unchanged.
