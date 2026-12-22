# 22 Dec 2026: a live run checks what it needs before it starts

A rehearsal of the January path on development worlds, offline on FakeMeko, showed three kinds of start
that could lose a world of the live replication although nothing is wrong with the world or the arm.
The code that starts a live run now refuses them, before the run is logged or anything is spent
([`docs/live-runs.md`](../live-runs.md), "Ready to start" and "The live replication on the reported
worlds"):

- **A fault that was there before the run**: a model login, CLI or model that does not work, a Meko that
  does not answer, a retired development datapack, an unreadable write index or an output folder that
  cannot be written. It is checked before a run and before its repeat. Until now such a fault cost
  the run, and then the run had no repeat or the repeat, at once, met the same fault.
- **Another live run before a waiting repeat.** A repeat runs "immediately after the failed run and
  before anything else of the study" ("Runs and reruns"). The command now refuses the other run
  instead of letting it take the repeat away.
- **The first ten minutes of the named month.** The quota ledger counts a call then in the month
  before as well, whose search cap may be used up. A replication run starts from 00:10 UTC on.

`rta live check` names such refusals ahead of time. `rta budget reconcile` takes the plan from the
freeze record unless `--budget` names another file, and refuses the same ten minutes.

**The protocol's rules stay as they are.** One run and at most one repeat per world, two repeats in
all, the end date, the allocation and the settle time are unchanged. A repeat that a check holds back
starts with the next command for its world, as the repeat of a run whose process died does. The code
lets no other live run start before it, and the study has no other run left: its runs on FakeMeko were
completed in December ([`docs/results.md`](../results.md)).

**The arm stays as it was frozen.** No prompt, rule, cutoff, pin or value of the freeze record changed,
and neither did any call that a run makes. A live dry run of development world 100 with rules agents
gives the same decisions, the same trace and the same 967 calls to Meko, in the same order, on this
branch and at the tag `tuning-freeze`, once run ids, datapack ids and conversation ids are set aside.
So the live tuning runs of December stand, and none is made again. What is new happens before a run
starts and belongs to no run: one `conversation_create` in the signals development datapack, which no
quota bucket counts, and, with model agents, one small model call on a made-up case of no world.

No arm result informed this change. No Meko or model call was made for it, and no seed 2-22 was
generated, replayed or scored.
