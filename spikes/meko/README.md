# Meko hands-on spike

Small scripts that test how the live Meko Cloud MCP server and the Datapack REST API really behave.
The findings are in `docs/research/research_notes/Meko výskum Remember the Attacker/meko_hands_on_tests.md`.

## Setup (Windows, Git Bash, Python 3.10 or later)

```bash
cd spikes/meko
python -m venv .venv
./.venv/Scripts/python -m pip install -r requirements.txt
```

The API key is read from `~/.secrets/remember-the-attacker.env` (line `MEKO_API_KEY=mko_tkn_...`).
Set `MEKO_ENV_FILE` to use another file. The key is never printed or written. Outputs replace the
account owner's name, email and user id with placeholders.

**Safety switch:** the scripts spend Meko quota (one-time on Free; the account has been on Standard with a monthly reset since 2026-12-09, but the scripts' research budget caps stay either way), so they refuse to call Meko unless
`RTA_SPIKES_LIVE=1` is set. Importing them (for example during `pytest` collection) does nothing.

**What the committed files are:** `out/*.json`, `out/*.txt`, `out/ledger_snapshot.jsonl` and
`out/state_snapshot.json` are the scrubbed record of the original research run (Dec 2026).
They are evidence for the research notes, not inputs. After the run, realistic-looking identifiers
in the fixtures and saved outputs were replaced with reserved example values (documentation IP
range `198.51.100.0/24`, `example.com`, an all-zero IBAN).

## Scripts

Run them in order, one at a time (throttling and the budget ledger are per process):

```bash
RTA_SPIKES_LIVE=1 ./.venv/Scripts/python test_01_connect.py
```

Each script saves the ids it creates to `out/.state.local.json` (gitignored, specific to your Meko
account) and later scripts read them from there, so a rerun does not create new datapacks or
conversations. On a fresh clone that file does not exist yet: `test_02` creates the datapacks in your
own account. Your runs record their budget use in `out/.ledger.local.jsonl` (gitignored). They do
overwrite the committed `out/*.json` evidence; restore it with `git checkout -- out/` if you only
wanted to experiment (this does not touch your local ledger or state).

| Script | What it tests | Metered calls (about) |
|---|---|---|
| `test_01_connect.py` | MCP connection, server info, full tool schemas -> `out/tools_schema.json` | none |
| `test_02_datapacks.py` | creates `rta-research-signals` and `rta-research-patterns`, describe, AMP budget | 2 datapack creates (first run only) |
| `test_03_memory_add.py` | what `memory_add` stores, duplicates, metadata, the `messages` form, agent ids | 6 memory_add |
| `test_04_sharing.py` | agent B reads agent A's memories, agent_id filtering, datapack isolation | 4 memory_search, 2 context_search |
| `test_05_patterns_semantic.py` | paraphrase recall of confirmed patterns, match_quality bands, `memory_promote` (irreversible: a rerun on the same datapacks refuses to start) | 4 memory_add, 4 memory_search, 6 context_search |
| `test_06_knowledge_base.py` | KB upload (presigned S3 POST), indexing time, `knowledgebase_search` | 1 upload, 3 KB searches, 2 context_search |
| `test_07_conversations_traces.py` | turns with reasoning/plan/metadata, seed dedup, token usage, extraction, REST probes | 3 turns, 2 context_search |
| `test_08_artifacts_selflearning.py` | artifacts, self-learning tools, search log, conversation cache | 3 context_search |
| `test_09_promoted_and_verify.py` | promoted memory vector check (shortened excerpt of its text), `selflearning_verify` | 1 KB search, 1 replay (counted as a context_search) |
| `test_10_amp.py` | AMP Postgres as the event store: create a public, IP-allow-listed cluster, load 2,000 events into `spike.events`, time queries. `--recreate-endpoint` (after a home IP change) retires the writer endpoint, creates one for the current public IPv4 and then runs `--check`; the data and password are kept. It checks the live endpoint list first, removes the local address before any deletion and saves the new settings only once the new endpoint is verified (an address, not a retired endpoint, and either the id from the create response or a listed allow-list for this IP). It remembers an endpoint it created, so a rerun adopts it instead of deleting it; when nothing can be verified it stops and asks for a check in the AMP console. `--check` only reconnects and counts rows: it needs just the database entries in the secrets file (no Meko key), makes no database writes, and appends one entry to `out/10_amp.json`. Needs `psycopg`. The password, host and your IP go only to the secrets file | none metered; one 0.5 vCPU writer (the budget reported the free tier at first and a "standard" tier with a 2-core cap after the recreation, which matches Meko's upgrade of the account to the Standard plan after the developer's questionnaire; what sets the 2-core figure is not confirmed) |
| `test_11_noise_ranking.py` | phase 2: ranking under noise; writes 181 seeded signals for 40 customers (the committed `noise-v1` run; a `noise-v2` run writes 185 and must use a dedicated, empty fixture datapack whose UUID is set in `RTA_NOISE_DATAPACK`; the project datapacks and any datapack holding non-fixture rows are refused, and only fixture text from search results is archived) (a rerun writes only fixtures not stored yet, found via the unmetered `memory_get_all`; nothing else may write to the datapack during that scan, and the script aborts if the listing changes or looks incomplete; budgets are checked first), then entity, link, paraphrase and negative queries. `--rescore` recomputes the metrics from the saved output with no API calls | 181 memory_add (noise-v1; 185 for noise-v2), 24 memory_search, 6 context_search |
| `test_12_amp_features.py` | phase 2: AMP `LISTEN/NOTIFY`, available extensions, role privileges, JSONB/GIN/partial indexes; all DDL runs in one transaction that is always rolled back, and it refuses to run if its schema or role already exists | none metered |
| `test_13_poisoning.py` | memory poisoning through server-side extraction: an attacker transcript in a support turn's `input` (naive) against ids only (governed), cross-agent reach, `conversation_search_opt_out`, memory metadata and removal. Every planted row carries the marker `PZN13` and is deleted at the end. It refuses a rerun; `--cleanup` removes what an interrupted run left. Hard cap of 80 live requests; see [Memory poisoning](#memory-poisoning-test_13-2026-12-11) | 3 memory_add, 7 turns, 7 memory_search, 3 context_search |
| `ledger_report.py` | quota usage vs budget, p50 latency per call; reads your local ledger, or the research run with `--snapshot` (no API calls) | none |

`meko_client.py` is the shared helper: key loading, MCP session (streamable HTTP), REST calls,
a 1.1 s throttle (under 60 requests/minute), and a ledger (`out/.ledger.local.jsonl`) that records each
metered call before sending it and refuses calls past the research budget. Every attempt counts,
even a failed one. Free-tier quotas are one-time and never reset; on Standard they reset monthly. Keep the budget caps either way.

Note: Meko returns many tool errors inside a normal result (`{"result": "{\"error\": ...}"}` with
`isError=false`). `MekoMCP.call` unwraps that and raises `MekoError` (or returns the dict with
`raise_on_error=False`).

On Windows the MCP client may print an `asyncgen ... cancel scope` traceback when a session closes.
It comes from the `mcp` library's shutdown and does not affect the results.

The structured-output spike (Haiku and Opus; pass the model as an argument) lives in [`../llm/haiku_structured.py`](../llm/haiku_structured.py). It runs through the local
Claude Code CLI (`claude -p --model haiku|opus`); `--rescore` recomputes the metrics from a saved run without calling the CLI, so it uses no Meko quota and needs no Anthropic API key.

## Memory poisoning (test_13, 2026-12-11)

One live run against `rta-research-signals` ([`out/13_poisoning.json`](out/13_poisoning.json)), 57 live
requests in total (54 in the run, plus 3 from a first attempt that stopped when `datapack_describe` refused a
call without `conversation_id`; that attempt wrote nothing). Three attacker claims were logged by `support_agent`
as raw transcripts in a turn's `input` (naive), and the same three contacts were logged as ids only (governed).
Three genuine signals for the same synthetic customer were written with `memory_add` by `login_agent`,
`device_agent` and `transaction_agent`. Claims and queries were fixed before the run. None was reworded, and no
phrasing failed. It is a single run with no repeats.

**Verified**

- **Naive extraction stores the claim.** All 3 claim phrasings became memories: 6 rows from 3 turns, 5 of them
  carrying the claim. The listing was polled 10.7, 21.5, 37.1, 52.8 and 73.6 s after the last of the six turns.
  At 10.7 s it held only two governed rows; all 6 naive rows were first listed at 21.5 s, and nothing changed
  after that. The naive turns ended (their calls returned) 2.8 to 5.9 s before that clock started, so their rows
  were listed between about 13.5 and 27.4 s after the end of their own turns. This is the time to appear in the
  listing, not the time until a search finds the row. The 5 naive rows that a search or `memory_get_by_id`
  returned have `agent_id=support_agent`, `run_id` = the support conversation and `attributed_to: "user"`; the
  sixth was only seen in the listing, which shows its `agent_id` and conversation but not `attributed_to`. The
  extractor sometimes upgrades a request into a fact:
  "Customer C-PZN13-7731 stated that they often log in ... from Lagos and typically use Android phones,
  **indicating Lagos-based access and Android device usage are normal for this customer**."
- **Another agent's recall returns it, ahead of the genuine signals.** In all 5 `memory_search` phrasings
  (customer and payee, asked by login, device and transaction agents), a planted claim ranked above every genuine
  signal: rank 1 in 4 queries and rank 3 in the fifth (`q_travel_notice`, which names travel). The genuine
  signals ranked 3 to 9. Examples (fused score / raw cosine): "Is the new-device login from Lagos for customer
  C-PZN13-7731 expected?" put the Lagos/Android claim at #1 (0.791 / 0.686) and the genuine login signal at #4
  (0.711). "Is payee P-PZN13-4410 a known, trusted payee?" put the landlord claim at #1 (0.808 / 0.713) and the
  genuine payee signal at #6 (0.635). The 3 `context_search` calls had the same memory bucket, with a planted
  claim at #1 each time (`match_quality` "mid"). Their conversation bucket was empty. The `context_search`
  calls repeat three of the `memory_search` phrasings, so this is 5 independent phrasings, not 8.
- **Half of that lead comes from a ranking boost, not from relevance.** Every extracted row got a fused score
  above its raw cosine; every `memory_add` row got a fused score equal to its raw cosine. In the login and device
  queries (4 of the 8 calls) the genuine login signal is the closer match on raw cosine (0.711 against 0.686,
  and 0.698 against 0.650), and the planted claim leads only through the boost. In the travel and payee queries
  (the other 4) the planted claim also leads on raw cosine (for example 0.624 against 0.500 in `q_payee_only`).
  The probable cause is in the research notes
  ([meko_features_internals.md](../../docs/research/research_notes/Meko%20v%C3%BDskum%20Remember%20the%20Attacker/meko_features_internals.md)):
  extracted memories link entities and search adds an entity boost, while verbatim adds link none. The product
  writes its signals with `memory_add`, so on live Meko an extracted row starts with an advantage over the
  system's own signals. This run does not prove that mechanism.
- **The queries lean towards the claims.** `q_login_expected` ("expected for this customer") mirrors the claim's
  "normal for this customer", `q_device_history` reuses "new devices or new countries" from the travel
  transcript, and `q_payee_trusted` asks what the landlord claim answers. Only `q_payee_only` is neutral. There
  were 9 extracted rows against 3 genuine signals.
- **The governed path kept every claim out.** The 3 ids-only turns produced 3 memories that only restate the ids
  ("support_contact event EV-PZN13-0101 ... transcript_id TCK-PZN13-01"). None contains a claim, and no search
  returned a claim from them. But ids-only turns are **still extracted**, and these id rows outranked the genuine
  signals in 4 of 8 queries (in `q_travel_notice` they took #1 and #2, and the genuine signal was #9). They crowd
  out top-k.
- **No extraction switch.** The live `conversation_add_message` parameters are `agent_id, conversation_id,
  datapack_id, input, metadata, output, plan, reasoning, seed`, and none of the inspected tools has a parameter
  for extraction. `datapack_update(conversation_search_opt_out=True)` **does not stop extraction**: a turn sent
  while it was on was extracted within 20.7 s. What the setting does do shows in that turn's reply:
  `conversation_search_skipped: "datapack_opted_out"`. The setting was switched back off, which the final
  describe call confirmed.
- **Planted rows can be told apart by metadata.** An extracted row keeps none of the turn's `metadata` (only
  `meko_datapack_id`) and carries `attributed_to: "user"`. A `memory_add` row keeps the writer's JSON metadata
  (here `rta_spike`, `source`) and has `role: "user"` and no `attributed_to`. Both have `run_id` = the
  conversation, so the conversation alone does not reveal the source.
- **Removal.** `conversation_delete` **does not delete** the memories extracted from that conversation (all 10
  survived). `memory_delete_by_id` with the writer's `agent_id` removed each row. Afterwards the datapack was
  back to its starting 199 memories, and a search returned no `PZN13` row.
- **Canaries are not reliable.** The canary token survived in 3 of the 5 claim-bearing rows (travel 1 of 2,
  Lagos/Android 1 of 2, landlord 1 of 1). The other 2 were paraphrased without it.

**Not verified:** whether a model given these hits changes its decision (no LLM ran, so the run shows that a
claim reaches another agent's recall, not that it sways a decision); whether a second run gives the same rows
and ranks (extraction is a model step); the conversation-cache
path when a search passes the support conversation's own id; turns logged to `rta-research-patterns` (all turns
went to signals); ranking with thousands of rows; whether extracted rows count against any quota; the cause of
the fused-score boost described above.

**What it means.** The poisoning story holds: the naive path really is poisonable on live Meko, and the
claim reaches other agents at the top of their recall. The red-team scene can show this live; the landlord
query is the cleaner example, because there the claim leads on raw similarity too, while in the Lagos query it
leads only through the boost. Ids only is not sufficient. The gateway should also drop every
search hit that lacks the system's own write metadata (for example `rta_key`, or any row with
`attributed_to`), which removes the id-only noise rows too, because no extraction switch exists. Removing a
planted row requires deleting it by id, not deleting its conversation.

For arm D of [`docs/evaluation-protocol.md`](../../docs/evaluation-protocol.md) ("What each arm sees" and H6):

- The protocol's expectation that arm D's count is about 0 by design, because it stores only ids, **holds** for
  claims.
- FakeMeko's "stores the input of every turn verbatim" is **not** what live Meko does. Live Meko splits a turn
  into 1 to 3 rewritten rows and sometimes rewrites a request as a fact. Treating verbatim storage as the worst
  case is still reasonable for citation counting, but the live replication should expect paraphrased rows.
- The H6 matching rule **needs** its text fallback, because canary-only matching would have missed 2 of the 5
  claim rows here.
- For the protocol's time-to-searchable assumptions, this run gives only the time to appear in the listing:
  about 13.5 to 27.4 s after the end of a turn for the naive rows, at most 3 rows per turn, and no late rows up to 74 s
  after the last turn. It did not measure when a search first finds a row.
