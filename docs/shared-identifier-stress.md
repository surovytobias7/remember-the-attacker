# When a genuine customer meets a remembered attacker identifier

**Exploratory.** Not part of the study, and nothing changes for the detectors that the study compares.

After an analyst confirms an attack, the detector remembers the attacker's identifiers: the account that received
the stolen money (a **mule account**), the device, the phone number and the rented server. When one of them comes back,
that is an **exact match**, the strongest evidence that memory gives. In our simulated bank no genuine customer ever
touches one ([why](world.md#oracle-check)), so an exact match can never be a false alarm there. In a real bank it
can: a mule account also gets genuine payments, and many people share one VPN exit or one device. This page puts such
customers into the worlds and counts what memory does to them.

> **The question.** When some genuine customers use an identifier that memory holds, how many of them does the detector
> flag, and how many returning attackers does it still catch?

In short, with rules agents on 20 development worlds:

- **Memory's false alarms go up.** When 5% of the genuine customers meet a remembered identifier once, memory flags 170
  of 2,680 genuine customers instead of 102. The same rules without memory go from 93 to 99. At 1% it is 116 against 93.
- **It flags 74 of the 122 colliding customers and asks the other 48 for more proof.** None goes unnoticed. Nearly
  all of the 74 are blocked, not held for a check.
- **The kind matters.** Memory flags every customer on a remembered device, 61% of those who come through a remembered
  exit (the server address through which a VPN sends its users) and 31% of those who pay a remembered mule account.
- **It still catches as many returning attacks:** 110 of 120, against 80 without memory. With 5% colliding and a
  stricter cutoff that flags at most 1% of the genuine customers, it catches 97, against 41 without memory. A plain
  blocklist cannot keep to that 1% at all, because it blocks every customer who collides.

## The rule

Written and committed on 24 December 2026, before the code of the count was written and before anything was counted.

### Who collides, and how

A **collision** here is one genuine customer using one remembered identifier once, after the analyst's confirmation.

- **Who.** Genuine customers only: those whom no attack of the month targets. Each has one random draw, and collides
  when the draw is below the **share**: 0%, 1% or 5%. So everyone who collides at 1% also collides at 5%, in the same
  way. A customer without a suitable session after the confirmation cannot collide, so the real share is a little
  lower. The page gives the real numbers.
- **With what.** One of the identifiers of that kind that the analyst's confirmed attacks left, each equally likely.
- **When.** In one of the customer's own sessions after that identifier's confirmation, each equally likely, up to the
  end of the month. We know of no source for how such uses are spread over time.

There are three kinds:

| Kind | What happens | Why it looks like this |
|---|---|---|
| **Payee** | In one session the customer adds the mule account as a new payee, 1 to 15 minutes after the login, and pays it 1 to 20 minutes later. The sum and the kind of transfer are copied from a genuine first payment to a new payee in the same world, drawn at random, and stay within the customer's transfer limit | A mule is often an ordinary person's account, which also gets money for a sold bicycle or a share of the rent. The times are the generator's own for a new payee |
| **Exit** | One login and what follows it, up to the next login, comes from the attacker's server address. Everything an address lookup says is what it said for the attacker: a hosting provider, and the same country | A VPN provider rents servers where attackers rent them too. The detector remembers only addresses of hosting providers, so an exit that the lookup calls a VPN is never in its memory and cannot collide |
| **Device** | One session runs on the attacker's device instead of one that the customer had from the start, also when the customer comes back to it later. Only where the session's fingerprint changes later in the main world too, as after a browser update, what follows keeps that other fingerprint. The customer confirms the login with their usual second factor, if they have one, and the bank records a new device within a minute | A second-hand phone, a shared computer, or two devices with the same fingerprint. On a new device the bank asks every customer who has a second factor for it, and the generator records a new device like this |

Everything else in the session stays as it was, whatever else the customer does that day. The customer's other
sessions stay too. No other customer and no attacker changes.

**Which kind.** With shares of 1% and 5%, each kind that is possible for the customer is equally likely. No source gives
the real mix, so the kinds are also counted one by one: 5% with payees only, with exits only and with devices only. Of
the 20 worlds, 13 remember a server. The other seven have no exit to collide with.

**Its own random stream.** The draws touch no draw of the generator. At 0% the world is the main world byte for byte,
and a test checks this, so no published number moves.

**Left out:** the attacker's caller number, a customer who meets the identifier many times, and a customer who used it
before the confirmation.

**Corrected after the count,** where the text did not say exactly what the code does. No world and no number changed.
The rule first said that 14 worlds remember a server. It did not say that a few customers have no second factor (6 of
the 116 in the count with devices only), nor that a later change of fingerprint stays (7 of the 116). And it named the
session before the identifier: the identifier is drawn first, among those after whose confirmation the customer has a
suitable session. With exits, what has no address (card payments, support contacts) stays as it was.

### What is counted

Development worlds 100 to 119 with the main world's settings, rules agents (fixed rules, no model), FakeMeko (our
offline stand-in for Meko). Attack waves 1 and 2 only, as on every page about development worlds: wave 3 is held out.
Genuine customers are counted over the whole month.

Three detectors:

- **without memory:** the rules alone;
- **with memory:** the same rules with the full memory of the study's arm C: other customers' recent cases, and
  confirmed attacks with their steps and identifiers;
- **with a blocklist:** the rules alone, and besides them every event that touches a confirmed identifier is blocked.
  The list is the one that the [oracle check](world.md#oracle-check) uses.

**The cutoff is 72**, for all three. An event is **flagged** when its score reaches it, and is then held or blocked. 72
is the frozen cutoff of the rules, and the one that the [stress study](stress-worlds.md) fitted for them with memory on
the tuning worlds. It is not fitted again on worlds with collisions.

For each share and each kind:

1. returning attacks (wave 2) and first attacks (wave 1) caught before the harm;
2. genuine customers flagged;
3. among them the colliding ones: how many there are, how many are flagged, held or blocked, how many are asked
   for more proof only (a **step-up**, from a score of 50), and how many would be flagged in the world without
   collisions too;
4. for those flagged only because of the collision, what the **trace** (the detector's written record of each
   decision) gives as the reason: an exact match, a recalled pattern (the steps of a confirmed attack), another
   customer's case, or none, and whether the score would reach the cutoff without memory's points;
5. the highest score of each colliding customer, because one cutoff can hide how close it was;
6. whether memory keeps the study's margin for false alarms: at most one percentage point more genuine customers
   flagged than without memory.

**At stricter cutoffs,** as in [the results](results.md#at-stricter-cutoffs-exploratory-no-test): for each detector
the lowest cutoff at which at most 1%, 2% or 5% of genuine customers are flagged, over the 20 worlds together, and the
returning attacks caught there.

**All of it is reported, whatever it shows.** If it is bad for memory, the detector does not change here. The page
then says what the numbers suggest as a next step.

### What we knew before counting

This rule is not blind. The published numbers at 0% are known: 80 returning attacks of 120 without memory, 110 with
it, and 93 and 102 of 2,680 genuine customers flagged. We also looked at which identifiers the confirmed attacks left
in the 20 worlds. And the scoring is fixed arithmetic, so some scores can be worked out by hand:

- An exact match alone gives 56: always a step-up, never a flag at 72.
- With a new payee and a payment of 500 euros or more it gives 71, **one point below the cutoff**.
- With a login on a new device that another customer has used it gives 71 too, and 76 once the bank has recorded the
  new device. So most device collisions will be flagged with memory.
- With a login from a hosting provider it gives 65, or 68 when the address is in another country, and more when the
  bank also checks the device there or the customer pays someone new.

So a payee collision is flagged only when something else in the last 48 hours looks unusual, and a cutoff one
point lower would flag many more. The rule keeps the cutoff at 72 because it was fixed before, and it counts the
highest scores for this reason.

## The result

Counted on 24 December 2026, after the rule's commit, with `uv run rta collisions`. All counts, also for each world,
are in [`docs/results/shared-identifier-stress.json`](results/shared-identifier-stress.json). At 0% the numbers
published before come out again.

### At the cutoff of 72

Three numbers in a cell: without memory / with memory / with a blocklist.

| Share | Colliding | Returning attacks caught, of 120 | Genuine customers flagged, of 2,680 |
|---|---|---|---|
| 0% | 0 | 80 / 110 / 102 | 93 (3.5%) / 102 (3.8%) / 93 (3.5%) |
| 1% | 23 | 80 / 110 / 102 | 93 (3.5%) / 116 (4.3%) / 116 (4.3%) |
| 5% | 122 | 80 / 110 / 102 | 99 (3.7%) / 170 (6.3%) / 210 (7.8%) |
| 5%, payees only | 122 | 80 / 110 / 102 | 96 (3.6%) / 134 (5.0%) / 210 (7.8%) |
| 5%, exits only | 79 | 80 / 110 / 102 | 99 (3.7%) / 145 (5.4%) / 168 (6.3%) |
| 5%, devices only | 116 | 80 / 110 / 102 | 99 (3.7%) / 213 (7.9%) / 205 (7.6%) |

Not everyone below the share has a session in which to collide: 23 customers are 0.9% of all genuine customers, 122
are 4.6%, and the 79 with exits, from 13 worlds only, are 2.9%.

First attacks caught do not change with the share either: 49, 53 and 51 of 100. A collision does not help or hide an
attacker here. And the others seem not to pay for it: among the genuine customers who do not collide, each detector
flags as many as without collisions (we compared how many, not who).

The study's margin allows memory one percentage point more flagged customers than the rules. At a share of 1% memory
keeps it (23 customers more, 0.9 points). At 5% it does not (71 more, 2.6 points), nor with any one kind alone.

### What happens to the customers who collide

| Share | Colliding | Flagged without memory | Flagged with memory | Flagged with a blocklist | Step-up only, without memory | Step-up only, with memory |
|---|---|---|---|---|---|---|
| 1% | 23 | 0 | 14 | 23 | 10 | 9 |
| 5% | 122 | 11 | 74 | 122 | 42 | 48 |
| 5%, payees only | 122 | 8 | 38 | 122 | 24 | 84 |
| 5%, exits only | 79 | 10 | 48 | 79 | 16 | 31 |
| 5%, devices only | 116 | 10 | 116 | 116 | 69 | 0 |

- **With memory nobody passes unnoticed.** Every colliding customer is flagged or gets a step-up. Without memory 69
  of the 122 at 5% get neither.
- **A flag is nearly always a block.** Of the 74, memory blocks 73 and holds 1. The detector may block when two of its
  four channels (login, device, transaction, support) look risky, or when the case matches a confirmed attack. One
  exact match is enough for that.
- **Memory decides.** 6 of the 74 are flagged in the world without collisions too. The other 68 are flagged only
  because of the collision. The trace names the exact match for all 68, and without the points for memory none of
  them would reach the cutoff.
- **Devices are the worst case.** For 97 of the 111 customers whom memory flags only because of the device, the
  trace shows, beside the exact match, no other signal than a device that is new to them and known from another
  customer. An ordinary login on a second-hand phone looks like that when its last owner was a customer too.
- **Payees are close to the cutoff.** With payees only, 64 of the 122 customers stop at a score of exactly 71. A
  cutoff of 71 instead of 72 would flag 102 of them, not 38.

One device customer, as the trace tells it (world 100 at 5%, picked after the count because nothing else is in the
case; without memory the customer's highest score is 46):

> login risk 34: login or setup on a device new to the account; device already used by another account; device risk 19:
> device already used by another account; confirmed patterns: pattern-1 by indicator

Score 76, action: block. A confirmed pattern is a confirmed attack that memory holds, and "by indicator" means an
exact match with it.

### At stricter cutoffs

Returning attacks caught, of 120, at the lowest cutoff that flags at most this share of all genuine customers:

| Share | Detector | At most 1% flagged | At most 2% flagged | At most 5% flagged |
|---|---|---|---|---|
| 0% | without memory | 41 (cutoff 83) | 63 (cutoff 79) | 80 (cutoff 72) |
| 0% | with memory | 100 (cutoff 83) | 100 (cutoff 83) | 110 (cutoff 72) |
| 0% | with a blocklist | 97 (cutoff 83) | 102 (cutoff 79) | 102 (cutoff 72) |
| 1% | without memory | 41 (cutoff 83) | 63 (cutoff 79) | 80 (cutoff 72) |
| 1% | with memory | 99 (cutoff 84) | 100 (cutoff 83) | 110 (cutoff 72) |
| 1% | with a blocklist | 95 (cutoff 90) | 97 (cutoff 83) | 102 (cutoff 72) |
| 5% | without memory | 41 (cutoff 83) | 55 (cutoff 80) | 80 (cutoff 72) |
| 5% | with memory | 97 (cutoff 85) | 100 (cutoff 83) | 108 (cutoff 77) |
| 5% | with a blocklist | not possible | not possible | 97 (cutoff 83) |
| 5%, payees only | with memory | 99 (cutoff 84) | 100 (cutoff 83) | 110 (cutoff 72) |
| 5%, exits only | with memory | 97 (cutoff 85) | 100 (cutoff 83) | 109 (cutoff 75) |
| 5%, devices only | with memory | 87 (cutoff 87) | 99 (cutoff 84) | 105 (cutoff 80) |

- **A higher cutoff takes most of the damage back.** Most genuine customers who collide reach a middling score, and
  most returning attackers a higher one. At 5% collisions memory needs a cutoff of 77 instead of 72 to flag at most
  5% of the genuine customers, and still catches 108 instead of 110.
- **Memory's lead stays** at 5% collisions: 97 against 41 with at most 1% flagged, 100 against 55 with at most 2%, and
  108 against 80 with at most 5%.
- **With devices only it costs more:** memory then catches 87, 99 and 105. It is still far more than the rules alone
  catch without any collision: 41, 63 and 80.
- **A plain blocklist has no such way out.** It blocks an exact match whatever the cutoff, so no cutoff spares a
  customer who collides.
- The caveat of [the same table in the results](results.md#at-stricter-cutoffs-exploratory-no-test) holds here too:
  these cutoffs are read off the worlds on which they are scored.

## What the numbers suggest

An exact match is good evidence and a bad verdict. Here it lets the detector block a customer after one ordinary
login on a device that an attacker once used, where asking for more proof would do. The score even counts that one
fact more than once: as an exact match, and as a device that another customer has used, in two channels. A next step
to test: an exact match alone, with signals that only repeat it, asks for more proof (a step-up) or holds the event
for an analyst, and allows a block only together with a second kind of evidence. The device needs this most. It has a
price that this page does not measure: of the 30 returning attacks that only memory catches in these worlds, 22 had
an exact match in the case ([the stress study](stress-worlds.md#where-memorys-catches-come-from)), and a step-up does
not count as a catch. The cutoff would also have to be fitted on worlds with collisions. Nothing of this is changed
here. [An opt-in variant](ask-on-exact-match.md) that asks for more proof has since been counted on the same worlds.

## Limits

- **The shares are made up.** We know no source for how often a genuine customer meets a remembered identifier, how
  the three kinds mix, or when it happens. Read the table as "if it is this often, then this follows".
- **Once per customer.** Someone who uses the same VPN exit every day has a new chance of a false alarm each time.
  This count is too kind to memory there. A bank would also take an identifier off its list after a complaint. This
  detector never does.
- **Rules agents, not Claude.** The [study's numbers](results.md) with memory come from model agents and another
  cutoff. What they do with such customers is not measured.
- **Development worlds and FakeMeko.** No reported world was built or read, and nothing ran on live Meko. An exact
  match never comes from Meko: the detector keeps the identifiers in its own process.
- **Payments here are large.** In these worlds 69% of the genuine first payments to someone new are 500 euros or more,
  so that the size of a payment does not give an attacker away. With smaller sums fewer payees would come near the
  cutoff.
