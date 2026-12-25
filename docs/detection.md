# Detection slice: `rta run`

`rta run` takes one tuning world from events to explained decisions. It is the first thin path
through the whole detector, so later pieces (the evaluation harness, the UI, model prompts, the
poisoning arm) have something to plug into. It is rough on purpose; its numbers are below, as
measured on tuning and development worlds. The same detector, frozen on 17 Dec 2026, made the
reported runs of the study; their results are in [`docs/results.md`](results.md).

```
uv run rta run --seed 0 --memory off        # arm A's shape: no memory, no Meko call
uv run rta run --seed 0 --memory signals    # arm B's shape: shared channel signals
uv run rta run --seed 0 --memory patterns   # arm C's shape: signals plus confirmed patterns (default)
uv run rta run --seed 0 --agents model      # channel agents through the local Claude Code CLI (docs/model-mode.md)
uv run rta run --memory off --fit           # both tuning worlds, then the pooled 5% cutoff
uv run rta pilot                            # arms off and patterns on development worlds 100-119
uv run rta recall                           # arms A, B, C side by side, extra catches split by evidence
uv run rta run --seed 0 --poisoning naive   # poisoning arm D-naive (governed = arm D), docs/poisoning.md
uv run rta run --poisoning governed --fit    # arm D's own cutoff from its two tuning runs (naive: D-naive)
uv run rta run --seed 0 --store postgres    # exact joins and results on the event store (RTA_DATABASE)
```

`rta run` accepts the tuning seeds 0 and 1, and on the live path (`--live-confirm` or
`--live-dry-run`) also the development seeds 100-119; the pilot also runs the development seeds 100-119.
No run accepts the reported seeds 3-22 before the tuning freeze; after it, the live path takes arm C
on the reported worlds of the record's live replication only, with `--live-confirm` (never
`--live-dry-run`)
([`docs/live-runs.md`](live-runs.md), [`docs/freeze-record.md`](freeze-record.md)). No run
ever accepts the burned seed 2. Memory
runs on FakeMeko unless the owner confirms a live run (`--live-confirm` in `record` or `live` mode:
the tuning and development seeds, and after the freeze the replication's reported worlds; see
[`docs/live-runs.md`](live-runs.md)). Output goes to
`data/generated/runs/seed-<n>-memory-<mode>-<agents>/` (ignored by git): the generated world,
`decisions.jsonl`, `trace.jsonl` and `summary.json`. A live or dry run writes to `<run id>/` under
`--out` instead, with `live.json` and the attempt log and without the world
([`docs/live-runs.md`](live-runs.md)).

## Pipeline

Code is in [`rta/detect/`](../rta/detect/).

