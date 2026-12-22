# 22 Dec 2026: a live run checks what it needs before it starts

A rehearsal of the January path on development worlds, offline on FakeMeko, showed four ways in which
the live replication could lose a world although nothing is wrong with the world or the arm. The code
that starts a live run now refuses the start in those cases, before anything is logged or spent
([`docs/live-runs.md`](../live-runs.md), "Ready to start" and "The live replication on the reported
worlds"):

- **A fault that was there before the run**: the model's login, CLI version or usage limit, a Meko that
  does not answer, a retired development datapack, an unreadable write index or an output folder that
  cannot be written. It is checked before a run and before its repeat. Before, such a fault cost the
  run, and its repeat at once after it met the same fault.
- **Another live run before a waiting repeat.** A repeat runs "immediately after the failed run and
  before anything else of the study" ("Runs and reruns"). The command now refuses the other run
  instead of letting it take the repeat away.
- **The first ten minutes of the named month.** The quota ledger counts a call then in the month
  before as well, whose search cap may be used up. A replication run starts from 00:10 UTC on.
- `rta budget reconcile` takes the plan from the freeze record unless `--budget` names another file,
  and refuses the same ten minutes.

**The protocol's rules stay as they are.** One run and at most one repeat per world, two repeats in
all, the end date, the allocation and the settle time are unchanged. A repeat that a check holds back
is the next thing the study runs, as is the repeat of a run whose process died: it starts with the
next command for its world, and nothing live may run before it.

**The arm stays as it was frozen.** No prompt, rule, cutoff, pin or value of the freeze record changed,
and neither did any call that a run makes. A live dry run of development world 100 with rules agents
gives the same decisions, the same trace and the same 967 calls to Meko, in the same order, on this
branch and at the tag `tuning-freeze`, once run ids, datapack ids and conversation ids are set aside.
So the live tuning runs of December stand, and none is made again. What is new happens before a run
starts and belongs to no run: one `conversation_create` in the signals development datapack, which no
quota bucket counts, and, with model agents, one small model call that holds no case.

No arm result informed this change. No Meko or model call was made for it, and no seed 2-22 was
generated, replayed or scored.
