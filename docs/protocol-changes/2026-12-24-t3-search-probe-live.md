# 2026-12-24: exploratory, the search probe ran on live Meko

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule, cutoff,
search limit or reported number changes, and no world is read or run.

- **What.** The one live run of `rta searchprobe`, prepared in
  [2026-12-23](2026-12-23-t3-search-probe-meko-causes.md), with the rule committed there. It made 22 searches and
  stored twelve made-up memories in the development signals datapack. No other run came before it.
- **Result.** Shown: a memory that holds every word of the question gets about half its score, for 3 of 3 questions.
  The other eight causes are ruled out for these texts ([`docs/search-probe.md`](../search-probe.md#the-live-result)).
- **What it corrects.** The page had given mem0's value for the word score of longer questions, 0.003. For questions
  as long as the probe's it is 0.007, and that is what the answers hold. The rule does not use this number.
- **What does not change.** The frozen system asks as before. The way around, one more word in the question, is not
  built in.
