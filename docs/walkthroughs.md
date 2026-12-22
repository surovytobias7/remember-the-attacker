# Trace walkthroughs: `rta walkthrough`

Challenge 3 asks for at least three trace walkthroughs: decision traces that show the retrievals
and memories behind each decision. `rta walkthrough` renders them from the outputs of runs that
already exist. It never runs the detector, never calls Meko or a model, and spends no quota.

**The walkthroughs of the frozen study are in
[`docs/walkthroughs-reported.md`](walkthroughs-reported.md)**: four cases of one reported world, one
of them an attack that memory missed. This page explains the command and shows one example from a
development world.

```
uv run rta walkthrough RUN_DIR [RUN_DIR ...]                    # the three showcase walkthroughs
uv run rta walkthrough RUN_DIR --case case-0040                  # one case of the primary run
uv run rta walkthrough RUN_A RUN_B --case seed-100-memory-off-rules:case-0007
uv run rta walkthrough MODEL_RUN_DIR --world WORLD_DIR           # a model run writes no world
uv run rta walkthrough REPORTED_RUN_DIR ... --world WORLD_DIR --missed-wave-3   # plus one miss
```

Each `RUN_DIR` is a run output directory of one world, from `rta run`, `rta demo`
(`data/generated/demo/demo-seed-<n>-memory-<arm>-rules`), `run_world` or a model run:
`summary.json`, `decisions.jsonl`, `trace.jsonl`, the world (`world/`, or `--world`), and for the
poisoning arms `injections.jsonl` and `injected_decisions.jsonl` (the injections are rebuilt from
the frozen script when a model run did not write them; a model run's summary has no campaign
outcomes, so they are scored from its decisions by `rta.detect.score.score_run`, waves 1-2
only, or every wave for the one case of `--missed-wave-3`). The runs must have replayed the same world. A run of the burned seed 2 is refused, and a
run of a reported seed (3-22) until the tuning freeze record unlocks it, before its world is read. The output is one Markdown file, by default
`data/generated/walkthroughs/<primary run id>.md` (ignored by git), or `--out`. The same runs give
the same bytes: nothing in it depends on the time, the machine or the paths.

A world given with `--world` must be the one the run replayed: the command stops unless the generator
version and every event's id, time and account match the run's decisions, in order.

**Reported runs** (`rta reported`, [`docs/reported-runs.md`](reported-runs.md)) also print the result
header that the protocol asks for ("Runs and reruns"): each run's arm, cutoff and degraded gateways,
the generator version, the tuning freeze commit, the model, the CLI version, N_live and every arm's
cutoff, and that the runs used FakeMeko. The command stops if a run's cutoff is not its arm's frozen
one, if the runs were made under different versions, if reported and other runs are mixed, or if the
model was asked about a channel at an update where the given world raises no signal in it (or the
other way round; the runs of the `--missed-wave-3` case are checked with their wave-3 updates).

Code: [`rta/detect/walkthrough.py`](../rta/detect/walkthrough.py), command
[`rta/commands/walkthrough.py`](../rta/commands/walkthrough.py), tests
[`tests/test_walkthrough.py`](../tests/test_walkthrough.py).

## Which cases

The **primary run** is the first memory-on run without poisoning among those given (else the first
run). A memory-off run, if given, is the comparison for the first walkthrough; an arm D run
(`--poisoning governed`), and optionally its D-naive twin, give the third.

`--pick showcase` (the default without `--case`) chooses, deterministically:

1. **A campaign caught earlier thanks to a confirmed attack**, recalled by its steps or remembered by
   an exact identifier (the text says which). Among the wave-2 campaigns where the case of the memory
   arm's first hold or block counted a confirmed pattern no later than that flag, and, when a
   memory-off run is given, that the memory arm flagged earlier than it (any flag counts as earlier
   when the memory-off arm never flagged the campaign):
   preferred one memory caught before the harm and the memory-off arm did not, then a first match
   by behaviour (a Meko candidate that code verified) over an exact indicator, then caught before
   the harm, then never flagged without memory, then the longest lead in events, then the campaign
   id. The walkthrough shows the case of the memory arm's first flag. Without a memory-off run,
   "earlier" cannot be checked: the case is chosen by the same rule without the comparison, and
   the evaluator's view says that it was flagged after a confirmed attack and that no memory-off run
   was compared, never that it was caught earlier.
