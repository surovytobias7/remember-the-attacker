# A pattern library larger than the search limit

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it.

In every world of the study the analyst confirms three patterns, and every pattern search asks for three
(`RECALL_LIMIT` in [`rta/detect/memory.py`](../rta/detect/memory.py)). The search always returns every
pattern there is
([`docs/meko-usage.md`](meko-usage.md#the-pattern-search-never-had-to-choose)), so no run of the study says
how well a search finds the right pattern in a library of a realistic size. This page asks that.

> **The question.** When the library holds more patterns than the search returns, how often does the top 3
> still hold a pattern that code accepts, at which rank, and how does that fall as the library grows from
> 3 to 60?

## The rule

Written and committed on 22 December 2026 before anything was counted.

**The library.** The 60 patterns that the analyst feed confirms in the 20 development worlds (seeds
100-119, three each), in one patterns datapack. Each has exactly the text and the metadata that
`SharedMemory.learn` writes today. Only the pattern id gets its world's seed in front, because every
world counts from `pattern-1`. The text holds the signal phrases and their order, no identifier and no
time, so two patterns with the same ordered steps have the same text, and a search cannot tell them apart.

**The updates that are asked.** Every case update that

- happened before the first day of wave 3 (held out on development worlds, never counted here);
- had, in the normal rules-agent replay of its world with arm C's memory, a pattern search that returned a
  pattern code accepted;
- does not belong to a case that holds an event of a campaign in the library. Such a case would find its
  own confirmation. How many are left out is reported.

Each asks with its own query and the limit of three, as in the replay. An update is one search, but the
updates of one case resemble each other, so every number is also given **per case**: a case counts as
found when at least one of its asked updates is. One is enough there, because a case keeps an accepted
pattern.

**What is relevant: accepted by code.** A pattern is accepted for an update when the code's own check says
so: `verified(match(pattern.steps, case_steps))`, unchanged. Its delays count from the first step, so a
pattern of another world is checked like one of the own world, and can be accepted too. That is not a
fault of the measure: another crew's confirmed takeover with the same steps at the same tempo is what the
memory is for, and one accepted pattern counts as much for the score as several. The main measure is
therefore:

- **hit@3**: the share of asked updates whose top 3 holds at least one accepted pattern;
- **the rank** of the first accepted pattern (1, 2, 3, or not in the top 3; then its rank in the whole
  list, which only FakeMeko is asked for).

**Accepted is not the same as right**, so two stricter counts stand beside it. They read the ground
truth after the search, for updates of an attack only, and nothing in the search sees them:

- **the right crew's pattern**: of the updates whose replay accepted a pattern of the campaign's own crew,
  how many still have that pattern in the top 3. A crew exists in one world only. The crews of all worlds
  carry the same two names, but another world's `harbor` is another set of people with other devices;
- **the right playbook**: whether the first accepted pattern in the top 3 comes from a campaign with the
  same attack playbook (A1, A2, ...), in whichever world.

**How the library grows.** For an update of world *s*, a library of 3, 6, 15, 30 or 60 patterns holds the
patterns of *s* and of the next 0, 1, 4, 9 or 19 seeds (100 follows 119). Every world is thus added
equally often, and with 3 the result is the study's own: 100% by construction. The patterns are written in
the order of the seeds. FakeMeko puts the newest first among equal scores, so the same count is made with
the opposite order of writing, and both are given.

**Two things to compare with.**

- **A random pick** of three patterns from the same library: `1 - C(N-a, 3) / C(N, 3)` for `a` accepted
  patterns of `N`, averaged over the updates. If many of the 60 patterns are accepted, a random pick hits
  often as well, and the search earns only the difference.
- **No search at all**: code checks every pattern of the library itself. It finds an accepted pattern
  whenever there is one, by definition, so in quality no search can beat it. Its cost is the time of the
  checks, measured here, against one metered call and about a second per search.

**What a larger library does to genuine customers.** Every accepted pattern adds to a case's score, right
or wrong. So one more count takes all case updates before wave 3 that search (without the third condition's
cases), and gives, for attack cases and for genuine customers' cases, how many get an accepted pattern
from the top 3 and from checking everything, at each size.

**All of it is reported, whatever it shows.** Nobody has fitted anything to it, and no search limit, text
or rule of an arm changes because of it. FakeMeko ranks by plain word overlap (a cosine of word counts).
**It is not Meko's ranking.** The offline numbers measure how this library and these queries behave under
a simple search. Only the live run below says anything about Meko.

**The live run's rule, fixed with it.** One new datapack on live Meko, the same 60 texts in the order of
the seeds, one settle wait of the freeze record. Meko sees only a query's text, so each different text is
asked once, the most used first (ties by text), and its answer counts for every update that has it. At
most 120 context searches in all: one probe of the empty datapack, at most 109 texts, and the ten most
used texts once more at the end, to see whether the same question gets the same answer. Reported are the
measures above for the updates covered, on live Meko and on FakeMeko side by side, how often fewer than
three patterns came back, and how many of the three were the same on both.

## The offline result

Counted on 22 December 2026, after the rule's commit, with `uv run rta library`. All counts are in
[`docs/results/pattern-library.json`](results/pattern-library.json).

224 updates of 110 cases were asked, 206 of them of attacks. Another 18 were left out with their campaigns'
own cases. **The 60 patterns have only 16 different texts**, and the 224 updates ask only 42 different
queries: the simulator's attacks follow a few playbooks. So this library is larger than the limit, but it
repeats itself, and that makes the search's task easier than 60 different patterns would.

| Patterns | Top 3 holds an accepted one | At rank 1, 2, 3 | Cases | Three at random | Accepted, on average |
|---|---|---|---|---|---|
| 3 | 224 of 224 | 206, 17, 1 | 110 of 110 | 224.0 | 1.4 |
| 6 | 223 of 224 | 198, 18, 7 | 110 of 110 | 189.7 | 2.6 |
| 15 | 222 of 224 | 197, 12, 13 | 110 of 110 | 177.0 | 6.4 |
| 30 | 223 of 224 | 204, 15, 4 | 110 of 110 | 173.8 | 12.5 |
| 60 | 219 of 224 | 195, 14, 10 | 110 of 110 | 171.2 | 24.7 |

- **The top 3 hardly suffers:** 219 of 224 updates (98%) at 60 patterns, and every case at every size. The
  five missed updates have their first accepted pattern at rank 4 or 5. Other orders of writing give a
  little less, [below](#the-order-of-writing).
- **Much of that is the library, not the search.** On average code accepts 25 of the 60 patterns, so
  three drawn at random would do for 171 updates (76%), and for 99.5 of the 110 cases (three new ones for
  each of a case's updates).

**The stricter counts.** In a small library the search brings back the crew's own pattern, in a large one
seldom. The playbook columns count only the updates that have an accepted pattern in the top 3:

| Patterns | Own crew's accepted pattern in the top 3 | Cases | First accepted one has the same playbook | Cases |
|---|---|---|---|---|
| 3 | 206 of 206 | 96 of 96 | 177 of 206 | 79 of 96 |
| 6 | 198 of 206 | 91 of 96 | 183 of 206 | 85 of 96 |
| 15 | 112 of 206 | 58 of 96 | 198 of 205 | 93 of 96 |
| 30 | 47 of 206 | 24 of 96 | 204 of 205 | 95 of 96 |
| 60 | 20 of 206 | 12 of 96 | 201 of 201 | 96 of 96 |

Other worlds' patterns with the same steps take its place, and a text without identifiers and times cannot
tell them apart. What the search finds in a large library is **the kind of attack, not the attackers**. Who
they are is known from exact identifiers only, which need no search.

**Genuine customers.** The cases that get an accepted pattern, of all 170 attack cases and 917 genuine
customers' cases before wave 3. Here the library is complete from the first day, which it is not in a replay:

| Patterns | Attack: top 3 | Attack: all checked | Genuine: top 3 | Genuine: all checked |
|---|---|---|---|---|
| 3 | 110 | 110 | 19 | 19 |
| 6 | 125 | 125 | 24 | 24 |
| 15 | 134 | 134 | 27 | 28 |
| 30 | 133 | 134 | 28 | 28 |
| 60 | 134 | 134 | 28 | 28 |

More patterns help more attack cases and touch more genuine ones, and the limit of three hardly changes
either. An accepted pattern only adds to a case's score. How many customers would be stopped was not counted.

### The order of writing

FakeMeko puts the newest first among equal scores, so the counts depend on the order in which the patterns
were written. The tables above have the order of the seeds. The opposite order gives:

| Patterns | Top 3 holds an accepted one | At rank 1, 2, 3 | Own crew's accepted pattern in the top 3 | Cases |
|---|---|---|---|---|
| 3 | 224 of 224 | 206, 17, 1 | 206 of 206 | 96 of 96 |
| 6 | 223 of 224 | 199, 17, 7 | 201 of 206 | 93 of 96 |
| 15 | 222 of 224 | 199, 10, 13 | 132 of 206 | 62 of 96 |
| 30 | 223 of 224 | 213, 8, 2 | 68 of 206 | 36 of 96 |
| 60 | 219 of 224 | 214, 0, 5 | 30 of 206 | 17 of 96 |

The first column of counts is the same in both, but that is chance. Two orders do not show how far a count can
move, so the 60 patterns were also written in 30 random orders. This is not in the rule; it was added after
the count:

| Of the 60 patterns | Order of the seeds | Opposite order | 30 random orders |
|---|---|---|---|
| Top 3 holds an accepted one, of 224 updates | 219 | 219 | 211 to 219 |
| The same, of 110 cases | 110 | 110 | 107 to 110 |
| Accepted one at rank 1, of 224 updates | 195 | 214 | 192 to 217 |
| Own crew's accepted pattern in the top 3, of 206 updates | 20 | 30 | 19 to 35 |

So the two orders of the rule are at the upper end for the top 3: a fair reading is 94% to 98% of the
updates. The own crew's pattern is there for 9% to 17%.

### What a search is then good for

**No search at all is better here, in quality and in cost.** Code that checks all 60 patterns finds an
accepted one for all 224 updates. One check took 14 to 19 microseconds on our server, so all 60 take about
a millisecond. A search on live Meko takes about 1.2 seconds and one metered call. By these two numbers a
search saves time only from tens of thousands of patterns on. Arm C could do without it today: the steps of
every pattern it learned are in the process already, and a search's answer is looked up there.

What is left for a search:

- **A library too large to check** on every update, or one that a process does not hold and cannot read
  once at its start.
- **A short list for someone who reads it.** Code accepts 25 of 60 patterns on average, too many for an
  analyst or a model. On FakeMeko the search put an accepted one first for 192 to 217 of
  the 224 updates, in the orders of writing we counted; on live Meko for 107, and for 210 with
  [one more word](library-ranking.md#the-live-result-with-one-more-word) in each question. Code could shorten the list
  too, by the strength of the match. We have not compared the two.
- **Text without steps**, such as an analyst's note or a playbook, where code has nothing to check. This
  page does not measure that.

<!-- live-result: `rta publish` writes this section, never by hand -->

## The live result

> On 24 December 2026 the 60 confirmed patterns of 20 development worlds were stored in one datapack on live Meko. For 110 of 224 case updates (59 of 110 cases) one of the three patterns it returned was one that code accepts. On FakeMeko it was 219 (110 cases); three patterns drawn at random would do it for 171. The 60 patterns have 16 different texts. Exploratory, on development worlds: not a result of the study.

| The case updates that were answered | Live Meko | FakeMeko |
| --- | --- | --- |
| Top 3 holds an accepted pattern, updates | 110 of 224 | 219 of 224 |
| Top 3 holds an accepted pattern, cases | 59 of 110 | 110 of 110 |
| Top 3 holds the own crew's accepted pattern, updates | 17 of 206 | 20 of 206 |
| Top 3 holds the own crew's accepted pattern, cases | 10 of 96 | 12 of 96 |
| First accepted one has the same playbook, updates | 104 of 104 | 201 of 201 |
| First accepted one has the same playbook, cases | 54 of 54 | 96 of 96 |
| First accepted one at rank 1, updates | 107 | 195 |
| First accepted one at rank 2, updates | 3 | 14 |
| First accepted one at rank 3, updates | 0 | 10 |
| Three at random would do, updates | 171.2 | 171.2 |

- The top 3 held an accepted pattern for 109 updates fewer than on FakeMeko. With all 224 updates answered, FakeMeko's own count moves between 211 and 219 with the order of writing alone, so a difference of a few updates says nothing.
- 42 of 42 different queries were answered, for 224 of the 224 updates. Both columns count only these updates.
- 0 queries got fewer than three patterns, and 0 hits were no pattern of the library.
- Patterns shared with FakeMeko's answer: 3 of three for 0, 2 of three for 1, 1 of three for 2 and 0 of three for 39 queries. By text, as patterns with the same text can change places: 3 of three for 1, 2 of three for 0, 1 of three for 2 and 0 of three for 39.
- Asked once more at the end, 10 of 10 queries got the same answer, and 10 the same patterns in any order.

The run calls nothing of it incomplete.

It took 3 minutes. Every number of this section is from [`results/library-live.json`](results/library-live.json).
<!-- /live-result -->

**A second live run, the same day, with one more word in each question:** the top 3 held an accepted pattern for 223 of the
224 updates. For 11 of 205 updates of attacks the first accepted one had another playbook, which did not happen above. The
word is an opt-in that the study does not use
([the live result with one more word](library-ranking.md#the-live-result-with-one-more-word)).

## The live run

**It <!-- live-status -->ran on live Meko on 24 December 2026 ([the live result](#the-live-result))<!-- /live-status -->.** `rta library --live-confirm` stores the 60 patterns in one new datapack on live Meko and
asks the 42 different queries of the 224 updates, so no sample is needed. It then asks the ten most used
once more. The rule above says what is reported. One count was added after the offline result and before any
live run: how many of a query's three answers have the same **text** as on FakeMeko, because patterns with
the same text can change places freely.

It goes the way of [the live showcase](live-showcase-runbook.md) and has its refusals, its time window and its log.
Its calls go into a traffic pool of their own. No case is decided, and no model is called.

| Bucket | Calls | Allocation |
|---|---|---|
| `context_search` | 53 | 67 |
| `memory_add` | 60 | 75 |

It takes about 3 minutes and one datapack of the plan's 50. It fits in December after the showcase, which
leaves about 290 context searches, or before it: the showcase needs 415 to start, and about 570 would be
left.

The live answers are compared with live Meko's lower score for a pattern that holds every word of the question, and with
those of a second run with one more word in each question: [why live Meko chose as it did](library-ranking.md).

### The commands

On the server, in the folder of the showcase, with the same two conditions: nothing else uses the Meko
account, and `<n>` is the number of datapacks that the portal lists now. If the portal's usage page shows a
count above 0 this month, add it to the last two commands: `--portal context_search=<count>`. `<commit>` is
a commit of `main` that has this page. Not while the showcase runs, because it runs from the same folder.

```sh
cd ~/live-showcase     # without that folder: the first line of the showcase's commands makes it
git fetch origin && git checkout --detach <commit> && uv sync --frozen
RUNS="$PWD/data/generated/library"; mkdir -p "$RUNS"

uv run rta library                             # the offline count and the dry run: a minute, no quota
RTA_MEKO_MODE=live uv run rta library --check --datapacks <n>   # no Meko call; every line must say ok

systemd-run --user --collect --unit=rta-library --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_MEKO_MODE=live --property=RuntimeMaxSec=1h \
  --property=StandardOutput=append:"$RUNS/library.log" --property=StandardError=append:"$RUNS/library.log" \
  "$PWD/.venv/bin/rta" library --live-confirm --datapacks <n> --out "$RUNS"
```

The log ends with the counts on live Meko and on FakeMeko side by side. Each answer is also written to
`answers.jsonl` in the run's folder as it arrives. `INCOMPLETE` lines name what Meko did not store or
answer. A failed run is not repeated on its own; `--again "<why>"` starts another. What the showcase's page
says about its messages holds here too.

### What may be said afterwards

Only for a completed run, every number from its own log, FakeMeko's and the random pick's too: they are
counted for the updates that Meko answered. With all 224 answered they are 219, 110 and 171. FakeMeko's own
count moves between 211 and 219 with the order of writing alone, so a difference of a few updates says
nothing.

> On `<date>` the 60 confirmed patterns of 20 development worlds were stored in one datapack on live Meko.
> For `<n>` of `<updates answered>` case updates (`<n>` of `<cases>` cases) one of the three patterns it
> returned was one that code accepts. On FakeMeko it was `<n>` (`<n>` cases); three patterns drawn at random
> would do it for `<n>`. The 60 patterns have 16 different texts. Exploratory, on development worlds: not a
> result of the study.

Name whatever the log calls `INCOMPLETE` with it. The numbers go on this page, beside the offline ones, and
a worse number than FakeMeko's is said the same way. Do not say that Meko finds the right crew, that a
search is better than checking every pattern, or anything about a library of 60 *different* patterns. Before
the live run, say only that the search was counted on FakeMeko, whose ranking is not Meko's.
