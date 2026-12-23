# 23 Dec 2026: the operator can check that Meko makes new datapacks before a world starts

On 22 December 2026 Meko refused new datapacks for hours
([yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589)). A live run makes its two after it is logged,
and a run whose datapacks cannot be made is not repeated ("Runs and reruns"). The checks right before a run
do not try that call, so such a fault would cost a world of the live replication its only run.

`rta live check --connect --try-datapacks` now has Meko make two datapacks that nothing uses, outside every
run, and says whether it did ([`docs/live-runs.md`](../live-runs.md), "Ready to start"). The runbook
([`docs/live-january.md`](../live-january.md)) asks for it right before each world and lets no world start while
it fails. It also has the commands of a world in one list now, "On the day", and says what to do when the disk
is full, when the server's ledger could not be written and when a usage-limit pause reaches the end date.

**Nothing in a run changed.** `rta run` does not make the new check, and the live path, the arm, the freeze
record and the protocol's rules are as they were: one run and at most one repeat per world, two repeats in all,
and the end date. A world that is not started because Meko makes no datapacks is reported as incomplete, as a
world without a complete run by the end date already was.

No arm result informed this change. No Meko or model call was made for it, and no seed 2-22 was generated,
replayed or scored.
