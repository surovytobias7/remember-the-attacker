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

A **stress variant** changes these two things, and `rta stress` runs the arms pilot on it. A third
setting, added on 13 Dec 2026 and used only by the ring-link sweep, also breaks the ring's link to
wave 1 (`ring_link_prob`, see "Breaking the ring's link"); every variant of the sweep below keeps
it at 1, so those variants change the two things above and nothing else. It is a **descriptive sensitivity analysis on development worlds**,
decided before any reported world existed. It does not change the main world, the confirmatory
design or any of the protocol's numbers (see the entry of 12 Dec 2026 under the protocol's
[Changes](evaluation-protocol.md#changes)). Its numbers are not results. Nothing is set on them: no
prompt, rule, prefilter, weight or cutoff changes because of them, and no setting of the main
design was chosen because of the main world's numbers either.

## What a variant changes

Code: [`rta/world/stress.py`](../rta/world/stress.py). `generate_stress(seed, variant)` calls the
main generator with the variant's reuse rate and ring link probability, then hides callers on a
copy of the world. Hiding callers is an overlay with no code path in the main generator. The ring
link is the generator's one new option (`ring_link_prob`, added on 13 Dec 2026; see "Breaking the
ring's link"). Its default, 1, keeps every link and gives the main world byte for byte, so
`generate(seed)` and its golden hashes stay as they were.

| Setting | Main world | `stress-v1` | Where the value comes from |
|---|---|---|---|
| `reuse_prob`: chance that a wave-2 crew campaign reuses each piece of its crew's wave-1 kit (mule, device, caller number, hosting server, support script) | 0.5 | 0.25 | Illustrative: half the main world's rate. No source gives a rate (research note, P4 proposed 0.2) |
| Attack phone calls with **no number** (withheld) | 0 | 58% | Vendor share of suspicious calls that were withheld (S18) |
| Attack phone calls that show the **victim's registered number** (spoofed) | 0 | 10% | Illustrative; the vendor says fraudsters spoof customers' numbers but gives no share |
| Genuine phone calls with no number | 0 | 2.8% | Vendor share of all inbound calls that were withheld (S18) |

These values and the sweep below were fixed in the code before any stress world was generated.
During development, before the wave-3 rule was applied to the tests, one smoke check counted the
attack phone calls of stress-v1's seed 100 over all three waves, and the
first version of the tests asserted on wave-3 campaigns' caller numbers without printing them. No
wave-3 outcome was computed or looked at, and nothing was set because of either.
The split of wave 2 by ring and crew campaigns ("Where memory's catches come from") was added to
the report after the first run of the sweep, to explain its numbers; no parameter changed. The
split of arm C's extra catches by memory evidence was added on 13 Dec 2026 in the same way (see
"Changes to these numbers").

Details:

- **The ring stays linked.** Every wave-2 ring campaign still pays mule M1 or uses the ring's phone
  FP-X ([`docs/world.md`](world.md), "Attacks"), whatever the reuse rate. A lower rate removes the
  crews' (`harbor`, `static`) reuse, not the ring's. The ring-link sweep below breaks that link
  too.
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
  the hidden callers. With zero shares, reuse 0.5 and `ring_link_prob` 1 a variant gives exactly
  the main world's files (a test checks this for seeds 0, 100 and 101). With `ring_link_prob`
  below 1 it does not when at least one link breaks: the broken ring campaigns' mule and device
  differ (`main-ring-0.5` and `main-ring-0` are such variants). A world in which every link held
  by chance keeps the main world's data files, and only its manifest differs (at probability 0.5,
  seeds 100, 107 and 108).
- **Seeds.** Only the tuning seeds 0-1 and the development seeds 100-119 can be generated. The
  reported seeds 3-22 and the burned seed 2 are refused (the main generator refuses seed 2 always
  and refused seeds 3-22 until the freeze), and so is every other seed.

### What the variants leave out

