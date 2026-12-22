# 2026-12-22: exploratory, a stress variant without reused identifiers prepared for live Meko

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule,
cutoff, search limit, test or published number changes, and no reported world is read or run. Nothing has run
on live Meko.

- **Why.** The stress study's variant `reuse-0-shown-ring-0` is the only one that leaves memory no exact
  identifier, and it has run on FakeMeko only.
- **What.** `rta noreuse` replays worlds of that variant with rules agents, arm C's memory and the stress
  study's cutoff (72), up to the first day of wave 3, and compares them campaign by campaign without memory, on
  FakeMeko and, once per world, on live Meko. The worlds run in the order of the development seeds. The rule is in
  [`docs/no-reuse.md`](../no-reuse.md), "The rule", committed before anything was counted.
- **What informed it.** The stress study ran on the same worlds and published how many more campaigns arm C
  caught in each, so the order of the seeds was not chosen blind. The first five have 3 more each, the mean is
  2.8.
- **How many worlds.** Five, by the calls counted offline and the budget: one in December, four in January after
  the replication or its end date. No cap and no reservation changes, and the live replication keeps its priority.
- **After the count.** The split of the catches by playbook was added. It shows that 54 of memory's 56 extra
  catches are one playbook. The rule's check of the claim shows that code which goes through the detector's own
  records without any search catches 61 of 120, against 58 with FakeMeko's search.