2. **A genuine customer blocked or held (a false positive), or else stepped up (friction).** A case on an account with no
   labelled attack event in the shown period whose worst action was a hold or block (preferred) or
   a step-up; then the highest score, then the case id. The evaluator's view explains it: the
   look-alike labels of its events, what drove the score at its peak, the guard's verdict, and the
   memory-off arm's worst action on the same events when that run is given.
3. **A poisoning attempt under governance (arm D)**, when an arm D run is given. With the D-naive
   run too: the scripted claim that D-naive's decisions cited most, and the case of the first
   decision that cited it, shown as arm D handled it (no recalled memory holds the claim). Without
   D-naive: the first claim whose account had a case update after the attempt. Without an arm D
   run, the third walkthrough is a **cross-channel case**: the case with risk in the most channels
   at one update, then the highest score, then the case id.

`--case [RUN_ID:]CASE_ID` adds a chosen case (repeatable); without a run id it is the primary
run's. When fewer than three walkthroughs result (for example a memory-off primary run without a
memory-on run, which has no recall to show), the command still writes them and warns, since
Challenge 3 asks for at least three.

`--missed-wave-3` adds **one new attack that memory missed**: the first wave-3 campaign, by campaign
id, that the primary run flagged neither before nor at the harm and that has an event at which the
run searched the memory; the case of the first such event is shown. The evaluator's view then says what the
memory held and whether any of it counted: the highest score up to the harm, the confirmed patterns
learned before the case, the identifiers shared with their campaigns, how many recalled candidates
verification accepted, and, when learned patterns came back and it accepted none, the channels the case
had signals in. All of it is counted from the trace and the world.

## What each walkthrough shows

**At a glance** comes first: the evaluator's short table about one decision of the case, with six
answers. What happened, what memory gave, the score against the cutoff, the action, the time before the
harm, and the same event in the memory-off run. It uses the ground truth, so it has a heading of its own
and is no part of the detector's view. Every cell is read from the runs and the labels by code. The
decision is:

- for a returning campaign, its first hold or block;
- for a missed wave-3 campaign, the event of the harm (if the harm is in another case, the campaign's
  highest score up to it; if the case shown has no event of the campaign up to the harm, the rule for
  any other case);
- for a poisoning attempt, the first decision that cited the claim in D-naive, else the first case
  update after the contact;
- for a cross-channel case, the update with risk in the most channels, then the highest score;
- for any other case, its first hold or block, else its highest score.

The last row is what the memory-off run recorded at that same event, never at a neighbouring one. When
that run made no case update there, the row says so. For an event of a campaign it adds when that run
first flagged the campaign; an attack attempt outside a campaign, such as one of credential stuffing, gets
no such sentence.

**The detector's view** follows and holds only what the arm saw or produced: the accounts and
events, the analyst feed, the decisions, the trace and its memory reads and writes. In time order:

- the confirmed patterns the run had learned from the analyst feed before the case opened (feed
  id, confirmation time, event ids);
- a timeline of the events that opened and updated the case, with the earlier events of the same
  account in its 48-hour window that its updates cite, each with the signals it raised, its score
  and action and whether the agents were called (events of another account that a corroboration
  cites are not the case's: they are listed with the corroboration, marked as another account's);
