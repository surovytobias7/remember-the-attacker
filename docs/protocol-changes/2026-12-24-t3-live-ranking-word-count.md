# 2026-12-24: exploratory, the live search order on FakeMeko, and one more word in the question

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule, cutoff,
search limit or published number changes, and no reported world is read or run. Nothing has run on live Meko.

- **Why.** The [live probe](2026-12-24-t3-search-probe-live.md) showed that live Meko gives a memory with every word
  of the question about half its score. FakeMeko does not, so every offline count was made with a kinder search.
- **What.** Two opt-in parts, both off everywhere but in the count. `FakeMeko(every_word=measured)` gives such a memory
  the live score. `attach_extra_word(memory)` adds one word that no memory holds to each question. A test checks that
  without them decisions, traces and calls stay byte-identical.
- **The count.** `rta liveranking` replays the development worlds 100-119, normal and without reused identifiers, with
  rules agents and the cutoff 72, for one detector and for a second detector with signed patterns. The rule is in
  [`docs/live-ranking.md`](../live-ranking.md), "The rule", committed and pushed before the code was written.
- **Result.** The live score takes most of the best-fitting signals out of the answers. No catch, no flagged customer
  and no action changes, so the extra word has no effect on catches.
- **What informed it.** The probe's result, and the published counts of the
  [second detector](2026-12-23-t3-second-detector-study.md) on the same worlds. The rule names both.
- **Not in the rule.** How many of these questions were as long as the probe's was counted from the start. Two things
  were added after the count to explain the result: what happened to the questions of cases long enough for a signal
  to be accepted, and which question still got one back.
