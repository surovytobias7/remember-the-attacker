# 2026-12-25: exploratory, what two detectors get from each other

After the tuning freeze and the reported results. The protocol does not ask for it, and no arm uses it. No arm, prompt,
rule, cutoff, freeze record or published number changes, and no reported world is read or run. Nothing has run on live
Meko.

- **What.** `rta exchange` tells one development world as a story, with each bank's detector in a process of its own.
  `rta exchange --count` counts eight rows on the development worlds 100 to 119 of two kinds, up to wave 3, with rules
  agents, cutoff 72 and FakeMeko ([`docs/exchange.md`](../exchange.md#does-it-help)).
- **The rule came first.** It was committed (e2761f5) before the code of the count and before the first count.
- **One change after the first count,** on the page with every number that it changed. A search now looks past patterns
  that cannot count: withdrawn ones, their copies, and those of a signer that is not trusted. Then everything was
  counted again. The rule did not change; its example moved from world 100 to world 101.
- **Two small changes to the mechanism.** A withdrawal of an earlier run's pattern waits until a search has returned that
  pattern, in place of ending the run. Token counts are read after the agents are asked again.
- **What informed it.** The second detector's count on the same development worlds. No arm result.
