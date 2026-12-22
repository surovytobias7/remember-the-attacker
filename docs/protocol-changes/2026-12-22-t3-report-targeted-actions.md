# 2026-12-22: the actions on H6's targeted events are reported

After the tuning freeze, and after the reported results were known. The protocol's rules are
unchanged: this adds a description that the protocol already asked for and the evaluator left out.

- **What the protocol asks** ("H6 in detail"): "The actions taken on the events a claim targets are
  reported per arm, at each arm's own frozen τ, as a description". Until now
  [`docs/results.md`](../results.md) said that the evaluator's report did not have them.
- **What was added.** `rta/eval/targeted.py`, reached from `rta eval` and `rta eval --frozen`, adds
  `descriptive.targeted_actions` to `eval.json` and one section to `eval.md`: per claim, D's and
  D-naive's counts of allowed, stepped-up, held and blocked events, and the number of events on
  which the two arms' actions differ. It has no test and no p-value and enters no claim.
- **The definition is the one in the freeze commit.** The events come from
  `rta.detect.poisoning.targeted_actions` (the world events of a claim's account after its
  injection), and the count of different actions is the one of `rta.detect.h6`. Both files are
  unchanged since the freeze commit. Only the layout of the table was chosen now.
- **Development worlds.** Wave-3 attack events and every event of a customer who is a victim in
  wave 3 only are left out, as everywhere in the harness. On the reported worlds nothing is left
  out.
- **Both versions of the results.** The 120 saved reported runs were scored again with nothing
  replayed. Without the new key, `eval.json` equals the report of the code before this change, so
  every number published before is the same under both versions.
- **Other descriptive rows.** `docs/results.md` now also shows figures the evaluator already
  computed but the page left out: benign customers per world, the cutoff sweep, the per-world
  spread, analyst load, time early on waves 1 and 3, cost and latency, and pauses. The page lists
  what is still not reported.

**What informed it.** The reported results (H6 included) were known when this was written, and the
author saw the new counts before writing the text around them. No arm, cutoff, prompt, rule, test or
verdict changed, and no arm was run.