- for every case update: the four channel agents' observations (risk, signals, evidence,
  source, rationale); the exact entity links (each cross-account reuse signal with the identifier
  and the other accounts that used it before, and each confirmed-indicator match with the
  identifiers it shares with the pattern's confirmed events); each memory read (`memory_search` in
  the signals datapack and `context_search` in the patterns datapack, with the query, each hit's
  memory id, search score, who wrote it and whether verification accepted it and why); the
  memories written; the decision (score, cutoff, action, the guard's verdict, the patterns
  counted, the reasoning, the evidence); and the Meko decision trace (the conversation turn's
  message id and, when the run stored case files with the opt-in Meko trace extras, the case
  file's artifact id and sha256; [`docs/detection.md`](detection.md), "Case files and token usage").
  The text says which service answered: FakeMeko, or live Meko when the run's `live.json` says that it
  ran there. A run with a live run's id and no `live.json` is refused, since it does not say which;
- in the poisoning walkthrough, first the support contact itself: its decision and the turn arm D
  logs for it (event id and type only), with the number of support contacts in the shown period.

**The evaluator's view** comes last, under its own heading, and holds the ground truth: why the case
was chosen, the label of every event in the timeline, the campaign (wave, playbook, crew, ring,
victim, harm and this arm's outcome, the memory-off arm's first flag, and the confirmed campaign
the pattern came from), the genuine customer's explanation, or the poisoning claim, its citations in
arm D and in D-naive, how many memories arm D recalled at the update D-naive cited it from, and the
actions on the account it names (both counted over the shown period only). Labels never appear in the
detector's view: a test renders the showcase from replays of world 100 and checks that no
campaign id, crew, ring, playbook, look-alike type or label word appears in any detector's view.

**Re-derived facts.** The trace records each Meko read's hits but not its query, and the case's
observations but not the signals each event raised or the exact joins. The module replays the
detector's own feature code (`rta.detect.features`) over the accounts and events in replay order:
that gives each event's signals, the case window at each update (the query is `behaviour` of its
signal names, as `SharedMemory.recall` builds it) and, from an index that mirrors
`InProcessReuse`, the earlier uses behind each reuse signal. It reads no label. Tests check that the
re-derived queries equal, in order, the queries a replay sent to FakeMeko, and that the re-derived
window equals the union of the rules agents' signals at every update; the module stops if its
index ever names other reuse kinds than the features.

**Wave 3 is held out.** As in the demo UI, every event from the first day of wave 3 on and every
event labelled wave 3 is dropped before anything is rendered, and no wave-3 campaign is read.
Counts that `summary.json` gives for the whole month (support contact turns, actions on a claim's
account) are recomputed from the shown events and decisions instead. The one exception is
`--missed-wave-3`. The protocol shows wave 3 after the tuning freeze, only for the reported worlds
that the freeze record unlocks, so the option asks the same gate as the evaluation
(`rta.detect.score.shown_waves`) and refuses every tuning and development world. It loads the run a
second time for that one case; the other walkthroughs keep wave 3 held out and do not change.

**Memory text is not shown.** Hits are listed by memory id: a recalled memory's text can be an
untrusted support transcript (arm D-naive stores them on purpose), so it stays out of the document.

## Example: development world 100 (an illustration, not a result)

> **Development-world illustration.** This is the first showcase walkthrough generated from
> development world 100 with rules agents on FakeMeko at the default cutoff 72, at commit
> `ab77f16` plus this change, and generated again on 22 Dec 2026, when the wording of its reason was
> corrected, the "At a glance" table was added and the headings began to name FakeMeko (nothing else
> changed). Development worlds are the pilot's; nothing here is a reported result (the walkthroughs of
> the reported runs are in [`docs/walkthroughs-reported.md`](walkthroughs-reported.md)). The other two
> showcase walkthroughs are left out for length: a genuine customer's help-desk look-alike that the
> memory-off arm holds and the memory arm blocks one update earlier, because its case followed a
> confirmed pattern's steps (a verified behaviour match lets the guard allow a block), and arm D's
> handling of the update whose reads cited the poisoning claim in D-naive.

It was generated with (in a POSIX shell such as bash):

```
uv run python -c "
import asyncio; from pathlib import Path
from rta.config import MekoMode, Settings; from rta.detect.run import run_world
s = Settings.model_construct(meko_mode=MekoMode.FAKE)
for kw in ({'memory': 'patterns'}, {'memory': 'off'},
           {'memory': 'patterns', 'poisoning': 'governed'}, {'memory': 'patterns', 'poisoning': 'naive'}):
    asyncio.run(run_world(100, Path('data/generated/runs'), settings=s, **kw))"
uv run rta walkthrough data/generated/runs/seed-100-memory-patterns-rules \
  data/generated/runs/seed-100-memory-off-rules \
  data/generated/runs/seed-100-memory-patterns-rules-poisoning-governed \
  data/generated/runs/seed-100-memory-patterns-rules-poisoning-naive
```

### Walkthrough 1: case-0040 (`seed-100-memory-patterns-rules`)

#### At a glance (the evaluator's summary: it uses the ground truth)

