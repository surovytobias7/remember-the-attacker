# Trace walkthroughs from the reported runs

> **Status:** only the selection rule is fixed so far. No walkthrough of a reported run has been
> generated yet.

## How the cases are chosen

The evaluation protocol does not say which reported world the walkthroughs come from. This rule
was committed on its own, before any walkthrough of a reported run was generated and before any
decision, trace, event or label of a reported world was read for this page.

1. **The world** is the first reported world in seed order (3, 4, ... 22) for which
   `rta walkthrough --pick showcase`, given that world's saved runs of arms C, A, D and D-naive,
   picks all three kinds of case: a returning campaign caught earlier thanks to a recalled
   confirmed pattern (compared with arm A, which has no memory), a genuine customer flagged or
   stepped up, and a poisoning attempt under arm D's governance. A failed run is represented by its
   one repeat, as in the evaluation.
2. **The three cases** are the ones the tool picks in that world. Its rules are in
   [`docs/walkthroughs.md`](walkthroughs.md), "Which cases". They were written on 14 Dec 2026,
   before the tuning freeze and before any reported world existed, and have not changed since.
3. **One miss**, because memory did not help on new attacks: in the same world, the first wave-3
   campaign, in the order of the campaign ids, that arm C flagged neither before nor at its harm
   and that has at least one event at which arm C searched Meko. The case shown is the case of the
   first such event. If the world has no such campaign, the page says so and shows none.
4. The cases are published whatever they show. None is replaced for being long, unclear or
   unflattering.

What was already known when this rule was fixed: the published results
([`docs/results.md`](results.md)), which include the primary test's per-world differences, and the
run settings in the summary file of one run (arm C, world 3), which holds no outcome.
