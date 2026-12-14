# 2026-12-14: Guided live tuning runs

New code, `rta/detect/tuning.py` ([`docs/live-tuning.md`](../live-tuning.md)), wires the
time-to-searchable measurement of `rta/detect/searchable.py` into the replay of a live run. It
builds items L3, L5-L7 and L10-L12 of [`docs/tuning-freeze.md`](../tuning-freeze.md) (and uses L4
and L13). A live run of a tuning world is no longer refused. It is a guided run:

- the replay is held while the first S explicit writes to each datapack the arm reads and the
  first S logged turns are measured, in replay order, with the listing before each sampled turn,
  the late memories and the final listing 600 seconds after the last sampled turn;
- a tuning run waits before each model call or memory read, as "Measuring time-to-searchable"
  says, and logs each wait;
- a refused or degrading poll before the cutoff fails the run as an infrastructure failure;
- from 31 Dec 2026 23:50 UTC no poll is sent, and the run only waits.

`rta searchable` derives what the freeze reports: S and M, the measurements, the settle time
(twice the longest time-to-searchable and at least the last wait) with whether the settle-time
assumption held, the descriptive replication's settle time (20 minutes if it failed), and each
run's polls per bucket for `rta budget`.

Where the protocol leaves a detail open, the code chooses as follows:

- **M** comes from a development run that measures time-to-searchable the same way, without the
  waits (`--measure-searchable`). Its log is kept apart and decides nothing else.
- **The tuning worlds' shape** for the poll budget comes from the run's cost per bucket: at most
  `memory_add` writes to each datapack and `turns` turns. Their own cost is twice that cost.
- **The polls' top-k** is the arm's `RECALL_LIMIT` (3), the smaller of the arm's two signals
  top-ks.
- **The polls** go through a measurement gateway with a run id of their own. So they spend the
  month's unreserved balance, never the arm's allocation, and the ledger counts them apart from the
  run's cost.

It follows the protocol as written and changes none of its rules. At the plan's costs (about 300
per bucket) and with both poll tools metered, every listing page counts in the worst case, and S
is 0, so no write or turn would be measured. The owner's isolated test (L8) decides whether that
holds. No arm result informed this change: it was written from the protocol text, and its tests run on
FakeMeko with rules agents and a virtual clock. Rows L3, L5-L7 and L10-L12 of
`docs/tuning-freeze.md` should be updated by a later edit of that table.
