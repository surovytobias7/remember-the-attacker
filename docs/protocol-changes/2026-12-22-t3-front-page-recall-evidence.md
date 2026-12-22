# 2026-12-22: the walkthroughs' reason says how the attack was matched

No protocol rule, arm, prompt, memory, search limit, cutoff, score or saved run changes, and no number.

- **What was wrong.** `rta walkthrough` gave the reason for its first case as "caught earlier thanks to a
  recalled confirmed pattern" also when the match was an exact identifier. Code keeps identifiers in
  process and never sends them to Meko, so that match is no recall.
- **What it says now.** "A confirmed attack recalled by its steps" or "a confirmed attack remembered by an
  exact identifier", by the match (`how`) that the trace records. The rules that pick the cases are the
  same, and so are the cases.
- **The published pages** were generated again with the commands they give, the example of development
  world 100 and the walkthroughs of the reported world 3. One generated line changed in each, and the text
  written by hand around it; everything else is the same, byte for byte. World 3 was rebuilt from its
  seed for rendering only, as on 21 Dec 2026
  ([that entry](2026-12-21-t3-reported-run-walkthroughs.md)), and gave the same `events.jsonl`. No arm was
  run on it, and no model or Meko was called.

Whether an arm result informed this: no. A reader of the published pages found the wrong word.