The research also found that no mule account is a customer of the bank (row W4, proposal P1) and
that transfers have no destination country (row W3, proposal P6). Both are left out here: each
needs a new observable (inbound transfers to a customer, a payee's country) and new logic in the
arms and the oracle, so neither is a change of the world's parameters, and neither tests the
memory claim as directly as the two above. P1 would give memory a new kind of hit and a new way to
be wrong (a genuine payment to a remembered mule), so it belongs in a change of its own. Genuine
customers who pay a remembered mule, or use a remembered server or device, are now counted on
[a page of their own](shared-identifier-stress.md). The real
SIM swap (P3) and rotating browser fingerprints (P7) are left out for the same reason.

## How it is measured

Code: [`rta/detect/stress.py`](../rta/detect/stress.py), command `uv run rta stress` (stress-v1)
or `uv run rta stress --sweep` (all twelve variants); the report goes to
`data/generated/stress/stress.json`, which git ignores. `uv run rta stress --ring-link` runs the
ring-link sweep ("Breaking the ring's link") into `stress-ring-link.json` in the same directory.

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
   than in `rta world oracle`. The first review of PR #34 checked that the full cohort gives the
   same thresholds in all twelve variants.
5. Arm C's extra wave-2 catches over arm A are split by how the campaign links to wave 1 and by
   the memory evidence in force at C's first flag on it, read from the replay's own traces, as
   `rta recall` does.

No live Meko, no model agent and no paid call is used: the gateways are built on FakeMeko directly,
without settings.

**Wave 3 is withheld.** Every world is scored on a copy without its wave-3 campaigns, their attack
events and the customers who are victims only there (`shown_world`, the rule of the evaluation
harness in PR #29), so no wave-3 count is computed, printed or written. The tests read attack calls
and campaigns through the same copy. The replays read the whole world, as every
replay does; the fit of τ reads no campaign outcome. A test checks that the report holds no wave-3
campaign or count.

## Results (measured 13 Dec 2026)

Rules agents on FakeMeko, development worlds 100-119, 120 wave-2 and 100 wave-1 campaigns per
variant. Generator `world-v1.1` with each variant's overlay. Arm C's shape is the one on `main`
after behaviour-level recall (PR #37: verified behaviour matches and corroboration by another
case, [`docs/detection.md`](detection.md)) and FakeMeko's write-order ties (PR #40). The first
measurement, of 12 Dec 2026, came before both and is replaced here (see "Changes to these
numbers").

### stress-v1 against the main world

| | Main world (reuse 0.5, every call shown) | stress-v1 (reuse 0.25, 68% of attack calls hidden) |
|---|---|---|
| τ fitted on tuning worlds 0-1, arm A / arm C | 72 / 72 (10 and 11 of 268 flagged) | 72 / 72 (10 and 11 of 268 flagged) |
| Wave 1 caught before completion, A → C | 49 → 53 of 100 (p = 0.25) | 41 → 48 of 100 (p = 0.031) |
| **Wave 2 caught before completion, A → C** | **80 → 110 of 120** (+25.0 points) | **46 → 91 of 120** (+37.5 points) |
| Worlds with d_s > 0 / = 0 / < 0 | 18 / 2 / 0 | 19 / 1 / 0 |
| Exact two-sided sign-flip p over 20 worlds | 0.000008 | 0.000004 |
| Campaign cells: both / only C / only A / neither | 80 / 30 / 0 / 10 | 46 / 45 / 0 / 29 |
| Pooled benign false positives, A / C | 3.5% / 3.8% (93 and 102 of 2,680) | 3.5% / 4.0% (94 and 107 of 2,680) |
| False-alarm guard (C at most 1 point above A) | passes; world 106 over the margin | passes; worlds 100, 101 and 106 over the margin |
| Worlds over 5%, A / C | 1 / 2 | 2 / 5 |
| Oracle reference, wave 2: rules → oracle | 50 → 102 | 48 → 94 |
| Wave-2 campaigns reusing an exact wave-1 indicator | 111 of 120 | 89 of 120 |
| Wave-2 attack calls with no number | 0 of 80 | 46 of 80 |

Arm C now catches more wave-2 campaigns than the oracle reference in 4 of the 12 variants (the
three at reuse 0.5 and reuse-0.25-shown) and fewer in the other 8 (stress-v1: 91 against 94). The
oracle knows only the exact confirmed indicators and its threshold is calibrated differently, so
neither comparison is a ranking, and these numbers do not say where the difference comes from.

The main world's column reproduces the development pilot after PR #40 exactly (protocol, entry of
13 Dec 2026: wave 2 A 80, C 110 of 120; benign 93 and 102 of 2,680), so the stress runner and
`rta pilot` / `rta recall` measure the same thing.

stress-v1 per world, d_s = k_s(C) − k_s(A) for seeds 100-119:
2, 3, 2, 2, 3, 3, 0, 3, 3, 2, 2, 3, 4, 1, 2, 1, 2, 2, 3, 2.

### Sweep over reuse rate and hidden callers

"Hidden" is the share of attack calls without the attacker's number: 0 (every call shown), 0.68
(stress-v1: 58% withheld, 10% spoofed) or 1.00 (90% withheld, 10% spoofed). Genuine calls are
withheld at 2.8% whenever attack calls are hidden. Every variant fitted τ = 72 for both arms. The
pooled benign false positives, of 2,680 cohort customers, depend only on the hidden callers, not
on the reuse rate: 93 (A) and 102 (C) with every call shown (3.5% and 3.8%), 94 and 107 with
stress-v1's hidden callers (3.5% and 4.0%), and 94 and 106 with every attack call hidden (3.5% and
4.0%). The false-alarm guard passes in all twelve. The worlds over its margin are 106 with every
call shown, 100, 101 and 106 with stress-v1's callers, and 106, 107 and 113 with every attack call
hidden.

| Variant | Reuse | Hidden | Wave 1, A → C | Wave 2, A → C | Lift (points) | d_s > 0 / < 0 | Sign-flip p | Oracle wave 2 |
|---|---|---|---|---|---|---|---|---|
| main | 0.5 | 0 | 49 → 53 | 80 → 110 | +25.0 | 18 / 0 | 0.000008 | 50 → 102 |
| reuse-0.5-hidden | 0.5 | 0.68 | 41 → 48 | 68 → 104 | +30.0 | 19 / 0 | 0.000004 | 48 → 100 |
| reuse-0.5-all-hidden | 0.5 | 1.00 | 38 → 47 | 61 → 101 | +33.3 | 20 / 0 | 0.000002 | 48 → 97 |
| reuse-0.25-shown | 0.25 | 0 | 49 → 53 | 55 → 97 | +35.0 | 18 / 0 | 0.000008 | 50 → 95 |
| **stress-v1** | **0.25** | **0.68** | **41 → 48** | **46 → 91** | **+37.5** | **19 / 0** | **0.000004** | **48 → 94** |
| reuse-0.25-all-hidden | 0.25 | 1.00 | 38 → 47 | 42 → 89 | +39.2 | 20 / 0 | 0.000002 | 48 → 92 |
| reuse-0.1-shown | 0.1 | 0 | 49 → 53 | 34 → 84 | +41.7 | 20 / 0 | 0.000002 | 50 → 88 |
| reuse-0.1-hidden | 0.1 | 0.68 | 41 → 48 | 31 → 82 | +42.5 | 20 / 0 | 0.000002 | 48 → 87 |
| reuse-0.1-all-hidden | 0.1 | 1.00 | 38 → 47 | 29 → 80 | +42.5 | 20 / 0 | 0.000002 | 48 → 85 |
| reuse-0-shown | 0 | 0 | 49 → 53 | 22 → 77 | +45.8 | 20 / 0 | 0.000002 | 50 → 81 |
| reuse-0-hidden | 0 | 0.68 | 41 → 48 | 22 → 76 | +45.0 | 20 / 0 | 0.000002 | 48 → 81 |
| reuse-0-all-hidden | 0 | 1.00 | 38 → 47 | 22 → 75 | +44.2 | 20 / 0 | 0.000002 | 48 → 80 |

Wave 1 has 100 campaigns and wave 2 has 120 in every variant. Wave 1's sign-flip p is 0.25 with
every call shown, 0.031 with stress-v1's hidden callers and 0.0078 with every attack call hidden,
at every reuse rate.

### Where memory's catches come from

Wave-2 campaigns caught before completion, A → C, by how a campaign links to wave 1: the ring's
campaigns (linked by construction, whatever the reuse rate), the crews' campaigns that reuse at
least one exact indicator (mule, device, hosting server or caller number), and the crews'
campaigns that reuse none. Arm A catches no campaign that arm C misses in any variant, so the
difference in each cell is C's extra catches.

| Variant | Ring (60) | Crew, reusing | Crew, fresh |
|---|---|---|---|
| main | 40 → 57 | 40 → 47 of 51 | 0 → 6 of 9 |
| reuse-0.5-hidden | 35 → 57 | 33 → 40 of 46 | 0 → 7 of 14 |
| reuse-0.25-shown | 32 → 57 | 23 → 28 of 34 | 0 → 12 of 26 |
| **stress-v1** | **30 → 57** | **16 → 22 of 29** | **0 → 12 of 31** |
| reuse-0.1-shown | 24 → 56 | 9 → 12 of 19 | 1 → 16 of 41 |
| reuse-0-shown | 21 → 56 | none | 1 → 21 of 60 |

Arm C's extra wave-2 catches, split by the memory evidence in force at C's first flag on the
campaign, as `rta recall` splits them (`rta.detect.recall_report.classify`, docs/detection.md):
an exact indicator of a confirmed campaign, a verified behaviour match with no exact indicator, or
a corroboration by another account's case with neither. Every extra catch had one of the three;
none came without memory evidence.

| Variant | Ring: indicator / behaviour / corroboration | Crew reusing | Crew fresh |
|---|---|---|---|
| main | 17 / 0 / 0 | 5 / 2 / 0 | 0 / 5 / 1 |
| reuse-0.5-hidden | 21 / 1 / 0 | 5 / 2 / 0 | 0 / 6 / 1 |
| reuse-0.5-all-hidden | 22 / 2 / 0 | 6 / 2 / 0 | 0 / 7 / 1 |
| reuse-0.25-shown | 22 / 2 / 1 | 5 / 0 / 0 | 0 / 10 / 2 |
| **stress-v1** | **24 / 2 / 1** | **6 / 0 / 0** | **0 / 10 / 2** |
| reuse-0.25-all-hidden | 25 / 2 / 1 | 6 / 0 / 0 | 0 / 11 / 2 |
| reuse-0.1-shown | 29 / 3 / 0 | 3 / 0 / 0 | 0 / 13 / 2 |
| reuse-0.1-hidden | 30 / 3 / 0 | 3 / 0 / 0 | 0 / 13 / 2 |
| reuse-0.1-all-hidden | 30 / 2 / 0 | 3 / 0 / 0 | 0 / 14 / 2 |
| reuse-0-shown | 32 / 3 / 0 | none | 0 / 18 / 2 |
| reuse-0-hidden | 32 / 3 / 0 | none | 0 / 17 / 2 |
| reuse-0-all-hidden | 32 / 2 / 0 | none | 0 / 17 / 2 |

The main world's split (22 by an exact indicator, 7 by behaviour, 1 by corroboration) is the
development pilot's in docs/detection.md.

## What the numbers say

1. **Memory still helps in every variant, and its lead grows as reuse falls.** Arm C catches more
   wave-2 campaigns early than arm A in 18 to 20 of the 20 worlds and fewer in none, with p ≤
   0.000008 everywhere. In stress-v1 the gap is 45 campaigns (46 → 91), against 30 in the main
   world. With every call shown it grows from 30 at reuse 0.5 to 42, 50 and 55 at reuse 0.25, 0.1
   and 0. Hiding callers raises it at reuse 0.5 (30, 36, 40) and 0.25 (42, 45, 47), barely moves
   it at 0.1 (50, 51, 51) and lowers it slightly at reuse 0 (55, 54, 53).
2. **The harder world costs both arms, and arm A much more.** As reuse falls and callers hide,
   arm A falls from 80 to 46 in stress-v1 and to 22 at reuse 0, arm C only from 110 to 91 and to
   75-77. Arm A loses more because the rules have no memory, but they do join accounts: a device,
   payee or caller number already seen on another account (`device_reuse`, `payee_reuse`,
   `caller_reuse` in `rta/detect/features.py`) raises their score too, and those joins vanish
   with the reuse. So in the main world part of the reuse helped both arms, and the gap was
   smaller than the reuse alone would suggest.
3. **Hidden callers hurt the rules most, and memory now recovers part of it in wave 1.** Hiding
   68% of attack calls costs arm A 8 wave-1 catches (49 → 41) and 12 wave-2 catches at reuse 0.5
   (80 → 68). A spoofed call removes the "unregistered number" signal (every attack call is about
   a sensitive intent), and a withheld one removes the crew's caller join. Arm C loses 5 wave-1
   catches (53 → 48), so its wave-1 lead grows from 4 campaigns (p = 0.25, not distinguishable
   from zero) to 7 (p = 0.031), and to 9 with every attack call hidden (p = 0.0078). Wave 1 is
   description only; the protocol tests wave 2.
4. **Most of the extra catches are still ring campaigns, carried by an exact indicator.** In the
   main world 17 of the 30 extra catches are ring campaigns, in stress-v1 27 of 45, and at reuse 0
   35 of 55 with every call shown (35 of 54 and 34 of 53 with callers hidden); in every variant at least 17 of the ring's extra catches came from an exact
   indicator. The generator links every wave-2 ring campaign to wave 1 through mule M1 or phone
   FP-X (see "Details") at every reuse rate, so arm C's ring catches stay between 55 and 57 of 60 while
   arm A's fall from 40 to 21 (a member that pays M1 reuses FP-X only with the reuse rate, and
   other draws change the timing and steps of many campaigns).
