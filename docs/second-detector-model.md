# A second detector that learns only through Meko, with the study's model agents

**Exploratory.** Not part of the frozen study, no result of an arm, and nothing in an arm changes for it.

> **The question.** A detector starts empty after the last confirmed attack and shares only Meko's datapacks with
> the one that was there. With signed patterns, does it still catch more returning attackers when its agents are
> Claude, as in the study?

This was first [counted with rules agents](second-detector.md). Of 120 returning campaigns the second detector caught
71 before the harm with the signed patterns, 49 on the same Meko without them and 41 without Meko. Where the
attackers reuse no identifier it caught 57, 27 and 0. All of this, here and there, is on FakeMeko, not on live Meko.

<!-- result: written by `rta secondmodel score` -->
Development worlds, FakeMeko, events after the handover only. The rules agents' numbers are
those of the [first count](second-detector.md), at cutoff 72.

### Normal worlds

- **The signed patterns help.** With them (b) the second detector caught 67 of 120 returning campaigns before the harm, on the same Meko without them (c) 34, without Meko (a) 36. The one detector caught 110.
- (b) minus (c) is +33 (95% interval 24 to 42), (b) minus (a) is +31 (20 to 42).
- Genuine customers flagged, of 2,680: 43 by (b), 38 by (c), 47 by (a) and 61 by the one detector.
- Against the idea: (b) gets 33 of the 76 catches that separate (c) from the one detector, less than half.
- Against the idea: (b) flags more genuine customers than (c).
- Against the idea: 30 of the 33 campaigns that (b) catches and (c) does not are one attack, A5, help-desk reset.
- Against the idea: a plain list in place of Meko (e) catches 68, with 43 genuine customers flagged. What helps is a shared store, and it need not be Meko.
- Against the idea: (b) misses 1 campaign that (a) catches.

Caught, with the evidence from memory in force at the first flag:

|  | Cutoff | Caught, of 120 | Identifier | Confirmed pattern | Another customer's case | None | Genuine flagged, of 2,680 | Rules agents: caught | Rules agents: genuine flagged |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| one detector | 89 | 110 | 95 | 8 | 0 | 7 | 61 | 110 | 58 |
| (a) without Meko | 88 | 36 | 0 | 0 | 0 | 36 | 47 | 41 | 38 |
| (c) Meko, no rebuild | 89 | 34 | 0 | 0 | 6 | 28 | 38 | 49 | 40 |
| (b) Meko and rebuild | 89 | 67 | 0 | 42 | 3 | 22 | 43 | 71 | 42 |
| (d) and the identifiers | 89 | 103 | 92 | 9 | 0 | 2 | 43 | 105 | 42 |
| (e) a plain list | 89 | 68 | 0 | 42 | 5 | 21 | 43 | 72 | 43 |

|  | Caught (95%) | Only (b) | Only the other | Genuine flagged (95%) | Rules agents: caught | Rules agents: genuine flagged |
| --- | --- | --- | --- | --- | --- | --- |
| (b) minus (c) | +33 (24 to 42) | 33 | 0 | +5 (1 to 10) | +22 | +2 |
| (b) minus (a) | +31 (20 to 42) | 32 | 1 | -4 (-11 to 4) | +30 | +4 |

| Caught, by playbook | Campaigns | one detector | (a) without Meko | (c) Meko, no rebuild | (b) Meko and rebuild | (d) and the identifiers | (e) a plain list |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A1, credential stuffing | 20 | 17 | 0 | 0 | 0 | 14 | 0 |
| A2, phishing proxy | 20 | 17 | 0 | 0 | 3 | 13 | 3 |
| A4, SIM swap | 20 | 18 | 11 | 10 | 10 | 18 | 10 |
| A5, help-desk reset | 60 | 58 | 25 | 24 | 54 | 58 | 55 |
| Genuine flagged, of 2,680 |  | 61 | 47 | 38 | 43 | 43 | 43 |

Every row at the same cutoff, from the same runs, as caught of 120 / genuine customers flagged of 2,680:

