# Why does live Meko leave out the memory that fits best?

In our two live tuning runs, live Meko returned a stored signal that holds **every word of the question** for
1 of 89 such questions. FakeMeko returned one for 98 of 98 ([live evidence](live-evidence.md#does-live-meko-return-old-answers)).
We did not know why. This page lists what could cause it, says which cause we suspected and on what evidence, and
describes `rta searchprobe`, a small test that tells the causes apart with 22 searches.

**On 24 December 2026 the probe ran on live Meko, once, and showed the suspected cause: a memory that held every
word of the question got about half its score.** One more word in the question, which no memory holds, brought it
back to first place. The suspicion and the rule for reading the answers were written before the run. All of this
is outside the study: no arm, reported number or demo uses it.

## The live result

Asked for the three best memories, live Meko left out the one with every word of the question, for 3 of 3
questions. The scores in the long answers, with Meko's own similarity in brackets:

| Topic | The question: every word | The question: best other | One more word: every word | One more word: best other |
|---|---|---|---|---|
| lighthouse | **0.442** (0.878) | 0.856 (0.856) | **0.834** (0.834) | 0.819 (0.819) |
| bakery | **0.444** (0.882) | 0.871 (0.871) | **0.838** (0.838) | 0.829 (0.829) |
| orchard | **0.437** (0.867) | 0.855 (0.855) | **0.806** (0.806) | 0.801 (0.801) |

- **Meko itself finds the full memory the most similar** each time. Its score is what puts it last of its topic.
- **Shown, 3 of 3:** holding every word lowered the score. **Ruled out** for these texts: all eight other causes
  below.
- **The way around worked.** With "ocarina" added, the full memory came first in 6 of 6 answers, 3 of
  `memory_search` and 3 of `context_search`.
- **The number is the one that public code gives.** In all 12 answers that held a lowered score, it was
  (similarity + 0.0070336) / 2, whatever the topic, the order of the words, the asker or the tool. mem0's formula
  turns PostgreSQL's 0.1 into exactly that for a question of 10 to 15 words, stop words not counted, and ours
  have 12 to 14. [Below](#the-first-suspect-a-full-match-halves-the-score) we had written 0.003, the value for
  longer questions. So Meko's answers look like mem0's word score, with each memory divided by what it earned. We
  still do not see Meko's code.

These are twelve made-up memories on one day. They show that Meko had this effect, not that it explains each of
the 88 questions without such a signal in the tuning runs. Those runs did not keep the similarity. Every answer is in
[`results/search-probe.json`](results/search-probe.json), and a test reads them again with the rule.

## The first suspect: a full match halves the score

*Written before the live run, except the note in point 3.*

Meko ranks memories by a mix of two things: how similar the text is, and whether its words match. We think that
a memory with every word of the question gets the word match counted as *almost nothing*, and is then divided by
two for having it. Four public sources fit together this way:

1. **Meko divides each memory by what that memory earned.** Meko Local's code says so
   ([`scoring.ts`](https://github.com/yugabyte/meko/blob/073f3bb88f9d5321cc33baf302eb79e0045c0c16/src/meko/context_engine/src/scoring.ts)),
   and its documentation calls this "Meko Cloud's scoring"
   ([context engine](https://github.com/yugabyte/meko/blob/073f3bb88f9d5321cc33baf302eb79e0045c0c16/src/meko/docs/context-engine.md)).
   Without a word match the score is the similarity. With one it is (similarity + word score) / 2.
2. **A word match may need every word.** Meko's tool description says that memories are stored with mem0 in
   pgvector ([recorded](../spikes/meko/out/tools_schema.json)). mem0's public search for pgvector uses
   PostgreSQL's `plainto_tsquery`, which asks for all words
   ([`pgvector.py`](https://github.com/mem0ai/mem0/blob/01e71093f862b7a76d83384433f7be3a955da06e/mem0/vector_stores/pgvector.py)).
3. **Its word score is then almost nothing.** We ran that query on a local PostgreSQL 16.2 with the probe's own
   texts. Only the memories with every word matched, and each got 0.1. mem0's formula
   ([`scoring.py`](https://github.com/mem0ai/mem0/blob/01e71093f862b7a76d83384433f7be3a955da06e/mem0/utils/scoring.py))
   expects values around 5 to 12 and turns 0.1 into 0.003. (Note after the live run: that is
   for more than 15 words, stop words not counted. For 10 to 15, as here, it is 0.007.)
4. **Meko has seen the effect itself.** The same documentation says that in a very small datapack "a keyword hit
   lowered scores": a memory with a similarity of 0.61 scored 0.33.

A similarity of 0.84 would then give a score of 0.42, and a memory that lacks one word keeps its 0.83 and comes
first. **Our own live numbers look like this:**

- No pattern with every word scored above 0.451 (101 pairs). Half of a similarity can never be much above 0.5.
  Patterns without every word reached 0.883.
- In [one answer](live-evidence.md#one-live-decision-step-by-step), the two patterns with every word scored
  0.42, and the one without 0.65. So Meko does not divide the whole answer.
- Live Meko's [recorded replies](../spikes/meko/README.md) of 8-11 December give both numbers for 239 returned
  memories in 48 answers. For 180 the score is the similarity. For the other 59 it is higher, and each fits the
  same formula with the boost for named entities: (similarity + at most 0.5) / 1.5. In 17 answers both kinds
  stand side by side. So the division by memory is what Meko Cloud did. No recorded memory scores below its
  similarity, so a halved one is not among them.
- It would also explain the first half of [yugabyte/meko#588](https://github.com/yugabyte/meko/issues/588): the
  memory that did not come back held the exact question, and it came first for a question in other words.

**What was missing before the live run.** Meko Cloud's own code is not public, and we do not know its version of mem0 or its word
search. Meko Local's word search is another one: it matches any word. And our live runs did not keep Meko's
similarity beside the score, so we never saw a halved score directly. The probe does.

## The other possible causes

| Possible cause | For it | Against it |
|---|---|---|
| **The similarity itself is low** | Our live runs kept only the mixed score. | Signals that lack several words of a question scored 0.84 for it, and the patterns with every word 0.40. |
| **A score floor** drops it | Meko documents one for `memory_search`: a similarity below 0.2 is dropped. | Two such signals came back with 0.35. |
| **A filter against repeats** of the question | It would hide just these memories. | `context_search` returned all patterns with every word, and three signals with the same text came back together. |
| **A cap before the ranking** | Every search has a limit. | In all 290 cases in which a signal belonged in the answer by Meko's own score, it was there. |
| **The stored text is changed or merged** | Meko rewrites what it extracts from conversation turns. | Our signals go through `memory_add`, which [stored texts as sent](../spikes/meko/out/03_memory_add.json) and kept the same text twice. |
| **The asker's own memories are left out** | Nothing. | The decider writes the patterns, and all of them came back to it. Other agents write the signals. |
| **The form of the search text**: our phrases with semicolons | We never asked in another form. | The same questions find other signals well. |
| **An old answer** to a question asked before | #588 suspects it. | It happened on 15 of 15 questions asked for the first time. |

The live counts are in [live evidence](live-evidence.md).

## The probe

Three made-up topics: a lighthouse, a bakery and an orchard. No fraud, no world of the study. Each has a question
of three phrases, written like the detector's, and four memories:

- one **full** memory with every word of the question and a little more;
- three **near** ones: the same text, with one word of the question replaced.

> *Question:* fresh salt crust on the lamp glass; weak battery in the fog horn; loose bolt at the rail
>
> *Full:* keeper note: fresh **salt** crust on the lamp glass; weak battery in the fog horn; loose bolt at the
> rail; empty oil can by the door
>
> *Near:* keeper note: fresh **frost** crust on the lamp glass; weak battery in the fog horn; loose bolt at the
> rail; empty oil can by the door

The words are plain nouns and adjectives, so it should not matter whether Meko compares words or their stems.
The full one should come first. A search for three has three others to return instead, as in the live runs. One
agent stores the twelve memories, and another asks, after the study's settle time of 14 seconds:

| Asked, per topic | Tool, limit | What it is for |
|---|---|---|
| The question | `memory_search`, 30 | Every memory with its score and its similarity |
| The question and "ocarina", a word that no memory holds | `memory_search`, 30 | No memory holds every word any more |
| The question | `memory_search`, 3 | The detector's own limit: does the loss show? |
| The same words in another order, without semicolons | `memory_search`, 30 | The form |
| The question, asked by the agent that stored the memories | `memory_search`, 30 | Its own memories |
| The question, and the question with "ocarina" | `context_search`, 30 | A tool without the score floor |

The orchard's question is also asked once *before* anything is stored. At the end the datapack's memories are
listed once, to compare the stored texts with the ones sent. The bakery asks with "ocarina" first, so the order
of these two is not always the same.

### The rule, fixed before any live run

For each topic every cause has one signature. "Lost" means that the full memory is not in the answer, or scores
below all near ones. Where a rule says "below", a difference of up to 0.005 is too close to tell.

| Possible cause | Its signature |
|---|---|
| Holding every word lowers the score | Compared with the near ones, the full memory scores lower for the question than for the question with "ocarina". We compare score divided by similarity, and more than 1% lower counts. If a reply does not give the similarity, we compare the scores: at least 10% lower counts, and between 1% and 10% cannot tell. |
| The similarity itself is low | Meko's similarity of the full memory is below that of every near one. (If a reply does not give it: the full memory's score is the lowest with "ocarina" too.) |
| A score floor | `memory_search` leaves the full memory out, and `context_search` returns it with a score or a similarity below all that `memory_search` returned. |
| A filter against repeats | The full memory is stored, but `memory_search` returns it for neither order of the words, and no floor explains it. |
| A cap before the ranking | A memory of the long answer scores more than 0.005 higher than one in the answer of three, but is missing there. Or that answer has fewer than three, although the long one has more. |
| The stored text is changed or merged | A memory is missing from the list, or its text is not the one sent. |
| The asker's own memories are left out | The agent that stored the memories does not get one that the other agent gets. |
| The form of the search text | The question loses the full memory, and the same words without semicolons do not. |
| An old answer | The question that was asked before returns none of its new memories, although they are listed. The questions of the other topics return some of theirs. |

- **Shown:** the signature is there for every topic that can tell. **Ruled out:** for none of them. **In part:**
  for some. **Cannot tell:** no topic can tell, for example because a search had no answer.
- Two causes can both be shown: a lowered score can then fall under a floor.
- The first two causes are read from `memory_search`. If it does not return the memories they need, they are read
  from `context_search`.
- The floor, the filter, the cap, the asker's own memories and the form need all three near memories of this run
  in the long answer. The floor and the filter also need all four texts stored as sent. Otherwise they cannot
  tell.
- An answer with 30 memories is full. If the full memory is not in it, it may only have ranked too low. That alone
  does not show a floor, a filter or a left-out own memory.
- If the loss is there and every cause is ruled out, the cause is not on this list. We say that. If some cause
  "cannot tell", we say that instead.
- If the full memory is in all three answers of three, the loss did not show, and the probe explains nothing.
- "Ruled out" means for these twelve texts on that day, not for Meko in general.

**Can it tell them apart?** [The test](../tests/test_searchprobe.py) runs the whole probe against 19 stand-ins:
at least one for each cause, one without a loss and one that divides the whole answer, as mem0 itself does. Two of
them are built with two causes. The rule names what was built in and nothing else (the early cap "in part": it
shows for two of the three topics). In one stand-in the score is lowered only a little and the reply does not give
the similarity: there the rule says "cannot tell" for that cause, and rules out the others.

## What it costs

| Bucket | Calls | Allocation | Our monthly cap |
|---|---|---|---|
| `memory_search` | 16 | 20 | 2,500 |
| `context_search` | 6 | 8 | 2,500 |
| `memory_add` | 12 | 15 | 30,000 |

About a minute, no model call and **no new datapack** (Meko made none when this was written,
[yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589)). The numbers are the dry run's, with both
`RTA_MEKO_METER_*` settings `false`, as in the earlier live runs. With the default settings the list counts as one
more memory search for every 100 memories in the datapack. It comes last, so if it does not fit, only the list is
missing.

**Where the memories go.** Into the development signals datapack, which serves no run. The twelve memories stay
there: our gateway has no call that deletes one. Of the memories that are there already, the probe keeps no text
and no id. It writes only their place, score and similarity in an answer.

**It cannot disturb January.** It goes the way of [the live showcase](live-showcase-runbook.md): the same lock, ledger,
balance check and dates (not from 31 December 18:00 UTC until the replication's worlds are complete, or its end
date has passed), and a traffic pool of its own. It leaves the reservations alone. If a write fails half-way,
the run is logged as failed, and the development datapacks can still be used.

## How to run it

```sh
uv run rta searchprobe            # FakeMeko: offline and free. The loss does not show there
```

**Live, only on the owner's go.** On the server, in the folder of the showcase, while nothing else uses the Meko
account. `<commit>` is a commit of `main` that has this page.

```sh
cd ~/live-showcase     # without that folder: the first line of the showcase's commands makes it
git fetch origin && git checkout --detach <commit> && uv sync --frozen
RUNS="$PWD/data/generated/searchprobe"; mkdir -p "$RUNS"

RTA_MEKO_MODE=live uv run rta searchprobe --check   # no Meko call; every line must say ok

systemd-run --user --collect --unit=rta-searchprobe --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_MEKO_MODE=live --property=RuntimeMaxSec=1h \
  --property=StandardOutput=append:"$RUNS/searchprobe.log" --property=StandardError=append:"$RUNS/searchprobe.log" \
  "$PWD/.venv/bin/rta" searchprobe --live-confirm --out "$RUNS"
```

If the portal's usage page shows a count above 0 this month, add it to the last two commands:
`--portal memory_search=<count>`. The log ends with the scores and one line per cause. The run's folder holds
`live.json` (the result) and `answers.jsonl` (each answer as it arrived). `INCOMPLETE` lines name a question
without an answer. A failed run is not repeated on its own; `--again "<why>"` starts another.
Another run stores the same twelve texts once more. It counts a copy from an earlier run as the memory itself.

### What may be said afterwards

Only for a completed run, with the numbers of its own log:

> On `<date>` we asked live Meko three made-up questions in seven ways. The memory with every word of the
> question was missing from the first three results for `<n>` of 3. `<cause>`: shown for `<n>` of `<n>`. Ruled
> out for these texts: `<causes>`.

Say "in part" and "cannot tell" the same way. Do not say how Meko is built inside: the probe sees answers, not
code. "A score floor: shown" means that the answers look like one, not that Meko has it there.

**The first suspect was shown,** and there is a simple way around it: add one word to the question that no memory
holds. The probe tested exactly that. The frozen system would still ask as it does, and in the two tuning worlds
no action depended on it ([live evidence](live-evidence.md#the-same-action)). A change would be a new, opt-in
feature. [It exists since the same day, off by default, and offline it changes no catch](live-ranking.md).

**It also worked on 60 patterns, in one live run** later that day: with "ocarina" in the question, a pattern that our code
accepts came back for 223 of 224 case updates, and for 110 in the run without it. Those runs kept no scores, so a halved
score beside its similarity was seen only here ([the live result](library-ranking.md#the-live-result-with-one-more-word)).
