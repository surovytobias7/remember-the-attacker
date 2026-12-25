# 2026-12-25: a person decides a case of the review list

- **What.** `rta exchange --review --decide {advice,release,keep}` and one more step in the demo's tab "Two banks": a
  person decides one case of the [review list](../exchange.md#the-review-list), and the bank keeps the decision in Meko
  as a turn signed with its own key ([page](../exchange.md#a-person-decides)).
- **Why.** The list advises and releases nobody, so the story of a mistake ended with a customer who was still blocked.
- **What it stores.** One turn in a conversation of its own, in a copy of the replay's FakeMeko: the case, the run, the
  decisions concerned, the withdrawn pattern by its hash, the advice, the decision, a fixed reason word and the time. No
  customer and no identifier.
- **What stays.** Everything a detector decides: a test logs the decision while both detectors go on and compares every
  decision. Nothing that runs a detector imports it, so the live run's calls and caps are as before. The count of the
  review list and all published numbers are unchanged.
- **How the case is chosen.** The first genuine customer on the lists for whom the rule advises a change. That is the
  evaluator's view, used only to choose the example, and the page and the screen say so.

Development worlds, rules agents and FakeMeko. No arm, prompt, rule, cutoff, freeze record or published number changed,
and no reported world is read or run.
