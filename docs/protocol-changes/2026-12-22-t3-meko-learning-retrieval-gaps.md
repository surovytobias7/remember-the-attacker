# 2026-12-22: retrieval gaps, opt-in

([`docs/retrieval-gaps.md`](../retrieval-gaps.md).) With the opt-in `retrieval_gaps=True`, each case update
that was stepped up, held or blocked while its case counted no confirmed pattern records in its trace
line what was searched, which patterns came back, why code rejected them and what would close the gap.
Each later confirmation is checked against the open gaps with the recall's own matching rule. Meko's
search log and `selflearning_verify` are read beside that check and decide nothing.

It is off in every arm, the harness, the pilot, the stress, poisoning and model runs, and is refused
without confirmed-pattern memory and on the live path. Only the demo turns it on, on FakeMeko. It adds
one `selflearning_query_log` per update that searched and becomes its case's gap, one `context_search`
and one `selflearning_verify` per gap a confirmation changed, one conversation (shared with the pattern cards)
and one trace field. That would change the frozen arms' Meko calls and outputs, so the arms run without
it. No score, action, guard verdict, memory write or turn depends on it: on tuning seeds 0-1 the
patterns arm and the poisoning arms D and D-naive, with rules agents, decide every event byte for byte
the same with and without it (`tests/test_retrieval_gaps.py`).

The gateway now accepts `selflearning_query_log`, metered as a context search, and sends neither
self-learning tool an `agent_id`, which their input schemas refuse. No arm calls either tool. FakeMeko
logs its context searches for them, which changes no answer and no id.

No arm result informed this change, and no cutoff, prompt, rule or freeze record changed.
