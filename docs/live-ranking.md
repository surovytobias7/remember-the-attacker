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
