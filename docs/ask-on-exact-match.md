# Asking instead of blocking when only an exact match speaks

**Exploratory.** An opt-in variant of the detector, off everywhere. The study, its arms and its cutoffs do not change.

After an analyst confirms an attack, the detector remembers the attacker's identifiers: the account that received the
stolen money (a **mule account**), the device, the phone number and the rented server. An **exact match** is one of
them coming back. [The count of customers who share one](shared-identifier-stress.md) found that this evidence is good
and the verdict is hard: a genuine customer who once meets such an identifier is usually blocked. This page tests a
milder answer.

> **The question.** If the detector asks for more proof when an exact match is all it has, how many genuine customers
> are spared a block, and how many attacks get through?

In short, on 20 development worlds with rules agents:

- **Most of the damage goes away.** When 5% of the genuine customers meet a remembered identifier once, the variant
  flags 124 of 2,680 instead of 170. Without memory it is 99. Of the 122 customers who meet one, it blocks 26 instead
  of 73.
- **Three attacks are lost.** It catches 107 returning attacks of 120 instead of 110. Without memory it is 80. All
  three are then blocked only at the transfer that does the harm, which the study does not count as a catch.
- **The hidden price is time.** Of the 160 attacks that both catch, it catches 103 later. The first flag comes 24
  minutes before the harm in the middle case, not 39.
- **It is no clear win over a stricter cutoff.** Raising today's cutoff from 72 to 77 flags 119 customers and catches
  108 returning attacks, but fewer of all attacks: 153 against 160. At 1% colliding customers a cutoff of 75 does
  better than the variant.
- **The spared customers are asked, not left alone.** And the simulation cannot say who would pass.

## The rule

Written and committed on 24 December 2026, before the code of the variant and the count were written and before
anything was counted. Point 5 was added in a second commit, also before any code: the first text forgot the case that
a customer meets two remembered identifiers.

### This is not an independent test

The idea comes from the result of that count, and it is counted here **on the same development worlds, 100 to 119**,
with the same colliding customers. So a good result here is a reason to test the variant on new worlds, and no proof
that it works. We knew before writing the rule:

- with 5% of the genuine customers colliding, memory at the cutoff 72 flags 170 of 2,680 genuine customers, against 99
  without memory and 102 with memory when nobody collides;
- it flags 74 of the 122 colliding customers and blocks 73 of them, and 68 are flagged only because of the collision;
- for most customers on a remembered device, the trace shows nothing but a device that is new to them and known from
  someone else;
- memory catches 110 of 120 returning attacks, against 80 without it and 102 with a plain blocklist, and 22 of the 30
  extra catches had an exact match in the case.

We had not counted how much other evidence those 22 attacks showed. No version of the variant was tried before this
text.

### When the detector asks

The detector works in **cases**: the unusual signs of one customer in the last 48 hours, in four channels (login,
device, transaction, support). The **score** joins the signs of each channel with memory's points. From the cutoff of
72 it **flags** the event: a hold or a block. The variant changes no score. It only turns a hold or a block into a
**step-up**, the detector's existing request for more proof, and only when all five of these hold:

1. **The match carries the event.** The case has an exact match, and without the points for it the score stays below
   the cutoff.
2. **No confirmed attack's steps.** The customer's steps have not also followed a confirmed attack (a **behaviour
   match**).
3. **Not two channels of the customer's own.** Fewer than two channels reach a risk of 30 from the customer's **own**
   signs. A sign is not their own when the matched identifier already says it, see the table below.
4. **Nothing new since the question.** After the first question of a case, no later event has shown an own sign that
   the case did not show when the question was asked.
5. **One identifier.** The case has matched one remembered identifier, not two different ones.

If one of them fails, the detector does what it does today, for the rest of the case. A case ends as today, after 48
hours without a new sign.

| Remembered identifier | What it already says, when the sign is on an event that uses it |
|---|---|
| Device | the device is new to the customer; another customer has used it |
| Mule account | a new payee was added; another customer has added it |
| Server | the address belongs to a hosting provider; it is outside the home country |
| Phone number | the number is not the customer's; it was heard about another customer |

