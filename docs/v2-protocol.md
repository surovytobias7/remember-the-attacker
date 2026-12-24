# V2 evaluation plan and customer profiles

## Scope and separation

The [frozen study](evaluation-protocol.md), its tag, reported worlds, thresholds and live
replication stay unchanged. The [hybrid](hybrid.md) exceeded its pooled target by two customers.
That observation motivates this candidate. Any measurement on saved v1 decisions is a retrospective
diagnostic. Do not select thresholds on those worlds or use them to confirm v2.

Before generating fresh data, reserve **v2/cal/01–08** for calibration and **v2/test/01–20**
for one paired evaluation. These are new scenario identifiers for a separate generator version,
never aliases for v1 seeds. When this plan was written, the generator, world manifest and evaluation
launcher were future work. The generator and manifests now exist ([v2 worlds](v2-worlds.md)); the test-world
launcher was not built, since the plan stopped at step 1. Do not unlock or repurpose any v1 seed. Before calibration, commit the generator version,
disjoint scenario manifests and a check for overlaps, including the novel playbook families.
Each world has its own accounts, memory and timeline. Wave 1 supplies delayed attack confirmations,
wave 2 repeats behaviour and wave 3 uses unseen behaviour and fresh infrastructure. Include genuine
lookalikes, travel, shared devices and new customers. Keep novel test families out of calibration,
prompts and rules. Restrict labels to scoring and the established delayed analyst feed.

## Candidate fixed before the diagnostic

Start from [the hybrid action](hybrid.md). Retain A on every event unless the hybrid would
raise A's step-up to a hold. Permit that change only with two distinct deviations from two
distinct channels for that account in the inclusive preceding 48 hours, including this event.
Process equal timestamps in event ID order. Evidence may come from separate sessions. This
tests whether cross-channel corroboration can screen out incidental memory matches.

- Compare a device fingerprint against registered devices on successful logins and device events.
- Compare country with home on those same events, excluding VPN locations.
- Compare payee against existing recipients on payee additions and transfers.
- Compare caller hash with registered phone on support calls.

The trusted source is the snapshot taken before the first event. A missing value or empty
reference list supplies no deviation. Failed logins, free text, decisions, delayed attack
confirmations and repeated observations never enrol a device or payee. No source currently
confirms legitimate changes. A future refresh requires authenticated feedback effective only
after receipt. The recent window stores the last evidence per category and channel, separate
from the snapshot. Its contents cannot independently trigger a hold.

## Evaluation and release gates

1. Run A (no memory) and C (patterns) once per world on identical events. Derive hybrid and
   profiled actions from those same decisions. Use FakeMeko and a pinned model. Keep the v1
   action order and definition of capture strictly before completion. Fit A and C separately
   using only the eight calibration worlds and the smallest allowed cutoff meeting the pooled
   5% benign budget. Check the combined action on calibration. If it exceeds budget, stop
   before test generation and record failure. No fallback to a different candidate.
   **Done on 24 December 2026: it exceeded the budget by one customer (54 flagged, 53.6 allowed), so the
   plan stopped here** ([result](v2-calibration.md#the-result)). Steps 2 to 4 were not run.
2. Before opening test worlds, freeze code, model, prompts, manifest, cutoffs and policy in a
   separate v2 record. Do not run if any differs. Reuse no v1 decisions, fitted values or caches.
   Report missing worlds and stop on incomplete pairs. No selective retries or post-test tuning.
3. Primary comparison is profiled versus hybrid benign customers flagged per never-victim
   customer on genuine activity. Count each customer once per world. Report pooled counts,
   rates and paired per-world differences. For uncertainty resample 20 whole world pairs with
   replacement 10,000 times (seed 20261219), recompute the pooled difference (profiled minus hybrid) and report
   its 2.5th and 97.5th percentiles. Claim a reduction only if the upper bound is below zero.
4. Report each policy's early catches per wave, paired gains and losses versus A and hybrid,
   every downgrade versus A, per-world overages, step-ups, cost and latency. Reject promotion
   above 5% pooled false positives, on any A downgrade, below 90% early capture in wave 2 or
   below 30% in wave 3. Report failure even if another metric improved. Retest memory poisoning
   separately before live use. Report any live study separately.

## Retrospective diagnostic on the existing v1 runs

Run `uv run rta hybrid --profiles --runs data/generated/reported` with the trusted outputs and
tag described in [Hybrid](hybrid.md). The default command still reports just A, C and hybrid.
The primary candidate above is `profiled`. After seeing its unchanged aggregate counts we
added two exploratory comparisons. `indicator_only` requires the hybrid escalation to cite an
exact confirmed indicator in the current C update, possibly retained from earlier in the case.
`profiled_indicator` requires that plus the profile gate. Both preserve every A hold and block.
These two comparisons are outside the planned primary test.

FakeMeko, worlds 3–22, world-v1.1, freeze `bebcd298d20bcd1dcb9b6a0eddf343397ceef897`,
model `claude-opus-5-5`, CLI 2.1.346, N_live 0. Frozen cutoffs B0 72, A 88, B 88, C 89,
D 89 and D-naive 89. No extra score cutoff. The [wave 3 limitations](hybrid.md#exploratory-results-on-previously-inspected-data)
apply to every row.

| Policy | First / 100 | Repeated / 120 | Novel / 100 | Benign customers flagged / 2,680 |
|---|---:|---:|---:|---:|
| A | 42 | 75 | 10 | 126 |
| C | 47 | 108 | 2 | 125 |
| hybrid | 51 | 108 | 10 | 136 |
| profiled | 51 | 108 | 10 | 136 |
| indicator_only | 51 | 105 | 10 | 126 |
| profiled_indicator | 51 | 105 | 10 | 126 |

The profile gate produced no change in these totals. Requiring an exact indicator reduced
false positives by ten customers at the cost of three early captures in wave 2.
No candidate meets all targets here. Leave all variants offline.
