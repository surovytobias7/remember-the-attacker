# An investigator that answers from the shared memory

**Exploratory, no part of the study.** An analyst asks about one alert, or in question 5 about several cases. A Claude
agent that knows only the question chooses what to look up in the detectors' shared memory, and answers with the ids it
relied on. Code runs every lookup and checks the answer. The agent changes no score and stores no memory. It ran on
FakeMeko, our stand-in, not [live Meko](#on-live-meko).

## The first three questions, asked once each

In development world 105, [two detectors share only the memory](second-detector.md). The first stores three
confirmed attacks as signed patterns. A stranger plants a fourth, unsigned. The second decides everything
later. A [rule](../rta/investigate/world.py) written beforehand picked three of its alerts.

The [sessions](../rta/investigate/sessions/) of 25 December 2026 are the only ones. Every statement gives only
ids that came back. **That does not make it right**, so we compared them with the events and labels, which the
agent never saw:

**1. Why was this customer blocked, and who taught us that?**

- **Right.** The pattern that led to the block, its signature and the rejected forgery are as recorded. It was
  a real attack, blocked 14 minutes before the first transfer.
- **Imprecise.** Of its two support calls, ev-00866 was a chat.
- **Missing.** The number that answers the question: without the pattern the score is 68, below the cutoff of
  72. It did not open the case file, and says so.

**2. Somebody says this customer matches a confirmed attack. Is that true?**

- **Right.** No, it matches no confirmed attack. The customer was genuine, and the forged pattern had been
  aimed at them.
- **Imprecise.** Two signed patterns, it says, but the memory holds three. The decision had recalled only two,
  so the third was never compared. And of its support calls, ev-01031 was a chat.
- **Missing.** It read one decision, so it repeats the detector's verdict on the forgery without having the
  signature checked again. It does not say that the new payee came almost two days before the support
  contacts; the decision gives no times.

**3. Was this step-up right, and what should I tell the customer?**

- **Right.** By the rules a score of 64 asks for a step-up. It leaves open that the customer is genuine, and
  they were. It opened the case file, and the sha256 fits.
- **Imprecise.** Nothing it read says to call the check routine: that is its own advice under two valid ids,
  one of an unsigned card. The login it asks about came four minutes after the decision. It quotes the rule
  for one unusual channel, but two raised this score.
- **Missing.** The support playbook's own step-up section. Its searches did not bring it; it used the one on
  phishing, and says so.

Five questions measure no accuracy. The prompt is the same for the first four; a test compares its hash. For
[question 5](#a-question-about-several-cases) it also names one more lookup, says that a search for patterns brings
withdrawals, and asks for a list of the cases.

## The first question again, between two banks

Question 4 has the words of question 1, but here [two banks teach each other](exchange.md), each with a key of its
own, in development world 101. A [rule](../rta/investigate/two_banks.py) written beforehand picked the alert: the block
that the exchange's story is about, which Bank B made with a lesson of Bank A. Code holds the two public keys, and no
private key of theirs. For the pattern that counted and for each pattern of the banks that a search returns, it says who
signed it, what it was derived from, and whether its signer has withdrawn it. It first reads every withdrawal in the
datapack; if it cannot, it says of no pattern that it still stands.

A decision turn also names signers, but nobody signs a turn, so code compares what it says with the keys and the
withdrawals. It checks the signature itself only for the patterns that counted, at most three. Tests plant a copy of a
withdrawn pattern, a pattern signed with an unknown key and a withdrawal by the wrong bank: code rejects each.

The investigator reads as somebody of Bank B: Bank B's own datapack and the one that [both banks
share](exchange.md#what-each-bank-can-read). The recorded sessions of this question and of question 5 were asked before
that, when both banks used the same two datapacks.

It was asked once, as the others, with the same prompt. Our reading:

- **Right.** The block, the lesson's four steps, who signed it, its two sources and the withdrawal of one of them are as
  recorded. Its own sum is right too: without the lesson the score is 68, which gives a step-up and no block. It was a
  real attack, blocked two and a half minutes before the transfer.
- **Imprecise.** Of its two support contacts, ev-01120 was a chat, so it has no caller number. What it calls a
  credential change was a new second factor.
- **Missing.** It asks whether the lesson still holds, though the decision has the answer: Bank A's own analyst
  confirmed that attack, so the lesson stands without the withdrawn source. It names two memories of the withdrawn
  pattern, but not that one is a copy which somebody planted. It made one lookup, did not open the case file, and does
  not say so.

## A question about several cases

Question 5 is put as somebody of Bank B, after the bank has withdrawn a lesson in the
[exchange's](exchange.md) story: "Which of our cases did this withdrawn lesson touch, and what should we do about each?"
No single record holds the answer. The investigator has to find the withdrawal, find the decisions in which the pattern
counted, and open them to see what is left without it.

It has one lookup more than for the other questions: the turns that name its own bank's detector, in the cases in which
a pattern counted, with the event, the case, the action, and whether the pattern counted. It gives no reason and no
advice. So after that lookup, which cases to name is no longer hard. What to do about each it still has to find out.

The answer also lists the cases, with one of six actions for each. Afterwards code makes
[its own list](exchange.md#the-review-list), which the model never sees, and prints the two beside each other: the cases
that both name, those that only one names, and whether the advice agrees. A wrong or an incomplete answer is printed as
plainly as a right one. [What is compared, and how](protocol-changes/2026-12-25-t3-ask-question5.md), was written
beforehand. Code's list is a fixed rule over turns that nobody signed, so it is no proof either.

It was asked once, on FakeMeko. The [session](../rta/investigate/sessions/) is published as it is. Our reading:

- **Right.** The withdrawn pattern, the two cases and their blocks are as recorded. Its search brought no withdrawal: it
  read the pattern's name in what code said of Bank A's lesson. By its own count the scores without the pattern are
  about 83 and 79, which are holds. Code's list says the same, and so does a replay without the mistaken confirmation.
- **Imprecise.** It says that the pattern did not count in any other turn that names it, and that those turns were
  allows, step-ups and one hold. The first is true. The second holds only for the six other turns of these two cases,
  which are all that it saw, with one allow among them. Turns of 15 more cases name the pattern, and seven of them are
  blocks, by a pattern derived from the lesson. It says that it could not check whether another pattern matches, but the
  two decisions that it opened recalled no other. What it calls a credential change was a new second factor in
  case-0003.
- **Missing.** Case-0005 was a real attack, which Bank B's own analyst confirmed a day later, and the customer of
  case-0003 was genuine. The advice is the same for both, and code's list did not tell them apart either. Since then
  that list also looks at what the bank's own analyst confirmed, and for case-0005 it now says to keep the block. The
  answer does not name the three cases in which a pattern derived from the lesson counted; it says only that it did not
  check Bank A's. It opened no case file.

## On live Meko

**Not run yet.** Question 4 can be asked once more about the exchange's [live run](exchange.md#the-live-run). It then
reads Bank B's own datapack of that run and the shared one. It needs that run complete, and the owner's yes.

1. The dry run on FakeMeko. It calls no model, makes eight fixed lookups and prints the most that a live run may spend:
   30 context searches, 10 memory searches and 10 knowledge-base searches. It stores no memory.

   ```sh
   uv run rta ask --question 4 --memory live
   ```

2. Ask what would refuse the live run now. This calls nothing:

   ```sh
   RTA_MEKO_MODE=live uv run rta ask --question 4 --memory live --run data/generated/exchange/<run> --check
   ```

3. Ask the question. It takes about two minutes and calls the model up to nine times, plus retries:

   ```sh
   RTA_MEKO_MODE=live uv run rta ask --question 4 --memory live --run data/generated/exchange/<run> --live-confirm
   ```

A complete run is not run again, also not for a better answer. If the model fails, or no lookup brings
anything, the run has failed: its session is kept, and another try needs a reason, `--again "<why>"`. The session of a
complete run is published as it is, with our own reading, unless the command says that it names a datapack. The command
also refuses a run of the exchange in which the story's customer was not blocked, or in which Meko did not give that
decision back: the question would have no ground.

Tests take this path with a stub in the model's place, once over HTTP to an MCP server on the same machine with FakeMeko
in it. How live Meko ranks the exchange's memories for the model's own searches is not known.

## What it can look up

The decision logged at an event, its case file, and by meaning the patterns, notes on events and playbooks. For a
[question about cases](#a-question-about-several-cases), also the decisions of the cases in which a pattern counted.
After eight lookups it must answer.

**It cannot write.** It names a lookup and gives one string, and code checks both. The connection refuses
every tool that is not a read, except to open the conversation that a search needs.

**What comes back is not trusted.** Beside each item stands what code verified, such as a pattern's
signature. A test plants a memory that gives orders: even a model that obeys them reaches no other tool.

## What the check says

It marks a statement that lists no id, or gives one that no lookup returned. It says if code had rejected an
id, and computes each case file's sha256 again. It shows **where a statement comes from, not that it is
true**. Decision turns are not signed.

## To see it

In the [demo](ui.md), the tab **Ask why** shows the sessions, question 4 first, and opens each alert. In a
terminal, without a model:

```sh
uv run rta ask --session rta/investigate/sessions/ask-1-20261225T033949Z.json
```

A new question calls the pinned [Claude model](model-mode.md) up to nine times, plus retries. `--dry-run` calls
none. The CLI's home is `~/.rta/claude-ask`, or `RTA_CLAUDE_HOME`.

```sh
uv run rta ask --question 1 --memory fake
```

Code: [`rta/investigate/`](../rta/investigate/). Tests: `tests/test_investigator*.py`.
