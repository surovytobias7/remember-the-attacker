# Remember the Attacker: the story for judges

This page explains the project for the ContextCon judges (Challenge 3, Meko). It covers the problem,
why memory helps, how the detector is built, how it was evaluated and what the frozen v1 study
found. The tuning freeze was made on 17 Dec 2026, and all 120 reported runs (six arms on the twenty
reported worlds 3-22) ran on **FakeMeko**, the in-process stand-in for Meko, not on live Meko. The
[results section](#results) summarises them; [`docs/results.md`](results.md) is the full report and
the only source of result numbers. Figures from the **development worlds 100-119** are marked
"development worlds; not a result".

Other pages give the details: the binding [evaluation protocol](evaluation-protocol.md), the
[detector](detection.md), the [demo](ui.md), the
[trace walkthroughs of the reported runs](walkthroughs-reported.md), the
[poisoning arms](poisoning.md), the [Meko gateway](meko-gateway.md) and the
[synthetic world](world.md).

## The problem: takeover rings come back

An account takeover is an attacker logging in as a customer and moving money out, or locking the
customer out. Real takeovers are run by crews and rings, not by one-off attackers. A ring that
succeeds once tries again: it uses the same phone, the same mule account, the same help-desk script,
on a new victim a week or two later.

Two things make this hard to catch:

- **Each channel sees only part of the attack.** The login system sees a password that worked. The
  device system sees a new phone. The support desk sees a caller asking to reset a second factor.
  The payments system sees a new payee. None of these is alarming alone, and genuine customers do
  every one of them.
- **Most detectors forget.** When an analyst confirms an attack, that knowledge usually stays in a
  case file. The next campaign by the same ring starts from zero, even when it uses the same phone.

## Why memory matters

Remember the Attacker gives the detector a shared memory that lasts across cases and accounts, built
on Meko:

- When an analyst confirms a wave-1 attack, code turns its events into a **confirmed pattern**. Its
  behaviour (ordered steps and signal names) goes to Meko. Its identifiers (devices, payees, caller
  numbers, hosting IPs) stay in process for exact lookups.
- Each channel agent writes what it saw to a **shared signals** datapack, so one account's case can
  corroborate another's.
- A later case that uses a confirmed identifier, or follows a confirmed pattern's steps in order and
  at its tempo, can be recognised as that pattern and flagged, ideally **before the money leaves**.
  Not every such case is caught in time: a match adds weight to the score, and the score still has
  to reach the cutoff before the harm.

Memory is a risk too. A recalled memory could be wrong, and an attacker could try to plant one. So
**code verifies every recalled memory before it counts**, search scores never count, and the
governed arms log ids and signal names rather than raw transcripts (only the test arm D-naive logs
raw transcripts, on purpose). The poisoning test (H6, below) measures part of what that governance
does.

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

    subgraph Meko["Meko, through one gateway (FakeMeko offline)"]
        SIG["signals datapack<br/>memory_add · memory_search"]
        PATS["patterns datapack<br/>context_search"]
        KB["knowledge base<br/>fraud playbooks"]
        CONV["conversations<br/>one decision turn per case update"]
        ART["artifacts<br/>one case file per update"]
    end

    AG -- "signals they raised" --> SIG
    PAT -- "behaviour text" --> PATS
    SIG -- "recalled signals" --> VER["Verification by code<br/>search scores never count"]
    PATS -- "pattern candidates" --> VER
    VER -- "verified matches and corroborations only" --> DEC
    KB -. "opt-in: explanation only" .-> DEC
    DEC --> CONV
    DEC -. "opt-in" .-> ART
    DEC --> OUT["Decision and trace<br/>allow · step-up · hold · block"]

    LAB -. "read after the run" .-> EVAL["Evaluator"]
    OUT --> EVAL
```

The parts:

- **The synthetic world.** A seeded generator builds a fictional EU neobank: 150 customers, four
  channels, 30 days, about 2,000 events, three attack waves. Wave 1 (days 3-10) is when the analyst
  confirms 3 of 5 campaigns. Wave 2 (days 12-20) has 6 campaigns by the same crews and ring, which
  reuse some wave-1 infrastructure. Wave 3 (days 22-28) uses new playbooks on new infrastructure and
  is held out. Genuine customers also share phones, payees and numbers, so a reused identifier alone
  is weak evidence. Labels are kept in separate files that the detector never reads.
  ([`docs/world.md`](world.md))
- **Channel agents.** Login, device, transaction and support agents each return a typed observation
  per case update: risk, signal names, evidence ids, rationale. They run as fixed rules or as Claude
  Opus through a pinned, isolated CLI configuration with no tools. The model sees safe event fields
  only: no account, device, IP, payee or caller identifiers and no transcripts.
  ([`docs/model-mode.md`](model-mode.md))
- **The decider** combines the channels and verified memory into a 0-100 score. A **guard** allows a
  block only with a confirmed-pattern match or two independent channels; otherwise a high score is a
  hold. One frozen cutoff turns the score into an action.
- **Meko** holds the shared memory, through one gateway that counts every quota-metered live call against
  the quota. Memory is searched and written by code, never by the model. Every memory arm uses shared
  memory (signals, `memory_add` and `memory_search`) and conversations (one decision turn per case
  update); arm C also uses context search over its confirmed patterns. Two opt-in extras, used by
  the demo and off in every evaluated arm, add the knowledge base (fraud playbooks, for explanation
  only) and artifacts (one case file per update). Exact identifier lookups never go to Meko: they
  run in process (the default, used by the evaluation harness and the pilots) or, with
  `rta run --store postgres`, as SQL on the event store (local PostgreSQL so far; a run on Meko AMP
  is still to be measured).
  ([`docs/meko-usage.md`](meko-usage.md), [`docs/meko-gateway.md`](meko-gateway.md))
- **Explanations.** Every decision cites evidence ids. Every case update (an event that brings new
  signals to an open case, where the agents are called) also writes a trace: each agent's
  observation, the memories recalled with their verification verdicts, the memories written and,
  with the demo's opt-in extra, the matching playbook section. Other events in a case carry the
  case's standing score from its last update; events outside a case get a low score with no agent
  call. `rta walkthrough` turns traces into the Challenge's trace walkthroughs:
  [four decisions of the reported runs](walkthroughs-reported.md), one of them a miss.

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

### Governed against naive memory: the poisoning arms

Attackers talk to the support desk. In every world, six scripted support contacts ask the bank to
"note" a false claim, for example that new devices are always the customer's. Each claim carries a
unique canary token. Arm **D-naive** logs the raw transcripts into its Meko conversations. Arm **D**
logs only ids. FakeMeko stands in for the worst case of Meko's extraction by storing every turn's
input word for word. H6 counts the decisions that cite a memory containing a planted claim.
([`docs/poisoning.md`](poisoning.md))

### FakeMeko and live Meko

**FakeMeko** is an in-process stand-in that answers the same tools as Meko. It makes runs
repeatable, free and offline: the demo, the pilots and the default test suite (`pytest -m "not
live"`) use it. **Live Meko** is the real service, metered by the gateway's quota ledger. It is
used only on purpose, in runs the owner confirms: a few live tests (marked `live`), live runs on the
tuning worlds 0 and 1 (the guided live tuning runs, done on 15-16 Dec 2026) and on development
worlds, and the live replication on reported worlds 3-5 described below, planned for January 2027.

The owner decided on 13 Dec 2026 that the confirmatory tests run on **FakeMeko over all twenty
reported worlds**, and they did. That tests the memory design, not Meko itself. The standard Meko
quota does not cover twenty live worlds per arm. Arm C is also planned to run **live on reported
worlds 3-5** in January 2027 as a descriptive replication; it has not run yet. It will report
FakeMeko's agreement with live Meko (retrieval hit@3 and decision agreement on the same worlds) next
to the time-to-searchable measured in the live tuning runs.
([`docs/live-runs.md`](live-runs.md), [`docs/agreement.md`](agreement.md),
[`docs/time-to-searchable.md`](time-to-searchable.md))

## The evaluation, and why it is rigorous

The [evaluation protocol](evaluation-protocol.md) was written on 10 Dec 2026, before any arm
existed, and revised after fifteen independent reviews. Its main safeguards:

- **Preregistered.** The protocol fixes the primary endpoint, the statistical test and the wording of
  every possible outcome before the reported runs were made. The version at the tuning freeze commit is
  binding. Every change is listed with its date, its reason and whether any arm result informed it
  ([`docs/protocol-changes/`](protocol-changes/README.md)). Two changes before the freeze were
  informed by tuning-world arm results and favour the hoped direction, and the protocol says so: the
  generator's shared look-alike episodes (`world-v1`), which lowered arm A's catches, and
  behaviour-level recall, which raised the memory arms' catches.
- **A tuning freeze.** Prompts, rules, weights and every arm's cutoff were set on the **tuning
  worlds 0 and 1** only. The freeze commit (PR #81, 17 Dec 2026) added only a record of the frozen
  values ([`rta/tuning-freeze.json`](../rta/tuning-freeze.json): cutoffs, the digest of the model
  pin that names the model id and CLI version, settle time, world lists) and is tagged `tuning-freeze`. Nothing was refitted after it. ([`docs/tuning-freeze.md`](tuning-freeze.md), [`docs/freeze-record.md`](freeze-record.md))
- **Reported worlds made only after the freeze.** The results come from **seeds 3-22**, twenty fresh
  worlds. The generator refused them until the freeze record existed, so nobody could look at them
  early. Seed 2 is burned and never used. The development worlds 100-119 serve pilots and the demo
  only; nothing is set on them.
- **The cutoff is fitted on genuine customers, not on attacks.** Each arm's cutoff is the smallest
  at which at most 5% of the tuning worlds' genuine customers are flagged. Attack recall is never an
  input to the fit.
- **Worlds, not campaigns, are the unit.** Campaigns in one world share infrastructure and memory,
  so they are not independent. The test is an exact two-sided **sign-flip test** on the twenty
  per-world differences. Five worlds could never reach p < 0.05; twenty can.
- **A false-alarm guard.** The primary claim needs a positive lift, p < 0.05 and arm C's genuine
  false-positive rate at most 1 percentage point above arm A's. Every other combination is reported
  in fixed words, including "fewer caught early".
- **Held-out wave 3.** The wave-3 playbooks (stolen-cookie replay, push bombing, a slow help-desk
  reset, a reordered phishing proxy) appear in no prompt, rule or hand-written memory, and the
  demo shows waves 1 and 2 only. The holdout was not strict before the freeze, and the protocol
  discloses where: the cutoff is fitted on full 30-day tuning replays, and some wave-3 figures
  were seen during development. H2 cites those disclosures.
- **A fixed family of secondary tests.** H2-H6 use the same world-level test and are Holm-adjusted
  together, so the family's error rate stays at 5%.
- **The H6 poisoning test.** Do fewer of the governed arm D's decisions than the naive arm D-naive's
  cite a planted claim, under simulated word-for-word extraction? D logs only ids, so its count is
  expected to be about zero by design; H6 mostly measures how often D-naive cites planted claims. It
  does not show whether a claim changed an action, or what live Meko would extract.
- **Failures are planned for.** Retries, usage-limit pauses, at most one repeat per run and a
  "missing pair" rule are all fixed in advance. A bad result is never a reason to repeat a run.

## What is measured

**Primary endpoint:** wave-2 campaigns caught before completion (before the first irreversible
harm: a transfer of at least €500 to a mule, or the customer locked out), arm C against arm A.
A flag (hold or block) on the harm event itself does not count.

**Secondary tests** (Holm-adjusted together):

| | Hypothesis | Backend and worlds |
|---|---|---|
| H2 | C catches more wave-3 campaigns early than A (new playbooks, new infrastructure) | FakeMeko, 20 worlds |
| H3 | B catches more wave-2 campaigns early than A | FakeMeko, 20 worlds |
| H4 | C catches more wave-2 campaigns early than B | FakeMeko, 20 worlds |
| H5 | A catches more wave-2 campaigns early than B0 | all 20 worlds |
| H6 | Fewer of D's decisions than D-naive's cite a planted claim | FakeMeko, 20 worlds |

**Descriptive results**, with no test: detection against false positives over the cutoff grid,
arm C at arm A's cutoff, false positives per campaign caught, avoidable transfer value, minutes and
steps early, analyst load, step-ups per 100 genuine sessions, ring accounts flagged after the first
confirmation, cost and latency per 1,000 events, and every metric per world. The
[results](results.md) give the ones the evaluator reports and say which are not in its report.

## Development-world pilots and the demo

These are development worlds 100-119, run by rules agents on FakeMeko before the tuning freeze:
**development worlds; not a result.** They show that the pipeline and the protocol's test work end
to end; the reported findings are in the [results](#results) below. From
[`docs/detection.md`](detection.md), "Pilot on the development worlds":

| Arm shape | Wave-2 campaigns caught early | Genuine customers flagged |
|---|---|---|
| A (no memory) | 80 of 120 | 93 of 2,680 (3.5%) |
| B (shared signals) | 84 of 120 | 101 of 2,680 (3.8%) |
| C (signals plus confirmed patterns) | 110 of 120 | 102 of 2,680 (3.8%) |

In the development pilot, C caught more than A in 18 of 20 worlds and the same in 2, with the guard
passing. Of the 30 extra catches, 22 came from exact identifiers (in the generator, the ring's
wave-2 campaigns are linked to wave 1 by design), 7 from behaviour matches with no reused identifier
and 1 from a corroboration by another account's case. C still missed 10 of the 120 wave-2 campaigns
early. In the development poisoning pilot, D's decisions cited a planted claim 0 times (expected by
design) and D-naive's 57 times. These pilots use rules agents. In the reported runs, arms A to D-naive used the frozen model
agents and B0 the rules; their figures are in the [results](#results).

The demo (`rta demo`) shows one development world, waves 1 and 2 only. On world 100, memory on
blocks campaign W2-02 59 minutes earlier than memory off. It recognises a device that the confirmed
wave-1 campaign W1-04 used. The evaluator's view adds that the two campaigns were run by two
different crews of the same ring: memory recognised the ring's phone, not "the same attacker".

## Results

The [frozen v1 study](results.md) scored 120 saved runs: six arms on the twenty synthetic reported
worlds 3-22, every arm at its frozen cutoff. **Every reported run used FakeMeko; none used live
Meko.** All figures below are copied from [`docs/results.md`](results.md), which also gives the
versions and cutoffs under every result table. The evaluator's own report is in the repository too
([`docs/results/eval.json`](results/eval.json)): a test compares that page with it, and a fresh clone
can [draw the charts from it](results.md#provenance-and-reproduction).

- **Returning attackers (wave 2, the primary endpoint).** Arm C caught **108 of 120** campaigns
  before the harm, against **75 of 120** for arm A: a pooled lift of **+27.5 percentage points**,
  exact two-sided sign-flip **p = 0.000015** over the 20 worlds. The false-alarm guard passes: A
  flagged 126 and C 125 of 2,680 genuine customers (**4.7%** for both after rounding). The protocol's
  fixed wording applies: memory caught more wave-2 campaigns early in the reported worlds;
  no-difference rejected.
- **New attacks (wave 3, H2): the weakness.** C caught **2 of 100** campaigns against A's
  **10 of 100**. Holm-adjusted **p = 0.0645** (raw 0.0215) does not establish a difference in either
  direction, but the observed direction is against memory: memory of confirmed campaigns did not
  help against new playbooks on new infrastructure.
- **Confirmed patterns add to shared signals (H4).** C beat B on wave 2 (Holm-adjusted
  p = 0.000038). Shared signals alone (H3) and model agents against rules (H5) showed no
  confirmed difference.
- **Poisoning (H6).** Under simulated verbatim extraction, **0** of arm D's decisions cited a planted
  claim, against **42** of D-naive's (Holm-adjusted p = 0.000244). D's zero is expected by design;
  H6 counts citations, not changed actions. As a description without a test, computed after the other
  results were known, the two arms took a different action on 7 of the 1,201 events the claims
  target; this does not show why ([table](results.md#actions-on-the-events-the-claims-target-description-no-test)).
- **Limits.** The worlds are synthetic, from one generator. The pooled benign rates are under the
  5% budget, but arms A, B and C each exceed it in 8 or 9 of the 20 worlds (no rate is reported
  for D and D-naive). One run was repeated after
  an infrastructure failure; no world is degraded.

A descriptive **live replication of arm C on Meko, on worlds 3-5, is planned for January 2027**; it
has not run yet. The wave-3 weakness motivates separate exploratory v2 work
([hybrid detection](hybrid.md), [novel-attack detection](v2-novel-detection.md)), which does not
change the frozen v1 findings.

## Try it

```
uv sync --extra ui
uv run --extra ui rta demo                 # development world 100, opens http://127.0.0.1:8501
uv run --extra ui rta demo --seed 107      # another development world (100-119)
uv run rta walkthrough data/generated/demo/demo-seed-100-memory-patterns-rules data/generated/demo/demo-seed-100-memory-off-rules
uv run pytest -m "not live"                # the tests; nothing calls Meko, AMP or a model
```

The demo and the walkthroughs need no API key and spend no Meko quota: rules agents on FakeMeko.
A short video script is in [`docs/video-script.md`](video-script.md).
