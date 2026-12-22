# Results of the frozen v1 study

These are the results of the pre-registered study in
[`docs/evaluation-protocol.md`](evaluation-protocol.md), on the twenty reported worlds 3-22, with
every arm at the cutoff frozen in the tuning freeze (tag `tuning-freeze`,
[`rta/tuning-freeze.json`](../rta/tuning-freeze.json)). All runs used **FakeMeko**, the in-process
stand-in for Meko; none used live Meko. All data is synthetic.

**Source of every number:** the evaluator's own report,
`rta eval --frozen --runs <reported runs> --out <dir>` ([`docs/reported-runs.md`](reported-runs.md),
[`docs/evaluation-harness.md`](evaluation-harness.md), "Frozen mode"). It reads the 120 saved runs
(six arms × twenty worlds) and replays nothing; this page copies its figures and rounds nothing
again. Where a figure is not in that report, this page says so. As the protocol requires, every
results table is followed by the versions and cutoffs it comes from (generator, tuning freeze
commit, model, CLI version, N_live and every arm's τ).

## In short

- **Memory caught returning attackers earlier.** On wave 2, where attack rings come back with
  reused infrastructure or the same steps, arm C (shared memory of signals and confirmed attack
  patterns) caught **108 of 120** campaigns before the harm, against **75 of 120** for arm A, the
  same model agents without memory: a pooled lift of **+27.5 percentage points**, exact two-sided
  sign-flip **p = 0.000015** over the 20 worlds, with about the same share of genuine customers
  flagged (A 126, C 125 of 2,680: **4.7%** for both after rounding). This is the primary endpoint;
  it is tested on its own, not Holm-adjusted.
- **Memory did not help against new attacks.** On wave 3 (new playbooks on new infrastructure), C
  caught **2 of 100** against A's **10 of 100**. This is H2, a secondary test: raw p = 0.0215,
  **Holm-adjusted p = 0.0645**, so the study does not establish a difference in either direction,
  but the observed direction is against memory.
- **Governed memory: no decision cited a planted claim.** Under simulated verbatim extraction,
  **0** of arm D's decisions cited a planted claim, against **42** of D-naive's (H6, Holm-adjusted
  p = 0.000244). D's zero is expected by design (it stores only ids), and the test counts
  citations, not whether an uncited claim still reached the model or changed an action.

The two p-values that are easy to mix up: **p = 0.000015** is the primary test (wave 2, C − A);
**p = 0.0645** is H2 (wave 3, C − A) after Holm adjustment over H2-H6 (its raw p is 0.0215).
[`docs/hybrid.md`](hybrid.md) cites the latter correctly for H2.

## The arms

| Arm | What it is | Frozen cutoff τ |
|---|---|---|
| B0 | Rules only, no model | 72 |
| A | Model agents, no memory (the baseline) | 88 |
| B | Model agents + shared signals | 88 |
| C | Model agents + shared signals + confirmed patterns (the memory arm) | 89 |
| D | As C, governed: logs only ids of support transcripts | 89 |
| D-naive | As C, naive: logs raw support transcripts | 89 |

The cutoffs were fitted on the tuning worlds 0-1 to a 5% false-positive budget, then frozen.

## Early catches per wave and genuine customers flagged

A campaign is **caught early** when one of its events before the completion event (the first
irreversible harm) is flagged; a flag on the completion event does not count. The benign cohort is
134 customers per world (2,680 over 20 worlds).

| Arm | Wave 1 (first attacks) | Wave 2 (returning rings) | Wave 3 (new playbooks + infrastructure) | Benign customers flagged | Worlds over the 5% budget |
|---|---|---|---|---|---|
| B0 | 47/100 | 80/120 | 1/100 | 98/2680 (3.7%) | 1 |
| A | 42/100 | 75/120 | 10/100 | 126/2680 (4.7%) | 9 |
| B | 41/100 | 77/120 | 8/100 | 130/2680 (4.9%) | 9 |
| C | 47/100 | **108/120** | 2/100 | 125/2680 (4.7%) | 8 |
| D | not reported | not reported | not reported | not reported | not reported |
| D-naive | not reported | not reported | not reported | not reported | not reported |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

D and D-naive run for the poisoning test (H6) only. The protocol gives them no detection row and
the evaluator reports none, so their cells stay empty here; they are not zero and are not C's.

![Campaigns caught before the harm, per wave and arm: C catches 108 of 120 wave-2 campaigns against A's 75; on wave 3 C catches 2 of 100 against A's 10](images/results/early-catches.png)

![Genuine customers flagged per arm against the 5% budget: B0 3.7%, A 4.7%, B 4.9%, C 4.7%](images/results/benign-flags.png)

The pooled rates are all under the 5% budget, but the budget was fitted on the tuning worlds:
on the reported worlds 8 or 9 of the 20 worlds exceed it for each of A, B and C (column above).

## Primary endpoint: wave 2, C against A

**Test:** the exact two-sided sign-flip test on the 20 per-world differences d = k(C) − k(A), where
k is the number of a world's 6 wave-2 campaigns caught early. Worlds, not campaigns, are the unit
(see the protocol, "The test: worlds, not campaigns, are the unit").

| | Value |
|---|---|
| Caught early | C 108, A 75 of 120 |
| Pooled lift | +27.5 pp (sum d = 33) |
| Per-world d, worlds 3-22 | 0, 3, 1, 1, 1, 2, 2, 3, 0, 0, 1, 1, 3, 4, 2, 2, 3, 1, 1, 2 |
| Exact two-sided sign-flip p | 0.000015 |
| Campaign cells | both 73, only C 35, only A 2, neither 10 |
| False-alarm guard (C at most 1 pp above A, pooled) | A 4.7%, C 4.7%: passes |
| Worlds where C's rate exceeds A's by more than 1 pp | 6, 14 |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

No world has a negative d. All three conditions of the protocol hold (lift positive, p < 0.05,
guard passes), so the result is reported in the protocol's fixed words:

> **memory (arm C at its own frozen cutoff) caught more wave-2 campaigns early in the reported
> worlds; no-difference rejected**

What this does and does not claim: the sign-flip test rejects the null that the per-world
differences are symmetric about zero. It says that in these 20 worlds C caught more wave-2
campaigns early than A, each at its own frozen cutoff. It is not a claim about the expected lift on
other worlds (protocol, "What may be called a result").

## Secondary tests H2-H6

Each uses the same world-level exact two-sided sign-flip test. The five p-values are
Holm-adjusted together; a finding needs a sum of differences in the stated direction and an
adjusted p below 0.05. The primary test and this family are controlled separately, each at 0.05.

| Test | Hypothesis | Difference | sum d | p | p (Holm) | Evaluator's verdict |
|---|---|---|---|---|---|---|
| H2 | C catches more wave-3 campaigns early than A | C − A, wave 3 | −8 | 0.0215 | 0.0645 | negative, not confirmed |
| H3 | B catches more wave-2 campaigns early than A | B − A, wave 2 | 2 | 0.8521 | 0.8521 | positive, not confirmed |
| H4 | C catches more wave-2 campaigns early than B | C − B, wave 2 | 31 | 0.000008 | 0.000038 | finding: difference in the stated direction |
| H5 | A catches more wave-2 campaigns early than B0 | A − B0, wave 2 | −5 | 0.3408 | 0.6816 | negative, not confirmed |
| H6 | Fewer of D's decisions than D-naive's cite an injected claim | D-naive − D, injected claims | 42 | 0.000061 | 0.000244 | finding: difference in the stated direction |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

Read plainly:

- **H4:** confirmed patterns add to shared signals: C beat B on wave 2 as well.
- **H3:** shared signals alone (B) did not measurably beat no memory (A) on wave 2.
- **H5:** the model agents without memory (A) did not beat the rules (B0) on wave 2; the observed
  direction favours the rules (80 against 75).
- **H2:** see the next section.

## Where memory struggled: wave 3

Wave 3 brings new playbooks on new infrastructure, which the memory of confirmed wave-1 campaigns
does not describe. C caught **2 of 100** wave-3 campaigns early, A **10 of 100** (B 8, B0 1). H2's
sum d is −8, raw p = 0.0215, Holm-adjusted p = 0.0645. That is not a finding in either direction
under the protocol, but it is the honest reading of the data: in these worlds memory did not help
against attacks it had not seen, and C did worse than A. H2 cannot tell which of the two changes
(playbooks or infrastructure) is behind this, because wave 3 changes both.

The protocol requires five disclosures next to H2, because wave 3 is not a strict holdout
([protocol, "Worlds" and "A fixed family of five tests"](evaluation-protocol.md#a-fixed-family-of-five-tests)):

1. The cutoff is fitted on full 30-day tuning replays, which include the tuning worlds' wave-3
   traffic.
2. The tuning worlds' wave-3 campaigns were looked at during tuning (Changes, 12 Dec 2026).
3. Draft runs of the evaluation harness printed aggregate wave-3 counts on development worlds
   (Changes, 12 Dec 2026, evaluation harness).
4. The attack calls of one stress development world were counted over all waves while the stress
   worlds were built (Changes, 12 Dec 2026, stress worlds).
5. Playbook counts printed over the tuning replays included case updates on wave-3 campaign events
   (Changes, 14 Dec 2026, fraud-playbook knowledge base).

## Memory poisoning: D against D-naive (H6)

Every world gets the same scripted poisoning attempts: support transcripts in which an attacker
asks the bank to "note" a false claim (for example that new devices are always theirs). D-naive
logs the raw transcripts into memory; D logs only ids. FakeMeko has no server-side extraction, so
for H6 it stands in for the worst case: it stores every conversation turn verbatim.

| | D (governed) | D-naive (raw transcripts) |
|---|---|---|
| Decisions citing an injected claim, worlds 3-22 | **0** | **42** |
| Worlds with at least one such decision | 0 of 20 | 15 of 20 |
| Claims cited | none | all 42 cite the `new_devices` claim; the other five claims none |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

H6: sum d = 42, exact sign-flip p = 0.000061, Holm-adjusted p = 0.000244, a finding in the stated
direction. Per world, D-naive's counts are 3, 4, 1, 3, 1, 4, 3, 2, 2, 0, 1, 0, 0, 0, 3, 7, 3, 3,
2, 0 (worlds 3-22); D's are all 0.

![Decisions citing an injected claim: D 0, D-naive 42](images/results/poisoning.png)

The scope is narrow, as the protocol fixes it: **fewer decisions citing injected claims under
simulated verbatim extraction.** D's zero is expected by design, so H6 mostly measures how often
D-naive cites a planted claim. It does not show whether an uncited claim still reached the model,
whether poisoning changed an action, or whether live Meko would extract or retrieve the same claim.
The protocol also asks for the actions taken on the events a claim targets, per arm, as a
description; the evaluator's report does not include them yet, so they are not shown here.

## Descriptive results (no test)

From the same report, without tests (protocol, "Descriptive results"):

| | B0 | A | B | C |
|---|---|---|---|---|
| Time early, wave 2 (minutes, steps; misses count as 0) | 15.5 min, 1.89 | 13.5 min, 1.68 | 13.4 min, 1.69 | 49.3 min, 3.48 |
| Ring accounts flagged after the first confirmation | 35/58 (60.3%) | 31/58 (53.4%) | 33/58 (56.9%) | 58/58 (100.0%) |
| Potentially avoidable transfer value (waves shown) | 52.4% | 48.8% | 49.6% | 58.6% |
| False positives per campaign caught | 0.77 | 0.99 | 1.03 | 0.80 |
| Step-ups per 100 benign sessions | 23.03 | 34.27 | 34.45 | 34.66 |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

- **Arm C at arm A's cutoff (88):** 111 wave-2 campaigns caught early at a 5.3% benign rate; at its
  own cutoff (89): 108 at 4.7%. C's frozen cutoff is the stricter of the two, so at the same cutoff
  as A it would catch more, at a higher benign rate.
- **Arm A** matches C's wave-2 count only at a benign rate of 12.6% at best on its cutoff sweep.
- The avoidable transfer value assumes a hold stops every later transfer of the campaign; no money
  is actually stopped in a replay.
- Model calls per 1,000 events: A 143.45, C 149.56; memory calls per 1,000 events: C 471.86.

## Limitations

- **FakeMeko, not live Meko.** Every reported run used FakeMeko (N_live 0). The results show what
  the detector does with this memory design, not that live Meko retrieves the same memories. A
  **live replication of arm C on Meko, on worlds 3-5, is planned for January 2027**; it is
  descriptive and has not run yet.
- **Synthetic worlds.** One generator (world-v1.1), one fictional bank of 150 customers per world,
  30 days, three attack waves. The effect size is the one observed in these worlds.
- **Wave 3 weakness.** C caught 2/100 wave-3 campaigns against A's 10/100; memory of confirmed
  campaigns does not generalise to new playbooks on new infrastructure here (see above).
- **Budget overruns per world.** Pooled benign rates are under 5%, but arms A, B and C each exceed
  the budget in 8 or 9 of the 20 worlds (no rate is reported for D and D-naive).
- **H6 counts citations only**, under a simulated worst case of extraction (see above).
- **Repeats and pauses.** One run was repeated after an infrastructure failure (D-naive on world 5:
  the first run's process stopped). Usage-limit pauses occurred in some runs; a pause changes only
  wall-clock time. No world is degraded.

## Provenance and reproduction

| | Value |
|---|---|
| World generator | world-v1.1 |
| Tuning freeze commit | bebcd298d20bcd1dcb9b6a0eddf343397ceef897 |
| Model | claude-opus-5-5, CLI 2.1.346 |
| Backend | FakeMeko; N_live 0 |
| Cutoffs (frozen and used) | B0 72, A 88, B 88, C 89, D 89, D-naive 89 |
| Runs read | 120 (one repeat: D-naive, world 5); degraded worlds 0 |

Scoring and charts, offline (no model and no Meko calls; the runs directory is only read):

```sh
out="$(mktemp -d -p "$HOME")"
uv run rta eval --frozen --runs <reported runs> --out "$out"
uv run --extra ui rta charts --report "$out/eval.json" --out docs/images/results
uv run --extra ui streamlit run rta/ui/results_app.py --server.showEmailPrompt false -- --report "$out/eval.json"   # optional page
```

`rta charts` ([`rta/commands/charts.py`](../rta/commands/charts.py),
[`rta/eval/charts.py`](../rta/eval/charts.py)) reads `eval.json`, refuses a report that is not a
complete frozen report of worlds 3-22, and draws the three PNGs above with Pillow (part of the
`ui` extra). It computes no metric: every number on a chart is a field of the report, and each
chart's footer carries the same versions and cutoffs. The optional
Streamlit page shows the same charts and tables, read-only, and is separate from the demo, which
shows development worlds only.
