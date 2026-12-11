# Detection slice: `rta run`

`rta run` takes one tuning world from events to explained decisions. It is the first thin path
through the whole detector, so later pieces (the evaluation harness, the UI, model prompts, the
poisoning arm) have something to plug into. It is rough on purpose; its numbers are below, as
measured.

```
uv run rta run --seed 0 --memory off        # arm A's shape: no memory, no Meko call
uv run rta run --seed 0 --memory signals    # arm B's shape: shared channel signals
uv run rta run --seed 0 --memory patterns   # arm C's shape: signals plus confirmed patterns (default)
uv run rta run --seed 0 --agents model      # channel agents through the local Claude Code CLI
```

Only the tuning seeds 0 and 1 are accepted. Memory runs on FakeMeko only for now: the command
refuses any other `RTA_MEKO_MODE`, so it never spends Meko quota. Output goes to
`data/generated/runs/seed-<n>-memory-<mode>-<agents>/` (ignored by git): the generated world,
`decisions.jsonl`, `trace.jsonl` and `summary.json`.

## Pipeline

Code is in [`rta/detect/`](../rta/detect/).

1. **Replay.** The world is generated and written, then the detector reads `accounts.jsonl` and
   `events.jsonl` from disk and replays the events through the existing replayer and bus
   (`rta/replay.py`), in timestamp and event-id order.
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
   - *rules* mode: risk is 15 per weight point of the channel's distinct signals in the window.
   - *model* mode: Claude Opus (`claude-opus-5-5`, full id) through `claude -p --json-schema`,
     with `--tools ""`, `--strict-mcp-config`, no session persistence, from an empty temporary
     directory. The answer is validated (schema, evidence ids that exist in the case, known
     signal names, the answering model is the pinned one; the CLI's small extra Haiku call is
     ignored by taking the model with most output tokens). A failed or invalid answer falls back
     to the rules observation and is marked `rules-fallback` in the trace. An agent with no signal
     in its channel makes no call. The model sees safe event fields only: no account, session,
     device, IP, payee or caller identifiers and no support transcript.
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
6. **Decision** (`pipeline.py`). Case score: the highest channel risk plus half of the others,
   plus 30 for an indicator match or 20 for a verified behaviour match, capped at 100. **Guard**:
   without a confirmed-pattern match or two independent channels (risk of at least 30 each) the
   score is capped at 59, and a score at or above the cutoff becomes a hold, never a block. Action
   policy: a score at or above the cutoff (default 60, provisional) is a hold or block; below it,
   an open case with a score of 30 or more steps up; otherwise allow. Events without new signals
   in an open case carry the case's standing score. Every decision cites evidence event ids.
7. **Trace and turn.** Each case update writes a trace line: score, action, guard (independent
   channels, pattern matches with evidence), the four observations, reasoning, evidence ids,
   memories used (with verification verdicts) and memories written. With memory on, it is also
   logged as one conversation turn through the gateway. The turn's input holds ids and signal
   names only, and its reasoning is built by code from signal phrases; no transcript or account id
   reaches Meko's extraction (a test checks every FakeMeko call of a seed-0 run).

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

On `world-v1` (the shared look-alike episodes of [`docs/world.md`](world.md)). At the provisional
cutoff 60, identical for all three memory modes on each world:

| Seed | Wave 1 caught before completion | Wave 2 | Wave 3 | Benign false positives | Benign customers stepped up |
|---|---|---|---|---|---|
| 0 | 5/5 | 6/6 | 4/5 | 37 of 134 (27.6%) | 33 |
| 1 | 4/5 | 6/6 | 5/5 | 37 of 134 (27.6%) | 34 |

- **Memory changes nothing here.** With patterns on, 11 event scores on seed 0 and 5 on seed 1
  rise (blocks 263 → 272 and 276 → 281), but no campaign outcome or false positive changes. Seed
  0 has 49 case updates with an indicator match (51 matches in all) and 19 with a verified
  behaviour match.
- **The false-positive rate is far over the protocol's 5%,** and no cutoff fixes it: scores
  saturate (117 of seed 0's 226 case updates score 100 with patterns on, 107 with memory off or
  signals only), so even the cutoff 100 flags 21 benign
  customers on seed 0. The smallest cutoff within 5% on either world is 101, which never flags.
  Since rules alone already flag every wave-2 campaign early at 60, there is nothing left for
  memory to add at that cutoff, and nothing it can add above 100.
- These are not results: one world each, and the thresholds and weights were set before these
  runs and were not tuned to them.

## What this slice does not do yet

- **Calibrated scores.** The score scale saturates and cannot reach the 5% budget; the channel
  risk, combination and guard cap need redesigning on the tuning worlds before any cutoff fit.
- **Live Meko.** FakeMeko only; no per-run quota cap, probe searches, settle time or retry
  schedule from the protocol.
- **Model mode for real.** It is wired and tested with a scripted runner; it has never been run
  against the CLI. There is no isolated `CLAUDE_CONFIG_DIR`, no CLI version or prompt hash check,
  no usage-limit pause, and a fallback does not fail the run. Seed 0 would need 522 model calls (agents
  with a signal in their channel), about 78 minutes at the 9 s per call measured in research.
- **The memory tools of the protocol.** The model gets no memory tools; recall is done by code
  and passed in as verified patterns.
- **The evaluation harness.** No pooled τ fit over both tuning worlds, no arm B0 or D, no H2-H6.
- **Signals mode influence.** Recalled signals never change a score; arm B's use of them is open.
- **Event store.** Exact lookups are in process, not SQL against `rta/store`.
- **Revocation, case files and token tracking** through the gateway are not used.
