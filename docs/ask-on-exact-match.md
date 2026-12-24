# Asking instead of blocking when only an exact match speaks

**Exploratory.** An opt-in variant of the detector, off everywhere. The study, its arms and its cutoffs do not change.

After an analyst confirms an attack, the detector remembers the attacker's identifiers: the account that received the
stolen money (a **mule account**), the device, the phone number and the rented server. An **exact match** is one of
them coming back. [The count of customers who share one](shared-identifier-stress.md) found that this evidence is good
and the verdict is hard: a genuine customer who once meets such an identifier is usually blocked. This page tests a
milder answer.

> **The question.** If the detector asks for more proof when an exact match is all it has, how many genuine customers
> are spared a block, and how many attacks get through?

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
