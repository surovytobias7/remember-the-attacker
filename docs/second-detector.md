# A second detector that learns only through Meko

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it. Everything here
runs on FakeMeko, the project's stand-in for Meko, with rules agents. **It has not run on live Meko.**

One detector keeps in its own process what analysts confirmed, so it could do without a shared memory
([we counted that](no-reuse.md#is-it-really-the-search)). A second detector cannot: it was not there. This page
asks what it gets when Meko is the only thing the two share.

> **The question.** A detector starts empty after the last confirmed attack. How many returning attackers does
> it catch before the harm without Meko, with Meko as the detector works today, and with Meko when it takes the
> signed patterns from the memory itself ([how](shared-memory.md))? And how close does it come to a detector that
> ran all the time?

## The rule

Written and committed on 23 December 2026, before the code of the count existed and before anything on this page
was counted.

**The worlds.** The 20 development worlds, seeds 100 to 119, each in two kinds:

- **normal:** the world of the study's design. Returning attackers reuse a part of their devices, payees, caller
  numbers and servers;
- **no reuse:** the variant `reuse-0-shown-ring-0` of the [stress study](stress-worlds.md). Returning attackers
  reuse none of them.

The replay stops at the first second of wave 3's first day, which is held out on development worlds. No world is
left out, whatever it shows.

**The handover.** It is the time of a world's last analyst confirmation. Detector 1 gets every event up to and
including that second, and all three confirmations. Detector 2 gets every event after it. It is a new process
state: the customers' accounts as they were on day 0, no earlier event, no case, no pattern, no identifier. It
gets no confirmation of its own, because none is left. The two share the two Meko datapacks and nothing else.

**The cutoff.** 72 for everything, as fitted for rules agents on the tuning worlds, for both kinds of world. Nothing
is fitted here.

**The rows.** Rules agents. Every row is counted on the events after the handover only:

| Row | What it is |
|---|---|
| one detector | It ran all the time, with the memory of arm C. What there is to keep. |
| (a) without Meko | Detector 2 without any memory. |
| (c) Meko, no rebuild | Detector 2 on detector 1's datapacks, as the detector works in the study: a recalled pattern counts only if the same process learned it. |
| (b) Meko and rebuild | The same, but patterns are signed, and taken from the recalled memory. |

Two more rows, to say what (b) shows and what not:

| Row | What it is |
|---|---|
| (d) and the identifiers | (b), and somebody hands detector 2 the exact identifiers of the confirmed attacks outside Meko. They never go to Meko, so the difference between (b) and (d) is what that costs. |
| (e) a plain list | (b), with a list that both detectors can read in place of Meko. It has no search and returns everything. The difference between (b) and (e) is what Meko's search adds or loses against any other shared store. |

**What is counted.**

- **Caught:** a wave-2 campaign of which an event before its completion event scores at least 72. There are 6 per
  world, 120 per kind.
- **False alarms:** genuine customers (never a victim in waves 1 to 3) with at least one event after the handover
  that scores at least 72. They stand beside every number of catches.
- For each catch the evidence from memory in force at its first flag, in the classes of the stress study: an exact
  identifier of a confirmed attack, a confirmed pattern, another customer's case, or none.
- The catches by playbook, and in how many worlds (b) catches more, as many and fewer than (c).

**What would count against the idea**, and is then said at the top of this page:

1. (b) catches no more than (c) in one of the two kinds of world. Then the rebuild is not worth having there.
2. (b) gets less than half of what separates (c) from the one detector. Then most of what was learned is lost in the
   handover.
3. (b) flags more genuine customers than (c). Their number goes beside the catches, wherever the catches stand.
4. More than three quarters of the catches that (b) has and (c) has not are one playbook.
5. (e) catches as many as (b). Then the gain is that of *a* shared store, and Meko's search adds nothing to it.

**What was known before.** This rule is not blind. In the no-reuse worlds one detector is known to catch 58 of 120 with
memory and 2 without, 49 of them by a confirmed pattern, almost all one playbook ([counted
here](no-reuse.md#the-offline-result)). The tests of the rebuild run it on one of these worlds (seed 100, no
reuse) and check that it flags more events than without. Three patterns are confirmed per world and a search returns
three, so the search for patterns never has to choose, and (5) is likely. For this rule only the times of the
worlds were read: in all 40 the first campaign of wave 2 begins after the handover, so none is split between the
detectors.

**All of it is reported, whatever it shows.** The counts of every world go into a file beside this page.
