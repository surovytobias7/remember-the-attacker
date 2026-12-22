# 2026-12-22: The demo opens on world 105 and prefers a catch that a recalled pattern carried

`rta demo` ([`docs/ui.md`](../ui.md)) now shows development world 105 by default instead of world
100, and its showcase rule prefers a wave-2 campaign that memory on caught before the harm, memory off
did not, and a recalled pattern carried (a pattern that `context_search` returned and code verified,
with no exact identifier of a confirmed attack). Where a world has none, the earlier rule applies
unchanged. This changes what the 12 Dec 2026 demo entry in the protocol's Changes says about the
default and the rule.

Why: on world 100 the showcased catch comes from an exact identifier matched in process, so the demo
did not show a recall from Meko's memory that counted. The rule and the default were chosen after
looking at waves 1 and 2 of all twenty development worlds (rules agents, FakeMeko), the pilot's
worlds; no wave-3 event or outcome was looked at. The page says that the case was chosen for this and
gives the pilot's split of memory's 30 extra catches: 22 from exact identifiers, 7 from recalled
patterns, 1 from a shared signal. It also gives the pilot's cost: 102 of 2,680 genuine customers flagged
with memory on, 93 with memory off.

The demo only displays runs. No arm, detector, evaluation or protocol rule changed, every decision and
trace stays the same, and the rule of `rta walkthrough --pick showcase` is unchanged.
