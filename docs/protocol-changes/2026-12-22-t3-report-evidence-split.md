# 2026-12-22: what memory evidence arm C's early wave-2 catches had

After the tuning freeze, and after the reported results were known. The protocol does not ask for this
split. It is an added description: no rule, arm, cutoff, prompt, test, verdict or published number
changes, and no arm is run.

- **The question.** On wave 2, arm C caught 108 of 120 campaigns early and arm A 75. How much of the
  difference did Meko's recall carry, and how much a plain match of exact identifiers? On the
  development worlds `rta recall` had answered it for the rules agents: of 30 extra catches, 22 by an
  exact identifier, 7 by a recalled pattern and 1 by a shared signal
  ([`docs/detection.md`](../detection.md), "Pilot on the development worlds").
- **The definition is the pilot's, unchanged,** and its own code (`rta.detect.recall_report`): the
  strongest memory evidence in the case at arm C's first flagged event before completion, in the order
  exact identifier, recalled pattern, shared signal, none. `rta/eval/evidence.py` counts it for the
  campaigns that only arm C caught early (the pilot's extra catches), and for all that arm C caught
  early. On the development worlds with rules agents it gives the pilot's 22, 7, 1 and 0.
- **Meko's recall is credited with two classes only:** the recalled pattern and the shared signal. Exact
  identifiers are matched in process and never stored in Meko or recalled from it.
- **What was decided for the model runs, before counting.** With rules agents the two arms differ only by
  memory, so evidence at the flag is what the catch rested on. A model run asks the model afresh, so arm
  C can also catch a campaign because its answers differed. The classes stay as they are, and two counts
  are added:
  - per class, the catches that **needed memory's own weight** in the score: with the same recorded
    channel risks and without that weight, no event before completion reaches arm C's cutoff. This
    compares arm C with itself. The model saw the confirmed patterns when it gave its risks, and an
    exact identifier can also make arm C ask its agents where arm A does not, so the count can
    understate memory's part. With rules agents on the 20 development worlds it is exactly
    the 30 extra catches, among all 110 of arm C's;
  - of the catches by an exact identifier, those in which **a recalled memory had been verified too** by
    then, because the classes name only the strongest evidence.
- **Two additions after the count.** The last count above takes a recalled pattern and a shared signal
  together; after it was known, the number with a recalled pattern was added next to it. And the report
  says on how many events arm C asked its agents and arm A did not (none in the reported runs). No other
  count or definition changed.
- **Where it goes.** A new key of `eval.json`, `descriptive.memory_evidence`, a section of `eval.md`, and
  a short table next to the primary result in [`docs/results.md`](../results.md). The frozen evaluator now
  also reads arm C's `trace.jsonl`, and refuses traces that carry another run's id, do not belong
  to the run's decisions or do not give their recorded scores.

**What informed it.** Known before: the reported results, the pilot's split, the published
[walkthroughs](../walkthroughs-reported.md), and the exploratory table in
[`docs/v2-protocol.md`](../v2-protocol.md), in which arm A's flags plus arm C's flags with an exact
identifier catch 105 wave-2 campaigns early, which already points to most of the answer. The split itself
was not known: the definition, the code, its tests, this entry and the decision to publish the table near
the primary result, whatever it shows, were committed before the saved runs were read for it.
