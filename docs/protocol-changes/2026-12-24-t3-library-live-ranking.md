# 2026-12-24: exploratory, why live Meko chose other patterns than FakeMeko from the library

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule, cutoff, search
limit or published number changes, and no reported world is read or run. Nothing new has run on live Meko.

- **Why.** On 24 December `rta library` ran on live Meko. An accepted pattern came back for 110 of 224 case updates, on
  FakeMeko for 219, and three at random would do for 171. The [live probe](2026-12-24-t3-search-probe-live.md) of the same
  day had shown that live Meko gives a memory with every word of the question about half its score.
- **What.** `rta libraryranking` compares the 42 live answers, committed as a data file, with that score. The rule is in
  [`docs/library-ranking.md`](../library-ranking.md), committed and pushed before the comparison was computed.
- **Result.** Explained, if words are read as in mem0's public code: the same three texts in the same order for 35 of 42
  questions, and the same yes or no for 219 of 224 updates. Partly explained with plain words.
- **What is prepared and has not run.** `rta library --extra-word`: the library run with one more word in each question,
  which no memory holds. Without the option the command does what it did. The frame of the live runs outside the study
  can now give a run a lower limit of datapacks; only this one has it.
- **What informed it.** The live counts, the probe, and a look at the questions and patterns without the answers. The rule
  names them.
- **Not in the rule.** Three counts that judge the agreement: three at random without the full patterns, 30 orders of
  writing, and the questions without a full pattern.