| Cutoff | one detector | (a) without Meko | (c) Meko, no rebuild | (b) Meko and rebuild | (d) and the identifiers | (e) a plain list |
| --- | --- | --- | --- | --- | --- | --- |
| 72 | 119 / 264 | 114 / 230 | 114 / 230 | 114 / 230 | 118 / 230 | 114 / 230 |
| 80 | 117 / 176 | 96 / 162 | 96 / 162 | 97 / 162 | 114 / 162 | 97 / 162 |
| 85 | 114 / 105 | 61 / 91 | 65 / 92 | 81 / 95 | 107 / 95 | 81 / 95 |
| 88 | 110 / 71 | 36 / 47 | 41 / 47 | 69 / 51 | 104 / 51 | 70 / 52 |
| 89 | 110 / 61 | 30 / 36 | 34 / 38 | 67 / 43 | 103 / 43 | 68 / 43 |
| 90 | 109 / 52 | 28 / 30 | 31 / 32 | 65 / 38 | 103 / 38 | 65 / 38 |
| 95 | 104 / 13 | 1 / 3 | 2 / 4 | 50 / 13 | 96 / 13 | 52 / 13 |

World by world at the rule's cutoffs, as caught of 6 / genuine customers flagged of 134:

| World | one detector | (a) without Meko | (c) Meko, no rebuild | (b) Meko and rebuild | (d) and the identifiers | (e) a plain list |
| --- | --- | --- | --- | --- | --- | --- |
| 100 | 5 / 5 | 2 / 4 | 2 / 4 | 4 / 4 | 5 / 4 | 4 / 4 |
| 101 | 5 / 1 | 1 / 2 | 1 / 1 | 3 / 1 | 5 / 1 | 3 / 1 |
| 102 | 5 / 3 | 1 / 4 | 2 / 3 | 5 / 3 | 5 / 3 | 5 / 3 |
| 103 | 6 / 1 | 1 / 1 | 1 / 1 | 4 / 1 | 6 / 1 | 4 / 1 |
| 104 | 6 / 3 | 3 / 1 | 2 / 1 | 3 / 1 | 5 / 1 | 3 / 1 |
| 105 | 6 / 2 | 1 / 2 | 1 / 2 | 4 / 2 | 5 / 2 | 4 / 2 |
| 106 | 6 / 4 | 2 / 3 | 2 / 3 | 5 / 5 | 6 / 5 | 5 / 5 |
| 107 | 5 / 1 | 1 / 2 | 1 / 1 | 3 / 1 | 4 / 1 | 3 / 1 |
| 108 | 5 / 3 | 2 / 2 | 2 / 2 | 3 / 2 | 5 / 2 | 4 / 2 |
| 109 | 5 / 4 | 2 / 5 | 2 / 5 | 2 / 5 | 4 / 5 | 2 / 5 |
| 110 | 6 / 7 | 2 / 5 | 2 / 4 | 4 / 5 | 6 / 5 | 4 / 5 |
| 111 | 6 / 3 | 2 / 2 | 2 / 0 | 3 / 0 | 5 / 0 | 3 / 0 |
| 112 | 5 / 4 | 1 / 3 | 1 / 2 | 4 / 2 | 6 / 2 | 4 / 2 |
| 113 | 5 / 1 | 3 / 1 | 2 / 0 | 3 / 0 | 5 / 0 | 3 / 0 |
| 114 | 5 / 4 | 2 / 4 | 2 / 4 | 4 / 4 | 4 / 4 | 4 / 4 |
| 115 | 6 / 4 | 1 / 2 | 1 / 2 | 3 / 2 | 5 / 2 | 3 / 2 |
| 116 | 6 / 5 | 2 / 2 | 1 / 1 | 2 / 1 | 5 / 1 | 2 / 1 |
| 117 | 6 / 2 | 3 / 0 | 3 / 0 | 3 / 1 | 6 / 1 | 3 / 1 |
| 118 | 6 / 2 | 2 / 1 | 2 / 1 | 3 / 2 | 6 / 2 | 3 / 2 |
| 119 | 5 / 2 | 2 / 1 | 2 / 1 | 2 / 1 | 5 / 1 | 2 / 1 |

### No reuse

- **The signed patterns help.** With them (b) the second detector caught 50 of 120 returning campaigns before the harm, on the same Meko without them (c) 1, without Meko (a) 7. The one detector caught 50.
- (b) minus (c) is +49 (95% interval 38 to 58), (b) minus (a) is +43 (30 to 54).
- Genuine customers flagged, of 2,680: 43 by (b), 37 by (c), 45 by (a) and 62 by the one detector.
- Against the idea: (b) flags more genuine customers than (c).
- Against the idea: 47 of the 49 campaigns that (b) catches and (c) does not are one attack, A5, help-desk reset.
- Against the idea: a plain list in place of Meko (e) catches 50, with 44 genuine customers flagged. What helps is a shared store, and it need not be Meko.
- Against the idea: (b) misses 6 campaigns that (a) catches.