5. **Behaviour recall now catches crews that reuse nothing.** Before behaviour-level recall arm C
   caught none of the crews' fresh campaigns that arm A missed. Now it catches 6 of 9 in the main
   world, 12 of 31 in stress-v1 and 20 or 21 of 60 at reuse 0, against 0 or 1 for arm A (a
   campaign both arms catch). Each of C's extra catches among them (6 in the main world, 12 in
   stress-v1, 19 or 20 at reuse 0) came from a verified behaviour match (5 to 18 per variant) or a
   corroboration by another account's case (1 or 2), never an exact indicator, so this part of the
   lead does not depend on reused infrastructure. Behaviour matches add few catches elsewhere (0 to 3 ring campaigns and
   0 to 2 reusing crew campaigns per variant).
6. **The price is a few more flagged genuine customers.** Arm C flags 9 more genuine customers
   than arm A (of 2,680) with every call shown, 13 with stress-v1's callers and 12 with every
   attack call hidden, up from 5 or 6 before behaviour-level recall. The pooled guard still
   passes everywhere, but with hidden callers arm C is over 5% in 4 or 5 worlds (arm A in 2) and
   3 worlds are over the guard's per-world margin.

So the claim "memory helps" survives a lower reuse rate and hidden callers in this world, and
behaviour recall gives it a part that needs no reused indicator: extra catches of between 32% (19
of 60, reuse 0 with callers hidden) and 67% (6 of 9, the main world) of the crews' fresh campaigns. The largest part of the lead still comes from the ring's campaigns, whose link to wave
1 this stress test does not vary: an organised ring that keeps one mule or one phone across its
victims. The FCA's finding that mule accounts "had been used multiple times" (research note, row
W5) supports that in kind, with no rate. The ring-link sweep below breaks that link too. Arm C's
own catches fall, but its lead over arm A stays (29 to 31 campaigns with the main world's
settings, 45 to 48 with stress-v1's). That is not because behaviour matches catch the same
campaigns the exact indicators caught: most of those are now missed by both arms. It is because
arm A loses many ring campaigns that both arms caught before, and arm C still catches a share of
them through behaviour matches or corroboration (see "Breaking the ring's link").

### Changes to these numbers

- **12 Dec 2026, first measurement** (PR #34), before behaviour-level recall. Arm C used exact
  recall only: stress-v1 wave 2 46 → 76 of 120 (main world 80 → 102), wave 1 41 → 43, d_s
  positive in 17 worlds, p = 0.000015, benign 94 and 99 of 2,680, and C caught none of the crews'
  fresh campaigns that A missed in any variant. Arm A's numbers are unchanged since.
- **13 Dec 2026, rerun** after PRs #37 and #40, with no change to any variant, seed, cutoff rule or
  report field. The split by memory evidence was added to the report in the same change, after the
  rerun's other numbers were seen and before its own were; it is a description and reads the
  traces the replay already writes. Nothing was set on these numbers.

## Breaking the ring's link

The sweep above never varies the ring's link to wave 1, and most of arm C's lead comes from the
ring's campaigns. The **ring-link sweep** (`uv run rta stress --ring-link`, report
`data/generated/stress/stress-ring-link.json`) breaks that link with some probability, to see how
much of the lead is left without it. It is the same kind of descriptive sensitivity analysis on
development worlds as the sweep above, measured the same way ("How it is measured"), and nothing
is set on its numbers.

**Fixed before any world was generated.** The setting, its values, the seven variants and the
report's added split below were written into the code and into this section, and committed (13 Dec
2026, commit `dded076`), before any world with a broken ring link was generated and before any of
its numbers was seen. The results and what they say were added afterwards. The values are design
choices with no source behind them, picked to span the range rather than to match a rate.

