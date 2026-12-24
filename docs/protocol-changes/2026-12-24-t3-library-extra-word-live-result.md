# 2026-12-24: exploratory, the pattern library ran on live Meko with one more word in each question

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule, cutoff, search
limit or reported number changes, and no reported world is read or run.

- **What.** The one live run of `rta library --extra-word`, prepared in
  [2026-12-24, the library's live ranking](2026-12-24-t3-library-live-ranking.md), with the rule and the prediction
  committed there. 60 patterns of the development worlds 100-119 in a new datapack, 42 questions for 224 case updates, no
  detector and no model. It was the first start, and complete.
- **Result.** An accepted pattern came back for 223 of 224 updates. The first live run without the word had 110, FakeMeko
  has 219, three at random 171. By the rule the word "brings them back". The prediction was more than 171, and probably 211
  to 219 ([`docs/library-ranking.md`](../library-ranking.md#the-live-result-with-one-more-word)).
- **Not better.** For 11 of 205 updates of attacks the first accepted pattern has another playbook. Live Meko and FakeMeko
  give the same three texts for 12 of 42 questions.
- **Not in the rule.** After the run we counted the patterns with every word of the question: 114 of 114 places with mem0's
  words and 49 of 96 with plain words, where the first run had none. The run kept no scores, so they could not be checked.
- **What does not change.** The frozen system asks as before. The word stays an opt-in, off in every arm.