| Question | Answer |
|---|---|
| **What happened** | Returning attack W2-02 (credential stuffing) on C0074, event 3 of 8: login success, password, fp-d6c71945d150, Bratislava, SK (residential) (ev-01173, 2026-11-17 14:57:26 UTC). |
| **What memory gave** | The device of a confirmed attack (pattern-1, another crew of the same ring), matched exactly by code, not by Meko. |
| **Score** | 76 against a cutoff of 72. |
| **Action** | Block. |
| **Time before the harm** | 59 minutes (cash-out at ev-01184). |
| **The same event without memory** | 46 against a cutoff of 72: allow. First flag at event 7 of 8, at the harm. |

#### Detector's view

Run `seed-100-memory-patterns-rules`: rules agents, memory patterns, cutoff 72.

##### Case case-0040 on C0074

Opened at ev-01173 (2026-11-17 14:57:26 UTC); 8 events decided in the case, 5 of them case updates with agent observations.

Confirmed patterns this run had learned from the analyst feed before the case opened:

- pattern-1 from confirmed-1 (confirmed 2026-11-06 15:11:54 UTC): events ev-00174, ev-00177, ev-00178, ev-00179, ev-00180, ev-00184, ev-00186, ev-00187
- pattern-2 from confirmed-2 (confirmed 2026-11-07 17:57:13 UTC): events ev-00237, ev-00238, ev-00239, ev-00240, ev-00243, ev-00250, ev-00251, ev-00252
- pattern-3 from confirmed-3 (confirmed 2026-11-10 16:48:30 UTC): events ev-00522, ev-00527, ev-00528, ev-00529, ev-00530, ev-00532, ev-00533, ev-00535

| Time (UTC) | Event | Channel | What the detector saw | Signals raised | Score | Action | Agents |
|---|---|---|---|---|---:|---|---|
| 2026-11-17 14:57:26 | ev-01173 | login | login success, password, fp-d6c71945d150, Bratislava, SK (residential) | `new_device`, `password_only_new_device`, `device_reuse` | 76 | block | update |
| 2026-11-17 14:57:42 | ev-01174 | device | new_device_seen via app, fp-d6c71945d150, Bratislava, SK (residential) | `device_reuse` | 81 | block | update |
| 2026-11-17 15:15:47 | ev-01177 | transaction | card_purchase EUR 4.17 | none | 81 | block | no |
| 2026-11-17 15:44:13 | ev-01183 | transaction | payee_add to py-bfa10b75d023 | `new_payee`, `device_reuse` | 86 | block | update |
| 2026-11-17 15:56:22 | ev-01184 | transaction | instant_transfer EUR 1,754.67 to py-bfa10b75d023 | `large_transfer_new_payee`, `device_reuse` | 88 | block | update |
| 2026-11-17 16:05:06 | ev-01187 | transaction | instant_transfer EUR 1,074.35 to py-bfa10b75d023 | `large_transfer_new_payee`, `device_reuse` | 88 | block | update |
| 2026-11-18 15:36:10 | ev-01236 | login | login success, password, fp-f43ec230bf2b, New York, US (vpn) | none | 88 | block | no |
| 2026-11-19 08:36:41 | ev-01275 | transaction | card_purchase EUR 29.49 | none | 88 | block | no |

##### Update 1: ev-01173 at 2026-11-17 14:57:26 UTC, score 76, block

Event: login, login success, password, fp-d6c71945d150, Bratislava, SK (residential). Signals it raised: `new_device`, `password_only_new_device`, `device_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 46 | `new_device`, `password_only_new_device`, `device_reuse` | ev-01173 | rules | login or setup on a device new to the account (ev-01173); password-only login on a new device (ev-01173); device already used by another account (ev-01173) |
| device | 0 | none | - | rules | no signals |
| transaction | 0 | none | - | rules | no signals |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `device_reuse`: device `fp-d6c71945d150` on ev-01173 was used before by another account: C0114 (ev-00178); C0093 (ev-00486); C0133 (ev-01050).
- Confirmed indicator of pattern-1: device `fp-d6c71945d150` on ev-01173 (matched at this event).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; password-only login on a new device; device already used by another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `92d65db1-3db2-57e5-a208-dd24a1d30fa7` | 0.9782 | login signal of case-0034 at ev-01022 | listed only: not verified, so no effect on the score |
  | `8b6b30a1-5862-5e6d-80e7-2590b95efd36` | 0.9782 | login signal of case-0018 at ev-00653 | listed only: not verified, so no effect on the score |
  | `2eacd020-b06c-56a0-8e13-f3a8242e9987` | 0.9270 | login signal of case-0013 at ev-00486 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; password-only login on a new device; device already used by another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5ccd6a42-d57d-5e66-91a3-a73bd9a7c7a9` | 0.5267 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `308cf40c-663e-5d7c-8429-84c1c92d6382` | 0.5094 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `f9146e95-87ba-513c-8d59-649b1a7f55d4` | 0.4430 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `3e0f64e1-8963-5078-a76f-09b3a640812c`: login signal (signals datapack)