### What the setting changes

Code: `ring_link_prob` in [`rta/world/attacks.py`](../rta/world/attacks.py) (`emit`, `Run.mule`,
`Run.device`), passed through `generate(seed, config, ring_link_prob=...)` and the variant's field
of the same name in [`rta/world/stress.py`](../rta/world/stress.py).

- **Which campaigns.** Only the ring's wave-2 campaigns (3 per world, 60 over the 20 development
  worlds). Each keeps its link to wave 1 (it pays mule M1 or uses the ring's phone FP-X, see
  "Details" above) with probability `ring_link_prob`, and otherwise loses it. The ring's wave-1
  campaigns, the crews' campaigns and wave 3 are not touched.
- **What a broken link means.** The campaign pays a fresh mule account and works from a fresh
  phone (the same Android banking app as FP-X, with a new fingerprint), so it reuses neither M1
  nor FP-X. Everything else about it stays: its victim, steps, times, network, and the pieces its
  crew's kit lends it (an A5 ring campaign's caller number and support script are still reused
  with the variant's `reuse_prob`, as for any `harbor` campaign; those are the crew's links, not
  the ring's). At `reuse_prob` 0 a broken ring campaign therefore reuses no exact indicator of
  wave 1.
- **Common random numbers.** Whether a link holds comes from a random stream of its own, one draw
  per wave-2 ring campaign whatever the probability, and a link holds when its draw is below
  `ring_link_prob`. So a link that breaks at 0.5 breaks at 0 too, and two variants that differ only
  in `ring_link_prob` share every other draw. A broken campaign first makes every draw the linked
  campaign would make (the attack stream's choice of mule and reuse of FP-X, and the identifier
  stream's fresh phone when the link would have used one), then replaces its mule and device with
  fresh identifiers from a second stream of its own. That stream shares the main identifier
  stream's record of used tokens, so no identifier repeats (were the main stream ever to draw a
  token the second stream had taken, a chance of about one in 10^10 per world, it would draw
  again). A broken campaign's world therefore
  differs from the linked one only in that campaign's mule (`payee_id` of its payee and transfer
  events) and device (`device_fp` of its events), in the campaigns' recorded indicators, and in the
  manifest's hashes; every other event, identifier and time is the same. A test checks this on the
  shown waves.
