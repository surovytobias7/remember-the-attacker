# Retrieval gaps: what our agents could not find

A memory that only shows its hits hides what it does not know. A **retrieval gap** is a case that was
stepped up, held or blocked although no confirmed attack pattern explains it. The run writes down
what was searched, which patterns came back, why code accepted none of them and what would close the
gap. When the analyst later confirms an attack, code checks every open gap against the new pattern.

It is an opt-in explanation ([`rta/detect/retrieval_gaps.py`](../rta/detect/retrieval_gaps.py),
`replay_world(..., retrieval_gaps=True)`), off in every arm. The demo turns it on, in the
[Meko context tab](ui.md), and so did the [live showcase](live-showcase.md), which ran on live Meko on
24 December 2026. Meko logged all 88 searches behind its gaps, but the run looked before they showed up: it
found an earlier search with the same words for 33 and none for 55
([what that means](live-showcase.md#the-live-result)).

**A gap is not a missed attack.** Genuine customers get stepped up too. The arm cannot know which case
is an attack, so a gap is a question for the analyst.

## What a gap records

The trace line of each such case update gets a `retrieval_gap` field:

| Field | Meaning |
|---|---|
| `query` | The words of the update's own `context_search`: signal phrases, never customer text or an identifier. |
| `candidates` | Each pattern that came back, its search score, how many steps and channels of the case matched it, and why code rejected it: `first_step_missing` (the case never shows the pattern's first step), `too_few` (fewer than 4 steps over 3 channels matched in order and tempo) or `unknown_pattern`. |
| `degraded` | Whether Meko did not answer this search, so nothing could come back. The search is then not looked up in the log. |
| `patterns_known` | How many patterns the run had learned by then. With 0, nothing could come back. |
| `missed` | Patterns code would have accepted, had the search brought them back. |
| `steps`, `channels`, `recognisable` | What the case showed, and whether that is enough for code to recognise a later case like it. |
| `log` | The newest search with the same words in Meko's own search log: its id, band, best score and reason. It is meant to be this update's own search; [on live Meko it was not](#what-it-costs). |

**What would close it.** If the case shows at least 4 steps over 3 channels, a confirmation of this case
can: a pattern built from these steps is enough to recognise a later case by behaviour
([`docs/detection.md`](detection.md), "Behaviour-level recall"). If it shows less, no confirmation can:
code accepts no pattern for so few steps or channels, and a pattern built from these steps alone could
be matched by an exact identifier only. A new [playbook](playbooks.md) would tell a reviewer what to
check, but it closes no gap, because code recognises confirmed patterns only.

## What a confirmation does

One gap per case is followed: its highest-scoring unexplained update. When the analyst feed confirms an
attack, code builds the pattern and matches the steps each open gap had at the time against it, with
the rule every recall uses. The run statistics (`retrieval_gaps`) record each gap that changed:

| Status | The confirmation names events of this case | The case's steps match the new pattern |
|---|---|---|
| `closed` | yes | yes |
| `confirmed` | yes | no: code does not accept the pattern for the steps the gap had |
| `look_again` | no | yes: another case was confirmed, and this one went through the same steps |

For a `confirmed` gap, the record's `recognisable` says whether the pattern itself has enough steps and
channels to recognise a later case by behaviour. An open gap whose case counts a confirmed pattern at a
later update is no gap any more and is not checked. A `look_again` gap still is: it closes when a
confirmation of the case itself fits its steps. One that does not fit leaves the status, because code
already accepts the earlier pattern for the case.

`closed` rests on code's own match: the pattern was built from this very case, and its steps fit the
gap. Whether Meko's search also finds it is the repeated search's answer, shown beside it.
Whether it helps a later case is a separate question, which the pattern cards' later matches answer
([`docs/playbooks.md`](playbooks.md#pattern-cards-what-the-system-learned-written-down)). No past
decision, score or trace line changes.

## Meko's self-learning, beside our own check

Meko logs every `context_search` and has tools to find weak searches and replay them after a fix. The
[hands-on tests](../spikes/meko/README.md) showed how far they can be trusted, so they are used that far
and no further:

- **`selflearning_query_log`** finds the gap's search in Meko's log and gives its id, band and best
  score. The band did not separate hits from misses in the tests, and it also counts playbook
  passages, so code never reads it.
- **`selflearning_verify`** replays that search after a confirmation. In the one recorded run
  ([`test_09_promoted_and_verify.py`](../spikes/meko/test_09_promoted_and_verify.py)) it called a change
  from 0.3999 to 0.4 "improved". It compares scores and cannot tell whether the pattern found is right.
  The demo shows its verdict with that caveat, next to our own check.
- **Our own before and after:** the curator asks the gap's search once more (`context_search`), and
  code matches the case's steps against the pattern.

Development world 107 shows why both are needed. One blocked case is confirmed with 5 steps over 2
channels. The replay finds the new pattern and answers "improved", but code still cannot recognise the
behaviour, because it needs 3 channels.

**What FakeMeko models.** FakeMeko had no self-learning tools, so
[`rta/memory/fake_selflearning.py`](../rta/memory/fake_selflearning.py) models these two from the
recorded replies: the log's fields, the bands (high from 0.75, mid from 0.50), ten rows a page, and a
verdict of "improved" for any gain. The other verdicts, a second replay and a search that first found
nothing were never recorded and are guesses. The rows' timestamps, the owner role the tools need and
the limit of 10 replays a minute are left out. FakeMeko's scores are a word cosine, so the bands in the
demo say nothing about Meko's: no live search in the tests ever reached "high".

## What it costs

The calls go through `rta-curator`, the gateway that also uploads the pattern cards, so a refused call
never stops the decider's searches. A failed or refused call is recorded with its state.

| Call | When | Counted by the quota ledger as |
|---|---|---|
| `selflearning_query_log` | once per update that searched and becomes its case's gap | a context search, to be safe: whether Meko meters it is not known |
| `context_search` | once per gap a confirmation changed | a context search |
| `selflearning_verify` | the same, if the search was found in the log | a context search: Meko says that a replay counts as one |

On development world 100, waves 1 and 2, that is 72 looks into the log, 1 search and 1 replay, on top of
the decider's 190 pattern searches. On live Meko this would be a real cost, and the log lookup reads
only the newest ten rows, so other agents' searches could push the row away. It also comes too early: in the live
showcase, 2 to 4 seconds after the time that Meko gives a search, none of the 88 had shown up yet, and for 33 of them an
older search with the same words was taken for it. These are reasons why it is refused on the live path. The one exception is the [live showcase](live-showcase.md): one development
world, on its own allocation, outside the study.

## Tests

- [`tests/test_retrieval_gaps.py`](../tests/test_retrieval_gaps.py): with and without gaps, the patterns
  arm and the poisoning arms D and D-naive decide every event of both tuning worlds byte for byte the
  same, their traces differ only by `retrieval_gap`, and every other Meko call is the same in the same
  order; refused and failed calls; each reason, status and check.
- [`tests/test_selflearning.py`](../tests/test_selflearning.py): the gateway reads the recorded replies,
  FakeMeko answers with the recorded fields only, the ledger counts all three calls, and logging a
  search moves no memory id.
- [`tests/test_ui_gaps.py`](../tests/test_ui_gaps.py): the demo's section on worlds 100 and 107, in the
  arm's view, unchanged when held-out inputs are scrambled.
