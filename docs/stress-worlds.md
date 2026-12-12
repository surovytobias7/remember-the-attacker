# Stress worlds: does shared memory still help on a harder world?

The main world (`world-v1.1`, [`docs/world.md`](world.md)) may favour memory. The realism research
of 12 Dec 2026 (PR #30, `docs/research/world-realism.md`) found two choices that hand memory
exact indicators to recall, with no source behind them:

- **Every attack phone call shows a number** (its row W6). A vendor reports that withheld numbers
  make up 2.8% of inbound contact-centre calls but 58% of suspicious ones, and that fraudsters
  spoof customers' numbers (its source S18, vendor data). In the main world no attack call is
  withheld and none shows the victim's number, so a crew's caller number is always there to recall.
- **A crew reuses each piece of its wave-1 infrastructure in wave 2 with probability 0.5** (rows
  W5-W8 and W10). That rate is our own choice. No source gives how many victims one mule account,
  device or caller number serves (proposal P4: measure at a lower rate).

A **stress variant** changes these two things and nothing else, and `rta stress` runs the arms
pilot on it. It is a **descriptive sensitivity analysis on development worlds**, decided before
any reported world exists. It does not change the main world, the confirmatory design or any of
the protocol's numbers (see the entry of 12 Dec 2026 under the protocol's
[Changes](evaluation-protocol.md#changes)). Its numbers are not results. Nothing is set on them:
no prompt, rule, prefilter, weight or cutoff changes because of them, and no setting of the main
design was chosen because of the main world's numbers either.

## What a variant changes

Code: [`rta/world/stress.py`](../rta/world/stress.py). `generate_stress(seed, variant)` calls the
main generator with the variant's reuse rate, then hides callers on a copy of the world. The main
generator has no new code path, so `generate(seed)` and its golden hashes stay as they were.

| Setting | Main world | `stress-v1` | Where the value comes from |
|---|---|---|---|
| `reuse_prob`: chance that a wave-2 crew campaign reuses each piece of its crew's wave-1 kit (mule, device, caller number, hosting server, support script) | 0.5 | 0.25 | Illustrative: half the main world's rate. No source gives a rate (research note, P4 proposed 0.2) |
| Attack phone calls with **no number** (withheld) | 0 | 58% | Vendor share of suspicious calls that were withheld (S18) |
| Attack phone calls that show the **victim's registered number** (spoofed) | 0 | 10% | Illustrative; the vendor says fraudsters spoof customers' numbers but gives no share |
| Genuine phone calls with no number | 0 | 2.8% | Vendor share of all inbound calls that were withheld (S18) |

These values and the sweep below were fixed in the code before any stress world was generated.
During development, before the wave-3 rule was applied to the tests, one smoke check counted the
attack phone calls of stress-v1's seed 100 over all three waves (8, of which 4 withheld), and the
first version of the tests asserted on wave-3 campaigns' caller numbers without printing them. No
wave-3 outcome was computed or looked at, and nothing was set because of either.
The split of wave 2 by ring and crew campaigns ("Where memory's catches come from") was added to
the report after the first run of the sweep, to explain its numbers; no parameter changed.

Details:

- **The ring stays linked.** Every wave-2 ring campaign still pays mule M1 or uses the ring's phone
  FP-X ([`docs/world.md`](world.md), "Attacks"), whatever the reuse rate. A lower rate removes the
  crews' (`harbor`, `static`) reuse, not the ring's.
- **One draw per phone call.** The callers are hidden from a random stream of their own, one draw
  per call whatever the shares, so two variants with the same reuse rate share every call's draw
  (common random numbers). The shares are thresholds on that draw: a call is withheld when its draw
  is below the withheld share, and spoofed when it falls between that share and the withheld plus
  spoofed share. So a larger withheld share withholds every call a smaller one withheld, plus more,
  and a call spoofed under one variant can be withheld under another. Hiding callers changes
  nothing else: the same events, ids and times.
- **A withheld call is not attack-only.** Genuine calls are withheld too, and a test checks that
  every (intent, security-question result) of a withheld attack call also occurs in a withheld
  genuine call, pooled over seeds 100-119.
- **A spoofed call shows the number registered at that moment**, so it looks like the customer's
  own call. The rules' "support call from an unregistered number" signal (`unregistered_caller`)
  is raised only on phone calls about a sensitive intent (`mfa_reset`, `phone_change`,
  `email_change`), and every attack call has one of these intents. The signal does not fire on a
  spoofed call. A withheld call about a sensitive intent still differs from the registered number,
  so the signal fires on it, for attackers and genuine customers alike. A withheld call about
  another intent (a card issue, a general question) raises no signal, as before.
- **The ground truth follows.** A campaign's recorded caller numbers (`indicators`,
  `reused_indicators` in `campaigns.json`) are recomputed from the calls as the bank heard them.
  A spoofed call records the victim's own number, which is what the bank heard; the oracle then
  knows that number, which matters only for the victim's own later calls (victims are outside the
  benign cohort).
