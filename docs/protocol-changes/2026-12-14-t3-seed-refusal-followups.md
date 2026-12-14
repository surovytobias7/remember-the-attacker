# 2026-12-14: the burned and reported seeds refused in three more places

(Follow-ups of [`2026-12-14-t3-replace-reported-world-seed-22.md`](2026-12-14-t3-replace-reported-world-seed-22.md).)
Code only; the protocol's rules are unchanged.

- `rta walkthrough` (`load_run` in `rta/detect/walkthrough.py`) refuses a run directory of the
  burned seed 2, and of a reported seed (3-22) until the valid tuning freeze record unlocks it,
  before it reads the run's world or decisions.
- `rta store load` and `rta store bench --load` (`read_world` in `rta/store/loader.py`) refuse a
  world directory of those seeds the same way, after reading its manifest and before any other file.
- `rta budget reconcile` refuses a plan whose live replication names a seed that is not a reported
  world (3-22), such as a plan made before seed 22 replaced world 2.
- The refusal of seed 2 by every run entry point (`check_runnable`) no longer adds "Until then",
  since seed 2 is never unlocked, and its first sentence ends with a period.

The walkthrough and store refusals go through `rta.world.check_seed`, as the other entry points do;
`rta budget reconcile` checks the plan's seeds against `rta.seeds.REPORTED_SEEDS`, before and after
the freeze alike. Three event-store
tests wrote small synthetic worlds whose manifests named seeds 5, 7 and 9 (never the generator's
worlds); they now name 105, 107 and 109, which the store accepts. No arm result informed this
change; its tests check the refusals only and build no world.
