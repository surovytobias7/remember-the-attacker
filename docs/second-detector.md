# A second detector that learns only through Meko

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it. Every count here is from FakeMeko, the project's stand-in for Meko, with rules agents. One
world of it also [ran on live Meko](live-second-detector.md#the-live-result): 3 of 6 caught, as on FakeMeko.
The [same count with the study's Claude agents](second-detector-model.md) has a page of its own: 67 of 120 with the
signed patterns, 34 without them and 36 without Meko in the normal worlds, and 50, 1 and 7 without reuse.
The Claude counts are at the study's cutoffs, 89 with Meko and 88 without. There the second detector flags 43, 38 and 47
of 2,680 genuine customers in the normal worlds, and 43, 37 and 45 without reuse.

One detector keeps in its own process what analysts confirmed, so it could do without a shared memory
([we counted that](no-reuse.md#is-it-really-the-search)). A second detector cannot: it was not there. This page
asks what it gets when Meko is the only thing the two share.

> **The question.** A detector starts empty after the last confirmed attack. How many returning attackers does
> it catch before the harm without Meko, with Meko as the detector works today, and with Meko when it takes the
> signed patterns from the memory itself ([how](shared-memory.md))? And how close does it come to a detector that
> ran all the time?

## In short

Returning attackers caught before the harm, of 120, and genuine customers flagged, of 2,680. All counted after the
handover:

| | Normal worlds: caught | Genuine flagged | No reuse: caught | Genuine flagged |
|---|---|---|---|---|
| one detector that ran all the time | 110 | 58 | 58 | 58 |
| (a) second detector, without Meko | 41 | 38 | 0 | 38 |
| (c) with Meko, as the detector works in the study | 49 | 40 | 27 | 40 |
| **(b) with Meko and the signed patterns** | **71** | **42** | **57** | **42** |

The second detector never saw the confirmed attacks. With the signed patterns (b) it catches 22 more returning attackers
in the normal worlds and 30 more in the others than on the same Meko without them (c), and flags 2 more genuine
customers in each. Against no Meko at all (a) it is 30 and 57 more, and 4 more genuine customers.

**What counts against the idea**, by the [rule](#the-rule) written before the count:

- **In the normal worlds most of what was learned is lost.** (b) gets 22 of the 61 catches that separate (c) from the
  one detector. 34 of the other 39 need exact identifiers, which never go to Meko
  ([what that costs](#what-the-second-detector-lacks)).
- **It is nearly all one attack.** 19 of the 22 and 28 of the 30 are the help-desk reset (playbook A5).
- **It need not be Meko.** With a plain list that both detectors can read, the second one catches 72 and 58. What
  helps is *a* shared store. Here Meko is that store.
- **It flags more genuine customers**, 42 against 40.

The other point of the rule does not hold against it: (b) catches more than (c) in both kinds of world.

To count it again, offline, in under a minute on four processor cores (a minute and a half on one):

```sh
uv run rta second
```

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

## The result

Counted on 23 December 2026, after the rule's commit. The counts of every world are in
[`docs/results/second-detector.json`](results/second-detector.json).

### All rows

Caught, of 120, with the evidence from memory in force at the first flag:

| Normal worlds | Caught | Identifier | Confirmed pattern | Another customer's case | None | Genuine flagged, of 2,680 |
|---|---|---|---|---|---|---|
| one detector | 110 | 95 | 7 | 1 | 7 | 58 |
| (a) without Meko | 41 | 0 | 0 | 0 | 41 | 38 |
| (c) Meko, no rebuild | 49 | 0 | 0 | 8 | 41 | 40 |
| (b) Meko and rebuild | 71 | 0 | 27 | 3 | 41 | 42 |
| (d) and the identifiers | 105 | 95 | 7 | 1 | 2 | 42 |
| (e) a plain list | 72 | 0 | 27 | 4 | 41 | 43 |

| No reuse | Caught | Identifier | Confirmed pattern | Another customer's case | None | Genuine flagged, of 2,680 |
|---|---|---|---|---|---|---|
| one detector | 58 | 0 | 49 | 7 | 2 | 58 |
| (a) without Meko | 0 | 0 | 0 | 0 | 0 | 38 |
| (c) Meko, no rebuild | 27 | 0 | 0 | 27 | 0 | 40 |
| (b) Meko and rebuild | 57 | 0 | 49 | 8 | 0 | 42 |
| (d) and the identifiers | 57 | 0 | 49 | 8 | 0 | 42 |
| (e) a plain list | 58 | 0 | 49 | 9 | 0 | 42 |

- **The rebuild loses nothing that (c) has.** Every campaign that (c) catches, (b) catches too. In the normal worlds
  it catches more in 15 of 20 worlds and as many in 5; without reuse more in 16 and as many in 4.
- **What (c) adds to (a) does not come from detector 1.** It is the second detector's own memory: a returning attack
  that follows the steps of another customer's case that this detector saw itself, in the week before. Detector 1's
  signals come back from Meko too, but none can count: code looks for their events in its own cases and does not find
  them. (Both detectors number their cases from 1, so a few are left out earlier, as if they were the case's own.)
- **The evidence is the strongest one at the first flag.** So the 27 catches with a pattern (49 without reuse) are
  not all catches that need one. The 22 and 30 above are the ones that (c) does not have.

### By playbook

Caught by (c) and by (b):

| | Campaigns | Normal: (c) | Normal: (b) | No reuse: (c) | No reuse: (b) |
|---|---|---|---|---|---|
| A5, help-desk reset | 60 | 38 | 57 | 27 | 55 |
| A2, phishing proxy | 20 | 0 | 3 | 0 | 2 |
| A1, credential stuffing | 20 | 3 | 3 | 0 | 0 |
| A4, SIM swap | 20 | 8 | 8 | 0 | 0 |

### What the second detector lacks

Two things of the first detector do not reach it.

- **The exact identifiers of confirmed attacks.** They never go to Meko, by design: finding an exact value is a
  database's job, and Meko ranks queries by identifier badly ([tested](meko-features.md#who-does-what-sql-and-meko)).
  In the normal worlds, where attackers come back with old devices, payees and numbers, this is the larger part.
  Handed over outside Meko (d), they raise 71 to 105, with the same 42 genuine customers flagged. Where nothing is
  reused they add nothing.
- **What detector 1 saw besides.** Row (d) has everything that analysts confirmed. The one detector still catches 5
  more in the normal worlds and 1 more in the others, and flags 58 genuine customers instead of 42. It knows the
  first 6 to 12 days of events, which the second one does not: devices, payees and numbers seen before, and older
  cases.

So a second detector needs both things shared: the behaviour, here through Meko, and the exact identifiers. The
project's [event store](event-store.md) can hand over the identifiers, signed and hashed, in a PostgreSQL table.
With that table and the patterns from FakeMeko a second detector catches the same 105, counted on a local PostgreSQL
([here](shared-identifiers.md)); with the table alone 97.

### One of the catches

World 100, no reuse, campaign W2-03, a help-desk reset. It is the first campaign of the first world that (b) catches
and (c) does not, so it is an example and not a typical case. At event `ev-01545` the second detector searches Meko
and gets back two patterns whose steps the case follows. The trace names them:

| Pattern | Confirmation | Signed by |
|---|---|---|
| `detector-1/pattern-1` | `confirmed-1` | `detector-1` |
| `detector-1/pattern-3` | `confirmed-3` | `detector-1` |

The event adds a new payee. Its score is 79, so it is blocked, 8 minutes before the first transfer to that payee.
The same event scores 68 without the rebuild and 68 without Meko, below the 72 that flag.

## What it does not show

- **Not that Meko is the only way.** A table in any shared database would carry the patterns as well, and in (e) a
  plain list does. The search for patterns never has to choose here: three are confirmed per world, and a search
  returns three. How it does when it must choose is [another question](pattern-library.md).
- **Not that sharing the signals helps.** The search for other customers' cases does choose, among all signals of
  both detectors, and returns at most ten. Detector 1's take some of these places and cannot count. The plain list
  returns everything: it brings one more catch in each kind of world, by another customer's case, and flags one more
  genuine customer in the normal worlds.
- **Nothing about live Meko.** FakeMeko finds a memory the moment it is written, and never fails.
- **Nothing about attacks in general, or a real bank.** The simulator's attackers repeat their playbooks, and the
  memory recognises mainly one of four.
- **No result of the study.** These are development worlds with rules agents, not Claude.