Caught, with the evidence from memory in force at the first flag:

|  | Cutoff | Caught, of 120 | Identifier | Confirmed pattern | Another customer's case | None | Genuine flagged, of 2,680 | Rules agents: caught | Rules agents: genuine flagged |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| one detector | 89 | 50 | 0 | 49 | 1 | 0 | 62 | 58 | 58 |
| (a) without Meko | 88 | 7 | 0 | 0 | 0 | 7 | 45 | 0 | 38 |
| (c) Meko, no rebuild | 89 | 1 | 0 | 0 | 0 | 1 | 37 | 27 | 40 |
| (b) Meko and rebuild | 89 | 50 | 0 | 49 | 0 | 1 | 43 | 57 | 42 |
| (d) and the identifiers | 89 | 50 | 0 | 49 | 0 | 1 | 43 | 57 | 42 |
| (e) a plain list | 89 | 50 | 0 | 49 | 0 | 1 | 44 | 58 | 42 |

|  | Caught (95%) | Only (b) | Only the other | Genuine flagged (95%) | Rules agents: caught | Rules agents: genuine flagged |
| --- | --- | --- | --- | --- | --- | --- |
| (b) minus (c) | +49 (38 to 58) | 49 | 0 | +6 (1 to 12) | +30 | +2 |
| (b) minus (a) | +43 (30 to 54) | 49 | 6 | -2 (-8 to 5) | +57 | +4 |

| Caught, by playbook | Campaigns | one detector | (a) without Meko | (c) Meko, no rebuild | (b) Meko and rebuild | (d) and the identifiers | (e) a plain list |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A1, credential stuffing | 20 | 0 | 0 | 0 | 0 | 0 | 0 |
| A2, phishing proxy | 20 | 2 | 0 | 0 | 2 | 2 | 2 |
| A4, SIM swap | 20 | 0 | 7 | 1 | 1 | 1 | 1 |
| A5, help-desk reset | 60 | 48 | 0 | 0 | 47 | 47 | 47 |
| Genuine flagged, of 2,680 |  | 62 | 45 | 37 | 43 | 43 | 44 |

Every row at the same cutoff, from the same runs, as caught of 120 / genuine customers flagged of 2,680:

| Cutoff | one detector | (a) without Meko | (c) Meko, no rebuild | (b) Meko and rebuild | (d) and the identifiers | (e) a plain list |
| --- | --- | --- | --- | --- | --- | --- |
| 72 | 96 / 263 | 95 / 231 | 95 / 231 | 95 / 231 | 95 / 231 | 95 / 231 |
| 80 | 87 / 178 | 89 / 162 | 89 / 162 | 89 / 162 | 89 / 162 | 89 / 162 |
| 85 | 79 / 102 | 28 / 87 | 50 / 88 | 76 / 91 | 76 / 91 | 77 / 91 |
| 88 | 56 / 69 | 7 / 45 | 11 / 45 | 57 / 50 | 57 / 50 | 57 / 50 |
| 89 | 50 / 62 | 1 / 35 | 1 / 37 | 50 / 43 | 50 / 43 | 50 / 44 |
| 90 | 49 / 52 | 1 / 28 | 1 / 30 | 50 / 36 | 50 / 36 | 50 / 37 |
| 95 | 49 / 13 | 0 / 3 | 0 / 3 | 49 / 13 | 49 / 13 | 49 / 13 |

World by world at the rule's cutoffs, as caught of 6 / genuine customers flagged of 134:

