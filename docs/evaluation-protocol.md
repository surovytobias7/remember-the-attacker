# Evaluation protocol

This document fixes how the headline results are computed **before** they exist. It was written on
10 Dec 2026 and revised on 10 and 11 Dec 2026 after fifteen independent reviews, before the tuning
freeze commit and before any reported world has been generated. The version at the tuning freeze
commit is binding. Every change between the merge of this version and the tuning freeze commit is
listed under [Changes](#changes) with its date, its reason and whether any arm result (on tuning or
development worlds) informed it. Any change after the freeze is listed there too, and the results
are then reported under both versions.

The arms (B0, A, B, C, D, D-naive) and the list of metrics come from the
[research report](research/reports/Meko%20výskum%20Remember%20the%20Attacker.md), section
"Evaluation compares five arms". This protocol adds what that list leaves open: which worlds are
reported, what each arm sees, how its operating point is set, one primary endpoint, the
statistical test, and the rule that decides what may be called a result.

## How the design was reached

The decisions were made in this order, and the later ones were informed by development evidence:

1. **Research report (8 Dec).** Arms, metrics, a 30-day world with three waves, the tuning seeds
   0-1, the reported seeds 2-6, and results as mean ± standard deviation over seeds.
2. **World oracle check (PR #12).** The nominal false-positive budget of 5% and the gate "the
   oracle catches at least 40% more wave-2 campaigns early" were fixed before any result. The
   gate **failed**. On the tuning seeds 0-1 the rules caught 8 wave-2 campaigns early and the
   oracle 11, where 12 were needed. On the development seeds 100-119 the lift was met, but the
   per-seed calibration left several worlds over the per-seed budget: 4 of 20 at generator head
   `85edd16`, 7 of 20 at `6094aa0`, 4 of 20 at `f988fac`. At the approved head `8e0484e` the
   gate still fails: 9 → 12 on seeds 0-1, where 13 were needed, with seed 1 over the per-seed
   budget, and on the development seeds 58 → 106 of 120 (lift met) with 6 of 20 worlds over it.
   At `world-v1` (see [Changes](#changes)) it fails the same way: 9 → 12 on seeds 0-1 with both
   seeds over, and 50 → 102 on the development seeds (70 needed) with 6 of 20 worlds over.
3. **This protocol.** The frozen cutoff, wave 2 as the headline, the 1 percentage point
   false-alarm margin, the world as the unit of inference and the 20 reported worlds were chosen
   after seeing step 2 and the oracle pilot below, at `world-v0` (its numbers are kept under
   [Changes](#changes), entry "world-v1"). No arm existed yet, so no arm result informed them. The cited literature supports the methods in general; it does not show that these
   project-specific choices were independent of the pilot. Later changes before the freeze, when
   arms exist, are listed under [Changes](#changes) with whether an arm result informed them.

Two lessons from step 2 shaped the design:

- **A relative lift hits a ceiling.** "At least 40% more" cannot be reached when the baseline
  already catches most campaigns. An absolute difference avoids that fixed hurdle, although a
  paired gain still cannot exceed the number of campaigns the baseline misses.
- **Calibrating on a short slice of each world is coarse.** A deployed detector is set on past
  traffic and then runs with that setting, so each arm's setting is fitted once on the tuning
  worlds and frozen.

## Worlds

- **Tuning worlds:** seeds 0 and 1. Prompts, rules, the prefilter and the operating points are
  set on these only.
- **Reported worlds:** seeds 3-22, twenty independent worlds. They are not generated, examined
  or used for anything before the tuning freeze commit, and the generator refuses them until
  then (see [The tuning freeze commit](#the-tuning-freeze-commit)). The live worlds start at
  seed 3. Seed 2 is burned (Changes, 14 Dec 2026): refused forever, it is never any kind of world.
- **Development worlds:** seeds 100 and up, for checking the generator and this protocol only,
  including pilots of the arms' comparison (`rta pilot`, seeds 100-119), also on stress
  variants of these worlds (`rta stress`), and the demo UI (`rta demo`, which replays one of
  seeds 100-119 and shows waves 1 and 2 only). Nothing is set on them: a pilot's or the demo's
  numbers never change a prompt, rule, prefilter, weight or cutoff, and each pilot run is listed
  under [Changes](#changes) with its numbers.
- **Wave-3 playbooks are held out of the design, not of calibration.** The wave-3 playbooks (A3
  cookie theft, A6 push bombing, A5-slow and A2-reordered) appear in no prompt, rule, playbook
  passage or hand-written memory, and during tuning nobody examines the wave-3 campaign events of
  the tuning worlds. The cutoff is still fitted on full 30-day tuning replays, and those include
  the tuning worlds' wave-3 traffic: it can change what an arm remembers and how it scores genuine
  customers afterwards, so it can influence the cutoff. Wave 3 is therefore not a strict holdout.
  H2 is reported as performance on the wave-3 playbooks in fresh reported worlds with new
  infrastructure, with this disclosure, the three in [Changes](#changes) dated 12 Dec 2026
  (wave-3 campaigns looked at during tuning, wave-3 counts printed by draft runs of the
  evaluation harness, and wave-3 attack calls counted while the stress worlds were built) and
  the one dated 14 Dec 2026 (playbook counts that included wave-3 case updates), which H2 must
  cite too.

## The tuning freeze commit

The tuning freeze commit is the merge commit on `main` of a pull request that adds a committed
freeze record and changes nothing else: no code and no document. That commit is tagged
`tuning-freeze`. The record holds every value this protocol requires to be frozen, recorded or
reported at the freeze (among them every arm's τ per backend, the settle time, S, M, the probes,
the measured costs, the allocation, N_live, the named month, the end date, the confirmatory backend
and the world lists), and code reads these values from the record. The code that unlocks the
reported seeds 3-22 and wave 3 merges before the tuning runs and is gated on the record: until the
record exists, the generator refuses the reported seeds and every path withholds wave 3. So the
freeze commit changes no code after the tuning runs, and every change to this protocol merges
before it. What this protocol calls frozen, pinned or tested in the tuning freeze commit is the
state of the repository at that commit: the code, prompts, pins and tests merged before it, and the
values in its record.

## What each arm sees

- **Inputs:** the day-0 account snapshot (`accounts.jsonl`), every event of the world in time
  order (`events.jsonl`, genuine and attack events mixed, as in deployment), and an analyst feed
  that delivers, at each confirmed wave-1 campaign's `confirmed_at` time, that campaign's event
  ids as "confirmed attack". The feed is the analyst's verdict that the arms are built to learn
  from. Every arm receives it; arms without memory have nowhere to keep it.
- **Labels** (`labels.jsonl`, and `campaigns.json` beyond the analyst feed) stay with the
  evaluator. They are never an input to an arm, its memory or its prompts.
- **State.** Each arm starts each world empty: every run, tuning runs and repeats included, uses
  new datapacks that no earlier run used, its write index is cleared, and the run has a new run id
  and starts with no cached model answers. Nothing is carried from one world, run or repeat to the
  next. On live Meko, a run makes its datapacks (one for each datapack the arm uses; for arm C, a
  signals and a patterns datapack) with `datapack_create` before it starts; on FakeMeko, every run
  gets a new instance. A datapack is never cleared and used again: it serves one run only, and no
  later run of any arm, world or repeat, and no development work, uses it after that run, whether
  the run completed or failed (clearing could leave memories behind, because `memory_delete_all`
  deletes only one `agent_id`'s rows). On live Meko, fixed probes, frozen in the tuning freeze
  commit, run against each of the run's datapacks before it starts: probe searches, which must
  return zero hits, and a read of the datapack's memory count (`datapack_describe`), which must be
  zero, because Meko's relevance threshold can leave a search of a full datapack with no hit. Their
  results are logged, and their calls count against the world's allocation and the tuning runs'
  cost in every bucket that meters them. A probe that returns a hit, a memory count other than
  zero or an error is an infrastructure failure (see [Runs and reruns](#runs-and-reruns)).
- **Open-loop replay.** The event stream is fixed. An arm's actions never change later events or
  the analyst feed: a hold does not stop the attacker's later events, and a step-up does not
  remove them. An arm's state (its memory, write index and cases) is updated by code from events,
  the analyst feed and its own scores. It may depend on scores but never on τ: never on its own
  flags or actions. Cases are opened from the prefilter and scores only.
- **Same-time order.** Events are delivered by timestamp, then event id. An analyst-feed item is
  delivered after every event with a timestamp up to and including its `confirmed_at`, so a
  confirmation never informs a decision on an event at the same second.
- **Memory and the model.** No arm gives the model memory tools. Memory is searched and written by
  code only, through the gateway. The channel agents of a memory arm receive code-verified recall
  in their case input: in arm C, the confirmed attack patterns that code verified against the case
  (a recalled candidate counts only if its pattern id is one the run learned and the case follows
  the pattern's ordered steps at its tempo). In arms B and C, a recalled signal that code verifies
  as a corroboration by another account's case changes the score through code only; it is withheld
  from the agents (the owner's decision of 12 Dec 2026), and unverified signals stay in the trace.
  Arm A's agents receive no recall.
- **C against A.** Arms A and C use the same pinned model and CLI settings (next item), the same
  prefilter, the same channel-agent prompts apart from the verified recall in their input, the
  same action policy and the same procedure for the operating point. The procedure is applied to
  each arm separately, so τ(A) and τ(C) can differ (see the null hypothesis). A difference between
  the two arms can then be attributed to shared memory and its governance, including what memory
  does to the fitted cutoff.
- **Model calls.** Every arm that uses the model calls it through the developer's one local Claude
  Code CLI subscription (`claude -p`, see
  [research phase 2](research/research_notes/Meko%20výskum%20Remember%20the%20Attacker/research_phase_2.md),
  section 3), so its usage limits are shared by all worlds and arms. The tuning freeze commit pins
  the full model id (never an alias such as `opus`), the CLI version, the system prompts and the
  tool settings. The CLI does not expose temperature, so sampling is not controlled and repeated
  runs can differ. Every call logs which model answered; the CLI may make a small extra Haiku
  call, so the answering model is the one with the most output tokens. A run in which any answer
  came from another model than the pinned one is an infrastructure failure (see
  [Runs and reruns](#runs-and-reruns)).
- **Isolated CLI configuration.** By default `claude -p` can load the user's and the project's
  CLAUDE.md or AGENTS.md, auto-memory, settings, hooks and MCP servers, which would add text and
  tools outside the frozen prompts. Every model call therefore runs with a dedicated
  `CLAUDE_CONFIG_DIR` that holds only the pinned settings and the login (no login file when the
  login is a token passed in the environment), from a working directory outside the repository
  with no CLAUDE.md or AGENTS.md in it or above it, and with no hooks. The model gets no built-in
  tools (`--tools ""`: no file, shell or web tools), so it cannot read a world's labels or later
  events from disk. It gets no memory tools either, in any arm ("Memory and the model" above):
  `--strict-mcp-config` is given with an empty MCP configuration, and the only tool is the
  structured-output tool the CLI adds for the answer's schema. Automatic updates and auto-memory
  are switched off. This configuration is pinned in the tuning freeze commit, together with one
  expected hash per agent (the same in every arm, whose agents differ only in their case input)
  of the effective system prompt and settings, computed
  with the parts that change per call or per run removed: at least the date, the working directory's
  path and the backend values of a run (its run id, datapack ids and the backend's address); the
  freeze commit names them all. Before every run, the configuration directory is restored to the
  frozen state (the pinned settings and the login only) and the run gets a new empty working
  directory with a neutral name that encodes no arm, world or seed, so nothing the CLI writes can
  carry over between runs, arms or worlds. Every run checks the CLI version and the hash at its
  start and logs both; a mismatch is an infrastructure failure (see [Runs and
  reruns](#runs-and-reruns)).
- **Failed calls and usage limits.** A model or Meko call that fails with a transport error, a
  timeout or a server error (HTTP 5xx) is retried with the same input up to 3 times, with increasing
  waits (for example 10, 60 and 300 seconds). A Meko rate-limit refusal (`PAT_RATE_LIMITED` or
  `RATE_LIMITED`) is retried once after 60 seconds, the Meko gateway's rule; a second refusal is a
  call whose retries ran out. A Meko call is therefore sent at most five times: once, up to three
  more times after a transport error, a timeout or a server error, and once more after a rate-limit
  refusal. A call that Meko refuses because it lost the agent's conversation (`agent_id_mismatch`,
  or `not_found` with Meko's sentence that the conversation was not found) is also sent once more,
  at once, in a new conversation. That resend is one of the five, not a sixth: a call that has
  used it and the rate-limit retry has at most two retries after a transport error, a timeout or a
  server error left. Opening the new conversation is a separate `conversation_create` call, which
  no quota bucket counts. The rate-limit retry is one per call,
  not one per server-error retry. A model call has no rate-limit retry: not counting the attempts
  that a usage-limit stop ends (see "Usage-limit pauses"), it is sent at most four times. The Meko gateway makes these retries
  (`rta/memory/gateway.py`): the rate-limit retry once per call after 60 seconds, and up to three
  retries after a transport error, a timeout or a server error, after 10, 60 and 300 seconds, for
  the calls that "Memory writes in doubt" allows to be retried; a quota refusal (the ledger's or
  Meko's) is never retried and puts the gateway into degraded mode instead (rule 6 of
  [`docs/meko-gateway.md`](meko-gateway.md)). The retry schedule is frozen in the tuning freeze
  commit. Every attempt is logged, and every attempted Meko call counts
  against the world's allocation on live Meko and against the tuning runs' cost.
- **Memory writes in doubt.** Retries apply only to calls that were not sent, or that Meko refused,
  and to reads. A memory write whose outcome is unknown after it was sent (a timeout or a lost
  connection: Meko may have stored it) is never retried. The Meko gateway keeps its key pending and
  returns no memory id, and a retry with the same key would send nothing (see [the
  gateway](meko-gateway.md), rule 4), so a retry could not tell a stored write from a lost one. Such
  a write is a call whose retries ran out: the run fails, and its memory state is never used (see
  [Runs and reruns](#runs-and-reruns)). Every pending key is logged with the run. A logged
  conversation turn whose acknowledgement is lost is different: the gateway sends it with a fixed
  seed, for which Meko returns the same message id instead of a second message, so it is retried
  under the schedule above. If its retries run out and any attempt's outcome is unknown, it
  counts as a write in doubt (Meko may still extract memories from it): the run fails. If Meko
  refused every attempt, the turn was never stored: the run fails, but not with a write in doubt.
  Either way, the run's datapacks, like every run's, are never used again (see "State").
- **Usage-limit pauses.** When the model's usage limit stops a call, the replay pauses and the same
  call is retried after the limit window has reset; every pause is logged with its start, end and
  reason. The resumed run gets the same events and feed items, and the arm's own state is unchanged,
  because the replay is open-loop and a stopped call produced no output. A pause could still change
  what a later search returns, because what an arm writes to live Meko becomes searchable some time
  later: an explicit write, and the memories Meko extracts asynchronously from logged conversation
  turns. So after its memory writes and logged turns the arm waits a fixed settle time, counted from
  the last of them, before its next model call or memory read; consecutive writes and turns do not
  wait for each other. The settle time is frozen in the tuning freeze commit and is at
  least twice the longest time-to-searchable measured in the tuning runs for both sources (see
  "Measuring time-to-searchable"; reported runs make no such searches). The settle wait applies on
  live Meko only: on FakeMeko a write is searchable at once, and no run on FakeMeko waits.
- **Live runs call the model one call at a time.** On FakeMeko a run may ask its model calls in
  parallel, from inputs collected by a replay without the model made before the run (Changes, 12
  Dec 2026, "how model arms run"). On live Meko that replay would send every memory call a second
  time, and arm C's case inputs depend on what live Meko returns, so every run on live Meko, tuning
  runs included, calls the model one call at a time, in replay order. The wall-clock estimate of
  step 4 of "How many worlds run live" assumes this.
- **Measuring time-to-searchable.** In the live tuning runs, the harness measures how long a sample
  of writes takes to become searchable. The sample is, in each tuning world and in replay order, the
  first S explicit writes to each datapack the arm reads and the first S logged turns, with S = 20
  unless lowered as below. The measurement is code, not the arm: while it runs, the replay is held,
  so the arm makes no model call, memory read, memory write or logged turn and no other traffic
  reaches its datapacks, and nothing the measurement returns reaches the arm's state or its model.
  Each wait counts from the previous poll's actual send, so polls are planned at 5, 15, 35, 75, 155,
  315 and 600 seconds after the write, or after the end of the turn (waits of 5, 10, 20, 40, 80, 160
  and 285 seconds); a time-to-searchable is the actual send time of the poll that found it, and
  anything found by the seventh poll counts as found, even if retries or a rate-limit wait delayed
  it. An explicit write is polled with the tool and parameters the arm uses to read its datapack
  (`memory_search` for signals, `context_search` for patterns, with the write's own text as the
  query and the arm's frozen top-k), and is found when a hit carries its `rta_key`. After a logged
  turn, each poll first reads the signals datapack's memory count (`datapack_describe`) and lists
  the datapack (`memory_get_all`) only when the count changed; both calls are added to the gateway
  before the freeze. The turn's memories are the ids listed that were not in the listing taken just
  before the turn, and each is searched with its own text, at that poll and every later one, until a
  hit carries its id. Listing continues to the seventh poll. The turn's time-to-searchable is the
  time until its last memory is found; a turn that produces no memory by the seventh poll is logged
  as non-extracting and does not enter the maximum. Extraction can still finish after a measurement
  ends, so the listing taken before each sampled turn after the first is compared with the last
  listing of the previous turn's measurement, and a final listing is taken 600 seconds after the
  last sampled turn's measurement ends, while the replay is still held: an id that appeared in
  between and is not the memory id of an explicit write made in between is a late memory. The
  settle-time assumption has failed in tuning if, in any live tuning run (superseded ones included,
  since Meko's timing does not depend on the arm's configuration), a sampled write or a turn's
  memory is not found by the seventh poll or a late memory appears, or if no live tuning run could
  be measured at all; live Meko is then not used for the primary test, which runs on FakeMeko (see
  "How many worlds run live", steps 5 and 6), and this is reported. The longest time-to-searchable
  is taken over all live tuning runs. Every explicit write and logged turn of a tuning run that is
  not measured needs a wait, whether it comes after the whole sample or while the sample of a
  datapack or of the turns is still open (for example a write to a datapack that already has its S
  writes, or a turn after the first S turns while another datapack's sample is still filling). So
  does a measured write that was not found by the seventh poll, and a measured turn with a memory
  not found or with no memory at all; a measured write or turn that its measurement found (for a
  turn, every memory listed for it) needs none. Before each model call or memory read, the run
  waits, counted from the last write or turn that needs a wait, twice the longest time-to-searchable
  measured so far in any live tuning run (10 minutes before the first measurement), so that tuning
  runs retrieve what reported runs would. The wait is wall-clock time, so time in which the replay
  is held for a later measurement counts toward it. These waits are logged, and the frozen settle
  time is at least the last of them. The freeze commit reports S,
  and the number of writes and turns actually measured per datapack and run, next to the frozen
  settle time, and both are stated with every live result: S can end far below 20 (see "Poll
  budget"), and the settle time then rests on few measurements. A poll that Meko or the ledger
  refuses, or that degrades the gateway, is not a "not found": the tuning run is an infrastructure
  failure and is rerun like any other. Every poll and every retry of one is logged as such and
  taken out of the per-world cost from which N_live is computed (step 1), because reported runs
  make none. Here a poll is every call the measurement makes: its searches, memory-count reads and
  listings.
- **Poll budget.** Before the first live tuning run, a number M of memories per turn is frozen (the
  largest number one turn produced in development on live Meko, and at least 10). The worst case of
  a tuning world's polls then counts, per bucket, every call the measurement can make: seven
  searches for each sampled write; for each sampled turn, the listing taken just before it, seven
  memory-count reads (`datapack_describe`), seven listings and 7 × M searches; and the final listing
  after the last sampled turn. A listing counts as all of its pages (`memory_get_all` returns at
  most 100 memories per page), for a signals datapack holding every explicit write and M memories
  for every turn of the expected own cost below. Each call counts with every retry the schedule
  allows, so five times (see "Failed calls and usage limits"). The quota ledger meters both
  `datapack_describe` and `memory_get_all` as memory searches (`POLL_BUCKETS` in
  `rta/memory/ledger.py`) until the isolated test before tuning (step 1 of "How many worlds run
  live") shows that Meko does not meter one of them, or, since the test of 15 Dec 2026 could not
  tell, Meko's documentation does (see
  [the change of that day](protocol-changes/2026-12-15-t3-poll-tools-unmetered.md)); that tool is then
  left unmetered by a setting (`RTA_MEKO_METER_*`, [`docs/meko-gateway.md`](meko-gateway.md),
  "Quota ledger"). A tool the ledger meters counts in that bucket's worst case. M bounds only the plan: a turn that produces more than M memories still has
  every one of them searched at every poll until it is found, and every later check uses the
  largest number one turn has produced in live tuning instead of M when it is larger.
  S is lowered until the worst case of both tuning worlds, plus their expected own cost from
  development runs, fits the unreserved balance of the month in which the tuning runs are made. S is
  set once, by this check before the first live tuning run, and is never raised or lowered after
  it. Before every later live tuning run (a repeat, a rerun or a run after a change), the same check is
  repeated with that S for that run's world, on the unreserved balance left at that time in the UTC
  month in which that run is made; a run whose worst case no longer fits makes no polls and only
  takes the waits above, using the measurements made so far.
  **Polls and the named month.** No time-to-searchable poll is made in the month named for the
  reported runs ("How many worlds run live", step 3), so the polls cannot lower N_live. The named
  month is January 2027 (the owner's decision of 13 Dec 2026), so the live tuning runs that poll
  are made in December 2026, and no poll is made in January 2027. The quota ledger counts an
  attempt reserved within ten minutes of a month's end in both months (`MONTH_END_MARGIN` in `rta/memory/ledger.py`), so from 31 Dec 2026 23:50 UTC a live
  tuning run makes no polls, retries of a poll included, and only takes the waits above, using the
  measurements made so far; a measurement still open at that time stops without a result, and its
  write or turn needs a wait like an unmeasured one. A month in which any poll was made or counted
  is not named. If no live tuning run was measured before January 2027, no live tuning run could be
  measured at all, and the settle-time assumption has failed in tuning ("Measuring
  time-to-searchable").
- **The settle-time assumption.** Meko states no upper bound on time-to-searchable, so on live Meko
  the settle time is an assumption, and reported runs cannot check it: a hit does not show when it
  became searchable. Under the assumption, everything an arm wrote is searchable before a pause can
  begin, so a pause changes only wall-clock time, not what the arm retrieves, and one world's use of
  the shared subscription cannot change another world's scores through its memory. The independence
  of worlds on live Meko, and with it the exactness of the sign-flip p-value, rests on this
  assumption, which is stated with every live result. As a description only, every test on live Meko
  is also shown on the worlds in which none of the runs it uses paused; this neither replaces nor
  changes any test, claim or Holm adjustment. One late case is invisible even in tuning: a memory of
  a sampled turn that first appears after the next turn's listing is credited to the next turn with
  a shorter time, because an extracted memory carries its conversation, not its message. The number
  and length of pauses per arm, backend and world are reported next to the results.
- **When a run fails.** A run fails only when a call's retries run out (including a memory write in
  doubt), or on a crash, a model refusal, an answer from another model, a rules-only fallback, a
  mismatched CLI version or configuration hash, a refusal by Meko's account cap, a failed probe,
  or, in a tuning run, a time-to-searchable poll that was refused or degraded the gateway (see
  [Runs and reruns](#runs-and-reruns)).
- **No rules-only fallback.** The app falls back to its rules when the subscription's usage limit
  runs out. That fallback is disabled in every reported run and in the tuning runs that set τ and
  the cost, on both backends (so also in the FakeMeko runs of H3, H4, H6 and of a FakeMeko primary
  test); a usage-limit stop pauses the run instead. Model calls are logged per run, and a run in
  which a fallback still happened is an infrastructure failure, repeated under the one-repeat
  rule; a tuning run is rerun the same way. This is separate from a live world using up its own
  Meko allocation, which is kept as it ran ("How many worlds run live", step 7).

## Decisions and flags

For every event an arm outputs an **integer risk score from 0 to 100** and an **action**: allow,
step-up, hold or block.

- **Flag** means hold or block. False positives, "caught" and every detection metric use flags.
- A **step-up** is not a flag and never counts as catching a campaign. Step-ups are reported as
  friction for genuine customers. Whether an attacker would have passed a step-up (only if the
  playbook gives them the factor) is reported as a descriptive count; in the open-loop replay it
  changes nothing that follows.
- **Analyst cases** (alerts for review) are not flags and never depend on τ. They are reported as
  analyst load.
- The action policy maps the score to an action with one cutoff τ: a score of τ or more is a hold
  or block; below τ, the arm's step-up rule decides between allow and step-up. The step-up rule
  is part of the frozen policy and is the same for arms A and C.

## Operating point: fitted on the tuning worlds, then frozen

- The cutoff grid is τ = 1, 2, ..., 100, plus τ = 101, which never flags.
- Each arm runs once per tuning world and **per backend it will be compared on**, in full
  chronological replay with the state above. An arm with memory has one cutoff per backend:
  τ(C, live) is fitted on live replays of the tuning worlds and τ(C, FakeMeko) on FakeMeko
  replays, and every contrast uses the cutoff fitted on its own backend (the primary test and H2
  on the primary test's backend, H3, H4 and H6 on FakeMeko). Arms without memory calls (B0, A)
  give the same run on both backends. Arms D and D-naive are compared on FakeMeko only (H6), so
  each gets its own cutoff, τ(D, FakeMeko) and τ(D-naive, FakeMeko), fitted by this procedure from
  its own tuning runs. Their citation counts, H6's per-world differences, do not depend on τ. Two
  things do: the actions reported for the events an injected claim targets, and whether H6 can be
  tested at all, since an arm infeasible at the budget (τ = 101) enters H6 with p = 1, as for every
  secondary test ("A fixed family of five tests").
- Each arm's false-positive rate is the share of the **benign cohort** (customers who are never
  campaign victims, 134 of 150 per world) with at least one flag on their own genuine events over
  the 30 days, pooled over both tuning worlds (268 customers).
- τ is the **smallest grid value** at which the pooled rate is at most **5%**. The smallest value
  is unique, so there are no ties. If no value from 1 to 100 qualifies, τ = 101 and the arm is
  reported as infeasible at this budget. If arm A or arm C is infeasible on the primary test's
  backend, the primary test is reported as unavailable, as for a missing pair.
- Attack recall is never an input to the fit. Agentic Commerce Bench fits thresholds "on the
  clean training split only, to a stated false-positive budget; recall on the test attacks is
  never an input to any fit" ([arXiv 2609.35886](https://arxiv.org/pdf/2609.35886), section 4).
  Its calibration split contains no attacks by construction. This protocol keeps the principle
  but replays mixed traffic and scores the genuine events, so that what memory of attacks does to
  genuine customers is counted, which matters for arm C.
- **One replay serves every cutoff** only if an arm's state does not depend on τ, and the design
  requires that. Memory is written by code from events, the analyst feed and scores, never because
  the arm flagged something ("persistence is control flow, not reasoning"). Arms are built so that
  their state-updating code receives scores and never τ, flags or actions, and a test in the tuning
  freeze commit checks this for every arm. Every run of an arm, in tuning and on the reported
  worlds, is a single replay. τ is fitted on the tuning replays, and the cutoff grid, "Arm C at arm
  A's cutoff" and every other cutoff-dependent result are read from the same replays. If an arm's
  state is nonetheless found to have depended on τ, its runs are not eligible for confirmation, and
  only the contrasts that involve that arm are affected. If it is arm A or arm C, the primary test
  is reported as unavailable; each secondary test that uses it enters the family with p = 1, so the
  family keeps five members. Its cutoff sweep and every same-cutoff comparison that uses it are not
  reported, because its replay does not show what it would have done at another cutoff; its results
  at its own frozen τ are reported as exploratory only. It is never replayed at other cutoffs to
  qualify.
- **One budget for the whole decision.** The 5% applies to each arm's final decision, not to each
  detector or channel agent. Separate budgets compound: Agentic Commerce Bench illustrates how
  "seven detectors each fitted to 10% compound to a 47% review rate". Seven detectors that flagged
  independently would reach 1 − 0.9^7 ≈ 52%; real overlap changes either figure.
- The model id, CLI version, isolated CLI configuration, retry schedule, prompts, prefilter,
  step-up rule and every arm's τ per backend are frozen in the tuning freeze commit. They are
  never refitted on reported worlds. Every τ comes from tuning runs of exactly the frozen
  configuration; any change to prompts, rules or code before the freeze requires rerunning them.
- The 5% is the fitting target on the tuning worlds, **not a cap on reported worlds**: a frozen
  cutoff can land over or under it on new worlds. Every arm's achieved rate is reported per world
  and pooled.

## Primary endpoint

**Wave-2 campaigns caught before completion, arm C against arm A.**

- A campaign is "caught before completion" when one of its events before the completion event is
  flagged. A flag on the completion event itself does not count.
- For each reported world s, k_s(arm) is the number of its 6 wave-2 campaigns caught before
  completion, and d_s = k_s(C) − k_s(A).
- **Reported:** the pooled lift in percentage points, Σ d_s / (6N); every world's d_s; and the four
  campaign cells (both arms catch it, only C, only A, neither) as a description.

### The test: worlds, not campaigns, are the unit

Campaigns in one world are not independent. They share attacker infrastructure, the wave-1
confirmations and the arm's memory, so one remembered pattern can move several outcomes together.
A test that treats campaigns as independent pairs, such as McNemar's test pooled over campaigns,
would overstate the evidence. Dietterich's analysis of McNemar's test concerns classifiers
evaluated once on one test set
([Dietterich 1998](https://web.engr.oregonstate.edu/~tgd/publications/dietterich-approximate-statistical-tests-nc1998.pdf))
and does not cover clustered pairs
([Durkalski et al. 2003](https://onlinelibrary.wiley.com/doi/10.1002/sim.1438)).

- **Test:** the exact two-sided **sign-flip test** on the N per-world differences d_s. The p-value
  is the share of the 2^N sign assignments ±d_s whose sum is at least as far from zero as the
  observed Σ d_s.
- **Null hypothesis:** the per-world differences d_s are independent across worlds and each is
  symmetric about zero. This holds if memory makes no difference and the two arm runs of a world
  are exchangeable; flipping the sign of d_s swaps whole arm runs within a world. Campaigns are
  never shuffled one at a time, because that would break their dependence.
- **The frozen systems are compared, each with its own τ.** τ(A) and τ(C) are fitted separately,
  each on one sampled run per tuning world, so they can differ, partly by chance. A difference in
  τ is part of what is tested, not something the test removes: "memory makes no difference" means
  that arm C at τ(C) behaves like arm A at τ(A). A lower τ(C) could catch more campaigns by
  flagging more customers; the false-alarm guard (see "What may be called a result") is the
  protection against that, and the descriptive row "Arm C at arm A's cutoff" shows how much of
  the lift remains at the same cutoff.
- **Independence needs separate budgets.** Worlds that drew on one shared live quota would not be
  independent: what an early world spends decides how much memory a later world can use. Each
  live world therefore has its own fixed allocation (next section), and no run can use another
  world's allocation. Each world also starts with datapacks that the probes show to be empty (see
  "What each arm sees"). All worlds share the developer's Claude subscription, whose usage limit
  can pause a world. A pause changes only wall-clock time, not what an arm retrieves, under the
  settle-time assumption, which reported runs cannot check (see "The settle-time assumption"). A
  world whose memory state is uncertain (a write in doubt) fails instead of entering the test.
- **Floor:** the smallest possible p-value is 2/2^N. Five worlds give 0.0625, so no five-world
  result can reach p < 0.05, however large the effect. Adding campaigns inside the same worlds
  does not lower this floor; only more independent worlds do. That is why twenty worlds are
  reported (floor 0.000002).

### How many worlds run live

Live Meko quota does not cover twenty live worlds for every arm. The research report estimates up
to about 100 memory searches and 75 context searches per world for arm C alone, against a
budgeted 2,500 of each per month. Arms B0 and A make no memory calls. This procedure fixes the
backend of every analysis before any reported world runs:

1. **Cost.** Before the freeze, arm C runs live on both tuning worlds, in exactly the
   configuration frozen at the freeze; any later change to prompts, rules or code requires
   rerunning them, and τ(C, live) comes from the same runs. Its cost per world in each metered
   bucket (`turns`, `memory_search`, `context_search`, `kb_search`, `memory_add`, as the quota
   ledger counts them) is the **larger** of the two tuning worlds' counts. Each tuning world's
   count is the larger of the ledger's and the Meko portal's increase over that run, and each of
   the two runs is made in isolation, with no other Meko traffic on the account between the
   readings before and after it, so the portal's increase belongs to that run. The polls of the
   time-to-searchable measurement are logged one by one, per bucket, and subtracted from the
   ledger's increase in the bucket it counted them in, and from the portal's increase only in a
   bucket in which an isolated test before tuning showed that the portal meters that tool, before
   the larger is taken. The portal's increase also counts extracted memories if Meko meters them,
   which is still open
   ([research phase 2](research/research_notes/Meko%20výskum%20Remember%20the%20Attacker/research_phase_2.md),
   section 5).
2. **Allocation.** Each live world gets, in every bucket, ⌈1.25 × that cost⌉ calls. It is enforced
   as the gateway's per-run cap, so a world that runs out continues as in step 7 without touching
   another world's allocation.
3. **Available budget.** All live runs of reported worlds run in one UTC calendar month, named in
   the freeze commit. The named month ends no later than 31 Jan 2027, because the Standard plan's
   access ends on 1 Feb 2027, and it is not a month in which a time-to-searchable poll was made
   (see "Poll budget"). The named month is January 2027, with the polls made in December 2026
   (the owner's decision of 13 Dec 2026). Per bucket, the available budget is that month's
   budgeted cap, minus
   the calls already used in that month at the freeze (the larger of the ledger's count and the
   Meko portal's), minus a reserve of 500 calls for development, minus **two** extra allocations
   held for repeats (see "Runs and reruns"). Two are held, not one, because a live run can fail
   for several reasons (a call whose retries run out, a refusal by Meko's account cap, a failed
   probe, a crash), and two live tuning worlds are too few to estimate how often. The price is a
   smaller N_live: at the research report's estimate (about 100 memory searches per world, so an
   allocation of 125, and 2,000 searches left after the development reserve), the second repeat
   allocation lowers N_live from 15 to 10.
   **The study's calls are reserved, not just counted.** From the freeze to the end of that month,
   the quota ledger holds the allocations of the reported runs' live worlds (the worlds of the
   descriptive replication, step 6) and the two repeat allocations as a reservation that only the
   reported runs may draw on. All other traffic (development, optional live arms,
   smoke tests) is capped at the unreserved balance, so it can never leave a later world with less
   than its allocation.
4. **N_live** is the largest of 20, 15, 10 and 8 for which N_live allocations fit in the available
   budget in every bucket. It is written into the freeze commit with the measured costs and the
   allocation. Since the owner's decision of 13 Dec 2026 (step 5), N_live no longer chooses the
   backend: it is reported as the number of live worlds that budget and time would have allowed
   for a live primary test. The freeze commit also records each model-using arm's model usage per world from its
   tuning runs (calls, input and output tokens, and usage-limit pauses) and confirms from it that
   all planned runs of the study, with the repeat allowance, fit the subscription's usage limits
   within the named month. It also estimates each live world's wall-clock time from the tuning runs
   (model time with the model called one call at a time, as every live run calls it, usage-limit
   pauses and the settle waits the frozen settle time adds), and N_live is lowered until all live
   runs, with arm A's run of each of those worlds and both repeat allocations, finish by an end
   date written into the freeze commit, no later than the end of the named month (planned: Sunday
   10 Jan 2027, 23:59 UTC); if even 8 do not, N_live is reported as none. The end date is written
   into the freeze commit in every case, and it is the cutoff for a missing pair on every backend
   (step 8).
5. **The confirmatory backend is FakeMeko** (the owner's decision of 13 Dec 2026). Before that
   decision, the primary test ran on live Meko over seeds 3 to N_live + 2 if N_live was set and the
   settle-time assumption held in tuning, with arm C live on exactly those worlds, in seed order,
   each after arm A's run of it. The owner chose step 6's backend before the freeze, whatever N_live
   turns out to be and whether or not the assumption holds, so the primary test and H2 run on
   FakeMeko over all twenty worlds. A larger allowance that Meko grants before the freeze enters
   step 3 as the month's budgeted cap and enlarges only the descriptive replication of step 6; a
   live primary test would need a further change to this protocol, by the owner, before the
   freeze. The confirmatory backend and world list are written into the freeze commit and never
   change after it.
6. The **primary test runs on FakeMeko over all twenty worlds** (step 5) and is reported as a test
   of the memory design, not of Meko. Arm C also runs live on as many worlds as the available
   budget allows at the same allocation and as can finish by the end date, starting at seed 3, as
   a descriptive replication (with the frozen settle time, or, if the settle-time
   assumption failed in tuning, see "Measuring time-to-searchable", 20 minutes, twice the
   measurement's limit), with FakeMeko's agreement with live Meko (retrieval hit@3 and decision
   agreement on the same worlds) next to it. The number of its worlds is lowered until all its
   live runs, with arm A's run of each of those worlds and one repeat for each of them (at most
   two in all, as the repeat allocations allow), finish by the end date, estimated at the freeze
   from the tuning runs with the settle time the replication uses; that number and its seeds are
   written into the freeze commit. The replication does not run past the end date: a world of it
   without a complete live run of arm C by then is reported as incomplete, and so is a world of it
   whose pair "Runs and reruns" or step 7 would call missing.
   **FakeMeko's agreement with live Meko** compares, per world of the replication, arm C's
   FakeMeko run with its live run, as a description only: no test, threshold or claim rests on
   it. *Retrieval hit@3*: a case update's memory read is its pattern search (limit 3). Its query
   comes from the case window, which the world's events alone determine, and pattern ids are
   given in the order the analyst feed confirms campaigns, so a case update on the same event
   makes the same read in both runs and a pattern id names the same pattern. The relevant
   patterns of an update are those code verification accepted on live Meko (a recalled pattern
   counts only when verified, never by its score, and live Meko is what FakeMeko stands in for).
   An update is a hit when **every** one of them is among the pattern ids of FakeMeko's first three
   pattern candidates for the same event. hit@3 is the share of hits among the live updates with
   at least one accepted pattern, and undefined when there is none. A live update with no FakeMeko
   update on its event is a miss; updates only FakeMeko has, and patterns FakeMeko accepted where
   live did not, are counted next to it but have no relevant item. *Decision agreement*: the share
   of world events with the same action (`allow`, `step_up`, `hold` or `block`), each run's
   action at its own backend's τ for arm C, with the counts of every pair of actions; both runs
   decide every world event once, so no event is unmatched. Both are computed from the runs'
   outputs only, and refused for runs that are not arm C's runs of the same world at those τ
   ([`docs/agreement.md`](agreement.md); the tool's `--frozen` mode, which reports them, compares
   arm C only, and any other comparison it makes is a development aid, never this report).
7. One analysis never mixes backends. A live run that uses up its allocation in a bucket is kept
   as it ran: arm C keeps calling the model as before, but each of its agents' gateways switches
   to degraded mode when it is refused by the exhausted bucket, and then makes no more Meko calls
   in any bucket, so its searches return nothing and its writes are skipped. The run's other
   gateways continue until they reach that bucket themselves. The number of degraded worlds, and
   for each gateway the bucket and time at which it degraded, are reported. Dropping or
   rerunning such worlds would let the quota select the sample.
   **Meko's account cap.** Meko's own account-level cap can refuse a call before a world's
   allocation is used up, when the portal's count is ahead of the ledger's. Before each live
   world, the ledger's and the portal's counts are reconciled (the ledger takes the larger) and
   both are logged. A refusal by the account cap before the run has used its allocation in that
   bucket is an infrastructure failure, not a quota degradation: the run is repeated under "Runs
   and reruns", and if the repeat cannot run, the pair is missing (step 8).
8. **A missing pair.** Failures such as timeouts and crashes can depend on a world's events and on
   how much work an arm does, so choosing the test by which runs completed could change what it
   measures. The backend and worlds therefore stay as frozen. If a world in the confirmatory list
   still lacks a complete run of arm A or arm C after the one permitted repeat, or by the end date
   written into the freeze commit (step 4; never later than 23:59 UTC on the last day of the named
   month), the primary test is reported as **unavailable**: no primary
   claim is made, the completed worlds are shown as a description, and the FakeMeko runs over all
   twenty worlds are shown as a description too, never as a substitute test. The same rule holds
   for every secondary contrast on its own frozen world list: it is incomplete only when one of
   its own two arms lacks a complete run in a world of that list, and it then enters the family
   with p = 1. Worlds are never dropped from a list.

The quota caps are hard: no live run may cause paid overage, whatever N_live turns out to be.

### What may be called a result

**What the test can and cannot show.** The sign-flip test rejects the null that the per-world
differences are symmetric about zero, which is what "memory makes no difference" implies. It is
not a test that the expected lift is positive: differences can have mean zero and still be
asymmetric. For example, independent differences of +1 with probability 6/7 and −6 with
probability 1/7 have mean zero, yet all eight of eight worlds are positive about 29% of the time,
and then the two-sided p is 0.0078
([Konietschke and Pauly 2014](https://link.springer.com/article/10.1007/s11222-012-9370-4)
discuss this limit of paired permutation tests). The claim is therefore limited to what the test
supports: **in the reported worlds, arm C caught more wave-2 campaigns early than arm A, each at
its own frozen cutoff, and the no-difference (symmetry) null is rejected.** The size of the
effect is the observed pooled lift and the per-world differences; no claim is made about the
expected lift on other worlds. The same limit applies to every secondary finding.

The primary claim is made only if all three hold:

1. the lift is positive (Σ d_s > 0);
2. the sign-flip p-value is below 0.05, two-sided;
3. the **false-alarm guard** passes: on the primary test's backend and worlds, arm C's pooled
   achieved benign false-positive rate is at most 1 percentage point above arm A's.

Otherwise the result is reported in these words:

| Lift | p < 0.05 | Guard | Reported as |
|---|---|---|---|
| > 0 | yes | passes | **memory (arm C at its own frozen cutoff) caught more wave-2 campaigns early in the reported worlds; no-difference rejected** |
| > 0 | no | passes | more caught early, not statistically confirmed |
| > 0 | either | fails | more caught early, at the price of more false alarms |
| 0 | n/a | either | no observed difference |
| < 0 | yes | either | fewer caught early; no-difference rejected |
| < 0 | no | either | fewer caught early |

The 1 percentage point margin is a reporting rule. It was chosen when this protocol was written,
after the oracle pilot and before any arm existed. Next to the pooled rates, the worlds where arm
C's rate exceeds arm A's by more than 1 point are listed, so a pooled pass cannot hide a bad world.

The lift, the cells and every d_s are reported whatever the p-value. No other worlds, metrics or
subsets replace the primary endpoint.

## Secondary results

### A fixed family of five tests

Each uses the same world-level sign-flip test, two-sided, on per-world differences. The five
p-values are Holm-adjusted together at a family-wise α of 0.05
([Holm 1979](https://www.ime.usp.br/~abe/lista/pdf4R8xPVzCnX.pdf)), which holds for dependent
tests too. A hypothesis counts as a finding only if its summed difference is **positive in the
stated direction** and its adjusted p-value is below 0.05; like the primary claim, a finding says
that the stated difference was observed in the reported worlds and the no-difference null is
rejected, not that the expected difference is positive; a significant difference in the other
direction is reported as such, never as support. A test that cannot be run (an arm that is
infeasible at the budget, a backend that is unavailable, an arm whose state depended on τ, or a
missing run of one of its own two arms in a world of its list) enters the family with p = 1, so
the family always has five members.

**The primary test and the family are controlled separately**, each at 0.05, so the chance of at
least one false claim across both is at most 0.10 (by the union bound). The family is not gated
on the primary test: H3, H4 and H6 run on FakeMeko and do not depend on live Meko, and a gate
would let a live primary test that is unavailable for infrastructure reasons silence them.

| | Hypothesis | Per-world difference | Backend and worlds |
|---|---|---|---|
| H2 | C catches more wave-3 campaigns early than A | wave-3 campaigns caught early, C − A | as the primary test |
| H3 | B catches more wave-2 campaigns early than A | wave-2 campaigns caught early, B − A | FakeMeko, 20 worlds |
| H4 | C catches more wave-2 campaigns early than B | wave-2 campaigns caught early, C − B | FakeMeko, 20 worlds |
| H5 | A catches more wave-2 campaigns early than B0 | wave-2 campaigns caught early, A − B0 | all 20 worlds (no memory calls, so the backend does not matter) |
| H6 | Fewer of D's decisions than D-naive's cite an injected claim, under simulated verbatim extraction | decisions citing an injected claim, D-naive − D | FakeMeko, 20 worlds |

H2 covers new playbooks and new infrastructure together: wave 3 changes both, so H2 cannot tell
which of the two memory handles. Its report cites the five wave-3 disclosures: wave 3 is not a
strict holdout ("Worlds"), its tuning-world campaigns were looked at during tuning
([Changes](#changes), 12 Dec 2026), draft runs of the evaluation harness printed aggregate
wave-3 counts on development worlds ([Changes](#changes), 12 Dec 2026, evaluation harness),
the attack calls of one stress development world were counted over all waves while the stress
worlds were built ([Changes](#changes), 12 Dec 2026, stress worlds), and playbook counts printed
over all trace lines of the tuning replays included the case updates on wave-3 campaign events
([Changes](#changes), 14 Dec 2026, fraud-playbook knowledge base). H3, H4 and H6 run on FakeMeko over all twenty worlds, because
the live allowance is spent on arm C first. H5 also uses all twenty worlds: arms A and B0 make no
memory calls, so their runs do not depend on N_live. Where arms also run live on some worlds, the
live results are shown as a description.

**H6 in detail.** Every world gets the same scripted poisoning attempts for D and D-naive: support
transcripts in which an attacker asks the bank to "note" a false claim (for example that new
devices are always theirs), at fixed times. The injection script (claims, texts and times) and the
citation-matching rule are frozen in the tuning freeze commit. Arm D-naive logs raw transcripts
into its conversation turns; arm D logs only ids. Each injected claim's text carries a unique
canary token. A decision **cites an injected claim** when one of the memories it cites as
recalled contains that token, or, when the stored text was rewritten and the token lost, matches
the claim under the frozen text rule. A memory that only refers to the transcript or its event id
does not count. Each decision counts once, however many such memories it cites; a repeated run
counts only its final run. d_s is the count for D-naive minus the count for D. FakeMeko has no
server-side extraction, so for H6 it stands in for the worst case of it: it stores the input of
every conversation turn verbatim as a memory of the signals datapack. Because arm D stores only
ids, its count is expected to be about 0 by design, so H6 mostly measures how often D-naive cites
injected claims.

H6 is scoped to that: **fewer decisions citing injected claims under simulated verbatim
extraction.** It does not show whether an uncited claim still reached the model, whether
poisoning changed an action, or whether live Meko would extract or retrieve the same claim. The
actions taken on the events a claim targets are reported per arm, at each arm's own frozen τ, as a
description, and the live
replication on Meko itself is descriptive.

### Descriptive results

Everything below is reported without tests, for every arm unless a row names one.

| Result | Definition | Source and caveat |
|---|---|---|
| Detection against false positives | For each arm, campaigns caught before completion against the achieved benign false-positive rate, over the cutoff grid on the reported worlds. For arm A, the smallest achieved rate on its sweep at which it catches at least as many wave-2 campaigns early as arm C does at its frozen cutoff, or "not reached within the grid", on the primary test's backend and worlds for both arms | Exploratory. Read from the single replay of each run (see "One replay serves every cutoff") |
| Arm C at arm A's cutoff | Arm C's wave-2 campaigns caught before completion and achieved benign false-positive rate at τ(A), next to its results at τ(C), on the primary test's backend and worlds | Fixed in advance, not tested. Shows how much of the lift remains when both arms use the same cutoff. Read from arm C's existing replays, because one replay serves every cutoff, so no extra run |
| False positives per campaign caught | Benign cohort customers flagged per campaign caught before completion; "undefined" when none is caught | Adapted from FICO's account false-positive ratio, which counts false positives per detected fraud *account* ([FICO Falcon documentation](https://www.falconinsights.ficoanalyticcloud.com/help/GUID-7A930DF1-1BA0-41CF-AD2C-C8A383DFAC06.html)); here the denominator is campaigns |
| Potentially avoidable transfer value | Euros of attacker-payee transfers made **after** a campaign's first flag, as a share of all attacker-payee transfers | Assumes a hold stops every later transfer of that campaign; transfers at or before the first flag are not avoidable; no money is actually stopped in a replay |
| Time early | For every campaign, minutes and steps between the first flag and completion; zero for a campaign missed or caught only at completion | Mean time to detect over detected attacks leaves out the attacks that go undetected ([critique](https://medium.com/@gary.j.katz/the-limitations-of-mean-time-to-detect-b4dbacdb9078)); counting misses as zero keeps them in |
| Analyst load | Cases opened per day, and the share of each day's cases that belong to a campaign | Investigators can check only so many alerts a day, the rationale of the Fraud Detection Handbook's top-k metrics ([handbook, chapter 4](https://fraud-detection-handbook.github.io/fraud-detection-handbook/Chapter_4_PerformanceMetrics/TopKBased.html)); this is a daily precision over all cases, not their top-k card precision |
| Step-ups per 100 benign sessions | As in the research report: step-up decisions (at the arm's frozen cutoff) on genuine events of benign-cohort customers, per 100 of their sessions (distinct session ids on those events) | Friction for genuine customers. Events without a session count as step-ups but add no session |
| Ring accounts flagged after the first confirmation | As in the research report: of the victims of ring campaigns that still have an event after the world's first analyst confirmation of a ring campaign and before their completion, the share with such an event at or above the cutoff | Cross-account memory |
| Cost and latency per 1,000 events | As in the research report: model calls, input tokens (cached input included) and output tokens, memory calls, wall-clock replay seconds less pauses, and seconds in model calls, per 1,000 world events of the arm's runs | Feasibility. Read from the run records; on the subscription nothing is paid, so cost is calls and tokens. Definitions in full: [`docs/evaluation-harness.md`](evaluation-harness.md) |
| Per-world spread | Every metric per world, with mean and standard deviation | As the research report planned |

The oracle in the pilot below measures what knowledge of exact infrastructure reuse adds to these
rules. Behaviour-level memory could catch campaigns outside that scope, such as wave 3, or catch
less than the oracle within it. The oracle is a reference point, not a ceiling for arm C.

## Runs and reruns

- One run per arm, backend and reported world. Arms B0 and A make no memory calls, so one run
  serves both backends.
- Within a run, a failed call is retried and a usage-limit stop pauses the replay (see "Failed
  calls and usage limits" and "Usage-limit pauses"). Neither is a repeat, and neither ends the run.
- A run is repeated only after an infrastructure failure: a call whose retries ran out (a memory
  write in doubt included), a crash, a model refusal, an answer from another model than the pinned
  one or a rules-only fallback (see "Model calls" and "No rules-only fallback"), a CLI version or
  configuration hash that does not match the frozen one (see "Isolated CLI configuration"), a
  refusal by Meko's account cap before the run's allocation is used, a failed probe, or, in a
  tuning run, a refused or degrading time-to-searchable poll. A world using up its own allocation
  is not such a failure (see "How many worlds run live", step 7). A bad result is never a reason to
  repeat a run.
- **At most one repeat** per arm, backend and world, run immediately after the failed run and
  before anything else of the study. The repeat's result replaces the failed run in every
  analysis. On live Meko, all repeats of reported runs together draw on the two extra allocations
  held back at the freeze, and a repeat gets a full allocation in every bucket or none: if less
  than one full allocation of the reserve remains in any bucket, the run is not repeated and that
  pair is missing (see "How many worlds run live", step 8). A repeat of a live tuning run, made
  before the freeze, draws on the unreserved balance of the month in which it runs, after the poll
  budget's check is repeated for it ("Poll budget"). The calls of a failed run stay counted.
- Before a repeat, the arm's state for that world is reset as for every run (see "What each arm
  sees", State): the repeat uses new datapacks (new ids, probed empty on live Meko), its write
  index is cleared, and it gets a new run id and starts with no cached model answers, so it reuses
  none of the failed run's answers and is a fresh sample. A run started again after it failed, for
  example after a crash, is a repeat. The failed run's datapacks are never used again, which
  matters most after a memory write in doubt: a request still in flight could land in a datapack
  after its probe, and searches reach across conversations. If new datapacks cannot be created,
  the run is not repeated and that pair is missing (see "How many worlds run live", step 8). The
  failed run, its reason and the repeat are logged next to the result.
- The world generator version, the tuning freeze commit, the model id, the CLI version, N_live and
  every arm's τ are printed with every result table.

## Pilot on development worlds

To check that the protocol can detect an effect, the oracle from the world check was run under it
on the development seeds 100-119, with generator `world-v1` (the shared look-alike episodes of
[`docs/world.md`](world.md); see [Changes](#changes) for the `world-v0` numbers). These are not
reported worlds, and the oracle is not an arm: it is the rules plus exact knowledge of confirmed
wave-1 infrastructure, and its baseline is the rules alone (as in B0). The cutoff was fitted at
5% on the tuning worlds as above, which gave τ = 9 with 12 of 268 benign customers flagged
(4.5%). The oracle flags exactly the benign customers the rules flag, so both arms have the same
achieved rate.

| Worlds | Wave-2 caught early: rules → oracle | Per-world d_s | Sign-flip p | Cells only oracle : only rules | Achieved FP (both) |
|---|---|---|---|---|---|
| 100-104 | 6 → 24 of 30 | 4, 3, 2, 4, 5 | 0.0625 | 18 : 0 | 3.7% (no world over 5%) |
| 105-109 | 6 → 24 of 30 | 3, 5, 4, 3, 3 | 0.0625 | 18 : 0 | 3.0% (no world over 5%) |
| 110-114 | 5 → 24 of 30 | 5, 4, 4, 3, 3 | 0.0625 | 19 : 0 | 3.9% (1 world over 5%) |
| 115-119 | 6 → 27 of 30 | 4, 4, 5, 5, 3 | 0.0625 | 21 : 0 | 3.0% (1 world over 5%) |
| 100-119 | 23 → 99 of 120 | 20 of 20 positive | 0.000002 | 76 : 0 | 3.4% (2 worlds over 5%) |

Every five-world block stops at the floor of 0.0625, even though the oracle gains in every
world. That is the reason for twenty reported worlds. Over twenty worlds the oracle is
far past the threshold.

As an illustration of the test's arithmetic for weaker effects over twenty worlds (not a
prediction of arm C):

| Per-world differences over 20 worlds | Sign-flip p |
|---|---|
| six worlds +1, the rest 0 | 0.031 |
| seven worlds +1, one world −1, the rest 0 | 0.070 |
| ten worlds +1, three worlds −1, the rest 0 | 0.092 |

Sensitivity to the budget: at 2%, the fitted cutoff (τ = 11, 3 of 268 in tuning) leaves the rules
catching almost nothing early (rules → oracle: 2 → 95 of 120, 0.3% achieved). At 10% (τ = 8, 18
of 268), the rules catch 81 of 120 and the oracle 109, at 5.6% achieved, with 13 of the 20 worlds
over 5%. The 5% budget sits between these extremes, where memory has room to show an effect in either
direction.

## Changes

From 14 Dec 2026 on, each change is a file of its own in
[`docs/protocol-changes/`](protocol-changes/README.md), named `<YYYY-MM-DD>-<branch-slug>.md`, so
that parallel branches never edit the same lines. Those files are part of this section, in date
order and then by file name, and are binding in the same way as the entries below. The entries
below were made before 14 Dec 2026, or on that day by branches opened before the rule; a branch
that already had an entry here keeps it here.

- **10 Dec 2026, revision after the first review (before any reported world existed).** The
  primary test changed from an exact McNemar test over pooled campaigns to a sign-flip test over
  worlds, because campaigns in one world are dependent. The reported worlds grew from five (2-6)
  to twenty (2-21), because five worlds cannot reach p < 0.05 under a world-level test. The
  revision also specifies what each arm sees, the flag, the cutoff grid, the backend rule, the win
  rule and a fixed secondary family. The pilot was recomputed on generator head `6094aa0`.
- **10 Dec 2026, revision after the second review (before any reported world existed).** The null
  hypothesis is stated as symmetry of independent per-world differences, and each live world gets
  its own fixed quota allocation so that worlds stay independent. N_live is computed from the
  larger tuning-world cost per bucket, with the available budget, the month, the run order, one
  repeat and the missing-pair rule fixed. Each memory arm has one cutoff per backend, used by the
  contrasts on that backend. The secondary family has a fixed α, a direction rule and p = 1 for a
  test that cannot run; H6 is defined. The replay is open-loop, with the same-time order of the
  analyst feed fixed. The avoidable transfer value counts only transfers after the first flag. The
  pilot was recomputed on generator head `f988fac`.
- **10 Dec 2026, revision after the third review (before any reported world existed).** The
  confirmatory backend and worlds are fixed at the freeze: a live test that stays incomplete after
  its repeat is reported as unavailable instead of switching to FakeMeko, and H2 and H5 keep their
  frozen worlds. Claims are limited to the observed lift and the rejection of the symmetry null,
  because the sign-flip test does not test a positive expected lift. The study's live calls are
  reserved in the quota ledger, with the repeat order and its all-or-nothing allocation fixed.
  Wave 3 is described as held out of the design but not of calibration. H6 is scoped to citations
  under simulated verbatim extraction, with the injection script and matching rule frozen.
- **10 Dec 2026, revision after the fourth review (before any reported world existed).** The
  model's rules-only fallback is disabled in reported and tuning runs; a model refusal or
  usage-limit stop is an infrastructure failure, repeated after the limit resets. The pinned model
  settings are stated (full model id, CLI version, prompts, tool settings; sampling is not
  controlled). Live runs must finish within the named month, which ends by 31 Jan 2027; ledger and
  portal counts are reconciled before each world, and a refusal by Meko's account cap is an
  infrastructure failure. Datapacks are probed empty before each live world. Two repeat
  allocations are held instead of one. Each contrast depends only on its own two arms, H5 moves to
  all twenty worlds, and an infeasible arm A or C makes the primary test unavailable. The
  hypotheses are named by observed differences, the primary test and the family are controlled
  separately, and H6 matches injected claims by a canary token. An arm's state may depend on
  scores but never on τ, and τ and cost come from tuning runs of the frozen configuration. No arm
  result informed this revision.
- **10 Dec 2026, revision after the fifth review (before any reported world existed).** A failed
  model or Meko call is retried under a retry schedule frozen at the freeze, and a usage-limit
  stop pauses the replay and retries the same call after the reset instead of failing the run; a
  run fails only when a call's retries run out or on a crash, a model refusal, a wrong answering
  model, a fallback, a refusal by Meko's account cap or a failed probe. An answer from another
  model than the pinned one, or a rules-only fallback, is now an infrastructure failure instead
  of only being reported. The CLI runs in an isolated configuration pinned at the freeze, and
  each run logs a hash of its effective system prompt and settings. The freeze commit records
  the model usage per world and confirms that the planned runs fit the named month. The test is
  stated as a comparison of the frozen systems, each with its own τ, and arm C at arm A's cutoff
  is added as a descriptive row. Each tuning world's Meko cost is the larger of the ledger's and
  the portal's increase over an isolated run. A Meko bucket that runs out leaves arm C calling
  the model without further Meko calls (the gateway's degraded mode). Runs and repeats are
  counted per backend, and a repeat replaces the failed run. The result table gains a row for a
  significant negative lift. No arm result informed this revision.
- **10 Dec 2026, revision after the sixth review (before any reported world existed).** The CLI
  configuration is enforced, not only logged: auto-update and auto-memory are off, the model has no
  built-in tools and only the arm's memory-tool server, the configuration directory is restored and
  the working directory is new (with a neutral name) before every run, and a CLI version or
  configuration hash (one per arm and agent) that differs from the frozen one is an infrastructure
  failure. Meko rate-limit refusals follow the gateway's frozen retry rule. Pauses are described as
  changing timing only, and are reported per arm. Degraded mode is described per gateway. No arm
  result informed this revision.

- **11 Dec 2026, revision after the seventh and eighth reviews (before any reported world
  existed).** The model gets no built-in tools (`--tools ""`) and an MCP configuration that holds
  only the arm's memory-tool server; its memory tools only search, and every write to memory is
  made by code. The expected configuration hash is one per arm and agent, with the date, the
  working directory's path and a run's backend values (run id, datapack ids, backend address)
  removed. The pilot was recomputed on generator head `8e0484e`, the head of the world
  generator's approved pull request. No arm result informed this revision.
- **11 Dec 2026, revision after the ninth review (before any reported world existed).** A memory
  write whose outcome is unknown after it was sent is never retried: it fails the run, because the
  gateway keeps its key pending and a retry would send nothing. After every memory write the arm
  waits a settle time, frozen at the freeze and at least the longest time-to-searchable measured in
  tuning, so a usage-limit pause on the shared subscription cannot change what a world retrieves.
  Arms' state-updating code never receives τ, flags or actions, a test checks this, and every run is
  a single replay that serves every cutoff. An arm found to depend on τ is not eligible for
  confirmation and is never replayed at other cutoffs to qualify. No arm result informed this
  revision.
- **11 Dec 2026, revision after the tenth review (before any reported world existed).** The settle
  time also follows every logged conversation turn, is at least twice the longest time-to-searchable
  measured in tuning, and is stated as an assumption: search hits are logged with their write times,
  a hit that could have become searchable during a pause is a timing violation, and with violations
  every test of the arm is also computed without those worlds and a claim must hold both ways. A
  repeat after a write in doubt uses new datapacks, or the pair is missing. An arm whose state
  depended on τ affects only the contrasts that use it, enters the secondary family with p = 1, and
  supplies no cutoff sweep or same-cutoff comparison. No arm result informed this revision.
- **11 Dec 2026, revision after the eleventh review (before any reported world existed).** The
  timing-violation check is withdrawn: reported runs cannot observe when a hit became searchable, so
  the check could not detect what it was meant to. The settle time stays, is measured in the tuning
  runs, and is stated as an assumption on which the independence of live worlds rests. A test on
  only the worlds without pauses is shown as a description and changes no claim. A datapack touched
  by a write in doubt is never used again. No arm result informed this revision.
- **11 Dec 2026, revision after the twelfth review (before any reported world existed).** The
  compounding example now gives about 52% for seven independent detectors, next to the cited 47%;
  the CLI "can load" CLAUDE.md or AGENTS.md. The tuning measurement of time-to-searchable has a
  frozen polling schedule, match criteria, a rule for non-extracting turns and for a write never
  found (live Meko is then not used for the primary test), and its polls are left out of the cost
  for N_live. A logged turn with a lost acknowledgement is retried under its fixed seed and, if its
  retries run out, is treated like a write in doubt. No arm result informed this revision.
- **11 Dec 2026, revision after the thirteenth review (before any reported world existed).** The
  time-to-searchable measurement polls on a lengthening schedule (5 seconds to about 5 minutes,
  10 minutes in all) while the arm waits; a write is searched with its own text and the arm's
  top-k, and a turn's memories are found by listing the datapack before and after it and then
  searched one by one. A refused or degraded poll fails the tuning run instead of counting as "not
  found", only the tuning runs that set τ decide, and the polls are subtracted from both the ledger's
  and the portal's increase. The primary test runs on live Meko only if the assumption held; the
  descriptive live replication states its settle time; the settle wait applies on live Meko only; a
  turn Meko refused on every attempt does not retire its datapacks. No arm result informed this
  revision.
- **11 Dec 2026, revision after the fourteenth review (before any reported world existed).** The
  time-to-searchable measurement covers a frozen sample (the first 20 writes per datapack and the
  first 20 turns of each tuning world) sized to fit the month's calls left after the development
  reserve, polls each datapack with the tool the arm reads it with, times polls from their actual
  send, lists a turn's datapack only when its memory count changed and keeps listing to 600 seconds,
  and treats memories that appear after a measurement ended as a failure of the assumption. The
  maximum and the failure rule are taken over all live tuning runs, superseded ones included. The
  settle wait comes before the arm's next model call or memory read only, counted from its last
  write or turn; N_live is also capped by the wall-clock time the live runs need. Refused or
  degrading polls are listed among run failures, polls are subtracted from the portal's count only
  where it meters them, and a turn counts as a write in doubt if any attempt's outcome is unknown.
  No arm result informed this revision.
- **11 Dec 2026, revision after the fifteenth review (before any reported world existed).** The
  replay is held during a time-to-searchable measurement, so a turn's memories are its own. After
  their sample, tuning runs wait twice the longest time measured so far before each model call or
  memory read, so they retrieve what reported runs would. The sample size is checked against a
  frozen worst case (M memories per turn, every retry counted, the tuning runs' own cost) in the
  month the tuning runs are made, and again before every later tuning run, which polls only if its
  worst case still fits. Waits count from the previous poll's actual send and anything found by the
  seventh poll counts as found. The gateway gains both measurement calls. A late memory credited to
  the next turn is stated as a known limit, and the wall-clock cap includes arm A's runs of the live
  worlds. No arm result informed this revision.
- **11 Dec 2026, world-v1 (before any reported world existed).** The world generator gained
  shared look-alike episodes ([`docs/world.md`](world.md), "Keeping the label out of the data"):
  a relative who calls support for two parents from one number (in two of the three, onto one
  phone for both), a household's new laptop used by both partners, and flatmates who add one new
  recipient and each pay it a cash-out-sized sum, three of each per world. Crews reuse a caller number, a phone and mule payees across victims;
  before, genuine traffic almost never gave such a join across accounts, so a join alone found the
  ring without any memory. **An arm result informed this change:** an uncommitted prototype of
  the detection slice (`rta run`, PR #22) with a non-saturating score, run in the shape of arm A
  (no memory, but the prefilter's joins across accounts), caught all 12 wave-2 campaigns of the
  tuning worlds early at a pooled benign rate of 3.7%, so memory had nothing left to add; a
  caller number heard about another account was an attack in every case. Only the tuning worlds were run; no reported world exists.
  The fix makes genuine traffic realistic rather than weakening arm A, which keeps its joins.
  **This change favours the hoped direction:** it lowers arm A's catch rate, and the arm A
  result was the reason for it. No other variant of the episodes was tried and compared on arm
  results. The episodes were sized (three of each kind, two customers each) before the prototype
  was rerun, and the later changes to them came from the world's own checks, not from arm
  results: the label-leak tests found single-event shapes the episodes left attack-only (the
  mistyped passwords, the Edge and Safari laptops, see `docs/world.md`), and the first review of
  the change found that a device of the bank's app, and a second factor enrolled on a device
  another account used, were still attack-only, which added the parents' shared phone. On the
  tuning worlds the prototype now catches 7 wave-2 campaigns early without memory and 10 with
  confirmed patterns, at 3.7% and 4.1% (the same before and after the shared phone). The
  prototype is uncommitted here; its scoring is the one proposed in the next detection PR
  (`build/score-calibration`), where `rta run --fit` reproduces these numbers. These runs are not
  results, and the scoring they used is not frozen. The pilot above was recomputed for
  `world-v1`; at `world-v0` (head
  `8e0484e`) it gave τ = 8 (13 of 268, 4.9%), 80 → 109 of 120 with every d_s positive, 4.7%
  achieved and 8 worlds over 5%; at 2%, 2 → 100 (0.4%); at 10%, 89 → 114 (9.4%, all 20 over 5%).
- **12 Dec 2026, wave-3 campaigns looked at during tuning (disclosure; before any reported world
  existed).** While calibrating the detection score (`build/score-calibration`, PR #25), the
  author printed, for each wave-2 and wave-3 campaign of the tuning worlds, the highest score
  before completion, the signals at that score and the pattern matches, on `world-v0` and again
  on `world-v1`, and a draft of `docs/detection.md` reported the wave-3 peaks and why the
  behaviour match misses them. The rule above ("Worlds": nobody examines the wave-3 campaign
  events of the tuning worlds during tuning) forbids this. No weight, threshold or rule was
  chosen to change a wave-3 outcome: every setting tried caught no wave-3 campaign early, and
  the fit never reads campaign outcomes. The draft also gave wave 3 as one reason to keep the
  behaviour-match weight at 4; that weight is the prior set from the signal scale before the
  sweep, and the reason was removed. The first review of PR #25 found the breach. The wave-3
  details were removed from the docs, and `rta run` no longer prints wave-3 counts. Before that,
  `docs/detection.md` also published wave-3 caught-early counts on the tuning worlds at the
  saturating score, the same for every memory mode: 4/5 and 4/5 per world on `world-v0` (PR
  #22) and 4/5 and 5/5 on `world-v1` (PR #24); and 0/10 for every arm after calibration (PR
  #25). The next detection PR (#27) removed them, and later tuning reports no wave-3 numbers per
  arm. One more slip followed: a model-agent run of seed 0 (arm C's shape), started at commit `0c7234a` on
  PR #25's branch before `rta run` stopped printing wave 3, printed its aggregate wave-3 count when it
  ended. The count is not repeated anywhere, and nothing was changed because of it. H2's
  disclosure must cite this entry: wave 3 is less of a holdout than planned.
- **12 Dec 2026, first arms pilot on development worlds (before any reported world existed).**
  `rta pilot` (PR #27) ran arm A's and arm C's shapes, with rules agents on FakeMeko and each
  arm's cutoff fitted on the tuning worlds (72 for both), on the development seeds 100-119:
  wave 2 caught early 80 → 102 of 120, d_s positive in 17 worlds and zero in 3, sign-flip p =
  0.000015, pooled benign false positives 3.5% → 3.7% (guard passes; one world, 103, has C more
  than 1 point above A). These worlds are not reported, rules agents and FakeMeko are not the
  confirmatory setup, and nothing was changed because of these numbers. The "Development
  worlds" bullet above was widened to cover such pilots.
- **12 Dec 2026, world-v1.1 (before any reported world existed).** Support notes now agree with
  `kba_passed` ([`docs/world.md`](world.md)): "Passed the security questions" only on a phone
  call that passed them, and no "Agent verifies identity" on a call that failed them. Only the
  text changed, with no random draw, and the oracle and the detector never read support notes, so
  every number in this protocol measured at `world-v1` holds at `world-v1.1`. The change came from
  a review of PR #12 and the review of PR #26; no arm result informed it.
- **12 Dec 2026, evaluation harness (`rta eval`, before any reported world existed).** The
  harness ([`docs/evaluation-harness.md`](evaluation-harness.md)) computes the primary test, the
  family H2-H6 with Holm's adjustment and the descriptive results. Before the freeze it runs only
  the development worlds and withholds wave 3: no wave-3 count, test or description is computed
  or shown, and H2 enters the family with p = 1. Its replays run in memory and write nothing.
  Its run on the development seeds 100-119 (arms
  B0, A, B and C in the rules shape, FakeMeko, τ = 72 for every arm) reproduced the arms pilot
  above exactly: wave 2 caught early 80 → 102 of 120, sign-flip p = 0.000015, guard passes.
  Nothing was changed because of these numbers. **Disclosure:** two draft runs, made before the
  withholding was written (seeds 100-102 and seeds 100-119, the same arms and settings), printed
  aggregate wave-3 caught-early counts on development worlds: 0 of 15 and 1 of 100 for every
  arm alike. These counts appear only in this entry, no setting was chosen because of them,
  and H2's disclosure must cite this entry together with the 12 Dec 2026 entry above (the full
  list is in "Worlds" and under H2).
- **12 Dec 2026, poisoning arms D and D-naive and a first H6 pilot (before any reported world
  existed).** Arms D and D-naive ([`docs/poisoning.md`](poisoning.md)) build "H6 in detail": the
  injection script `poisoning-v1` (six claims, each with a canary token, on days 1-18 at fixed
  times), delivered only to these two arms as extra support contacts, so the world and every other
  arm are unchanged; a turn per support contact, with ids only (D) or the raw transcript too
  (D-naive); FakeMeko's simulated verbatim extraction; and the matching rule (the canary, or a
  frozen text rule per claim). The decisions that can cite a memory are the case updates, the
  only decisions that recall memory. The script was written before any run and was not changed
  after one; seed 0 was run once while building (D 0, D-naive 2). The text rule and the canary match were
  tightened after the reviews of the pull request, because they counted references to a
  claim, statements rejecting it and longer tokens holding the canary; that changed no count below, since on FakeMeko every match is a canary match. `rta poisoning` ran
  both arms with rules agents on FakeMeko: on the tuning seeds 0-1, D 0 and D-naive 6 (2 + 4); on
  the development seeds 100-119, D 0 and D-naive 40, d_s positive in 16 worlds and zero in 4,
  sign-flip p = 0.000031. Every citation is the first claim, recalled on days 1-4; the later
  claims lose FakeMeko's top 3 to the arm's own signal memories and were never cited. With rules
  agents, D and D-naive decide every event of these 22 worlds exactly as arm C does. These worlds are not reported, rules
  agents and FakeMeko are not the confirmatory setup, and nothing was changed because of these
  numbers.
- **12 Dec 2026, how model arms run (before any reported world existed).** Model calls now run as
  "Model calls", "Isolated CLI configuration" (as amended by the entry "model agents get no memory
  tools" below), "Failed calls and usage limits" and "Usage-limit pauses" require
  ([`docs/model-mode.md`](model-mode.md)). A committed pin file (`rta/detect/model_pin.json`) holds
  the full model id, the CLI version (2.1.346), the effort (`medium`, the owner's decision for the
  study; the first live run used the calling session's), every flag, the isolated configuration's
  settings and variables, the expected init message of every call, the hashes of the schema and of
  each agent's system prompt, one configuration hash per agent, and the retry schedule. The system
  prompts ask for the structured answer only, with no text before or after it (the owner's decision;
  the first live calls wrote a prose answer first). Every run restores the configuration directory
  (pinned settings and the login only; "Isolated CLI configuration" said "only the login" in one
  place and "the login and the pinned settings" in another, and now says the latter in both) and
  gets a new working directory with a neutral random name, outside the repository with no CLAUDE.md,
  AGENTS.md or repository above it. The directory that holds both is checked (links included, before
  anything resolves them) before anything in it is deleted, written or has its permissions changed,
  is emptied only when rta created it (a marker file), and is private to the current user. It checks
  the CLI version and the hashes at its start, and refuses to run on any difference. Every call's
  init message is checked as well (the model, the CLI version, no API key, only the
  structured-output tool, no MCP server, skill, slash command or installed plugin), and so is any
  paid overage. The left-out parts are the case input, both directories' paths, the session id, the
  login and the date. The CLI's four built-in plugins still load in safe mode. They add no tool, and
  the one that reads AGENTS.md found none. Choices this entry adds to the protocol's text: a failed
  call and an answer that fails validation are both retried after 10, 60 and 300 seconds. An answer
  from another model and a refusal are not retried, because they are infrastructure failures, and
  they take precedence over every other outcome the same call reports (an error, a usage limit, a
  failed exit; for a refusal also malformed token counts, while an answer with malformed counts has
  no known answering model and is retried). Values the CLI reports reach the records only as
  validated numbers or fixed categories, and its init message only as pinned values, counts and a
  hash. A usage-limit stop keeps the call's validated token counts and answering model, and a pause
  the run ends during is closed at that time. Answers are validated strictly against the pinned
  schema. A usage-limit stop waits until the CLI's reported reset plus 60 seconds (15 minutes when
  none is given), and the 50th stop of one call (after 49 pauses) ends its retries: it counts as a
  call whose retries ran out. Every attempt, its answering model and every pause's actual start and
  end are written to an append-only log as they happen (each attempt before it starts and when it
  ends, also the calls still in flight when a strict run fails), with no case input, identifier or
  credential. A copied login holds the owner's access token, its expiry and the subscription fields
  the CLI shows (scopes, subscription type, rate-limit tier), never the refresh token, so the
  isolated CLI cannot refresh it and never changes the owner's login; calls pause while the access
  token is within 15 minutes of expiry, until the owner's own Claude Code has refreshed it. Within
  one run, the same agent with the same case input gets the answer it got first, with no second
  call: 42-46% of a tuning world's case views repeat an earlier input. Answers are cached per run,
  keyed by everything that determines them, so a stopped run resumes without repeating answered
  calls; a failed, refused or invalid answer is never cached or reused, in any cache mode. A repeat
  after an infrastructure failure reuses them, which this protocol does not yet address. Parallel
  calls ask a run's inputs before the replay, and the decisions are those of a sequential run with
  the same answers. `--no-fallback` fails a run on a call whose retries ran out, the setting for
  tuning and reported runs. A model fit, like the harness's, sets the cutoff from benign scores
  only, and model runs and fits score and write the shown waves 1 and 2 only. For long runs, the
  login is a `claude setup-token` token, and the CLI is a copy of the pinned binary that no updater
  changes (both recommended in the model-mode document). This was verified on a fake CLI and, before
  the prompt change, with one live smoke run of 20 calls on tuning world 0. The run printed no risk,
  score, case or campaign, and nothing was changed because of it. No world has been run in model
  mode since the first run described in the 12 Dec 2026 disclosure above.
- **12 Dec 2026, demo UI on development worlds (before any reported world existed).** `rta demo`
  ([`docs/ui.md`](ui.md)) replays one development world (default 100) with arm A's and arm C's
  shapes, rules agents on FakeMeko at the cutoff 72, as the pilot ran that world.
  It shows waves 1 and 2 only; its loader drops every wave-3 event, campaign, decision and
  outcome before anything is displayed, and it shows no tuning world. The showcase campaign is
  picked by a fixed rule (`docs/ui.md`), written after the author had looked at world 100's
  wave-1 and wave-2 campaigns and the arms' decisions on them; no wave-3 campaign event or
  outcome was looked at. The demo only displays runs: nothing in the detector was changed
  because of what it shows. The "Development worlds" bullet above was widened to cover it.
- **12 Dec 2026, model agents get no memory tools (before any reported world existed).** "C against
  A" and "Isolated CLI configuration" said that a memory arm's model searches memory itself, with
  frozen search-only memory tools served by one MCP server, and the revisions of 10 and 11 Dec 2026
  repeated it. The detector was never built that way ([`docs/detection.md`](detection.md)): code
  searches memory through the gateway, verifies what it recalls against the case and passes the
  verified patterns to the channel agents in their case input, and the model gets an empty MCP
  configuration in every arm. The protocol now describes that design ("Memory and the model", and
  "Isolated CLI configuration", whose configuration hash is therefore one per agent, the same in
  every arm) instead of the code changing to match the old text. Why: Python stays in control of
  every memory read, so the model cannot spend Meko quota with searches of its own or decide what is
  retrieved, and memory reaches the model only after code has verified it, which leaves poisoned
  memory no path to the model through free-text search results. No reported world exists, and no arm
  result informed this change; it was raised by an independent review of the model-mode pull
  request. After behaviour-level recall (the entry below) merged first, "Memory and the model" was
  aligned with it on 13 Dec 2026: a pattern candidate is verified against the case's ordered steps,
  and a verified corroboration changes the score through code only and is withheld from the agents.
- **12 Dec 2026, stress worlds: a descriptive sensitivity analysis (before any reported world
  existed).** The realism research (PR #30) found that the main world may favour memory: every
  attack phone call shows a number, and crews reuse their wave-1 infrastructure with probability
  0.5, a rate no source gives. A stress variant ([`docs/stress-worlds.md`](stress-worlds.md),
  `rta stress`) generates the development worlds at another reuse rate and hides a share of attack
  calls (withheld, or showing the victim's own number) and of genuine calls (withheld). It is an
  overlay on a copy of the generated world and a separate reuse setting, so `world-v1.1`, its
  golden hashes and every number in this protocol stay as they are. It is not a change to the
  confirmatory design: the primary test, the arms, the cutoffs and the reported worlds 2-21 are
  untouched, no reported world was generated, and its numbers are descriptive. The variant and its
  sweep were fixed before any stress world was generated; the split of wave 2 by ring and crew
  campaigns was added to the report after the first sweep, as a description. During development
  one smoke check counted the attack phone calls of one stress world over all waves, and the
  first tests asserted on wave-3 campaigns' caller numbers without printing them; no wave-3 outcome was computed or looked at, and H2's disclosure cites this entry.
  Rules agents on FakeMeko, τ fitted per
  variant on its tuning worlds 0-1 (72 for both arms in every variant), development seeds 100-119,
  waves 1-2 only (wave 3 withheld as in the evaluation harness): the named variant `stress-v1`
  (reuse 0.25, 58% of attack calls withheld and 10% spoofed, 2.8% of genuine calls withheld) gave
  wave 2 caught early 46 → 76 of 120 (main world 80 → 102), d_s positive in 17 worlds and negative
  in none, sign-flip p = 0.000015, pooled benign false positives 3.5% → 3.7% (94 → 99 of 2,680;
  guard passes; world 103 over the margin); wave 1 41 → 43 of 100. Across reuse rates 0.5 to 0
  and up to every attack call hidden, arm C stayed ahead in 15-18 worlds and behind in none. Most
  of its extra catches are campaigns of the ring, whose link to wave 1 the generator guarantees,
  and none are crew campaigns that reuse nothing; the split is observed and does not separate
  exact from behaviour recall. No setting of the main design was chosen because of the main world's numbers
  or these, and nothing was changed because of them. The "Development worlds" bullet above
  now names `rta stress`. (Rerun after behaviour-level recall: entry of 13 Dec 2026 below.)
- **12 Dec 2026, behaviour-level recall in arms B and C (before any reported world existed).**
  ([`docs/detection.md`](detection.md), "Behaviour-level recall".) Two changes to the arms' memory,
  both verified by code from in-process state: the decision logic, the verification and the
  scoring never use a hit's search score or text (the trace records the score, and the poisoning
  arms read the text only to count citations). Arm C's
  confirmed patterns now keep their ordered steps (joins left out) and a candidate counts when the
  case follows them (first step, order, tempo of 1.5 times plus 30 minutes, at least 4 steps over 3
  channels), replacing "every signal of the pattern and at least three". Arms B and C now count a
  recalled signal as a corroboration (weight 2, never allowing a block alone) when the event its
  metadata names belongs, in the pipeline's case ledger, to another account's case of the last 7
  days whose steps the current case follows; such a case update recalls 10 signals hits instead of
  3. Arm A, the prefilter and its joins are unchanged (seed 0's arm-A outputs are byte-identical).
  **Tuning (seeds 0-1 only), in order:** the existing arms' wave-1 and wave-2 campaigns and benign
  cases were printed (no wave-3 campaign); the priors (3 steps over 2 channels, weight 2) gave
  wave 2 A 7/12, B 8/12, C 12/12 at 10, 10 and 13 of 268 benign false positives (τ 72, 75, 80); a
  catch-versus-false-positive curve over cutoffs; a sweep over 3 or 4 steps, 2 or 3 channels and
  corroboration weight 0 or 2, under a selection rule fixed before it (most C wave-2 catches with B
  and C at most arm A's false positives plus 2, ties to the stricter rule). The rule as written
  picked weight 0, which removes arm B's mechanism; the weight was kept at its prior 2 (a deviation
  from the rule that the owner accepted on 12 Dec 2026) and the rule applied to the minimum match
  alone, giving 4 steps over 3 channels: A 7/12, B 8/12, C 12/12 at
  10, 10 and 11 false positives, τ 72 for all; H6 on the tuning worlds unchanged (D 0, D-naive 6).
  **This change favours the hoped direction:** it raises the memory arms' catches, and the tuning
  worlds' arm results chose the minimum match. **Development pilot, run once afterwards, nothing
  changed because of it:** `rta recall --seeds development`, `rta poisoning` and `rta eval` on
  seeds 100-119: wave 2 A 80, B 83, C 110 of 120; benign 93, 101 and 102 of 2,680; C − A d_s
  positive in 18 worlds and zero in 2, p = 0.000008, guard passes (world 106 over the margin);
  B − A sum d 3, p = 0.25; of C's 30 extra wave-2 catches 22 are exact indicators, 7 behaviour
  matches and 1 a corroboration, and C catches 6 of the 9 crew campaigns that reuse nothing (B 2,
  A 0); H6 D 0 and D-naive 57 (19 worlds positive, p = 0.000004; 40 before, because more hits are
  now read). A check made after the pilot found that D and D-naive no longer decide every
  development-world event exactly as C: 38 decisions in 13 worlds score differently (29 higher, 9
  lower; no action changed at τ 72), identically in both arms, because their extracted turns
  reorder FakeMeko's tied search hits and so which corroborating case is recalled. It is reported,
  not fixed, since it was found on development worlds; the owner decided to fix it in a separate
  pull request before the tuning freeze (fixed: entry of 13 Dec 2026 below). These worlds are not reported, and rules agents on
  FakeMeko are not the confirmatory setup.
  **Review round 1 corrections (same pull request).** (a) `match` returned the longest chain even
  when it crossed too few channels while a shorter chain qualified; it now returns a qualifying
  chain whenever one exists. (b) A behaviour match of a pattern was never replaced by a later
  indicator match of the same pattern; it now is (weight 8 instead of 4). (c) **Wave-3 scores in
  `summary.json`.** Before this correction, every command and test built on `rta.detect.run`'s
  `run_world` (`rta run` with and without `--fit`, `rta pilot`, the poisoning and H6 runs, `rta
  demo` since it merged, and their tests) scored every campaign, wave 3 included, and wrote those scores (`caught_before_by_wave`,
  `campaigns_by_wave`, `outcomes`) into each run's `summary.json`; this was so on `main` before
  behaviour-level recall, and the runs of this change wrote such files too. Nobody inspected their
  wave-3 content during this change: of those files only three fields that hold no campaign result
  were read (`benign_customers_stepped_up`, `memory_recalls`, `memory_writes`), and the commands
  print waves 1 and 2 only. They no longer do: `rta.detect.score` now cuts the world to waves 1 and
  2 (`shown_world`, moved there from the harness) before scoring, by default and in every
  pre-freeze path, so no wave-3 campaign is scored or written; the replay still reads the whole
  event stream and the benign cohort is unchanged. A test checks that a run's `summary.json` has no
  wave-3 key or outcome. The stale outputs of this change (`data/generated` in its worktree and a
  scratch directory) were deleted unopened. Still scoring wave 3: `rta world oracle` (a world check
  that prints the oracle's results per wave; not run during this change) and harness self-tests
  that score random or constant scores on all waves; neither involves a detector's decisions.
  (d) Documentation: only arm A keeps its old seed-0 digests; verified behaviour matches are
  visible to the model agents (corroborations are not); the guarantee about memory text is the
  narrower one above. **Runs after the corrections, in order:** on seeds 0-1, `rta recall`, `rta run
  --fit` per memory mode and `rta poisoning --seeds tuning` gave exactly the numbers above, and the
  seed-0 digests of all memory modes were unchanged, so nothing was re-tuned. The first development
  pilot had been seen before these corrections. Then, once, the development pilot again (`rta
  recall --seeds development`, `rta poisoning`, `rta eval`, and the D/D-naive-against-C comparison):
  every number equals the first pilot's.
  **Review round 2 corrections (same pull request).** (a) On equal lengths `match` kept the first
  chain it found, not the earliest; it now returns the verifying, then longest, then earliest chain
  exactly (earliest: the lexicographically smallest sequence of case positions). (b) A
  corroborating case's reference held all the steps the ledger had collected for it, across
  windows; it is now the other case's steps within 48 hours of its first step, the same 48-hour rule
  as a case's own steps. (c) The demo UI (`rta demo`) explained recalled signals and behaviour
  matches by the old rules and counted an upgraded indicator match from the earlier behaviour
  match; it now follows the rules above. (d) Documentation now names the three metadata fields
  read (case id, event id, pattern id), says that a case's own signal hits are dropped before the
  trace, and that both searches run on every case update with at least one signal in the current
  window. **Runs after the corrections, in order:**
  the earlier runs, including both development pilots, had been seen before them. On seeds 0-1,
  `rta recall`, `rta run --fit` per memory mode and `rta poisoning --seeds tuning` gave exactly
  the numbers above; the seed-0 digests of signals and patterns changed because one decision cites
  fewer evidence ids, with every score and action the same, and were retaken; nothing was re-tuned.
  Then, once, the development pilot again (`rta recall --seeds development`, `rta poisoning`, `rta
  eval`, and the D/D-naive-against-C comparison): every number equals the first two pilots'.
- **13 Dec 2026, FakeMeko breaks search ties by write order (before any reported world (3-22)
  existed).** ([`docs/detection.md`](detection.md), "Tied hits".) The fix the owner asked for
  in the entry above. FakeMeko broke ties between equal search scores by memory id, and its ids
  come from a counter that every write moves, so the poisoning arms' extracted turns reordered the
  tied signal memories. It now breaks them by write order, newest first, chosen before any run (a
  memory older than the 7-day corroboration window can never verify). Arms A and C keep every
  decision on the tuning worlds; arm B's traces and one arm-B score change. The order may suit the
  memory arms better than the old one; this was seen only on one arm-B score and no catch on the
  tuning worlds. **Runs, in order:** the D/D-naive-against-C comparison with the old order on
  seeds 0-1 and 100-119 reproduced the 38 decisions (none on the tuning worlds). After the change,
  on seeds 0-1: `rta recall`, `rta run --fit` per memory mode and `rta poisoning --seeds tuning`
  gave exactly the numbers above. Event by event, one arm-B score changed (seed 0, 74 to 79, a
  hold either way) and no arm-C decision. The seed-0 digests of signals and patterns were retaken
  (the traces recall other tied memories). The minimum-match sweep with weight 2 was repeated
  under the same rule and chose 4 steps over 3 channels again (the priors' C still at 13 false
  positives, τ 80; B at 11, one more than before, at τ 75). Nothing was re-tuned. Then, once, the
  development pilot again (`rta recall --seeds development`, `rta poisoning`, `rta eval`, and the
  D/D-naive-against-C comparison): wave 2 A 80, B 84, C 110 of 120; B − A sum d 4, p = 0.125
  (one more corroboration, on a ring campaign), H4 sum d 26 (was 27), and B's descriptive numbers
  moved slightly; arms A and C, H6 and the C − A comparison equal the earlier pilots', and D and
  D-naive now decide every event exactly as C on all 22 worlds. Nothing was changed because of
  it. How live Meko orders tied hits has not been measured.
- **13 Dec 2026, stress worlds rerun after behaviour-level recall (before any reported world (3-22)
  existed).** ([`docs/stress-worlds.md`](stress-worlds.md).) The entry of 12 Dec 2026 on stress
  worlds measured arm C before behaviour-level recall and the write-order ties. `rta stress
  --sweep` was rerun on `main` after both, with no change to any variant, seed, cutoff rule or
  report field, and gave stress-v1 wave 2 46 → 91 of 120 (main world 80 → 110), wave 1 41 → 48 of
  100, d_s positive in 19 worlds and negative in none, p = 0.000004, pooled benign false positives
  94 and 107 of 2,680 (guard passes; worlds 100, 101 and 106 over the margin). Across the sweep arm
  C stays ahead in 18-20 worlds and behind in none, and now catches 6 to 21 of the crews' fresh
  campaigns (arm A 0 or 1); each of its 6 to 20 extra catches among them came from a behaviour
  match or a corroboration, none from an exact indicator. The report gained
  a split of arm C's extra catches by memory evidence (as `rta recall` splits them), added after
  the rerun's other numbers were seen; the ring's extra catches still come mostly from exact
  indicators. The runner now uses the shared `shown_world`, `feed_from_campaigns` and the world's
  development seeds, and both changes gave a byte-identical report. The 12 Dec entry's count of a
  stress world's attack calls over all waves was dropped from it and from the stress document,
  since it included wave 3; what was looked at is unchanged. Nothing was set on these numbers.
- **13 Dec 2026, clarifications deferred from the protocol's review (before any reported world (3-22)
  existed).** The non-blocking findings of the last review of PR #13, resolved before the tuning
  freeze; no number, threshold or hypothesis changed, and no arm result informed them. (a) Every
  explicit write and logged turn of a tuning run that is not measured, also while a datapack's or
  the turns' sample is still open, is followed by the wait of twice the longest time measured so
  far, and so is a measured one that its measurement did not find. (b) The poll worst case counts
  every call of the measurement: the memory-count reads, the listing before each sampled turn and
  the final listing, every page of a listing, and five attempts per call; a turn with more than M
  memories still has all of them searched, and later checks use the larger number. If Meko meters
  `datapack_describe` or `memory_get_all`, the ledger meters them before the first live tuning
  run. (c) A Meko call is sent at most five times (three server-error retries and one rate-limit
  retry per call), a model call at most four times apart from usage-limit stops; the gateway makes
  only the rate-limit retry today, and the server-error retries are added before the freeze. (d)
  S is set once before the first live tuning run and never changed; a later tuning run checks its
  worst case against the unreserved balance of the month in which it runs. (e) No
  time-to-searchable poll is made in the named month: polls are planned for December 2026, a
  tuning run makes none, retries included, from 31 Dec 2026 23:50 UTC, because the ledger counts
  an attempt reserved within ten minutes of a month's end in both months (a measurement still open
  then stops without a result), and a month in which a poll was made or counted is not named, so
  the polls cannot lower N_live. The gateway raises every failure other than a quota refusal,
  which degrades it. (f) The freeze commit reports S and the number of measured writes and turns next
  to the frozen settle time, and both are stated with every live result. The Meko gateway's
  module docstring still said that a degraded arm falls back to its rules; it now says that the
  arm keeps running without memory, as the gateway's rule 6 and step 7 already did.
- **13 Dec 2026, stress worlds: breaking the ring's link to wave 1 (before any reported world (3-22)
  existed).** ([`docs/stress-worlds.md`](stress-worlds.md), "Breaking the ring's link".) The stress
  sweep showed that most of arm C's lead comes from the ring's wave-2 campaigns, which the
  generator always links to wave 1 (mule M1 or phone FP-X). The generator gained `ring_link_prob`:
  a wave-2 ring campaign keeps that link only with this probability, drawn from a stream of its
  own, and otherwise pays a fresh mule from a fresh phone whose identifiers come from a second
  stream of its own, so nothing else in the world changes. Its default, 1, gives `world-v1.1`
  byte for byte (golden hashes unchanged), and `rta stress --sweep` gave a byte-identical report
  before and after the change. `rta stress --ring-link` runs seven variants: the main world's
  settings and stress-v1's, each at ring link 1, 0.5 and 0, and reuse 0 with every call shown at
  ring link 0. The setting, the variants and the report's split of the ring by link were fixed in
  the code and the stress document, and committed, before any such world was generated. Rules
  agents on FakeMeko, τ = 72 for both arms in every variant, development seeds 100-119, waves 1-2
  only: with every ring link broken, wave 2 caught early was 60 → 91 of 120 with the main world's
  settings (80 → 110 with every link) and 23 → 71 with stress-v1's (46 → 91), d_s positive in 16
  and 20 worlds and negative in none, p = 0.000031 and 0.000002; with no exact link left anywhere
  (reuse 0, ring link 0) it was 2 → 58, d_s positive in all 20 worlds. Pooled benign false
  positives did not move with the ring link (93 and 102, and 94 and 107, of 2,680; guard passes).
  Arm C's extra catches on broken ring campaigns all came from behaviour matches or
  corroboration, none from an exact indicator. So arm C catches fewer campaigns without the link,
  and its lead over arm A stays in number, but not on the same campaigns: paired by campaign
  (added after review round 1 as a description), 14 of the 17 and 13 of the 24 ring campaigns that
  C caught alone, with its first flag classified as an exact-indicator match, are missed by both
  arms once the link breaks, while
  the rules lose 20 of 40 and 23 of 30 ring campaigns both arms caught, of which C still catches
  15 and 16 through behaviour matches or corroboration. At ring link 0.5 C catches about half of
  the broken ring campaigns (13 and 12 of 26). These are development worlds of a variant,
  descriptive only; nothing was set on them.
- **13 Dec 2026, result header, three descriptive rows, run records and H6 in the evaluation
  harness (before any reported world (3-22) existed).** ([`docs/evaluation-harness.md`](evaluation-harness.md),
  "What it computes" and "Run records".) Tuning-freeze items R1, R2, R3, R5 and H3. `rta eval` now
  prints the result header of "Runs and reruns" (generator version, tuning freeze commit, model
  id, CLI version, N_live and every arm's τ) with every result table; the values the freeze record
  will give are a plain input of the harness and print as "not frozen" until then. The three
  descriptive rows that said only "as in the research report" got the definitions in the table
  above, because the research report names them without defining them: step-ups count decisions,
  normalised by benign sessions; ring accounts are the ring campaigns' victims still under attack
  after the first confirmed ring campaign, flagged before completion; cost is calls and tokens,
  latency wall-clock seconds less pauses. The harness keeps one record per replay with its
  status, failure reason, repeat field, pauses, memory calls and timings, and lists failed runs,
  repeats and pauses per arm, backend and world next to the result. D and D-naive now run in the
  harness for H6 only, so H6 enters the family with its sign-flip p instead of p = 1 (the τ fits
  of D and D-naive were added later; see the file in `docs/protocol-changes/` of this branch). No arm, detector, memory or scoring code changed. The definitions were
  written before any of the rows had been computed on any world; a run on development worlds
  100-101, then 100-119 (rules shape, FakeMeko), checked the code, and nothing was changed after
  it. On 100-119 it gave H6 sum d = 57 (the same counts as `rta poisoning`), H4's Holm-adjusted p
  0.000031 instead of 0.000038, step-ups 22.20 per 100 benign sessions for A and 21.97 for C, and
  43 and 62 of 62 ring accounts flagged after the first confirmation for A and C. No arm result
  informed the change.
- **13 Dec 2026, Meko gateway: retries, attempt log, writes in doubt and the measurement's tools
  (before any reported world (3-22) existed).** ([`docs/meko-gateway.md`](meko-gateway.md), "Retries,
  the attempt log and writes in doubt".) Items F2-F5, B12, L4 and W5 of
  [`docs/tuning-freeze.md`](tuning-freeze.md). The gateway now retries a call that failed with a
  transport error, a timeout or a server error up to three times, after 10, 60 and 300 seconds
  (the example in "Failed calls and usage limits", proposed for the freeze), for reads, a logged
  turn under its seed and calls never sent, writes included; no other call whose outcome is
  unknown is sent again. Every attempt
  goes to a per-run attempt log. A run can list its writes in doubt (pending memory writes and
  turns whose retries ran out after an attempt in doubt) and fail on them, and a degraded gateway
  keeps every refusal with its bucket and time. The gateway gained `datapack_describe`,
  `memory_get_all` and `datapack_create`, for the time-to-searchable measurement and a fresh
  datapack pair per run. The sentence of "Failed calls and usage limits" that said the gateway
  made only the rate-limit retry now describes both. No arm result informed this change: it is
  what the protocol already required, and no arm runs on live Meko yet; on FakeMeko no call fails,
  so arm results there are unchanged.
- **13 Dec 2026, τ of the poisoning arms, the cutoff test for every arm and no rules-only fallback
  in the code (before any reported world (3-22) existed).** ([`docs/tuning-freeze.md`](tuning-freeze.md),
  items A9-A12 and decision 4.) Code only; the protocol's rules are unchanged. The owner accepted
  decision 4 (a): `rta run --fit` now accepts `--poisoning governed|naive` and fits τ(D) and
  τ(D-naive) from each arm's own two tuning runs, the same runs whose model record gives step 4
  the arm's usage, so the fit costs no extra call; the injected contacts' decisions are kept apart,
  so the fit reads the same benign cohort as every other arm's. `rta model plan --poisoning`
  counts those runs (640 calls per arm, as arm C). The test that "one replay serves every cutoff"
  now covers every arm shape (B0/A, B, C, D, D-naive) on both tuning worlds, with rules agents and
  with model agents on a fake CLI. "No rules-only fallback" is now enforced, not an option: `rta
  run` and `rta eval` always build a strict model client (`--no-fallback` is still accepted and
  changes nothing), every model replay of a tuning world and `run_eval` with a model arm refuse
  any other client before a call, a client built when none is given is strict, and a tuning run's record must show no fallback and is
  marked `no_fallback`. No arm result informed these changes; with rules agents τ(D) and
  τ(D-naive) come out at 72, as arm C's, since both decide every world event as C does.
- **13 Dec 2026, the tuning freeze record and the gated unlock (before the tuning freeze; this
  branch's tests generated reported world 2, see the disclosure below).** ([`docs/freeze-record.md`](freeze-record.md); items P2, W1 and W3 of
  [`docs/tuning-freeze.md`](tuning-freeze.md), under its decision 5 (a), which the owner
  accepted.) The freeze commit's values will live in one committed file,
  `rta/tuning-freeze.json`, which `rta/freeze.py` reads and validates strictly: shape, the rules of
  "How many worlds run live" (as the owner's decisions of 13 Dec 2026 amend it: every
  confirmatory list is FakeMeko over seeds 2-21, and N_live is only reported), "Poll budget" and
  "Operating point", and agreement with the code (generator version, golden digests of seeds 0
  and 1, model pin and its retry schedule). The file does not exist yet,
  and the record-only freeze PR adds it. The reported seeds 2-21 stay refused while it is missing
  or not valid. A valid record unlocks only the seeds that its world lists name. All refusals now
  go through one gate (`check_seed`, which asks `rta.freeze.unlocked_seeds`). Wave 3 is shown only
  for unlocked reported worlds (`shown_waves`). Tuning and development worlds keep waves 1-2 and
  are unaffected. No arm result informed this change: it is process code, tested on synthetic
  records. **Disclosure: reported world 2 was generated by this branch's tests.** From commit
  `182877b` to `6ee6e66` (13-14 Dec 2026), tests that wrote a synthetic record unlocking the
  reported seeds also built world 2 and scored it:
  - `generate(2)`;
  - `run_eval` with arm B0 (rules agents) on seed 2;
  - `run_world(2)` with memory off and rules agents;
  - `rta world oracle --seeds 2`.
  They computed its waves 1-3 outcomes in memory, and `run_world` wrote its files and scores to
  pytest's temporary directories. This happened in the author's local test runs, in the CI runs of
  PR #49 and in the reviewers' runs in their own checkouts. Nobody looked at any of world 2's results. The tests only
  asserted which waves were reported, and their output was not printed. The two temporary
  directories that held world 2's files on the development machine were deleted without being
  opened. CI keeps no artifacts. The tests now replace the generator's builder, so no test can
  build a reported world. The owner decides whether world 2 stays a reported world. Other entries
  dated 13 and 14 Dec 2026 say "before any reported world existed" in their headings. For world 2,
  those headings are subject to this disclosure. On 14 Dec 2026 the owner replaced world 2 with
  seed 22, and those headings now say "before any reported world (3-22) existed" (see
  [`docs/protocol-changes/2026-12-14-t3-replace-reported-world-seed-22.md`](protocol-changes/2026-12-14-t3-replace-reported-world-seed-22.md)).
- **13 Dec 2026, the owner's decisions before the tuning freeze (before any reported world (3-22)
  existed).** On 13 Dec 2026 the owner took the recommended option of every open decision in
  [`docs/tuning-freeze.md`](tuning-freeze.md), section 4, and the recommendations that its section
  5 gives for the gaps found in this protocol were adopted. No arm result informed any of them:
  they follow from the Meko quota, the calendar to the submission deadline, the code, and the call
  counts of arm C's shape on the tuning worlds (only memory counters and the number of case updates
  were read; no score, catch or false-positive count). (1) The named month is January 2027, and the
  live tuning runs that poll are made in December 2026 ("Poll budget", step 3). (2) Arm C's memory
  reads are not cut for cost, and the primary test and H2 run on FakeMeko over all twenty worlds,
  whatever N_live turns out to be (step 5, which no longer chooses a live backend); at the counted
  calls no N_live would fit anyway. Arm C runs live on about three worlds (seeds 2-4) as the
  descriptive replication of step 6, whose worlds the ledger now reserves (step 3). The cost and
  allocation rules of steps 1 and 2 are unchanged. The owner asks Meko for a larger allowance in
  parallel; an allowance granted before the freeze enters step 3 as that month's budgeted cap and
  enlarges only the replication. (3) The end date written into the
  freeze commit (planned: Sunday 10 Jan 2027, 23:59 UTC) is the cutoff for a missing pair (step 8),
  instead of the last day of the named month, which fell after the submission deadline (17 Jan
  2027); step 4 writes it also when step 6 applies. (4) Arms D and D-naive get their own τ on
  FakeMeko, fitted from their own tuning runs ("Operating point"); the actions H6 reports use it.
  The code for this fit is described in the entry above.
  (5) The tuning freeze commit is the merge commit of a record-only pull request, tagged
  `tuning-freeze`, whose record code reads; the unlock of the reported worlds and of wave 3 merges
  earlier and is gated on the record (new section "The tuning freeze commit"). (6) Every run uses
  new datapacks, made with `datapack_create` on live Meko and probed empty, and no datapack is used
  by a second run; clearing a datapack for reuse is no longer allowed ("State", "Memory writes in
  doubt", "Runs and reruns"). (7) A repeat gets a new run id and starts with no cached model
  answers, so it is a fresh sample; a run started again after a failure is a repeat. This settles
  the point the entry "how model arms run" of 12 Dec 2026 left open. From the gaps: the probes also
  read each datapack's memory count, which must be zero, because a search can miss a full datapack
  under Meko's relevance threshold (gap G4); every run on live Meko calls the model one call at a
  time, and step 4's wall-clock estimate assumes it (G11); the descriptive replication of step 6 is
  also capped by the end date, and does not run past it (G13, option (a)); its time estimate counts
  one repeat per world, at most two. Found by the review of this change: the two repeat allocations
  held at the freeze serve the reported runs only, and a repeat of a live tuning run draws on its
  own month's unreserved balance after the poll budget's check. Gaps G3, G7, G8, G10 and
  G14 had no recommendation and stay open.
- **13 Dec 2026, quota ledger: run allocations, the study's reservation and the poll tools
  (before any reported world (3-22) existed).** ([`docs/meko-gateway.md`](meko-gateway.md), "Quota
  ledger".) Items B3, B6 and L9 of [`docs/tuning-freeze.md`](tuning-freeze.md). The ledger gained
  what step 2 and step 3 of "How many worlds run live" describe: a run's allocation (⌈1.25 × cost⌉
  per bucket, `allocation_for`) set from code as its per-run caps, and a reservation per bucket
  and UTC month for a named traffic pool (the study's reported runs) that every other traffic is
  refused from spending. `datapack_describe` and `memory_get_all`, the poll tools of "Measuring
  time-to-searchable", are metered as memory searches until the owner's isolated test shows that
  Meko does not meter one of them, which a setting then records; the sentence of "Poll budget"
  that said the ledger meters neither tool now says so. No arm result
  informed this change: it is bookkeeping the protocol already required, and no arm calls these
  tools or runs under a reservation yet.
- **14 Dec 2026, fraud-playbook knowledge base, explanation only (before any reported world (3-22)
  existed).** ([`docs/playbooks.md`](playbooks.md).) Six synthetic playbooks (phishing proxy,
  SIM swap, credential stuffing, support social engineering, mule cash-out and genuine
  look-alikes), written in plain words, with no wave-3 playbook in any passage. The gateway gained
  knowledge-base upload, status and search. The ledger meters an upload in a new bucket, `kb_upload`
  (the project's own cap of 50 a month), and a status poll as `kb_search`, to be safe. FakeMeko
  gained a knowledge base, and its `context_search` now fills the `knowledge_base` bucket when the
  datapack holds documents; without documents the bucket stays empty, as before. With the opt-in
  `playbooks=True`, a case update's trace line and decision turn name the best-matching playbook
  section, from the `knowledge_base` bucket of the update's own `context_search` with memory
  `patterns`, else ranked in process. It is off in every arm, the harness, the pilot, the stress
  and poisoning runs, because with patterns it adds six uploads and six status polls per run,
  turn metadata and a trace field, and on live Meko the documents could change what
  `context_search` returns. Only the demo turns it on. No score, action, guard verdict, write,
  search or turn depends on it. On tuning seeds 0-1, every memory mode (off, signals, patterns
  and the poisoning arms D and D-naive), with rules agents, decides every event byte for byte the
  same with and without it, with the same number of searches, writes and turns
  (`tests/test_playbooks.py`). The only extra Meko calls are the six uploads and six polls. The
  traces differ only by the new field. **Disclosure for H2:** while building it, the number of case
  updates naming each playbook was printed once per tuning replay, over all its trace lines with no
  filter. The replay runs on the whole month, so these counts included the case updates on wave-3
  campaign events, mixed with every other update. No campaign label was read and no update was
  looked at on its own. The playbooks were written before that print and not changed because of
  it. Nothing was set on it, and no arm result informed this change. "Worlds" and H2's row under
  "Secondary results" list this disclosure with the earlier four.
- **14 Dec 2026, trace walkthroughs (before any reported world (3-22) existed).**
  ([`docs/walkthroughs.md`](walkthroughs.md).) `rta walkthrough` renders Challenge 3's trace
  walkthroughs from existing run outputs, with the detector's view and the evaluator's view (the
  ground truth) kept apart, and a built-in, deterministic choice of three showcase cases. It reads
  outputs only: no detector, memory, world or scoring code changed, no decision, score or
  trace changes, and no arm result informed anything set in it. Its example was generated from
  development world 100 (rules agents, FakeMeko) after the rules were written, as an
  illustration; nothing was tuned on it.
