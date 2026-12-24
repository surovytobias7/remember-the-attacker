# 2026-12-24: opt-in, a second detector reads the first one's exact identifiers from PostgreSQL

After the tuning freeze and the reported results. The protocol does not ask for it, and no arm uses it. No arm, prompt,
rule, cutoff, search limit, test or published number changes, and no reported world is read or run. Nothing has run on
live Meko or on Meko's Postgres.

- **Why.** The [second detector's study](../second-detector.md) handed the exact identifiers over inside the test
  program (row (d)). No detector could get them from another one.
- **What.** `rta.detect.shared_identifiers` ([`docs/shared-identifiers.md`](../shared-identifiers.md)) and the table
  `shared_identifiers` of the event store (migration 2). A detector writes a keyed hash of each identifier of a
  confirmed attack with a signature, and another detector accepts a row only with a valid signature, for its own world
  and after the time of the confirmation. The weights and rules of an exact match are the frozen ones.
- **Where it touches the detector.** Two short hooks in `SharedMemory` (`learn` and `indicator_matches`) and two in the
  pipeline (a key in the trace line and one in the statistics), behind a field that is `None` unless
  `attach_identifiers` is called. Only `rta identifiers` calls it. The retrieval gaps and the pattern cards refuse to go
  together with it.
- **The count.** `rta identifiers` replays the development worlds 100-119, normal and without reused identifiers, with
  rules agents, FakeMeko and the cutoff 72, up to the first day of wave 3. The rule is in the page, "The rule",
  committed before the code of the count was written.
- **What informed it.** The published counts of the second detector's study on the same worlds. The rule names them.
- **After the count.** The table by playbook and the example on the page were added.
