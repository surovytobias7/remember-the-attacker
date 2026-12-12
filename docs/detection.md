# Detection slice: `rta run`

`rta run` takes one tuning world from events to explained decisions. It is the first thin path
through the whole detector, so later pieces (the evaluation harness, the UI, model prompts, the
poisoning arm) have something to plug into. It is rough on purpose; its numbers are below, as
measured.

```
uv run rta run --seed 0 --memory off        # arm A's shape: no memory, no Meko call
uv run rta run --seed 0 --memory signals    # arm B's shape: shared channel signals
uv run rta run --seed 0 --memory patterns   # arm C's shape: signals plus confirmed patterns (default)
uv run rta run --seed 0 --agents model      # channel agents through the local Claude Code CLI (docs/model-mode.md)
uv run rta run --memory off --fit           # both tuning worlds, then the pooled 5% cutoff
uv run rta pilot                            # arms off and patterns on development worlds 100-119
uv run rta run --seed 0 --poisoning naive   # poisoning arm D-naive (governed = arm D), docs/poisoning.md
```

`rta run` accepts the tuning seeds 0 and 1; the pilot also runs the development seeds 100-119.
No run accepts the reported seeds 2-21, which must not exist before the tuning freeze. Memory
runs on FakeMeko only for now: the command refuses any other `RTA_MEKO_MODE`, so it never spends
Meko quota. Output goes to
`data/generated/runs/seed-<n>-memory-<mode>-<agents>/` (ignored by git): the generated world,
`decisions.jsonl`, `trace.jsonl` and `summary.json`.

## Pipeline

Code is in [`rta/detect/`](../rta/detect/).

1. **Replay.** The world is generated, and the detector gets its accounts and events, exactly as
   they would be read back from `accounts.jsonl` and `events.jsonl`, and replays the events
   through the existing replayer and bus (`rta/replay.py`), in timestamp and event-id order.
   `replay_world` does this in memory and writes no output (the evaluation harness uses it;
   model agents cache only their answers, [`docs/model-mode.md`](model-mode.md));
   `run_world` then writes the world, the decisions, the traces and a scored summary (model
   agents: `run_world_model`, which writes no world and scores only the shown waves 1 and 2).
2. **Analyst feed** (`feed.py`). At each confirmed wave-1 campaign's `confirmed_at`, the arm gets
   that campaign's event ids, as the protocol's "What each arm sees" defines. Only an opaque feed id,
   the time and the event ids leave the module; the playbook, victim, completion and indicators do
   not. A feed item is delivered before the first event later than its `confirmed_at`.
3. **Features and prefilter** (`features.py`). Account-local signals (new device, password-only
   login on a new device, failed-login burst, push burst, session continued on another
   fingerprint, credential change, credential change within 72 hours of a sensitive support
   contact, contact change, support call from an unregistered number, new payee, large transfer to
   a payee added in the last 7 days, limit change, hosting network, abroad) and cross-account reuse
   of a device, a payee or a caller number. Exact lookups are dictionaries in process, never Meko.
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
     pauses until the window resets. A call whose retries ran out falls back to the rules
     observation, marked `rules-fallback` in the trace, or with `--no-fallback` fails the run.
     The same input in the same run is asked once, answers are cached so a stopped run resumes,
     and `--parallel` asks a run's inputs concurrently without changing a decision. An agent with
     no signal in its channel makes no call. The model sees safe event fields only: no account,
     session, device, IP, payee or caller identifiers and no support transcript.
5. **Shared memory** (`memory.py`), through the Meko gateway only. Off: nothing. Signals: every
   case update whose event raised a signal writes one signal for that channel (behaviour text,
   case id, channel, event id, signal names; key `case:channel:event`), and recalls similar
   signals (`recall_behavior`); recalled signals are listed in the trace but change no score,
   since nothing verifies them. Patterns: also, when the feed confirms a campaign, code builds a
   pattern from its events: the signal names go to the patterns datapack as behaviour text, the
   indicators (devices new to the account, payees, caller numbers, hosting IPs) stay in process.
   Each case update recalls candidates (`recall_pattern_candidates`); a candidate counts only if
   code verifies it: its pattern id is one this run learned, and the case shows every signal of
   the pattern and at least three. Search scores play no part. Exact indicator matches are
   checked in process on every event.
