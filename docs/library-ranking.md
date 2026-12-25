# Does the lowered score explain what live Meko answered from the library?

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it. The answers
of live Meko on this page come from two runs: one made before this page, and
[one that it prepared](#the-live-result-with-one-more-word). Everything else is counted offline.

On 24 December 2026 `rta library` stored 60 confirmed patterns in live Meko and asked its 42 different questions,
which stand for 224 case updates. One of the three patterns that came back was one our code accepts for 110 of the
224 ([the live result](pattern-library.md#the-live-result)). On FakeMeko it is 219, and three patterns drawn at random
would do it for 171. So live Meko's search did worse
than chance.

Earlier that day the [live probe](search-probe.md#the-live-result) had shown that live Meko gives a memory that
holds **every word of the question** about half its score.

> **The questions.** Does the lowered score explain the library's answers? And would one more word in the
> question, which no memory holds, bring back the patterns that code accepts?

## In short

- **Explained, with mem0's words.** Rank FakeMeko's patterns with the lowered score, read words as mem0's public code
  does, and 35 of the 42 answers have the same three texts as live Meko's, in the same order. An accepted pattern
  comes back for 105 of the 224 updates (live 110), and for 219 of the 224 the two say the same, yes or no.
- **No answer of the first run held a pattern with every word**: 0 of 114 places, where chance would give
  45. This check needs no similarity.
- **With plain words it is only partly explained.** So the library also tells what the probe could not: small words
  such as "by" do not seem to count for Meko.
- **One more word brought them back.** In a second live run, with "ocarina" at the end of each question, an accepted
  pattern came back for **223 of the 224** updates. The rule and [the prediction](#one-more-word) were written before it.
  Not everything is better: for 11 updates the first accepted pattern is of another kind of attack
  ([the live result](#the-live-result-with-one-more-word)).

These are two runs on one day, with one library of 16 different texts. We do not see Meko's code.

To count the first run again, and the prediction, offline, in less than a minute:

```sh
uv run rta libraryranking
```

## The rule

Written and committed on 24 December 2026, before the live answers were compared with anything on this page.

### What was known before

This rule is not blind.

- **The live counts**: 110, 219 and 171 of 224, and that 39 of the 42 answers shared no pattern with FakeMeko's.
  So "FakeMeko as it is" is already known to agree badly, and to agree better than it is an easy bar.
- **The probe**, which gave us the suspicion and its direction.
- **Three of the 42 answers** were seen while looking at the form of the file: names of patterns, which were not
  looked up.
- **The questions and the patterns** were looked at, without the answers, to see what can be counted. A pattern
  with every word exists for 32 of the 42 questions in the first reading below and for 38 in the second.
  In the first, the 42 questions have only 6 different sets of such patterns.

### Words used here

- A **full** pattern, for a question, holds every word of it. There are two readings of "every word":
  - **plain words**: runs of letters and digits, as in the [measured score](live-ranking.md#the-rule);
  - **mem0's words**: small words such as "by" do not count, and "logins" is "login", as in check (4) of
    [that page](live-ranking.md#the-rule).
  There the two gave the same counts. Here they differ for most questions, so everything is counted for both.
- A **place** is one of the three places of an answer. 42 answers have 126.
- The 60 patterns have 16 different **texts**. Patterns with the same text can change places freely, so agreement
  by text says more than agreement by pattern.

### Part 1: a check that needs no similarity

FakeMeko's similarity counts shared words. Live Meko's comes from a language model, which we do not have. So the
first check uses none. If a full pattern gets half its score, and the patterns that are not full keep a similarity
well above a half, **no answer should hold a full pattern**: every question has at least 27 patterns that are not
full, and an answer needs three. A search by similarity alone should do the opposite and prefer them.

Counted over the questions that have a full pattern:

- how many places hold a full pattern;
- how many would by chance: `3 x full / 60` for each question, added up.

It is read this way:

- live Meko **avoids** full patterns if they hold at most 5% of the places, and the first test below gives p of at
  most 0.05;
- it **does not avoid** them if they hold at least half as many places as by chance;
- anything else is **in part**.

**Two tests.** The 42 questions share most of their phrases, so they are not 42 independent observations, and a
test that treats them so would be far too sure. Both tests leave the answers and what they have in common as they
are:

1. **Other names for the texts.** The 16 texts swap names at random, 100,000 times, in all answers at once. p is the
   share of swaps in which the answers hold as few full patterns as they did, or fewer. The weak point: the 16
   texts are not independent either. They come from few playbooks, and some differ in one repeated step only.
2. **Other questions for the answers.** Questions with the same set of full texts form one group. The groups swap
   their sets in every possible way, and p is counted the same way. This is stricter: 6 groups (plain words, the
   questions without a full text are one of them) have only 720 ways. It decides nothing, but p is reported.

**Two more counts**, which decide nothing:

- *Updates that cannot be served.* For some updates every pattern that code accepts is full. If full patterns do
  not come back, live Meko can have an accepted one for none of them.
- *Another reason?* Full patterns are long. A search that likes short texts would avoid them too. So we count how
  often the same texts come back for the questions for which they are not full, and one of the searches below
  is "the shortest texts first".

### Part 2: the whole answer

Each of these searches ranks the same 60 patterns for the same 42 questions, and is compared with live Meko:

| Search | What it is |
|---|---|
| FakeMeko as it is | The score is the similarity. |
| The measured score, plain words | A full pattern scores (similarity + 0.0070336) / 2. |
| The measured score, mem0's words | The same with mem0's words, and mem0's number for the question's length. |
| The shortest texts first | Asks nothing. The other reason, taken to its end. |
| Three at random | The expected value, calculated. |

Agreement is measured, for each:

- **by text**: how many of the three places have a text in common, whatever the order (two copies of one text count
  twice), as the average over the 42 questions, and how often it is all three;
- **by pattern**: the same with the patterns' names;
- **in order**: how often the first place has the same text, and how often all three do, in the same order;
- **for the 224 updates**: how many get an accepted pattern, and for how many of the 224 the search says the same
  as live Meko, yes or no.

### What counts as explained

For each of the two readings:

- **Explained**: live Meko avoids full patterns; the measured score shares on average at least 2 of 3 texts with live
  Meko; and it gives an accepted pattern to between 88 and 132 of the 224 updates (live 110, give or take a tenth
  of 224).
- **Partly explained**: it avoids them, but one of the other two fails. Or part 1 says "in part".
- **Not explained**: live Meko does not avoid full patterns.

The page's answer is the better one of the two readings. That is two chances, so the other one stands beside it.

**What FakeMeko's similarity limits.** If part 1 holds and the texts do not agree, then the lowered score says which
patterns are missing, and our similarity does not say which ones came instead. That would be "partly explained",
and it could not tell a wrong similarity from a second cause.

### Part 3: one more word

Counted offline for the 224 updates: how many get an accepted pattern with the measured score alone, and with
["ocarina"](live-ranking.md#the-extra-word) added to each question, for both readings.

**Known before it is counted:** with the extra word no pattern is full, and FakeMeko's similarity falls by the same
factor for all. So its count must be that of FakeMeko as it is, 219. That is so by construction, and no evidence
about live Meko. It becomes a prediction only for a live run, which this page prepares and does not make.

**How that live run would be read**, fixed here as well. It asks the same 42 questions of the same 60 patterns, each
with the extra word:

- the extra word **helps** if more than 171 of the 224 updates get an accepted pattern, which is what three at
  random would do;
- it **brings them back** if it is at least 211, the least that FakeMeko gave in
  [30 orders of writing](pattern-library.md#the-order-of-writing);
- otherwise it **does not help**, also if it is more than 110.

**All of it is reported, whatever it shows.**

## The result

*This section is about the first live run, without the extra word.*

Counted on 24 December 2026, after the rule's commit (`72c3d29`). All counts, and every question with its answers, are
in [`docs/results/library-ranking.json`](results/library-ranking.json). The live answers are in
[`docs/results/library-live-answers.jsonl`](results/library-live-answers.jsonl), as the run wrote them: 42 questions,
then the ten most used once more, which got the same answers. The questions are made of our fixed phrases and the
answers are names of simulated patterns. The command refuses a file that holds anything else.

One detail of the rule's "plain words": like FakeMeko, the count keeps a hyphen, dot or underscore inside a word, so
"password-only" is one word. Without that every number is the same.

### Part 1: no answer holds a full pattern

| | Plain words | mem0's words |
|---|---|---|
| Questions with a full pattern | 32 | 38 |
| Places in their answers | 96 | 114 |
| Places with a full pattern, live Meko | **0** | **0** |
| By chance | 29.7 | 45.2 |
| Test 1, other names for the texts: p | 0.010 | 0.003 |
| Test 2, other questions for the answers: p | 0.17 | 0.23 |
| Live Meko and full patterns | avoids | avoids |
| Updates that only full patterns can serve | 26 | 114 |
| Of these, served by live Meko | 0 | 0 |

- **The stricter test does not confirm it.** Zero is the least there can be, but with so few groups many of their swaps
  give zero as well. By itself it could be chance. The rule had said that this test decides nothing.
- **All that live Meko missed is there.** With mem0's words, 114 updates can be served by full patterns only. Live Meko
  missed exactly 114, and they are these.
- **It is not the length of the texts.** The texts that are full for some question took 72 places in the answers to
  questions for which they are not (by chance 66.9 with plain words, 51.4 with mem0's). They come back when they lack
  a word.

### Part 2: the same answers

Compared with live Meko's 42 answers and its 224 updates:

| Search | Texts shared, of 3 | All three | Patterns shared, of 3 | First text the same | All three in order | Updates with an accepted pattern | Updates with the same yes or no |
|---|---|---|---|---|---|---|---|
| FakeMeko as it is | 0.12 | 1 | 0.10 | 1 | 1 | 219 | 105 |
| The measured score, plain words | 0.74 | 9 | 0.48 | 10 | 9 | 193 | 131 |
| The measured score, mem0's words | **2.64** | **35** | **2.14** | **36** | **35** | **105** | **219** |
| The shortest texts first | 0.21 | 3 | 0.10 | 3 | 3 | 0 | 114 |
| Three at random | 0.22 | | 0.15 | 2.3 | 0.0 | 171.2 | 113.3 |

Live Meko itself: 110 updates.

By the rule: **explained** with mem0's words, **partly explained** with plain words. The rule takes the better of the
two, which was two chances. The gap between them is large: 35 answers against 9.

**An example.** The second most used question stands for 19 updates. It has nine phrases of an attack through the
support line. FakeMeko returns three patterns of that same attack, and code accepts at least one of them for each of
the 19. With mem0's words all three hold every word of the question. Live Meko returned three patterns of another attack, with a stolen password, which
share only some of the words, and code accepts none of them. The measured score returns the same three texts.

### Is that agreement cheap?

*Added after the count, not in the rule. With mem0's words.*

- **Without the full patterns few texts are left**, so a search could agree by luck. Three patterns drawn at random
  from the rest would share 0.35 of 3 texts with live Meko, and serve 55.2 updates. So the similarity does its part
  too: among the patterns that are left, FakeMeko's counted words and Meko's language model mostly choose the same.
- **The order of writing does not matter.** In 30 random orders it is 2.64, 35 and 105 each time.
- **Where no pattern is full** there is nothing to lower. That is so for 4 questions with 10 updates. Live Meko served
  all 10, FakeMeko as it is 5. These are few, but they are the only answers of the first run without the effect.

### What this does not show

- **Not Meko's code.** The lowered score with mem0's words gives these answers. Another rule could give the same ones.
- **Not that the similarities agree.** Our similarity counts shared words, Meko's comes from a language model. They
  chose the same here, among few texts. For 7 of the 42 questions they did not.
- **Not a library of 60 different patterns.** These have 16 texts, from few playbooks.
- **No effect on the study.** There a world has three patterns and a search returns three, so a lowered score cannot
  push one out ([more](live-ranking.md#why-no-catch-is-lost)).

## One more word

*Written before the live run, and left as it was.*

Updates that get an accepted pattern, of 224, on FakeMeko:

| Score | The question alone | With "ocarina" |
|---|---|---|
| As it is | 219 | 219 |
| The measured score, plain words | 193 | 219 |
| The measured score, mem0's words | 105 | 219 |

The last column is 219 by construction, as the rule says.

**The prediction for live Meko:** with the extra word more than 171 updates get an accepted pattern, and probably 211 to
219, which is what FakeMeko gives in different orders of writing. What speaks for it: part 2, the 10 updates without a
full pattern, and the probe, in which the word put the full memory first in 6 of 6 answers.

**What could make it wrong:**

- In this library live Meko has never returned a full pattern. How it would order them we do not know.
- The word changes the question's meaning for a language model. In the probe it moved the similarities by up to 0.06.
  Here the texts resemble each other more, so a small move can change the order.
- A second cause could hide behind the first.

## The live result with one more word

On 24 December 2026, 23:16 UTC, `rta library --extra-word` ran on live Meko, once, for about 2 minutes. It was complete:
60 patterns stored, 42 of 42 questions answered, for all 224 updates. No returned pattern held "ocarina". The first live
run, without the word, had been at 17:19 UTC the same day.

| | Live Meko, with the word | Live Meko, without it | FakeMeko | Three at random |
|---|---|---|---|---|
| Top 3 holds an accepted pattern, of 224 updates | **223** | 110 | 219 | 171.2 |
| The same, of 110 cases | 110 | 59 | 110 | 99.5 |
| First accepted one at rank 1, 2, 3, updates | 210, 13, 0 | 107, 3, 0 | 195, 14, 10 | |
| Own crew's accepted pattern in the top 3, updates | 25 of 206 | 17 of 206 | 20 of 206 | |
| The same, cases | 13 of 96 | 10 of 96 | 12 of 96 | |
| First accepted one has the same playbook, updates | 194 of 205 | 104 of 104 | 201 of 201 | |
| The same, cases | 88 of 96 | 54 of 54 | 96 of 96 | |

FakeMeko gives the same answers with the word and without it.

- **By the rule, the word brings them back**: 223 is at least 211.
- **The prediction** was right that it would be more than 171. It had said "probably 211 to 219", and 223 is above that.
  FakeMeko's own count moves by 8 with the order of writing alone, so 4 more than FakeMeko say nothing.

### Does the cause hold in these answers?

*Counted after the run, not in the rule. A full pattern is one with every word of the question as it was meant, without
"ocarina".*

| | Plain words | mem0's words |
|---|---|---|
| Places with a full pattern, live Meko without the word | 0 of 96 | 0 of 114 |
| Places with a full pattern, live Meko with the word | 49 of 96 | **114 of 114** |
| By chance | 29.7 | 45.2 |
| Updates that only full patterns can serve, served without the word | 0 of 26 | 0 of 114 |
| The same, with the word | 26 of 26 | 114 of 114 |

- **What had never come back now takes every place**, read with mem0's words. That is what we would see if the similarity
  puts the full patterns first and only a lowered score had kept them out.
- **Where no pattern is full, little changed**, read with mem0's words. That is so for 4 questions. For 3 of them the three
  texts are the same as in the first run, for the other one 2 of 3. So there the word itself hardly moved the answers. With
  plain words 10 questions have no full pattern. The other 6 have one with mem0's words, and their answers
  share no text with the first run's.
- **With plain words the picture is weaker again**: half the places, and no full pattern for 13 of the 32 questions.
- **The scores were not checked.** The run kept the names of the patterns, not their scores or similarities. So the
  answers fit scores that are no longer halved, but they do not show them. A halved score beside its similarity was seen
  only in the [probe](search-probe.md#the-live-result).

### What is not better, or not explained

- **Not always the same kind of attack.** For 11 of 205 updates of attacks the first accepted pattern has another
  playbook: a SIM swap got the pattern of a help-desk reset. With these 60 patterns that never happened without the word,
  nor on FakeMeko.
- **Not the attackers.** The own crew's pattern is there for 25 of 206 updates. FakeMeko's 20 moves between 19 and 35 with
  the order of writing.
- **One update lost its pattern.** The first run and FakeMeko had an accepted one for it. The three that came back now have
  the right playbook, but our code accepts none of them for this update.
- **Live Meko and FakeMeko choose different patterns.** The three texts are the same, in the same order, for 12 of the 42
  questions, and for 23 they share none. On average it is 1.05 of 3 texts. The lowered score had shared 2.64 with the first
  run. So FakeMeko does not tell which of the full patterns live Meko takes.
- **Most of the gain is that full patterns come back at all.** Three drawn at random from the full ones only (from all 60
  where none is full) would serve 213.0 updates with mem0's words, and 203.5 with plain words.

### What this run does not show

- **It is one run**, on one day, with 60 patterns of 20 development worlds, which have 16 texts. No question was asked
  twice. It is outside the study.
- **Not Meko's code.** Another rule that one more word switches off would give the same answers.
- **Not that any word works.** Only "ocarina" was tried.
- **Nothing about the detector.** No case was decided. The frozen detector asks without the word, which is an
  [opt-in](live-ranking.md#the-extra-word). With the three patterns of a world it
  [changed no catch](live-ranking.md#in-short) offline.
- **Not that a search is better than none.** Code that checks all 60 patterns finds an accepted one for
  [all 224](pattern-library.md#what-a-search-is-then-good-for).

The answers are in [`docs/results/library-extra-live-answers.jsonl`](results/library-extra-live-answers.jsonl), as the run
wrote them, and its counts in [`docs/results/library-extra-live.json`](results/library-extra-live.json).
[A test](../tests/test_library_extra_live.py) counts the tables and the counts in the text again from the answers.

## The live run

**It ran on 24 December 2026** ([the live result](#the-live-result-with-one-more-word)). `rta library --extra-word` is the
[library run](pattern-library.md#the-live-run) with the extra word in each question, off by default. It stores the same 60
patterns in one new datapack and asks the 42 questions once. None is asked again: in the first run all ten repeats gave the
same answer, and leaving them out saves ten searches.

| Bucket | Calls | Allocation |
|---|---|---|
| `context_search` | 43 | 54 |
| `memory_add` | 60 | 75 |

About 2 minutes, one datapack, no model call. The numbers are the dry run's, and the live run used the same: one probe and
42 questions, and a quarter more as the allocation.

**What limits it.**

- **The month's quota.** The run is refused if fewer than 54 context searches are free. Before it, the account had about 58
  left in December. The count starts again on 1 January.
- **The live replication comes first.** From 31 December, 18:00 UTC, the run is refused until the replication is
  complete, or its end date has passed.
- **Datapacks.** Ten stay free for the replication, and the account may hold 34 at most after this run. So the run is
  refused if the portal lists more than 33 now. More would leave too few for [the live
  days in January](live-january.md).
- Everything that [refuses the library run](pattern-library.md#the-live-run) refuses this one. It has a line of its own
  in the live-run log, so the first run does not stand in its way. A second one needs `--again`.

**Two conditions that no code checks:** nothing else uses the Meko account, and no other live run goes on in
`~/live-showcase`, because the first command changes that folder.

**The commands**, as written before the run, on the server and only on the owner's go. `<n>` is the number of datapacks
that the portal lists now, `<count>` its context searches of this month, and `<commit>` a commit of `main` that has this
page:

```sh
cd ~/live-showcase
git fetch origin && git checkout --detach <commit> && uv sync --frozen
RUNS="$PWD/data/generated/library-extra"; mkdir -p "$RUNS"

uv run rta library --extra-word --out "$RUNS"     # the dry run: no quota
RTA_MEKO_MODE=live uv run rta library --extra-word --check --datapacks <n> --portal context_search=<count>

systemd-run --user --collect --unit=rta-library-extra --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_MEKO_MODE=live --property=RuntimeMaxSec=1h \
  --property=StandardOutput=append:"$RUNS/library.log" --property=StandardError=append:"$RUNS/library.log" \
  "$PWD/.venv/bin/rta" library --extra-word --live-confirm --datapacks <n> \
  --portal context_search=<count> --out "$RUNS"
```

The log ends with the counts beside FakeMeko's, how many returned patterns hold the extra word (0 is right), and what
[the rule](#part-3-one-more-word) says: "brings them back", "helps" or "does not help". It is "cannot tell" if not every
question was answered. `rta publish` does not take this run. Its result came onto this page by hand.
