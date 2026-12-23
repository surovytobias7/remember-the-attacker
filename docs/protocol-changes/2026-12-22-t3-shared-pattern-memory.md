# 2026-12-22: opt-in, a detector may take a signed pattern from the memory it recalls

After the tuning freeze and the reported results. The protocol does not ask for it, and no arm uses it.

- **What.** `rta.detect.shared_patterns` ([`docs/shared-memory.md`](../shared-memory.md)). With it, the detector
  that turns a confirmation into a pattern signs it, and a detector rebuilds a recalled pattern from the memory's
  own metadata if the signature is valid, instead of looking it up among the patterns its process learned. The
  match against the case, the weights and the cutoffs are the frozen ones.
- **Why.** Without it a restarted detector or a second one rejects every pattern that Meko returns.
- **Where it touches the detector.** Two short hooks in `SharedMemory` (`learn` and `recall`), behind a field
  that is `None` unless `attach_shared` is called. No arm, harness, pilot, stress or poisoning run calls it, nor
  does the demo or the live showcase. Without it the written memories, the decisions and the traces are the same
  as before.
- **What informed it.** No arm result. The limits of what is read (64 steps, 90 days) were set after looking at
  the size of the confirmed patterns of the development worlds 100-119: at most six steps and six hours.

No arm, prompt, rule, cutoff, freeze record or published number changed.