- **The main world is unchanged.** The default is 1, which keeps every link: `generate(seed)` and
  its golden hashes stay as they were (the world tests), a variant with `ring_link_prob` 1 gives
  exactly its files without the setting, and the variant records `ring_link_prob` (in its manifest
  and in the report) only when it is not 1. So the twelve variants of the sweep above give a
  byte-identical report (checked by running `rta stress --sweep` before and after the change into
  `data/generated/`). A world generated with `ring_link_prob` below 1 also records it in its
  manifest (key `ring_link_prob`).
- **Ground truth.** A broken campaign keeps its `ring_id`: it is still the ring's operation, and
  nothing a detector reads names the ring. The report tells linked from broken campaigns by their
  recorded reuse: a linked wave-2 ring campaign always reuses M1 or FP-X, a broken one never does
  (`rta.detect.stress.ring_linked`; a test checks both directions).

### The variants

Seven variants, fixed in `rta.detect.stress.ring_link_variants`:

| Variant | Reuse | Hidden callers | `ring_link_prob` | Why |
|---|---|---|---|---|
| main | 0.5 | none | 1 | The main world, as in the sweep above |
| main-ring-0.5 | 0.5 | none | 0.5 | Half the ring's links break |
| main-ring-0 | 0.5 | none | 0 | Every ring link breaks |
| stress-v1 | 0.25 | 68% of attack calls | 1 | stress-v1, as in the sweep above |
| stress-v1-ring-0.5 | 0.25 | 68% of attack calls | 0.5 | Half the ring's links break |
| stress-v1-ring-0 | 0.25 | 68% of attack calls | 0 | Every ring link breaks |
| reuse-0-shown-ring-0 | 0 | none | 0 | No wave-2 campaign reuses any exact indicator of wave 1 |

