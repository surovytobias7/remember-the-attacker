<!-- Written by `rta liveruns` from results/live-evidence.json. Do not edit by hand. -->

# The live runs, next to FakeMeko

Every reported number of the study comes from FakeMeko, our local stand-in for Meko ([results](results.md)).
Arm C, the full system, also ran on **live Meko**: on the two tuning worlds. The two runs that count began
on 16 December 2026; the first live runs began on 15 December. This page shows what those two runs say, and
one of their decisions step by step.

**It is not a result of the study.** The cutoffs were fitted on these two worlds
([tuning results](tuning-results.md)), and one pair of runs counts for each. All of it was counted after the
runs, on 22 December.

- **On live Meko, 99.5% of events got the same action as on FakeMeko** (4,266 of 4,287; 483 of 498 case
  updates). None of the 21 differences comes from Meko: with the model's answers held, live Meko's evidence
  gives the same action on every event.
- **We saw no old answers to repeated questions.** On all 47 repeated questions with a newly stored pattern,
  the answer held it. In all 53 cases in which a new signal belonged in the answer by Meko's own score, it
  was there. But few were repeated within minutes.
- **Live Meko almost always left out the signals that hold every word of the question.** It returned one for
  1 of 89 such questions, FakeMeko for 98 of 98.
  [yugabyte/meko#588](https://github.com/yugabyte/meko/issues/588) says that a new memory with the exact
  question in it did not come back either. We saw it on first askings too, so here an old answer does not
  explain it.
- [One live decision, step by step](#one-live-decision-step-by-step).

The numbers are in [`results/live-evidence.json`](results/live-evidence.json). A test checks that this page
says the same.

## The same action

|  | World 0 | World 1 | Together |
| --- | --- | --- | --- |
| **Events with the same action** | 2,147 of 2,159 | 2,119 of 2,128 | 4,266 of 4,287 (99.5%) |
| Of them, events in an open case | 336 of 348 | 378 of 387 | 714 of 735 (97.1%) |
| Case updates (the agents are asked) with the same action | 219 of 226 | 264 of 272 | 483 of 498 (97.0%) |
| Case updates that accepted the same recalled patterns | 226 of 226 | 272 of 272 | 498 of 498 (100.0%) |
| Case updates with at least one accepted pattern | 19 | 12 | 31 |
| Case updates on which the model gave the same four risks | 61 of 226 | 80 of 272 | 141 of 498 (28.3%) |

Both runs are read at the fitted cutoff, 89. Most events are quiet: they open no case and are allowed in
both runs. So look at the case updates too.

**Is a difference Meko's or the model's?** The model was asked afresh in each run. On all 498 case updates
it had the same input in both runs, and it still gave the same four risks on only 141. To separate the two,
we scored each run again with its own model answers and the *other* run's memory evidence. **No action
changed, on any of the 4,287 events, in either direction.** So the 21 different actions come from the
model's answers, not from Meko.

- The 21 events: 7 allowed on FakeMeko and stepped up live, 4 blocked on FakeMeko and stepped up live, 4
  stepped up on FakeMeko and allowed live, 6 stepped up on FakeMeko and blocked live.
- They follow from 15 case updates. On each, the two scores lie on both sides of a cutoff (step-up from 50,
  block from 89), at most 10 points apart.

**What this does not show.**

- *Patterns.* Only three patterns are stored in a world, and a search returns up to three. Live Meko
  returned every stored pattern on all 459 searches that could return one. Our code then checks each pattern
  the same way on both sides, so the accepted ones had to be equal. A search that has to choose is not
  tested here.
- *Ranking.* Where there was more than one pattern to rank, live Meko put an accepted one first on 12 of 28
  searches and FakeMeko on all 28. A random order would give 14.0. With three patterns this changes nothing.
  In a [larger library](pattern-library.md) the pattern that fits best could be pushed out of the answer.
- *Signals.* The two did return different signals. A case with the same steps was found through them on 26
  case updates in both runs, on 6 only on FakeMeko and on 3 only on live Meko. No action depended on those.

## Does live Meko return old answers?

Another ContextCon team reported on 19 December that Meko's search keeps returning the same memories for a
question it has already answered, even after a memory that answers it is added
([yugabyte/meko#588](https://github.com/yugabyte/meko/issues/588)). Our decider often asks the same question
again: 324 of 498 case updates searched with a text that the run had used before. So we can count what came
back.

| What was new since the question was last asked | In the answer | Asked again after (median) | Within 5 minutes |
| --- | --- | --- | --- |
| A confirmed **pattern** (counted: repeated questions) | 47 of 47 | 27 minutes | 1 |
| A **signal** that belongs in the answer by Meko's own score (counted: one search and one signal) | 53 of 53 | 38 minutes | 2 |

**We saw no old answer.** Every new memory of which we can tell that it belonged in the answer was in it.
For a pattern this is simple: a world has three, and the search has a place for each. For a signal we use
Meko's own score. The same question and the same text always got the same score (within 0.0006), so another
search tells us what a stored signal scores. New and old signals together, 290 of 290 cases in which a
signal belonged in the answer had it there.

*Two limits.* Most questions were asked again only after a longer time: 1 of the 47 questions and 2 of the
53 cases came within 5 minutes. So we cannot rule out answers that are kept for a few minutes. The issue's
own steps wait 10 seconds or more. And we cannot judge a new signal whose text no other search with that
question returned. (The first search after a pattern was stored, with any question, came 14 to 16 seconds
later.)

**But one kind of memory was missing.** A stored signal that holds *every word* of the question should fit
it best. FakeMeko always returned one. Live Meko almost never did:

| A stored signal of another case holds every word of the question | Live Meko returned one | FakeMeko |
| --- | --- | --- |
| All such questions | 1 of 89 | 98 of 98 |
| Only questions asked for the first time | 0 of 15 | 17 of 17 |

An old answer does not explain this. It also happened to questions asked for the first time, and on 80 of 89
questions the answer held a signal that was stored *after* the one it left out. On 85 of the 89, other
cases' signals took every place, so the case's own signals did not push it out.

The scores suggest why. Counted by single pairs of a question and a signal, live Meko returned 65 of 284
signals that hold at least 90% of the words but not all, and 2 of 674 that hold every word, with a score of
0.35. The patterns show it best. There are at most three, so all of them come back, also those that score
low:

| Search score of a pattern | Different pairs | Lowest | Median | Highest | FakeMeko's median |
| --- | --- | --- | --- | --- | --- |
| It holds every word of the question | 101 | 0.21 | 0.39 | 0.45 | 0.87 |
| It does not | 356 | 0.25 | 0.62 | 0.88 | 0.53 |

At each of the 10 question lengths that have both kinds, live Meko's median is lower for the patterns that
hold every word. On FakeMeko it is higher at each.

**What we think, and what we do not know.** Live Meko seems to score a memory much lower when it holds every
word of the question. This would fit the issue: its new memory contained the exact question, and for a
question in other words it ranked first. We do not know what Meko does inside, and these runs did not test
it on purpose: this is a count over runs that were made for something else. [A direct test](search-probe.md)
on 24 December, with made-up memories, showed the effect: a memory with every word of the question got about
half its score, for 3 of 3 questions, and one more word that no memory holds put it first again.

The issue also says that `selflearning_verify` always reports `no_change`. No arm of our study calls that
tool, and no decision depends on it. Only our opt-in explanation of [retrieval gaps](retrieval-gaps.md)
shows its verdict. The one verdict that we recorded, on 8 December, was `improved`, for a score that went
from 0.3999 to 0.4 ([recorded reply](../spikes/meko/out/09_promoted_and_verify.json)).

**What it means for our system.** Live Meko almost always left out the signals that name everything the
current case shows. Signals that name nearly the same came back instead. Our code uses a recalled signal
only as a pointer to another case, and checks that case's steps itself. In these two worlds this was enough:
with FakeMeko's evidence instead, no action changes. We found this after the freeze, so the frozen system
still asks its questions in the same way.

## One live decision, step by step

World 0, case-0038: one customer, on 20 November of the simulated month. We chose a case in which our code
accepted patterns that live Meko returned, and no exact identifier (device, payee, caller number or hosting
address) matched. Meko's memory ids are replaced by labels (M1, M2, …). The ids of the customer, the
datapacks, the conversation and the logged turn are left out. Scores are rounded.

### 10:38, a second factor is set up: step-up

**The question**, sent to both datapacks (up to 3 signals and 3 patterns):

> login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number

| Memory | Score | What Meko returned | Our code's verdict |
| --- | --- | --- | --- |
| M1-M3 | 0.84 | signal: *device channel: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; phone or email change; device already used by another account* | rejected |
| M4 | 0.56 | **pattern-3**, a confirmed attack | rejected: no step matches |
| M5 | 0.40 | **pattern-2**, a confirmed attack | rejected: 3 steps in 2 channels match |
| M6 | 0.39 | **pattern-1**, a confirmed attack | rejected: 3 steps in 2 channels match |

A pattern counts from 4 matching steps in 3 channels, in order and in time. A signal counts when the case it
points to went through the same steps.

**The agents.** Risks from the model: device 60, support 55. The other channels saw nothing.

> **device agent, risk 60:** Event ev-01364 is an MFA enrollment that was started through support and made from a new device. Social engineering of support followed by the attacker enrolling their own MFA is a common takeover pattern. There is only this one event, though. It came from a mobile network, not a hosting provider, and through the official Android banking app. No foreign_geo, failed-login, or MFA-burst signals fired, and code has not verified any attack pattern for this case. That puts the risk at elevated, not critical.

**The decision.** Score 82, below the cutoff of 89: **step-up**. Code accepted none of the memories, so they
added nothing.

### 10:52, a new payee is added: block

**The question**, sent to both datapacks (up to 10 signals and 3 patterns):

> login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; new payee added

| Memory | Score | What Meko returned | Our code's verdict |
| --- | --- | --- | --- |
| M1-M3, M7-M10, M12-M13 | 0.80-0.82 | signal: *device channel: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; phone or email change; device already used by another account* (the row also covers 3 slightly different texts) | rejected |
| M11 | 0.81 | signal: *device channel: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; device already used by another account* | **accepted**: that case went through the same steps |
| M4 | 0.65 | **pattern-3**, a confirmed attack | rejected: no step matches |
| M5 | 0.42 | **pattern-2**, a confirmed attack | **accepted**: 4 steps in 3 channels match |
| M6 | 0.42 | **pattern-1**, a confirmed attack | **accepted**: 4 steps in 3 channels match |

A pattern counts from 4 matching steps in 3 channels, in order and in time. A signal counts when the case it
points to went through the same steps.

The new payee is the fourth step. Now the case follows two confirmed attacks on other customers, step by
step:

| Step | What happened | This case | pattern-1 | pattern-2 |
| --- | --- | --- | --- | --- |
| 1 | support: support contact about second factor, phone or email; support call from an unregistered number | start | start | start |
| 2 | support: support contact about second factor, phone or email | after 32 min | after 55 min | after 48 min |
| 3 | device: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact | after 60 min | after 76 min | after 63 min |
| 4 | transaction: new payee added | after 73 min | after 93 min | after 80 min |

**The agents.** Risks from the model: device 82, transaction 60, support 78. The other channels saw nothing.
The model is told which patterns the code has accepted, never the raw search results.

> **device agent, risk 82:** Event ev-01364 shows a new MFA factor enrolled on a new Android device, and support started the enrollment. Adding a second factor through support on an unseen device is a common account-takeover step: it can give an attacker lasting access. Code verified two attack patterns by behaviour (pattern-1 and pattern-2), and both include this event. The other events those patterns cite (ev-01361, ev-01363, ev-01368) are not in this channel's event list, so I do not cite them. The mobile network and a consistent banking app lower the risk a little, but the device-channel risk is still high.
>
> **transaction agent, risk 60:** This channel has only one event: ev-01368, a new payee added from the mobile banking app on Android in CZ. On its own it looks fairly normal: there is no amount, no hosting IP and no limit change. The risk is raised because code matched this event to two confirmed attack patterns (pattern-1 and pattern-2), each based on behaviour. Those matches also cite events ev-01361, ev-01363 and ev-01364, which are not in this channel's case. I left them out of the evidence list because only ids from the case are allowed. Result: moderate-to-high risk.
>
> **support agent, risk 78:** Two MFA reset requests came within about 32 minutes. The first (ev-01361) was by phone from an unregistered caller; KBA passed, but KBA answers can be stolen. The second (ev-01363) was by chat with no KBA result recorded. A quick retry on another channel is a common way to push through an MFA reset. Code verified behaviour patterns pattern-1 and pattern-2, which include both events. Their other ids (ev-01364, ev-01368) are not in this case, so I do not cite them. Together these point to high takeover risk on the support channel.

**The decision.** Score 99: **block**. On FakeMeko the same two patterns were accepted, the score was 98 and
the action the same.

### What the recalled memory did here

- The device agent looked at the same event both times. Its risk went from 60 to 82, and its text names the
  two accepted patterns.
- The points for the memories did not decide it: with the same risks and without them the score is 98, still
  a block. How the model would have answered without the patterns, this run cannot say.
- Live Meko ranked the pattern that does not fit first, and the two that fit last. Both hold every word of
  the question ([see above](#does-live-meko-return-old-answers)). The search score decides nothing here; the
  code's check of the steps does.

**The evaluator's view** (the detector never sees it): a returning attack of wave 2. In the data the
cash-out follows at 11:01, after the block.

### How often the memories decided

Over the 446 case updates of the two live runs (attacks of wave 3 left out), with the model's answers held,
we took away one kind of points at a time:

- Without the points for **recalled memories**, one action changes, and **that one was a mistake**: a
  genuine customer was blocked at 90, and would have been stepped up at 88.
- Without the points for an **exact identifier** of a confirmed attack, 13 actions change, each from a block
  to a step-up, and each on an attack. Our code matches identifiers itself; they are never stored in Meko.
- There was no update on which either kind alone was enough, so this count hides none.

So the points for exact identifiers decided far more here than those for recalled memories. What a recalled
pattern adds through the model's own answer is not counted.

## Limits

- Two worlds with one counted live run each, and both were used to fit the cutoffs. An earlier live run of
  each world was replaced ([tuning results](tuning-results.md)) and is not counted here. The live
  replication on three reported worlds is planned for January 2027 ([plan](live-january.md)).
- The FakeMeko runs beside them are replays from their own stored model answers, not from the live runs'. No
  model was asked for this page.
- The runs recorded the default cutoff, 72. Their actions are read again at the fitted one from the saved
  scores; nothing else in a run depends on the cutoff.
- The separation of Meko and model holds the model's answers fixed. It covers the recalled evidence in the
  score. The text of a stored signal names what the model cited, so it can differ between the runs.
- The case above was chosen by hand to show recalled patterns at work. It is an example, not a rate.

## How it is counted

Code: [`rta/eval/live_evidence.py`](../rta/eval/live_evidence.py), with the exact definitions at its top. It
reads the saved runs, which are not in Git, and calls neither Meko nor a model:

```
uv run rta liveruns --data data/generated
```

- World 0: live `seed-0-memory-patterns-model-20261216T040459Z-924c45`, FakeMeko
  `seed-0-memory-patterns-model`
- World 1: live `seed-1-memory-patterns-model-20261216T082353Z-223249`, FakeMeko
  `seed-1-memory-patterns-model`

- **Question:** the text of a search. It is **repeated** when an earlier case update of the run searched
  with the same text. 10 of the 324 asked for another number of signals (3 or 10) than the time before. A
  trace does not hold the text, so the detector's own code builds it again from the world's events. The run
  is refused unless that code then gives the trace's verdict on every recalled memory.
- **Stored since:** stored after the previous search with that text and before this one.
- **Belongs in the answer:** other searches with the same question returned a signal with the same text, and
  its score there (the median) is above the lowest score in this answer by more than 0.005. A smaller
  difference is a tie and decides nothing. Only answers whose places are all taken by other cases' signals
  are counted.
- **Another case:** a trace leaves out the hits that belong to the case itself, so these are not counted.
- **Any new signal:** of the 196 repeated questions with a new signal of another case, 85 brought at least
  one on live Meko and 138 on FakeMeko. This cannot show an old answer, because most new signals fit the
  question less well than older ones.
- **Every word:** each word of the question is somewhere in the memory's text. A word is a run of letters
  and digits, with inner hyphens, dots or underscores.
