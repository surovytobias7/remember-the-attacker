# 2026-12-24: exploratory, asking for more proof when an exact match is all the detector has

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule, cutoff or
published number changes, and no reported world is built, read or run. Nothing ran on live Meko and no model was called.

- **Why.** [The count of genuine customers who share an identifier](../shared-identifier-stress.md) found that memory
  usually blocks such a customer.
- **What.** An opt-in variant (`rta/detect/ask_first.py`), called from the pipeline by a short hook. It turns a hold or
  block into the existing step-up when an exact match alone carries it. It is off in every arm, the demo and the
  showcase, and it never changes a score or the memory. A test compares a whole run without it with the hash of the
  same run before it existed. `rta askfirst` counts it on the development worlds 100-119 with rules agents and
  FakeMeko at the cutoff 72, with 0%, 1% and 5% of the genuine customers colliding.
- **What informed it.** The result of the earlier count, on the same worlds. So this is development evidence and no
  independent test. The rule, two secondary variants and the results that would speak against it are in
  [`docs/ask-on-exact-match.md`](../ask-on-exact-match.md), committed and pushed before the code of the variant and
  before any count. A second commit, also before any code, added point 5 (two different remembered identifiers).
- **After the first count.** Two descriptions were added: what ended the question, and today's detector at a higher
  cutoff. The page names them. The review found one place where the code set aside more signs than the rule says; the code
  was corrected, and the count run again gave the same file. The rule did not change.
- **What follows.** Nothing is switched on.
