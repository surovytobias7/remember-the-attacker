# 2026-12-23: exploratory, a probe of live Meko's search

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule,
cutoff, search limit, test or published number changes, and no world is read or run.

- **Why.** In the two live tuning runs live Meko almost always left out the signals that hold every word of the
  question ([`docs/live-evidence.md`](../live-evidence.md)), and we did not know why.
- **What.** `rta searchprobe` stores twelve made-up memories and asks 22 searches. The possible causes and the
  rule that reads the answers are in [`docs/search-probe.md`](../search-probe.md). The rule was committed before
  any live run; it has not run live. By default the command runs on FakeMeko.
- **What informed it.** The published counts of the live tuning runs, the recorded replies of the research
  spikes, and the public code of Meko and mem0.
- **What changes outside the command.** A search hit now carries Meko's own cosine similarity
  (`raw_similarity_score`) where a reply has one, and a recording made from now on keeps that number. Only the
  probe reads it: no trace, score or decision holds it, and a reply without it, or with something else in its
  place, is read as before. FakeMeko does not send it. The checks of the showcase skip the count of datapacks for
  a run that makes none.
