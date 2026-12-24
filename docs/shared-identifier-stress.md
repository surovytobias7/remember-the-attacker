# When a genuine customer meets a remembered attacker identifier

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it.

After an analyst confirms an attack, the detector remembers the attacker's identifiers: the account that received
the stolen money (a **mule account**), the device, the phone number and the rented server. When one of them comes back,
that is an **exact match**, the strongest evidence that memory gives. In our simulated bank no genuine customer ever
touches one ([why](world.md#oracle-check)), so an exact match can never be a false alarm there. In a real bank it
can: a mule account also gets genuine payments, and many people share one VPN exit or one device. This page puts such
customers into the worlds and counts what memory does to them.

> **The question.** When some genuine customers use an identifier that memory holds, how many of them does the detector
> flag, and how many returning attackers does it still catch?

**The count has not been run yet.** This version of the page holds the rule only.

## The rule

Written and committed on 24 December 2026, before the code of the count was written and before anything was counted.

### Who collides, and how

A **collision** here is one genuine customer using one remembered identifier once, after the analyst's confirmation.

- **Who.** Genuine customers only: those whom no attack of the month targets. Each has one random draw, and collides
  when the draw is below the **share**: 0%, 1% or 5%. So everyone who collides at 1% also collides at 5%, in the same
  way. A customer without a suitable session after the confirmation cannot collide, so the real share is a little
  lower. The page gives the real numbers.
- **When.** In one of the customer's own sessions after the confirmation, each equally likely, up to the end of the
  month. We know of no source for how such uses are spread over time.
- **With what.** One of the identifiers of that kind that the analyst's confirmed attacks left, each equally likely.

There are three kinds:

| Kind | What happens | Why it looks like this |
|---|---|---|
| **Payee** | In one session the customer adds the mule account as a new payee, 1 to 15 minutes after the login, and pays it 1 to 20 minutes later. The sum and the kind of transfer are copied from a genuine first payment to a new payee in the same world, drawn at random, and stay within the customer's transfer limit | A mule is often an ordinary person's account, which also gets money for a sold bicycle or a share of the rent. The times are the generator's own for a new payee |
| **Exit** | One login and what follows it, up to the next login, comes from the attacker's server address. Everything an address lookup says is what it said for the attacker: a hosting provider, and the same country | A VPN provider rents servers where attackers rent them too. The detector remembers only addresses of hosting providers, so an exit that the lookup calls a VPN is never in its memory and cannot collide |
| **Device** | One session, with its later resumes, runs on the attacker's device instead of one that the customer had from the start. The customer confirms the login with their usual second factor, and the bank records a new device within a minute | A second-hand phone, a shared computer, or two devices with the same fingerprint. The bank asks for the second factor on every new device, and the generator records every new device like this |

Everything else in the session stays as it was, whatever else the customer does that day. The customer's other
sessions stay too. No other customer and no attacker changes.

**Which kind.** With shares of 1% and 5%, each kind that is possible for the customer is equally likely. No source gives
the real mix, so the kinds are also counted one by one: 5% with payees only, with exits only and with devices only. Of
the 20 worlds, 14 remember a server. The other six have no exit to collide with.

**Its own random stream.** The draws touch no draw of the generator. At 0% the world is the main world byte for byte,
and a test checks this, so no published number moves.

**Left out:** the attacker's caller number, a customer who meets the identifier many times, and a customer who used it
before the confirmation.

### What is counted

Development worlds 100 to 119 with the main world's settings, rules agents (fixed rules, no model), FakeMeko (our
offline stand-in for Meko). Attack waves 1 and 2 only, as on every page about development worlds: wave 3 is held out.
Genuine customers are counted over the whole month.

Three detectors:

- **without memory:** the rules alone;
- **with memory:** the same rules with arm C's memory;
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
4. for those flagged only because of the collision, what the trace gives as the reason: an exact match, a recalled
   pattern, another customer's case, or none, and whether the score would reach the cutoff without memory's points;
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
it, and 93 and 102 of 2,680 genuine customers flagged. We also looked at which identifiers the confirmed attacks left in the
20 worlds. And the scoring is fixed arithmetic, so some scores can be worked out by hand:

- An exact match alone gives 56: always a step-up, never a flag at 72.
- With a new payee and a payment of 500 euros or more it gives 71, **one point below the cutoff**.
- With a login on a new device that another customer has used it gives 71 too, and 76 once the bank has recorded the
  new device. So most device collisions will be flagged with memory.
- With a login from a hosting provider it gives 65, or 68 when the address is in another country, and more when the
  bank also checks the device there or the customer pays someone new.

So a payee collision is flagged only when something else in the last 48 hours looks unusual, and a cutoff one
point lower would flag many more. The rule keeps the cutoff at 72 because it was fixed before, and it counts the
highest scores for this reason.