| World | one detector | (a) without Meko | (c) Meko, no rebuild | (b) Meko and rebuild | (d) and the identifiers | (e) a plain list |
| --- | --- | --- | --- | --- | --- | --- |
| 100 | 3 / 5 | 0 / 5 | 0 / 4 | 3 / 4 | 3 / 4 | 3 / 4 |
| 101 | 3 / 1 | 0 / 2 | 0 / 1 | 3 / 1 | 3 / 1 | 3 / 1 |
| 102 | 3 / 3 | 1 / 5 | 0 / 4 | 3 / 4 | 3 / 4 | 3 / 4 |
| 103 | 3 / 1 | 1 / 1 | 0 / 1 | 3 / 1 | 3 / 1 | 3 / 1 |
| 104 | 3 / 3 | 0 / 1 | 0 / 1 | 3 / 1 | 3 / 1 | 3 / 1 |
| 105 | 4 / 2 | 0 / 2 | 0 / 2 | 4 / 2 | 4 / 2 | 4 / 2 |
| 106 | 4 / 4 | 0 / 3 | 0 / 3 | 4 / 5 | 4 / 5 | 4 / 5 |
| 107 | 3 / 2 | 1 / 2 | 0 / 2 | 3 / 2 | 3 / 2 | 3 / 2 |
| 108 | 2 / 3 | 0 / 2 | 0 / 2 | 2 / 2 | 2 / 2 | 2 / 2 |
| 109 | 1 / 4 | 0 / 3 | 0 / 3 | 0 / 3 | 0 / 3 | 0 / 3 |
| 110 | 3 / 7 | 0 / 4 | 0 / 2 | 3 / 4 | 3 / 4 | 3 / 5 |
| 111 | 3 / 3 | 0 / 2 | 0 / 1 | 3 / 1 | 3 / 1 | 3 / 1 |
| 112 | 3 / 4 | 0 / 3 | 0 / 2 | 3 / 2 | 3 / 2 | 3 / 2 |
| 113 | 1 / 1 | 1 / 1 | 0 / 0 | 1 / 0 | 1 / 0 | 1 / 0 |
| 114 | 3 / 4 | 1 / 4 | 1 / 4 | 4 / 4 | 4 / 4 | 4 / 4 |
| 115 | 1 / 4 | 1 / 1 | 0 / 1 | 1 / 1 | 1 / 1 | 1 / 1 |
| 116 | 3 / 5 | 0 / 2 | 0 / 2 | 3 / 2 | 3 / 2 | 3 / 2 |
| 117 | 1 / 2 | 0 / 0 | 0 / 0 | 1 / 1 | 1 / 1 | 1 / 1 |
| 118 | 3 / 2 | 0 / 1 | 0 / 1 | 3 / 2 | 3 / 2 | 3 / 2 |
| 119 | 0 / 2 | 1 / 1 | 0 / 1 | 0 / 1 | 0 / 1 | 0 / 1 |

### How the 20 runs went

2026-12-24T01:15:50Z to 2026-12-24T05:48:50Z:

- 6,754 calls of claude-opus-5-5 (Claude Code 2.1.346)
- questions answered in the finished runs of the one detector (2026-12-23T17:01:11Z to 2026-12-23T23:45:44Z): 4,493
- calls without a valid answer: 4; cut off when a process ended: 0
- pauses at a limit: 1; runs started more than once: 0
- inputs answered more than once: 0
- code: 75161847988d1d5d359e512c3717d9ce8717f29b

Every campaign is in [`docs/results/second-detector-model.json`](results/second-detector-model.json).
<!-- end of the result -->

## The rule

Written and committed on 24 December 2026, before the code of the count existed and before any model call for this
page. Until then only the number of calls had been counted.

