# What the live search order costs us, and a way around it

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it. Everything on
this page runs on FakeMeko, the project's stand-in for Meko, with rules agents. **Nothing here has run on live
Meko.**

Our detector asks Meko's memory a question in words: the suspicious steps of the case in hand. On live Meko, a
memory that holds **every word of the question** gets about half its score and falls behind memories that fit less
well ([how we found out](search-probe.md)). FakeMeko does not do this. So everything we counted offline was
counted with a search that is kinder than the live one.

> **The question.** If FakeMeko scored such a memory as live Meko did, how many returning attackers would the
> detector still catch before the harm? And does it help to add one word to the question that no memory holds?

## In short

**No effect on catches.** We gave FakeMeko the live score. The detector then caught the same returning attacks and
flagged the same genuine customers, and not one event got another action. So the extra word had nothing to win back.
The table counts what happened after the last analyst confirmation, in 20 normal worlds and 20 in which
returning attackers reuse no identifier:

| | A signal with every word came back | Caught before the harm, of 240 | Genuine customers flagged, of 5,360 |
|---|---|---|---|
| **One detector** | | | |
| (1) FakeMeko as now | 897 of 910 | 168 | 116 |
| (2) with the live score | **152 of 910** | 168 | 116 |
| (3) and one extra word in the question | 897 of 910 | 168 | 116 |
| **A second detector that takes signed patterns** | | | |
| (1) FakeMeko as now | 819 of 831 | 128 | 84 |
| (2) with the live score | **94 of 831** | 128 | 84 |
| (3) and one extra word in the question | 819 of 831 | 128 | 84 |

- **The answers do get worse.** With the live score, only 17% of these questions still get such a signal back for
  one detector and 11% for the second. As now it is 99% for both.
