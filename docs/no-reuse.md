# Returning attackers who reuse nothing, once on live Meko

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it.

In the [stress study](stress-worlds.md#breaking-the-rings-link) one kind of world leaves memory no exact
identifier to recognise: the attackers who come back use new devices, payees, caller numbers and servers. There
arm C's memory still caught 58 of 120 returning campaigns before the harm, and the same rules without memory 2.
That was on FakeMeko only. This page prepares the same kind of world on live Meko.

> **The question.** When returning attackers reuse no exact identifier, does the detector catch the same
> campaigns with live Meko's answers as with FakeMeko's, and what carried each catch?

## The rule

Written and committed on 22 December 2026 before anything on this page was counted.

**The world.** The variant `reuse-0-shown-ring-0` of the stress study, as `generate_stress` builds it: reuse
probability 0, ring link 0, every call shown. Rules agents, so no model is called. The replay stops at the first
second of wave 3's first day. That wave is held out on development worlds, so it is not even read here, and the
run costs less. Every campaign of waves 1 and 2 must be over by then; code checks it.

**The memory.** Arm C's shape and nothing else: shared signals, confirmed patterns and the decision turns. No
playbooks, pattern cards, case files, token records or retrieval gaps.

**Which worlds.** The development seeds in their order: 100, then 101, then 102, and so on, one live run each.
A world is started only when every world before it has a completed run. A completed world is never run again,
and no world is left out or replaced, whatever it shows. **How many** is set by the budget alone and written on
this page before the first live start.

This rule is not blind. The stress study published, for each of the 20 worlds, how many more campaigns arm C
caught than arm A. The first five have 3 more each, the mean is 2.8. So the first worlds are ordinary, slightly
above the mean.

**The cutoff.** 72, for memory on and off, as the stress study fitted it for this variant on its tuning worlds
0 and 1 (at most 5% of the genuine customers flagged there). Nothing is fitted to the live run.

**What is compared, campaign by campaign.** Three replays of the same world: memory off, arm C on FakeMeko, arm
C on live Meko. A campaign is caught when one of its events before the completion event scores at least 72. For
each of the six wave-2 campaigns:

- caught or not in each of the three;
- for a catch with memory, the evidence in force at its first flag, in the stress study's classes: an exact
  identifier of a confirmed attack, a recalled pattern, another customer's recent case, or none;
- which memory Meko returned that brought this evidence, by its id, to look it up in the portal.

Beside it: how many updates of wave-2 campaigns' cases had an exact identifier in force, the same counts for
wave 1, how many genuine customers each of the three flags, and how many events were decided otherwise on live
Meko than on FakeMeko.

**A check of the claim itself**, offline, over all 20 worlds, because "only memory can help here" is easily read
as "only Meko can". Two more replays, both with arm C's memory and cutoff:

- **no answers:** every search comes back empty. What this still catches needs no search;
- **no search:** code checks everything it holds in the process by itself, every confirmed pattern and every
  other customer's case it has seen, with the same checks. What this catches needs no Meko.

**All of it is reported, whatever it shows:** a completed run with its numbers, a failed one as failed, and a
search that Meko did not answer as such.