Everything else is the customer's own: how they log in, the size of a payment, a changed password or phone number, a
call about them, denied prompts, and the same signs on another device, payee, address or number.

**Why this and not something else.** Nothing here is a number we chose for this page.

- The detector already has a rule for when it may block. It needs a confirmed attack, or two channels that each reach
  30. The exact match alone counts as the first, so today it switches the second off. The variant puts the second
  back: **an exact match alone no longer counts as proof of a confirmed attack; the same steps do, and so do two
  channels.**
- Whoever uses a remembered identifier for the first time raises signs of the table, whatever else they do. Counting
  them as a second kind of evidence would count one fact twice.
- Another customer's unconfirmed case does not count as a second kind of evidence, because it never allows a block
  today.
- Point 1 means that whatever the rules flag from the customer's signs alone stays flagged.
- Point 4 is what a bank would do: it asked because of one fact, and a further step, such as a large payment or a changed
  password, is a second one. The opt-in [reassessment](v2-novel-detection.md) of step-ups follows the same idea.
- Point 5: one shared identifier can be a coincidence. A device and a mule account of remembered attackers in one case
  are two facts. **This point cannot cost the variant anything here:** in these worlds a colliding customer meets one
  identifier only, by construction. In a bank a household could meet two.
- An ordinary step-up from a score of 50, before the cutoff is reached, does not count as the question of point 4. The
  variant replaces only flags, so its question begins where the first flag would be.

**Two secondary variants,** named now and reported whatever they show. Neither replaces the main one:

- **without point 4:** only points 1, 2, 3 and 5. It shows what the watch after the question is worth;
- **one sign is enough:** in point 3, own signs with a total weight of 4 in any channels, instead of two channels at
  30. That is the weight from which the detector opens a case at all.

The own signs are weighed by the fixed rules, so the variant is defined for rules agents only, not for model agents.

### What a step-up means in this simulation

