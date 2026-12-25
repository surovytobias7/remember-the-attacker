# 2026-12-25: exploratory, what two detectors get from each other

After the tuning freeze and the reported results. The protocol does not ask for it, and no arm uses it. No arm, prompt,
rule, cutoff, freeze record or published number changes, and no reported world is read or run. Nothing has run on live
Meko.

- **What.** `rta exchange` tells one development world as a story, with each bank's detector in a process of its own.
  `rta exchange --count` counts eight rows on the development worlds 100 to 119 of two kinds, up to wave 3, with rules
  agents, cutoff 72 and FakeMeko ([`docs/exchange.md`](../exchange.md#does-it-help)).
- **The rule came first.** It was committed (e2761f5) before the code of the count and before the first count.
- **Two changes after the first count,** both on the page. A search now looks past withdrawn patterns, their copies and
  the withdrawals; that changed one row, "withdrawn", from 97 and 46 caught to 99 and 58. And the demo's example must
  also be an attack that the detector does not catch alone, which moved it from world 100 to world 101.
- **What informed it.** The second detector's count on the same development worlds. No arm result.
