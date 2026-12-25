# How we use Meko

One bank withdraws a lesson. Meko holds the lesson, every decision that it counted in, and the withdrawal. So each bank
can [list whom the mistake touched](exchange.md#the-review-list) (opt-in, so far on FakeMeko, our
stand-in).

**Meko holds behaviour, SQL holds identifiers.** The agents' notes, the steps of confirmed attacks and
the decisions go to Meko. Phone numbers, devices and accounts are matched by code or in PostgreSQL. Code, not the model,
decides when Meko is read or written, and it checks every memory that comes back. The one exception is
[`rta ask`](investigator.md): there the model chooses which read-only lookup comes next, and code runs it and checks the
ids.
[Every feature in detail](meko-features.md), with the code, the tests and what we left out, is on a page of its own.

## Scorecard

An exploratory [investigator](investigator.md) reads conversations, memory, knowledge and artifacts back to answer an
analyst's question. The [review list](exchange.md#the-review-list) reads each bank's own decision turns for the
cases that a withdrawn pattern touched. A list of patterns alone could not give it. [A person's
decision](exchange.md#a-person-decides) about a listed case is a turn of its own, signed with the bank's key and checked
when it is read back. All three ran on FakeMeko only, so no row below counts them. The [two banks'
story](exchange.md#the-live-run) and one question about it are ready for one run on live Meko.

| Part | What we do with it | Ran on live Meko? | Proof |
|---|---|---|---|
| **Conversations** | Every case update is one turn of the decider's conversation. | Yes, by the detector | [picture of a turn](live-showcase.md#two-pictures), [live runs](tuning-results.md#the-live-runs-of-arm-c), [recorded reply](../spikes/meko/out/07_conversations_traces.json) |
| **Memory** | The agents write risk signals and code writes confirmed attack patterns. The decider searches both. | Yes, by the detector | [live runs](tuning-results.md#the-live-runs-of-arm-c), [next to FakeMeko](live-evidence.md), recorded replies: [write](../spikes/meko/out/03_memory_add.json), [search](../spikes/meko/out/05_patterns_semantic.json) |
| **Learning** | An analyst's confirmation becomes a pattern that later cases are compared with. Meko's self-learning tools list the searches that found little. | Patterns: yes, by the detector. Self-learning tools: yes, by the detector in the live showcase, in part | [picture of a signed pattern that led to a block](three-decisions.md#1-the-catch), [live showcase](live-showcase.md#the-live-result), [live runs](tuning-results.md#the-live-runs-of-arm-c), [one live decision](live-evidence.md#one-live-decision-step-by-step), recorded replies: [weak searches](../spikes/meko/out/08_artifacts_selflearning.json), [one asked again](../spikes/meko/out/09_promoted_and_verify.json) |
| **Knowledge** | Fraud playbooks, and one card per confirmed pattern, explain a decision to the analyst. | Yes, by the detector in the live showcase | [picture of the files](live-showcase.md#two-pictures), [live showcase](live-showcase.md#the-live-result), [recorded reply](../spikes/meko/out/06_knowledge_base.json), [test of the cards](../tests/test_pattern_cards.py) |
| **Artifacts** | One case file per case update. Its sha256 goes into the turn. | Yes, by the detector in the live showcase | [picture of a turn that names its case file](live-showcase.md#two-pictures), [live showcase](live-showcase.md#the-live-result), [recorded reply](../spikes/meko/out/08_artifacts_selflearning.json) |
| **Decision traces** | The turn holds the evidence ids, the signals, the score and the reasoning. | Yes, by the detector | pictures of [a block](three-decisions.md#1-the-catch) and [a rejected forgery](three-decisions.md#2-the-forgery), [live runs](tuning-results.md#the-live-runs-of-arm-c), [one live decision](live-evidence.md#one-live-decision-step-by-step) (from the run's own trace, not the logged turn), [recorded reply](../spikes/meko/out/07_conversations_traces.json), [three decisions on live Meko](three-decisions.md), [five more traces](walkthroughs-reported.md) (FakeMeko) |
| **Postgres inside the context** | An optional store (`--store postgres`): events, cases, decisions and the pattern registry, with the exact identifier joins in SQL. | Yes, by hand: a load test on Meko AMP. The detector: no, only on local PostgreSQL | recorded replies: [load test](../spikes/meko/out/10_amp.json), [features](../spikes/meko/out/12_amp_features.json); [test of the detector](../tests/test_detect_store_db.py) |
| **Sharing context to improve it** | Four agents write to one memory. The decider searches it for all of them, and code gives each agent the confirmed patterns it has verified. An attack confirmed on one customer helps to judge the next. | Yes, by the detector | [two detectors that share only Meko](live-second-detector.md), [live runs](tuning-results.md#the-live-runs-of-arm-c), [one live decision](live-evidence.md#one-live-decision-step-by-step), [recorded reply](../spikes/meko/out/04_sharing.json), [live smoke test](../tests/test_memory_live.py) |

- **By the detector:** arm C with the model agents, on the two tuning worlds, 15-16 December 2026. Arm C is the study's
  variant with memory, and its agents are Claude ([the live runs, next to FakeMeko](live-evidence.md)). The run records
  are not in Git.
- **By the detector in the live showcase:** one development world with rules agents, 24 December 2026. "In part": Meko
  logged all 88 searches behind the retrieval gaps, but the run looked too early to find them
  ([the result](live-showcase.md#the-live-result)).
- **By hand:** a script in [`spikes/meko/`](../spikes/meko/README.md), 8-11 December 2026. The recorded replies are
  Meko's own answers, with personal details and realistic-looking identifiers replaced.
- **The study used FakeMeko:** all 120 reported runs, so no row above is a study result.

## What Meko adds over a list in the process

**For one detector in one process: no extra catches.** The detector keeps every confirmed pattern and case in its own
process too, to check what a search returns. Where attackers reuse no identifier, code that goes through these records
without a search catches 61 of 120 returning attacks, and the searches bring 58
([a stress test](no-reuse.md#is-it-really-the-search), rules agents).

**What Meko adds is a memory outside the process.** It outlasts a restart, more than one detector can read it, and every
case update is logged there. By default our detector accepts only patterns that the same process learned, so a restarted
or a second detector rejects what Meko returns. With the opt-in [signed shared patterns](shared-memory.md), off in the
study and in `rta run`, it takes them from Meko and rejects one that is unsigned, changed or copied from another datapack.

**How much that is worth.** A second detector with the study's Claude agents, empty at first, catches 67 of 120 returning
attacks with the signed patterns, 34 with Meko but without them, and 36 without Meko; it flags 43, 38 and 47 of 2,680
genuine customers. These counts are at the study's cutoffs, 89 with Meko and 88 without. At 89 for both, the detector
without Meko catches 30, not 36, and flags 36 genuine customers, not 47. Where attackers reuse no identifier, the three
catch 50, 1 and 7 ([Claude agents](second-detector-model.md)). With rules agents it is 71, 49 and 41, and 57, 27 and 0
without reuse; both times they flag 42, 40 and 38 genuine customers ([rules agents](second-detector.md)).
Nearly all of the gain is one attack, the help-desk reset, and a plain shared list does as well. The exact identifiers
can be shared too, but through [a signed table in PostgreSQL](shared-identifiers.md).

**On live Meko** one such run was made, with rules agents on one development world: it caught 3 of 6 returning attackers,
as on FakeMeko; counted offline, none without Meko ([the result](live-second-detector.md#the-live-result)). The demo's tab
[Why Meko?](ui.md#why-meko-a-second-detector) lets you play one case on FakeMeko, and shows three recorded
decisions of the live run.

All counts of this section are on development worlds, and all but the live one on FakeMeko. None is a study result.

## The pattern search never had to choose

**The study did not test Meko's ranking.** A world has three confirmed patterns and the search returns three, so code's
check decides. With 60 patterns stored, live Meko chose worse than chance: an accepted pattern came back for 110 of 224
case updates, 171 at random and 219 on FakeMeko. With [one more word in each question](library-ranking.md), which our
frozen system does not add, it was 223. Both were tests outside the study.
The likely cause, and why [no action in our live tuning runs depended on it](live-ranking.md), is on [the page with every
feature](meko-features.md#how-well-the-search-chooses).