The two variants with every link kept are run again so the report holds its own reference; their
numbers must equal the sweep's. The last variant is the floor: no exact link of any kind is left,
so whatever lead arm C keeps there comes from behaviour matches and corroboration, not from
reused infrastructure. The variants keep the main world's and stress-v1's other settings so each
row compares with a row already measured.

The report adds `wave2_ring_by_link` to each variant: the ring's wave-2 campaigns split into those
whose link held and those whose link broke, with each arm's catches before completion and arm C's
extra catches by memory evidence (as `wave2_extra_by_evidence`). The other report fields are those
of the sweep above. After review round 1 of PR #45 the report also gained, as a description,
`wave2_ring_campaigns` (each wave-2 ring campaign's outcome in both arms and C's evidence) and
`ring_pairs` (those campaigns paired by seed and campaign id between a variant and its broken-link
versions); no variant, value or other field changed, and rerunning gave the same numbers.

During development, after the design commit and before the sweep was run, the tests generated
worlds with broken links and checked their structure (which campaigns break, which fields change),
and one test ran the report path for `stress-v1-ring-0` on development world 100 with its output
captured and not looked at. No wave-3 outcome or count was computed or looked at: the tests read
the shown waves 1-2, and the two that compare whole worlds compare file hashes only.

### Ring-link results (measured 13 Dec 2026)

Rules agents on FakeMeko, development worlds 100-119, τ fitted per variant on its tuning worlds
0-1, waves 1-2 only, exactly as the sweep above; the same code on `main` after PRs #37 and #40.
Every variant fitted τ = 72 for both arms (10 and 11 of 268 tuning customers flagged). The two
variants that keep every link reproduce the sweep's rows exactly.

| Variant | Ring link | Wave 1, A → C | Wave 2, A → C | Lift (points) | d_s > 0 / = 0 / < 0 | Sign-flip p | Cells: both / only C / only A / neither | Oracle wave 2 |
|---|---|---|---|---|---|---|---|---|
| main | 1 | 49 → 53 | 80 → 110 | +25.0 | 18 / 2 / 0 | 0.000008 | 80 / 30 / 0 / 10 | 50 → 102 |
| main-ring-0.5 | 0.5 | 49 → 53 | 71 → 100 | +24.2 | 17 / 3 / 0 | 0.000015 | 71 / 29 / 0 / 20 | 50 → 89 |
| main-ring-0 | 0 | 49 → 53 | 60 → 91 | +25.8 | 16 / 4 / 0 | 0.000031 | 60 / 31 / 0 / 29 | 50 → 76 |
| stress-v1 | 1 | 41 → 48 | 46 → 91 | +37.5 | 19 / 1 / 0 | 0.000004 | 46 / 45 / 0 / 29 | 48 → 94 |
| stress-v1-ring-0.5 | 0.5 | 41 → 48 | 35 → 80 | +37.5 | 19 / 1 / 0 | 0.000004 | 35 / 45 / 0 / 40 | 48 → 79 |
| stress-v1-ring-0 | 0 | 41 → 48 | 23 → 71 | +40.0 | 20 / 0 / 0 | 0.000002 | 23 / 48 / 0 / 49 | 48 → 61 |
| reuse-0-shown-ring-0 | 0 | 49 → 53 | 2 → 58 | +46.7 | 20 / 0 / 0 | 0.000002 | 2 / 56 / 0 / 62 | 50 → 50 |

Wave 1 is the same in every variant with the same callers, since the setting touches only wave 2.
The pooled benign false positives, of 2,680 cohort customers, did not move with the ring link: 93
(A) and 102 (C) with every call shown (3.5% and 3.8%), 94 and 107 with stress-v1's callers (3.5% and
4.0%). The false-alarm guard passes in all seven. The worlds over 5% (A / C) are 1 / 2 with every
call shown and 2 / 5 with stress-v1's callers, and the worlds over the guard's per-world margin are
106, and 100, 101 and 106, exactly as in the sweep.

Wave-2 campaigns reusing at least one exact indicator of wave 1: 111, 90 and 71 of 120 at ring
link 1, 0.5 and 0 with the main world's settings; 89, 64 and 35 with stress-v1's; none in
reuse-0-shown-ring-0.

Per world, d_s for seeds 100-119:

- main-ring-0.5: 1, 2, 1, 3, 1, 2, 0, 1, 3, 1, 1, 2, 3, 1, 4, 1, 0, 1, 1, 0
- main-ring-0: 1, 2, 1, 3, 1, 3, 1, 0, 3, 1, 2, 2, 3, 2, 3, 1, 0, 0, 2, 0
- stress-v1-ring-0.5: 2, 3, 2, 3, 2, 3, 0, 3, 3, 2, 1, 4, 4, 1, 3, 2, 1, 2, 2, 2
- stress-v1-ring-0: 3, 3, 2, 3, 2, 4, 1, 2, 3, 2, 3, 3, 4, 1, 2, 3, 1, 1, 3, 2
- reuse-0-shown-ring-0: 3, 3, 3, 3, 3, 4, 4, 3, 3, 2, 3, 3, 3, 1, 3, 2, 3, 2, 3, 2

