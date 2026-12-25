# 2026-12-25: the review list looks at what the bank's own analyst has confirmed

Opt-in mode only ([the review list](../exchange.md#the-review-list)). No arm, no detector's decision, no freeze record
and no number of the study changes.

**What changes.** The advice was a rule of two actions only: what the detector did, and what it does without the withdrawn
pattern. Now the list first asks whether the bank's own analyst has confirmed the case as an attack. If so, the advice is
"keep: your analyst has confirmed this attack".

**Why.** We saw it in the demo's world 101. Bank B blocked C0086 on 7 November, and its own analyst confirmed that attack
a day later. The wrong pattern was withdrawn on 10 November, and the list then advised to lower that block to a hold. The
bank knew better. **So this change was made after we had seen world 101 and the counts of the first rule** (6 of 17 cases
changed, 4 of them of genuine customers, so 2 of attacked ones).

**The rule, written before anything was counted with it.**

- A case is confirmed if a confirmation of the bank's own analyst names an event of it. The bank knows this from its own
  confirmations. It is not read from Meko, and no label is used: an attack that the analyst has not confirmed does not
  count.
- Only what the bank knew when the list was made counts. That moment is the time of the last decision on its case list, or
  of the withdrawal if that is later, because the list already rests on every decision until then. A confirmation from
  that moment or later does not count, and neither does one that was withdrawn by then.
- It goes before every other advice except "nothing to undo", also before "look again" and for the cases that are only for
  a look.
- What the two actions alone would advise is still counted beside it, so that the numbers of the first rule stay visible.
- The list is counted again on the same 40 development worlds, and the new numbers are published whatever they are.

**What came out,** the same in both kinds of worlds. The mistake touched the same 17 cases, and the two actions alone still
say what they said: 6 cases changed, 4 of them of genuine customers. The banks' analysts had confirmed 8 of the 17. For 7
of these the block stays with either rule. The eighth is C0086, so the list now advises to change 5 cases, not 6, in the
same 5 worlds. Four are of genuine customers. The fifth is of an attacked one (world 107): no analyst had confirmed that
attack, and the advice is still to release the customer and ask for one more proof. Had only confirmations before the
withdrawal counted, the same 5 cases would be left. Of the cases only for a look, 21 of 28 are confirmed attacks (without
reuse 18 of 21).

**What stays.** The rule of the two actions, the scores, and which cases are on the list. The investigator's question 5 was
compared with a list of the first rule, and that comparison stays as it was: without confirmations the code gives the first
rule's list.