6. **Decision** (`pipeline.py`). Case score: channels and confirmed patterns combine noisy-OR
   style. Each channel leaves `100 - risk` percent of the remaining doubt, a verified indicator
   match leaves `0.9 ** 8` of it (weight 8, about 2.7 of the strongest signals, which weigh 3)
   and a verified behaviour match `0.9 ** 4` (the strongest match counts); the score is what is left over, rounded down.
   Several moderate channels add up, and a score reaches 100 only when a channel is certain.
   **Guard**: without a confirmed-pattern match or two independent channels (risk of at least 30
   each), a score at or above the cutoff becomes a hold, never a block. The guard never lowers a
   score (the first slice capped such scores at 59, which hid them from every cutoff above it).
   Action policy: a score at or above the cutoff (default 72, the pooled fit below) is a hold or
   block; below it, an open case with a score of 50 or more steps up; otherwise allow. Outside a
   case an event scores at most 29. Events without new signals
   in an open case carry the case's standing score. Every decision cites evidence event ids.
7. **Trace and turn.** Each case update writes a trace line: score, action, guard (independent
   channels, pattern matches with evidence), the four observations, reasoning, evidence ids,
   memories used (with verification verdicts) and memories written. With memory on, it is also
   logged as one conversation turn through the gateway. The turn's input holds ids and signal
   names only, and its reasoning is built by code from signal phrases; no transcript or account id
   reaches Meko's extraction (a test checks every FakeMeko call of a seed-0 run). The one exception
   is the poisoning arm D-naive, which logs raw support transcripts on purpose to measure the
   attack ([`docs/poisoning.md`](poisoning.md)).

## Output format

