# 2026-12-22: the opt-in extras on live Meko, for one showcase

([`docs/live-showcase.md`](../live-showcase.md).) `rta showcase --live-confirm` runs one development world
(100-119) with rules agents, in arm C's shape, on live Meko, with the playbooks, the pattern cards, the
case files, the token records and the retrieval gaps on. It has not run yet. It is a demonstration, not a
run of the study.

This corrects two entries. [The pattern cards'](2026-12-21-t3-meko-learning-pattern-cards.md) and
[the retrieval gaps'](2026-12-22-t3-meko-learning-retrieval-gaps.md) say that the extra is refused on the
live path and that only the demo turns it on, on FakeMeko. Both are still refused there unless the caller
passes `replay_world(..., extras_on_own_gateways=True)` and brings a gateway for the curator. Only the
showcase passes it. No arm does, nor `rta run`, the harness or a reported run.

**What an extra loses no longer fails a run.** A case file that Meko does not take
(`rta/detect/meko_trace.py`) and a playbook that Meko does not take or whose state it does not say
(`attach_playbooks`) are recorded as failed, as the pattern cards already were. Before, one such call
ended the run. Both extras are off in every arm, so no arm's calls, traces, decisions or failures change.

**What the live replication keeps.** The showcase meters into its own ledger pool, takes the live runs'
lock and a world key of its own, leaves the study's reservation and the replication's datapack slots free,
and is refused from 31 December 2026 18:00 UTC until the replication's worlds are complete or its end date
has passed.

No arm result informed this change, and no cutoff, prompt, rule or freeze record changed.
