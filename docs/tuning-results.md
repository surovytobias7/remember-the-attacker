# Results of the tuning runs (15-16 Dec 2026)

What the tuning runs of the [freeze plan](tuning-freeze.md) measured, steps 3 to 6. All of it is on
the tuning worlds (seeds 0 and 1) and the development worlds, so it fits the cutoffs and is **not a
result of the study**. The [freeze record](freeze-record.md) (PR #81, 17 Dec 2026) holds the frozen values;
this page only says where they come from. The study's results are in [results](results.md). The run records are not in Git.

## Cutoffs

Every arm's τ is fitted on the pooled tuning worlds at the 5% budget: 10 first-wave and 12
second-wave campaigns, 268 benign customers. "Caught" means caught before completion. Wave 3 is not
shown before the freeze.

| Arm | Backend | τ | Wave 1 caught | Wave 2 caught | Benign customers flagged |
|---|---|---|---|---|---|
| B0, rules only | none | 72 | 5 of 10 | 7 of 12 | 10 |
| A, model without memory | none | 88 | 5 of 10 | 8 of 12 | 12 |
| B, shared signals | FakeMeko | 88 | 5 of 10 | 8 of 12 | 11 |
| C, signals and patterns | FakeMeko | 89 | 6 of 10 | 12 of 12 | 12 |
| **C, signals and patterns** | **live Meko** | **89** | **6 of 10** | **12 of 12** | **12** |
| D, poisoned, governed | FakeMeko | 89 | 5 of 10 | 12 of 12 | 13 |
| D-naive, poisoned, no governance | FakeMeko | 89 | 6 of 10 | 12 of 12 | 12 |

The FakeMeko fits were made on 15 Dec, before the gateway change of 16 Dec. On 17 Dec every one was
repeated on the changed code from the runs' own stored answers, with no new model call, and gave the
same cutoffs and counts.

## The live runs of arm C

| Run | World | Outcome |
|---|---|---|
| `…20261215T213844Z-efd1bb` | 0 | completed; replaced by the rerun |
| `…20261215T233359Z-fd3e21` | 1 | failed on the decider's 254th turn: Meko no longer found the conversation |
| `…20261216T013856Z-ee4233` | 1 | its one repeat: completed; replaced by the rerun |
| `…20261216T040459Z-924c45` | 0 | rerun: **completed, counts** |
| `…20261216T055821Z-5d1572` | 1 | rerun: failed after its first turn; its process was killed when the session that had started it was restarted |
| `…20261216T082353Z-223249` | 1 | the rerun's one repeat: **completed, counts** |

The rerun followed a change to the gateway's code
([16 Dec 2026](protocol-changes/2026-12-16-t3-conversation-not-found.md)), as step 1 requires. The
replaced pair gave the same τ, 89, with 5 of 10 first-wave and 12 of 12 second-wave campaigns caught
and 13 benign customers flagged. In world 1's counting run Meko lost the decider's conversation once
more (`agent_id_mismatch`); the gateway opened a new one and the run went on.

Ledger counts of the two runs that count, probes included and time-to-searchable polls left out (the
ledger counts one `memory_search` and one `context_search` poll per run apart from them). World 1's
273 turns are 272 and the one Meko refused:

| World | Case updates | `turns` | `memory_search` | `context_search` | `memory_add` | Wall-clock |
|---|---|---|---|---|---|---|
| 0 | 226 | 226 | 227 | 227 | 229 | 1 h 53 min |
| 1 | 272 | 273 | 273 | 273 | 275 | 2 h 10 min |

The portal was read before every run and after every completed one. Its counters of turns, searches and memory adds
showed 0 every time, also after some 1,900 calls of each kind, so they check nothing; the ledger's
counts are the only ones. The fault is reported to Meko
([yugabyte/meko#587](https://github.com/yugabyte/meko/issues/587)).

## What the live runs showed

Counted on 22 December from the two live runs that count and from FakeMeko runs of the same worlds. The
FakeMeko runs are replays from their own stored model answers. These are the worlds that the cutoffs were
fitted on, so this is not a result of the study either.

- **On live Meko, 99.5% of events got the same action as on FakeMeko** (4,266 of 4,287; 483 of 498 case
  updates). None of the 21 differences comes from Meko: with the model's answers held, live Meko's evidence
  gives the same action on every event.
- **We saw no old answers to repeated questions.** On all 47 repeated questions with a newly stored pattern,
  the answer held it. In all 53 cases in which a new signal belonged in the answer by Meko's own score, it
  was there. But few were repeated within minutes.
- **Live Meko almost always left out the signals that hold every word of the question.** It returned one for
  1 of 89 such questions, FakeMeko for 98 of 98.
  [yugabyte/meko#588](https://github.com/yugabyte/meko/issues/588) says that a new memory with the exact
  question in it did not come back either. We saw it on first askings too, so here an old answer does not
  explain it.

[The live runs, next to FakeMeko](live-evidence.md) has the tables, what these counts do not show, and one
live decision step by step.

## Time-to-searchable

| Value | Measured |
|---|---|
| M, memories one turn produces at most | 10, the floor: the logged turn measured in development world 100 produced none |
| S, writes and turns measured per datapack and run | 1 |
| Longest time-to-searchable, all live tuning runs | 6.53 s |
| Last tuning wait | 13.05 s |
| Settle time | **14 s** |
| Late memories | 0 |
| Settle-time assumption | held, in every live tuning run |

With S = 1, five runs measured one write per datapack and one turn each, also the failed
`…fd3e21`. The killed `…5d1572` measured only its first signals write. That makes 11 writes, 6 in
the signals and 5 in the patterns datapack, each searchable after 5.6 to 6.5 s, and 5 turns. No
measured turn produced a memory, so the settle time rests on the explicit writes alone, and on few of
them.

## Model usage

Opus 5.5 under the [pin](model-mode.md), with no retry, no fallback and no usage-limit pause in any
run. The smoke run of 15 Dec answered 20 of 20 calls at 4.1 s per call (8,007 output tokens). Output
tokens and call time are per tuning world, world 0 / world 1.

| Arm | Calls | Output tokens | Call time (s) |
|---|---|---|---|
| A | 280 / 328 | 120,210 / 152,091 | 1,192 / 1,499 |
| B | 280 / 328 | 120,043 / 147,080 | 1,181 / 1,436 |
| C, FakeMeko | 297 / 343 | 133,644 / 159,872 | 1,298 / 1,554 |
| C, live | 297 / 343 | 136,463 / 160,723 | 1,348 / 1,597 |
| D | 297 / 343 | 138,709 / 161,201 | 1,348 / 1,567 |
| D-naive | 297 / 343 | 138,107 / 163,262 | 1,336 / 1,582 |
