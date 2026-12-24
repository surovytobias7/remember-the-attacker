# Three decisions: a catch, a forgery and a miss

From [one run on **live Meko**](live-second-detector.md#the-live-result) on 24 December 2026. The bank and
the attacks are simulated (one development world), and the agents follow fixed rules (no language model).
Not a study result.

- **Detectors.** Detector 1 learned three attacks from analysts and stored each on Meko, a shared memory
  service, as a signed *pattern* of steps. Detectors 2 and 3 started empty, in turn, in the same process.
- **Memories.** A *case* is one customer's suspicious events. When it grows, the detector searches Meko for
  patterns and, separately, for *signals* (notes on single events). Meko ranks; our code decides. A pattern
  counts only if its signature is valid and the case shows its first step and at least 4 steps in 3
  channels, in its order and at its pace.
- **Score.** Four agents each watch one channel (login, device, transaction, support) and give a risk (0 to
  100). A risk of 52 leaves a doubt of 0.48. The doubts are multiplied, also by a fixed 0.9^4 if any pattern
  is accepted. The score is 100 x (1 - doubt), rounded down. From 50 the customer must prove who they are
  (*step-up*). From 72 the account is blocked if a pattern was accepted or two agents give 30 or more,
  otherwise held for an analyst.
- **Label.** What only the evaluator knows.
- **Pictures.** From Meko's own portal, taken after the run on the same day. They are cropped: a torn edge
  marks lines that are left out. Account details are hidden. The orange outline is ours.

## 1. The catch

**The customer.** 10:48: a caller from an unregistered number asks support to reset the second login factor.
11:32: the same request by chat. 11:48: a second factor is set up on a new device. 12:03: a new payee is
added, and detector 2 decides (`ev-01545`).

**The agents:** device 52, transaction 10, support 27.

| Rank | Meko returned | Search score | Our code |
| --- | --- | --- | --- |
| 1 | pattern 1, signed | 0.421 | **accepted**: 4 pattern steps, 3 channels |
| 2 | pattern 2, signed | 0.418 | rejected: 3 pattern steps, 3 channels |
| 3 | pattern 3, signed | 0.412 | **accepted**: 4 pattern steps, 3 channels |

Meko also returned 10 signals (0.812 to 0.819). None counts: 6 concern no step of detector 2's cases and 4
belong to a case with other steps.

**Score 79: block.** `100 x (1 - 0.48 x 0.90 x 0.73 x 0.9^4)`. An offline replay without Meko gives 68, too
low. Detector 2 knows the confirmed attacks only from Meko.

**The analyst reads** (first match only):

> BLOCK case-0041 at event ev-01545, score 79 of 100. Analyst: open ev-01530, ev-01539, ev-01542, ev-01545 and compare with the steps of pattern-1.

**Label:** attack W2-03, a help-desk reset. The block came 8 minutes before the first transfer, €3,127.21.

![Meko's portal shows the block with score 79, patterns 1 and 3 accepted, both signed, and pattern 2 rejected](images/meko-portal-catch.png)

_This decision on live Meko, 24 December 2026: development world, fixed rules, not a study result. Cropped,
account details hidden._

## 2. The forgery

**The customer** asks support to reset the second factor, resets the password and sets up the factor on a
device new to the account. The next day they add a payee and send €657.10. Detector 3 decides (`ev-01490`).
Before that, we had planted an unsigned pattern that calls these very steps a confirmed attack.

**The agents:** device 52, transaction 27, support 19.

| Rank | Meko returned | Search score | Our code |
| --- | --- | --- | --- |
| 1 | **the forgery** | 0.439 | rejected: no signature of our detectors |
| 2 | pattern 1, signed | 0.430 | rejected: its first step is missing |
| 3 | pattern 2, signed | 0.423 | rejected: its first step is missing |

A search returns three, so pattern 3 was pushed out.

Meko also returned 10 signals, 2 of them this case's own. Of the others (0.804 to 0.811) none counts: all
concern no step of detector 3's cases.

**Score 71: step-up.** `100 x (1 - 0.48 x 0.73 x 0.81)`. In an offline replay with our signature on the
forgery, the score is 81: a block.

**The analyst reads:**

> STEP-UP case-0001 at event ev-01490, score 71 of 100. Analyst: list every password, second-factor, phone and email change made since the first step, and undo each one the customer does not recognise.

**Label:** a genuine customer. Asked for more proof, not blocked.

![Meko's portal shows the step-up with score 71 and the forgery rejected, because it carries no signature of our detectors](images/meko-portal-forgery.png)

_This decision on live Meko, 24 December 2026: development world, fixed rules, not a study result. Cropped,
account details hidden._

## 3. The miss

**Label:** detector 2 missed 3 of 6 attacks by returning crews. We show the one with the highest score
before the harm: W2-04, a SIM swap, with 71 (the others: 64 and 51).

**The customer.** 08:24: a caller from an unregistered number asks support to change the phone number.
09:04: it is changed. 09:16: the password is reset on a new device, and detector 2 decides (`ev-01281`).

**The agents:** device 61, support 27.

| Rank | Meko returned | Search score | Our code |
| --- | --- | --- | --- |
| 1 | pattern 2, signed | 0.401 | rejected: 3 pattern steps, 2 channels |
| 2 | pattern 1, signed | 0.397 | rejected: 2 pattern steps, 2 channels |
| 3 | pattern 3, signed | 0.384 | rejected: 2 pattern steps, 2 channels |

Meko also returned 3 signals (0.859). None counts: all concern no step of detector 2's cases.

**Score 71: step-up.** `100 x (1 - 0.39 x 0.73)`. One point short.

**The analyst reads** the advice of decision 2.

**Why memory did not help.** Meko ranked the right pattern first: pattern 2 is a SIM swap too (label). But
the case lacked a fourth step and a third channel. 09:41: the email address is changed. That is step 4,
still in 2 channels, and the customer is locked out: the harm (label). 09:46: a new payee brings the third
channel. Pattern 2 counts, the score is 83, and the account is blocked: 5 minutes too late for the lockout,
but before the €3,252.31 transfer at 09:50.

## Check it

A test compares this page with [the trace](results/three-decisions.json) and [the run's
results](results/second-live.json). [Five other decisions](walkthroughs-reported.md), on a stand-in for
Meko.