- **The manifest names the variant** (`manifest.json` key `variant`), and its file hashes follow
  the hidden callers. With zero shares and reuse 0.5 a variant gives exactly the main world's files
  (a test checks this for seeds 0, 100 and 101).
- **Seeds.** Only the tuning seeds 0-1 and the development seeds 100-119 can be generated. The
  reported seeds 2-21 are refused, as by the main generator, and so is every other seed.

### What the variants leave out

The research also found that no mule account is a customer of the bank (row W4, proposal P1) and
that transfers have no destination country (row W3, proposal P6). Both are left out here: each
needs a new observable (inbound transfers to a customer, a payee's country) and new logic in the
arms and the oracle, so neither is a change of the world's parameters, and neither tests the
memory claim as directly as the two above. P1 would give memory a new kind of hit and a new way to
be wrong (a genuine payment to a remembered mule), so it belongs in a change of its own. The real
SIM swap (P3) and rotating browser fingerprints (P7) are left out for the same reason.

## How it is measured

Code: [`rta/detect/stress.py`](../rta/detect/stress.py), command `uv run rta stress` (stress-v1)
or `uv run rta stress --sweep` (all twelve variants); the report goes to
`data/generated/stress/stress.json`, which git ignores.

For each variant, as `rta pilot` does for the main world (protocol, "Pilot on development worlds"
and the pilot entry under "Changes"):

1. Arm A's shape (memory `off`) and arm C's shape (memory `patterns`) replay the variant's tuning
   worlds 0 and 1 with rules agents on FakeMeko. Each arm's cutoff τ is the smallest at which at
   most 5% of the pooled benign cohort is flagged.
2. Both arms replay the variant's development worlds 100-119 at their own τ. In the rules shape
   arm A is the same detector as arm B0 (the rules alone), so A stands for both.
3. The comparison has the shape of the primary endpoint: wave-2 campaigns caught before completion,
   d_s = k_s(C) − k_s(A) per world, the exact two-sided sign-flip p over the 20 worlds, the pooled
   benign false-positive rate of each arm and the false-alarm guard. Wave 1 is counted the same
   way, as a description.
4. As a reference, the oracle of the world check (`rta world oracle`: the oracle's rules plus exact
   knowledge of the confirmed wave-1 indicators, with its threshold calibrated in each world on the
   days before wave 2) runs on the same shown worlds (below). Its calibration differs from the
   arms' τ, so its numbers compare with each other, not with the arms'. On a shown world, the
   calibration leaves out the customers who are victims only in wave 3, so its cohort is smaller
   than in `rta world oracle`. The first review of this PR checked that the full cohort gives the
   same thresholds in all twelve variants.

No live Meko, no model agent and no paid call is used: the gateways are built on FakeMeko directly,
without settings.

**Wave 3 is withheld.** Every world is scored on a copy without its wave-3 campaigns, their attack
events and the customers who are victims only there (`shown_world`, the rule of the evaluation
harness in PR #29), so no wave-3 count is computed, printed or written. The tests read attack calls
and campaigns through the same copy. The replays read the whole world, as every
replay does; the fit of τ reads no campaign outcome. A test checks that the report holds no wave-3
campaign or count.

## Results (measured 12 Dec 2026)

Rules agents on FakeMeko, development worlds 100-119, 120 wave-2 and 100 wave-1 campaigns per
variant. Generator `world-v1.1` with each variant's overlay.

### stress-v1 against the main world

| | Main world (reuse 0.5, every call shown) | stress-v1 (reuse 0.25, 68% of attack calls hidden) |
|---|---|---|
| τ fitted on tuning worlds 0-1, arm A / arm C | 72 / 72 (10 and 11 of 268 flagged) | 72 / 72 (10 and 11 of 268 flagged) |
| Wave 1 caught before completion, A → C | 49 → 51 of 100 (p = 0.5) | 41 → 43 of 100 (p = 0.5) |
| **Wave 2 caught before completion, A → C** | **80 → 102 of 120** (+18.3 points) | **46 → 76 of 120** (+25.0 points) |
| Worlds with d_s > 0 / = 0 / < 0 | 17 / 3 / 0 | 17 / 3 / 0 |
| Exact two-sided sign-flip p over 20 worlds | 0.000015 | 0.000015 |
| Campaign cells: both / only C / only A / neither | 80 / 22 / 0 / 18 | 46 / 30 / 0 / 44 |
| Pooled benign false positives, A / C | 3.5% / 3.7% (93 and 98 of 2,680) | 3.5% / 3.7% (94 and 99 of 2,680) |
| False-alarm guard (C at most 1 point above A) | passes; world 103 over the margin | passes; world 103 over the margin |
| Worlds over 5%, A / C | 1 / 2 | 2 / 3 |
| Oracle reference, wave 2: rules → oracle | 50 → 102 | 48 → 94 |
| Wave-2 campaigns reusing an exact wave-1 indicator | 111 of 120 | 89 of 120 |
| Wave-2 attack calls with no number | 0 of 80 | 46 of 80 |

The main world's column reproduces the first arms pilot of 12 Dec 2026 exactly (protocol,
"Changes"), so the stress runner and `rta pilot` measure the same thing.

stress-v1 per world, d_s = k_s(C) − k_s(A) for seeds 100-119:
1, 1, 0, 1, 3, 1, 0, 3, 2, 1, 2, 2, 3, 0, 2, 1, 2, 1, 2, 2.

### Sweep over reuse rate and hidden callers

"Hidden" is the share of attack calls without the attacker's number: 0 (every call shown), 0.68
(stress-v1: 58% withheld, 10% spoofed) or 1.00 (90% withheld, 10% spoofed). Genuine calls are
withheld at 2.8% whenever attack calls are hidden. Every variant fitted τ = 72 for both arms. The
pooled benign false positives, of 2,680 cohort customers, are 93 (A) and 98 (C) with every call
shown, 94 and 99 with stress-v1's hidden callers and 94 and 100 with every attack call hidden, at
every reuse rate: 3.5% and 3.7% when rounded. The false-alarm guard passes in all twelve, with
world 103 over the margin in each.

| Variant | Reuse | Hidden | Wave 1, A → C | Wave 2, A → C | Lift (points) | d_s > 0 / < 0 | Sign-flip p | Oracle wave 2 |
|---|---|---|---|---|---|---|---|---|
| main | 0.5 | 0 | 49 → 51 | 80 → 102 | +18.3 | 17 / 0 | 0.000015 | 50 → 102 |
| reuse-0.5-hidden | 0.5 | 0.68 | 41 → 43 | 68 → 94 | +21.7 | 18 / 0 | 0.000008 | 48 → 100 |
| reuse-0.5-all-hidden | 0.5 | 1.00 | 38 → 40 | 61 → 89 | +23.3 | 18 / 0 | 0.000008 | 48 → 97 |
| reuse-0.25-shown | 0.25 | 0 | 49 → 51 | 55 → 82 | +22.5 | 15 / 0 | 0.000061 | 50 → 95 |
| **stress-v1** | **0.25** | **0.68** | **41 → 43** | **46 → 76** | **+25.0** | **17 / 0** | **0.000015** | **48 → 94** |
| reuse-0.25-all-hidden | 0.25 | 1.00 | 38 → 40 | 42 → 73 | +25.8 | 18 / 0 | 0.000008 | 48 → 92 |
| reuse-0.1-shown | 0.1 | 0 | 49 → 51 | 34 → 66 | +26.7 | 17 / 0 | 0.000015 | 50 → 88 |
| reuse-0.1-hidden | 0.1 | 0.68 | 41 → 43 | 31 → 64 | +27.5 | 17 / 0 | 0.000015 | 48 → 87 |
| reuse-0.1-all-hidden | 0.1 | 1.00 | 38 → 40 | 29 → 62 | +27.5 | 17 / 0 | 0.000015 | 48 → 85 |
| reuse-0-shown | 0 | 0 | 49 → 51 | 22 → 54 | +26.7 | 17 / 0 | 0.000015 | 50 → 81 |
| reuse-0-hidden | 0 | 0.68 | 41 → 43 | 22 → 54 | +26.7 | 17 / 0 | 0.000015 | 48 → 81 |
| reuse-0-all-hidden | 0 | 1.00 | 38 → 40 | 22 → 54 | +26.7 | 17 / 0 | 0.000015 | 48 → 80 |

Wave 1 has 100 campaigns and wave 2 has 120 in every variant.

### Where memory's catches come from

Wave-2 campaigns caught before completion, A → C, by how a campaign links to wave 1: the ring's
campaigns (linked by construction, whatever the reuse rate), the crews' campaigns that reuse at
least one exact indicator (mule, device, hosting server or caller number), and the crews'
campaigns that reuse none.

| Variant | Ring (60) | Crew, reusing | Crew, fresh |
|---|---|---|---|
| main | 40 → 57 | 40 → 45 of 51 | 0 → 0 of 9 |
| reuse-0.5-hidden | 35 → 56 | 33 → 38 of 46 | 0 → 0 of 14 |
| reuse-0.25-shown | 32 → 54 | 23 → 28 of 34 | 0 → 0 of 26 |
| **stress-v1** | **30 → 54** | **16 → 22 of 29** | **0 → 0 of 31** |
| reuse-0.1-shown | 24 → 53 | 9 → 12 of 19 | 1 → 1 of 41 |
| reuse-0-shown | 21 → 53 | none | 1 → 1 of 60 |

## What the numbers say

1. **Memory still helps in every variant, and its lead does not shrink.** Arm C catches more
   wave-2 campaigns early than arm A in 15 to 18 of the 20 worlds and fewer in none, with p ≤
   0.000061 everywhere and 5 or 6 more flagged genuine customers than arm A (of 2,680). In stress-v1
   the gap is 30 campaigns (46 → 76), against 22 in the main world.
2. **The harder world costs both arms, and arm A more.** Fewer campaigns are caught by either arm
   as reuse falls and callers hide: arm C falls from 102 to 76 in stress-v1 and to 54 at reuse 0,
   arm A from 80 to 46 and to 22. Arm A loses more because the rules have no memory, but they do
   join accounts: a device, payee or caller number already seen on another account
   (`device_reuse`, `payee_reuse`, `caller_reuse` in `rta/detect/features.py`) raises their score
   too, and those joins vanish with the reuse. So in the main world part of the reuse helped both
   arms, and the gap was smaller than the reuse alone would suggest.
3. **Hidden callers hurt the rules most, and mostly in wave 1.** Hiding 68% of attack calls costs
   both arms 8 wave-1 catches (49 → 41 and 51 → 43) and arm A 12 wave-2 catches at reuse 0.5
   (80 → 68). A spoofed call removes the "unregistered number" signal (every attack call is about a
   sensitive intent), and a withheld one removes the crew's caller join. Memory's lead on wave 1 stays at 2 campaigns, which is not
   distinguishable from zero (p = 0.5 in every variant).
4. **Most of the extra catches are ring campaigns.** In the main world 17 of the 22 extra catches
   are ring campaigns; in stress-v1 24 of 30; at reuse 0 all 32. The generator links every wave-2
   ring campaign to wave 1 through mule M1 or phone FP-X (see "Details") at every reuse rate, but
   the reuse rate still changes the ring's campaigns: a member that pays M1 reuses FP-X only with
   the reuse rate, and other draws change the timing and steps of many of them. So arm A's ring
   catches fall too (40 → 21 from reuse 0.5 to 0, every call shown), while arm C's stay between 53
   and 57. Among the crews' campaigns, arm C gains only on those that reuse an indicator (+5 in the
   main world, +6 in stress-v1). On the crews' fresh campaigns it gains nothing in any variant
   (0 → 0, or 1 → 1). This split is an observed breakdown. It does not separate what exact recall
   and behaviour recall each contribute.

