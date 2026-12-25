# The live showcase: one simulated month on live Meko

On 24 December 2026 development world 105 ran on live Meko, once, with everything on: shared signals and confirmed
patterns in the memory, a turn of the decider's conversation for every case update, a case file for each as an artifact,
playbooks and pattern cards in the knowledge base, and with Meko's self-learning tools the
[retrieval gaps](retrieval-gaps.md), a list of what the agents could not find. The detector had used the last three on
FakeMeko only before. The agents follow fixed rules, so no language model was called.

**What it shows**

- **A decision can be read on Meko itself.** Each of the 233 turns was written with the whole decision: the action, the
  score and where it comes from, and every recalled memory with the reason why code accepted or rejected it
  ([what a turn holds](#the-decision-turn), [a picture](#two-pictures)).
- **Live Meko brought back the pattern that a block rests on:** `case-0046`, blocked at a score of 76, as on FakeMeko.
- **It decided nearly as on FakeMeko:** otherwise for 6 of 2,087 events.

**What it does not show**

- How this goes in general. It is one run of one chosen world, a demonstration and not a result of the study.
- Whether Meko's search log helps with retrieval gaps. The run looked there too early
  ([why](#what-the-numbers-mean)).
- PostgreSQL beside Meko. The run used no database.

**It <!-- live-status -->ran on live Meko on 24 December 2026 ([the live result](#the-live-result)). Every other number<!-- /live-status --> on this page is counted on FakeMeko
or calculated, except what [Meko's portal](#what-to-look-at-in-the-portal) showed after the run and what was, as the
text says, read by hand from the run's own files.** How it was prepared, what it
costs, its commands and [what may be said of it](live-showcase-runbook.md#what-may-be-said-afterwards), written before the
run, are in [the runbook](live-showcase-runbook.md).

<!-- live-result: `rta publish` writes this section, never by hand -->

## The live result

> On 24 December 2026 one development world (105) ran on live Meko with rules agents: 233 decision turns, 236 memories, 233 case files stored as artifacts, six playbooks and 3 pattern cards indexed in the knowledge base. 6 of its 2,087 events were decided otherwise than in the same run on FakeMeko. It is a demonstration on one development world, not a result.

| World 105, the whole month | Live Meko | FakeMeko |
| --- | --- | --- |
| Decision turns stored | 233 | 233 |
| Memories stored | 236 | 236 |
| Case files stored as artifacts | 233 | 233 |
| Playbooks indexed in the knowledge base | 6 | 6 |
| Pattern cards indexed in the knowledge base | 3 | 3 |
| Token-usage records taken (0 tokens each: rules agents call no model) | 4 | 4 |
| Case updates explained by a playbook that Meko returned | 225 | 233 |
| Case updates whose own search returned the card that they name | 25 | 20 |
| Searches of cases with a retrieval gap, found in Meko's search log | 33 | 88 |
| Gaps that a later confirmation changed | 5 | 5 |

Cases of waves 1 and 2 that were held or blocked on a recalled pattern alone, without an exact identifier or another case:

| Case | Live Meko | FakeMeko |
| --- | --- | --- |
| `case-0039`, attack W2-04 | not one of them | block at 92 |
| `case-0045`, attack W2-06 | not one of them | block at 81 |
| `case-0046`, attack W2-05 | block at 76 | block at 76 |

`case-0039` and `case-0045` were stopped this way on FakeMeko and not on live Meko: the run's file does not say why.

World 105 was chosen because it shows a recalled pattern that counted. In the study most extra catches had an exact identifier instead ([counted here](results.md#what-memory-evidence-the-catches-had-description-no-test)).

**INCOMPLETE, in the run's own words.** This is missing from the run or went wrong in it, and nothing above claims it:

- gap searches not found in the search log: 55 (not found)
- gap searches not verified by Meko: 2 (no logged search)

It took 74 minutes. It was not the first start of this run. Every number of this section is from [`results/showcase-live.json`](results/showcase-live.json).
<!-- /live-result -->

## What the numbers mean

**Why two cases are missing from that table** (read by hand from the run's own trace, which is not in Git): both
attacks were blocked on live Meko too, `case-0039` at 93 and `case-0045` at 84. There live Meko also returned another
customer's case with the same steps, so the recalled pattern did not stand alone.

**What the 33 and the 55 mean** (read by hand on 24 December 2026 from the run's own files and Meko's search log, neither
in Git): the run asked the log too early. Meko's log holds all 239 pattern searches of the run, also all 88 behind the
gaps. But when the run looked, 2 to 4 seconds after the time that Meko gives a search, none of the 88 showed up yet. The 33 rows it
found belong to earlier searches with exactly the same words, at least 20 seconds old. Some took longer: one lookup did not
find a search with the same words that was 58 seconds old. So "found" and "not found" say
nothing about whether Meko logged a search. No decision used the log.

## What to look at in the portal

The run made two datapacks, `rta-showcase-105-<start>-signals` and `-patterns`. The same evening we opened
the pages that [the runbook](live-showcase-runbook.md#what-to-open-in-the-portal) lists:

| Page | What it showed | Not checked |
|---|---|---|
| Patterns datapack, knowledge base | Nine files, the first five of the list `INDEXED` ([picture](#two-pictures)) | No card was opened |
| Signals datapack, conversations | Six conversations, and the whole turn of `case-0046` ([picture](#two-pictures)) | Its Decision trace was not opened |
| Signals datapack, artifacts | 233 artifacts | The file of `case-0046` was not opened, so its hash was not compared with the turn's |
| Patterns datapack, self-learning | The summary, 239 searches, and the list, which holds every search of the run | No single search was opened |

### Two pictures

![Meko's portal shows the block of case-0046 with score 76: it follows the confirmed pattern-2, and the turn names a playbook, a pattern card and a case file with its sha256](images/meko-portal-showcase.png)

_Live Meko, 24 December 2026: the decision turn of `case-0046`, a chosen example. Development world, fixed rules, not a
study result. Cropped: a torn edge marks lines that are left out. Account details are hidden._

![Meko's portal lists files of the knowledge base, three pattern cards and two playbooks, each with the status INDEXED](images/meko-portal-knowledge.png)

_The same run's knowledge base: the first five of its nine files. Development world, fixed rules, not a study result.
Cropped, account details hidden._

### Numbers of the portal that need an explanation

Do not show these without it:

- **Memories: 469**, 466 in the signals datapack and 3 in the patterns datapack. The run wrote 236. The other 233 are as
  many as its decision turns, and the portal notes "1 memory extracted" at both turns that we looked at. So Meko
  probably made them itself, [from the turns' input](#the-decision-turn).
- **"80 llm calls"** at a conversation of 40 turns. The run's agents call no model. These are probably Meko's own
  calls, for the same extraction.
- **"Strong-match searches 29%"**, with the advice to add context for 169 searches. This is Meko's own band by search
  score. It is no hit rate of the detector, whose code never uses that score: `case-0046` was blocked on a pattern with the
  score 0.422.
- **"No retrieval data yet"** in the signals datapack, although the run searched there at its case updates. The portal
  probably counts `context_search` only, and those searches are `memory_search`.
- **"84% saved"** in tokens is Meko's own estimate against a baseline of its own. We measured no saving.

## The decision turn

In every arm of the study a decision turn holds ids, signal names, the score, what the guard allows and a
short reasoning. In this run it holds the whole decision
([`rta/detect/decision_record.py`](../rta/detect/decision_record.py)), so that nobody needs our files to read
it:

| Part of the turn | What it holds |
|---|---|
| `input` | As in every arm: the case, the event, the evidence ids, the signals, the patterns counted |
| `output` | For a person: the action and why, the score against the cutoff, what each channel, pattern and other case gave to the score with the formula, every recalled memory with *accepted* or the reason of its rejection, the playbook, the cards and the case file |
| `reasoning` | As in every arm |
| `plan` | What the analyst should look at, two to four points. For a match by an exact identifier it names the event store, which a run without `--store postgres` does not have |
| `metadata` | The same decision for a program: strings, numbers and lists of strings, the only types in our [recorded reply](../spikes/meko/out/07_conversations_traces.json) |

- **Not in it:** the event's time, the agents' rationale, the text of a memory, any account, device, payee,
  phone or network identifier, any label. Run, event, case, pattern, memory and artifact ids are.
- **Meko extracts memories from a turn's `input`**, which is unchanged. In our hands-on test nothing came
  from an `output`. If Meko does that here, such a memory names no event of ours and code rejects it, but it
  can take a place in a search.
- **Length:** our own limit is 12,000 characters for output, plan and metadata together, since Meko documents
  none. The longest turn of world 105 has about 7,300. In a longer one the event ids of each part
  are cut first (the input has them all), then rejected memories, an accepted one never, and the turn says
  what was left out. The log counts such turns.
- **Forty turns to a conversation.** Live Meko has lost long conversations of ours
  ([why](meko-gateway.md#retries-the-attempt-log-and-writes-in-doubt)), and we do not know whether the portal
  still opens one. Counted on FakeMeko, they had grown to about 655 and 774 KB. With its case files this run
  would pass the smaller size before turn 140 even with the short turns. Forty complete turns stay below
  400 KB. If Meko does not open a new one, the turns go on in the one before, and the log says so. The gateway
  still replaces a conversation that Meko loses, under the same title. This is about the conversations with
  turns: the decider's searches in the patterns datapack stay in one conversation there, which grows larger.
  So far Meko has refused only turns for a lost conversation, no search.

**The proof that a turn is complete:** `rta decision` prints a decision from the stored turn and nothing else, and
compares it with the run's own trace. On FakeMeko all 233 turns hold the same decision as the trace
([test](../tests/test_decision_record.py)). [How to do this with a turn of live
Meko](live-showcase-runbook.md#read-a-decision-from-the-stored-turn).