**The worlds.** The 20 development worlds, seeds 100 to 119, in the two kinds of the
[first count](second-detector.md#the-rule), read by the same code: **normal**, where returning attackers reuse a part
of their devices, payees, numbers and servers, and **no reuse**, where they reuse none. A replay stops at the first
second of wave 3's first day. That wave is held out on development worlds: it reaches no replay and is not counted.

**The handover** is the one of the first count. Detector 1 gets every event up to a world's last analyst
confirmation. Detector 2 is a new process state and gets every event after it. They share the two datapacks of a new
FakeMeko and nothing else.

**The rows.** The same six, with the study's frozen prompts, rules and [pinned model](model-mode.md):

| Row | Detector 2 has | Cutoff |
|---|---|---|
| one detector | It ran all the time, with the memory of arm C. | 89 |
| (a) without Meko | no memory | 88 |
| (c) Meko, no rebuild | detector 1's datapacks, as the detector works in the study | 89 |
| (b) Meko and rebuild | the same, but patterns are signed, and taken from the recalled memory | 89 |
| (d) and the identifiers | (b), and the exact identifiers of the confirmed attacks, handed over outside Meko | 89 |
| (e) a plain list | (b), with a list that both detectors read in place of Meko | 89 |

**The cutoffs** are the frozen ones of [`rta/tuning-freeze.json`](../rta/tuning-freeze.json): **88** for a detector
without memory (arm A) and **89** for one with it (arm C). A second detector is the study's detector started later,
so it takes the cutoff of the arm it is built like. (b), (d) and (e) have no cutoff of their own. Theirs is arm C's,
because for a detector on its own the signed patterns [change nothing](shared-memory.md), so a fit on single
detectors would be arm C's fit. Nothing is fitted here. The page also shows every row at each of the cutoffs 72, 80,
85, 88, 89, 90 and 95, from the same runs. This table decides nothing.

**One answer per question.** What an agent is asked is the case as its channel sees it, and the confirmed patterns
that code has verified. In one world the rows ask many questions that are the same to the letter. Each is asked once,
and every row of that world, in both kinds, uses that answer. A question that differs in anything, also only in a
case number, is asked anew. So:

- **(a) and (c) ask exactly the same questions.** They differ in the cutoff, and in the points that code adds for
  another customer's case.
- **(b) differs from (c) only where a pattern was verified.** So a campaign that only one of them
  catches is never due to two different answers to one question.
- **The one detector without reuse, and detector 1, need no call.** The
  [finished runs of the one detector](no-reuse-model.md) asked all their questions on these worlds, with the same
  pinned model. Up to the handover detector 1 *is* that detector, and the two kinds of world are the same. Their
  saved answers are used. The one detector in the normal worlds takes them where its question is the same. The runs
  without memory are not used.
- **Detector 2 gets no answer from those runs.** It counts its cases from 1 and does not know what came before, so
  none of its questions is one of theirs.

Before the first call the command replays the 20 finished runs with memory from their saved answers and refuses to
start unless every decision comes out as it was saved.

**The runs.** One run per world, 20 in all, in the order of the seeds, each with both kinds and all six rows. The
command takes no seed, row or kind, so none can be chosen, repeated or left out. A model call never falls back to
the rules.

**A failed run.** At a usage limit a run waits. A run that fails or is killed is started again and keeps the answers
it has. Only the open questions are asked again, also those that the model refused or answered in a wrong form. A
complete run is never run again. The page says how many runs were started more than once and how many calls
failed. **Nothing is counted before all 20 runs are complete**, and until then the command shows no outcome. If a
run cannot be completed, this page names it and says why, and it reports no numbers from the others.

**What is counted**, on the events after the handover only, for each kind of world on its own:

- the returning campaigns (wave 2) caught before the harm: one of the campaign's events before its completion
  scores at least the row's cutoff. There are 6 per world, 120 per kind;
- the genuine customers (never a victim in waves 1 to 3) flagged at least once, beside every such number;
- for each catch the strongest memory evidence in force at the first flag: an exact identifier of a confirmed
  attack, a confirmed pattern, another customer's case, or none;
- the campaigns that only (b) catches and those that only (c) or only (a) catches;
- as a description: the playbooks, each world, and the same rows with rules agents.

**The uncertainty.** 20 whole worlds are drawn from the 20 with replacement, 10,000 times (seed 20261224). All rows
of a world stay together. The interval goes from the 250th lowest to the 250th highest total. It shows how much the
numbers depend on which worlds were drawn. It does not show how a second run of the same worlds would differ.

**The answer**, for each kind of world:

- *The signed patterns help:* the whole interval is above zero for (b) minus (c) and for (b) minus (a).
- *They do worse:* the whole interval is below zero for one of the two.
- *Not shown:* everything else.

**What counts against the idea,** and is said in the result whatever the answer is:

1. (b) catches no more than (c), or no more than (a).
2. An interval of the two that reaches zero.
3. (b) gets less than half of what separates (c) from the one detector.
4. (b) flags more genuine customers than (c) or than (a), more than one percentage point more than (a), the study's
   limit for a price too high, or more than 5% of them, the limit at which the cutoffs were fitted.
5. More than three quarters of the catches that (b) has and (c) has not are one playbook.
6. (e) catches as many as (b). Then the gain is that of *a* shared store, and Meko's search adds nothing to it.
7. (b) gains less over (c) than with rules agents: 22 campaigns in the normal worlds, 30 without reuse.
8. Campaigns that (c) or (a) catches and (b) does not.

**This rule is not blind.** Known before it was written:

- the rules agents' result on these 40 worlds, campaign by campaign. 19 of their 22 extra catches and 28 of their 30
  are one attack, the help-desk reset;
- the [finished runs](no-reuse-model.md) without reuse, published in pull request #150: one detector caught 50 of
  120 with memory and 6 without, 48 of the 50 the help-desk reset. That page also has both at seven cutoffs. No
  returning campaign begins before the handover, so the 50 is already the one detector's number of catches here;
- from them, what to expect without reuse. None of the 48 campaigns caught only with memory came by another
  customer's case, which is all that (c) has. So (b) is likely to come close to 50, and (c) and (a) to stay low.
  That half tests whether this also holds for a detector that starts empty.

The normal worlds are open. No model agent has run on them for these pages. There the rules agents caught 41 of 120
without any memory, and how many of these the model agents reach at their cutoffs is not known.

**All of it is reported, whatever it shows.** The counts of every world go into a file beside this page.

## Is it worth the calls?

Counted before the rule, without a call. The questions of a replay do not depend on the answers, so their number is
exact.

| | Different questions |
|---|---|
| every row in both kinds of world, each asking for itself | 48,774 |
| each question once per world | 11,243 |
| of these, answered in the finished runs | 4,493 |
| **to ask** | **6,750** |

Both kinds and all rows fit, so nothing had to be chosen. Without the finished runs' answers it would be 4,493 calls
more. Without (d) and (e) it would be 745 fewer, and the page could not say what the identifiers are worth or
whether it has to be Meko.

It is worth it for the normal worlds, whose outcome does not follow from anything that has run. The no-reuse half
alone would add less, because its outcome is easier to guess. But 1,535 of its 3,008 open questions are asked for
the normal worlds anyway, so it costs only 1,473 calls more.

## What it cannot show

- That live Meko does the same. FakeMeko finds a memory the moment it is written, and never fails.
- How much the model's chance moves the numbers. Each question has one answer, and the rows share it. That takes the
  chance out of the comparison between rows, not out of the level of any row.
- Two independent results. Both kinds of world have the same customers, and the detectors share answers across them.
- That memory helps against attacks in general. The simulator's returning attackers repeat a playbook that wave 1
  used, and these are development worlds.

## Running it

```sh
uv run rta secondmodel plan      # counts the calls and makes none
uv run rta secondmodel run       # makes every run that is not complete; the same command resumes
uv run rta secondmodel status    # which runs are complete; shows no outcome
uv run rta secondmodel score     # counts the 20 runs; makes no call
```

`run` needs the finished runs of [`rta noreusemodel`](no-reuse-model.md#running-it) and their answers. It looks for
them in `data/generated/`; `--finished` names another folder, the one that holds `noreuse-model/` and `model-cache/`.
It only reads there. `plan --finished <folder>` checks them without a call. Without them they have to be run first.

`plan` counts **6,750 calls** before retries. The finished runs took 1.35 seconds per call at 4 calls at a time,
which gives about 2.5 hours. A usage limit adds its pause: theirs was one of 3.6 hours.

As a service on a server that is [set up for model runs](model-mode.md#running-on-a-server), in a folder of its own
that stays on one commit:

```sh
export RTA_CLAUDE_HOME="$HOME/.rta/claude-second"   # every start empties this folder, so no other run may use it
export FINISHED="$HOME/noreuse-model/data/generated"  # the finished runs' folder on this server
uv run rta secondmodel plan --finished "$FINISHED"  # checks the finished runs; no model call
uv run rta model check                              # must confirm the pin and print "login: token"; no model call
systemd-run --user --collect --unit=rta-second-model --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_CLAUDE_HOME="$RTA_CLAUDE_HOME" \
  --property=Restart=on-failure --property=RestartSec=5min --property=RestartPreventExitStatus=2 \
  --property="RestartForceExitStatus=SIGTERM SIGINT SIGHUP" \
  --property=StartLimitIntervalSec=1d --property=StartLimitBurst=10 \
  --property=StandardOutput=append:"$PWD/second-model.log" \
  --property=StandardError=append:"$PWD/second-model.log" \
  "$PWD/.venv/bin/rta" secondmodel run --finished "$FINISHED" --parallel 4
```

- **A usage limit** needs nothing: the run waits for the reset and goes on.
- **A failure or a kill:** the service starts again after 5 minutes, with at most 10 starts a day. After that, after
  a reboot, or after `systemctl --user stop rta-second-model`, give the same command again. Exit code 2 is a
  refusal, for example another CLI version than the pinned one, or a finished run that does not hold, and is not
  repeated.
- **The folder:** the runs are in `data/generated/second-model/`, the answers in `data/generated/model-cache/` and
  the calls in `data/generated/model-calls/`. Keep all three, and the finished runs, until the count is published.

After the last run, `uv run rta secondmodel score --publish docs` writes
`docs/results/second-detector-model.json` and the result on this page from the same numbers.
