# Remember the Attacker: the longer story

An account takeover is an attacker logging in as a customer and moving money out, or locking the customer
out. Crews and rings run them, and a ring that succeeds once tries again on a new victim a week or two later.
Two things make this hard to catch. Each channel sees only its part: a password that worked, a new phone, a
call to the help desk, a new payee, and genuine customers do all of these. And most detectors forget: what
an analyst confirms stays in a case file, and the ring's next campaign starts from zero.

This detector remembers the attacks an analyst has confirmed, so that it can recognise the next one: by an
identifier that comes back, or by the order of the steps. Of a support call it reads facts such as the kind of
request and the caller's number, never the words. It is an entry for ContextCon Challenge 3, built on Meko.
The page has the [results](#results), [one decision](#one-decision-in-one-minute), the
[architecture](#architecture), the [test plan](#the-evaluation-and-why-it-is-rigorous) and
[how to try it](#try-it).

## Results

**With memory, the detector caught 108 of 120 returning campaigns before the harm. Without memory, it
caught 75.** It caught them earlier too, and flagged about the same share of genuine customers.

| Twenty synthetic worlds | With memory (arm C) | Without memory (arm A) |
|---|---|---|
| Returning campaigns caught before the harm (wave 2) | **108 of 120** | 75 of 120 |
| How early in wave 2, on average (a miss counts as 0) | 49.3 minutes, 3.48 steps | 13.5 minutes, 1.68 steps |
| Ring accounts flagged after the ring's first confirmed attack | 58 of 58 | 31 of 58 |
| Genuine customers flagged | 125 of 2,680 (4.7%) | 126 of 2,680 (4.7%) |
| **New attacks caught before the harm (wave 3)** | **2 of 100** | **10 of 100** |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

τ is the score from which an arm holds or blocks. [The arms](#the-arms-what-is-compared) are explained below.

**All 120 runs of the study (six arms on the reported worlds 3-22) used FakeMeko, the in-process
stand-in for Meko; none used live Meko.** Every number in this section is from
[`docs/results.md`](results.md), the full report, unless it links elsewhere.

- **The main test (wave 2, C against A).** A pooled lift of **+27.5 percentage points**, exact
  two-sided sign-flip **p = 0.000015** over the 20 worlds, no world negative, and the false-alarm guard
  passes. In the protocol's fixed words: memory (arm C at its own frozen cutoff) caught more wave-2
  campaigns early in the reported worlds; no-difference rejected.
- **New attacks (wave 3, H2).** Wave 3 brings new playbooks on new infrastructure, which no confirmed attack
  describes. The preregistered hypothesis that memory catches more of it was not confirmed, and the result
  points the other way: 2 against 10, Holm-adjusted p = 0.0645. Both counts depend strongly on the cutoff.
  At no cutoff within the 5% false-alarm budget does any arm catch more than 10 of 100
  ([cutoff sweep](results.md#cutoff-sweep-detection-against-false-positives)). Separate exploratory work
  looks at this weakness ([hybrid detection](hybrid.md), [novel-attack detection](v2-novel-detection.md)).
- **What made the difference: confirmed attacks (H4).** C beat B, which has shared signals only, on wave 2
  (108 against 77, Holm-adjusted p = 0.000038). Shared signals alone against no memory (H3, 77 against 75) and
  model agents against plain rules (H5, 75 against 80) showed no confirmed difference.
- **What evidence the catches had.** Memory caught 35 returning campaigns early that arm A did not; the reverse
  happened twice. Of the 35, 30 had an exact identifier of a confirmed attack in the case, such as a caller's
  phone number, which code matches without Meko; in 7 of these a recalled memory had been verified too. 3 had
  a recalled pattern and no exact identifier, and 2 no memory evidence
  ([counted after the results, no test](results.md#what-memory-evidence-the-catches-had-description-no-test)).
- **Earlier, too.** Code adds points to the score for a memory match. At the study's cutoff they decided when,
  not whether: without them all 108 catches still come before the harm, but at 61 the first flag comes later,
  by 1.77 steps and 51.9 minutes on average. Half of the lead over arm A in steps goes away, and about three
  quarters of it in minutes. At all 61 the points for the exact identifier alone are enough
  ([a description, no test](results.md#how-much-earlier-the-points-for-memory-make-the-flags-description-no-test)).
  Memory also reaches the agents, through the confirmed patterns that code tells them about, so this does not
  show what the detector would do without Meko.
- **Stricter cutoffs widen the gap (exploratory, no test).** With at most 1% of genuine customers flagged,
  memory still catches **96 of 120** returning campaigns and the same agents without memory **27**; with at
  most 2%, 104 and 50 ([details](results.md#at-stricter-cutoffs-exploratory-no-test)). Two caveats: the
  cutoffs are read off these same worlds, after the results were known, and this world makes exact matches
  easy (see "Limits"), so the gap in a real bank may be smaller. Of the three limits that we counted, 1% shows
  the widest gap. There fixed rules catch 44. For memory, no memory and fixed rules the counts are 104, 50 and 61
  at 2%, and 108, 75 and 80 at 5%.
- **Money sent after the first flag (a description, no test).** An early flag gives the bank time to stop later
  transfers. Attackers were sent €1.36 million in the twenty worlds, in first, returning and new attacks together.
  Of this, €795,000 left after the first flag with memory, €662,000 without it and €711,000 with fixed rules. This
  is at the study's cutoffs, where the agents flag 4.7% of genuine customers and the rules 3.7%. It is what holds
  could have stopped, if each one stopped every later transfer of its attack; a replay stops nothing
  ([the shares](results.md#descriptive-results-no-test)).
- **Without any reused identifier: the steps alone (a stress test, not a study result).** In one variant
  of the development worlds, returning attackers repeat an earlier playbook but reuse no device, payee,
  caller number or server. With rules agents on FakeMeko, memory caught **58 of 120** before the harm and
  the detector without memory **2**, with 102 against 93 of 2,680 genuine customers flagged
  ([design, results and limits](stress-worlds.md#breaking-the-rings-link)). **No search is needed for this:**
  code that goes through the detector's own records catches **61**
  ([a closer look](no-reuse.md#is-it-really-the-search)). Of the 56 extra catches, 54 are one attack, the
  help-desk reset.
- **The same with the study's Claude agents (exploratory, not a study result).** On these 20 worlds, up to the
  end of the second wave, they caught **50 of 120** with memory and **6** without it: 44 more (95% interval 31 to
  55). They flagged 88 and 96 of 2,680 genuine customers. The rule was committed before any model call. Four
  campaigns were caught only without memory. Of the 50, 48 are the help-desk reset, and the lead is smaller than the
  rules agents' 56. These are the study's cutoffs, 89 with memory and 88 without. At the cutoffs 72 and 80 both
  catch about the same, and flag 10% or more of the genuine customers ([rule, result and limits](no-reuse-model.md)).
- **Planted memories (H6).** Under simulated word-for-word extraction, **0** decisions of the governed
  arm D cited a planted claim, against **42** of D-naive's (Holm-adjusted p = 0.000244). D's zero is
  expected by design, and H6 counts citations, not changed actions
  ([details](results.md#memory-poisoning-d-against-d-naive-h6)).
- **Limits.** The worlds are synthetic, from one generator. Genuine customers there never use an attacker's
  account, device, number or server, so an exact match with a confirmed attack raises no false alarm, and the
  equal 4.7% in the table rests partly on this. In a real bank it can raise one: a mule account also gets
  genuine payments, and many people share one VPN exit ([the synthetic world](world.md#oracle-check)). The
  pooled false-alarm rates are under the 5% budget, but A, B and C each exceed it in 8 or 9 of the 20 worlds.
- **When genuine customers do share one ([a stress test](shared-identifier-stress.md), not a study result).** On
  development worlds, with rules agents on FakeMeko, about 5% of the genuine customers used such an identifier once.
  Memory's false alarms rose from 102 to 170 of 2,680, beyond the study's margin of 1 percentage point; without memory
  they rose from 93 to 99.

### What ran on live Meko

Arm C ran on live Meko, with the same model agents, on the two tuning worlds on 15-16 December 2026. The
two runs that count made about 500 decision turns, 500 memory searches, 500 context searches and 500
memory writes. They caught as many campaigns as on FakeMeko (6 of 10 in wave 1, 12 of 12 in wave 2),
flagged as many genuine customers (12 of 268) and gave the same cutoff. The cutoffs were fitted on these
worlds, so this checks the stand-in and is **not a study result**
([`docs/tuning-results.md`](tuning-results.md)). What the two runs show was counted afterwards, on 22
December ([the live runs, next to FakeMeko](live-evidence.md)):

- **On live Meko, 99.5% of events got the same action as on FakeMeko** (4,266 of 4,287). Most events are
  quiet and open no case; of the case updates, where the agents are asked, 483 of 498 did (97.0%). The model
  was asked afresh in each run. With its answers held, live Meko's evidence changes no action, so the
  differences are the model's and not Meko's.
- **The points for recalled memories changed one action in 446 case updates, and that one was a mistake:** a genuine
  customer was blocked who would have been asked for more proof. The new attacks (wave 3) are left out of this count
  ([how often the memories decided](live-evidence.md#how-often-the-memories-decided)).
- **Live Meko almost never returned another case's signal that holds every word of the question:** for 1 of
  89 such questions, FakeMeko for 98 of 98. On live Meko, patterns that hold every word also had a lower
  median score than the others. In these two worlds no action depended on it. A
  [live test](search-probe.md) with made-up memories showed a cause: a match of every word halved the score
  (3 of 3 questions), and one more word in the question put the memory first again
  ([counts and limits](live-evidence.md#does-live-meko-return-old-answers)).
- **We saw no old answers to repeated questions,** which another team reported
  ([yugabyte/meko#588](https://github.com/yugabyte/meko/issues/588)), but few were repeated within minutes.
- **On 24 December 2026, besides the small search test above, four more runs, all on development worlds with rules
  agents and none a study result:**
  - [Two detectors](live-second-detector.md#the-live-result) that share only two Meko datapacks and a signing key. The
    second one started empty and caught 3 of 6 returning attackers; on FakeMeko 3, offline without Meko 0, and with
    Meko but without the signed patterns 1. All three are help-desk resets. A pattern planted without a signature came
    back in 5 of 5 searches and was rejected each time, by a third detector. The three ran one after the other in one
    process.
  - [The live showcase](live-showcase.md#the-live-result): 233 decision turns with their case files, six playbooks and
    three pattern cards. 6 of 2,087 events were decided otherwise than on FakeMeko. Meko logged all 88 searches
    behind its retrieval gaps, but the run looked too early to find them.
  - [A library of 60 patterns](pattern-library.md#the-live-result), in two runs. In the first, for 110 of 224 case updates the three patterns
    returned held one that code accepts. On FakeMeko it was 219, and three at random would do it for 171.
    A [second run](library-ranking.md#the-live-result-with-one-more-word) had one more word in each question, an opt-in
    that the study does not use. It gave 223, but for 11 of 205 updates of attacks the first accepted pattern was of
    another kind of attack.
- **[One live decision, step by step](live-evidence.md#one-live-decision-step-by-step):** a returning attack
  is blocked before the cash-out. Code accepted two of the three patterns that live Meko returned, and no
  exact identifier matched. The points for these memories did not decide it: without them, and with the
  same agent risks, it is still a block.

The study itself ran on FakeMeko because the standard Meko quota does not cover twenty live worlds per
arm. It therefore tests this memory design, not Meko's own retrieval: the pattern search asks for three
patterns and a world has only three, so it
[never had to choose](meko-usage.md#the-pattern-search-never-had-to-choose). A live replication of arm C on
worlds 3-5 is [planned for January 2027](live-january.md) and has not run yet. It will describe, without a
test, how well FakeMeko agrees with live Meko.

### What Meko adds

The study does not show that Meko is needed. Its agents run in one process, and a list in that process would do
as well: in the stress test above it does slightly better, 61 against 58. What Meko adds is a memory outside
the process. It outlasts a restart, more than one detector can read it, and every case update is logged there.

By default our detector does not use this fully: it accepts only patterns that the same process learned, so a
restarted or a second detector rejects what Meko returns. An opt-in mode changes that. The detector that learns
an attack signs its pattern, and another one takes the pattern from Meko and checks the signature first, so a
planted "confirmed attack" without the key is rejected ([shared memory](shared-memory.md)). It is off in the
study and in `rta run`. On live Meko it ran once, on one development world: detector 2 caught 3 of 6 returning
attackers, as on FakeMeko; counted offline, it catches none without Meko ([the live result](live-second-detector.md#the-live-result)). The demo's first tab shows it: a detector that starts
empty stops an attack with a pattern from Meko, and rejects a forged one ([how](ui.md#why-meko-a-second-detector)).

On the 20 development worlds, on FakeMeko, a second detector starts empty after the last confirmed attack:

| Returning attacks caught, of 120 (genuine customers flagged, of 2,680) | Claude agents | Claude, no identifier reused | Rules agents | Rules, no identifier reused |
|---|---|---|---|---|
| with the signed patterns | **67** (43) | **50** (43) | 71 (42) | 57 (42) |
| with Meko but without them: only its own memory | 34 (38) | 1 (37) | 49 (40) | 27 (40) |
| without Meko | 36 (47) | 7 (45) | 41 (38) | 0 (38) |
| the detector that ran all the time | 110 (61) | 50 (62) | 110 (58) | 58 (58) |

Nearly all that the patterns add is one attack, the help-desk reset, which is not the attack of
[the example below](#one-decision-in-one-minute), and a plain shared list would do as well. Claude
agents are counted at the study's cutoffs, 88 without Meko and 89 with it; at 89 for both, the detector without Meko
catches 30 instead of 36, and 1 instead of 7. With Claude agents at cutoffs of 72 and 80, where about 5 and 4 times
as many genuine customers are flagged, the patterns add one attack or none. The rules agents are counted at their own cutoff, 72. The rule for the Claude count was committed before its code and its run. Neither count is a study
result ([Claude agents](second-detector-model.md), [rules agents](second-detector.md)).

**Two banks that teach each other.** In the counts above only the first detector teaches. In a [second opt-in
mode](exchange.md) both do. Each detector signs with a key of its own, so a signature says who signed. A pattern names
the patterns that it was derived from. And the bank that signed a wrong confirmation can withdraw it: once the signed
withdrawal is in Meko, the detectors that read it stop using the pattern, also a copy that somebody plants again. With
`rta exchange --complete-turns` each bank also keeps its whole decision in Meko: who taught it, and what was withdrawn.
Signals, decisions and case files stay in a datapack of the bank's own; [the shared
one](exchange.md#what-each-bank-can-read) holds only signed patterns and withdrawals. In our setup one Meko account
holds all three, so what keeps the banks apart is the address that each program gets, not an access right.

On the same development worlds, with rules agents and FakeMeko, each bank guards half of the customers. Returning
attacks caught, of 120, and genuine customers flagged, of 2,680:

| | Usual worlds | No identifier reused |
|---|---|---|
| each bank alone | 96 (51) | 46 (51) |
| **both teach each other** | **100** (55) | **58** (54) |
| a plain list that both can read | 100 (55) | 59 (54) |
| one detector for both banks | 111 (84) | 59 (83) |

So it helps where nothing is reused, and hardly otherwise. Most of the gain is again the help-desk reset, and it need not
be Meko. It has not run on live Meko.

**Whom the mistake touched.** A withdrawal frees nobody who is already blocked. `rta exchange --review` reads the kept
decisions, finds the cases in which the withdrawn pattern counted, scores them again without it and advises what to do. A
list of patterns alone could not give this. In development world 101 the mistake touched five customers. Two are attacks
that their bank's analyst has confirmed, and two were blocked for other reasons too. One is left, a genuine customer:
without the mistake the block would have been a hold. The example is chosen: in 5 of the 20 development worlds such a
mistake changed what a case came to, 6 of 17 cases, 4 of them of genuine customers. In three of these worlds the advice
was to release a customer and ask for one more proof: two were genuine, one really was under attack, and no analyst had
confirmed it ([how, and what it cannot say](exchange.md#the-review-list)).

**A person decides.** `rta exchange --review --decide release` keeps the decision in Meko (here FakeMeko), signed with
the bank's key, and prints the case's whole life: who taught the detector, whom it blocked, who withdrew the lesson, who
decided what. It changes no detector, and [no bank system carries it out here](exchange.md#a-person-decides).

The exact identifiers can be shared too, but not through Meko: with rules agents, a signed table in the project's own
PostgreSQL catches 97 of the 120 alone, the signed patterns from Meko 71, and both together
[105](shared-identifiers.md). Where no identifier is reused, the table adds nothing. This is not a study result either.

**An investigator that reads what the detectors wrote.** In the detector, code decides when Meko is searched. In
[`rta ask`](investigator.md) a Claude agent decides itself: an analyst asks why a customer was blocked, and the agent
chooses what to look up: the decision turn, the case file, the patterns, the notes on events or the playbooks. It
cannot write. Code checks that every id in the answer came back in a lookup, which shows where a statement comes from,
not that it is true. Asked once about a block at one of the two banks, it named the other bank as the teacher, and
added unasked that one of the two patterns behind that lesson had been withdrawn; the lesson itself had not.

Asked once, as Bank B, which of that bank's cases a withdrawn lesson had touched, it listed the bank's decisions in
the cases in which the pattern counted, opened the two in which it did and advised to lower both blocks to a hold, as
code's list did then. One was a real attack,
which neither said; code's list now keeps that block. Code's list also names three cases for a pattern built on the
withdrawn one, and the agent did not. [It said](investigator.md#a-question-about-several-cases) that there was nothing
to undo in the other turns, but it had seen only a few of them. Both questions about the two banks were asked before
each bank had a datapack of its own. The investigator has answered five questions on FakeMeko, which measures no
accuracy, and it has not run on live Meko.

## One decision in one minute

![Detector B starts with nothing learned, matches a signed pattern from Meko, blocks the attack that is never flagged without it, and rejects a forged pattern](images/demo.gif)

_Development world 105, fixed rules, FakeMeko; chosen to show recall, not a result._

Campaign W2-05 of development world 105, on 20 November (simulated time). The rules agents ran on
FakeMeko, and a case is flagged from a score of 72.

| Time | What the bank sees | With memory | Without memory |
|---|---|---|---|
| 15:36 | Login from a new device on a hosting network abroad | 40, allow | 40, allow |
| 15:37 | The device channel reports the new device | 56, step-up | 56, step-up |
| 15:52 | Second login, by session cookie; no new signal | 56, step-up | 56, step-up |
| 15:57 | The transfer limit is raised | 60, step-up | 60, step-up |
| 16:07 | A new payee is added | **76, block** | 64, step-up |
| 16:20 | €2,979 goes to that payee: the harm | 81, block | 71, step-up |

What happened at 16:07:

1. **Recall.** The decider searches the shared memory for the case's behaviour. FakeMeko returns all three
   confirmed patterns, pattern-2 first, and eight signals from other cases.
2. **Verification.** Rank and search score count for nothing. Code compares the steps: the case has
   followed four of pattern-2's six steps, in order, at its tempo, over three channels. Only pattern-2
   is accepted.
3. **Decision.** The match lifts the score from 64 to 76 and lets the guard allow a block, 13 minutes
   before the money leaves.
4. **Trace.** The decision cites the four events, and its trace lists every recalled memory with its
   verdict.

**Without memory the case is never flagged,** but only just: the score peaks at 71 and the cutoff is 72. The
bank does ask for more proof (a step-up) at five of the six events, the payment included. The study counts
only a hold or a block as a catch. It [does not count](results.md#still-not-reported) whether a step-up would
have stopped the attacker.

The evaluator's view, which the detector never sees: the same crew ran W1-02, the attack behind
pattern-2, confirmed 11 days earlier. It came back with a new device, payee and network address.

**How typical is this?** The world and the case were chosen because they show a recall that counted. This
is a development world with rules agents on FakeMeko, **not a result**. Most catches in the study had an exact
identifier instead. [The full trace](walkthroughs-reported.md) of this case comes with four decisions of the
study; the first of those has an exact identifier.

## Architecture

The study's detector, plus parts marked opt-in. The two banks and the investigator are drawn [in the
README](../README.md#how-it-works).

```mermaid
flowchart LR
    subgraph World["Synthetic bank (one world)"]
        EV["events.jsonl<br/>login · device · transaction · support"]
        FEED["Analyst feed<br/>confirmed wave-1 campaigns"]
        LAB["labels + campaigns<br/>(evaluator only)"]
    end

    EV --> PRE["Features and prefilter<br/>open or update a case"]
    PRE --> AG["Four channel agents<br/>login · device · transaction · support<br/>(rules, or Claude Opus in model mode)"]
    AG --> DEC["Decider (rta-decider)<br/>score 0-100 · guard · action"]

    FEED --> PAT["Code builds a confirmed pattern"]
    PAT -- "identifiers stay in process" --> IDX["Exact indicator lookup"]
    IDX --> DEC
    IDX -- "matched patterns" --> AG

    subgraph Meko["Meko, through one gateway (FakeMeko offline)"]
        SIG["signals datapack<br/>memory_add · memory_search"]
        PATS["patterns datapack<br/>context_search"]
        KB["knowledge base<br/>fraud playbooks · pattern cards"]
        CONV["conversations<br/>one decision turn per case update"]
        ART["artifacts<br/>one case file per update"]
        GAP["self-learning<br/>what the agents could not find"]
    end

    AG -- "signals they raised" --> SIG
    PAT -- "behaviour text" --> PATS
    PAT -. "opt-in: pattern card" .-> KB
    SIG -- "recalled signals" --> VER["Verification by code<br/>search scores never count"]
    PATS -- "pattern candidates" --> VER
    VER -- "verified matches and corroborations only" --> DEC
    VER -- "verified patterns" --> AG
    KB -. "opt-in: explanation only" .-> DEC
    DEC --> CONV
    DEC -. "opt-in" .-> ART
    DEC -. "opt-in" .-> GAP
    DEC --> OUT["Decision and trace<br/>allow · step-up · hold · block"]

    LAB -. "read after the run" .-> EVAL["Evaluator"]
    OUT --> EVAL
```

- **The synthetic world.** A seeded generator builds a fictional EU neobank: 150 customers, four
  channels, 30 days, about 2,000 events, three attack waves. In wave 1 the analyst confirms 3 of 5 campaigns.
  Wave 2 has 6 campaigns by the same crews and ring, which reuse some wave-1 infrastructure. Wave 3 uses new
  playbooks on new infrastructure. The detector never reads the labels. ([`docs/world.md`](world.md))
- **Who writes and who reads.** Each channel agent writes the risk signals it raises to the shared
  signals datapack. At each case update with a signal, the decider searches the shared memory for all
  four, before they judge the case, and code gives each of them the confirmed patterns it has verified. A
  verified signal from another account's case counts in the decider's score only. Code decides when to
  write and search, never the model.
- **Channel agents** return a typed observation: risk, signal names, evidence ids, rationale. They run as
  fixed rules or as Claude Opus without tools. The model sees no account, device, IP, payee or caller
  identifiers and no transcripts. ([`docs/model-mode.md`](model-mode.md))
- **Confirmed patterns.** When an analyst confirms an attack, code turns its events into a pattern. Its
  behaviour (ordered steps and signal names) goes to Meko. Its identifiers never do: exact lookups run in
  process or, with `rta run --store postgres`, as SQL on the [event store](event-store.md).
- **The decider** combines the channels and the verified memory into a score from 0 to 100, and one
  frozen cutoff turns the score into an action. A **guard** allows a block only with a verified pattern or
  two independent channels; otherwise a high score is a hold.
- **Meko** is reached through one gateway that counts every metered live call against the quota. The
  memory arms use shared memory and conversations, the arms with confirmed patterns also context search. The
  demo's saved replays add four opt-in extras, off in every evaluated arm: fraud playbooks and pattern cards in the
  knowledge base, a case file per update as an artifact, and retrieval gaps ("what our agents could not
  find") with Meko's self-learning tools. They explain a decision and never change it.
  ([`docs/meko-usage.md`](meko-usage.md))
- **Traces.** Every case update writes one: each agent's observation, the memories recalled and whether code
  accepted each, the memories written, and the evidence ids behind the decision.
  ([`docs/walkthroughs.md`](walkthroughs.md))

### The arms: what is compared

Arms A to D-naive are the same detector with a different memory; B0 replaces the model agents
with rules. The protocol compares them one pair at a time.

| Arm | Memory | Question |
|---|---|---|
| B0 | Rules only, no model | Are the model agents worth it? |
| A | Model agents, no memory | The baseline |
| B | Shared signals | Does one case's memory help another? |
| C | Shared signals plus confirmed patterns | **Does remembering confirmed attacks catch later campaigns earlier?** (primary) |
| D | As C, governed: logs ids only | Do fewer decisions cite a planted claim with governance? |
| D-naive | As C, naive: logs raw support transcripts | The unprotected twin of D |

**Why D and D-naive?** Memory is a risk too: an attacker could try to plant one. In every world, six
scripted support contacts ask the bank to "note" a false claim, for example that new devices are always
the customer's. D-naive logs the raw transcripts into its conversations, D only ids. FakeMeko plays the
worst case of Meko's extraction and stores every turn's input word for word.
([`docs/poisoning.md`](poisoning.md))

## The evaluation, and why it is rigorous

The [evaluation protocol](evaluation-protocol.md) was written on 10 Dec 2026, before any arm
existed, and revised after fifteen reviews by separate AI agents (Codex and Claude,
[PR #13](https://github.com/surovytobias7/remember-the-attacker/pull/13)). **The primary endpoint** is
wave-2 campaigns caught before the first irreversible harm (a transfer of at least €500 to a mule, or the
customer locked out), arm C against arm A. A flag on the harm event itself does not count.

- **Preregistered.** The endpoint, the test and the wording of every possible outcome were fixed before
  the reported runs. Every change is listed with its date, its reason and whether any arm result
  informed it ([`docs/protocol-changes/`](protocol-changes/README.md)). Two changes before the freeze
  were informed by tuning-world arm results and favour the hoped direction, and the protocol says so: the
  generator's shared look-alike episodes (`world-v1`), which lowered arm A's catches, and
  behaviour-level recall, which raised the memory arms' catches.
- **A tuning freeze.** Prompts, rules, weights and cutoffs were set on the tuning worlds 0 and 1 only,
  then frozen on 17 Dec 2026 (tag `tuning-freeze`). Each cutoff is the smallest at which at most 5% of the
  tuning worlds' genuine customers are flagged; attack recall is never an input. The generator refused the
  reported seeds 3-22 until the freeze record existed. ([`docs/tuning-freeze.md`](tuning-freeze.md))
- **Worlds, not campaigns, are the unit.** Campaigns in one world share infrastructure and memory, so
  the test is an exact two-sided sign-flip test on the twenty per-world differences. The primary
  claim needs a positive lift, p < 0.05 and a false-positive rate of arm C at most 1 percentage point above
  arm A's.
- **Held-out wave 3.** Its playbooks (stolen-cookie replay, push bombing, a slow help-desk reset, a
  reordered phishing proxy) appear in no prompt, rule or hand-written memory. The holdout was not
  strict before the freeze: the [five disclosures](results.md#where-memory-struggled-wave-3) say where.
- **Five secondary tests,** H2 to H6, are Holm-adjusted together.
- **Failures are planned for.** Retries, usage-limit pauses, at most one repeat per run and a "missing
  pair" rule were fixed in advance. A bad result is never a reason to repeat a run.

## Try it

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13 or newer. The
commands are the same in PowerShell, need no API key and spend no Meko quota.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv sync --extra ui
uv run rta demo --prepare-only --seed 105     # replays world 105 with memory off and on
uv run rta walkthrough data/generated/demo/demo-seed-105-memory-patterns-rules data/generated/demo/demo-seed-105-memory-off-rules
uv run --extra ui rta demo --seed 105         # opens http://127.0.0.1:8501; stop it with Ctrl+C
```

The first `uv` command downloads the packages and, if it is missing, Python 3.13.

The walkthrough command writes three decision traces to `data/generated/walkthroughs/`; the first is the
decision above. The [demo](ui.md) shows waves 1 and 2 of one development world; the recorded
steps of two of its tabs also open [in the browser](https://surovytobias7.github.io/remember-the-attacker/demo/):
world 105 under "Why Meko?", with the recording of world 100 on live Meko behind its switch, and world 101 under
"Two banks".
The [demo video](https://surovytobias7.github.io/remember-the-attacker/video/) follows
[`docs/video-script.md`](video-script.md). `uv run pytest -m "not live"` runs the tests, which call no
Meko, AMP or model.

### On your own past events

`uv run rta shadow --sample` shows how a bank would start: past events in, a report out, nobody blocked, no key and no
network. It sets the fixed rules alone beside the rules with memory, and names confirmed attacks behind new or
earlier stops. In the sample, one development world, memory holds or blocks 8 of 11 attacks before the harm, the
rules alone 7, and both hold or block 5 of 139 genuine customers. Six cases are stopped earlier, five of them
through an identifier that a plain blocklist would find too. The rules are tuned on a simulated bank, FakeMeko stands in
for Meko, and no bank has used it yet ([the shadow run](shadow.md)).

### With a Meko key

Nothing here needs one. If you have a key and two datapacks, this checks the detector's way to live Meko in one
short test: one agent writes a memory and logs a turn, and a second agent finds the memory.

```sh
uv run pytest --live -m live
```

- **Settings,** as environment variables: `MEKO_API_KEY`, `RTA_DATAPACK_SIGNALS` and `RTA_DATAPACK_PATTERNS` (the
  ids of the two datapacks), or in the secrets file that [`.env.example`](../.env.example) describes. The test
  does not read a `.env` file in this folder. Without the three settings it is skipped.
- **Cost:** one memory write, one memory search, one context search and one conversation turn. The memory and the
  turn stay in the first datapack. Use one made for this: among many similar memories the new one may not be
  found.

A whole world on live Meko takes about an hour or more and hundreds of searches, and nothing here needs it. What
our own live runs showed is in [the live runs, next to FakeMeko](live-evidence.md).