**Nobody answers it.** The events of a world are fixed in advance ([the
protocol](evaluation-protocol.md#what-each-arm-sees) calls it an open-loop replay). Neither a step-up nor a block
changes what follows. No event says that a customer was asked, passed or failed, and no cost is attached.

- **Genuine customers** neither pass nor fail. In a bank some would fail or give up.
- **Attackers** neither pass nor fail. The study never counts a step-up as a catch, as if every attacker passed. The
  main count here does the same. It is the hardest reading for the variant.
- **Money** moves in the fixed events, whatever the detector answers. An attack is **caught** only when an event
  before the harm is flagged. The harm is the first transfer of at least 500 euros to the attacker's payee, or the
  moment when the customer has lost the password or second factor and both the phone number and the email. A flag on
  that very event is counted apart. Smaller payments before it are not counted as harm.
- So "if the proof fails, block" cannot be shown here. The variant would do it, but no event ever reports a failure.
- **A step-up is not free.** Every number of flagged customers stands beside the number of customers who are asked.

One more reading, as a **best case** and never as the result: every attacker who cannot answer fails, and a failed
answer stops the attack. The generator says which second factors an attacker holds. A phishing site relays the
text-message codes of a customer who uses them, a SIM swap receives them, and a help-desk attacker enrols a push app
of their own. These attackers pass. So does, in this reading, whoever attacks a customer without a second factor,
because there is nothing to ask for. Everybody else fails. This holds for the step-ups of every detector, not only the
variant's. [The results](results.md#still-not-reported) explain why the study itself has no such count: the protocol
does not say what a step-up asks for. The reading is an assumption of this page.

### What is counted

Worlds 100 to 119 with 0%, 1% and 5% colliding customers, made by the code of the earlier count. Rules agents (fixed
rules, no model), FakeMeko (our offline stand-in for Meko), cutoff 72, attack waves 1 and 2. Six detectors:
**today's** with memory, the **variant**, the two secondary variants, **without memory**, and the **blocklist** (the
rules, and a block on every event with a confirmed identifier). For each:

1. **returning attacks** (wave 2, 120) and **all attacks** (waves 1 and 2, 220) caught before the harm;
2. **when:** all 220 attacks by their first flag: before the harm, on the harmful event, only after it, or never; and
   for attacks that today's detector and the variant both catch, how many the variant catches later;
3. **genuine customers** (2,680; those whom no attack of the month targets) flagged, and among them **blocked** at
   least once and **held** only;
4. genuine customers **asked for proof** at least once, those only asked and never flagged, and the number of
   step-ups;
5. the same for the **colliding** customers, and how many of the asked have no second factor;
6. **each attack that the variant loses** and today's detector catches: the matched identifier, the customer's own
   signs, what the variant did instead, and whether the attacker could have answered;
7. the best case above.

A customer can be both asked and flagged, at different times. Only what happens on genuine events counts for genuine
customers.

### What would speak against the variant

It can only lose catches and spare customers, never the reverse, because it only turns flags into questions. So the
price decides. With 5% colliding, any one of these speaks against it:

- it catches **fewer than 102** returning attacks. That is what a plain blocklist catches, which would mean that the
  exact matches are worth less inside the variant than in a list;
- it still flags **more than 26** genuine customers more than the rules without memory. That is the study's margin of
  one percentage point, which today's detector misses with 71.

Without colliding customers the variant can hardly spare anybody, so each attack it loses at 0% is a plain loss. The
page says how many there are. If neither line is crossed, that is a reason to test it on worlds that did not suggest
it. It is no reason to switch it on.

## The result

Counted on 24 December 2026 with `uv run rta askfirst`, which needs no key and no network and takes about two minutes.
All counts, also for each world, are in [`docs/results/ask-on-exact-match.json`](results/ask-on-exact-match.json).
Today's detector, the rules without memory and the blocklist give the numbers of the earlier count again.

### Attacks and customers

"Asked" are the customers who get at least one step-up. Most of them get it from every detector, collision or not. At
5% the variant makes 2,563 step-ups on genuine customers, against 2,396 today.

| Share | Detector | Returning attacks caught, of 120 | All caught, of 220 | Genuine customers flagged, of 2,680 | Blocked | Held only | Asked |
|---|---|---|---|---|---|---|---|
| 0% | today, with memory | 110 | 163 | 102 | 88 | 14 | 555 |
| 0% | **variant** | 107 | 160 | 102 | 88 | 14 | 555 |
| 0% | variant without point 4 | 94 | 147 | 102 | 88 | 14 | 555 |
| 0% | variant, own weight 4 is enough | 109 | 162 | 102 | 88 | 14 | 555 |
| 0% | without memory | 80 | 129 | 93 | 77 | 16 | 555 |
| 0% | with a blocklist | 102 | 153 | 93 | 77 | 16 | 555 |
| 1% | today, with memory | 110 | 163 | 116 | 102 | 14 | 572 |
| 1% | **variant** | 107 | 160 | 106 | 92 | 14 | 575 |
| 1% | variant without point 4 | 94 | 147 | 102 | 88 | 14 | 575 |
| 1% | variant, own weight 4 is enough | 109 | 162 | 108 | 94 | 14 | 574 |
| 1% | without memory | 80 | 129 | 93 | 77 | 16 | 562 |
| 1% | with a blocklist | 102 | 153 | 116 | 100 | 16 | 557 |
| 5% | today, with memory | 110 | 163 | 170 | 157 | 13 | 640 |
| 5% | **variant** | 107 | 160 | 124 | 110 | 14 | 655 |
| 5% | variant without point 4 | 94 | 147 | 109 | 95 | 14 | 655 |
| 5% | variant, own weight 4 is enough | 109 | 162 | 128 | 114 | 14 | 649 |
| 5% | without memory | 80 | 129 | 99 | 82 | 17 | 585 |
| 5% | with a blocklist | 102 | 153 | 210 | 195 | 15 | 562 |

- **Neither line of the rule is crossed, one of them barely.** The variant catches 107, and the line was 102. It flags
  25 genuine customers more than the rules without memory, and the line was 26. With two customers more it would have
  spoken against the variant.
- **Without colliding customers it only costs.** It spares nobody, loses the same three attacks and catches the others
  as late.
- **Point 4 is worth 13 returning attacks.** Without the watch after the question the variant catches 94, fewer than
  the blocklist. The watch costs 15 genuine customers at 5%.
- **The lower bar in point 3 is close.** If own signs with a total weight of 4 are enough, in any channels, the
  detector loses one attack instead of three and flags 128 customers instead of 124. We do not switch to it here: it
  was named as secondary. The rule calls it "one sign is enough", which is a wrong name: no sign weighs more than 3,
  so it takes at least two. The tables call it "own weight 4 is enough".

### The customers who collide

| Share | Colliding | Detector | Flagged | Blocked | Held only | Asked | Asked, never flagged |
|---|---|---|---|---|---|---|---|
| 1% | 23 | today, with memory | 14 | 14 | 0 | 20 | 9 |
| 1% | 23 | **variant** | 4 | 4 | 0 | 23 | 19 |
| 1% | 23 | variant without point 4 | 0 | 0 | 0 | 23 | 23 |
| 1% | 23 | variant, own weight 4 is enough | 6 | 6 | 0 | 22 | 17 |
| 1% | 23 | without memory | 0 | 0 | 0 | 10 | 10 |
| 1% | 23 | with a blocklist | 23 | 23 | 0 | 5 | 0 |
| 5% | 122 | today, with memory | 74 | 73 | 1 | 106 | 48 |
| 5% | 122 | **variant** | 28 | 26 | 2 | 121 | 94 |
| 5% | 122 | variant without point 4 | 13 | 11 | 2 | 121 | 109 |
| 5% | 122 | variant, own weight 4 is enough | 32 | 30 | 2 | 115 | 90 |
| 5% | 122 | without memory | 11 | 9 | 2 | 51 | 42 |
| 5% | 122 | with a blocklist | 122 | 122 | 0 | 28 | 0 |

Of the 28 whom the variant still flags at 5%, 19 showed a new sign after the question, such as a payment to a new
payee, 4 are flagged by the score without the match, and 5 have no exact match in the case at that moment. Everyone
else who does not collide is treated as before.

### When the attacks are caught

All 220 attacks by their first flag. The numbers are the same at every share of colliding customers.

| Detector | Before the harm | On the harmful event | Only after it | Never |
|---|---|---|---|---|
| today, with memory | 163 | 20 | 11 | 26 |
| **variant** | 160 | 23 | 11 | 26 |
| variant without point 4 | 147 | 36 | 11 | 26 |
| variant, own weight 4 is enough | 162 | 21 | 11 | 26 |
| without memory | 129 | 48 | 11 | 32 |
| with a blocklist | 153 | 24 | 11 | 32 |

Of the 160 attacks that today's detector and the variant both catch, the variant catches 103 later. The middle case
falls from 39 to 24 minutes before the harm. Nothing in this study rewards an early catch, so the loss does not show
in the counts above. (Over all 163 attacks that today's detector catches, its middle case is 38 minutes.) In a bank
these minutes are when an analyst could call the customer.

### The three lost attacks

| World | Attack | Remembered identifier | The customer's own signs before the harm | Today flags it | First flag of the variant | Could the attacker answer? |
|---|---|---|---|---|---|---|
| 103 | W2-05 (A2) | mule account | outside the home country, hosting provider, transfer limit changed, new device | 16 min before the harm | the harmful transfer | yes |
| 108 | W2-03 (A5) | mule account | credential change after a support call, credential change, new device, sensitive support call, unknown caller number | 5 min before the harm | the harmful transfer | yes |
| 109 | W2-02 (A1) | device | new payee, password-only login on a new device | 34 min before the harm | the harmful transfer | nothing to ask for |

- **World 103:** the attacker signs in through a phishing site and pays a remembered mule account. Only the login
  channel reaches 30: the same signs on the new device give 27, and a raised limit gives 10. The question came with
  the last event before the transfer, so nothing could follow it.
- **World 108:** a help-desk attacker. The credential signs count as one channel, and the support call falls just
  short of the 30 that a second one needs. Without the match the score is 71, one point below the cutoff. Here too the
  question came last.
- **World 109:** a customer without a second factor, on a remembered device. The question came 34 minutes before the
  harm, and the attacker then added a payee. It did not count as new: the customer had added one of their own the
  evening before, so the case already showed that sign. This is a weakness of point 4. The bank could not even ask for
  a second factor here.

In all three the variant asks before the harm and blocks the transfer itself. In the first two the attacker holds the
second factor and would pass the question.

### If attackers had to answer

The best case of the rule: whoever cannot answer is stopped. The generator also says that a session thief holds a
signed-in session, and the code would count that as an answer. The rule does not mention it, and no such attack is in
waves 1 and 2, so no number depends on it.

| Detector | Returning attacks stopped, of 120 | All stopped, of 220 |
|---|---|---|
| today, with memory | 111 | 171 |
| **variant** | 108 | 168 |
| variant without point 4 | 95 | 155 |
| variant, own weight 4 is enough | 110 | 170 |
| without memory | 83 | 139 |
| with a blocklist | 104 | 162 |

It changes little, and it does not bring the lost attacks back, because none of these three attackers would fail.

### Added after the first count

Two numbers were not in the rule. They change nothing above. The review of the code then found that a sign was set
aside for any remembered identifier on its event, not only for one that the case had matched, as point 3 says. The
code now follows the rule. No count changed.

- **What ended the question.** Of the 107 returning attacks, 27 are caught because of a new sign after the question,
  57 because the score without the match reached the cutoff, 15 before the case had an exact match, 4 by a behaviour
  match and 4 by a second identifier. So at most these last 4 depend on point 5, which cannot cost anything in these
  worlds. When several points failed at once, the first in this order is named: score, behaviour, second identifier,
  two channels, new sign. The two channels of point 3 are never named: here they never decided alone.
- **A higher cutoff instead.** The simplest rival is today's detector with the lowest cutoff that flags no more
  genuine customers than the variant:

| Share | Detector | Cutoff | Genuine customers flagged | Returning attacks caught | All attacks caught | First flag, minutes before the harm (median) |
|---|---|---|---|---|---|---|
| 0% | **variant** | 72 | 102 | 107 | 160 | 24 |
| 0% | today, with memory | 72 | 102 | 110 | 163 | 38 |
| 1% | **variant** | 72 | 106 | 107 | 160 | 24 |
| 1% | today, with memory | 75 | 90 | 109 | 160 | 39 |
| 5% | **variant** | 72 | 124 | 107 | 160 | 24 |
| 5% | today, with memory | 77 | 119 | 108 | 153 | 28 |

These cutoffs are read off the same worlds, as the idea of the variant was. At 1% the cutoff is the better answer. At
5% the two are close on returning attacks, and the variant keeps more of the others.

## What this means

An exact match alone need not block anybody. Most customers whom memory blocks for one coincidence can be asked
instead, and few attacks are lost before the harm. But the three attacks, the lost minutes and a cutoff that does
nearly as well are reasons not to call it better. A fair next test needs new worlds, a detector whose cutoff is fitted
again for both ways, and answers to the questions. The variant stays off.

## Limits

- **The same worlds.** They suggested the variant. The result is development evidence, not an independent test.
- **Nobody answers.** The count treats every attacker as if they passed and says nothing about customers who fail. 8
  of the 121 colliding customers who are asked at 5% have no second factor to be asked for.
- **Made-up shares, one collision each.** We know no source for how often customers share an identifier. Someone who
  meets two identifiers, or the same one every day, is not in these worlds.
- **Rules agents and FakeMeko.** Nothing here says what the study's model agents would do. Nothing ran on live Meko,
  no model was called, and no reported world was built or read.
- **One cutoff.** Everything is counted at 72.
