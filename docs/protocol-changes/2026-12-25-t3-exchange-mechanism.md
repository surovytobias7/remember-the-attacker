# 2026-12-25: opt-in, detectors that teach each other, with lineage and withdrawals

After the tuning freeze and the reported results. The protocol does not ask for it, and no arm uses it. No arm, prompt,
rule, cutoff, freeze record or published number changes, and no reported world is read or run. Nothing has run on live
Meko.

- **What.** `rta.detect.exchange` and `rta.detect.exchange_detector` ([`docs/exchange.md`](../exchange.md)). Every
  detector signs its patterns with a key of its own (Ed25519), a pattern names the patterns that it was derived from,
  and its signer can withdraw it. The match against a case, the weights and the cutoffs are the frozen ones.
- **Why.** With the [shared patterns](2026-12-22-t3-shared-pattern-memory.md) all detectors hold one key, learning goes
  one way, and a wrong confirmation cannot be taken back.
- **Where it touches the detector.** Nowhere: a subclass of the memory and one of the pipeline, which only the new code
  makes. A detector alone decides the same with the mode on and off (a test replays two development worlds).
- **A new direct dependency,** `cryptography`. It was in `uv.lock` already, through `mcp`.
- **What informed it.** No arm result. The tests replay the development worlds 100 and 105.