- **Our setting shows the live loss only in part.** Live Meko returned such a signal for 1 of 89 questions, our
  setting for 246 of 1,741. By the [rule](#the-rule) it had to be at most 10% in all four groups. It is 22%, 11%,
  15% and 8%. [Why](#why-the-setting-is-still-kinder-than-live-meko).
- **Nothing depended on the lost answers.** Our code accepts another customer's signal only when the case has gone
  through four steps in three channels. By then hardly any single signal holds every word of the question: that
  happened for 12 of the 1,741 questions. The live score lost the signal there too, all 12 times, but our code had
  accepted none of the signals in these answers before either ([more](#why-no-catch-is-lost)).
- **The extra word brings the signals back**, in 98 to 99% of the questions. On FakeMeko that is so by construction.
  It is off by default, and this count gives no reason to turn it on for the detector as it is.

To count it again, offline, in about a minute on three processor cores:

```sh
uv run rta liveranking
```

## The rule

Written and committed on 24 December 2026, before the code of the count existed and before anything on this page
was counted.

**Words used here.** A *signal* is a memory that the detector writes when one event looks suspicious. A *pattern*
is a memory that describes an attack which an analyst confirmed. A *search* asks for signals or for patterns. An
answer has 3 or 10 places for signals and 3 for patterns. *Every word* means: each word of the question, as the
detector meant it, is somewhere in the memory's text. A word is a run of letters and digits with inner hyphens,
dots or underscores, as in [the live count](live-evidence.md#how-it-is-counted).

**The worlds, the handover and the cutoff** are those of the [second detector](second-detector.md#the-rule): the 20
development worlds, seeds 100 to 119, each once normal and once without reused identifiers, up to the first day of
wave 3, at the cutoff 72. Everything is counted on the events after the last analyst confirmation (the
*handover*). No world is left out, whatever it shows. Rules agents, no model.

**The two detectors.**

- **one detector** that ran all the time, with the memory of arm C;
- **the second detector** that starts empty at the handover and takes the signed patterns from Meko (row (b) of its
  page). The first detector before it uses the same search and the same questions.

**The searches.** Each detector replays every world with each of them:

| Search | What it is |
|---|---|
| (1) as now | FakeMeko as in the study: the score is the similarity. |
| (2) the measured score | A memory with every word of the question scores (similarity + 0.0070336) / 2. All others score their similarity. |
| (3) and the extra word | (2), and the detector adds one word to each question that no memory holds. |
| (4) a check | (2), but with words and numbers as mem0's public code has them: small words such as "or" do not count, "logins" is the same word as "login", and the number depends on the length of the question. |

**What is counted**, for each search:

1. **Came back.** Of the signal searches for which a signal *of another case* with every word was stored: how many
   answers held at least one such signal. The live figure is 1 of 89. The same is counted for patterns. "Another
   case" goes by the case number, as the detector sees it. "Every word" is always the first reading, also in (4),
   and always of the question without the extra word.
2. **Accepted.** The case updates whose search brought at least one signal that the detector's code accepted.
3. **Caught.** The returning attacks (wave 2, 120 per kind of world) with an event before the harm that scores at
   least 72.
4. **Genuine customers flagged**, of 2,680 per kind of world. They stand beside every number of catches.
5. **Other actions.** The events with another action than in (1).

There are four groups: two detectors, each in two kinds of world.

**How it is read.**

- **The loss shows** if in (2) at most 10% of the questions of count 1 get such a signal back, in all four groups.
  Otherwise the page says that our setting shows it only in part.
- **The extra word brings them back** if in (3) it is at least 90%, in all four groups.
- **The loss costs catches** if in any group an attack that (1) catches is not caught in (2).
- **The extra word helps** only if (3) catches more than (2) in at least one group, and fewer in none. If the
  same attacks are caught in all four groups, it has **no effect on catches**. More in one group and fewer in
  another is **mixed**. If it flags more genuine customers than (2), the page says so in the same sentence.
- A gain in searches or in accepted signals alone is not called help.

**What was known before.** This rule is not blind.

- (1) is already published: 110 and 58 caught by one detector, 71 and 57 by the second, with 58, 58, 42 and 42
  genuine customers flagged ([second detector](second-detector.md#in-short)). The new code must give the same.
- **Patterns cannot be lost here.** Three are confirmed per world and a search returns three, so all of them come
  back, whatever they score. Most catches by memory go through patterns or exact identifiers.
- So only the search for signals can change something. At their first flag, 8 of the 168 catches of the one
  detector and 11 of the 128 of the second had another customer's case as the strongest evidence. No or little
  effect on catches is therefore likely.
- **(3) comes close to (1) by construction.** FakeMeko's similarity counts shared words. One word that no memory holds
  lowers it by the same factor for all, so the order stays. (3) can show that the code does what it should. It
  cannot show how live Meko's similarity takes the extra word. For that there is only the
  [probe](search-probe.md#the-live-result): 6 of 6 answers.

**All of it is reported, whatever it shows.** The counts of every world go into a file beside this page.

## The result

Counted on 24 December 2026, after the rule's commit (`6ae27e1`). The counts of every world are in
[`docs/results/live-ranking.json`](results/live-ranking.json). As the rule asks, (1) gives the published numbers of
the [second detector's page](second-detector.md), attack by attack.

### Did the best signals come back?

Questions for which a signal of another case with every word was stored, and answers that held at least one:

| | One detector, normal | One detector, no reuse | Second detector, normal | Second detector, no reuse |
|---|---|---|---|---|
| (1) as now | 470 of 478 | 427 of 432 | 432 of 439 | 387 of 392 |
| (2) the measured score | 105 of 478 | 47 of 432 | 64 of 439 | 30 of 392 |
| (3) and the extra word | 470 of 478 | 427 of 432 | 432 of 439 | 387 of 392 |
| (4) check: mem0's words and numbers | 105 of 478 | 47 of 432 | 64 of 439 | 30 of 392 |

Patterns with every word came back every time, in all four searches: a world has three, and an answer has a place for
each.

### What the detector did with it

The numbers are the same for all four searches, so each group has one line:

| | Case updates with an accepted signal | Caught, of 120 | Genuine flagged, of 2,680 | Events with another action than in (1) |
|---|---|---|---|---|
| One detector, normal | 159 | 110 | 58 | 0 of 18,131 |
| One detector, no reuse | 164 | 58 | 58 | 0 of 18,136 |
| Second detector, normal | 114 | 71 | 42 | 0 of 18,131 |
| Second detector, no reuse | 128 | 57 | 42 | 0 of 18,136 |

### What the rule says

| Question of the rule | Answer |
|---|---|
| Does the loss show? | Only in part: 22%, 11%, 15% and 8%, and the limit was 10%. |
| Does the extra word bring them back? | Yes: at least 98% in every group. |
| Does the loss cost catches? | No, not one. |
| Does the extra word help? | It has no effect on catches, and it flags no more genuine customers. |

### Why no catch is lost

*Looked at after the count.*

A signal describes one event in one channel (login, device, transaction or support). So it can hold every word only
of a short question. But code accepts another customer's signal only if the case in hand has at least four steps in
three channels, and then the question has the words of all of them. So the 1,741 questions with such a signal fall
into two parts:

- **1,729 came from a shorter case.** There no signal could be accepted, whatever came back.
- **12 came from a case that long:** three questions of world 115, in each of the four groups. As now, a signal with
  every word came back for all 12. With the live score it came back for none. But code accepted no signal in these
  answers, with either score, so there was nothing to lose.

So the live score does reach long cases. That it cost nothing there is what these worlds show, on very few
questions, and not a rule.

For patterns it is the other way round: they are long and often hold every word (4,816 questions). There the lower
score cannot push one out, because there are only three.

**It fits the live runs**, where live Meko lost nearly all of these signals and [no action depended on
it](live-evidence.md#the-same-action). It would be different for a detector that has more patterns than places in the
answer ([a larger library](pattern-library.md)). There a pattern with every word would fall behind others, and that is
where the extra word could help. [One live run](library-ranking.md#the-live-result-with-one-more-word) asked 60 patterns
with it, without a detector: 223 of 224 case updates got a pattern that code accepts, and 110 in the run without the word.

### Why the setting is still kinder than live Meko

*Looked at after the count.*

All 246 answers that kept such a signal belong to one question: "support contact about second factor, phone or
email; support call from an unregistered number; caller number already heard about another account". On FakeMeko few
other memories share many words with it, so even half a score is enough for a place among the best three. On live
Meko memories on other topics are not that far away: in the probe they had a similarity of 0.33 to 0.51, and the
halved ones scored 0.44. That may be why live Meko returned fewer. We have not checked it.

## What is measured, and what is assumed

FakeMeko takes the live score with one switch, `FakeMeko(every_word=measured)`
([`rta/memory/fake_ranking.py`](../rta/memory/fake_ranking.py)). Without it nothing changes: a test replays two
worlds and compares every decision, trace and call with those from before the switch existed.

**Measured** in the [live probe](search-probe.md#the-live-result), for three made-up questions, in all 12 answers with
such a memory: the score is (similarity + 0.0070336) / 2, and every other memory scores its similarity.

**Assumed:**

| What | What we took | What we know |
|---|---|---|
| What a word is | Letters and digits, as FakeMeko reads them. "logins" is not "login", and "or" counts. | The probe's words were too plain to tell. |
| The length of the question | The same number for every length. | The probe's questions had 12 to 14 words, small words not counted. So had 597 of the 1,741 questions here (this number is not one of the rule's). mem0's public code has other numbers for other lengths, from 0.003 to 0.031. |
| The similarity | FakeMeko's: how many words two texts share. | Live Meko's comes from a language model and is higher for texts on other topics. |
| The lower limit of `memory_search` | It looks at the similarity, not at the lowered score. | Meko's documentation and mem0's public code say so. |
| Names | Left out. | Live Meko raises some scores for named things. |

The first two are what check (4) is for. It reads words as mem0's public code does and takes mem0's number for each
length. It has an assumption of its own: mem0 makes that number from a value of the database, and we take 0.1 for
every question, which is what [our local test](search-probe.md#the-first-suspect-a-full-match-halves-the-score) gave
for the probe's texts. With (4) every count in the tables above is the same as with (2).

## The extra word

One switch in the detector, `attach_extra_word(memory)` ([`rta/detect/extra_word.py`](../rta/detect/extra_word.py)).
It is off in every arm, in `rta run` and in the demo. With it, each question goes to Meko with "; ocarina" at the
end.

**Why "ocarina"?** It is the word of the live probe, so the only one of which we know what live Meko does with it.

**How do we know that no memory holds it?**

- Our code sends it in searches only. The texts of signals and patterns are made of fixed phrases, and it is in none
  of them. In the count no stored memory held it.
- Meko makes memories of its own from the conversation. So the word is not written there either.
- Somebody else's text could hold it, because the word is public. The switch therefore refuses the arm that logs raw
  support chats.
- Every answer is looked through. The trace says how many of the returned memories hold the word. It should be 0.

**What a reader sees.** The trace has the question as it was meant, and the word (world 100, event `ev-00361`):

```json
{
  "asked": "login or setup on a device new to the account; phone or email change",
  "extra_word": "ocarina",
  "memories_with_it": 0
}
```

The decision turn in the Meko conversation has the same question in its metadata, and this note: "one more word,
which no memory holds, was added for the search; the local trace names it". Its text is as before.

It does not go together with the [retrieval gaps](retrieval-gaps.md) and the complete decision turns of the
[live showcase](live-showcase.md) yet: turning on both is refused.

## What this does not show

- **Nothing new about live Meko.** On live Meko the extra word was tried twice, both times without a detector: in the
  probe, with twelve made-up memories, and in [one run of a library of 60
  patterns](library-ranking.md#the-live-result-with-one-more-word).
- **Not that the extra word is harmless live.** In the probe it moved the similarities by up to 0.06, some down and
  some up. On FakeMeko it lowers all of them by the same factor, so the order stays (only a memory
  just above the lower limit of `memory_search` can drop out).
- **Not that the search order never matters.** It did not in these worlds, with three patterns and with code that
  checks every memory itself.
- **No result of the study.** These are development worlds with rules agents, not Claude.
