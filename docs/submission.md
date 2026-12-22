# Remember the Attacker: the story for judges

Account-takeover rings come back with the same phone, the same mule account or the same help-desk
script. This detector remembers the attacks an analyst has confirmed, so that it can recognise the next
one. It is an entry for ContextCon Challenge 3, built on Meko. This page gives the answer first, then
one decision, then how the detector and the study work.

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

**All 120 runs of the study (six arms on the reported worlds 3-22) used FakeMeko, the in-process
stand-in for Meko; none used live Meko.** Every number in this section is from
[`docs/results.md`](results.md), the full report, unless it links elsewhere.

- **The main test (wave 2, C against A).** A pooled lift of **+27.5 percentage points**, exact
  two-sided sign-flip **p = 0.000015** over the 20 worlds, no world negative, and the false-alarm guard
  passes. In the protocol's fixed words: memory (arm C at its own frozen cutoff) caught more wave-2
  campaigns early in the reported worlds; no-difference rejected.
- **At stricter cutoffs the gap is wider (exploratory, no test).** With at most 1% of genuine customers
  flagged, memory still catches **96 of 120** returning campaigns and the same agents without memory
  **27**; with at most 2%, 104 and 50 ([details](results.md#at-stricter-cutoffs-exploratory-no-test)). Two
  caveats. The cutoffs are read off these same worlds, after the results were known. And genuine customers
  here never use an attacker's account, device, number or server, so an exact match with a confirmed attack
  raises no false alarm. The equal 4.7% in the table rests partly on this too. In a real bank an exact match
  can raise one: a mule account also gets genuine payments, and many people share one VPN exit
  ([the synthetic world](world.md#oracle-check)).
- **What memory did not do: help against new attacks (wave 3, H2).** Wave 3 brings new playbooks on new
  infrastructure, which no confirmed attack describes. The preregistered hypothesis that memory catches
  more of it was not confirmed, and the result points the other way: 2 against 10, Holm-adjusted
  p = 0.0645. Both counts depend on the cutoff, frozen at 89 for C and 88 for A: in the exploratory
  [cutoff sweep](results.md#cutoff-sweep-detection-against-false-positives), A catches 10 and C 8 at
  88 (where C flags 5.3% of genuine customers, over the 5% budget); at 89, A catches 1 and C 2. That
  changes no test, and at no cutoff within the budget does any arm catch more than 10 of 100. Separate
  exploratory work looks at this weakness ([hybrid detection](hybrid.md),
  [novel-attack detection](v2-novel-detection.md)).
- **Remembering confirmed attacks makes the difference (H4).** C beat B, which has shared signals only,
  on wave 2 (108 against 77, Holm-adjusted p = 0.000038). Shared signals alone against no memory (H3, 77
  against 75) and model agents against plain rules (H5, 75 against 80) showed no confirmed difference.
- **Without any reused identifier: the steps alone (a stress test, not a study result).** In one variant
  of the development worlds, returning attackers repeat an earlier playbook but reuse no device, payee,
  caller number or server. With rules agents on FakeMeko, memory caught **58 of 120** before the harm and
  the detector without memory **2**, with 102 against 93 of 2,680 genuine customers flagged. Of the 56
  extra catches, 49 had a recalled pattern verified by its steps, and 7 a verified signal from another
  account's case. The variant was fixed before any of its worlds was generated
  ([design, results and limits](stress-worlds.md#breaking-the-rings-link)). A closer look, counted later:
  54 of the 56 are one attack, the help-desk reset, and code that goes through its own records, without any
  search, catches 61 ([worlds without reused identifiers](no-reuse.md#is-it-really-the-search)).
- **Planted memories (H6).** Under simulated word-for-word extraction, **0** decisions of the governed
  arm D cited a planted claim, against **42** of D-naive's (Holm-adjusted p = 0.000244). D's zero is
  expected by design, and H6 counts citations, not changed actions
  ([details](results.md#memory-poisoning-d-against-d-naive-h6)).
- **Limits.** The worlds are synthetic, from one generator. The pooled false-alarm rates are under the
  5% budget, but A, B and C each exceed it in 8 or 9 of the 20 worlds.

### What ran on live Meko

Arm C ran on live Meko, with the same model agents, on the two tuning worlds on 15-16 December 2026. The
two runs that count made about 500 decision turns, 500 memory searches, 500 context searches and 500
memory writes. They caught as many campaigns as on FakeMeko (6 of 10 in wave 1, 12 of 12 in wave 2),
flagged as many genuine customers (12 of 268) and gave the same cutoff. The cutoffs were fitted on these
worlds, so this checks the stand-in and is **not a study result**
([`docs/tuning-results.md`](tuning-results.md)).

The study itself ran on FakeMeko because the standard Meko quota does not cover twenty live worlds per
arm (decided on 13 Dec 2026, before the freeze). It therefore tests this memory design, not Meko's own
retrieval: the pattern search asks for three patterns and a world has only three, so it
[never had to choose](meko-usage.md#the-pattern-search-never-had-to-choose). A live replication of arm C on
worlds 3-5 is planned for January 2027 and has not run yet. It will describe, without a test, how well
FakeMeko agrees with live Meko on the patterns recalled and the decisions made
([the plan](live-january.md)).

## One decision in one minute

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
   before the money leaves. Without memory the case is never flagged.
4. **Trace.** The decision cites the four events, and its trace lists every recalled memory with its
   verdict.

The evaluator's view, which the detector never sees: the same crew ran W1-02, the attack behind
pattern-2, confirmed 11 days earlier. It came back with a new device, payee and network address.

**How typical is this?** The world and the case were chosen because they show a recall that counted. This
is a development world with rules agents on FakeMeko, **not a result**, and without memory the score came
within one point of the cutoff.

Most catches in the study had other evidence. Memory caught 35 returning campaigns early that arm A did
not; the reverse happened twice. Of the 35, 30 had an exact identifier of a confirmed attack in the case,
such as a caller's phone number, which code matches without Meko. In 7 of the 30, a recalled memory had
been verified too. Only 3 had a recalled pattern and no exact identifier, like the case above (on
FakeMeko), and 2 had no memory evidence
([a description counted after the results, no test](results.md#what-memory-evidence-the-catches-had-description-no-test)).
There is one more difference. The case above is caught only with the points that code adds to the score
for a memory match. At the study's cutoff those points decided when, not whether. Scored again without
them, all 108 of arm C's catches still come before the harm, but at 61 of them the first flag comes later,
by 1.77 steps and 51.9 minutes on average. Half of the lead over arm A in steps goes away, and about
three quarters of it in minutes. At all 61, the points for an exact identifier alone are enough for the
earlier flag, and code matches identifiers without Meko
([a description, no test](results.md#how-much-earlier-the-points-for-memory-make-the-flags-description-no-test)).
This takes the agents' recorded risks as they are. Memory reaches the agents too, through the confirmed
patterns that code tells them about, so the count does not show what the detector would do without Meko.

The first of the [four walkthroughs of the reported runs](walkthroughs-reported.md) shows the common
evidence: a caller's number leads to the block at the first event, and a recalled pattern is first
accepted at the fourth update. The points decide that first block: the support agent's own risk is 80,
under the cutoff of 89, and with the points the score is 91. Arm A catches that campaign too, but only
about five minutes before the harm. There memory gives an earlier catch, not an extra one.

## The problem: takeover rings come back

An account takeover is an attacker logging in as a customer and moving money out, or locking the
customer out. Crews and rings run them, and a ring that succeeds once tries again on a new victim a week
or two later. Two things make this hard to catch:

- **Each channel sees only part of the attack.** The login system sees a password that worked, the
  device system a new phone, the support desk a caller asking to reset a second factor, the payments
  system a new payee. None is alarming alone, and genuine customers do every one of them.
- **Most detectors forget.** When an analyst confirms an attack, that knowledge usually stays in a
  case file. The next campaign by the same ring starts from zero.

## Architecture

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
  channels, 30 days, about 2,000 events, three attack waves. In wave 1 (days 3-10) the analyst confirms 3
  of 5 campaigns. Wave 2 (days 12-20) has 6 campaigns by the same crews and ring, which reuse some
  wave-1 infrastructure. Wave 3 (days 22-28) uses new playbooks on new infrastructure. Genuine customers
  share phones, payees and numbers with each other, so a reused identifier alone is weak evidence. They
  never share one with an attacker, which is easier than in a real bank ("At stricter cutoffs" above).
  The detector never reads the labels. ([`docs/world.md`](world.md))
- **Who writes and who reads.** Each channel agent writes the risk signals it raises to the shared
  signals datapack. At each case update with a signal, the decider searches the shared memory for all
  four, before they judge the case, and code gives each of them the confirmed patterns it has verified. A
  verified signal from another account's case counts in the decider's score only. Code decides when to
  write and search, never the model.
- **Channel agents** return a typed observation: risk, signal names, evidence ids, rationale. They run as
  fixed rules or as Claude Opus through a pinned, isolated CLI configuration with no tools. The model
  sees safe event fields only: no account, device, IP, payee or caller identifiers and no transcripts.
  ([`docs/model-mode.md`](model-mode.md))
- **Confirmed patterns.** When an analyst confirms an attack, code turns its events into a pattern. Its
  behaviour (ordered steps and signal names) goes to Meko. Its identifiers never do: exact lookups run in
  process or, with `rta run --store postgres`, as SQL on the [event store](event-store.md).
- **The decider** combines the channels and the verified memory into a score from 0 to 100, and one
  frozen cutoff turns the score into an action. A **guard** allows a block only with a verified pattern or
  two independent channels; otherwise a high score is a hold.
- **Meko** is reached through one gateway that counts every metered live call against the quota. The
  memory arms use shared memory and conversations, one decision turn per case update; the arms with
  confirmed patterns also use context search. The demo adds four opt-in extras, off in every evaluated
  arm: fraud playbooks and pattern cards in the knowledge base, a case file per update as an artifact, and
  retrieval gaps ("what our agents could not find") with Meko's self-learning tools. They explain a
  decision and never change it. ([`docs/meko-usage.md`](meko-usage.md))
- **Explanations.** Every decision cites evidence ids. Every case update writes a trace: each agent's
  observation, the memories recalled with their verdicts, and the memories written.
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
  then frozen on 17 Dec 2026 (PR #81, tag `tuning-freeze`,
  [`rta/tuning-freeze.json`](../rta/tuning-freeze.json)). Nothing was refitted after it. Each cutoff is
  the smallest at which at most 5% of the tuning worlds' genuine customers are flagged; attack recall is
  never an input. ([`docs/tuning-freeze.md`](tuning-freeze.md))
- **Reported worlds made only after the freeze.** The generator refused seeds 3-22 until the freeze
  record existed. Seed 2 is burned and never used. The development worlds 100-119 serve pilots and the
  demo only.
- **Worlds, not campaigns, are the unit.** Campaigns in one world share infrastructure and memory, so
  the test is an exact two-sided sign-flip test on the twenty per-world differences.
- **A false-alarm guard.** The primary claim needs a positive lift, p < 0.05 and a false-positive rate
  of arm C at most 1 percentage point above arm A's.
- **Held-out wave 3.** Its playbooks (stolen-cookie replay, push bombing, a slow help-desk reset, a
  reordered phishing proxy) appear in no prompt, rule or hand-written memory. The holdout was not
  strict before the freeze: the [five disclosures](results.md#where-memory-struggled-wave-3) say where.
- **Five secondary tests** use the same test and are Holm-adjusted together: H2 (C over A on wave 3), H3
  (B over A), H4 (C over B) and H5 (A over B0) on wave 2, and H6 (fewer of D's decisions than D-naive's
  cite a planted claim).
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

The walkthrough command writes three decision traces to `data/generated/walkthroughs/`; the first is the
decision above. The [demo](ui.md) shows waves 1 and 2 of one development world. The demo video follows
[`docs/video-script.md`](video-script.md). `uv run pytest -m "not live"` runs the tests, which call no
Meko, AMP or model.
