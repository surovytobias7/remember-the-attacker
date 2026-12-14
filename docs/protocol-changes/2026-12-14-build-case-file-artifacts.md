# 2026-12-14: case-file artifacts and token usage in the decision trace, opt-in

([`docs/detection.md`](../detection.md), "Case files and token usage".) With the opt-in
`meko_trace=True`, each case update builds a deterministic case file (run, case and event ids,
signal names, each channel's risk, the recalled and accepted pattern ids, a corroboration's
evidence, the evidence ids, the score, the action and the guard verdict; no label, account id or
text) and, with memory on, stores it with `artifact_put` through the decider's gateway. Its sha256
goes into the decision turn's metadata and the trace line, and `run_world` writes the case files to
`case_files.jsonl`. With model agents, the token counts of each CLI call the replay makes (input
with cache reads and writes, and output, per answering model) are sent with `track_token_usage`
from the calling agent's gateway and kept in the run statistics; calls a parallel prefetch makes
before the replay are not sent. FakeMeko's artifact ids are now content-addressed
and no longer draw on its id counter, so storing a case file changes no memory id.

It is off in every arm, the harness, the pilot, the stress, poisoning and model runs, because it
adds one `artifact_put` per case update with memory on, one `track_token_usage` per model call,
turn metadata and two trace fields, which would change the frozen arms' Meko calls and outputs; on
live Meko the extra calls would also use the shared rate limit. Only the demo turns it on. Neither
tool is metered by the ledger, so no quota bucket gains a call. No score, action, guard verdict,
memory read or write, or turn depends on it: on tuning seeds 0-1, every memory mode (off, signals,
patterns and the poisoning arms D and D-naive), with rules agents, decides every event byte for
byte the same with and without it, with the same number of searches, writes, turns and
observations, and the traces differ only by the two new fields (`tests/test_meko_trace.py`).

No arm result informed this change. The only counts looked at were the ones the tests compare
between the two runs of each pair, never against labels.
