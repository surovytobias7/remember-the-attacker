# FakeMeko's agreement with live Meko: `rta agreement`

Step 6 of the [evaluation protocol](evaluation-protocol.md)'s "How many worlds run live" reports
arm C's live runs as a descriptive replication, "with FakeMeko's agreement with live Meko
(retrieval hit@3 and decision agreement on the same worlds) next to it". Step 6 defines both
numbers (gap G7 of [`docs/tuning-freeze.md`](tuning-freeze.md)); `rta agreement` computes them
(item R4). Code: [`rta/eval/agreement.py`](../rta/eval/agreement.py) and
[`rta/commands/agreement.py`](../rta/commands/agreement.py). Both numbers are descriptive: no test,
threshold or claim rests on them. **hit@3 cannot fail in these worlds**
([why](#what-hit3-cannot-say)), so the report adds measures of live Meko's search that can.

```
uv run rta agreement --fake <FakeMeko run dir> --live <live run dir> --seed <n> \
  --tau-fake <τ(C, FakeMeko)> --tau-live <τ(C, live)>        # before the freeze
uv run rta agreement --fake <dir> --live <dir> --seed <n> --frozen   # step 6: arm C, τ from the record
uv run rta agreement --fake <dir> --live <dir> --seed 100 --agents rules \
  --tau-fake 60 --tau-live 70 --stand-in                     # development: a FakeMeko stand-in
```

Each directory is one run's outputs: `summary.json`, `decisions.jsonl` and `trace.jsonl` (written
by `run_world`, `run_world_model` or the live path), and for a live run its `live.json`. `--arm`
defaults to C. Step 6's report is arm C's, read with `--frozen`, which refuses any other arm; a
comparison of another memory arm (B) without `--frozen` is a development aid, never that report.
The report is printed and written to
`data/generated/agreement/agreement-seed-<n>-<arm>-<agents>.json` (`--out` to change the folder).
The command reads files only: it makes no Meko or model call and replays nothing.

## What it computes

**Retrieval hit@3.** A case update's memory read is its pattern search, with a limit of three. The
query and the limit come from the case window, which the world's events alone determine, and
pattern ids are given in the order the analyst feed confirms campaigns, in process. So a case
update on the same event (`event_id` of a trace line) makes the same read in both runs, and a
pattern id names the same confirmed pattern in both. An update whose window has no signal name
(an exact indicator match alone) searches nothing, so it has no accepted pattern in either run.

- The **relevant** patterns of a live update are the entries of its `memories_used` from the
  patterns datapack with `verified` true: the patterns code verification accepted on live Meko.
- FakeMeko's **top 3** for the same event are the pattern ids of its first three patterns-datapack
  entries, in Meko's order (a candidate that names no pattern counts as a slot and matches nothing).
- The update is a **hit** when every relevant pattern is in FakeMeko's top 3.
- **hit@3** = hits / live updates with at least one accepted pattern; undefined when there are none.
- A live update with no FakeMeko update on its event is a miss (FakeMeko made no read there).
- Updates only FakeMeko has have no relevant item: they are counted (`fake_only_updates`), not
  scored. Patterns FakeMeko accepted that live did not are never relevant: an update with such a
  pattern is counted (`fake_updates_accepting_a_pattern_live_did_not`), and it is scored only by
  live's own accepted patterns, if it has any (live `{A}` and FakeMeko `{A, B}` is a hit, and is
  counted).

Why this choice, and not the overlap of accepted ids or agreement on whether any pattern was
accepted: it is the most conservative (one missing pattern or update is a miss; rank 4 and below
does not count), and relevance is the protocol's own: a recalled pattern counts only when code
verifies it, on the backend FakeMeko stands in for. Verification depends only on in-process steps,
so a pattern accepted on live and present in FakeMeko's top 3 for the same event passes the same
verification there, and a hit means FakeMeko's run accepted every pattern live Meko's did on that
update. Other candidates in FakeMeko's top 3 may still be rejected there; they do not count. See
the protocol change of 14 Dec 2026
([`docs/protocol-changes/2026-12-14-build-fake-live-agreement.md`](protocol-changes/2026-12-14-build-fake-live-agreement.md)).