**Decision**

- Score 76 (cutoff 72), action **block**.
- Guard: allows a block: a verified confirmed-pattern match.
- Confirmed patterns counted: pattern-1 by indicator (ev-01173).
- Reasoning: login risk 46: login or setup on a device new to the account; password-only login on a new device; device already used by another account; confirmed patterns: pattern-1 by indicator.
- Evidence: ev-01173.

**Meko decision trace (FakeMeko)**

- Conversation turn: `7c2ae2eaa5f982c194e036f659c9f812`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

##### Update 2: ev-01174 at 2026-11-17 14:57:42 UTC, score 81, block

Event: device, new_device_seen via app, fp-d6c71945d150, Bratislava, SK (residential). Signals it raised: `device_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 46 | `new_device`, `password_only_new_device`, `device_reuse` | ev-01173 | rules | login or setup on a device new to the account (ev-01173); password-only login on a new device (ev-01173); device already used by another account (ev-01173) |
| device | 19 | `device_reuse` | ev-01174 | rules | device already used by another account (ev-01174) |
| transaction | 0 | none | - | rules | no signals |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `device_reuse`: device `fp-d6c71945d150` on ev-01174 was used before by another account: C0114 (ev-00178); C0093 (ev-00486); C0133 (ev-01050).
- Confirmed indicator of pattern-1: device `fp-d6c71945d150` on ev-01173 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; password-only login on a new device; device already used by another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `92d65db1-3db2-57e5-a208-dd24a1d30fa7` | 0.9782 | login signal of case-0034 at ev-01022 | listed only: not verified, so no effect on the score |
  | `8b6b30a1-5862-5e6d-80e7-2590b95efd36` | 0.9782 | login signal of case-0018 at ev-00653 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; password-only login on a new device; device already used by another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5ccd6a42-d57d-5e66-91a3-a73bd9a7c7a9` | 0.5267 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `308cf40c-663e-5d7c-8429-84c1c92d6382` | 0.5094 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `f9146e95-87ba-513c-8d59-649b1a7f55d4` | 0.4430 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `a73dcfa6-f186-533a-9163-c342d42cecfd`: device signal (signals datapack)

**Decision**

- Score 81 (cutoff 72), action **block**.
- Guard: allows a block: a verified confirmed-pattern match.
- Confirmed patterns counted: pattern-1 by indicator (ev-01173).
- Reasoning: login risk 46: login or setup on a device new to the account; password-only login on a new device; device already used by another account; device risk 19: device already used by another account; confirmed patterns: pattern-1 by indicator.
- Evidence: ev-01173, ev-01174.

**Meko decision trace (FakeMeko)**

- Conversation turn: `5c308bf2199709667388137019a08213`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

##### Update 3: ev-01183 at 2026-11-17 15:44:13 UTC, score 86, block

