# Evaluation protocol

This document fixes how the headline results are computed **before** they exist. It was written
on 10 Dec 2026, before the tuning freeze commit and before the reported seeds 2-6 have been
generated. The version at the tuning freeze commit is binding. Any later change is listed under
[Changes](#changes) with its reason, and the results are then reported under both versions.

The arms (B0, A, B, C, D, D-naive) and the list of metrics come from the
[research report](research/reports/Meko%20výskum%20Remember%20the%20Attacker.md), section
"Evaluation compares five arms". This protocol adds what that list leaves open: one primary
endpoint, how each arm's operating point is set, the statistical test, and what is reported
next to it.

## Why the protocol looks like this

The world's oracle check (see `docs/world.md` on the world-generator branch, PR #12) showed two
problems with the first metric design. Both shaped this protocol, and the protocol was written
after seeing them:

1. **A relative lift hits a ceiling.** "At least 40% more campaigns caught" cannot be reached
   when the baseline already catches most campaigns. A paired count of campaigns one arm catches
   and the other misses has no ceiling.
2. **Calibrating on a short slice of each world is coarse.** Fitting each seed's threshold on
   the 12 days before wave 2 left some seeds far over budget. A deployed detector is set on past
   traffic and then runs with that setting. Agentic Commerce Bench works the same way: thresholds are
   "fitted on the clean training split only, to a stated false-positive budget; recall on the
   test attacks is never an input to any fit"
   ([arXiv 2609.35886](https://arxiv.org/pdf/2609.35886), section 4).

The choices below come from the literature cited with each one, not from which choice makes a
particular arm look good. The oracle numbers in [Pilot](#pilot-on-development-seeds) were run
after the design (frozen threshold, paired test) was chosen, to check that it can detect an
effect of the expected size. They did not change the design.

## Operating point: fitted on genuine traffic, then frozen

- Each arm has **one final decision** (flag or not, per event), and the false-positive budget
  applies to that decision as a whole. It is not applied per detector or per channel agent,
  because separate budgets compound: "seven detectors each fitted to 10% compound to a 47% review
  rate" ([arXiv 2609.35886](https://arxiv.org/pdf/2609.35886), section 4).
- The budget is **5% of the benign cohort over 30 days**: at most 5% of customers who are never
  campaign victims may have a flag on their own genuine activity. This is the same budget as in
  the oracle check, kept unchanged.
- Each arm's decision threshold (a score cutoff, or the equivalent knob of an LLM arm) is the
  **lowest value at which that arm flags at most 5% of the pooled benign cohort of the tuning
  seeds 0 and 1**, run over the whole 30 days. Attack events are removed from the fit, and attack
  recall is never an input to it.
- The thresholds are frozen with the prompts at the tuning freeze commit. They are never refitted
  on the reported seeds.
- For each reported seed, and pooled, the **achieved** benign false-positive rate of every arm is
  reported next to the nominal 5%. A frozen threshold can land over or under budget on new seeds,
  and the reader sees which it did.

## Primary endpoint

**Wave-2 campaigns caught before completion, arm C against arm A, pooled over the reported seeds
2-6.**

- "Caught before completion" is unchanged from the world's definition. A campaign counts when
  one of its events before the completion event is flagged; a flag on the completion event
  itself does not count.
- Wave 2 has 6 campaigns per seed, so the pooled set is 30 campaigns.
- The comparison is **paired**: both arms see the same campaigns. Each campaign falls in one of
  four cells: both catch it early, only C, only A, or neither.
- **Reported:** the four cells, the net difference (only C minus only A), and the **exact
  two-sided McNemar test** on the discordant pairs. That is a binomial test with p = 1/2 on the
  pairs only one arm catches.
- **Why McNemar.** Dietterich compared tests for two classifiers that are evaluated once on the
  same test set. For an algorithm that "can be executed only once", McNemar's test "is the only
  test with acceptable Type I error", and the paper notes that exact versions exist for small
  samples ([Dietterich 1998](https://web.engr.oregonstate.edu/~tgd/publications/dietterich-approximate-statistical-tests-nc1998.pdf)).
  A live run per arm and seed is effectively a single execution, because Meko quota rules out
  repeats.
- **False-alarm guard:** the primary result is reported as a win only if arm C's pooled achieved
  false-positive rate is at most 1 percentage point above arm A's. Otherwise it is reported as
  "caught more, at the price of more false alarms", with both rates shown.
- Significance level 0.05, two-sided. With 30 campaigns this needs a large effect:

| Campaigns only A catches | Campaigns only C must catch (p < 0.05) |
|---|---|
| 0 | 6 or more (p = 0.031) |
| 1 | 8 or more (p = 0.039) |
| 2 | 10 or more (p = 0.039) |
| 3 | 12 or more (p = 0.035) |

The effect size and the four cells are reported whatever the p-value. A non-significant
difference is reported as such: no other seeds, metrics or subsets are substituted for the
primary endpoint.

## Secondary results

All of these are reported for every arm. Comparisons between arms use the exact McNemar test
where they are paired campaign outcomes. The p-values are Holm-adjusted across the comparisons in
this list, and none is called a finding unless it survives that adjustment.

| Result | Definition | Why |
|---|---|---|
| Wave-3 campaigns caught before completion, C vs A | As the primary endpoint, on the held-out wave 3 (25 campaigns over seeds 2-6) | Does remembering behaviour generalise to new infrastructure? |
| Other arm pairs on wave 2 | B vs A (raw sharing), C vs B (patterns beyond raw sharing), A vs B0 (is the LLM worth it) | Which part of the system produces the effect |
| Detection at the matched false-positive rate | For each arm, campaigns caught before completion against the benign false-positive rate over a sweep of thresholds; for arm A, the rate it needs to catch as many as arm C does at its frozen point | The fraud industry's view of the same trade-off: FICO reports "the percentage of fraud accounts detected at a particular account false positive ratio" ([FICO](https://www.fico.com/blogs/defining-what-makes-good-model)) |
| Account false-positive ratio | Benign customers flagged per campaign caught before completion | FICO's AFPR, for example 10:1 |
| Euros protected | Transfers to attacker payees in campaigns caught before completion, as a share of all such transfers | The fraud industry's "value detection rate"; a caught lockout campaign protects the money that would have followed |
| Time early | For every campaign: minutes and steps between the first flag and completion; zero for a campaign that was missed or only caught at completion | Mean time to detect leaves out the attacks that succeed ([critique](https://medium.com/@gary.j.katz/the-limitations-of-mean-time-to-detect-b4dbacdb9078)). Counting misses as zero keeps them in |
| Analyst load | Cases opened per day, and the share of each day's cases that belong to a campaign | Investigators can only check so many alerts a day. The Fraud Detection Handbook builds its card precision top-k metric on that limit ([handbook, chapter 4](https://fraud-detection-handbook.github.io/fraud-detection-handbook/Chapter_4_PerformanceMetrics/TopKBased.html)) |
| Step-ups per 100 benign sessions | As in the research report | Friction for genuine customers |
| Ring accounts flagged after the first confirmation | As in the research report | Cross-account memory |
| Poisoned claims reaching a decision, D vs D-naive | As in the research report | Governance of shared memory |
| Cost and latency per 1,000 events | As in the research report | Feasibility |

Per-seed results are also shown as mean ± standard deviation, as the research report planned.
With 6 wave-2 campaigns per seed, these spreads are wide. The paired pooled test above is the
primary result.

## Runs and reruns

- One live run per arm and reported seed. A run is repeated only after an infrastructure failure
  (a Meko error, a timeout, or the quota cap stopping the run). The repeat and its reason are
  logged next to the result. A bad result is never a reason to repeat a run.
- If the live allowance cannot cover all five reported seeds, the seeds completed live are
  reported as live. The rest run on FakeMeko and are labelled as such, and the FakeMeko
  calibration against live Meko is shown next to them.
- The world generator version, the tuning freeze commit and the frozen thresholds are printed
  with every result table.

## Pilot on development seeds

To check that the protocol can see an effect, the oracle from the world check was run under it on
the development seeds 100-119. These are not reported seeds. The oracle is the rules arm plus
exact knowledge of confirmed wave-1 infrastructure, so it is an upper bound on what memory of
confirmed attackers can add, not a result of any arm. The threshold was fitted on genuine traffic
of seeds 0 and 1 at 5%. That gave threshold 8, flagging 6 of 268 benign customers (2.2%).

| Seeds | Wave-2 caught early: rules → oracle | Only oracle : only rules | Exact McNemar p | Achieved FP (both arms) |
|---|---|---|---|---|
| 100-104 | 20 → 27 of 30 | 7 : 0 | 0.016 | 1.5% |
| 105-109 | 20 → 28 of 30 | 8 : 0 | 0.008 | 2.8% |
| 110-114 | 20 → 28 of 30 | 8 : 0 | 0.008 | 1.6% |
| 115-119 | 21 → 27 of 30 | 6 : 0 | 0.031 | 2.7% |
| 100-119 | 81 → 110 of 120 | 29 : 0 | < 0.001 | 2.2% (no seed over budget) |

Each block of five seeds, the size of the reported set, reaches significance with the oracle, but
only just. A real memory arm that recovers about half of what the oracle shows would not reach
significance on 30 campaigns. The protocol accepts that risk rather than adding seeds or campaigns
after results are known. Whether to add wave-2 campaigns per seed before the tuning freeze is an
open design question: it would increase the statistical power, and it would use more Meko quota.

At a 2% budget the fitted threshold (9) lets the rules catch almost nothing early (22 of 120),
and at 10% (threshold 6) the rules already catch 108 of 120. The 5% budget sits between these
extremes, where memory has room to show an effect in either direction.

## Changes

None yet.
