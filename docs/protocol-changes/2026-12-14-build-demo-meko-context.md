# 2026-12-14: The demo shows each case's Meko context and how a run uses Meko

`rta demo` has a sixth tab, "Meko context" ([`docs/ui.md`](../ui.md)): per-feature counts of the
Meko calls in each replay, which agent reads and writes which datapack, each case's memory reads,
knowledge-base section, memories written and decision-turn ids, and a download of the showcase
trace walkthroughs. It reads the existing replay outputs only. No arm, detector, evaluation or
protocol rule changed, no decision or trace changed, and no arm result informed it. The counts are
from FakeMeko replays of development worlds, waves 1 and 2, and the tab says so.
