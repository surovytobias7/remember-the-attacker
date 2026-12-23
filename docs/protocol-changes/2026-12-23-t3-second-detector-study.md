# 2026-12-23: exploratory, a second detector that shares only Meko with the first one

After the tuning freeze and the reported results. The protocol does not ask for it. No arm, prompt, rule, cutoff,
search limit, test or published number changes, and no reported world is read or run. Nothing has run on live Meko.

- **Why.** One detector keeps in its process what it learned, so it could do without a shared memory. A second or
  restarted detector cannot. The opt-in of
  [`2026-12-22-t3-shared-pattern-memory.md`](2026-12-22-t3-shared-pattern-memory.md) lets it use the signed patterns
  that it recalls, and nothing had counted what that gives.
- **What.** `rta second` replays the development worlds 100-119, normal and without reused identifiers, with rules
  agents, FakeMeko and the cutoff 72, up to the first day of wave 3. The rule is in
  [`docs/second-detector.md`](../second-detector.md), "The rule", committed and pushed before the code of the count
  was written.
- **What informed it.** The no-reuse study ran on the same worlds and published its counts, and the tests of the
  opt-in ran a second detector on world 100. The rule names both.
- **After the count.** The example on the page was added.
- **The opt-in itself.** It now refuses the pattern cards, as it already refused the retrieval gaps: a card exists
  only for a pattern of the own process. No run or demo turned both on.
