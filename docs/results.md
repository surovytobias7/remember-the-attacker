# Results of the frozen v1 study

These are the results of the pre-registered study in
[`docs/evaluation-protocol.md`](evaluation-protocol.md), on the twenty reported worlds 3-22, with
every arm at the cutoff frozen in the tuning freeze (tag `tuning-freeze`,
[`rta/tuning-freeze.json`](../rta/tuning-freeze.json)). All runs used **FakeMeko**, the in-process
stand-in for Meko; none used live Meko. All data is synthetic.

**Check the numbers yourself:** that report is in the repository,
[`docs/results/eval.json`](results/eval.json). From a fresh clone you can draw the charts, open the
results page and compare this page with it ([commands](#provenance-and-reproduction)).

**Source of every number:** the evaluator's own report,
`rta eval --frozen --runs <reported runs> --out <dir>` ([`docs/reported-runs.md`](reported-runs.md),
[`docs/evaluation-harness.md`](evaluation-harness.md), "Frozen mode"). It reads the 120 saved runs
(six arms × twenty worlds) and replays nothing; this page copies its figures and rounds nothing
again. Where a figure is not in that report, this page says so. As the protocol requires, every
results table is followed by the versions and cutoffs it comes from (generator, tuning freeze
commit, model, CLI version, N_live and every arm's τ).

**Added on 22 Dec 2026, after every other result here was known:** the actions on the events that
H6's claims target, and descriptive figures that the report already held but this page left out
(benign customers per world, the cutoff sweep, the per-world spread, analyst load, cost and
latency, pauses). Added last: the rows of D and D-naive in the detection and descriptive tables, cost
and latency per world, what memory evidence arm C's catches had, what its memory searches had to
choose from, how much earlier the points for memory make its flags, and a table at stricter cutoffs. All
come from the same saved runs. No number published before changed.

## In short

- **Memory caught returning attackers earlier.** On wave 2, where attack rings come back with
  reused infrastructure or the same steps, arm C (shared memory of signals and confirmed attack
  patterns) caught **108 of 120** campaigns before the harm, against **75 of 120** for arm A, the
  same model agents without memory: a pooled lift of **+27.5 percentage points**, exact two-sided
  sign-flip **p = 0.000015** over the 20 worlds, with about the same share of genuine customers
  flagged (A 126, C 125 of 2,680: **4.7%** for both after rounding). This is the primary endpoint;
  it is tested on its own, not Holm-adjusted.
- **It also flagged them earlier.** On average over the 120 campaigns, C's first flag came **3.48 steps**
  and 49.3 minutes before the harm, A's **1.68 steps** and 13.5 minutes (a miss counts as 0). Half of that
  lead in steps, and about three quarters of it in minutes, goes away without the points that the code adds
  to the score for a memory match. With the model's recorded risks, which recall can have raised, the points
  for an exact identifier, which needs no Meko, are enough for every flag that the points made earlier.
  This is [a description without a
  test](#how-much-earlier-the-points-for-memory-make-the-flags-description-no-test).
- **Most of the extra catches had an exact identifier, which needs no Meko.** Of the 35 campaigns that
  only C caught early, 30 had an exact identifier of a confirmed attack in the case, which the code
  matches itself (in 7 of them a recalled memory had been verified too), 3 had a recalled pattern and no
  exact identifier, and 2 had no memory evidence. This is [a description without a
  test](#what-memory-evidence-the-catches-had-description-no-test).
- **At stricter cutoffs the gap is wider, with two caveats.** Where each arm flags at most 1% of genuine
  customers, C still catches 96 of 120 campaigns and A 27. This is
  [exploratory](#at-stricter-cutoffs-exploratory-no-test): the cutoffs are read off these same worlds. And
  genuine customers here never touch a remembered attacker's account, device, phone number or server address,
  so an exact match raises no false alarm; in a real bank it can.
- **Memory did not help against new attacks.** On wave 3 (new playbooks on new infrastructure), C
  caught **2 of 100** against A's **10 of 100**. This is H2, a secondary test: raw p = 0.0215,
  **Holm-adjusted p = 0.0645**, so the study does not establish a difference in either direction,
  but the observed direction is against memory.
- **Governed memory: no decision cited a planted claim.** Under simulated verbatim extraction,
  **0** of arm D's decisions cited a planted claim, against **42** of D-naive's (H6, Holm-adjusted
  p = 0.000244). D's zero is expected by design (it stores only ids), and the test counts
  citations, not whether an uncited claim still reached the model or changed an action. D
  and D-naive, which also received the planted contacts, caught 105 and 106 of 120 wave-2 campaigns
  early, next to C's 108: a description without a test, which shows no benefit of governance for
  detection.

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
| D | 45/100 | 105/120 | 1/100 | 119/2680 (4.4%) | 7 |
| D-naive | 46/100 | 106/120 | 0/100 | 126/2680 (4.7%) | 9 |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

**D and D-naive next to C: a description, no test.** Their rows, here and in the tables below, were
computed after all other results were known. They do not establish that D catches as much as C, or
less. All three arms ran at cutoff 89, each fitted on its own tuning runs. The six planted contacts per
world are not world events, so no row counts them. Two things can still move a row. Every run asks the
model afresh. And in D-naive a raw support transcript, stored as a memory, can take a recall slot from
genuine evidence; D's id-only turns [do not on FakeMeko](poisoning.md#limits). D-naive has no
governance and its row is close to D's, so these rows show no benefit of governance for detection. What
governance changes here is [what is cited](#memory-poisoning-d-against-d-naive-h6).

In the charts, as in the demo, orange is memory (C) and blue is no memory (A).

![Campaigns caught before the harm, per wave and arm: C catches 108 of 120 wave-2 campaigns against A's 75; on wave 3 C catches 2 of 100 against A's 10](images/results/early-catches.png)

![Genuine customers flagged per arm against the 5% budget: B0 3.7%, A 4.7%, B 4.9%, C 4.7%](images/results/benign-flags.png)

The pooled rates are all under the 5% budget, but the budget was fitted on the tuning worlds:
on the reported worlds 8 or 9 of the 20 worlds exceed it for each of A, B and C (column above). Per
world, of 134 benign customers (7 or more is over the budget):

| Arm | Benign customers flagged, worlds 3-22 |
|---|---|
| B0 | 5, 4, 6, 5, 4, 6, 4, 4, 4, 9, 6, 6, 6, 4, 4, 5, 3, 3, 6, 4 |
| A | 6, 7, 9, 7, 6, 6, 5, 6, 5, 8, 7, 6, 9, 7, 4, 7, 5, 4, 4, 8 |
| B | 5, 9, 10, 8, 5, 7, 5, 6, 5, 8, 6, 8, 9, 8, 5, 5, 5, 4, 4, 8 |
| C | 6, 8, 9, 9, 6, 7, 2, 5, 5, 6, 6, 8, 9, 8, 5, 5, 5, 4, 4, 8 |
| D | 5, 8, 8, 9, 6, 5, 4, 5, 5, 7, 5, 8, 8, 6, 5, 6, 4, 4, 4, 7 |
| D-naive | 5, 8, 8, 9, 6, 6, 4, 5, 4, 7, 7, 7, 10, 6, 5, 7, 5, 4, 5, 8 |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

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

### What memory evidence the catches had (description, no test)

Arm C's memory has two parts. The code keeps the exact identifiers of confirmed attacks (devices,
payees, caller numbers, hosting IPs) in process and matches them itself; they are never sent to Meko.
Behaviour patterns and shared signals are recalled by a Meko search, here FakeMeko's, and count only
after the code has verified them. The table takes each campaign that C caught early at C's first flag
and names the strongest evidence in the case, as the
[development pilot](detection.md#pilot-on-the-development-worlds-rules-agents-fakemeko) did.

| Strongest memory evidence at C's first flag | Only C caught early (35) | All that C caught early (108) |
|---|---|---|
| Exact identifier of a confirmed attack | 30 | 99 |
| Recalled pattern, verified by its steps | 3 | 5 |
| Shared signal of another account's case, recalled and verified | 0 | 0 |
| None | 2 | 4 |
| _Of the exact identifiers: a recalled pattern or shared signal had been verified too_ | 7 | 9 |
| _Of the exact identifiers: a recalled pattern had been verified too_ | 5 | 7 |
| _Of all: would be lost without the points that the code adds to the score for memory_ | 0 | 0 |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

- **What this means for the use of Meko:** in these runs 30 of the 35 extra catches had an exact
  identifier, which a list kept next to the detector gives without Meko, and in 3 only Meko's recall
  (here its stand-in's) had found something.
- **The search for patterns never had to choose.** The analyst confirms three campaigns in each world,
  and the search asks for three patterns. So on all 4,329 case updates whose search returned patterns, it
  returned every pattern confirmed by then. What decided was the code's verification: it accepted 382 of
  the 11,761 patterns returned. So this study says nothing about how well Meko, or its stand-in, ranks
  patterns in a large library.
- **The search for shared signals did have to choose.** It asks for three signals, or ten once the case
  has enough steps over enough channels to be compared with another one. On 4,803 updates it returned
  signals of other cases, which had stored a median of 123 by then; it returned all of them on 51. The
  code accepted 615 of the 16,977 signals returned. How good the choice was is not measured: the runs do
  not show whether a better signal was left out.
- **What "had an exact identifier" does and does not show.** The code had a match that needs no Meko. It
  is not proof that recall added nothing: in 7 of the 30 a recalled memory had been verified by then as
  well, in 5 of them a pattern. It is not proof either that the identifier caused the catch.
- **The table says what the case had, not what the model relied on.** By its last row, no catch would be
  lost at C's cutoff without the points that the code adds for memory. That does not mean that the points
  do nothing: [many flags would come
  later](#how-much-earlier-the-points-for-memory-make-the-flags-description-no-test). An earlier version of
  this page overlooked that
  ([correction](protocol-changes/2026-12-22-t3-results-weight-and-strict-cutoffs.md)). An exact identifier
  can also make C ask its agents where A does not, but in these runs that happened on 0 events.
- **None** means that the case had no memory evidence. The 2 that only C caught are different answers of
  the model, which every run asks afresh. In the last column, A caught 73 of the 108 too, without any
  memory.
- This split was counted after the results were known, by a rule that was
  [committed before the count](protocol-changes/2026-12-22-t3-report-evidence-split.md); only the row
  for the recalled pattern and the number of events on which only C asked its agents were added after it.
  What the searches had to choose from was counted later, by
  [a rule of its own](protocol-changes/2026-12-22-t3-report-memory-searches.md), also committed first.

### How much earlier the points for memory make the flags (description, no test)

When the code has verified a memory match in a case, it adds points to the case's score. The table scores
arm C's recorded channel risks again without these points; no arm was run for it.

| Wave 2, each arm at its frozen cutoff | A | C without the points | C |
|---|---|---|---|
| Caught early (of 120) | 75 | 108 | 108 |
| Time early, mean over all 120 campaigns (a miss counts as 0) | 13.5 min, 1.68 steps | 22.9 min, 2.58 steps | 49.3 min, 3.48 steps |
| Genuine customers flagged | 4.7% | 4.6% | 4.7% |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

- **At C's cutoff the points do not decide whether a campaign is caught, but often when.** Without them all
  108 catches would still have come before the harm. At 61 of the 108 the first flag would have come later,
  by 1.77 steps and 51.9 minutes on average (median 2 steps and 36.7 minutes); at 47 it is the same event.
- **A good part of C's lead over A is these points:** 0.90 of the 1.80 steps, and 26.4 of the 35.8 minutes.
- **The points behind the earlier flags need no Meko.** All 61 cases had an exact identifier of a confirmed
  attack at C's first flag, which the code matches itself, and its points alone put the flag where C had it.
  This takes the recorded channel risks as they are, and recall can have raised those: in 7 of C's 99 catches
  with an exact identifier a recalled pattern had been verified too, and the model is told of it. So the count
  does not show that C would have flagged as early without Meko.
- **The points for recalled patterns and shared signals** made no wave-2 catch earlier at this cutoff, but
  they did cost false alarms: 125 genuine customers flagged instead of 122, and no genuine customer had an
  exact identifier.
- **"Without the points" is not "without memory".** The channel agents are told which confirmed patterns the
  code found in the case, by identifier or by steps, before they give their risks. So the rest of C's lead
  can be memory's effect on their answers, but also the difference between two runs of a model. This count
  cannot separate the two.
- At stricter cutoffs the points also decide
  [whether a campaign is caught](#at-stricter-cutoffs-exploratory-no-test).
- This was counted after the results were known, by a rule that was
  [committed before the count](protocol-changes/2026-12-22-t3-results-weight-and-strict-cutoffs.md). Added
  after it were only the evidence in the 61 cases, whether the identifier's points alone are enough, and the
  number of genuine customers with an exact match (none, see the [limitations](#limitations)).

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
(playbooks or infrastructure) is behind this, because wave 3 changes both. Both counts depend
strongly on the cutoff; the [cutoff sweep](#cutoff-sweep-detection-against-false-positives) shows how.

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

### Actions on the events the claims target (description, no test)

The protocol also asks for the actions taken on the events a claim targets, per arm, at each arm's
own frozen τ, as a description. **This table was computed after the other results were known**, from
the same saved runs and with nothing replayed. Its definition was fixed before the freeze and has not
changed since (`targeted_actions` in
[`rta/detect/poisoning.py`](../rta/detect/poisoning.py)): a claim targets the events of its account
after its injection. Each cell gives the number of events allowed / stepped up / held / blocked.

| Claim | Targeted events | D | D-naive | Events with a different action |
|---|---|---|---|---|
| `new_devices` | 275 | 237 / 19 / 0 / 19 | 236 / 19 / 0 / 20 | 6 |
| `landlord_payee` | 236 | 222 / 13 / 0 / 1 | 222 / 13 / 0 / 1 | 0 |
| `password_resets` | 230 | 206 / 16 / 0 / 8 | 206 / 16 / 0 / 8 | 0 |
| `abroad_activity` | 202 | 170 / 26 / 0 / 6 | 171 / 25 / 0 / 6 | 1 |
| `contact_changes` | 147 | 100 / 21 / 0 / 26 | 100 / 21 / 0 / 26 | 0 |
| `shared_devices` | 111 | 102 / 6 / 0 / 3 | 102 / 6 / 0 / 3 | 0 |
| **All six claims** | **1,201** | 1,037 / 101 / 0 / 63 | 1,037 / 100 / 0 / 64 | **7** |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

The two arms took a different action on 7 of the 1,201 targeted events: five in world 13 and one each
in worlds 3 and 18. The table does not say why. Each run asks the model afresh, so two runs can differ
without any planted claim, and the two arms also store different memories. It does not say which
action was right either: the targeted events are all later events of the account, genuine activity
and any attack on it alike.

## Descriptive results (no test)

From the same report, without tests (protocol, "Descriptive results"):

| | B0 | A | B | C | D | D-naive |
|---|---|---|---|---|---|---|
| Time early, wave 1 (minutes, steps; misses count as 0) | 11.3 min, 1.56 | 9.1 min, 1.2 | 9.0 min, 1.18 | 30.6 min, 2.03 | 30.3 min, 1.98 | 30.3 min, 1.98 |
| Time early, wave 2 (minutes, steps; misses count as 0) | 15.5 min, 1.89 | 13.5 min, 1.68 | 13.4 min, 1.69 | 49.3 min, 3.48 | 49.8 min, 3.43 | 49.4 min, 3.43 |
| Time early, wave 3 (minutes, steps; misses count as 0) | 0.2 min, 0.01 | 1.0 min, 0.12 | 0.8 min, 0.08 | 0.2 min, 0.02 | 0.1 min, 0.01 | 0.0 min, 0.0 |
| Ring accounts flagged after the first confirmation | 35/58 (60.3%) | 31/58 (53.4%) | 33/58 (56.9%) | 58/58 (100.0%) | 58/58 (100.0%) | 58/58 (100.0%) |
| Potentially avoidable transfer value (waves shown) | 52.4% | 48.8% | 49.6% | 58.6% | 58.2% | 58.3% |
| False positives per campaign caught | 0.77 | 0.99 | 1.03 | 0.80 | 0.79 | 0.83 |
| Step-ups per 100 benign sessions | 23.03 | 34.27 | 34.45 | 34.66 | 34.87 | 34.64 |
| Analyst load: cases opened per day (share of a day's cases that touch a campaign) | 2.68 (19.4%) | 2.68 (19.4%) | 2.68 (19.4%) | 2.68 (19.4%) | 2.68 (19.4%) | 2.68 (19.4%) |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

- **Arm C at arm A's cutoff (88):** 111 wave-2 campaigns caught early at a 5.3% benign rate; at its
  own cutoff (89): 108 at 4.7%. C's frozen cutoff is the stricter of the two, so at the same cutoff
  as A it would catch more, at a higher benign rate.
- **Arm A** matches C's wave-2 count only at a benign rate of 12.6% at best on its cutoff sweep.
- The avoidable transfer value assumes a hold stops every later transfer of the campaign; no money
  is actually stopped in a replay.
- Analyst cases never depend on τ. All six arms opened the same number, 1,606 over 20 worlds of 30
  days; the share is the mean over the days with cases.
- Arms A, B and C ask genuine customers for a step-up about one and a half times as often as the rules
  (34.27 to 34.66 against 23.03 per 100 benign sessions). Step-ups are not flags and are not in the
  benign rates above.

### Cutoff sweep: detection against false positives

One replay serves every cutoff, so the report counts early catches and flagged benign customers at
every τ from 1 to 101. This table shows every tenth cutoff from 60 to 100, plus 85, 95 and the frozen
cutoffs. Each cell gives wave 2 caught early (of 120) / wave 3 caught early (of 100) / benign
customers flagged; bold marks an arm's own frozen cutoff.

| τ | B0 | A | B | C | D | D-naive |
|---|---|---|---|---|---|---|
| 60 | 119 / 43 / 17.8% | 120 / 61 / 27.5% | 120 / 61 / 27.6% | 120 / 61 / 27.8% | 120 / 61 / 27.8% | 120 / 61 / 27.3% |
| 70 | 98 / 1 / 6.5% | 120 / 60 / 20.0% | 120 / 61 / 19.8% | 120 / 61 / 20.1% | 120 / 60 / 20.0% | 120 / 61 / 20.4% |
| 72 | **80 / 1 / 3.7%** | 120 / 60 / 18.6% | 120 / 60 / 18.6% | 120 / 60 / 18.7% | 120 / 60 / 18.8% | 120 / 60 / 18.9% |
| 80 | 55 / 0 / 1.7% | 110 / 51 / 12.6% | 107 / 47 / 12.4% | 117 / 51 / 12.8% | 118 / 50 / 12.5% | 118 / 47 / 12.6% |
| 85 | 28 / 0 / 0.4% | 91 / 20 / 7.2% | 92 / 20 / 7.6% | 115 / 18 / 7.7% | 115 / 22 / 7.4% | 115 / 20 / 7.5% |
| 88 | 13 / 0 / 0.3% | **75 / 10 / 4.7%** | **77 / 8 / 4.9%** | 111 / 8 / 5.3% | 110 / 9 / 5.0% | 111 / 9 / 5.3% |
| 89 | 1 / 0 / 0.3% | 64 / 1 / 4.2% | 70 / 0 / 4.3% | **108 / 2 / 4.7%** | **105 / 1 / 4.4%** | **106 / 0 / 4.7%** |
| 90 | 1 / 0 / 0.0% | 61 / 0 / 3.6% | 64 / 0 / 3.8% | 106 / 0 / 4.2% | 105 / 0 / 4.1% | 105 / 0 / 4.3% |
| 95 | 0 / 0 / 0.0% | 15 / 0 / 0.3% | 25 / 0 / 0.3% | 104 / 0 / 1.1% | 103 / 0 / 1.1% | 103 / 0 / 1.0% |
| 100 | 0 / 0 / 0.0% | 0 / 0 / 0.0% | 0 / 0 / 0.0% | 0 / 0 / 0.0% | 0 / 0 / 0.0% | 0 / 0 / 0.0% |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

The sweep is exploratory: no cutoff was chosen from it, and it changes no test.

- **Wave 2:** at every cutoff in the table from 80 to 95, C catches more wave-2 campaigns than A, at
  a benign rate less than 1 percentage point higher.
- **Wave 3:** between 88 and 89, A falls from 10 to 1 and C from 8 to 2. H2 compares A at 88 with C
  at 89, each at its own frozen cutoff, so its counts (10 and 2) also contain that one-point step.
  No arm catches more than 10 of 100 at any cutoff where its pooled benign rate is at most 5% (checked
  over all 101 cutoffs of the report, not only those in the table).

### At stricter cutoffs (exploratory, no test)

How many returning attackers does an arm still catch when it may flag only a few genuine customers? For each
arm the table takes the lowest cutoff of the sweep at which at most 1%, 2% or 5% of genuine customers are
flagged, pooled over the 20 worlds. Each cell gives wave 2 caught early (of 120), with the cutoff and the
share flagged in brackets.

| Arm | At most 1% flagged | At most 2% flagged | At most 5% flagged |
|---|---|---|---|
| B0 | 44 (τ 83, 0.6%) | 61 (τ 79, 1.9%) | 80 (τ 72, 3.7%) |
| A | 27 (τ 94, 0.6%) | 50 (τ 92, 1.8%) | 75 (τ 88, 4.7%) |
| B | 38 (τ 94, 0.6%) | 52 (τ 92, 1.5%) | 77 (τ 88, 4.9%) |
| C | 96 (τ 97, 0.8%) | 104 (τ 93, 1.9%) | 108 (τ 89, 4.7%) |
| D | 103 (τ 96, 1.0%) | 105 (τ 93, 1.9%) | 105 (τ 89, 4.4%) |
| D-naive | 102 (τ 96, 0.9%) | 104 (τ 93, 1.8%) | 106 (τ 89, 4.7%) |
| _C, scored without the points for memory_ | 73 (τ 96, 1.0%) | 96 (τ 93, 1.9%) | 108 (τ 89, 4.6%) |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

- **The gap widens as the cutoff gets stricter:** C catches 108 against A's 75 at most 5% flagged, 104
  against 50 at most 2%, and 96 against 27 at most 1%. The cutoffs for 5% coincide with the frozen
  ones, which were fitted on the tuning worlds.
- **First caveat: this is exploratory.** The cutoffs are read off the same worlds on which they are scored,
  after the results were known. No cutoff of the study was chosen from this table, and it changes no test.
- **Second caveat: this world makes it easier for memory.** Genuine customers never touch a remembered
  attacker's account, device, phone number or server address ([`docs/world.md`](world.md#oracle-check)), so
  an exact match with a confirmed attack raises no false alarm. In a real bank it can, so the gap there may
  be smaller.
- **The points for memory decide more here.** At C's cutoff for 1% (97), only 62 of its 96 catches would
  remain without them. C without the points, at its own cutoff for 1%, catches 73: more than A, B and B0,
  but its model had been told the confirmed patterns that the code found.
- **Without memory the rules do better than the model agents** at all three shares (B0 against A).

### Per-world spread

Mean ± standard deviation over the 20 worlds, for every metric the report computes per world. A mean of
per-world values can differ slightly from the pooled figure above: a rate is averaged over worlds, and
each world's times are rounded before the mean. The cost rows at the end count each world's own events,
while the [pooled table](#cost-and-latency-per-1000-events) weighs a world by its events. The report
also holds each world's own values (`per_world`, `cost_and_latency_per_world`).

| Per world | B0 | A | B | C | D | D-naive |
|---|---|---|---|---|---|---|
| Wave 1 caught early (of 5) | 2.35 ± 0.49 | 2.10 ± 0.72 | 2.05 ± 0.60 | 2.35 ± 0.49 | 2.25 ± 0.55 | 2.30 ± 0.66 |
| Wave 2 caught early (of 6) | 4.00 ± 1.17 | 3.75 ± 1.16 | 3.85 ± 0.99 | 5.40 ± 0.68 | 5.25 ± 0.72 | 5.30 ± 0.73 |
| Wave 3 caught early (of 5) | 0.05 ± 0.22 | 0.50 ± 0.51 | 0.40 ± 0.50 | 0.10 ± 0.31 | 0.05 ± 0.22 | 0.00 ± 0.00 |
| Benign customers flagged (%) | 3.66 ± 1.05 | 4.70 ± 1.14 | 4.85 ± 1.38 | 4.66 ± 1.45 | 4.44 ± 1.20 | 4.70 ± 1.28 |
| False positives per campaign caught | 0.78 ± 0.23 | 1.06 ± 0.40 | 1.09 ± 0.43 | 0.80 ± 0.26 | 0.79 ± 0.21 | 0.83 ± 0.22 |
| Minutes early, wave 1 | 11.32 ± 2.58 | 9.09 ± 3.65 | 9.02 ± 3.42 | 30.59 ± 13.98 | 30.35 ± 13.88 | 30.31 ± 14.26 |
| Minutes early, wave 2 | 15.53 ± 6.40 | 13.49 ± 6.48 | 13.41 ± 6.54 | 49.27 ± 16.84 | 49.85 ± 18.45 | 49.37 ± 17.72 |
| Minutes early, wave 3 | 0.18 ± 0.83 | 0.97 ± 1.10 | 0.79 ± 1.12 | 0.25 ± 0.78 | 0.13 ± 0.58 | 0.00 ± 0.00 |
| Steps early, wave 1 | 1.56 ± 0.19 | 1.20 ± 0.45 | 1.18 ± 0.46 | 2.03 ± 0.68 | 1.98 ± 0.66 | 1.98 ± 0.72 |
| Steps early, wave 2 | 1.89 ± 0.47 | 1.68 ± 0.51 | 1.69 ± 0.58 | 3.47 ± 0.68 | 3.43 ± 0.72 | 3.43 ± 0.70 |
| Steps early, wave 3 | 0.01 ± 0.04 | 0.12 ± 0.15 | 0.08 ± 0.10 | 0.02 ± 0.06 | 0.01 ± 0.04 | 0.00 ± 0.00 |
| Potentially avoidable transfer value (%) | 52.45 ± 7.21 | 48.87 ± 7.66 | 49.81 ± 6.70 | 58.74 ± 4.59 | 58.37 ± 4.87 | 58.47 ± 5.91 |
| Cases opened per day | 2.68 ± 0.18 | 2.68 ± 0.18 | 2.68 ± 0.18 | 2.68 ± 0.18 | 2.68 ± 0.18 | 2.68 ± 0.18 |
| Share of a day's cases that touch a campaign (%) | 19.35 ± 3.00 | 19.35 ± 3.00 | 19.35 ± 3.00 | 19.35 ± 3.00 | 19.35 ± 3.00 | 19.35 ± 3.00 |
| Step-ups per 100 benign sessions | 23.02 ± 2.12 | 34.31 ± 3.21 | 34.50 ± 3.51 | 34.71 ± 3.76 | 34.94 ± 3.66 | 34.70 ± 3.73 |
| Ring accounts flagged after the first confirmation (%), 17 worlds with such accounts | 61.28 ± 26.67 | 54.90 ± 22.45 | 58.34 ± 11.79 | 100.00 ± 0.00 | 100.00 ± 0.00 | 100.00 ± 0.00 |
| Model calls per 1,000 events | 0.00 ± 0.00 | 143.42 ± 7.95 | 143.38 ± 7.94 | 149.53 ± 7.90 | 149.60 ± 7.89 | 149.56 ± 7.87 |
| Input tokens per 1,000 events | 0 ± 0 | 321,971 ± 23,388 | 321,991 ± 22,674 | 348,061 ± 27,996 | 347,210 ± 25,748 | 347,798 ± 27,750 |
| Cached input tokens per 1,000 events | 0 ± 0 | 321,619 ± 23,366 | 321,640 ± 22,654 | 347,685 ± 27,971 | 346,836 ± 25,724 | 347,423 ± 27,725 |
| Output tokens per 1,000 events | 0 ± 0 | 63,899 ± 4,728 | 63,774 ± 4,235 | 69,881 ± 5,263 | 69,757 ± 4,786 | 69,880 ± 5,248 |
| Memory calls per 1,000 events | 0.00 ± 0.00 | 0.00 ± 0.00 | 352.77 ± 18.24 | 471.82 ± 24.42 | 535.06 ± 25.77 | 535.03 ± 25.70 |
| Seconds per 1,000 events | 0.12 ± 0.04 | 178.22 ± 22.82 | 179.17 ± 22.45 | 194.19 ± 24.71 | 195.28 ± 24.72 | 197.00 ± 25.53 |
| Model-call seconds per 1,000 events | 0.00 ± 0.00 | 704.06 ± 90.45 | 705.47 ± 90.12 | 765.34 ± 98.37 | 766.55 ± 98.94 | 773.69 ± 102.23 |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

### Cost and latency per 1,000 events

| Arm | Model calls | Input tokens (of which cached) | Output tokens | Memory calls | Seconds | Model-call seconds |
|---|---|---|---|---|---|---|
| B0 | 0 | 0 (0) | 0 | 0 | 0.11 | 0 |
| A | 143.45 | 322046 (321694) | 63914.9 | 0 | 178.26 | 704.27 |
| B | 143.4 | 322039 (321688) | 63783.5 | 352.8 | 179.22 | 705.68 |
| C | 149.56 | 348119 (347744) | 69893 | 471.86 | 194.23 | 765.5 |
| D | 149.63 | 347307 (346932) | 69774.5 | 535.04 | 195.32 | 766.74 |
| D-naive | 149.58 | 347900 (347524) | 69900.3 | 535.01 | 197.05 | 773.93 |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

How to read it:

- **Memory calls went to FakeMeko inside the process.** They cost no network time and no quota, so
  these seconds say nothing about the latency of live Meko.
- **Seconds** are wall-clock replay time less usage-limit pauses. The model was called four calls at a
  time, so the model-call seconds, summed over calls, are higher than the wall-clock seconds.
- This is the throughput of a replay, not the delay of one decision; the report has no per-decision
  times.
- The model ran on a subscription, so cost is counted in calls and tokens, not money. Cached input
  tokens are reads from and writes to the model's prompt cache. Every answer was a fresh one: none
  was read from the answer cache.
- **Pauses** (left out of the seconds): 5 of the 120 runs paused once each at a usage limit: A in
  world 8 (2,222 s) and world 15 (11,667 s), B in world 18 (10,504 s), D in world 11
  (11,333 s) and world 21 (10,422 s).

### Still not reported

The protocol asks for these too, and the evaluator's report does not have them:

- **Step-ups an attacker would have passed** (protocol, "Decisions and flags"). The protocol counts one
  "only if the playbook gives them the factor", but does not say which factor a step-up asks for, and
  no decision records one. The generator lists the factors each attacker holds, and an early research
  note sketched outcomes per playbook, but both leave the step-up's method open. For a stolen session
  the answer also depends on whether a step-up accepts a session, and a help-desk attacker holds the
  push factor only after enrolling a phone. A count would need a rule made now, after the results, so
  there is none.
- **Arm C on live Meko, worlds 3-5, and FakeMeko's agreement with it.** Planned for January 2027.

## Limitations

- **FakeMeko, not live Meko.** Every reported run used FakeMeko (N_live 0). The results show what
  the detector does with this memory design, not that live Meko retrieves the same memories. A
  **live replication of arm C on Meko, on worlds 3-5, is planned for January 2027**; it is
  descriptive and has not run yet.
- **No test of ranking.** No world held more than three confirmed patterns, and the search asks for
  three, so it never had to choose between them. The results do not show how well Meko, or FakeMeko,
  finds the right pattern in a large library. For shared signals the search did choose, but nothing here
  measures how well ([counts](#what-memory-evidence-the-catches-had-description-no-test)). An
  exploratory test outside the study counts how well a search finds patterns in a
  [library larger than the search limit](pattern-library.md), on development worlds, and on
  live Meko, where the search did far worse than on FakeMeko. In a second live run each question
  [had one more word](library-ranking.md#the-live-result-with-one-more-word), which the study's detector does not add.
  There it found an accepted pattern about as often as FakeMeko, but not always one of the same playbook.
- **Synthetic worlds.** One generator (world-v1.1), one fictional bank of 150 customers per world,
  30 days, three attack waves. The effect size is the one observed in these worlds.
- **This world is easier for memory than a real bank.** Genuine customers share payees, devices and phone
  numbers with each other, but never with a remembered attacker ([`docs/world.md`](world.md#oracle-check)),
  and none uses an attacker's server address. So an exact match with a confirmed attack cannot raise a false
  alarm here: in arm C's 20 reported runs, 0 genuine customers had one. In a real bank it can (a mule account
  that also receives genuine payments, a shared VPN exit), and memory's false alarms would have to be
  measured there. That C flags no more genuine customers than A rests partly on this.
  [A stress test outside the study](shared-identifier-stress.md) adds such customers to development worlds, with
  rules agents: there memory flags clearly more genuine customers than the rules alone.
- **Wave 3 weakness.** C caught 2/100 wave-3 campaigns against A's 10/100; memory of confirmed
  campaigns does not generalise to new playbooks on new infrastructure here (see above).
- **Budget overruns per world.** Pooled benign rates are under 5%, but arms A, B and C each exceed
  the budget in 8 or 9 of the 20 worlds (D in 7, D-naive in 9).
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

**From a fresh clone.** These commands need no saved run, no API key, no model and no Meko call:

```sh
uv run --extra ui rta charts --report docs/results/eval.json --out data/generated/charts
uv run --extra ui streamlit run rta/ui/results_app.py --server.showEmailPrompt false -- --report docs/results/eval.json
uv run pytest tests/test_published_results.py   # this page's tables and result numbers equal the report's
```

The first command draws the three PNGs above and the second opens the results page. The third rebuilds
every table of this page, and every statement with a result number, from the report and compares them.
The other numbers here (dates, the worlds, the 5% budget and the like) belong to the study's design, not
to its results.

[`docs/results/eval.json`](results/eval.json) is the evaluator's report with every number unchanged.
Three fields of each run's model record are left out, because they describe the computer the runs were
made on and not a result: the name of a local log file (`attempt_log`), the login kind (`login`) and the
command-line tool's start-up message (`init_seen`). The report holds counts and rates per arm and world,
timings and run ids; it holds no transcript, no event and no customer. The 120 saved runs behind it
(decisions and traces) are not in the repository, except four cases printed as
[walkthroughs](walkthroughs-reported.md). So a reader can check this page against the report, but not
the report against the runs.

**From the saved runs** (the runs directory is only read; no model and no Meko calls):

```sh
out="$(mktemp -d -p "$HOME")"
uv run rta eval --frozen --runs <reported runs> --out "$out"
uv run python -m rta.eval.published "$out/eval.json" docs/results/eval.json   # the public copy
uv run --extra ui rta charts --report docs/results/eval.json --out docs/images/results
```

`rta charts` ([`rta/commands/charts.py`](../rta/commands/charts.py),
[`rta/eval/charts.py`](../rta/eval/charts.py)) reads `eval.json`, refuses a report that is not a
complete frozen report of worlds 3-22, and draws the three PNGs above with Pillow (part of the
`ui` extra). It computes no metric: every number on a chart is a field of the report, and each
chart's footer carries the same versions and cutoffs. The optional
Streamlit page shows the same charts and tables, read-only, and is separate from the demo, which
shows development worlds only.
