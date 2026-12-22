# A pattern library larger than the search limit

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it.

In every world of the study the analyst confirms three patterns, and every pattern search asks for three
(`RECALL_LIMIT` in [`rta/detect/memory.py`](../rta/detect/memory.py)). The search always returns every
pattern there is, so no run of the study says how well a search finds the right pattern in a library of
a realistic size. This page asks that.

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

Not counted yet.
