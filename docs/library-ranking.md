# Does the lowered score explain what live Meko answered from the library?

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it. The answers
of live Meko on this page come from one run, made before this page. Everything else is counted offline.

On 24 December 2026 `rta library` stored 60 confirmed patterns in live Meko and asked its 42 different questions,
which stand for 224 case updates. One of the three patterns that came back was one our code accepts for 110 of the
224. On FakeMeko it is 219, and three patterns drawn at random would do it for 171. So live Meko's search did worse
than chance.

The same morning the [live probe](search-probe.md#the-live-result) had shown that live Meko gives a memory that
holds **every word of the question** about half its score.

> **The questions.** Does the lowered score explain the library's answers? And would one more word in the
> question, which no memory holds, bring back the patterns that code accepts?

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