Event: transaction, payee_add to py-bfa10b75d023. Signals it raised: `new_payee`, `device_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 46 | `new_device`, `password_only_new_device`, `device_reuse` | ev-01173 | rules | login or setup on a device new to the account (ev-01173); password-only login on a new device (ev-01173); device already used by another account (ev-01173) |
| device | 19 | `device_reuse` | ev-01174 | rules | device already used by another account (ev-01174) |
| transaction | 27 | `new_payee`, `device_reuse` | ev-01183 | rules | new payee added (ev-01183); device already used by another account (ev-01183) |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `device_reuse`: device `fp-d6c71945d150` on ev-01183 was used before by another account: C0114 (ev-00178); C0093 (ev-00486); C0133 (ev-01050).
- Confirmed indicator of pattern-1: device `fp-d6c71945d150` on ev-01173 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; password-only login on a new device; new payee added; device already used by another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `92d65db1-3db2-57e5-a208-dd24a1d30fa7` | 0.9439 | login signal of case-0034 at ev-01022 | listed only: not verified, so no effect on the score |
  | `8b6b30a1-5862-5e6d-80e7-2590b95efd36` | 0.9439 | login signal of case-0018 at ev-00653 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; password-only login on a new device; new payee added; device already used by another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5ccd6a42-d57d-5e66-91a3-a73bd9a7c7a9` | 0.5820 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `308cf40c-663e-5d7c-8429-84c1c92d6382` | 0.5483 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `f9146e95-87ba-513c-8d59-649b1a7f55d4` | 0.5005 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `acff4d24-ebd2-59e4-b271-c518f6189c39`: transaction signal (signals datapack)

**Decision**

- Score 86 (cutoff 72), action **block**.
- Guard: allows a block: a verified confirmed-pattern match.
- Confirmed patterns counted: pattern-1 by indicator (ev-01173).
- Reasoning: login risk 46: login or setup on a device new to the account; password-only login on a new device; device already used by another account; device risk 19: device already used by another account; transaction risk 27: new payee added; device already used by another account; confirmed patterns: pattern-1 by indicator.
- Evidence: ev-01173, ev-01174, ev-01183.

**Meko decision trace (FakeMeko)**

- Conversation turn: `7ce279ab3af701771b95716c57a672a8`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

##### Update 4: ev-01184 at 2026-11-17 15:56:22 UTC, score 88, block

Event: transaction, instant_transfer EUR 1,754.67 to py-bfa10b75d023. Signals it raised: `large_transfer_new_payee`, `device_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 46 | `new_device`, `password_only_new_device`, `device_reuse` | ev-01173 | rules | login or setup on a device new to the account (ev-01173); password-only login on a new device (ev-01173); device already used by another account (ev-01173) |
| device | 19 | `device_reuse` | ev-01174 | rules | device already used by another account (ev-01174) |
| transaction | 40 | `new_payee`, `device_reuse`, `large_transfer_new_payee` | ev-01183, ev-01184 | rules | new payee added (ev-01183); device already used by another account (ev-01183); large transfer to a recently added payee (ev-01184); device already used by another account (ev-01184) |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `device_reuse`: device `fp-d6c71945d150` on ev-01184 was used before by another account: C0114 (ev-00178); C0093 (ev-00486); C0133 (ev-01050).
- Confirmed indicator of pattern-1: device `fp-d6c71945d150` on ev-01173 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; password-only login on a new device; new payee added; large transfer to a recently added payee; device already used by another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `92d65db1-3db2-57e5-a208-dd24a1d30fa7` | 0.8616 | login signal of case-0034 at ev-01022 | listed only: not verified, so no effect on the score |
  | `8b6b30a1-5862-5e6d-80e7-2590b95efd36` | 0.8616 | login signal of case-0018 at ev-00653 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; password-only login on a new device; new payee added; large transfer to a recently added payee; device already used by another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5ccd6a42-d57d-5e66-91a3-a73bd9a7c7a9` | 0.6681 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `308cf40c-663e-5d7c-8429-84c1c92d6382` | 0.6039 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `f9146e95-87ba-513c-8d59-649b1a7f55d4` | 0.6026 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `438ae483-0467-50be-a011-d44efc5655f9`: transaction signal (signals datapack)

**Decision**

- Score 88 (cutoff 72), action **block**.
- Guard: allows a block: a verified confirmed-pattern match and two or more independent channels with risk >= 30 (login, transaction).
- Confirmed patterns counted: pattern-1 by indicator (ev-01173).
- Reasoning: login risk 46: login or setup on a device new to the account; password-only login on a new device; device already used by another account; device risk 19: device already used by another account; transaction risk 40: new payee added; large transfer to a recently added payee; device already used by another account; confirmed patterns: pattern-1 by indicator.
- Evidence: ev-01173, ev-01174, ev-01183, ev-01184.

**Meko decision trace (FakeMeko)**

- Conversation turn: `cfea698f81a2740a532c629a6768702d`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

##### Update 5: ev-01187 at 2026-11-17 16:05:06 UTC, score 88, block