`decisions.jsonl` has one line per event, as "Decisions and flags" in the
[evaluation protocol](evaluation-protocol.md) asks: `event_id`, `ts`, `account_id`, integer
`score` 0-100, `action` (`allow`, `step_up`, `hold`, `block`), `case_id`, `agent_called`,
`evidence_ids`. A flag is a hold or block. The state (cases, memory writes, recalls, turns)
never sees the cutoff, a flag or an action; a test runs seed 0 at cutoffs 20 and 90 and checks
that every score and trace other than the action is identical, so one replay serves every cutoff.
`summary.json` scores the run against the labels after it ends (`score.py`, reusing the oracle
check's scoring); nothing in the pipeline reads `labels.jsonl` or the rest of `campaigns.json`.

## Measured on the tuning worlds (rules agents, FakeMeko)

On `world-v1` (the shared look-alike episodes of [`docs/world.md`](world.md)). `rta run --fit`
runs both tuning worlds and applies the protocol's operating-point rule to them: the smallest
cutoff at which at most 5% of the pooled benign cohort (268 customers) is flagged. Each memory
mode is fitted separately; all three get 72.

| Memory mode (arm shape) | Benign false positives | Wave 1 caught before completion | Wave 2 | Benign customers stepped up |
|---|---|---|---|---|
| off (A) | 10 of 268 (3.7%): 7 + 3 | 5/10: 2 + 3 | **7/12**: 4 + 3 | 53: 26 + 27 |
| signals (B) | 10 of 268 (3.7%): 7 + 3 | 5/10: 2 + 3 | 7/12: 4 + 3 | 53: 26 + 27 |
| patterns (C) | 11 of 268 (4.1%): 7 + 4 | 6/10: 3 + 3 | **10/12**: 5 + 5 | 53: 26 + 27 |

(Seed 0 + seed 1.)

- **Remembering confirmed attackers catches three more wave-2 campaigns early** at one more
  false positive. All three are ring campaigns that reuse an indicator of a confirmed wave-1
  campaign: the two credential-stuffing takeovers (one per world) come back on the ring's phone,
  and seed 1's help-desk takeover pays the ring's mule. Without memory they peak at 68, 68 and
  71 before completion, just under the cutoff; the verified indicator match lifts them to 86, 86
  and 87.
  The joins across accounts are in the prefilter of every mode, but genuine customers share
  numbers, devices and payees too (the shared look-alike episodes), so a join alone is weak.
- **Signals mode changes nothing**: recalled signals are listed in the trace, but nothing
  verifies them, so they never change a score.
- **Wave 3** is held out of the design (protocol, "Worlds"), so this page reports no wave-3
  numbers per arm and the commands print none: a per-arm count on the tuning worlds is H2's
  contrast in small. Earlier versions of this page reported wave-3 counts and, in a draft, the
  wave-3 campaigns' peaks; the protocol's Changes section discloses it.
- **The memory weights barely matter here.** With indicator weights of 6, 8 or 12 and behaviour
  weights of 0, 4 or 6, the fit stays at 72 and patterns mode catches 10 wave-2 campaigns early
  every time; a behaviour weight above 0 adds one false positive on seed 1. The behaviour weight
  stays at 4, the prior set from the signal scale before the sweep (half an indicator match); the
  tuning worlds neither need it nor change their catches with it.
- **The weights and the scale were set on these two worlds**, which the protocol allows before
  the tuning freeze; the reported worlds do not exist yet. Twelve wave-2 campaigns are a small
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

Off against patterns, both at the fitted cutoff 72:

| | Wave 2 caught before completion | Pooled benign false positives | Worlds over 5% |
|---|---|---|---|
| off (A) | 80 of 120 | 93 of 2,680 (3.5%) | 1 |
| patterns (C) | **102 of 120** | 98 of 2,680 (3.7%) | 2 |

- Per world d_s: 1, 1, 0, 1, 1, 1, 0, 1, 2, 1, 2, 1, 2, 1, 2, 2, 1, 1, 1, 0 (seeds 100-119):
  17 positive, 3 zero, none negative. Sign-flip p = 0.000015 (2 of 2^17 assignments of the
  nonzero differences are as extreme). The lift is 18.3 percentage points.
- Cells: both 80, only patterns 22, only off 0, neither 18. Memory never lost a campaign that
  the arm without it caught.
- The guard passes: 0.2 percentage points more benign false positives pooled. One world is more
  than 1 point worse with memory (seed 103: 6 → 8 of 134, +1.5 points); the report lists such
  worlds, as the protocol asks.
- The tuning-world result (7 → 10 of 12) holds on twenty worlds the memory weights were not set
  on. (The rules' priors and the generator were checked on these seeds earlier, in
  [`docs/world.md`](world.md).) These are still development worlds, run by rules agents on
  FakeMeko before the tuning freeze, so this is a pilot, not a result. Nothing was changed
  because of it, and the protocol forbids it ("Worlds"; the run is listed under its Changes).

## What this slice does not do yet

- **A cutoff for the model agents.** The model's risk is its own 0-100 judgement; the cutoff of
  72 fits the rules agents only. `rta run --fit --agents model --no-fallback` fits it per memory
  mode and is tested end to end on a fake CLI, but has not been run live: it costs 608 to 637
  calls per memory mode, about 21 minutes at `--parallel 4` ([`docs/model-mode.md`](model-mode.md),
  "Cost of a model fit").
- **Live Meko.** FakeMeko only; no per-run quota cap, probe searches, settle time or retry
  schedule from the protocol.
- **Model mode for real.** It has run once against the CLI: seed 0, patterns mode, on 12 Dec
  2026 from 00:36 to 01:41, at commit `0c7234a` (PR #25's branch after it merged `main` with
  PR #24; its scoring is PR #25's final scoring). The world it ran was `world-v1` seed 0 as
  pinned by the golden digest (`96f10599…`), the same world `rta run --seed 0` builds at
  `world-v1`; `world-v1.1` (PR #26) changes support notes, so these figures are `world-v1`'s.
  522 calls took 65 minutes (about 7.5 s each); 514 answers
  came from `claude-opus-5-5` and 8 fell back to the rules (1.5%). The model's risks sit on
  another scale: at the rules' cutoff 72 it flags 22 of 134 benign customers (16.4%), and the
  smallest cutoff within 5% on this world alone is 92, where it catches 5 of 6 wave-2 campaigns
  early with 6 false positives. Model mode needs its own pooled fit on both tuning worlds. That
  run predates the pinned configuration: it ran without an isolated `CLAUDE_CONFIG_DIR`, a pin
  check, retries or usage-limit pauses, at the calling session's effort, and asked all 522 case
  views (280 to 303 distinct inputs depending on the memory mode). Since then, model mode runs as
  [`docs/model-mode.md`](model-mode.md) describes, verified by tests on a fake CLI and one live
  smoke run of 20 calls; no world has been run in it yet.
- **Memory tools, by design.** The model gets no memory tools, and the protocol no longer asks for
  them ([`docs/evaluation-protocol.md`](evaluation-protocol.md), "Memory and the model"): recall
  is done by code and passed in as verified patterns.
- **The evaluation harness.** The pooled τ fit (`--fit`) has been run with rules agents only
  (`--agents model` is tested on a fake CLI, not run live), and the pilot runs rules agents on FakeMeko only; no
  arm B0, no H2-H5, no live runs, no frozen tuning. Arms D and D-naive and a pilot of H6 are in
  [`docs/poisoning.md`](poisoning.md).
- **Signals mode influence.** Recalled signals never change a score; arm B's use of them is open.
- **Event store.** Exact lookups are in process, not SQL against `rta/store`.
- **Revocation, case files and token tracking** through the gateway are not used.