Wave 2 by how a campaign links to wave 1, A → C. The ring's campaigns are split by whether their
link held; the crews' rows do not depend on the ring link, so they equal the sweep's.

| Variant | Ring, link held | Ring, link broken | Crew, reusing | Crew, fresh |
|---|---|---|---|---|
| main | 40 → 57 of 60 | none | 40 → 47 of 51 | 0 → 6 of 9 |
| main-ring-0.5 | 26 → 34 of 34 | 5 → 13 of 26 | 40 → 47 of 51 | 0 → 6 of 9 |
| main-ring-0 | none | 20 → 38 of 60 | 40 → 47 of 51 | 0 → 6 of 9 |
| stress-v1 | 30 → 57 of 60 | none | 16 → 22 of 29 | 0 → 12 of 31 |
| stress-v1-ring-0.5 | 18 → 34 of 34 | 1 → 12 of 26 | 16 → 22 of 29 | 0 → 12 of 31 |
| stress-v1-ring-0 | none | 7 → 37 of 60 | 16 → 22 of 29 | 0 → 12 of 31 |
| reuse-0-shown-ring-0 | none | 1 → 37 of 60 | none | 1 → 21 of 60 |

Arm C's extra wave-2 catches by the memory evidence at its first flag: indicator / behaviour /
corroboration (none came without memory evidence in any variant).

| Variant | Ring, link held | Ring, link broken | Crew, reusing | Crew, fresh |
|---|---|---|---|---|
| main | 17 / 0 / 0 | none | 5 / 2 / 0 | 0 / 5 / 1 |
| main-ring-0.5 | 8 / 0 / 0 | 0 / 8 / 0 | 5 / 2 / 0 | 0 / 5 / 1 |
| main-ring-0 | none | 0 / 16 / 2 | 5 / 2 / 0 | 0 / 5 / 1 |
| stress-v1 | 24 / 2 / 1 | none | 6 / 0 / 0 | 0 / 10 / 2 |
| stress-v1-ring-0.5 | 14 / 1 / 1 | 0 / 10 / 1 | 6 / 0 / 0 | 0 / 10 / 2 |
| stress-v1-ring-0 | none | 0 / 24 / 6 | 6 / 0 / 0 | 0 / 10 / 2 |
| reuse-0-shown-ring-0 | none | 0 / 31 / 5 | none | 0 / 18 / 2 |

At ring link 0.5, 26 of the 60 ring campaigns lost their link, the same 26 in both settings
(common random numbers).

**Paired by campaign** (`ring_pairs`, added after review round 1 as a description). Breaking a link
changes only that campaign's mule and device, so the same seed and campaign id name the same
campaign in both worlds. The ring's 60 wave-2 campaigns by their state with every link kept (rows)
and with every link broken (ring link 0, columns); "only C" is split by C's evidence at its first
flag:

| Settings | State with every link | Both | Only C: indicator | Only C: behaviour | Only C: corroboration | Neither |
|---|---|---|---|---|---|---|
| main | both (40) | 20 | 0 | 14 | 1 | 5 |
| main | only C, indicator (17) | 0 | 0 | 2 | 1 | 14 |
| main | neither (3) | 0 | 0 | 0 | 0 | 3 |
| stress-v1 | both (30) | 7 | 0 | 13 | 3 | 7 |
| stress-v1 | only C, indicator (24) | 0 | 0 | 9 | 2 | 13 |
| stress-v1 | only C, behaviour (2) | 0 | 0 | 2 | 0 | 0 |
| stress-v1 | only C, corroboration (1) | 0 | 0 | 0 | 1 | 0 |
| stress-v1 | neither (3) | 0 | 0 | 0 | 0 | 3 |

No ring campaign is caught by arm A alone in either world. At ring link 0.5 the same pairing gives,
with the main world's settings, both (40) → both 31, only C by behaviour 7, neither 2, and only C
by indicator (17) → still by indicator 8 (their link held), by behaviour 1, neither 8; with
stress-v1's, both (30) → both 19, behaviour 6, corroboration 1, neither 4, and only C by indicator
(24) → still by indicator 14, by behaviour 3, neither 7.

### What the ring-link numbers say

1. **Arm C catches fewer campaigns without the ring's link, but its lead over arm A does not
   shrink.** Breaking every ring link costs arm C 19 wave-2 catches with the main world's settings
   (110 → 91) and 20 with stress-v1's (91 → 71). It costs arm A as much or more (80 → 60, 46 → 23),
   so the gap is 30, 29 and 31 campaigns at ring link 1, 0.5 and 0 with the main world's settings,
   and 45, 45 and 48 with stress-v1's. The sign-flip p stays at 0.000031 or below, with d_s
   negative in no world.
