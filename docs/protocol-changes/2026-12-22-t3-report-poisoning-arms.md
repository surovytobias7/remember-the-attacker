# 2026-12-22: descriptive rows of D and D-naive, and cost and latency per world

After the tuning freeze, and after the reported results were known. The protocol's rules are
unchanged: this adds descriptions that the protocol already asked for and the evaluator left out.

- **What the protocol asks** ("Descriptive results"): "Everything below is reported without tests,
  for every arm unless a row names one", and "Every metric per world, with mean and standard
  deviation". Until now the evaluator had no detection or descriptive rows for D and D-naive, and
  cost and latency only pooled per arm.
- **What was added.** `rta/eval/added_rows.py`, reached from `rta eval` and `rta eval --frozen`, adds
  two keys to `eval.json`, and their tables to `eval.md`:
  - `descriptive.poisoning_arms`: the arms-table row and every descriptive result of D and D-naive,
    from the harness's own functions, each arm at its own frozen τ;
  - `descriptive.cost_and_latency_per_world`: for every arm, each world's cost and latency per 1,000
    of its events, with the mean and the sample standard deviation.
- **No test.** The two arms enter no test but H6, as before. No p-value was computed for the new rows,
  and nothing is concluded from D's or D-naive's rows next to arm C's.
- **May they be scored like the other arms?** Yes: each run holds one decision per world event, checked
  as for every arm, and the injected contacts' decisions are kept apart. They are not a clean
  comparison with arm C: each run asks the model afresh, and D-naive's raw transcripts, stored as
  memories, can take a recall slot from genuine evidence (D's id-only turns do not on FakeMeko). The
  results page says so.
- **Still not reported: step-ups an attacker would have passed** ("Decisions and flags"). The protocol
  says "only if the playbook gives them the factor", but not which factor a step-up asks for, and no
  decision records one. The generator's `attacker_factors` does not settle it: for a stolen session
  the answer depends on whether a step-up accepts a session, and for the help-desk playbooks the
  attacker holds the push factor only after enrolling a phone. The research notes' sketch of step-up
  outcomes (`ato_fraud_domain.md`) also makes them depend on the step-up's method. Any count would
  need a rule made now, after the results, so none was made.
- **The results page and one chart.** `rta/ui/results_app.py` shows the two rows when the report has
  them. The early-catches chart no longer says that the report has no detection row for D and D-naive;
  its bars are the same.

**What informed it.** The reported results were known, with H6, the actions on the targeted events and
the two arms' pooled cost. Their detection and descriptive counts were not: the code, its tests, this
entry's rules and the decision to state D's wave-2 count next to arm C's in the page's summary,
whatever it is, were committed before the saved runs were scored for them. No arm, cutoff, prompt,
rule, test or verdict changed, and no arm was run.
