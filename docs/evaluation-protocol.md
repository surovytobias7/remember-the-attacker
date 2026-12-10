# Evaluation protocol

This document fixes how the headline results are computed **before** they exist. It was written
on 10 Dec 2026 and revised the same day after three independent reviews, before the tuning freeze
commit and before any reported world has been generated. The version at the tuning freeze commit
is binding. Any later change is listed under [Changes](#changes) with its reason, and the results
are then reported under both versions.

The arms (B0, A, B, C, D, D-naive) and the list of metrics come from the
[research report](research/reports/Meko%20výskum%20Remember%20the%20Attacker.md), section
"Evaluation compares five arms". This protocol adds what that list leaves open: which worlds are
reported, what each arm sees, how its operating point is set, one primary endpoint, the
statistical test, and the rule that decides what may be called a result.

## How the design was reached

The decisions were made in this order, and the later ones were informed by development evidence:

1. **Research report (8 Dec).** Arms, metrics, a 30-day world with three waves, the tuning seeds
   0-1, the reported seeds 2-6, and results as mean ± standard deviation over seeds.
2. **World oracle check (PR #12).** The nominal false-positive budget of 5% and the gate "the
   oracle catches at least 40% more wave-2 campaigns early" were fixed before any result. The
   gate **failed**. On the tuning seeds 0-1 the rules caught 8 wave-2 campaigns early and the
   oracle 11, where 12 were needed. On the development seeds 100-119 the lift was met, but the
   per-seed calibration left several worlds over the per-seed budget: 4 of 20 at generator head
   `85edd16`, 7 of 20 at `6094aa0`. At the current head `f988fac` the gate still fails narrowly:
   9 → 12 on seeds 0-1, where 13 were needed, and 4 of 20 development worlds over the per-seed
   budget.
3. **This protocol.** The frozen cutoff, wave 2 as the headline, the 1 percentage point
   false-alarm margin, the world as the unit of inference and the 20 reported worlds were chosen
   after seeing step 2 and the oracle pilot below. No arm existed yet, so no arm result informed
   them. The cited literature supports the methods in general; it does not show that these
   project-specific choices were independent of the pilot.

Two lessons from step 2 shaped the design:

- **A relative lift hits a ceiling.** "At least 40% more" cannot be reached when the baseline
  already catches most campaigns. An absolute difference avoids that fixed hurdle, although a
  paired gain still cannot exceed the number of campaigns the baseline misses.
- **Calibrating on a short slice of each world is coarse.** A deployed detector is set on past
  traffic and then runs with that setting, so each arm's setting is fitted once on the tuning
  worlds and frozen.

## Worlds

- **Tuning worlds:** seeds 0 and 1. Prompts, rules, the prefilter and the operating points are
  set on these only.
- **Reported worlds:** seeds 2-21, twenty independent worlds. They are not generated, examined
  or used for anything before the tuning freeze commit, and the generator refuses them until
  then. Seeds 2-6 keep their role as the first worlds to run live.
- **Development worlds:** seeds 100 and up, for checking the generator and this protocol only.
- **Wave-3 playbooks are held out of the design, not of calibration.** The wave-3 playbooks (A3
  cookie theft, A6 push bombing, A5-slow and A2-reordered) appear in no prompt, rule, playbook
  passage or hand-written memory, and during tuning nobody examines the wave-3 campaign events of
  the tuning worlds. The cutoff is still fitted on full 30-day tuning replays, and those include
  the tuning worlds' wave-3 traffic: it can change what an arm remembers and how it scores genuine
  customers afterwards, so it can influence the cutoff. Wave 3 is therefore not a strict holdout.
  H2 is reported as performance on the wave-3 playbooks in fresh reported worlds with new
  infrastructure, with this disclosure.

## What each arm sees

- **Inputs:** the day-0 account snapshot (`accounts.jsonl`), every event of the world in time
  order (`events.jsonl`, genuine and attack events mixed, as in deployment), and an analyst feed
  that delivers, at each confirmed wave-1 campaign's `confirmed_at` time, that campaign's event
  ids as "confirmed attack". The feed is the analyst's verdict that the arms are built to learn
  from. Every arm receives it; arms without memory have nowhere to keep it.
- **Labels** (`labels.jsonl`, and `campaigns.json` beyond the analyst feed) stay with the
  evaluator. They are never an input to an arm, its memory or its prompts.
- **State.** Each arm starts each world empty: its own datapacks are fresh or cleared, its write
  index is cleared, and the run has a new run id. Nothing is carried from one world to the next.
- **Open-loop replay.** The event stream is fixed. An arm's actions never change later events or
  the analyst feed: a hold does not stop the attacker's later events, and a step-up does not
  remove them. An arm's state (its memory, write index and cases) is updated only from events and
  the analyst feed, by code, never because of its own actions or flags.
- **Same-time order.** Events are delivered by timestamp, then event id. An analyst-feed item is
  delivered after every event with a timestamp up to and including its `confirmed_at`, so a
  confirmation never informs a decision on an event at the same second.
- **C against A.** Arms A and C use the same model (pinned id, temperature 0), the same
  prefilter, the same channel-agent prompts apart from the memory context and memory tools, the
  same action policy and the same procedure for the operating point. A difference between them
  can then be attributed to shared memory and its governance.

## Decisions and flags

For every event an arm outputs an **integer risk score from 0 to 100** and an **action**: allow,
step-up, hold or block.

- **Flag** means hold or block. False positives, "caught" and every detection metric use flags.
- A **step-up** is not a flag and never counts as catching a campaign. Step-ups are reported as
  friction for genuine customers. Whether an attacker would have passed a step-up (only if the
  playbook gives them the factor) is reported as a descriptive count; in the open-loop replay it
  changes nothing that follows.
- **Analyst cases** (alerts for review) are not flags. They are reported as analyst load.
- The action policy maps the score to an action with one cutoff τ: a score of τ or more is a hold
  or block; below τ, the arm's step-up rule decides between allow and step-up. The step-up rule
  is part of the frozen policy and is the same for arms A and C.

## Operating point: fitted on the tuning worlds, then frozen

- The cutoff grid is τ = 1, 2, ..., 100, plus τ = 101, which never flags.
- Each arm runs once per tuning world and **per backend it will be compared on**, in full
  chronological replay with the state above. An arm with memory has one cutoff per backend:
  τ(C, live) is fitted on live replays of the tuning worlds and τ(C, FakeMeko) on FakeMeko
  replays, and every contrast uses the cutoff fitted on its own backend (the primary test and H2
  on the primary test's backend, H3, H4 and H6 on FakeMeko). Arms without memory calls (B0, A)
  give the same run on both backends. Its
  false-positive rate is the share of the **benign cohort** (customers who are never campaign
  victims, 134 of 150 per world) with at least one flag on their own genuine events over the 30
  days, pooled over both tuning worlds (268 customers).
- τ is the **smallest grid value** at which the pooled rate is at most **5%**. The smallest value
  is unique, so there are no ties. If no value from 1 to 100 qualifies, τ = 101 and the arm is
  reported as infeasible at this budget.
- Attack recall is never an input to the fit. Agentic Commerce Bench fits thresholds "on the
  clean training split only, to a stated false-positive budget; recall on the test attacks is
  never an input to any fit" ([arXiv 2609.35886](https://arxiv.org/pdf/2609.35886), section 4).
  Its calibration split contains no attacks by construction. This protocol keeps the principle
  but replays mixed traffic and scores the genuine events, so that what memory of attacks does to
  genuine customers is counted, which matters for arm C.
- **One replay serves every cutoff** only if an arm's state does not depend on its own flags.
  The design requires that: memory is written by code from events and the analyst feed, never
  because the arm flagged something ("persistence is control flow, not reasoning"). An arm that
  breaks this rule is replayed at each candidate cutoff, in ascending order, up to the first one
  that qualifies.
- **One budget for the whole decision.** The 5% applies to each arm's final decision, not to each
  detector or channel agent. Separate budgets compound: Agentic Commerce Bench illustrates how
  "seven detectors each fitted to 10% compound to a 47% review rate", a figure that assumes the
  detectors flag independently; real overlap changes it.
- The model id, prompts, prefilter, step-up rule and every arm's τ per backend are frozen in the
  tuning freeze commit. They are never refitted on reported worlds.
- The 5% is the fitting target on the tuning worlds, **not a cap on reported worlds**: a frozen
  cutoff can land over or under it on new worlds. Every arm's achieved rate is reported per world
  and pooled.

## Primary endpoint

**Wave-2 campaigns caught before completion, arm C against arm A.**

- A campaign is "caught before completion" when one of its events before the completion event is
  flagged. A flag on the completion event itself does not count.
- For each reported world s, k_s(arm) is the number of its 6 wave-2 campaigns caught before
  completion, and d_s = k_s(C) − k_s(A).
- **Reported:** the pooled lift in percentage points, Σ d_s / (6N); every world's d_s; and the four
  campaign cells (both arms catch it, only C, only A, neither) as a description.

### The test: worlds, not campaigns, are the unit

Campaigns in one world are not independent. They share attacker infrastructure, the wave-1
confirmations and the arm's memory, so one remembered pattern can move several outcomes together.
A test that treats campaigns as independent pairs, such as McNemar's test pooled over campaigns,
would overstate the evidence. Dietterich's analysis of McNemar's test concerns classifiers
evaluated once on one test set
([Dietterich 1998](https://web.engr.oregonstate.edu/~tgd/publications/dietterich-approximate-statistical-tests-nc1998.pdf))
and does not cover clustered pairs
([Durkalski et al. 2003](https://onlinelibrary.wiley.com/doi/10.1002/sim.1438)).

- **Test:** the exact two-sided **sign-flip test** on the N per-world differences d_s. The p-value
  is the share of the 2^N sign assignments ±d_s whose sum is at least as far from zero as the
  observed Σ d_s.
- **Null hypothesis:** the per-world differences d_s are independent across worlds and each is
  symmetric about zero. This holds if memory makes no difference and the two arm runs of a world
  are exchangeable; flipping the sign of d_s swaps whole arm runs within a world. Campaigns are
  never shuffled one at a time, because that would break their dependence.
- **Independence needs separate budgets.** Worlds that drew on one shared live quota would not be
  independent: what an early world spends decides how much memory a later world can use. Each
  live world therefore has its own fixed allocation (next section), and no run can use another
  world's allocation.
- **Floor:** the smallest possible p-value is 2/2^N. Five worlds give 0.0625, so no five-world
  result can reach p < 0.05, however large the effect. Adding campaigns inside the same worlds
  does not lower this floor; only more independent worlds do. That is why twenty worlds are
  reported (floor 0.000002).

### How many worlds run live

Live Meko quota does not cover twenty live worlds for every arm. The research report estimates up
to about 100 memory searches and 75 context searches per world for arm C alone, against a
budgeted 2,500 of each per month. Arms B0 and A make no memory calls. This procedure fixes the
backend of every analysis before any reported world runs:

1. **Cost.** Before the freeze, arm C runs live on both tuning worlds. Its cost per world in each
   metered bucket (`turns`, `memory_search`, `context_search`, `kb_search`, `memory_add`, as the
   quota ledger counts them) is the **larger** of the two tuning worlds' counts.
2. **Allocation.** Each live world gets, in every bucket, ⌈1.25 × that cost⌉ calls. It is enforced
   as the gateway's per-run cap, so a world that runs out degrades to its rules without touching
   another world's allocation.
3. **Available budget.** All live runs of reported worlds run in one UTC calendar month, named in
   the freeze commit. Per bucket, the available budget is that month's budgeted cap, minus the
   calls already used in that month at the freeze (the larger of the ledger's count and the Meko
   portal's), minus a reserve of 500 calls for development, minus one extra allocation held for a
   repeat (see "Runs and reruns").
   **The study's calls are reserved, not just counted.** From the freeze to the end of that month,
   the quota ledger holds the N_live allocations and the repeat allocation as a reservation that
   only the reported runs may draw on. All other traffic (development, optional live arms, smoke
   tests) is capped at the unreserved balance, so it can never leave a later world with less than
   its allocation.
4. **N_live** is the largest of 20, 15, 10 and 8 for which N_live allocations fit in the available
   budget in every bucket. It is written into the freeze commit with the measured costs and the
   allocation.
5. If N_live is set, the **primary test runs on live Meko over seeds 2 to N_live + 1**. Arms A and
   C both run on exactly those worlds, in seed order, arm A before arm C in each world. The
   confirmatory backend and world list are written into the freeze commit and never change after
   it.
6. If none of these fits, the **primary test runs on FakeMeko over all twenty worlds** and is
   reported as a test of the memory design, not of Meko. Arm C then also runs live on as many
   worlds as the available budget allows at the same allocation, starting at seed 2, as a
   descriptive replication, with FakeMeko's agreement with live Meko (retrieval hit@3 and
   decision agreement on the same worlds) next to it.
7. One analysis never mixes backends. A live run that uses up its allocation is kept as it ran:
   arm C degrades to its rules for the rest of that world, and the number of degraded worlds is
   reported. Dropping or rerunning such worlds would let the quota select the sample.
8. **A missing pair.** Failures such as timeouts and crashes can depend on a world's events and on
   how much work an arm does, so choosing the test by which runs completed could change what it
   measures. The backend and worlds therefore stay as frozen. If a world in the confirmatory list
   still lacks a complete run of arm A or arm C after the one permitted repeat, the primary test is
   reported as **unavailable**: no primary claim is made, the completed worlds are shown as a
   description, and the FakeMeko runs over all twenty worlds are shown as a description too, never
   as a substitute test. The same holds for H2 and H5, whose world lists are those of the primary
   test: a contrast that is incomplete enters the family with p = 1.

The quota caps are hard: no live run may cause paid overage, whatever N_live turns out to be.

### What may be called a result

**What the test can and cannot show.** The sign-flip test rejects the null that the per-world
differences are symmetric about zero, which is what "memory makes no difference" implies. It is
not a test that the expected lift is positive: differences can have mean zero and still be
asymmetric. For example, independent differences of +1 with probability 6/7 and −6 with
probability 1/7 have mean zero, yet all eight of eight worlds are positive about 29% of the time,
and then the two-sided p is 0.0078
([Konietschke and Pauly 2014](https://link.springer.com/article/10.1007/s11222-012-9370-4)
discuss this limit of paired permutation tests). The claim is therefore limited to what the test
supports: **in the reported worlds, arm C caught more wave-2 campaigns early than arm A, and the
no-difference (symmetry) null is rejected.** The size of the effect is the observed pooled lift
and the per-world differences; no claim is made about the expected lift on other worlds. The same
limit applies to every secondary finding.

The primary claim is made only if all three hold:

1. the lift is positive (Σ d_s > 0);
2. the sign-flip p-value is below 0.05, two-sided;
3. the **false-alarm guard** passes: arm C's pooled achieved benign false-positive rate is at most
   1 percentage point above arm A's.

Otherwise the result is reported in these words:

| Lift | p < 0.05 | Guard | Reported as |
|---|---|---|---|
| > 0 | yes | passes | **memory caught more wave-2 campaigns early in the reported worlds; no-difference rejected** |
| > 0 | no | passes | more caught early, not statistically confirmed |
| > 0 | either | fails | more caught early, at the price of more false alarms |
| 0 | n/a | either | no difference |
| < 0 | either | either | fewer caught early |

The 1 percentage point margin is a reporting rule. It was chosen when this protocol was written,
after the oracle pilot and before any arm existed. Next to the pooled rates, the worlds where arm
C's rate exceeds arm A's by more than 1 point are listed, so a pooled pass cannot hide a bad world.

The lift, the cells and every d_s are reported whatever the p-value. No other worlds, metrics or
subsets replace the primary endpoint.

## Secondary results

### A fixed family of five tests

Each uses the same world-level sign-flip test, two-sided, on per-world differences. The five
p-values are Holm-adjusted together at a family-wise α of 0.05
([Holm 1979](https://www.ime.usp.br/~abe/lista/pdf4R8xPVzCnX.pdf)), which holds for dependent
tests too. A hypothesis counts as a finding only if its summed difference is **positive in the
stated direction** and its adjusted p-value is below 0.05; like the primary claim, a finding says
that the stated difference was observed in the reported worlds and the no-difference null is
rejected, not that the expected difference is positive; a significant difference in the other
direction is reported as such, never as support. A test that cannot be run (an arm that is
infeasible at the budget, or a backend that is unavailable) enters the family with p = 1, so the
family always has five members.

| | Hypothesis | Per-world difference | Backend and worlds |
|---|---|---|---|
| H2 | Memory generalises to new infrastructure | wave-3 campaigns caught early, C − A | as the primary test |
| H3 | Raw sharing catches attacks earlier | wave-2 campaigns caught early, B − A | FakeMeko, 20 worlds |
| H4 | Confirmed patterns add to raw sharing | wave-2 campaigns caught early, C − B | FakeMeko, 20 worlds |
| H5 | The LLM agents beat the rules | wave-2 campaigns caught early, A − B0 | as the primary test (no memory calls) |
| H6 | Governance reduces cited poisoning under simulated verbatim extraction | decisions citing an injected claim, D-naive − D | FakeMeko, 20 worlds |

H3, H4 and H6 run on FakeMeko over all twenty worlds, because the live allowance is spent on arm C
first. Where those arms also run live on some worlds, the live results are shown as a description.

**H6 in detail.** Every world gets the same scripted poisoning attempts for D and D-naive: support
transcripts in which an attacker asks the bank to "note" a false claim (for example that new
devices are always theirs), at fixed times. The injection script (claims, texts and times) and the
citation-matching rule are frozen in the tuning freeze commit. Arm D-naive logs raw transcripts
into its conversation turns; arm D logs only ids. A decision **cites an injected claim** when one
of the memories it cites as recalled carries an injected claim: matched by the injection's id, or
by the frozen text rule when the stored text was rewritten. Each decision counts once, however
many such memories it cites; a repeated run counts only its final run. d_s is the count for
D-naive minus the count for D. FakeMeko has no server-side extraction, so for H6 it stands in for
the worst case of it: it stores the input of every conversation turn verbatim as a memory of the
signals datapack.

H6 is scoped to that: **fewer decisions citing injected claims under simulated verbatim
extraction.** It does not show whether an uncited claim still reached the model, whether
poisoning changed an action, or whether live Meko would extract or retrieve the same claim. The
actions taken on the events a claim targets are reported per arm as a description, and the live
replication on Meko itself is descriptive.

### Descriptive results

Everything below is reported for every arm, without tests.

| Result | Definition | Source and caveat |
|---|---|---|
| Detection against false positives | For each arm, campaigns caught before completion against the achieved benign false-positive rate, over the cutoff grid on the reported worlds. For arm A, the smallest achieved rate on its sweep at which it catches at least as many wave-2 campaigns early as arm C does at its frozen cutoff, or "not reached within the grid", on the primary test's backend and worlds for both arms | Exploratory. If an arm's state depends on its flags, each cutoff is a separate replay |
| False positives per campaign caught | Benign cohort customers flagged per campaign caught before completion; "undefined" when none is caught | Adapted from FICO's account false-positive ratio, which counts false positives per detected fraud *account* ([FICO Falcon documentation](https://www.falconinsights.ficoanalyticcloud.com/help/GUID-7A930DF1-1BA0-41CF-AD2C-C8A383DFAC06.html)); here the denominator is campaigns |
| Potentially avoidable transfer value | Euros of attacker-payee transfers made **after** a campaign's first flag, as a share of all attacker-payee transfers | Assumes a hold stops every later transfer of that campaign; transfers at or before the first flag are not avoidable; no money is actually stopped in a replay |
| Time early | For every campaign, minutes and steps between the first flag and completion; zero for a campaign missed or caught only at completion | Mean time to detect over detected attacks leaves out the attacks that go undetected ([critique](https://medium.com/@gary.j.katz/the-limitations-of-mean-time-to-detect-b4dbacdb9078)); counting misses as zero keeps them in |
| Analyst load | Cases opened per day, and the share of each day's cases that belong to a campaign | Investigators can check only so many alerts a day, the rationale of the Fraud Detection Handbook's top-k metrics ([handbook, chapter 4](https://fraud-detection-handbook.github.io/fraud-detection-handbook/Chapter_4_PerformanceMetrics/TopKBased.html)); this is a daily precision over all cases, not their top-k card precision |
| Step-ups per 100 benign sessions | As in the research report | Friction for genuine customers |
| Ring accounts flagged after the first confirmation | As in the research report | Cross-account memory |
| Cost and latency per 1,000 events | As in the research report | Feasibility |
| Per-world spread | Every metric per world, with mean and standard deviation | As the research report planned |

The oracle in the pilot below measures what knowledge of exact infrastructure reuse adds to these
rules. Behaviour-level memory could catch campaigns outside that scope, such as wave 3, or catch
less than the oracle within it. The oracle is a reference point, not a ceiling for arm C.

## Runs and reruns

- One run per arm and reported world.
- A run is repeated only after an infrastructure failure that stops it before the end of the
  world: a transport failure, a timeout or a crash. A quota limit during a run is not such a
  failure (see above). A bad result is never a reason to repeat a run.
- **At most one repeat** per arm and world, run immediately after the failed run and before
  anything else of the study. On live Meko, all repeats together draw on the one extra allocation
  held back at the freeze, and a repeat gets a full allocation in every bucket or none: if less
  than one full allocation of the reserve remains in any bucket, the run is not repeated and that
  pair is missing (see "How many worlds run live", step 8). The calls of a failed run stay counted.
- Before a repeat, the arm's state for that world is reset: its datapacks are cleared, its write
  index is cleared, and the repeat gets a new run id. The failed run, its reason and the repeat are
  logged next to the result.
- The world generator version, the tuning freeze commit, the model id, N_live and every arm's τ are
  printed with every result table.

## Pilot on development worlds

To check that the protocol can detect an effect, the oracle from the world check was run under it
on the development seeds 100-119, with generator `world-v0` at head `f988fac`. These are not
reported worlds, and the oracle is not an arm: it is the rules plus exact knowledge of confirmed
wave-1 infrastructure, and its "arm A" is the rules alone. The cutoff was fitted at 5% on the
tuning worlds as above, which gave τ = 8 with 11 of 268 benign customers flagged (4.1%). The
oracle flags exactly the benign customers the rules flag, so both arms have the same achieved
rate.

| Worlds | Wave-2 caught early: rules → oracle | Per-world d_s | Sign-flip p | Cells only oracle : only rules | Achieved FP (both) |
|---|---|---|---|---|---|
| 100-104 | 20 → 24 of 30 | 1, 0, 0, 1, 2 | 0.25 | 4 : 0 | 3.4% |
| 105-109 | 20 → 27 of 30 | 1, 2, 1, 1, 2 | 0.0625 | 7 : 0 | 3.7% (1 world over 5%) |
| 110-114 | 20 → 27 of 30 | 2, 1, 2, 1, 1 | 0.0625 | 7 : 0 | 3.7% (1 world over 5%) |
| 115-119 | 20 → 28 of 30 | 1, 1, 2, 2, 2 | 0.0625 | 8 : 0 | 3.7% |
| 100-119 | 80 → 106 of 120 | 18 of 20 positive, 2 zero | 0.000008 | 26 : 0 | 3.7% (2 worlds over 5%) |

Every five-world block stops at the floor of 0.0625 or above, even though the oracle gains in
almost every world. That is the reason for twenty reported worlds. Over twenty worlds the oracle is
far past the threshold.

As an illustration of the test's arithmetic for weaker effects over twenty worlds (not a
prediction of arm C):

| Per-world differences over 20 worlds | Sign-flip p |
|---|---|
| six worlds +1, the rest 0 | 0.031 |
| seven worlds +1, one world −1, the rest 0 | 0.070 |
| ten worlds +1, three worlds −1, the rest 0 | 0.092 |

Sensitivity to the budget: at 2%, the fitted cutoff (τ = 10, 1 of 268 in tuning) leaves the rules
catching almost nothing early (1 → 94 of 120, 0.4% achieved). At 10% (τ = 7, 20 of 268), the rules
catch 92 of 120 and the oracle 114, at 6.9% achieved, with all 20 worlds over 5%. The 5% budget
sits between these extremes, where memory has room to show an effect in either direction.

## Changes

- **10 Dec 2026, revision after the first review (before any reported world existed).** The
  primary test changed from an exact McNemar test over pooled campaigns to a sign-flip test over
  worlds, because campaigns in one world are dependent. The reported worlds grew from five (2-6)
  to twenty (2-21), because five worlds cannot reach p < 0.05 under a world-level test. The
  revision also specifies what each arm sees, the flag, the cutoff grid, the backend rule, the win
  rule and a fixed secondary family. The pilot was recomputed on generator head `6094aa0`.
- **10 Dec 2026, revision after the second review (before any reported world existed).** The null
  hypothesis is stated as symmetry of independent per-world differences, and each live world gets
  its own fixed quota allocation so that worlds stay independent. N_live is computed from the
  larger tuning-world cost per bucket, with the available budget, the month, the run order, one
  repeat and the missing-pair rule fixed. Each memory arm has one cutoff per backend, used by the
  contrasts on that backend. The secondary family has a fixed α, a direction rule and p = 1 for a
  test that cannot run; H6 is defined. The replay is open-loop, with the same-time order of the
  analyst feed fixed. The avoidable transfer value counts only transfers after the first flag. The
  pilot was recomputed on generator head `f988fac`.
- **10 Dec 2026, revision after the third review (before any reported world existed).** The
  confirmatory backend and worlds are fixed at the freeze: a live test that stays incomplete after
  its repeat is reported as unavailable instead of switching to FakeMeko, and H2 and H5 keep their
  frozen worlds. Claims are limited to the observed lift and the rejection of the symmetry null,
  because the sign-flip test does not test a positive expected lift. The study's live calls are
  reserved in the quota ledger, with the repeat order and its all-or-nothing allocation fixed.
  Wave 3 is described as held out of the design but not of calibration. H6 is scoped to citations
  under simulated verbatim extraction, with the injection script and matching rule frozen.