2. **But the lead is not carried by the same campaigns.** Paired by campaign, most ring campaigns
   that arm C caught alone, with its first flag classified as an exact-indicator match, are missed
   by both arms once the link breaks:
   14 of 17 with the main world's settings and 13 of 24 with stress-v1's. Behaviour matches and
   corroboration still catch 3 and 11 of them. The class names the strongest evidence present at
   that flag, so it does not show that the indicator was needed: other evidence may have been
   present too. The ring's part of the lead survives for another
   reason: of the ring campaigns both arms caught with the link, arm A loses 20 of 40 and 23 of 30
   without it, and arm C still catches 15 of those 20 and 16 of those 23 through behaviour matches
   or corroboration, which makes them C-only catches. So the ring's extra catches stay about the
   same in number (17 → 18 and 27 → 30), but they are largely different campaigns.
3. **The rules lose the ring too.** Arm A has no memory, but its rules join accounts through a
   device or payee already seen on another account (`device_reuse`, `payee_reuse`). The ring's M1
   and FP-X gave them such a join on every ring campaign; without it arm A catches 20 of the 60
   ring campaigns with the main world's settings (40 before) and 7 with stress-v1's (30 before). In
   reuse-0-shown-ring-0, where no wave-2 campaign reuses anything, arm A catches 2 of 120.
4. **When every link breaks, memory still catches most ring campaigns; when half break, about half
   of the broken ones.** Arm C catches 38 and 37 of the 60 broken ring campaigns (63% and 62%) at
   ring link 0, but only 13 and 12 of the 26 broken ones (50% and 46%) at 0.5, against all 34
   campaigns whose link held at 0.5 and 57 of 60 with every link. None of its extra catches on a
   broken campaign came from an exact indicator: each came from a verified behaviour match (8 to 31
   per variant) or a corroboration by another account's case (0 to 6).
5. **The floor: no exact link anywhere.** In reuse-0-shown-ring-0 no wave-2 campaign reuses an
   exact indicator of wave 1, the oracle reference has nothing to know (50 → 50) and arm A catches
   2 of 120. Arm C catches 58 (37 of the ring's 60, 21 of the crews' 60), d_s > 0 in all 20 worlds,
   at the same benign false-positive cost as everywhere with every call shown (102 against 93 of
   2,680). So about half of wave 2 is still caught early when memory can recall only behaviour.
   [`docs/no-reuse.md`](no-reuse.md) looks closer at this variant: 54 of the 56 extra catches are one
   playbook, the help-desk reset, and code that goes through its own records without any search catches 61.
   With the study's model agents, counted before wave 3 and at their cutoffs of 89 and 88, memory catches 50 and the
   detector without it 6, with 88 and 96 of 2,680 genuine customers flagged ([its page](no-reuse-model.md)).
   That lead depends on the cutoff: at 72 and 80 both catch about the same.
6. **What lets memory catch campaigns without reused infrastructure is the repetition of
   playbooks.** A behaviour match needs a confirmed wave-1 campaign with the same steps, and a
   corroboration another account's recent case with the same steps: every wave-2 campaign runs a
   playbook that wave 1 also ran (the ring's A1 and A5 among them), and the three confirmed
   campaigns of a world cover some of them. The world fixes that choice; a wave 2 with new
   playbooks (as wave 3 has) would test something else. These are also development worlds with
   rules agents: nothing here was tuned on them, and they say nothing about the confirmatory arms.

So breaking the ring's link does not shrink arm C's lead over arm A in number, but it changes what
the lead is made of. Most campaigns that the link let arm C catch alone are now missed by both
arms; the lead holds because the rules lose their own joins on the ring at the same time, and arm C
keeps most of the ring campaigns the rules lose (15 of 20 and 16 of 23) through behaviour matches
and corroboration. Arm C's own recall of the ring falls from 95% (57 of 60) to 62-63% (37 or 38 of
60) without the link.

## Limits

- Development worlds of a variant, rules agents, FakeMeko: not the confirmatory setup, not a
  result, and no reported world was generated.
- Every value of a variant is a design choice. The vendor's 58% and 2.8% describe other
  organisations' call mixes, not this bank's.
- The variant leaves the ring's guaranteed link (except in the ring-link sweep), the 3 confirmed
  wave-1 campaigns, the benign traffic and the attack share (about 11% of events) as they are, and
  models neither mules inside the bank nor foreign destinations. Every wave-2 campaign repeats a
  playbook of wave 1, which is what lets behaviour recall work without reused infrastructure.
- Exact recall cannot add false positives here the way it could in a real bank: no genuine
  customer ever touches a remembered mule, device or caller number (see
  [`docs/world.md`](world.md), oracle check), so arm C's 9 to 13 extra flagged genuine customers
  come from other routes, such as a behaviour match or a corroboration on a genuine customer's
  steps. The hidden callers add one flagged genuine customer to arm A and four or five to arm C,
  through the withheld genuine calls.
- The oracle's threshold is calibrated in each world on the days before wave 2 (`rta world
  oracle`), not fitted on the tuning worlds, so its numbers compare only with each other.

## Follow-ups (proposals, not decisions)

- Mules inside the bank (P1) and destination countries (P6), each in a change of its own with new
  observables, as the research note proposes.
