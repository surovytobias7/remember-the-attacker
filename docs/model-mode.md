# Model mode: the channel agents as Claude Opus

In model mode the four channel agents ([`docs/detection.md`](detection.md), "Channel agents") are
Claude Opus (`claude-opus-5-5`), called through the local Claude Code CLI (`claude -p
--json-schema`) on the owner's subscription: no API key, nothing paid. This page describes how
those calls meet the [evaluation protocol](evaluation-protocol.md) ("Model calls", "Isolated CLI
configuration", "Failed calls and usage limits", "Usage-limit pauses", "No rules-only fallback"),
what was verified, and what a model fit costs.

```
uv run rta model check                       # restore the isolated configuration, check the pin (no call)
uv run rta model pin                         # rewrite rta/detect/model_pin.json after a deliberate change
uv run rta model plan --seeds 0,1            # count the calls a model run would make (no call)
uv run rta model plan --seeds 0,1 --memory patterns --poisoning governed,naive   # arms D and D-naive
uv run rta model smoke --calls 20            # 20 real calls: pin, retry and cache (spends usage)
uv run rta run --fit --memory patterns --agents model   # arm C's model fit
uv run rta run --fit --memory patterns --poisoning governed --agents model   # arm D's (naive: D-naive)
uv run rta eval --agents arm                 # every arm with its own agents, D and D-naive included
```

`rta run` and `rta eval` take two options for model agents: `--parallel N` (calls at a time,
default 4) and `--model-cache run|shared|off` (default `run`). Their model runs never fall back to
the rules (see "Failed calls, usage limits and fallbacks"): both commands include tuning runs
(`rta run` runs the tuning worlds only, except on the live path below; `rta eval` fits every arm
on them before it replays the development worlds 100-119), and the protocol disables the fallback
in tuning and reported runs. The live path of `rta run` (`--live-confirm` or `--live-dry-run`,
[`docs/live-runs.md`](live-runs.md)) runs the development worlds 100-119 too, and after the
freeze arm C on the reported worlds of the record's live replication, with `--live-confirm` only
(never `--live-dry-run`); it ignores
`--parallel` (it calls the model one call at a time, with no prefetch) and refuses
`--model-cache shared`; each of its runs has a new run id, so it starts with no cached answers.
`rta eval` keeps its client strict for the development replays too. `--no-fallback` is still
accepted, so commands written with it work, but it changes nothing.

Code: [`claude_cli.py`](../rta/detect/claude_cli.py) (the isolated CLI),
[`model_pin.py`](../rta/detect/model_pin.py) and [`model_pin.json`](../rta/detect/model_pin.json)
(the pin), [`model_client.py`](../rta/detect/model_client.py) (retries, pauses, cache, parallel
calls), [`answer_cache.py`](../rta/detect/answer_cache.py), [`model_runs.py`](../rta/detect/model_runs.py)
(prefetched runs and fits, plan, smoke test). `agents.py` keeps the prompts and the validation.

## What is pinned, and how

[`rta/detect/model_pin.json`](../rta/detect/model_pin.json) is committed and holds:

- the full model id `claude-opus-5-5` and the effort `medium` (the CLI exposes no temperature);
- the CLI version, `2.1.346`;
- every CLI flag: `-p --model claude-opus-5-5 --effort medium --tools "" --strict-mcp-config
  --mcp-config {"mcpServers":{}} --setting-sources user --safe-mode --disable-slash-commands
  --no-session-persistence --output-format stream-json --verbose`, plus `--system-prompt` and
  `--json-schema`, whose texts are hashed separately;
- the configuration directory's `settings.json` (`autoMemoryEnabled: false`, `autoUpdates: false`,
  `disableAllHooks: true`) and the variables set for every call (`CLAUDE_CODE_DISABLE_AUTO_MEMORY`,
  `CLAUDE_CODE_DISABLE_CLAUDE_MDS`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`, `DISABLE_AUTOUPDATER`);
- the expected init message of every call (below);
- a SHA-256 of the schema and of each agent's system prompt, and one configuration hash per agent
  over all of the above;
- the retry schedule (below).

Left out of every hash, because they change per call or per run: the case input (sent on stdin),
the working directory's and the configuration directory's paths, the session id, the login and
the date. The system prompts hold no date, and `--system-prompt` replaces the CLI's default prompt,
including its per-machine sections.

**Checked at the start of every run.** Before a run's first call, the client restores the
isolated configuration, asks the installed CLI for its version (`claude --version`, no model call)
and recomputes the pin from the code. Any difference from the committed file refuses the run: a
prompt, schema, flag or setting changed without `rta model pin`, or the CLI updated itself. A test
also compares the committed file with the code, so CI fails on a prompt change without a new pin.
A run's `summary.json` records the pin under `stats.model.pin`, and under `init_seen` what the CLI's
init message showed, as fixed or validated values only: each pinned field as its pinned value or
`differs`, the CLI version the same way, and the unchecked parts (the built-in agents and plugins,
the fast-mode state) as counts and one SHA-256, never their text.

**Checked on every call.** The CLI's `stream-json` init message must show the pinned CLI version
and model, `apiKeySource: none` (no API key, so nothing billed to the API), the single
`StructuredOutput` tool that `--json-schema` adds, no MCP server, no skill, no slash command, the
default permission mode and output style, and only the CLI's built-in plugins (installed plugins
do not load in safe mode). A `rate_limit_event` that reports paid overage is refused too. Any
mismatch fails the run and is never retried.

**The isolated configuration.** `RTA_CLAUDE_HOME` (default `~/.rta/claude-agent`, outside the
repository) is the parent of two directories: `config/`, the CLI's configuration directory
(`CLAUDE_CONFIG_DIR`), and `work/`, which holds the working directories. Before every run (each
world and arm), `config/` is emptied and refilled with the pinned `settings.json` and the login
only, and the run gets a new empty working directory `work/<12 hex characters>`, a random name that
encodes no arm, world or seed. A run is refused if `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` or
`.git` exists in the home or any directory above it, or if the machine has organisation-managed
Claude Code settings (they would apply even in safe mode).

Because the restore deletes, every check comes before anything is deleted, written or has its
permissions changed:

- Links first, on the path as given, before anything resolves it: no component of the home may be
  a symbolic link or (on Windows) a junction, and neither may `config/`, `work/`, the marker or the
  copied login inside it. So the tool never adopts, empties or changes the permissions of a link's
  target.
- The home must be an absolute path; it must not be the user's home directory, a filesystem root,
  or overlap the source login's directory or `~/.claude` (neither inside nor above them); and it
  must not sit in or under a repository or below an instruction file.
- rta marks a home it created with the file `.rta-claude-home` and only ever empties a marked
  home. An existing empty directory is adopted (marked). A directory that holds anything without
  the marker is refused and left as it is, so a mistyped `RTA_CLAUDE_HOME` cannot delete anything.

Then, in this order: the old `config/` and `work/` are deleted, so no earlier login copy exists
while the home's access changes; the home is made private (below); the marker, the settings and
the login are written.

The home is private to the current user. On Linux and macOS, every directory is created with mode
`0700` and the copied login with `0600`. Windows has no such modes: the home's access list is
replaced by one entry, full control for the current user (`icacls /reset`, then `/inheritance:r
/grant:r *<SID>:(OI)(CI)F`, with the SID from `whoami /user`), and everything in it inherits that
entry and nothing else. `/reset` briefly gives the home its parent's access; it is needed to drop
explicit entries an earlier tool or Python's own `mkdir` left, and it runs only once the old login
copy is gone, when the home holds nothing but the marker. The access list is then read back and
must be exactly that one entry. SYSTEM, the Administrators group and other users get no entry. If
any step fails, the run is refused before the login is written. The CLI's environment is cut down to what the
operating system, TLS and a proxy need: no `ANTHROPIC_*` or `CLAUDE_*` variable of the caller
reaches it (a parent Claude Code session sets about a dozen, including its effort level).

**The login.** Either a long-lived token from `claude setup-token`, put in the secrets file as
`RTA_CLAUDE_OAUTH_TOKEN` and passed as `CLAUDE_CODE_OAUTH_TOKEN` (nothing is written), or, when no
token is set, a copy of the subscription login of the owner's own Claude Code (only `claudeAiOauth`
from `~/.claude/.credentials.json`; the owner's other logins are not copied). The copy holds the
access token, its expiry and the subscription facts (`scopes`, `subscriptionType`,
`rateLimitTier`), never the refresh token. OAuth refresh tokens rotate, so a refresh by the
isolated CLI could sign the owner's own Claude Code out; without the refresh token it cannot
refresh at all, so it never changes the owner's login. Calls wait (a pause logged as `login`)
while the copied access token has less than 15 minutes left, and the copy takes the owner's newer
token as soon as their own Claude Code refreshes it. A run stops if the copy changes inside the
isolated configuration (a refresh token appears, or the access token is not the one written).
Whether the CLI accepts a login without a refresh token has not been tried live yet; if it does
not, the first call fails with a login error and the run stops, before any answer.

**For long runs (the fits and `rta eval`), use the setup token.** It does not expire within a run
and never touches the owner's own login. The owner creates it with `claude setup-token` before the
full fit (decision of 12 Dec 2026) and puts it in the secrets file as `RTA_CLAUDE_OAUTH_TOKEN`; the
tuning runs of 15-16 Dec 2026 used it ([results](tuning-results.md)). The copied login is
for short runs such as the smoke test.

## Keeping the CLI fixed during the study

The owner's decision of 12 Dec 2026: Claude Code must not update itself during the study, because
a new version refuses every model run until a new pin. The owner's own Claude Code keeps
`~/.local/bin/claude` on the latest version (`~/.local/share/claude/versions` already holds
2.1.340, 2.1.345 and 2.1.346), and the isolated CLI cannot stop that: it only stops itself
(`DISABLE_AUTOUPDATER=1` and `autoUpdates: false` in its own configuration, both pinned). The
recommended setup:

1. Copy the pinned binary to a place no updater manages, and point rta at it in the secrets file:

   ```
   # Windows (Git Bash)
   mkdir -p ~/.rta/claude-cli
   cp ~/.local/share/claude/versions/2.1.346 ~/.rta/claude-cli/claude-2.1.346.exe
   # RTA_CLAUDE_EXECUTABLE=C:\Users\<you>\.rta\claude-cli\claude-2.1.346.exe
   # Linux and macOS: the same file, without .exe, then chmod 755
   ```

   `uv run rta model check` then runs `--version` on the copy (no model call) and confirms the pin;
   this was checked on 12 Dec 2026 with a copy of 2.1.346. Updates of the owner's own Claude Code
   then no longer matter to the study.
2. Optionally, also stop the owner's own Claude Code from updating for the study's duration, by
   setting `DISABLE_AUTOUPDATER=1` in its environment (for example in the `env` block of
   `~/.claude/settings.json`) and removing it afterwards. rta never changes the owner's global
   Claude Code settings; this is the owner's choice.

## Running on a server

Long runs (the fits and `rta eval`) may run on a server instead of the owner's computer, so they do
not depend on that computer staying on. A server changes where the runs happen, not how the CLI
logs in, and it needs the setup token even more than a desktop does. The tuning
runs of 15-16 Dec 2026 ran on the owner's server ([results](tuning-results.md)).

- **The isolated CLI never sees the server's own login.** It runs in `RTA_CLAUDE_HOME` with its own
  configuration directory and a cut-down environment (see "The isolated configuration"), on a
  server as anywhere else. Whatever Claude Code login the server has is not used directly.
- **The copied login stalls there.** Without a token, rta copies only the access token from the
  server's `~/.claude/.credentials.json`, never the refresh token. Once it has 15 minutes or less
  left, calls pause (logged as `login`) and rta checks every 60 seconds for a newer login, which
  only the server's own Claude Code writes when someone uses it (see "The login"). Nobody uses
  Claude Code on an unattended server, so a long run would pause indefinitely after a few hours. A
  headless server also has no browser for an ordinary `claude` login.
- **Use the setup token.** The owner runs `claude setup-token` once on a computer with a browser and
  puts the token in the server's secrets file as `RTA_CLAUDE_OAUTH_TOKEN`. The secrets file is
  `~/.secrets/remember-the-attacker.env` unless `RTA_ENV_FILE` names another. It is passed to the CLI
  as `CLAUDE_CODE_OAUTH_TOKEN`, uses the owner's subscription and does not touch any other login.
  Never put it in the repository, a log, a chat or a prompt.
- **No API key.** Every call must show `apiKeySource: none` (see "Checked on every call"), so a run
  logged in with an API key is refused. API calls are billed per call, which the project avoids.
- **The rest of the setup moves with it.** On the server: a copy of the pinned CLI binary outside any
  updater's reach, named in `RTA_CLAUDE_EXECUTABLE` (see "Keeping the CLI fixed during the study";
  on Linux without `.exe`, then `chmod 755`), and a private `RTA_CLAUDE_HOME`. Before a long run,
  `uv run rta model check` must confirm the pin and print `login: token`; any other login means the
  token was not read and the run would fall back to the copied login.
- **No Meko key or AMP for FakeMeko model runs.** `rta eval` and `rta reported` run on FakeMeko only, and `rta run
  --agents model` refuses the PostgreSQL event store, so a server needs neither for them. A live
  run (`rta run --live-confirm`, [`docs/live-runs.md`](live-runs.md)) needs `MEKO_API_KEY` in the secrets file.
  If it adds an AMP event store, the server needs `AMP_ADDRESS` and `AMP_PASSWORD` (with the TLS
  settings in [`docs/event-store.md`](event-store.md)), and its address must be among those the
  endpoint accepts, which are listed when it is created (`allowed_cidrs`).

## Failed calls, usage limits and fallbacks

- **Retries.** A call that fails (timeout after 300 s, a non-zero exit, a CLI or server error, no
  result, token counts that are not non-negative whole numbers) or whose answer fails validation is
  retried with the same input after 10, 60 and 300 seconds, the protocol's example schedule. Each
  retry is counted by reason. Validation is strict against the pinned schema: an object with
  exactly the four fields, `risk` a whole number (not a string or a boolean) from 0 to 100, at most
  12 known signal names, at most 30 evidence ids (strings, and only ids in the case), and a
  rationale of at most 600 characters. An invalid answer is never cached.
- **Not retried.** An answer from another model than the pinned one, or a refusal: the protocol
  makes both an infrastructure failure, so a retry must not hide them. Both take precedence over
  every other outcome of the call except a configuration mismatch (which fails the run): a refusal
  counts as a refusal even when the CLI also reports an error, a usage limit or malformed token
  counts, or exits with an error. An answer from another model (a structured answer whose largest
  output-token count belongs to another model) counts as `wrong_model` even when the CLI also
  reports an error or a usage limit, or exits with an error; with malformed counts, who answered is
  unknown, so that call is retried like any malformed reply. A
  configuration mismatch or a failed login fails the run at once.
- **What the CLI reports is not copied.** An error result becomes `cli_error_<status>` only for a
  valid HTTP status (100-599), else one of a few fixed categories (`cli_error_execution`,
  `cli_error_max_turns`, `cli_error_max_budget`, `cli_error_structured_output`,
  `cli_error_unknown`). Model names must look like model ids (`claude-...`), else the token counts
  count as malformed, and a reset time must be a plausible epoch time, else it counts as not given.
  The init message is recorded as above (`init_seen`). Only these values reach the record, the
  attempt log and error messages. A usage-limit stop keeps the call's validated token counts and
  answering model, so they are counted and logged like any other attempt's.
- **Usage limit.** When the subscription's limit stops a call (a `rate_limit_event` with status
  `rejected`, or an error result that says so), every call waits until the window resets (the
  CLI's `resetsAt`, plus 60 seconds; 15 minutes when no reset time is given). Then the same call
  runs again. A stop is neither a retry nor a fallback. Every pause is logged in the run's record
  with its reason, its start, its planned end and its actual end and length, and announced on
  stderr. If the run ends during a pause (a strict failure elsewhere, say), the pause is closed at
  that moment and marked `interrupted`. The 50th stop of the same call ends its retries, with no further pause (so at most 49
  pauses per call): the call counts as one whose retries ran out (`usage_limit_unresolved`).
- **No rules-only fallback in tuning and reported runs.** `rta run` runs the tuning worlds only
  (its live path also the development worlds and, after the freeze, the live replication's
  reported worlds, always strict), `rta eval` fits every arm on them (and keeps the same client for its development worlds), and
  `rta reported` runs the reported worlds on FakeMeko after the freeze ([`docs/reported-runs.md`](reported-runs.md)), so
  all three always build a strict client (`rta reported` also refuses one that is not): a call whose retries ran out fails the run (`model run failed (infrastructure failure)`, exit code 3). Since
  every answered call is cached, starting the same command again resumes the run (not on the live
  path or in `rta reported`, where every run has a new run id and starts with no cached answers); that is for
  development, since the protocol counts a tuning or reported run started again after a failure as
  a repeat ("Resuming and the protocol" below). The code
  enforces it below the commands too: every replay of a tuning world with model agents
  (`replay_world`, so also `run_world`, the fits and the harness) refuses a client that could fall
  back, before any call, and a client built for want of one is strict; `run_eval` with a model arm
  refuses one before its first replay. After a tuning run, its
  record must count no fallback (else the run fails), and it is marked `"no_fallback": true`, next
  to `"fallbacks": 0` and `"strict": true`; so are the records `rta eval` writes to `eval.json`
  (`model_calls`). A client that is not strict (only tests, the smoke test and development-world
  runs called from code build one) uses the agent's rules observation, marked `rules-fallback` in the trace, and
  counts fallbacks by reason; the harness counts any fallback in an arm as an infrastructure
  failure, as before.
- **The attempt log.** Every attempt is also written to
  `data/generated/model-calls/<run id>.jsonl` (ignored by git): one JSON line per event, appended,
  flushed and synced, so a run that fails or is killed keeps it. Each attempt gets a line before
  the CLI starts (`attempt_start`) and one when it ends. When a strict run fails, the calls still
  in flight are not abandoned: each one's CLI process is waited for, its outcome logged (marked
  `cancelled`) and a valid answer cached, before the run ends. The log records the run's start (CLI
  version, model, effort, configuration hashes, login kind), each attempt (start time, agent, the
  SHA-256 of the case input, attempt number, outcome, the answering model, whether the answer was
  valid, duration, token counts), each pause's actual start and end, each call given up (reason,
  and whether it fell back or failed the run) and a failed run's reason. It holds no case input, no
  prompt, no answer, no identifier and no credential. A run's record names its log
  (`attempt_log`).

## One answer per case input, and the cache

Within a run, an agent asked the same case input again gets the answer it got the first time,
with no second call. This happens often: a case update triggered by one channel asks all four
agents, and the other three usually see exactly what they saw before. On the tuning worlds,
42 to 46% of the case views repeat an earlier input in the same run (seed 0: 522 views, 280 to
297 distinct inputs depending on the memory mode). The first live run asked all 522.

With the disk cache (`data/generated/model-cache`, ignored by git), each validated answer is stored
under the hash of everything that determines it: the run (its run id, e.g.
`seed-0-memory-patterns-model`), the model id, the CLI version, the effort, the agent's
configuration hash (flags, settings, schema, system prompt) and the exact case input. The full
determinants are stored with the answer and compared on every read, so a changed prompt, schema,
CLI or input never gets an old answer. Failed, refused and invalid answers are never cached or
reused, in any cache mode: a call whose retries ran out in a run's prefetch makes that run fall
back, and another run asks the same input again. A stopped run started again gets
every answer it already had and asks only the rest. Because the scoring reads answers but never
feeds into an input, a change to the scoring (weights, the guard, the cutoff) can be refitted from
the cache with no new call.

**Resuming and the protocol.** Resuming from the cache is how the code works today, and it is for
development. The [evaluation protocol](evaluation-protocol.md) (since 13 Dec 2026) counts a tuning
or reported run that is started again after it failed as a repeat, which gets a new run id and
starts with no cached answers ("What each arm sees", State; "Runs and reruns"). The live path of
`rta run` does this: each run gets a new run id, so it starts with no cached answers, and a failed
run is repeated once, at once, by the same command ([`docs/live-runs.md`](live-runs.md); W5 and F8
of [`docs/tuning-freeze.md`](tuning-freeze.md)). So does `rta reported`, which makes the reported
runs on FakeMeko after the freeze ([`docs/reported-runs.md`](reported-runs.md)). Other runs still
have a fixed run id (`run_id_for` in `rta/detect/run.py`), so restarting one reuses the failed run's
answers; such a restart needs at least `--model-cache off`, and it still has the old run id.

The cache holds case inputs (safe event fields only, as the model saw them) and answers: no
decision, score, label or campaign. `--model-cache shared` lets runs share answers to identical
inputs (arms A and B see the same inputs, for example). That is for development only: the
protocol treats each run as its own sample. `off` keeps nothing on disk.

## The prompt

The system prompt asks for the structured answer only: no text before or after it, with any
explanation in the `rationale` field (the owner's decision of 12 Dec 2026). The first live calls
wrote a short prose answer before the structured one, about 490 output tokens per call. The
change made a new pin (`rta model pin`: the system-prompt and configuration hashes of all four
agents; the CLI version, flags and settings are unchanged). The tuning runs of
15-16 Dec 2026 used it ([results](tuning-results.md)). The token counts and times below were measured with the earlier
prompt, unless they say otherwise.

## What model runs and fits write

A model run and a model fit (`rta run`, on the tuning worlds) score only waves 1 and 2, the waves
shown before the freeze; a withheld campaign is never scored, printed or written. The reported
worlds, which the freeze record unlocked, are scored on all three waves by `rta eval --frozen`
([results](results.md)).

- `rta run --agents model` writes the run's decisions, traces and a `summary.json` with the shown
  waves' results and the run's model record. Unlike a rules run, it writes no copy of the world
  (`rta world generate` makes it again).
- `rta run --fit --agents model` replays both tuning worlds and fits the cutoff the way the
  harness does (`fit_cutoff`): from benign scores only, the lowest cutoff that keeps the benign
  false-positive rate within budget. It writes one file, `fit-memory-<mode>-model.json`, with the
  fit, each world's shown-wave counts at the fitted cutoff and each run's model record: no
  decision, trace or world.
- `rta run --fit --poisoning governed|naive --agents model` (with `--memory patterns`, the
  default) fits arm D's or D-naive's own cutoff (the owner's decision 4 (a) in
  [`docs/tuning-freeze.md`](tuning-freeze.md)). Its two runs are the arm's tuning runs, which the
  freeze needs in any case for the arm's model usage per tuning world, so the cutoff costs no extra
  call: the file, `fit-memory-patterns-model-poisoning-<governed|naive>.json`, holds both the fit
  and each run's model record. The injected contacts' decisions are kept apart from the world's,
  so the fit reads the same benign cohort as every other arm's. A later `rta run --seed 0
  --poisoning governed --agents model` has the same run id as the fit's run of seed 0, so with the
  default cache it is answered from the fit's answers. Such a later run is not a tuning run of its
  own: the fit's two runs are the arm's tuning runs.

## Parallel calls

With `--parallel N` above 1 (not on the live path, which calls one at a time), each run first replays its world without calling: every agent
records its case input and returns its rules observation. The recorded inputs are then asked
with at most N calls at a time, and the real replay follows in event order, served from those
answers. Decisions stay those of a sequential run because no agent's case input depends on an
earlier answer. Cases, windows and signals come from rules. In arm C, the verified patterns in the
case input are recalled pattern candidates that code checked (the pattern id is one the run
learned from the analyst feed, and the case follows the pattern's ordered steps at its tempo); the
recall itself, its search results, texts and scores, is never passed to the agents. A recalled
signal that code verifies as a corroboration changes the score through code only and is withheld
from the agents; the case ledger it is checked against is built from rule steps, never from an
answer. Memory is written from rules and the feed and searched with the case's
signals, never with an answer. The state is therefore a function of the
input-to-answer map, whatever order the calls finished in. A test checks this on tuning world 0
in arm C's shape. It makes the answers depend on call order and finish in a scrambled order, then
replays sequentially from the same answers and gets identical decisions and traces. If a later
change made an input depend on an answer, the real replay would ask that input itself, in order:
the record counts such calls as `prefetch.misses` (0 today).

## Verified

- Unit tests with no model call (`tests/test_model_mode.py`). They cover: the pin against the
  code; the structured-answer-only prompt; refusal on a changed CLI version or prompt; the stream
  classification (answer, usage limit in both message styles, overage, login, server error,
  refusal with and without an error, malformed token counts, and an init message outside the pin
  for each checked field); and the isolated CLI through a stub executable (configuration directory
  contents, the cut-down environment with no API key or proxy credential, flags, stdin, neutral
  working directories, setup-token mode, non-zero exit with the pinned and with another model,
  timeout and the copied-login guard). The home's checks are tested too: refusal with an
  `AGENTS.md` or a repository above, of an unmarked non-empty directory (left intact), of the
  user's home and of paths overlapping the login, all before anything is written; adoption of an
  empty directory; and the private permissions (the access list on Windows, the modes elsewhere).
  They also cover retries (strict schema violations, malformed token counts), fallbacks, the
  strict client every tuning run needs (refused otherwise, before any call), usage-limit and
  login pauses, the 50-stop boundary, the attempt log, the in-run memo, resuming from the cache
  (with its counters) and misses on a changed input, run or CLI version, decisions with parallel calls, the privacy rule (no account, device, session, IP,
  payee, caller identifier or transcript in any prompt or cache file), shown-wave-only run and fit
  outputs, `rta run --fit --agents model` (also for arms D and D-naive) and `rta eval --agents arm`
  end to end on a fake CLI, and `rta model plan` (also for arms D and D-naive). That no arm's
  state depends on the cutoff is tested for every arm shape on both tuning worlds, with model
  agents on a fake CLI as well as with rules agents (`tests/test_detect.py`). The test
  environment passes the stub only the variables a process needs plus the ones under test, and
  the stub records values only for the variables under test.
- One live smoke run, `rta model smoke --calls 20 --parallel 4`, on 12 Dec 2026 at 21:34 UTC,
  Claude Code 2.1.346, copied login. `rta model check` passed first. The 20 first case inputs of
  tuning world 0 (arm C's shape) got 20 valid answers from `claude-opus-5-5` in 20 CLI calls. The
  first attempt was made to fail on purpose, without a call, and was retried after the real 10 s
  wait. No fallback, no pause. Every call's init message matched the pin. A second client, as a
  restarted run, answered all 20 from the cache with 0 calls, and an input changed by one
  character was not served. Mean call time 6.6 s; 38.5 s wall time including the 10 s retry wait,
  so 31 calls per minute at 4 at a time (about 42 without the wait, against 9 sequentially). Tokens
  per call: about 1,770 input (mostly prompt cache) and 490 output. The owner's own login was left
  untouched. The smoke test prints no risk, score, case or campaign. This was before the prompt
  change, the home checks and the attempt log; the smoke run and the tuning runs of 15-16 Dec 2026
  used all three ([results](tuning-results.md)).

Earlier, a probe call checked the flags. It showed that safe mode still loads the CLI's four
built-in plugins (including `cc-plugin-agents-md`, which found no project memory to load). It also
showed that the debug log lists no CLAUDE.md, hook, MCP server or skill, and that `--setting-sources
user` with the isolated directory reads only the pinned settings.

## Cost of a model fit

Counted with `rta model plan` (no call), at `world-v1.1`, with the current pipeline.
"Calls" are distinct case inputs, before retries:

| Run | Seed 0 | Seed 1 | Fit (both) |
|---|---|---|---|
| memory off (arm A) | 280 | 328 | 608 |
| memory signals (arm B) | 280 | 328 | 608 |
| memory patterns (arm C) | 297 | 343 | 640 |
| all three fits | | | 1,856 |
| patterns, poisoning governed (arm D) | 297 | 343 | 640 |
| patterns, poisoning naive (arm D-naive) | 297 | 343 | 640 |
| all five fits | | | 3,136 |

At the measured rate of about 30 calls per minute with `--parallel 4`, arm C's fit takes about
**21 minutes** and all three fits about **62 minutes**, plus any usage-limit pauses. Sequentially
(`--parallel 1`, 6.6 s per call), arm C's fit takes about 70 minutes and all three about 3.4
hours. Arm C's fit needs about 640 × 2,260 ≈ 1.4 million tokens (mostly cached input) and about
310,000 output tokens. How much of the five-hour window that is was not measured. The probe call
reported 15% of the window already used by other work. A pause, if one comes, waits for the
reset and continues.

`rta eval --agents arm --arms B0,A,B,C` on the 20 development worlds asks, on top of the fits,
17,844 calls for arms A, B and C (11,984 for A and C only). That is about 10 hours at 30 calls per
minute (6.7 hours for A and C), and almost certainly several usage-limit pauses. The default
`--arms` also runs D and D-naive: each is fitted on both tuning worlds, then replays every
evaluation world (for H6). Their injected contacts open no case update, so each should make about
arm C's calls, on the tuning worlds and on the evaluation worlds alike, roughly twice C's count
together; `rta model plan --memory patterns --poisoning governed,naive` counts them for given
seeds. With the cache, it can be stopped
and resumed at any point. The times use the rate measured with the earlier prompt; without the
prose answer, calls are shorter: 4.1 s in the smoke run and 4.2 to 4.7 s in the tuning runs ([results](tuning-results.md)).

## Caveats

- **The CLI updates itself** unless set up as in "Keeping the CLI fixed during the study". A new
  version refuses every model run until `rta model pin` is run and committed.
- **Sampling is not controlled** (the CLI has no temperature), so a cached answer is one sample. A
  rerun without the cache would get other answers.
- **The effort is `medium` for the study** (the owner's decision of 12 Dec 2026). The first live
  run inherited the calling session's effort. Changing it means a new pin.
- **The call times and tokens of the structured-answer-only prompt** are those of the tuning runs of
  15-16 Dec 2026 ([results](tuning-results.md)); the estimates on this page are older.
- **A copied login** pauses an unattended run once the
  owner's own access token is within 15 minutes of expiry and nobody refreshes it.
- **The parallel prefetch rests on inputs not depending on answers.** That holds today and is
  measured on every run (`prefetch.misses`). If it stopped holding, calls would be wasted, but no
  decision would change.