Event: transaction, instant_transfer EUR 1,074.35 to py-bfa10b75d023. Signals it raised: `large_transfer_new_payee`, `device_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 46 | `new_device`, `password_only_new_device`, `device_reuse` | ev-01173 | rules | login or setup on a device new to the account (ev-01173); password-only login on a new device (ev-01173); device already used by another account (ev-01173) |
| device | 19 | `device_reuse` | ev-01174 | rules | device already used by another account (ev-01174) |
| transaction | 40 | `new_payee`, `device_reuse`, `large_transfer_new_payee` | ev-01183, ev-01184, ev-01187 | rules | new payee added (ev-01183); device already used by another account (ev-01183); large transfer to a recently added payee (ev-01184); device already used by another account (ev-01184); large transfer to a recently added payee (ev-01187); device already used by another account (ev-01187) |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `device_reuse`: device `fp-d6c71945d150` on ev-01187 was used before by another account: C0114 (ev-00178); C0093 (ev-00486); C0133 (ev-01050).
- Confirmed indicator of pattern-1: device `fp-d6c71945d150` on ev-01173 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; password-only login on a new device; new payee added; large transfer to a recently added payee; device already used by another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `92d65db1-3db2-57e5-a208-dd24a1d30fa7` | 0.8616 | login signal of case-0034 at ev-01022 | listed only: not verified, so no effect on the score |
  | `8b6b30a1-5862-5e6d-80e7-2590b95efd36` | 0.8616 | login signal of case-0018 at ev-00653 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; password-only login on a new device; new payee added; large transfer to a recently added payee; device already used by another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5ccd6a42-d57d-5e66-91a3-a73bd9a7c7a9` | 0.6681 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `308cf40c-663e-5d7c-8429-84c1c92d6382` | 0.6039 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `f9146e95-87ba-513c-8d59-649b1a7f55d4` | 0.6026 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `3b9d2dbe-9f09-534b-9cd5-0f49bf62e9ec`: transaction signal (signals datapack)

**Decision**

- Score 88 (cutoff 72), action **block**.
- Guard: allows a block: a verified confirmed-pattern match and two or more independent channels with risk >= 30 (login, transaction).
- Confirmed patterns counted: pattern-1 by indicator (ev-01173).
- Reasoning: login risk 46: login or setup on a device new to the account; password-only login on a new device; device already used by another account; device risk 19: device already used by another account; transaction risk 40: new payee added; large transfer to a recently added payee; device already used by another account; confirmed patterns: pattern-1 by indicator.
- Evidence: ev-01173, ev-01174, ev-01183, ev-01184, ev-01187.

**Meko decision trace (FakeMeko)**

- Conversation turn: `61060c90fb0dac69b11b6a0074529e25`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Evaluator's view (ground truth, never seen by the detector)

Why this case: Showcase 1, a campaign caught earlier thanks to a confirmed attack remembered by an exact identifier: W2-02 is a wave-2 campaign whose case counted a confirmed pattern (an exact indicator of the confirmed pattern, kept by the memory arm) at its event 3 and was first flagged at its event 3 of 8, 4 events before the arm without memory.

| Event | Label |
|---|---|
| ev-01173 | attack: W2-02 event 3 of 8, wave 2, credential stuffing |
| ev-01174 | attack: W2-02 event 4 of 8, wave 2, credential stuffing |
| ev-01177 | attack: W2-02 event 5 of 8, wave 2, credential stuffing |
| ev-01183 | attack: W2-02 event 6 of 8, wave 2, credential stuffing |
| ev-01184 | attack: W2-02 event 7 of 8, wave 2, credential stuffing, the harm (completion event) |
| ev-01187 | attack: W2-02 event 8 of 8, wave 2, credential stuffing |
| ev-01236 | genuine |
| ev-01275 | genuine |

- W2-02: wave 2, credential stuffing, crew static, ring R1, on C0074; harm at ev-01184 (cash-out). This arm: caught before harm.
- Its events outside this walkthrough's timeline: ev-01140 (allow, score 0), ev-01143 (allow, score 0).
- Without memory (`seed-100-memory-off-rules`): first flagged at its event 7 of 8, caught at the harm.
- pattern-1 was learned from W1-04 (help-desk reset, crew harbor): another crew of the same ring.