1. **Replay.** The world is generated, and the detector gets its accounts and events, exactly as
   they would be read back from `accounts.jsonl` and `events.jsonl`, and replays the events
   through the existing replayer and bus (`rta/replay.py`), in timestamp and event-id order.
   `replay_world` does this in memory and writes no file (the evaluation harness uses it; model
   agents cache only their answers, [`docs/model-mode.md`](model-mode.md)); with the default
   `--store memory` it writes nothing at all, with `--store postgres` it writes the run to the
   event store ([below](#on-the-event-store---store-postgres)). `run_world` then writes the world,
   the decisions, the traces and a scored summary (model agents: `run_world_model`, which writes no
   world and scores only the shown waves 1 and 2).
2. **Analyst feed** (`feed.py`). At each confirmed wave-1 campaign's `confirmed_at`, the arm gets
   that campaign's event ids, as the protocol's "What each arm sees" defines. Only an opaque feed id,
   the time and the event ids leave the module; the playbook, victim, completion and indicators do
   not. A feed item is delivered before the first event later than its `confirmed_at`.
3. **Features and prefilter** (`features.py`). Account-local signals (new device, password-only
   login on a new device, failed-login burst, push burst, session continued on another
   fingerprint, credential change, credential change within 72 hours of a sensitive support
   contact, contact change, support call from an unregistered number, new payee, large transfer to
   a payee added in the last 7 days, limit change, hosting network, abroad) and cross-account reuse
   of a device, a payee or a caller number. Exact lookups are never Meko: they go through one seam
   (`ReuseLookup`), answered by dictionaries in process (the default) or by SQL on the event store
   (`--store postgres`, [below](#on-the-event-store---store-postgres)), with the same answers.
   Weights are fixed priors on the oracle's scale. An event with signals opens a case when the
   account's distinct signals of the last 48 hours weigh at least 4, or when it touches a confirmed
   indicator; a case closes after 48 hours without a signal. Most events raise no signal outside
   a case: they get a low score and are allowed with no agent call (on seed 0, 226 of 2,159 events
   update a case).
4. **Channel agents** (`agents.py`). Login, device, transaction and support each return one typed
   `Observation` per case update: risk 0-100, signal names, evidence event ids and a rationale.
   - *rules* mode: risk from the total weight w of the channel's distinct signals in the window,
     noisy-OR style: `floor(100 * (1 - 0.9 ** w))` (`features.risk_of_weight`). Each weight point
     leaves 9/10 of the remaining doubt, so weight 4 gives 34, 8 gives 56, 12 gives 71 and 22
     gives 90; the risk never reaches 100. Exact fractions, so every platform gives the same
     integers.
   - *model* mode: Claude Opus (`claude-opus-5-5`, full id) through `claude -p --json-schema`,
     in a pinned, isolated configuration ([`docs/model-mode.md`](model-mode.md)): a configuration
     directory restored before every run, safe mode, no tools or MCP servers, a cut-down
     environment, a new neutral working directory, and a pin file (`rta/detect/model_pin.json`)
     of the model, CLI version, flags, settings and prompt hashes, checked at the start of every
     run and against every call's init message. The answer is validated (strictly against the
     schema, evidence ids
     that exist in the case, known signal names, the answering model is the pinned one; the
     CLI's small extra Haiku call is ignored by taking the model with most output tokens). A
     failed or invalid answer is retried after 10, 60 and 300 seconds, and a usage-limit stop
     pauses until the window resets. A call whose retries ran out fails the run: `rta run` and
     `rta eval` run tuning worlds, where the protocol allows no rules-only fallback, so neither
     falls back (only a test's client falls back, to the rules observation, marked
     `rules-fallback` in the trace).
     The same input in the same run is asked once, answers are cached so a stopped run resumes
     (for development; the protocol counts a restart after a failure as a repeat, [`docs/model-mode.md`](model-mode.md), "Resuming and the protocol"),
     and `--parallel` asks a run's inputs concurrently without changing a decision. An agent with
     no signal in its channel makes no call. The model sees safe event fields only: no account,
     session, device, IP, payee or caller identifiers and no support transcript.
5. **Shared memory** (`memory.py`, `behaviour.py`), through the Meko gateway only. Off: nothing.
   Signals: every case update whose event raised a signal writes one signal for that channel
   (behaviour text, case id, channel, event id, signal names; key `case:channel:event`), and
   recalls similar signals (`recall_behavior`). A recalled signal counts only when code verifies it
   as a **corroboration**: the event id in its metadata belongs, in the pipeline's own case ledger,
   to a case on another account seen in the last 7 days, and the current case follows that case's
   steps in order and at its tempo (below). A hit written for the case itself (its metadata case
   id) is dropped before anything else and is not in the trace; every other recalled signal is
   listed in the trace with its verdict, and an unverified one changes nothing. Patterns: also,
   when the feed confirms a campaign, code builds a pattern from its events: its signal names and
   ordered steps go to the patterns datapack as behaviour text, the indicators (devices new to the
   account, payees, caller numbers, hosting IPs) stay out of Meko: in process, or in the event
   store's pattern registry with `--store postgres`. Each case update recalls candidates
   (`recall_pattern_candidates`); a candidate counts only if code verifies it: the pattern id in
   its metadata names a pattern this run learned (an unknown id is rejected), and the case follows
   that pattern's steps, kept in process (below). Every candidate is listed in the trace with its
   verdict. (Opt-in and off in every arm: a detector can take the pattern from the memory itself,
   if one of our detectors signed it, [`docs/shared-memory.md`](shared-memory.md).) So with memory
   on, every case update with at least one signal in the current window makes one signals search,
   and in patterns mode also one pattern search: two Meko searches per such case update, not per
   case. A case update opened by an exact indicator alone, with no signal in the window, makes no
   search. Search scores play no part. Exact indicator matches are checked on every event, in
   process or in SQL against the registry. See "Behaviour-level recall" below.
6. **Decision** (`pipeline.py`). Case score: channels and confirmed patterns combine noisy-OR
   style. Each channel leaves `100 - risk` percent of the remaining doubt, a verified indicator
   match leaves `0.9 ** 8` of it (weight 8, about 2.7 of the strongest signals, which weigh 3)
   and a verified behaviour match `0.9 ** 4` (the strongest match counts); a verified
   corroboration by another account's case leaves `0.9 ** 2` on top. The score is what is left
   over, rounded down.
   Several moderate channels add up, and a score reaches 100 only when a channel is certain.
   **Guard**: without a confirmed-pattern match or two independent channels (risk of at least 30
   each), a score at or above the cutoff becomes a hold, never a block. A corroboration alone is
   unconfirmed and never allows a block. The guard never lowers a
   score (the first slice capped such scores at 59, which hid them from every cutoff above it).
   Action policy: a score at or above the cutoff (default 72, the pooled fit below) is a hold or
   block; below it, an open case with a score of 50 or more steps up; otherwise allow. Outside a
   case an event scores at most 29. Events without new signals
   in an open case carry the case's standing score. Every decision cites evidence event ids.
7. **Trace and turn.** Each case update writes a trace line: score, action, guard (independent
   channels, pattern matches with evidence), the four observations, reasoning, evidence ids,
   memories used (with verification verdicts), memories written and, with memory on, the
   verified corroboration (`corroboration`, or null). With memory on, it is also
   logged as one conversation turn through the gateway. The turn's input holds ids and signal
   names only, and its reasoning is built by code from signal phrases; no transcript or account id
   reaches Meko's extraction (a test checks every FakeMeko call of a seed-0 run). The one exception
   is the poisoning arm D-naive, which logs raw support transcripts on purpose to measure the
   attack ([`docs/poisoning.md`](poisoning.md)). With the opt-in Meko trace extras (below), each
   update also stores a case file as a Meko artifact, and the turn's metadata names its sha256.

## Output format

`decisions.jsonl` has one line per event, as "Decisions and flags" in the
[evaluation protocol](evaluation-protocol.md) asks: `event_id`, `ts`, `account_id`, integer
`score` 0-100, `action` (`allow`, `step_up`, `hold`, `block`), `case_id`, `agent_called`,
`evidence_ids`. A flag is a hold or block. The state (cases, memory writes, recalls, turns)
never sees the cutoff, a flag or an action; a test runs seed 0 at cutoffs 20 and 90 and checks
that every score and trace other than the action is identical, so one replay serves every cutoff.
`summary.json` scores the run against the labels after it ends (`score.py`, reusing the oracle
check's scoring); nothing in the pipeline reads `labels.jsonl` or the rest of `campaigns.json`.
It scores waves 1 and 2 only: before the tuning freeze wave 3 is held out of the design, so
`score.py` first drops wave 3's campaigns and attack events (`shown_world`) and no wave-3 outcome
is computed or written. The replay itself runs on the whole event stream, and `decisions.jsonl`
has a line for every event. With the opt-in playbook explanation (`playbooks=True`, used only by
the demo), each `trace.jsonl` line also names the best-matching fraud-playbook section; it
changes no decision ([`docs/playbooks.md`](playbooks.md)). With the opt-in Meko trace extras
(`meko_trace=True`, used by the demo and the live showcase), each line also carries `case_file` and
`token_records`, and `run_world` writes `case_files.jsonl` (next section). Two more opt-in extras of
the demo each add one field and change no decision: `pattern_cards`, the cards of the confirmed
patterns the update counted ([`docs/playbooks.md`](playbooks.md)), and `retrieval_gap`: for an update
that was stepped up, held or blocked while its case counted no confirmed pattern, what was searched,
what came back and why code rejected it ([`docs/retrieval-gaps.md`](retrieval-gaps.md)).

## Case files and token usage (opt-in)

`replay_world(..., meko_trace=True)` and `run_world(..., meko_trace=True)` add two Meko features to
the decision trace ([`rta/detect/meko_trace.py`](../rta/detect/meko_trace.py)). The default is off,
and no arm, harness, pilot, stress, poisoning or model run turns it on. The demo does
([`docs/ui.md`](ui.md)), and so did the [live showcase](live-showcase.md), which ran on live Meko on 24 December 2026. The
[exchange](exchange.md#the-whole-decision-in-meko) stores its own case files if it is asked to.

- **A case file per decision turn.** At each case update, after the score, the action and the guard
  are set, the pipeline builds a case file: deterministic JSON with the run id, the case and event
  ids and time, the signal names, each channel's risk, signal names and evidence ids, the recalled
  pattern ids (the pattern candidates the search returned) and the accepted ones (verified by code,
  with how and their evidence), a verified corroboration's evidence, the evidence ids, the score,
  the action and the guard verdict. It holds no label, no account id and no text (no reasoning,
  no model rationale, no memory text). With memory on, the decider's gateway stores it with
  `artifact_put` in the signals datapack (`MemoryGateway.put_case_file`), and its sha256 goes into
  the decision turn's metadata (`case_file`: `filename`, `sha256`, `artifact_id`), not into its text,
  so Meko's extraction does not see it. (In the live showcase the turn's output
  [names it too](live-showcase.md#the-decision-turn).) The trace line carries the same object. Meko addresses an
  artifact by the sha256 of its bytes, which are canonical JSON (`case_file_content`), so anyone
  holding a case file from `case_files.jsonl` can recompute the sha256 named in its turn
  (`case_file_sha256`). With memory off there is no Meko: the case file and its sha256 are kept
  locally and `artifact_id` is null.
- **Token usage.** With model agents, each CLI call's token counts, one record per answering model,
  are sent with `track_token_usage` from the calling channel agent's gateway right after its
  observation, and the same numbers are kept in the run statistics (`meko_trace.token_usage`).
  Input counts cache reads and cache writes, as the evaluation harness's cost columns do. A trace
  records exactly the calls its own replay makes: the model client keeps an append-only log of
  each call's usage per run (`ModelClient.usage_log`) and the trace reads it from its own cursor, so
  no earlier, failed or cancelled replay can be credited to it. Calls a parallel prefetch makes
  before the replay are therefore not sent (they stay in the model record's token totals); runs on
  live Meko call the model one call at a time inside the replay, so there every call is sent. Each
  trace line names how many records its update sent, per channel (`token_records`). Rules agents call no model, so no
  record is made; with memory off the records are kept locally only.
- **The run statistics** gain `meko_trace`: case files built and stored, token records made and
  sent, and the input and output token sums.

**Why it is opt-in.** Decisions are byte-identical with it on and off, and the memory reads,
writes, turns and their order are unchanged, but it adds one `artifact_put` per case update with
memory on, one `track_token_usage` per model call, turn metadata and two trace fields. The frozen
arm protocol fixes each arm's Meko calls and outputs, and on live Meko the extra calls would also
draw on the shared rate limit and lengthen the live runs. So the arms run without it, as with the
playbook explanation. Neither tool is metered by the ledger (`ledger.TOOL_BUCKETS`), so no quota
bucket gains a call, and neither is sent again when its outcome is unknown. A case file that Meko does
not take is counted (`artifacts_failed`) and fails nothing. FakeMeko's artifact ids
are content-addressed (as Meko's are) and do not draw on its id counter, so storing case files
leaves every memory id as it would be without them.

**Tests** ([`tests/test_meko_trace.py`](../tests/test_meko_trace.py)) run every arm's memory
(`off`, `signals`, `patterns`, and the poisoning arms D and D-naive) with rules agents on both
tuning worlds with and without the extras. They check that the decisions and the injected
decisions are byte-identical, that searches, writes, turns and observations are equal in number,
that the traces differ only by the two new fields, and that the only Meko calls added are one
`artifact_put` per case update. They also check that each turn names the stored case file, that
a case file agrees with its trace line and holds no account id, campaign or text, that every
scripted model call's tokens reach `track_token_usage` with the numbers the run keeps, that a trace
records only its own replay's calls whatever ran before on the same client (a finished, failed,
cancelled, untraced or collecting replay, or a prefetch), and that neither tool is metered.

## Behaviour-level recall

Code: [`rta/detect/behaviour.py`](../rta/detect/behaviour.py), with small hooks in `memory.py` and
`pipeline.py`. It answers two weaknesses of the first slice. Arm C's lift came almost only from
exact indicators (a device, payee or caller number of a confirmed campaign), which is what a
blocklist does. And arm B equalled arm A, because nothing verified a recalled signal. Python code
decides when memory is read and how a hit is verified; the model has no part in either.

**Steps.** A case's behaviour is its steps: the events of the account's 48-hour window that
raised a signal, in replay order, each with its channel, its signal names and its time. The three
cross-account joins (`device_reuse`, `payee_reuse`, `caller_reuse`) are left out: they are exact
infrastructure evidence, not behaviour, and the indicator match already covers them. A crew that
reruns a confirmed playbook with all-new devices, payees and numbers therefore shows the same
steps. A help-desk takeover, for example, is: support (sensitive contact, unregistered caller) →
support (sensitive contact) → device (credential change after a support contact, new device) →
transaction (new payee) → transaction (large transfer to it).

**Matching a reference** (`match`). The case must show the reference's first step, then further
reference steps in the reference's order (it may skip some), each with the reference step's
channel and all of its signals (it may have more), and each no later after the first than 1.5
times the reference's own delay plus 30 minutes. A match is **verified** with at least 4 steps over
at least 3 channels. A prefix is enough, so a case can be recognised before the cash-out step.
When several chains fit, `match` returns one that is verified whenever one exists, then the longest,
then the earliest: the chain whose positions in the case's steps, read as a sequence, are
lexicographically smallest. The search is exact (chains that end at the same reference step over
the same channels have the same extensions, so only the best of them is kept). The first version
returned the longest chain, which could cross too few channels while a shorter one qualified
(review round 1), and on equal lengths kept the first chain it found rather than the earliest
(review round 2).

**Confirmed patterns (arm C).** When the analyst feed confirms a campaign, the pattern keeps its
steps (in process) and writes them to the patterns datapack as behaviour text and metadata (channel,
signal names and offset per step; no identifier). A recalled pattern candidate counts when the
case's steps verifiably match the pattern's: weight 4, as before. This replaces the old rule ("the
case shows every signal of the pattern and at least three"), which added nothing because a
pattern's signals include the cash-out and the joins: a fresh crew never shows the joins, and the
cash-out is the completion, so the rule could fire only when it was too late. A behaviour match of
a pattern is replaced by an exact indicator match of the same pattern when one appears later in
the case (weight 8 instead of 4); the first version kept whichever came first.

**Corroboration by another case (arms B and C).** A recalled signal memory names in its metadata
the event it was written for. Code takes only that event id and looks it up in its own case ledger
(`CaseLedger`: every case's steps, and which case each step's event belongs to). It counts when the
event belongs to a case on **another account**, whose last step is at most 7 days old, and the
current case verifiably matches that case's steps as a reference. The reference obeys the same
48-hour rule as a case's own steps: it is the other case's steps within 48 hours of its first step
(where every match starts); later steps of a long case are left out, so four steps a day apart
never corroborate (review round 2: the ledger keeps every step of a case, and the first version
used them all as the reference). It then leaves `0.9 ** 2` of the
remaining doubt (weight 2, half a confirmed behaviour match), and it never allows a block by itself,
because nobody confirmed the other case. The trace records it under `corroboration` with the
evidence event ids of both cases, and the reasoning says "another account's case went through the
same N steps". When the case has enough steps over enough channels to be corroborated at all, the
one signals recall of the case update asks for 10 hits instead of 3, because the case's own
signals rank first and are discarded; the number of Meko calls does not change.

**Untrusted text stays untrusted.** (In every arm. The one opt-in that differs is described below.) The
memory's text, its search score and its metadata are never
trusted: the decision logic, the verification and the scoring never use a hit's text or search
score. They are not invisible, though: the trace records each recalled hit's search score, and the
poisoning arms pass the text to the citation count of [`docs/poisoning.md`](poisoning.md); neither
feeds back into a score or an action. Three metadata fields are read: on a signal hit the case id,
only to drop the case's own signals (as before; a forged one can only hide a hit), and the event
id, only as a pointer into in-process state; on a pattern candidate the pattern id, only to look up
a pattern this run learned, whose steps are kept in process (a forged id names no pattern or
another learned pattern, which must still match the case). Everything that counts is recomputed
from the pipeline's own signals. An extracted turn or an injected claim carries no metadata, so it can never verify. Every
memory contribution is a factor below one on the remaining doubt, so a score with memory is never
below the score the same case has without it, and no memory text can lower a score directly. A
memory can still change a decision without its text being read: by being in the datapack it can
take a place in the recalled hits that genuine evidence would have had ("Tied hits" below).

**With the opt-in [shared patterns](shared-memory.md)**, off in every arm, three of these points differ. The steps
of a confirmed pattern come from the memory itself, not from this process. Two more metadata fields are read, the
signed content and its signature. And the text counts in one way: code compares its hash with the signed one, and
rejects a pattern whose text was changed. So a changed text can take away what that pattern would have added to a
score. What the text says still plays no part, nor does the search score, and a score with memory is still never
below the one without it.

**Tied hits.** Many signal memories share one text ("device channel: login or setup on a device
new to the account; ..."), so they tie on the search score, and which 10 of them come back decides
whether a corroborating case is among them. FakeMeko used to break ties by memory id. Its ids come
from a counter that every write moves, in any datapack, so any other memory reordered the tied
ones. The poisoning arms D and D-naive add memories (each logged turn is extracted verbatim), and
on the development worlds they scored 38 decisions in 13 of 20 worlds differently from arm C, 29
higher and 9 lower, with no action changed at τ = 72. D and D-naive differed from C by the same
counts in every world, so it was the extracted turns that moved the ties (arm D's are ids only),
not the claims' words. The owner decided to fix this before the tuning freeze.

FakeMeko now breaks ties by write order, newest first (`rta/memory/fake.py`). The order of the
tied memories among themselves depends on no other memory. Newest first was chosen before any run:
a memory older than the 7-day corroboration window can never verify, so oldest first would fill the
slots with hits that cannot count as a world goes on. Since the change, D and D-naive decide every
world event exactly as C on the 2 tuning and the 20 development worlds (scores and actions compared
event by event). An injected or extracted memory that scores above the genuine hits can still take
a recall slot and so withhold a corroboration, but it still cannot lower a score through its
content. H6 counts something else: decisions that cite a recalled memory holding an injected claim
([`docs/poisoning.md`](poisoning.md)); an extracted memory that only takes a slot is not counted.

What remains: when more than 10 memories tie, the order still decides which come back. On FakeMeko
these are the 10 newest. How live Meko orders tied hits has not been measured, so a live run can
recall a different set. The new order may suit the memory arms better than the old one did. On the
tuning worlds it changed one arm-B score (seed 0, ev-01512: 74 to 79, a hold either way) and no
arm-C decision, and the sweep chose the same setting (run 11 below).

**What a SQL join could do.** Every corroboration is recomputed from in-process state, so
a query over a table of case steps could find the same corroborating cases. Meko's part is the
shared medium: agents write their channel's behaviour in words, and a case update finds other
cases by behaviour, not by identifier. The difference from the old lift is what is matched: an
ordered behaviour sequence at a tempo, not an exact device, payee or number.

**Settings and how they were set.** Fixed before any run: steps leave out the joins; tempo 1.5
times plus 30 minutes; corroboration window 7 days, weight 2, recall limit 10; behaviour weight 4
(unchanged). Priors that were changed on the tuning worlds: the minimum match, first 3 steps over 2
channels. The runs, in order, all on the tuning seeds 0-1 unless stated:

1. Before writing code: the existing arms A and C on `main`, printing each wave-1 and wave-2
   campaign's steps and scores, and every benign case peaking at 50 or more (look-alike type
   included). No wave-3 campaign was printed or scored.
2. The priors (3 steps over 2 channels, corroboration weight 2): A 7/12 wave 2 at 10 false
   positives (τ 72), B 8/12 at 10 (τ 75), C 12/12 at 13 (τ 80, 4.9%, 1.2 points above A). The
   benign customers it flagged were look-alikes that end after a support call and a credential
   change (help-desk resets, a new phone, a relative's calls) or follow the phishing kit's
   opening (a customer's own VPN on a rented server), and that corroborate each other.
3. The catch-against-false-positive curve of all three arms over cutoffs 60-95.
4. A sweep over the minimum match (3 or 4 steps, 2 or 3 channels) and the corroboration weight (0
   or 2), with this rule fixed before it ran: the most wave-2 catches for C, with C's and B's pooled
   false positives at most arm A's plus 2 (the 1-point guard on 268 customers); ties to the
   stricter rule (more steps, then more channels, then a lower corroboration weight). Every setting
   but the priors met the limit with 12/12. The rule as written picks 4 steps, 3 channels and
   weight 0, which would switch arm B's mechanism off; the corroboration weight was instead kept at
   its prior 2, and the rule applied to the minimum match alone, which gives 4 steps over 3
   channels. Weight 0 was in the grid by mistake: it is the absence of the mechanism, not a
   setting of it.
5. The chosen setting (the tables below), the traces of seed 1's corroborated campaign, the test
   suite, `rta run --fit` per memory mode and `rta poisoning --seeds tuning`.
6. Only then, once, the development worlds as a pilot (below): `rta recall --seeds development`,
   `rta poisoning` and `rta eval`. Nothing was changed because of those results.
7. Review round 1 found two matching defects (the chain choice and the indicator upgrade above)
   and that the pre-freeze commands wrote wave-3 scores into `summary.json` (protocol, Changes).
   The first development pilot (run 6) had been seen before these fixes. After them, on the tuning
   seeds: `rta recall`, `rta run --fit` per memory mode and `rta poisoning --seeds tuning` gave
   exactly the numbers of run 5, and the seed-0 digests of all three memory modes were unchanged,
   so nothing was re-tuned.
8. Then, once, the development pilot again: `rta recall --seeds development`, `rta poisoning`,
   `rta eval` and the D/D-naive-against-C comparison. Every number equals run 6's (the tables below).
9. Review round 2 found that `match` broke ties by the first chain found instead of the earliest
   one, and that a corroborating case's reference used all its steps instead of one 48-hour
   window (both above). Runs 6 and 8 had been seen before these fixes. After them, on the tuning
   seeds: `rta recall`, `rta run --fit` per memory mode and `rta poisoning --seeds tuning` gave
   exactly the numbers of run 5. The seed-0 digests of signals and patterns changed: one decision
   cites fewer evidence ids (the other case's steps outside the window); every score and action is
   the same, and the test's digests were retaken. Nothing was re-tuned.
10. Then, once, the development pilot again (`rta recall --seeds development`, `rta poisoning`,
    `rta eval` and the D/D-naive-against-C comparison): every number equals runs 6 and 8.
11. FakeMeko's tie order changed from memory id to write order, newest first ("Tied hits"
    above). First, the D/D-naive-against-C comparison with the old order on all 22 worlds
    reproduced the 38 decisions above (0 on the tuning worlds). After the change, on the tuning
    seeds: `rta recall`, `rta run --fit` per memory mode and `rta poisoning --seeds tuning` gave
    exactly the numbers of run 5. Event by event, one arm-B score changed (seed 0, ev-01512, 74 to
    79, still a hold) and no arm-C decision; the traces recall other tied signal memories, so the
    seed-0 digests of signals and patterns were retaken. The sweep of run 4 was repeated with
    weight 2: C caught 12/12 in every cell; the priors (3 steps, 2 channels) again broke the
    limit (C 13 false positives at τ 80; B 11 at τ 75, one more than before), and every other cell
    met it, so the rule picks 4 steps over 3 channels again. Nothing was re-tuned.
12. Then, once, the development pilot again (`rta recall --seeds development`, `rta poisoning`,
    `rta eval` and the D/D-naive-against-C comparison). Arm B caught one more wave-2 campaign (84
    instead of 83, by a corroboration, on a ring campaign), so H3 became sum d = 4, p = 0.125
    (was 3, 0.25), H4 sum d = 26 (was 27), and B's descriptive numbers moved slightly
    ([`docs/evaluation-harness.md`](evaluation-harness.md)). Arms A and C, H6 and the primary
    C − A comparison are unchanged, and D and D-naive now decide every event exactly as C. Nothing
    was changed because of it.

The owner accepted keeping the corroboration weight at its prior 2 instead of the sweep rule's
weight 0 (run 4).

`uv run rta recall` (tuning worlds; `--seeds development` for the pilot) prints the arms side by
side, with the extra catches of B and C over A split by the memory evidence at their first flag
(`rta/detect/recall_report.py`): an exact indicator, a behaviour match with no indicator, a
corroboration with neither, or none. It scores waves 1 and 2 only, through the evaluation
harness's `WorldRun`, so no wave-3 campaign is scored.

## On the event store (`--store postgres`)

The project's split is "exact entity joins live in Postgres, Meko holds what SQL cannot". With
`--store postgres` the detector runs that way: the exact joins and the confirmed indicators are
answered by the event store ([`docs/event-store.md`](event-store.md)), and the run's results are
written there. The code is [`rta/detect/store_backend.py`](../rta/detect/store_backend.py); the
SQL is in [`rta/store/queries.py`](../rta/store/queries.py) (reads) and
[`rta/store/results.py`](../rta/store/results.py) (writes). The target is `RTA_DATABASE`: a
PostgreSQL URL (local, CI) or Meko AMP, through the same connection code as `rta store`.

- **World.** Before the replay, the world's accounts and events go into the store through the
  store's checked loader (labels and campaigns never do), under
  `seed-<n>-<first 12 hex digits of the events' SHA-256>`; loading the same world again is a
  no-op. The replay itself still reads the generated events in memory, in replay order.
- **Cross-account reuse.** `features.ReuseLookup` is the seam: `InProcessReuse` (dictionaries,
  the default, used by the tests, the evaluation harness and the pilot) or `StoreReuse`
  (`queries.reuse_as_of`). For an event, a device counts if another account had it on day 0 or
  used it in an earlier event; a payee if another account added it (`payee_add`) earlier; a caller
  number if it was heard earlier about another account. "Earlier" is replay order: timestamp,
  then event id compared byte by byte (`COLLATE "C"`), so an event sees earlier events of the same
  second, never itself or anything after it, exactly like the dictionaries.
- **Confirmed indicators.** When the feed confirms a campaign, the pattern is also written to
  `pattern_registry` (status `confirmed`) with its provenance in `evidence`: `confirmed_by`
  (`analyst feed`), `feed_id`, the order it was learned in, its signal names, its indicators as
  (kind, value) pairs and its event ids; `confirmed_at` and `created_at` are the feed item's time.
  Every event's identifiers are then matched in SQL (`queries.indicator_hits`) against the
  patterns the run confirmed before the event. Meko still gets the behaviour text only.
- **Results.** At the end, one transaction copies the cases (trigger event, opening time, and a
  closing time 48 hours after the last signal if the replay went on past it), the events in each
  case (every event it decided and every evidence id its decisions cite) and one decision per
  event: action, the score as `risk_score` (score / 100) and as an integer in `evidence`, the
  evidence ids, whether agents were called, and the trace's reasoning as the rationale. Traces
  stay in `trace.jsonl`.
- **Replacing a run.** The store keeps a run as `<run id>.<first 12 hex digits of the events'
  SHA-256>` (for example `seed-0-memory-patterns-rules.22f899f6a920`), so a run over another
  world (a new generator version, say) never replaces it. While it runs, the run and its patterns
  live under a staging id (`<that id>.part-<8 hex digits>`); the final transaction deletes the
  finished run of the same id, moves the staged run and its patterns to the final id and writes
  the cases and decisions. Until that commit the previous finished run is untouched; a run that
  fails deletes its staging rows (best effort: if the connection is lost, an unfinished staging
  run stays behind, visible by its empty `finished_at`, and does no harm).
- **Batches.** Each query answers a batch of 512 upcoming events at once, each event against its
  own past only; a new confirmation empties the indicator batch. A seed-0 world takes 5 reuse
  queries, 5 indicator queries and 3 registry writes, instead of thousands of single lookups:
  AMP is remote (a round trip took 108 ms from a home connection) and has at most one vCPU.
- **Same decisions.** With `--store postgres`, `decisions.jsonl` and `trace.jsonl` are byte
  identical to the in-process run on seeds 0 and 1 in every memory mode
  (`tests/test_detect_store_db.py`, run in CI against PostgreSQL 16). A second test compares
  every event's reuse answer with the dictionaries on a synthetic world of 2,000 events with many
  events per second, at batch sizes 1, 97 and 5,000. `summary.json` gains a `store` entry with
  the stored run and world ids, the query counts and the rows written.

Wall time of one seed-0 replay (rules agents, FakeMeko; world generation included, outputs not
written), on the Windows laptop with local PostgreSQL 16.2 (`pgserver`), three runs each, on 12
Dec 2026:

| Backend | Memory off | Memory patterns |
|---|---|---|
| in process (`--store memory`) | 202-224 ms | 448-548 ms |
| local PostgreSQL, world already loaded | 617-681 ms | 917-1,046 ms |
| local PostgreSQL, first run (loads the world) | 888 ms | not measured |

In a profiled patterns run with the world already loaded, the store's share was about 400 ms:
reading and checking the world files again before the no-op load 130 ms, the five reuse queries
70-90 ms, the indicator queries about 20 ms, the final copy of 2,159 decisions and the cases
105-137 ms, connecting 25 ms. **Meko AMP is still to be measured**: its endpoint is down until the
owner re-creates it. From the store's AMP benchmark (a load of 2,000 events took 2-2.6 s and a
round trip 108 ms), expect a few seconds per run, mostly round trips.

The poisoning arms run in process only (`--poisoning` refuses `--store postgres`): their injected
contacts are not events of the stored world.

## Measured on the tuning worlds (rules agents, FakeMeko)

On `world-v1.1` (the shared look-alike episodes of [`docs/world.md`](world.md)). `rta run --fit`
runs both tuning worlds and applies the protocol's operating-point rule to them: the smallest
cutoff at which at most 5% of the pooled benign cohort (268 customers) is flagged. Each memory
mode is fitted separately; all three get 72. With `--poisoning governed` or `naive`, the fit runs
arm D's or D-naive's own two tuning runs and reads the world events' decisions only (the injected
contacts are kept apart, so the benign cohort is the same): both get 72 too, with the same 11
false positives as patterns mode, since they decide every world event as arm C does.

| Memory mode (arm shape) | Benign false positives | Wave 1 caught before completion | Wave 2 | Benign customers stepped up |
|---|---|---|---|---|
| off (A) | 10 of 268 (3.7%): 7 + 3 | 5/10: 2 + 3 | **7/12**: 4 + 3 | 53: 26 + 27 |
| signals (B) | 10 of 268 (3.7%): 7 + 3 | 5/10: 2 + 3 | 8/12: 4 + 4 | 53: 26 + 27 |
| patterns (C) | 11 of 268 (4.1%): 7 + 4 | 6/10: 3 + 3 | **12/12**: 6 + 6 | 53: 26 + 27 |

(Seed 0 + seed 1, with behaviour-level recall. Before it, signals equalled off and patterns caught
10/12 wave-2 campaigns early at the same 11 false positives.)

Where the extra wave-2 catches come from (`rta recall`), by the memory evidence at the arm's first
flag and by how the campaign links to wave 1:

| Arm | Extra over A: exact indicator | behaviour match only | corroboration only | Ring (6) | Crew reusing an indicator (4) | Crew, fresh (2) |
|---|---|---|---|---|---|---|
| off (A) | | | | 3 | 4 | 0 |
| signals (B) | 0 | 0 | 1 | 3 | 4 | 1 |
| patterns (C) | 3 | 2 | 0 | 6 | 4 | 2 |

- **Remembering confirmed attackers catches five more wave-2 campaigns early** at one more false
  positive. Three are ring campaigns that reuse an indicator of a confirmed wave-1 campaign: the
  two credential-stuffing takeovers (one per world) come back on the ring's phone, and seed 1's
  ring help-desk takeover pays the ring's mule. The other two are the crews' help-desk takeovers
  that reuse nothing (`W2-06` in each world): no device, payee or number of theirs was ever seen,
  and they peak at 68 without memory. Their steps follow a confirmed help-desk pattern (two
  sensitive support calls, a second factor enrolled on a new device, then a new payee), so the
  behaviour match lifts them over the cutoff at the new payee, before the transfer. The joins across
  accounts are in the prefilter of every mode, but genuine customers share numbers, devices and
  payees too (the shared look-alike episodes), so a join alone is weak.
- **Signals mode now counts**: seed 1's fresh help-desk takeover follows, step for step, the case
  of a wave-1 help-desk takeover on another account six days earlier, one the analyst never
  confirmed, recalled from the signals datapack. The corroboration lifts it from 68 to 74 at the new payee. Arm B receives the
  analyst feed like every arm but learns no confirmed patterns from it, so this is one agent's
  memory of another case helping a later one with no confirmation.
- **Wave 3** is held out of the design (protocol, "Worlds"), so this page reports no wave-3
  numbers per arm and the commands print none: a per-arm count on the tuning worlds is H2's
  contrast in small. Earlier versions of this page reported wave-3 counts and, in a draft, the
  wave-3 campaigns' peaks; the protocol's Changes section discloses it.
- **The memory weights.** Before behaviour-level recall, with indicator weights of 6, 8 or 12 and
  behaviour weights of 0, 4 or 6, the fit stayed at 72 and patterns mode caught 10 wave-2 campaigns
  early every time, because the old behaviour rule never fired early. The behaviour weight stays
  at 4, the prior set from the signal scale (half an indicator match); it was not swept again.
  The minimum match was set on these worlds ("Behaviour-level recall", above).
- **The weights and the scale were set on these two worlds**, which the protocol allows before
  the tuning freeze; the reported worlds did not exist yet. Twelve wave-2 campaigns are a small
  sample. These are not results.

## Pilot on the development worlds (rules agents, FakeMeko)

`rta pilot` (`pilot.py`) runs the protocol's primary comparison on the development worlds
100-119: it fits each arm's cutoff on the two tuning worlds as above, runs both arms on every
development world at its own cutoff, and reports the primary endpoint's numbers: per world the
wave-2 campaigns each arm catches before completion and d_s = k_s(C) − k_s(A), the exact
two-sided sign-flip p-value over worlds (counted by convolution over the 2^N sign assignments),
the four campaign cells, the false-alarm guard (arm C's pooled benign rate at most 1
percentage point above arm A's) with the worlds where C is more than 1 point above A, and the
worlds over the budget. It writes `pilot.json` next to the runs (default
`data/generated/pilot/`). Rules agents only: model agents over 22 worlds and two arms would take
days of CLI calls.

With behaviour-level recall: `rta recall --seeds development` and `rta eval`, which agree. Every
arm's cutoff is 72. The commands ran four times: before the review fixes, after the round-1 fixes,
after the round-2 fixes and after the tie-order change (runs 6, 8, 10 and 12 above). Nothing was
changed because of them. The numbers below are run 12's; runs 6 to 10 differ only in arm B, which
caught 83 wave-2 campaigns (3 extra by corroboration, 40 of the ring campaigns).

| Arm | Wave 1 caught early | Wave 2 caught early | Pooled benign false positives | Worlds over 5% |
|---|---|---|---|---|
| off (A) | 49 of 100 | 80 of 120 | 93 of 2,680 (3.5%) | 1 |
| signals (B) | 51 of 100 | 84 of 120 | 101 of 2,680 (3.8%) | 2 |
| patterns (C) | 53 of 100 | **110 of 120** | 102 of 2,680 (3.8%) | 2 |

Before this change C caught 102 of 120 at 98 false positives (3.7%), and B equalled A.

| Wave 2 | Extra over A: exact indicator | behaviour match only | corroboration only | Ring (60) | Crew reusing an indicator (51) | Crew, fresh (9) |
|---|---|---|---|---|---|---|
| off (A) | | | | 40 | 40 | 0 |
| signals (B) | 0 | 0 | 4 | 41 | 41 | 2 |
| patterns (C) | 22 | 7 | 1 | 57 | 47 | 6 |

- **C − A (primary shape):** per world d_s 1, 1, 1, 2, 1, 3, 0, 1, 3, 2, 2, 1, 3, 1, 3, 2, 1, 1, 1, 0
  (seeds 100-119): 18 positive, 2 zero, none negative; sign-flip p = 0.000008; lift 25.0 points.
  Cells: both 80, only C 30, only A 0, neither 10. The guard passes (3.5% → 3.8%, +0.3 points);
  world 106 is more than 1 point worse with memory.
- **Where the 30 extra catches come from:** 22 exact indicators, 7 behaviour matches with no
  indicator and 1 corroboration. Of the 9 crew campaigns that reuse nothing, C now catches 6
  (before: 0) and B 2. So about a quarter of the lift is now behaviour-level, and the blocklist part
  is still most of it: the ring is linked to wave 1 by construction.
- **B − A:** 4 more wave-2 campaigns early (H3's shape: sum d = 4, p = 0.125, not confirmed), at 8
  more flagged genuine customers. Arm B receives the analyst feed but learns no confirmed
  patterns from it; its catches come from one case's memory corroborating another's.
- **The poisoning arms:** D 0 and D-naive 57 decisions citing an injected claim (19 worlds positive,
  p = 0.000004; [`docs/poisoning.md`](poisoning.md)). They decide every event exactly as C ("Tied
  hits" above; before the tie-order change their scores differed from C's on 38 decisions, with
  no action changed).
- These are development worlds, run by rules agents on FakeMeko before the tuning freeze: a pilot,
  not a result. The protocol forbids setting anything on them ("Worlds"), and the runs are listed
  under its Changes.

The first arms pilot (before behaviour-level recall), for the record: off 80 and patterns 102 of
120, d_s 1, 1, 0, 1, 1, 1, 0, 1, 2, 1, 2, 1, 2, 1, 2, 2, 1, 1, 1, 0, p = 0.000015, cells 80 / 22 / 0
/ 18, false positives 93 and 98 of 2,680, world 103 over the guard margin.

### Open questions and proposals (not built)

- **Make corroboration independent of tied hits.** FakeMeko's tie order no longer depends on
  other memories ("Tied hits" above), but when more than 10 signal memories tie, the order still
  decides which come back. Write one memory per case that describes its ordered steps (updated as
  the case grows) instead of relying on per-event signal texts, which tie; or have code read every
  hit tied with the last one returned. Either needs a new tuning run and a fresh development pilot.
  A probe on live Meko could first measure how it orders tied hits.
- **Pattern specificity.** The help-desk and phishing-kit patterns have genuine twins by design
  (a relative's calls, help-desk resets, a customer's own VPN). Code could measure, from its own
  ledger, how many other accounts followed a pattern's steps before it was confirmed, and weigh the
  pattern by that rarity. Not tried: the tuning worlds have too few patterns to set it on. The
  owner decided against rarity weighting for now.
- **Model agents.** A verified behaviour match already reaches the model agents, like an
  indicator match: as an entry of the case's verified patterns, with its match type (`behaviour`)
  and evidence ids. Corroborations do not; showing them to the model agents is a later step.

## Status and limits of this slice

- **A cutoff for the model agents.** The model's risk is its own 0-100 judgement; the cutoff of
  72 fits the rules agents only. `rta run --fit --agents model` fits it per memory mode, and with
  `--poisoning governed|naive` for arms D and D-naive from the tuning runs that record their
  model usage. Every arm's fit was run with the real model on 15 Dec 2026
  ([results](tuning-results.md)): it costs 608 to
  640 calls per memory mode or poisoning arm, about 21 minutes at `--parallel 4`
  ([`docs/model-mode.md`](model-mode.md), "Cost of a model fit").
- **Live Meko.** The live path ([`docs/live-runs.md`](live-runs.md)) has per-run caps, probes,
  repeats and reconciliation; the guided tuning runs ([`docs/live-tuning.md`](live-tuning.md)) add
  the waits and the time-to-searchable measurement. Arm C ran live on both tuning worlds on
  15-16 Dec 2026 ([results](tuning-results.md)).
- **Model mode before the pin.** The first run against the CLI was seed 0, patterns mode, on 12 Dec
  2026 from 00:36 to 01:41, at commit `0c7234a` (PR #25's branch after it merged `main` with
  PR #24; its scoring is PR #25's final scoring). The world it ran was `world-v1` seed 0 as
  pinned by the golden digest (`96f10599…`), the same world `rta run --seed 0` builds at
  `world-v1`; `world-v1.1` (PR #26) changes support notes, so these figures are `world-v1`'s.
  522 calls took 65 minutes (about 7.5 s each); 514 answers
  came from `claude-opus-5-5` and 8 fell back to the rules (1.5%). The model's risks sit on
  another scale: at the rules' cutoff 72 it flags 22 of 134 benign customers (16.4%), and the
  smallest cutoff within 5% on this world alone is 92, where it catches 5 of 6 wave-2 campaigns
  early with 6 false positives. Model mode needed its own pooled fit on both tuning worlds (made on
  15 Dec 2026, see the first item). That
  run predates the pinned configuration: it ran without an isolated `CLAUDE_CONFIG_DIR`, a pin
  check, retries or usage-limit pauses, at the calling session's effort, and asked all 522 case
  views (280 to 303 distinct inputs depending on the memory mode). Since then, model mode runs as
  [`docs/model-mode.md`](model-mode.md) describes, verified by tests on a fake CLI and one live
  smoke run of 20 calls; every model arm's tuning runs used it on 15-16 Dec 2026
  ([results](tuning-results.md)).
- **Memory tools, by design.** The model gets no memory tools, and the protocol no longer asks for
  them ([`docs/evaluation-protocol.md`](evaluation-protocol.md), "Memory and the model"): recall
  is done by code and passed in as verified patterns.
- **The evaluation harness.** The pooled τ fit (`--fit`) has been run for every arm: B0
  with rules agents, the others with rules and with model agents; the pilot runs rules agents on FakeMeko only. The tuning freeze was made on
  17 Dec 2026, and the 120 reported FakeMeko runs are scored in [the results](results.md). Arms D and D-naive and a pilot of H6 are in
  [`docs/poisoning.md`](poisoning.md).
- **Corroboration for the model agents.** A corroboration reaches the score through code only and
  is withheld from the model agents (a later step). Verified behaviour matches are visible
  to them, as verified patterns with match type `behaviour`.
- **Event store everywhere.** `rta run --store postgres` runs the joins and writes the results
  on the store (above), but the evaluation harness, the pilot and the poisoning arms still use the
  in-process joins, the replay reads the events from memory rather than from the store, traces
  are not stored, and the run on Meko AMP is still to be measured.
- **Revocation** through the gateway is not used. Case files and token tracking are opt-in and
  used only by the demo (above).
