# 2026-12-14: rta eval fits D's and D-naive's cutoffs and gates H6 on them

Corrects this branch's earlier entry in the Changes section of the protocol (13 Dec 2026, "result
header, three descriptive rows, run records and H6 in the evaluation harness"), which said the
harness runs D and D-naive with no τ. Decision 4 has since closed gap G9: each poisoning arm gets
its own τ on FakeMeko from its own tuning runs, and an arm infeasible at the budget (τ = 101) enters
H6 with p = 1 ("Operating point").

- `rta eval` now replays both tuning worlds for D and D-naive, fits each one's τ with the same
  procedure as every arm (`fit_cutoff`, which agrees with `pooled_cutoff` and `rta run --fit
  --poisoning`), and replays the evaluation worlds at that τ. Their τ is in the result header.
- H6 enters the family with p = 1 when either arm's τ is 101, as well as when an arm is missing or
  had a model fallback.
- `run_eval` refuses a model client that is not strict whenever any requested arm uses model
  agents, the poisoning arms included; before, a run of D and D-naive alone skipped that check.

No citation count depends on τ, so on the development worlds (rules shape, FakeMeko) H6's counts
are unchanged. No arm, detector, memory or scoring code changed, and no arm result informed the
change: review round 4 of PR #50 found the missing feasibility gate and strict check against the
protocol's text.
