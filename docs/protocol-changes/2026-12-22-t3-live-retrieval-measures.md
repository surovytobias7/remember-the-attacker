# 2026-12-22: descriptive measures of live Meko's search that can fail

After the tuning freeze and the reported results, before any live run of the replication (planned for
January 2027). Step 6 of "How many worlds run live" reports retrieval hit@3 and decision agreement. Both
stay as they are, and so does the replication: its arm, worlds, waits, limits and dates.

- **Why.** hit@3 cannot fail in these worlds. The feed confirms three patterns per world, every pattern
  search asks for three, and FakeMeko returns every stored pattern on every search. Its top 3 therefore
  holds whatever live Meko's run accepted, and an update for which live Meko returned nothing is left
  out. How well live Meko's search does is a fair question, and this number cannot answer it.
- **What is added.** `rta agreement` also reports, per world and over the same case updates
  (`rta/eval/live_retrieval.py`, [`docs/agreement.md`](../agreement.md), "Measures that can fail"):
  1. how many searches returned every pattern stored by then, and how many of the stored patterns came
     back over all searches;
  2. of the searches for which code accepts a stored pattern, how many returned all of those patterns, and
     how many at least one;
  3. with more than one pattern stored: how often the first one returned was one that code accepts, on live
     Meko and on FakeMeko, next to what a random order would give; and how often an accepted pattern had
     the same rank on both, with the count of every pair of ranks;
  4. per pattern, how many searches after it could first be returned live Meko returned it.
- **What stands for "stored" and "should come back".** FakeMeko's answer on the same case update: all the
  patterns confirmed by then, each with code's own verdict. A search that the live run did not make, or
  made after its gateway stopped, counts as one that returned nothing.
- **They are descriptions.** No test, threshold or claim rests on them, none decides whether a run is
  complete or repeated, and all of them are reported whatever they show.

**What informed it.** The number of confirmed patterns and the search limit, both in the frozen code. No
live run was read for it: the live tuning runs' records are not in the repository, and these measures had
not been computed on them, or on any run of a reported world, when this was written.
