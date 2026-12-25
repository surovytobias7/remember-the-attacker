# 2026-12-25: each bank of the exchange keeps its own datapack

Opt-in mode only ([two banks that teach each other](../exchange.md)). No arm, no other mode, no freeze record and no
number of the study changes.

**What changes.** Until now both banks wrote to the same two datapacks, so each could read the other's signals, decision
turns and case files. Now each bank has a datapack of its own for these and for its person's decisions. Both share one
more, which holds the signed patterns and the signed withdrawals. That goes for every replay of the exchange, the demo's
tab "Two banks", the review list, the person's decision and the live run, which then makes three datapacks instead of
two.

**Why.** A detector never counted the other bank's signals, so sharing them gave nothing, and it is the first thing a
bank would ask about.

**Why a decision can change at all.** A search returns the few best memories of a datapack. Signals of the other bank
took places among them, although none of them could count. And a review list read what was derived from what in the turns
of both banks.

**The rule, written before anything was counted in the new layout.**

- All rows of [the count](../exchange.md#the-rule-of-the-count) and of the review list are counted again on the same
  development worlds, and every decision of every row is compared with the old layout's.
- The new layout replaces the old one whatever the numbers say, and every changed number is published with the reason.
- The one exception is that something breaks: in the row "exchange" of either kind, more than two attacks fewer are
  caught or more than two genuine customers more are flagged than in the old layout. Then it does not go in without the
  owner's decision.
- Scores, weights, cutoffs, the rule of the count and the choice of the example stay as they are. If the example no
  longer fits its rule, the rule chooses another one.

**What came out,** on the 20 development worlds in both kinds, rules agents and FakeMeko. Nothing broke. In the row
"exchange" 111 of 62,515 scores went up and none went down. Six decisions became a hold instead of a step-up: one attack
more is caught in the normal worlds (99, now 100; without reuse still 58), and one genuine customer more is flagged in
each kind (54, now 55; 53, now 54). World 105 now has another wrong confirmation by the same rule, because its first
genuine customer who is flagged is another one. The example is the same. In two worlds the review list names three cases
fewer among those only for a look, because the bank no longer sees that a pattern came from the mistake over one that only
the other bank used. All numbers: [the count](../exchange.md#does-it-help).

**The live run** makes three datapacks instead of two and asks for one memory search more: 98 turns, 100 memory searches,
105 context searches and 104 memory writes in the dry run. It has not run on live Meko.

**What stays in the old layout:** the recorded sessions of the [investigator's](../investigator.md) questions 4 and 5.
They were asked when both banks used the same two datapacks, and they are not changed. If one of these questions is asked
now, it reads Bank B's own datapack and the shared one.