**Decision agreement.** The share of world events with the same action (`allow`, `step_up`,
`hold`, `block`) in both runs, each run's action at its own backend's τ (the `cutoff` its summary
records), with the count of every pair of actions (`pairs`, FakeMeko's first). Both runs decide
every world event exactly once, so no event is unmatched.

The report also lists the live run's number of degradations (`live.json`), since a degraded live
run is kept as it ran (step 7).

## What hit@3 cannot say

The analyst feed confirms three patterns per world, and every pattern search asks for three. FakeMeko's
context search has no score floor, so it returns every stored pattern on every search: its top 3 is the
whole library (`tests/test_live_retrieval.py` checks this on a whole world). Every pattern that live
Meko's run accepted is therefore in it. **So a hit@3 of 1 holds by construction. It says nothing about how
well live Meko searches, not even that live Meko stored or returned every pattern**: a live search that
returns nothing is left out of it, not counted against it. The protocol's measure stays as it is and is
reported. The following stand next to it.

### Measures that can fail

Fixed on 22 Dec 2026, before any live run of the replication
([protocol change](protocol-changes/2026-12-22-t3-live-retrieval-measures.md)); code:
[`rta/eval/live_retrieval.py`](../rta/eval/live_retrieval.py). They turn the question round. What
FakeMeko returned for a case update is what was stored by then, and the stored patterns that code accepted
are the ones that a search should bring back. For the same updates, the report counts on live Meko:

| Measure | Counted over | Fails when |
|---|---|---|
| **Every stored pattern returned** (`returned`) | the searches with at least one stored pattern, and the stored patterns summed over them | live Meko returns fewer patterns than are stored, although the search has a slot for each: a score floor, a write not searchable yet, a gateway that stopped |
| **The patterns that code accepts, returned** (`accepted`) | the searches for which code accepts a stored pattern: all of those patterns, and at least one of them (one is enough for the score) | the search leaves out a pattern that would have counted |
| **An accepted pattern first** (`rank`) | those of them with more than one stored pattern; on live Meko and on FakeMeko, next to what a random order would give | the ranking puts a pattern first that code rejects |
| **An accepted pattern at FakeMeko's rank** (`rank`) | the accepted patterns of the same searches, with the count of every pair of ranks | live Meko ranks unlike FakeMeko. FakeMeko's order is a plain word overlap, so a difference is no error of Meko's |
| **Searches until a pattern came back** (`first_found`) | per pattern: how many searches after the first that could return it. 0 is that search itself | a pattern becomes searchable late, or never |

A search that live Meko's run did not make counts as one that returned nothing. The last measure counts
searches, not seconds: the traces hold no clock, and the seconds until a write is searchable were measured
in the tuning runs ([`docs/tuning-results.md`](tuning-results.md#time-to-searchable)). When FakeMeko's
searches return more than three different patterns, its answer is no longer the whole library, and the
report says that these measures are not defined. No world of the study gets there: each confirms three.

Three patterns are also too few to show how a search does in a library of a realistic size. No run of the
study can show that.

## Refusals

It refuses, naming the problems it found, when any of these holds. A missing or unreadable output,
an arm it does not compare, the same directory twice and a seed no run may use refuse at once.
Otherwise it names every identity problem of each run (run id, seed, agents, memory, poisoning,
generator version, cutoff, decisions digest), but only the first problem of each further check, and
a check that needs valid input (the trace against the decisions, say) runs only once its input
passed; fixing one problem can reveal the next.

- an output is missing or unreadable, a directory is missing, or both are the same directory;
- a run's `run_id`, `seed`, `agents`, `memory` or `poisoning` is not the arm's (the FakeMeko run's
  id exactly `run_id_for(...)`, or, for a reported run of `rta reported`
  ([`docs/reported-runs.md`](reported-runs.md)), that id plus its UTC stamp and random suffix,
  which the run's own `run.json` must name; the
  live run's that id plus the live path's UTC stamp and random
  suffix, for example `-20261214T010424Z-550652`; a stand-in without `live.json` has the exact
  id, and one with a `live.json` the stamped id);
- the FakeMeko run is a reported run that failed (a `failure.json`, or writes in doubt in its
  summary's `in_doubt`): its repeat, under `<runs>/repeat/<arm id>`, is the one to compare;
- a `generator_version` is not the code's, or a `cutoff` is not its backend's τ;
- a `decisions.jsonl` is not the one its summary's `decisions_sha256` names, or its decisions are
  not one per world event, each with its event's time and account and the policy's action at τ
  (the same check as `rta eval --frozen`), or a decision's fields do not have their types (a
  string event id and action, an integer score, a string or null case id, a boolean
  `agent_called`);
- the trace is not the decisions' own: a line of another run, two lines of one event, a line
  without its `memories_used` list or guard, a memory used that names no datapack (`signals` or
  `patterns`), a pattern candidate without a `verified` verdict, an accepted pattern without its
  `pattern_id` (`pattern-<n>`), or not exactly one line per decision that called the agents
  (`agent_called`), in the same order, with that decision's case, score and action, or a decision
  that called the agents has no case;
- an action at or above τ is not `block` exactly when its case's guard allows a block (the guard
  of the case's latest update, as the policy applies it; a decision that did not call the agents
  must also have that update's standing score);
- a model run did not run under the code's pin (`rta/detect/model_pin.json`: model, CLI version,
  effort, configuration, system prompt and schema hashes), strict, with no rules-only fallback, a
  per-run answer cache or none (`cache` `run` or `off`) and no cached answer, or its record lacks what `rta eval --frozen` reads (the
  same checks); a rules run has a model record;
- the live run has no `live.json`, or its backend is not `live` or `record`, its status is not
  `completed`, it has no list of `degradations`, or its run id, seed, agents or memory differ from
  its summary's. `--stand-in` replaces the first two: the stand-in is a plain FakeMeko run (no
  `live.json`) or a live-path dry run (`live.json` with backend `fake-dry-run`), for development
  and tests, and the report then says `STAND-IN`; a live Meko run (backend `live` or `record`) or
  any other backend is refused with `--stand-in`;
- the FakeMeko run has a `live.json`, whatever it holds (a live-path or dry run, not a FakeMeko
  run);
- the arm makes no Meko call (B0, A: one run serves both backends), or is a poisoning arm (D,
  D-naive: they run on FakeMeko only, and the live path refuses them);
- the seed may not be run (a reported seed before the freeze); with `--frozen`, there is no valid
  record, the world is not in its live replication, or it has no τ for the arm on both backends.

## The tuning runs

`rta agreement` refuses the two pairs of tuning runs: they recorded the default cutoff, because τ was fitted
from them afterwards, and their FakeMeko runs are replays from stored model answers. `rta liveruns`
counts those two pairs, with the same checks but for these two points
([the live runs, next to FakeMeko](live-evidence.md)).

## Live-path runs

The live path's `summary.json` records `memory`, `poisoning`, `cutoff`, `generator_version`,
`seconds` and `decisions_sha256` (`rta.detect.run_meta.run_fields`), as `run_world` does, so
`rta agreement` accepts a completed live run, and a live-path dry run with `--stand-in`.
`tests/test_agreement.py` uses two FakeMeko runs of development world 100 as stand-ins;
`tests/test_live_agreement.py` compares a FakeMeko run with a live-path dry run of the same world.
