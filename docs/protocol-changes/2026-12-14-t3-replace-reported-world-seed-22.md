# 2026-12-14: reported world 2 replaced by seed 22 (before the tuning freeze; no result informed it)

([Worlds](../evaluation-protocol.md#worlds), "How many worlds run live" steps 5 and 6,
[`docs/freeze-record.md`](../freeze-record.md), [`docs/tuning-freeze.md`](../tuning-freeze.md).)

**What changed.** The owner decided on 14 Dec 2026 to replace reported world 2 with seed 22:

- The reported worlds are seeds **3-22**, still twenty. Every confirmatory world list (the primary
  test and H2-H6) is FakeMeko over seeds 3-22.
- Arm C's descriptive live replication (step 6) starts at seed **3**, so the about three live
  worlds that the owner's decisions of 13 Dec 2026 name are seeds **3-5** instead of 2-4. Every
  place that started the live worlds at seed 2 (step 5's earlier rule "seeds 2 to N_live + 1",
  step 6's "starting at seed 2", the freeze record's replication check) now starts at seed 3.
- Seed 2 is **burned**. It is refused forever, before and after the freeze: it is never a tuning,
  development or reported world. The generator, every run and evaluation entry point and the
  scoring of waves refuse it whatever the freeze record says, and the freeze record validator
  rejects a record whose world lists name it.
- The seeds have one source of truth, `rta/seeds.py` (`TUNING_SEEDS`, `REPORTED_SEEDS`,
  `BURNED_SEEDS`, `LIVE_REPLICATION_START`), which the generator, `rta.freeze` and every refusal
  read.

**Why.** Between commits `182877b` and `6ee6e66` (PR #49), tests wrote a synthetic freeze record
and generated and scored world 2 in local runs, in CI and in reviewers' checkouts, before the
tuning freeze. Nobody looked at the results, and the entry "13 Dec 2026, the tuning freeze record
and the gated unlock" in the protocol's Changes discloses it and left the decision to the owner.
The protocol forbids generating, examining or using a reported world before the freeze, and
replacing the world costs nothing, so the owner replaced it rather than keep a world that existed
before the freeze. The owner chose seed 22, the next seed after the old range. It has never been
generated. Every test now runs under a guard on the generator's builder (`tests/reported_guard.py`,
installed by `tests/conftest.py`), so no test builds any of seeds 2-22.

**Headings.** Entries dated 13 and 14 Dec 2026 in the protocol's Changes said "before any reported
world existed" in their headings, which was not true for world 2 from commit `182877b` on. Those
headings now say "before any reported world (3-22) existed", which is true: none of seeds 3-22 has
been generated. The same heading in
[`2026-12-14-build-live-arm-path.md`](2026-12-14-build-live-arm-path.md), another branch's file,
is corrected by this entry in the same way and is not edited. Earlier entries that name seeds 2-21
or the live seeds 2-4 record what was decided then and are left as written; this entry supersedes
those seed numbers.

**Results.** This is a protocol change made before the tuning freeze. No arm result, on any world,
informed it, and no code that decides, scores or tunes changed: only which seeds are reported,
which are refused and where the live replication starts.
