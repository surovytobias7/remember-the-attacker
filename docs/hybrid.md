# A decision floor for memory-assisted detection

This is the first offline v2 experiment. A decides independently, without memory. The hybrid
keeps A's action on every event with one exception. If A requests a step-up, C blocks and C's
case update at that event records a verified pattern, the hybrid requests a hold. A hold allows
review. Memory alone cannot turn an allow into a hold or initiate a block. A pattern may have
been verified earlier in that case. Standing scores without a case update cannot escalate A.

This preserves every early hold and block from the **same A decisions**. It cannot guarantee the
outcome of a separate model run, limit false positives or preserve every catch from C.

## Reproduce the comparison

From a checkout with the tuning-freeze tag and the saved [reported runs](reported-runs.md), run

```sh
uv run rta hybrid --runs data/generated/reported
```

The command reads the A and C runs selected by the frozen evaluator, including any eligible
repeat. It pairs decisions by world and event, cross-checks C's trace against the selected run
and checks that pattern evidence appears in C's decision. Use trusted local outputs. The
summary authenticates neither the trace nor its claims about pattern verification. The command
prints JSON and never starts a replay, fits a cutoff, writes a run or calls Claude or Meko.
Only scoring sees the labels. The frozen detector, study and January replication stay unchanged.

## Exploratory results on previously inspected data

FakeMeko, 20 worlds (3–22), `claude-opus-5-5`, CLI 2.1.346, generator world-v1.1,
freeze `bebcd298d20bcd1dcb9b6a0eddf343397ceef897`, N_live 0. Frozen cutoffs
B0 72, A 88, B 88, C 89, D 89 and D-naive 89. The hybrid has no additional cutoff.

| Policy | Wave 1 early / 100 | Wave 2 early / 120 | Wave 3 early / 100 | Benign customers flagged / 2,680 |
|---|---:|---:|---:|---:|
| A | 42 | 75 | 10 | 126 |
| C | 47 | 108 | 2 | 125 |
| Hybrid | 51 | 108 | 10 | 136 |

The hybrid exceeds the pooled 5% target by two customers. Equal counts can cover different
campaigns. These are descriptive results only. The policy was designed after looking at these
worlds. Wave 3 changes both playbooks and infrastructure. It is not a strict holdout. Tuning-world
campaigns were examined, development drafts printed aggregates, a stress world counted attack
calls across all waves and tuning replay traces included wave 3 in playbook counts
([H2 disclosures](evaluation-protocol.md#secondary-results)). The frozen H2 comparison
of C against A did not establish a difference after Holm adjustment (p = 0.0645).

## Next experiments, in order

Point 1 became the [v2 plan](v2-protocol.md). It stopped at its calibration on 24 December 2026, over the benign
budget by one customer ([result](v2-calibration.md#the-result)), so no v2 test world was opened. The list is kept
as it was written.

1. Write a separate v2 protocol before generating new data. Reserve disjoint calibration and
   evaluation worlds with new scenarios. Exclude all v1 data from v2 fitting and confirmation.
   Freeze the candidate and the evaluation rules before opening the new evaluation labels.
2. Build customer baselines from prior trusted events only. Test cold starts, delayed feedback
   and attempts to contaminate history. Compare each feature against the decision floor alone.
3. Score unusual sequences and timing locally. Reassess a step-up only on new evidence. Never
   infer a failed challenge from the absence of an outcome. Keep raw claims out of trusted memory.
4. Test promotion of analyst-confirmed incidents into reusable patterns. Measure poisoning
   resistance, cost and latency, including the cost of obtaining both decision streams.
5. On fresh paired worlds report early catches by wave, losses relative to A, uncertainty and
   false positives on the combined decision. Require zero downgraded A actions and at most 5%
   pooled benign flags. Aim for 90% on repeated and 30% on novel campaigns. Keep v2 offline
   until validated, and report any live replication separately.
