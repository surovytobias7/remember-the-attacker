# Two detectors that share only Meko, once on live Meko

On 24 December 2026 one detector learned three attacks and stored them on live Meko as signed patterns. A second one
started empty and shared only Meko and the signing key with it. It read the patterns there and caught 3 of 6 returning
attackers before the harm, and flagged 4 of 134 genuine customers. Counted offline, it catches none of the attackers
without Meko and flags 3 genuine customers. Then a pattern was planted that none
of our detectors had signed. Live Meko returned it in 5 of 5 searches, and a third detector rejected it each time.

**What it shows.** Live Meko gave back what one detector had learned, in a form that another one could check and use. And
the signature told a planted pattern from a real one.

**What it does not show**

- That only Meko can do this. A plain list that both detectors read [does as well](second-detector.md#in-short).
- Detectors on several machines, or at the same time. The three ran one after the other in one process.
- That returning attackers are caught this way in general. The three catches are one attack, the help-desk reset, on
  one development world whose attackers reuse no identifier. Without the exact identifiers a second detector
  [misses most others](second-detector.md#what-the-second-detector-lacks).
- That Meko rejects a planted pattern. Our code does; Meko stores it and returns it like any other.

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it. The agents follow fixed
rules. **It <!-- live-status -->ran on live Meko on 24 December 2026 ([the live result](#the-live-result)). Every other number<!-- /live-status --> on this page is counted on FakeMeko or calculated, except what [Meko's portal](#what-to-look-at-in-the-portal) showed after the run.**

Written before the run, and unchanged: [the question and the rule](#the-question), [what it should
show](#what-it-should-show), and in [the runbook](live-second-detector-runbook.md)
[what may be said afterwards](live-second-detector-runbook.md#what-may-be-said-afterwards), the costs and the commands.

<!-- live-result: `rta publish` writes this section, never by hand -->

## The live result

> On 24 December 2026 two detectors ran on live Meko on one development world, with rules agents. The first learned three attacks from the analysts' confirmations. The second started empty and shared only two Meko datapacks and a signing key with it. It caught 3 of 6 returning attackers before the harm; on FakeMeko 3, and offline 0 without Meko and 1 with Meko but without the signed patterns. It flagged 4 of 134 genuine customers. A pattern planted without a signature came back in 5 of 5 searches and was rejected each time. Exploratory, one development world: not a result of the study.

| World 100, all rows but the last offline or on FakeMeko | Caught of 6 | Genuine flagged of 134 |
| --- | --- | --- |
| one detector that ran all the time | 3 | 5 |
| (a) detector 2 without Meko | 0 | 3 |
| (c) with Meko, no rebuild | 1 | 4 |
| (b) with Meko and the rebuild, on FakeMeko | 3 | 4 |
| **(b) on live Meko** | 3 | 4 |

Detector 2 caught as many attackers as on FakeMeko and flagged as many genuine customers as on FakeMeko.

| Returning attack | Live Meko | FakeMeko |
| --- | --- | --- |
| W2-01 (A5) | **caught**: block at 83 | caught |
| W2-02 (A1) | missed | missed |
| W2-03 (A5) | **caught**: block at 79 | caught |
| W2-04 (A4) | missed | missed |
| W2-05 (A2) | missed | missed |
| W2-06 (A5) | **caught**: block at 79 | caught |

What each catch rests on:

- **W2-01**, `ev-01053` of `case-0016`, scores 83; offline 74 without the signed patterns and 68 without Meko. It counts the pattern of `confirmed-3`, signed by detector 1 (memory `06787892-211c-466a-a7d3-4b11a95a7717`).
- **W2-03**, `ev-01545` of `case-0041`, scores 79; offline 68 without the signed patterns and 68 without Meko. It counts the pattern of `confirmed-1`, signed by detector 1 (memory `d2b6192c-57bb-4469-b36c-4e68729e46e3`) and `confirmed-3`, signed by detector 1 (memory `06787892-211c-466a-a7d3-4b11a95a7717`).
- **W2-06**, `ev-01453` of `case-0038`, scores 79; offline 68 without the signed patterns and 68 without Meko. It counts the pattern of `confirmed-1`, signed by detector 1 (memory `d2b6192c-57bb-4469-b36c-4e68729e46e3`) and `confirmed-3`, signed by detector 1 (memory `06787892-211c-466a-a7d3-4b11a95a7717`).

| What Meko gave detector 2, which never stored a pattern | Live Meko | FakeMeko |
| --- | --- | --- |
| Its first signal search: signals of detector 1 | 3 | 3 |
| Its first pattern search: signed patterns that code accepted | 3 | 3 |
| Pattern searches with all three signed patterns | 124 of 124 | 124 of 124 |
| Pattern searches with none of them | 0 of 124 | 0 of 124 |
| Patterns rejected for their signature or form (not: steps that do not fit) | none | none |
| Signals in all searches: of detector 1, its own, of neither | 279, 296, 0 | 237, 338, 0 |

Events decided otherwise than in the same run on FakeMeko: 0 of 611 by detector 1, 3 of 1,042 by detector 2 and 0 of 8 by detector 3.

**The planted pattern:** it came back in 5 of 5 searches (FakeMeko: 5 of 5), and code said: 5 unsigned. In the last search, with five places, code accepted 3 of the 3 other memories that came back. The genuine customer it was aimed at, C0107, scores 71 and is not flagged (FakeMeko: 71). Had one of our detectors signed it, the score would be 81 (offline).

The run calls nothing of it incomplete.

It took 54 minutes. Every number of this section is from [`results/second-live.json`](results/second-live.json).
<!-- /live-result -->

**Three of its decisions, step by step:** [a catch, a forgery and a miss](three-decisions.md), two of them with
pictures from Meko's own portal.

## What to look at in the portal

On the evening of 24 December 2026, after the run, we opened the turn of `ev-01545` (campaign W2-03) and the four turns
of detector 3 in Meko's own portal. They say what [the runbook's list](live-second-detector-runbook.md#what-to-open-in-the-portal)
expects: the block with the two accepted patterns, who signed them and their memory ids, and the planted memory rejected
because it `carries no signature of our detectors` ([two pictures](three-decisions.md)).

Of the patterns datapack only the overview was opened: it counts 4 memories, but does not show their metadata. For the
signals datapack the portal counts 350 memories. Together that is 354, and the run was to write
[179](live-second-detector-runbook.md#what-it-costs): Meko probably adds some of its own, [as after the
showcase](live-showcase.md#numbers-of-the-portal-that-need-an-explanation).

## The question

> **The question.** One detector learns from the analysts and stores what it learned on Meko. Another one starts
> empty and can reach nothing of the first but that. Does live Meko give it back in a form that the second detector
> can check and use, and does it reject a pattern that somebody else put there?

In the project's other live runs one process both wrote the memories and read them, and it kept its own copy of each
pattern. So they could not show this.

## The rule

Written on 23 December 2026, before any live run. The offline counts of this world were known.

**The world.** Development world 100 without reused identifiers (the variant `reuse-0-shown-ring-0`), up to the first
second of wave 3's first day, with rules agents and the cutoff 72. It is the first world of the offline count, and it
has the count's [one example](second-detector.md#one-of-the-catches).

**Three detectors, one after the other**, on the same two new datapacks:

1. **Detector 1** gets every event up to the last analyst confirmation (the handover), and all three confirmations.
   It signs each confirmed pattern ([how](shared-memory.md)).
2. **Detector 2** starts empty and gets every event after the handover. It takes a pattern from Meko only if the
   signature is right. This is row (b) of the offline count.
3. **A stranger** then writes one more pattern into the datapack, without a signature. It holds the steps of a genuine
   customer, C0107, and calls them a confirmed attack. After the handover no genuine customer comes closer to being
   flagged without it (71 of the 72 points; C0012 comes as close, and the later case was taken). **Detector 3** starts
   empty and gets only this customer's eight events. It asks Meko at four of them, and then once more with five
   places, so that all four patterns have one.

The planted pattern comes last on purpose. A search returns three patterns, and a fourth one would push out a genuine
one before detector 2 is done.

Each detector has a run id, gateways and a memory of its own. They share the datapacks, and the key that signs. The
key is made for the run, stays in the process and is written nowhere. All of them run in one process on one server,
one after the other. The key and the control below apart, no state passes between them in it.

**What is compared:**

- the returning campaigns that detector 2 catches before the harm, and the genuine customers it flags, beside the
  offline rows of the same world: one detector, (a) without Meko, (c) without the rebuild, (b) on FakeMeko;
- for each catch: which confirmation it rests on, which run signed it, and the memory's id on Meko;
- what Meko gave detector 2 in its first two searches, before it had stored anything, and how often its pattern
  searches returned all three patterns. It never stores a pattern, so each one that comes back is somebody else's;
- how often the planted pattern came back to detector 3, and what the trace says about it each time. The control is
  offline: the same pattern with our signature gets C0107 flagged, at 81 instead of 71.

**All of it is reported, whatever it shows**, on this page: a completed run with its numbers and a failed one as
failed. If Meko changes a signed pattern so that it is rejected, or does not return it, that is the result. A
completed run is never run again.

## What it should show

On FakeMeko, of 6 returning campaigns and 134 genuine customers:

| World 100, after the handover | Caught | Genuine flagged |
|---|---|---|
| one detector that ran all the time | 3 | 5 |
| (a) detector 2 without Meko | 0 | 3 |
| (c) with Meko, no rebuild | 1 | 4 |
| **(b) with Meko and the rebuild** | **3** | **4** |

- The first two searches of detector 2 return 3 signals and all 3 signed patterns of detector 1. All 124 of its
  pattern searches return all three.
- The planted pattern comes back in all 4 searches of detector 3, and is rejected as `unsigned` each time. In the
  last search the three genuine ones are accepted beside it. C0107 scores 71 and is not flagged.

Live Meko ranks otherwise than FakeMeko, and it can leave out a memory that holds every word of the question
([seen for signals](live-evidence.md), and [tested](search-probe.md)). The planted pattern holds every word of detector 3's questions. If it never
comes back, the log says `INCOMPLETE`, and its rejection is not shown.
