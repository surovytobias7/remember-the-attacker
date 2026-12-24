# Three decisions: a catch, a forgery and a miss

From [one run on **live Meko**](live-second-detector.md#the-live-result) on 24 December 2026. The bank, its
customers and the attacks are simulated (one development world). The agents follow fixed rules, not a
language model. Examples, not a study result.

- **Detectors.** Detector 1 stored on Meko the steps of three attacks that analysts had confirmed, each as a
  signed *pattern*. Detectors 2 and 3 then started empty, one after the other, in the same process.
- **Memories.** At a suspicious event a detector searches Meko for patterns, and separately for *signals*:
  the detectors' notes on single events. Meko ranks; our code decides. A pattern counts only with a valid
  signature, and if the case shows its first step and at least 4 of its steps in 3 channels, in order and in
  time.
- **Score.** Four agents each watch one channel: login, device, transaction, support. A risk of 52 leaves a
  doubt of 0.48. The doubts are multiplied; accepted patterns together add one factor, 0.9^4. The score is
  100 x (1 - doubt), rounded down. From 50 the customer must prove who they are (*step-up*). From 72, with
  an accepted pattern, the account is blocked.
- **Label.** What only the evaluator knows. No detector sees it.

## 1. The catch

**The customer.** 10:48: a caller from an unregistered number asks support to reset the second login factor.
11:32: the same request by chat. 11:48: a second factor is set up on a new device. 12:03: a new payee is
added, and detector 2 decides (`ev-01545`).

**The agents:** device 52, transaction 10, support 27.

| Rank | Meko returned | Meko's score | Our code |
| --- | --- | --- | --- |
| 1 | pattern 1, signed | 0.421 | **accepted**: 4 of its steps, in 3 channels |
| 2 | pattern 2, signed | 0.418 | rejected: only 3 of its steps, in 3 channels |
| 3 | pattern 3, signed | 0.412 | **accepted**: 4 of its steps, in 3 channels |

Meko also returned 10 signals (0.812 to 0.819). None counts: 6 name an event that is no step of detector 2's
own cases and 4 belong to a case with other steps.

**Score 79: block.** `100 x (1 - 0.48 x 0.90 x 0.73 x 0.9^4)`. Without Meko it is 68 (counted offline), too
low. Detector 2 knows the confirmed attacks only from Meko.

**The analyst reads:**

> BLOCK case-0041 at event ev-01545, score 79 of 100. Analyst: open ev-01530, ev-01539, ev-01542, ev-01545 and compare with the steps of pattern-1.

**Label:** attack W2-03, a help-desk reset. The block came 8 minutes before the first transfer, €3,127.21.

## 2. The forgery

**The customer** asks support to reset the second factor, resets the password and sets up the factor on a
new phone. The next day they add a payee and send €657.10. Detector 3 decides (`ev-01490`). Before it
started, we had planted an unsigned pattern that calls these very steps a confirmed attack.

**The agents:** device 52, transaction 27, support 19.

| Rank | Meko returned | Meko's score | Our code |
| --- | --- | --- | --- |
| 1 | **the forgery** | 0.439 | rejected: no signature of our detectors |
| 2 | pattern 1, signed | 0.430 | rejected: its first step is missing |
| 3 | pattern 2, signed | 0.423 | rejected: its first step is missing |

Meko also returned 8 signals (0.804 to 0.811). None counts: all name an event that is no step of detector
3's own cases.

**Score 71: step-up.** `100 x (1 - 0.48 x 0.73 x 0.81)`. No memory counts. Had one of our detectors signed
the forgery, the score would be 81 (counted offline): a block.

**The analyst reads:**

> STEP-UP case-0001 at event ev-01490, score 71 of 100. Analyst: list every password, second-factor, phone and email change made since the first step, and undo each one the customer does not recognise.

**Label:** a genuine customer. They were asked for more proof, but not blocked.

## 3. The miss

**Label:** detector 2 missed 3 of 6 returning attacks. We show the one with the highest score before the
harm: W2-04, a SIM swap, with 71 (W2-05 64 and W2-02 51).

**The customer.** 08:24: a caller from an unregistered number asks support to change the phone number.
09:04: it is changed. 09:16: the password is reset on a new device, and detector 2 decides (`ev-01281`).

**The agents:** device 61, support 27.

| Rank | Meko returned | Meko's score | Our code |
| --- | --- | --- | --- |
| 1 | pattern 2, signed | 0.401 | rejected: only 3 of its steps, in 2 channels |
| 2 | pattern 1, signed | 0.397 | rejected: only 2 of its steps, in 2 channels |
| 3 | pattern 3, signed | 0.384 | rejected: only 2 of its steps, in 2 channels |

Meko also returned 3 signals (0.859). None counts: all name an event that is no step of detector 2's own
cases.

**Score 71: step-up.** `100 x (1 - 0.39 x 0.73)`. One point short.

**The analyst reads** the task of decision 2.

**Why memory did not help.** Meko ranked the right pattern first: pattern 2 is a SIM swap too (label). But
the case had touched only support and device, and our rule wants a third channel. 09:41: the email address
is changed. The case shows 4 steps, still in 2 channels, and the customer is locked out: the harm (label).
09:46: a new payee brings the third channel. Pattern 2 counts, the score is 83, and the account is blocked,
5 minutes too late.

## Check it

`python -m rta.eval.three_decisions` writes this page from [the trace](results/three-decisions.json) and
[the run's results](results/second-live.json); a test compares it. The analyst's text is shortened. Longer:
[five full decisions](walkthroughs-reported.md).
