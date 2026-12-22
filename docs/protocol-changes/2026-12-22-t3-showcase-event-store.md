# 2026-12-22: the live showcase may keep its joins and results in PostgreSQL

([`docs/live-showcase.md`](../live-showcase.md).) `rta showcase --store postgres` sends the exact joins, the
confirmed patterns' registry, the cases and the decisions of its one development world through the
[event store](../event-store.md), locally or on Meko's AMP, in the same run in which memory, knowledge,
artifacts and self-learning go through the Meko gateways. It is off by default. Without it the showcase does
what it did. It has not run on live Meko or on AMP yet, and it is a demonstration, not a run of the study.

Decisions and traces are byte for byte those of the run in process: a test compares the files of world 105 on
PostgreSQL 16 in CI. If the database fails in the middle of a live run, the in-process joins answer the rest,
and the run says that its event store is incomplete.

Two rules of the event store are now in code. A detection run on it takes the tuning worlds 0 and 1 and the
development worlds 100-119 only. A reported world was refused there by `rta run` before; now the store itself
refuses it, also after the tuning freeze unlocked it. And every connection to the store sends TCP keepalives.

No arm uses the event store. No arm result informed this change, and no arm, prompt, rule, cutoff, freeze
record or published number changed.
