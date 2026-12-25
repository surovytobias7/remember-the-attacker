# 2026-12-25: a question to the investigator that needs several decisions

- **What.** `rta ask --question 5` asks the [investigator](../investigator.md#a-question-about-several-cases), as
  somebody of Bank B after the withdrawal in the [exchange's](../exchange.md) story on development world 101: "Which of
  our cases did this withdrawn lesson touch, and what should we do about each?" **It is not asked yet.** It will be
  asked once, on FakeMeko, and that session is published whatever it says.
- **Why.** Question 4 took one lookup. This one needs the withdrawal and more than one decision.
- **One lookup more,** `list_decisions`, for this question only. For a pattern that an earlier lookup brought back, it
  lists the decision turns that name the run of Bank B's own detector, in the cases in which the pattern counted: the
  event, the case, the action, and whether the pattern counted. It gives no reason, no score and no advice. A turn holds
  no time, so the list has none. In this world it names every direct case, so the comparison tests above all what the
  investigator advises about each.
- **The prompt** for this question is the one for the others, with that lookup, with "withdrawals of such patterns"
  added to what a search for patterns brings (it always did), and with a paragraph that asks for a list of the cases,
  with one of six actions for each. The paragraph names all six in alphabetical order. It does not say how many cases
  there are or which action is right.
- **What stays.** Questions 1 to 4, their recorded sessions, their prompt and their answer's form. A test compares the
  prompt's hash.

**What is compared, and how.** This is written before the question is asked. After the answer, code reads Meko through a
connection of its own and makes the [review list](../exchange.md#the-review-list) for Bank B, as
`rta exchange --review` does. The model never sees it. Its *direct* cases are those in which the withdrawn pattern itself counted, or may have. Its
*indirect* cases are those in which only a pattern counted that was derived from it.

- A case is the same if its id is the same, letter for letter. The advice is the same if both chose the same action.
- A direct case that the answer does not name is missed. A case that only the answer names is one too many.
- An indirect case may be left out. If the answer names it, "look again" and "keep" both agree with code's list, which
  only asks for a look.
- If the answer names a case more than once, its advice is the same only if each of the advices agrees.
- The result is *the same* if nothing is missed, too many or advised otherwise. It is *incomplete* if cases are missed
  and the rest is the same. Everything else is *not the same*. No answer at all counts as an answer without cases.
- Beside each direct case stands how many of its listed decisions the investigator opened. This changes no result.
- If code could not read some conversations, or could not make its list at all, that is printed, too.

The comparison reads only the list of cases in the answer, not its sentences. Code's list is a fixed rule over turns that
nobody signed, so it is no proof either. Where the two differ, a person has to look which is right.

- **What informed it.** The exchange's story on development world 101 and its review list, both made earlier. We knew
  code's list when we wrote the question and this rule. No model was asked while we wrote them. No arm result.

No arm, prompt of an arm, rule, cutoff, freeze record or published number changed, and no reported world is read or run.