So the claim "memory helps" survives a lower reuse rate and hidden callers in this world. Its size
and its p-value come mostly from the ring's campaigns, whose link to wave 1 this stress test does
not vary: an organised ring that keeps one mule or one phone across its victims. The FCA's finding
that mule accounts "had been used multiple times" (research note, row W5) supports that in kind,
with no rate. A world in which the ring also breaks its link with some probability would show how
much of the lead is left. The crew rows above, where arm C gains nothing without a reused
indicator, suggest that the lead would shrink, but they do not measure it.

## Limits

- Development worlds of a variant, rules agents, FakeMeko: not the confirmatory setup, not a
  result, and no reported world was generated.
- Every value of a variant is a design choice. The vendor's 58% and 2.8% describe other
  organisations' call mixes, not this bank's.
- The variant leaves the ring's guaranteed link, the 3 confirmed wave-1 campaigns, the benign
  traffic and the attack share (about 11% of events) as they are, and models neither mules inside
  the bank nor foreign destinations.
- Memory cannot add false positives here the way it could in a real bank: no genuine customer
  ever touches a remembered mule, device or caller number (see [`docs/world.md`](world.md), oracle
  check), so arm C's 5 or 6 extra flagged genuine customers come from other routes. The hidden
  callers add one flagged genuine customer to arm A and one or two to arm C, through the withheld
  genuine calls.
- The oracle's threshold is calibrated in each world on the days before wave 2 (`rta world
  oracle`), not fitted on the tuning worlds, so its numbers compare only with each other.

## Follow-ups (proposals, not decisions)

- A variant that breaks the ring's link to wave 1 with some probability, to measure memory's lead
  without the built-in link. It needs a change to the generator (`rta/world/attacks.py`, `Run`),
  behind an option that leaves the main world's output unchanged.
- Mules inside the bank (P1) and destination countries (P6), each in a change of its own with new
  observables, as the research note proposes.
