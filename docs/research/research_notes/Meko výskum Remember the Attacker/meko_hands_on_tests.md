# Meko hands-on tests: how the live Meko Cloud API and MCP server behave (for the ATO detector)

> **Quota update (2026-12-09):** the account is now on the Meko Standard plan until 1 Feb 2027, so quotas reset monthly. Statements below about one-time Free quotas describe the account at test time; the report's quota section has the current limits.

All experiments ran on 2026-12-08 against Meko Cloud (MCP server `Meko MCP` 3.2.4, MCP protocol 2025-11-25) using a free-tier account. Scripts and raw outputs are in `spikes/meko/`. Output files are linked below as `out/...` and are relative to `spikes/meko/`. The scripts can be re-run on purpose (see `spikes/meko/README.md`); they keep ids in a gitignored `out/.state.local.json`, and `out/state_snapshot.json` records the ids from this run. The API key appears in no file, and account name and email are scrubbed from every output.

Resources created (left in place for reuse):

| Resource | Id |
|---|---|
| Datapack `rta-research-signals` | `37849a1a-45bd-406b-99fc-2b71f64a49e6` |
| Datapack `rta-research-patterns` | `6ee5ba35-763d-4753-a1c7-07474f5c8675` |
| Conversations (5) | admin `1acc9c23ed844b80880cf6e6d18ec037`, login `5ab727c6627646d980f242fb9a11a1d1`, device `1b44a34cc07e487aa62d90a9585687cc`, patterns `18263a007bb64d0cb16493cf9a74e005`, case ATO-0007 `fa4a2de0eae340e2b6575e405241c74d` |
| KB document `ato_playbook.md` (patterns pack) | `8d9a60f4-f350-447f-8536-ed501c671ed3` |
| Artifact `ATO-0007-case-report.json` (signals pack) | sha256 `ebe13a9a…9228` |

`meko_default_datapack` was only listed, never written to.

## 1. Connection: how to connect from Python, and the real tool list

### Takeaway
The official `mcp` Python package (2.3.0) with the streamable HTTP client and two headers, `Authorization: Bearer <key>` and `User-Agent`, works on the first try. The live server exposes **57 tools, not the 32 in the docs**, including 14 `amp_*` Postgres tools and 11 `project_*` tools. Nearly every tool requires a `conversation_id`, so create a conversation first.

### Cited Findings
- Working recipe: `create_mcp_http_client(headers={"Authorization": f"Bearer {key}", "User-Agent": "..."})`, then `streamable_http_client("https://mcp.mekodata.ai/mcp", http_client=http)`, then `ClientSession(...).initialize()`. This is the same pattern Yugabyte's own demo uses (it sends only Authorization) — [meko_client.py](../../../../spikes/meko/meko_client.py); [yugabyte/temporal-meko-demo meko.py](https://github.com/yugabyte/temporal-meko-demo/blob/main/meko.py)
- Documented auth: only the `Authorization: Bearer mko_tkn_…` header is read, and `User-Agent` is mandatory. `X-Api-Key`, `API_KEY` and `MEKO_API_KEY` headers don't work — [Universal connectivity](https://docs.mekodata.ai/use-meko/connect/)
- `initialize` returns server `Meko MCP` v3.2.4, protocol `2025-11-25`, and 6.9 KB of server instructions (saved) — [out/server_instructions.md](../../../../spikes/meko/out/server_instructions.md)
- `list_tools` returns 57 tools. The full schemas are saved — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json). The docs list 32 — [MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)
- The live tool schemas have parameters the docs don't list. `context_search` has `prompt`, `verify` and `conversation_hit_distance`. `knowledgebase_search` has `skip_conversation`. `memory_get_all` has `run_id` (ignored) — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json)
- Required arguments per the schema: `context_search` and `memory_search` need `query` and `conversation_id`. `memory_add` needs `text` and `conversation_id`. `conversation_add_message` needs `conversation_id`, `input` and `output` — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json)
- Even read-only tools (`datapack_describe`, `amp_core_budget`, `amp_cluster_list`) fail without `conversation_id`. They return `{"error": "conversation_id_required"}` inside a *successful* MCP result (`isError=false`, wrapped as `{"result": "<json string>"}`) — test_02 console output; [test_02_datapacks.py](../../../../spikes/meko/test_02_datapacks.py)
- The server instructions say `conversation_id` is used "for Langfuse trace nesting" and `agent_id` "for namespace filtering" — [out/server_instructions.md](../../../../spikes/meko/out/server_instructions.md)
- `scope` is gone from every tool schema; the replacement is a per-call `datapack_id` argument — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json); [MCP server reference (v2.1.0 note)](https://docs.mekodata.ai/reference/mcp-server/)
- REST `GET https://api.mekodata.ai/openapi.json` returns 404 (the docs say it is public), and `/api/v1/openapi.json` returns 401 and then 404 with a key. No machine-readable spec was available — [ledger](../../../../spikes/meko/out/ledger_snapshot.jsonl); [Datapack API](https://docs.mekodata.ai/reference/datapack-api/)
- `GET /health` at the API root also returns 404 — test_01 console output

### Inferences
- Wrap every call: unwrap `{"result": "..."}` and treat an in-band `{"error": ...}` as a failure. Otherwise errors pass silently. `MekoMCP.call` does this.
- Open one conversation per agent run, or per case, before any other call. The conversation is also the trace container.
- Keep one MCP session per agent process. Initialize costs about 0.8 s.

### Gaps
- The docs pages for the 25 undocumented tools were not read. Their behavior here comes from the live schemas only.
- On Windows the `mcp` 2.3.0 client prints a harmless "cancel scope in a different task" traceback at session close. It was not investigated further.

## 2. memory_add: what is stored, latency, identity, metadata, duplicates

### Takeaway
`memory_add` stores the text **verbatim**, with no LLM rewrite or entity extraction visible in the text. It is synchronous (about 0.8 s) and returns the memory id. It records `agent_id` on the row and keeps arbitrary JSON metadata. It does **no deduplication**: an exact duplicate becomes a second row with the same `hash`. The `messages` form stores each message, including assistant turns, as a separate memory.

### Cited Findings
- Response shape: `{"results":[{"id","memory","event":"ADD","actor_id":null,"role":"user"}]}`. The `memory` field equals the input text character for character, including a multi-fact support-call paragraph that was not split — [out/03_memory_add.json](../../../../spikes/meko/out/03_memory_add.json)
- Adding the same text twice created two rows (`d9070666…` and `abe21c3d…`) with the identical `hash` `7a716236…`. Both come back in search — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- A "Correction: … came from IP .99, not .17" memory was added as a new row. It did not update the old one — [out/03_memory_add.json](../../../../spikes/meko/out/03_memory_add.json)
- `messages=[user, assistant]` produced 2 memories, with `role: user` and `role: assistant` — [out/03_memory_add.json](../../../../spikes/meko/out/03_memory_add.json)
- Metadata passed as a JSON string comes back as an object, plus `meko_datapack_id`: `{"risk_score":0.72,"customer_id":"C-1042","signal_type":"login","source_agent":"login_agent","meko_datapack_id":…}`. It is returned in `memory_get_by_id`, `memory_search` and `context_search` rows — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- There is no metadata filter parameter on `memory_search` or `context_search` (only `run_id`) — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json)
- `agent_id` is stored per row. Omitting it stores `agent_id: "meko_agent"` — [out/03_memory_add.json](../../../../spikes/meko/out/03_memory_add.json)
- The memory row's `run_id` equals the conversation id. `memory_get_all` shows `conversation_id` in dashed UUID form (`5ab727c6-6276-…`), while `conversation_create` returns 32-hex form — [out/03_memory_add.json](../../../../spikes/meko/out/03_memory_add.json)
- Writes are immediately readable: `memory_get_all` showed all 7 rows at +0 s — test_03 console output
- `memory_add` latency p50 is 825 ms (n=10, 732–1067 ms) — [ledger_report.py](../../../../spikes/meko/ledger_report.py) output
- The tool description says mem0 "links each memory to the named entities it mentions … in a companion entity-store collection" — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json)
- Listings (`memory_get_all`, REST `/memories`) include the writing account's `user_name` and `user_email` on every row, so mind this in any UI or export — [out/03_memory_add.json](../../../../spikes/meko/out/03_memory_add.json) (scrubbed)

### Inferences
- For risk signals, `memory_add` behaves like a reliable append-only log with semantic search on top. Put structured fields (customer_id, signal_type, risk, ts, event_id) in `metadata` and filter client-side.
- Deduplicate yourself. Use a deterministic event id in the text or metadata, check `hash` before writing, or keep an idempotency table.
- Corrections don't supersede old facts. Use `memory_update` on the original id, or tag a superseded flag in metadata.

### Gaps
- Whether `memory_add` writes count toward the 10,000 "memory adds" quota one-for-one, and whether server-extracted memories (section 8) also count, could not be seen. No usage endpoint exists (all `/usage`, `/quota`, `/me` probes returned 404).

## 3. Datapack targeting and isolation

### Takeaway
One key reads and writes both of its datapacks. You target a datapack per call with `datapack_id`, which replaced `scope`. Search is isolated per datapack: no content leaked across in either direction. But **`memory_get_by_id` ignores `datapack_id`**: a memory from the signals pack came back when requested with the patterns pack id. Artifacts *are* datapack-scoped.

### Cited Findings
- `POST /datapacks {"name","description"}` returned 201 with `datapack_id` and `agent_id: "meko_agent"`. It also returned empty `mcp_server` and `db_access {user_name,password,conn_str}` blocks — test_02 console output; [test_02_datapacks.py](../../../../spikes/meko/test_02_datapacks.py)
- `POST /datapacks` with `"agent_id": "rta_research"` failed with 404 `agent "rta_research" not found for user; create it via POST /agents first`. `GET /agents` lists only `meko_agent`, even after MCP calls with `login_agent`, `device_agent` and others. So MCP `agent_id`s are free-form labels, not registered agents — [ledger](../../../../spikes/meko/out/ledger_snapshot.jsonl); test_02 console output
- A signals-style query against the patterns datapack returned `[]` from `memory_search` — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- A pattern-style query against the signals pack returned only signals rows — [out/05_patterns_semantic.json](../../../../spikes/meko/out/05_patterns_semantic.json)
- `memory_get_by_id(memory_id=<signals memory>, datapack_id=<patterns>)` returned the full signals memory, with its `meko_datapack_id` still showing signals — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- `artifact_get` with a hash from signals and the patterns datapack id returned `ARTIFACT_NOT_FOUND: no artifact with that hash in this datapack` — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- Calls without `datapack_id` fall back to the caller's default datapack (`memory_search` docstring), so a missing id would silently hit `meko_default_datapack` — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json)
- Promotions and learnings are "never shared across datapacks" — [Learnings](https://docs.mekodata.ai/concepts/how-meko-learns/learnings/)

### Inferences
- Two-datapack design works: `rta-signals` for raw signals, and `rta-patterns` for confirmed patterns plus the playbook KB. Always pass `datapack_id` explicitly. A wrapper should refuse calls without it.
- Don't rely on `datapack_id` as an access boundary for by-id reads.

### Gaps
- Whether a second Meko user (a datapack member rather than the owner) sees a different scope was not tested. Only one account was used.

## 4. Shared memory across agents

### Takeaway
Sharing works by default. Within a datapack, `memory_search` and `context_search` return **every agent's memories, whatever `agent_id` you pass**. Each row carries the writer's `agent_id`, so "who wrote what" is preserved. `agent_id` is *not* a read filter, and the conversation id (`run_id`) is the only scoping filter.

### Cited Findings
- device-agent (`agent_id=device_agent`, a separate MCP session with clientInfo `device-agent`) searched "suspicious login for C-1042 from an unknown device". The top 5 were 3 `login_agent` rows (scores 0.685, 0.685, 0.665), 1 `device_agent` row and 1 `support_agent` row — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- `context_search` with `agent_id="nonexistent_agent_xyz"` returned the same memory bucket — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- The tool schema confirms it: "memory_search is cross-agent … results are scoped by datapack + user, not by agent_id … The value is used only for trace attribution." The server instructions, however, say "reads with `agent_id=X` only return rows whose stored value is exactly `X`". That contradicts what we observed for memory reads — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json); [out/server_instructions.md](../../../../spikes/meko/out/server_instructions.md)
- `memory_search(run_id=<login conversation>)` returned 5 rows. `run_id=<device conversation>` returned 0. So `run_id` filters by the conversation the memory was written under — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- `memory_update` by `device_agent` on a `login_agent` row succeeded (3.0 s). The row kept `agent_id: login_agent`, its `hash` changed, `updated_at` changed, and nothing records who edited it — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- `conversation_list(agent_id=…)` does filter conversations by agent — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)
- The MCP `clientInfo.name` and `User-Agent` suffix (`login-agent`, `device-agent`) were not seen in any returned data. The search log records `agent_id` when it is passed to `context_search` and `null` otherwise — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- The docs describe private memories as visible to "the authenticated user's agents", and owners and maintainers see all members' memories — [Learnings](https://docs.mekodata.ai/concepts/how-meko-learns/learnings/)

### Inferences
- For the ATO demo, give each agent a stable `agent_id` (`login_agent`, `device_agent`, `transaction_agent`, `support_agent`) and put `source_agent` in metadata too. All agents of one API key see each other's signals for free.
- Per-customer correlation must come from the query text and the metadata (customer_id), because there is no metadata filter. Include the customer id literally in the memory text so the keyword and entity boost help. **Superseded by phase 2:** with 181 signals in the datapack, a query naming a customer, device or payee identifier ranked an expected planted row first in only 2 of 10 such queries, so exact per-customer lookups belong in SQL ([research_phase_2.md](research_phase_2.md), section 1).

### Gaps
- Behavior with multiple API keys or users in one datapack (member roles) was not tested.

## 5. context_search vs memory_search vs knowledgebase_search, and paraphrase recall

### Takeaway
All three return differently shaped results. `context_search` returns three labeled buckets plus `match_quality` and `agent_hint`. Paraphrased ATO queries **do retrieve the right confirmed pattern as top-1** (3 out of 3; a fourth, unrelated control query correctly returned nothing), but with moderate scores (0.478, 0.488 and 0.556). So Meko's bands call two of them "low" (<0.50), and an agent obeying `agent_hint` ("do not guess") would wrongly discard correct matches. Unrelated queries return nothing.

### Cited Findings
- Paraphrase results in the patterns datapack, top-1 per query — [out/05_patterns_semantic.json](../../../../spikes/meko/out/05_patterns_semantic.json):

| Query | Top-1 | Score | 2nd | context_search band |
|---|---|---|---|---|
| "new device login then password reset from a new email" | P-001 (device change → account recovery) | 0.556 | P-003 0.40 | mid |
| "phone number moved to another carrier and then a big wire to a new recipient" | P-002 (SIM swap → transfer) | 0.478 | P-004 0.32 | low |
| "someone on the phone says they lost their mobile and wants the email changed" | P-004 (support social engineering) | 0.488 | P-001 0.43 | low |
| "best pizza dough recipe with mozzarella" | none (empty in both tools) | – | – | low |

- Bands are defined as high ≥0.75, mid 0.50–0.75, low <0.50 on the best result's score — [Self-learning](https://docs.mekodata.ai/concepts/how-meko-learns/self-learning/). No search in any test reached "high" — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- `memory_search` returns `{"results":[{id, memory, hash, metadata, score, raw_similarity_score, agent_id, run_id, role, created_at, updated_at, user_id}]}`. It drops rows below `memory_search_min_score` (default 0.2 raw cosine) — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json); [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json)
- `context_search` returns `{"results":{"knowledge_base":[…],"memory":[…],"conversation":{"hits":[],"thread":[]}},"token_savings":{…},"match_quality":"mid","agent_hint":"Partial match: use these results, and tell the user what is missing."}` — [out/04_sharing.json](../../../../spikes/meko/out/04_sharing.json)
- `token_savings.total_tokens` was always exactly 10000 (`tokens_sent` 600–1000), so it looks like a nominal estimate rather than a measurement — [out/05_patterns_semantic.json](../../../../spikes/meko/out/05_patterns_semantic.json)
- `knowledgebase_search` returns `{"results":[{id, chunk_text, document_id, metadata_filters, distance, match_type:"hybrid", rank, rerank_score}],"count":n}`. By default it trims to results near the top one, often a single chunk, even with `limit=3` — [out/06_knowledge_base.json](../../../../spikes/meko/out/06_knowledge_base.json)
- KB playbook queries found the right section as the single result: PB-03 (distance 0.43, rerank 0.58) and PB-02 (distance 0.58, rerank 0.95). `context_search` "two successful logins from cities far apart within an hour" put PB-01 in the KB bucket (distance 0.49, rerank 0.99), band mid — [out/06_knowledge_base.json](../../../../spikes/meko/out/06_knowledge_base.json)
- Scores differ between rows. LLM-extracted memories showed a fused `score` 0.67 with `raw_similarity_score` 0.51, and the band used the raw 0.5137 (search log `best_score`) — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)
- The `conversation` bucket was empty in all 15 `context_search` calls, including `force_source="conversation"` with `conversation_hit_distance=1.0` on near-verbatim turn text. The search log reason was `source_not_searched` / sub_type `restricted`, and the agent_hint said "some sources failed or were not searched" — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- Only `context_search` calls are logged for self-learning; `memory_search` and `knowledgebase_search` are not — [Self-learning](https://docs.mekodata.ai/concepts/how-meko-learns/self-learning/)
- Latency p50: `memory_search` 1084 ms, `context_search` 1542 ms, `knowledgebase_search` 1037 ms — [ledger_report.py](../../../../spikes/meko/ledger_report.py) output

### Inferences
- Use `memory_search` for "find similar confirmed patterns". The ranking is right, and the absolute score sits around 0.45–0.56 for real paraphrases. Calibrate our own threshold (around 0.40 for top-1 with a margin over 2nd) rather than trusting `match_quality` and `agent_hint`. **Superseded by phase 2:** with 181 noisy signals no single cutoff separated hits from misses, so the build default is candidates plus verification ([research_phase_2.md](research_phase_2.md), section 1).
- Use `context_search` once per decision for the "explain" view (labeled buckets, search log, self-learning). Don't use its band as the decision gate.
- Writing patterns as short canonical descriptions plus synonyms ("password reset / email change / account recovery") should lift scores. This was not tested.

### Gaps
- Why the conversation source is "restricted" on this account (plan, opt-out default, or needs more data) is unknown.
- No test with a larger corpus (hundreds of signals), so ranking under noise is untested.

## 6. memory_promote, learnings, and self-learning in practice

### Takeaway
"Learnings" in the API means the **not-yet-promoted memories**. `memory_promote` moves a memory, irreversibly, into "collective memory" and the KB under a new id. **After promotion, the pattern became practically unfindable through `context_search`.** Its KB distance is about 1.0 even for a shortened excerpt of its own text, which suggests a broken vector (consistent with issue #548). The results are labelled `hybrid`, so "only keyword and rerank find it" is an inference, not something the output proves. Self-learning tools work and are useful for a "coverage gaps" view, but `selflearning_verify` called a 0.3999→0.4 change "improved".

### Cited Findings
- `memory_promote` returned `{"inserted_ids":["055bcc1c…"],"updated_ids":[],"not_found_ids":[]}` in 622 ms. The original id is gone from `memory_get_all`, and `memory_get_all(promoted=True)` lists it with `promoted_to_kb_at` and `promoted_by_name/email` — [out/05_patterns_semantic.json](../../../../spikes/meko/out/05_patterns_semantic.json)
- Datapack counters after promoting 1 of 4 patterns: `memory_count 3, learnings_count 3, knowledge_count 1, collective_memory_count 1`. In signals, `learnings_count` always equaled `memory_count` (14/14) — [out/05_patterns_semantic.json](../../../../spikes/meko/out/05_patterns_semantic.json); final REST check
- `GET /memories?scope=learnings` returned exactly the 3 unpromoted patterns — [out/05_patterns_semantic.json](../../../../spikes/meko/out/05_patterns_semantic.json)
- The docs say learnings are "a candidate piece of private memory that has been surfaced for human review", where the top 5 closest to a KB summary become learnings, and promotion goes to Collective Memory and/or Shared Knowledge — [Learnings](https://docs.mekodata.ai/concepts/how-meko-learns/learnings/). The live counters didn't show a top-5 selection (14 of 14 counted).
- After promotion, `context_search` for the P-001 paraphrase returned P-003, P-004 and P-002 in memory and **nothing** in KB. With P-001's own title wording ("device change followed by account recovery request") the KB bucket held only a playbook chunk. P-001 was absent in all three tries — [out/05_patterns_semantic.json](../../../../spikes/meko/out/05_patterns_semantic.json); [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- `knowledgebase_search` does return promoted P-001, with `metadata_filters {"source":"memory","agent_id":"pattern_curator","memory_id":"055bcc1c…"}`. The distance was **1.052 for a shortened excerpt of its own text** (rerank 1.0, `match_type: hybrid`) and about 0.995 for a paraphrase (seen during the run; that raw result was lost to an over-broad scrubber, since fixed), while normal playbook chunks sit at 0.41–0.58 — [out/06_knowledge_base.json](../../../../spikes/meko/out/06_knowledge_base.json); [out/09_promoted_and_verify.json](../../../../spikes/meko/out/09_promoted_and_verify.json)
- `selflearning_status` returns `quality {pct, searches, high}`, to-dos (`add_context` with example searches), and a breakdown by band, category and reason. The patterns pack showed 7 searches, 0 high, 2 mid, 5 low — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- `selflearning_query_log` and `selflearning_shortfalls` list weak searches with `best_score`, `reason` (`weak_match`, `partial_match`, `nothing_matched`) and `state` (`open`) — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- `selflearning_verify(log_id)` saved a test prompt and replayed it. Before was 0.3999 low, after 0.4 low, and it returned `outcome: "improved"`, `hint: "The fix helped."` — [out/09_promoted_and_verify.json](../../../../spikes/meko/out/09_promoted_and_verify.json)
- REST `GET /datapacks/{id}/search-log` (undocumented) returns the same rows, with `elapsed_ms` per search — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)

### Inferences
- **Don't use `memory_promote` for confirmed attack patterns right now.** Store confirmed patterns with `memory_add` in the dedicated patterns datapack, where `memory_search` finds them well. If the promotion story is shown for the judges, also keep a plain memory copy.
- The search log and self-learning to-dos are a ready-made "what our agents couldn't find" panel. That is good material for the "learnings" judging criterion.

### Gaps
- Whether the bad promoted-vector distance is a bug or a different embedding space (and whether it heals later) is unknown. It was re-checked about 15 minutes after promotion with the same result.
- `collective_memory` could not be queried through any MCP search tool we tried.

## 7. Knowledge base: upload, processing time, query

### Takeaway
The upload flow works as documented: an MCP call for a presigned URL, then an S3 multipart POST, then status polling. A 1.1 KB markdown playbook was indexed in about 5 s and chunked per markdown section with a breadcrumb prefix. Retrieval quality on playbook questions was good.

### Cited Findings
- `knowledgebase_upload_document(filename, size, content_hash=sha256, content_head_base64=first 3072 bytes, datapack_id, conversation_id)` returned `key`, `url`, `fields` (X-Amz-*, policy, x-amz-checksum-sha256) and `already_uploaded:false` (2.4 s). The S3 POST returned 204 — [out/06_knowledge_base.json](../../../../spikes/meko/out/06_knowledge_base.json); [test_06_knowledge_base.py](../../../../spikes/meko/test_06_knowledge_base.py)
- Status polls went `awaiting_upload` at +1 s, then `completed` at +6 s, with `chunks_processed: 5` and the message "The file is indexed and searchable." — [out/06_knowledge_base.json](../../../../spikes/meko/out/06_knowledge_base.json)
- Chunk text looks like `"Section: Synthetic ATO Fraud Playbook (research fixture) > PB-03 Recovery lockout window\n\n…"` — [out/06_knowledge_base.json](../../../../spikes/meko/out/06_knowledge_base.json)
- REST `GET /datapacks/{id}/knowledge-bases/documents` lists the doc with `status COMPLETED`, `size_bytes 1106` and `uploaded_by_email` — [out/06_knowledge_base.json](../../../../spikes/meko/out/06_knowledge_base.json)
- The server's own instructions ask you to check that S3 is reachable first, because an issued URL holds quota for up to 15 minutes. Free tier allows 5 MB per file and 100 MB in total — [out/server_instructions.md](../../../../spikes/meko/out/server_instructions.md); [Datapack API](https://docs.mekodata.ai/reference/datapack-api/)

### Inferences
- Put the static fraud playbook (policies, required steps) in the patterns datapack's KB. Then one `context_search` returns similar confirmed cases from memory and policy text from the KB side by side. That is a strong "knowledge plus memory blending" story.

### Gaps
- PDF and large-file indexing times were not tested.

## 8. Conversations and decision traces

### Takeaway
`conversation_add_message` stores `input`, `output`, `reasoning`, `plan[]` and `metadata` exactly, and `conversation_get(include_messages=True)` returns them. That is enough to build our own "explain this decision" UI. `seed` gives idempotent turns. The full technical trace (spans, tokens) lives in Langfuse and the portal only. There is **no trace API** beyond these conversation tools. Meko Cloud also **automatically LLM-extracts memories from the turn inputs** (about 10–25 s later). It rewrites them with dates and attributes them to the conversation's agent, which creates paraphrased duplicates of signals already stored.

### Cited Findings
- `conversation_create(agent_id, title, metadata, datapack_id)` returns `{id (32 hex), agent_id, title, metadata, created_at, …}` in about 2.0 s p50 — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)
- `conversation_add_message` returns `{"status":"accepted","message_id":…}` (p50 1014 ms). Per the docs the write is queued in the background — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json); [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json)
- Resending with the same `seed` returned the same `message_id`, and `message_count` stayed 2 — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)
- `conversation_get(include_messages=True)` messages carry `message_id, input, output, reasoning, plan[], metadata{case_id, decision, risk, matched_patterns, evidence_memory_ids}, created_at` — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)
- Quirk: the conversation-level `metadata` comes back from `conversation_get` as a Python-repr string (`"{'case_id': 'ATO-0007', …}"`), while `conversation_update` returns a proper object — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)
- `track_token_usage(name, model, input_tokens, output_tokens, total_tokens, message_id)` returned `{"recorded": true}`. Nothing in `conversation_get` shows the tokens. `conversation_list` shows `llm_calls`, which rose from 3 to 6 and also counts Meko's own extraction calls — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)
- Automatic extraction: the signals pack went from 7 to 14 memories after 2 turns, without any memory_add. Examples: "On December 8, 2026, Analyst Jana confirmed case ATO-0007 as a true account takeover (ATO).", "The customer in case ATO-0007 consistently logs in from Bratislava using an iPhone and has no login history from Android devices as of December 8, 2026.", and "At 02:14 UTC, login_agent recorded a new device login for customer C-1042 …" (a paraphrase of an existing memory). All are stored with `agent_id: decision_agent` and `attributed_to: "user"`. `conversation_list.memories_added` still read 0 — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)
- The server instructions say "The server extracts durable memories from the user side of the turns it stores." The open-source Meko design says Cloud extracts from user messages only, add-only — [out/server_instructions.md](../../../../spikes/meko/out/server_instructions.md); [memory-extraction.md (yugabyte/meko)](https://github.com/yugabyte/meko/blob/main/src/meko/docs/memory-extraction.md)
- REST: `GET /datapacks/{id}/conversations` and `GET /datapacks/{id}/conversations/{cid}` work (undocumented) and return summaries (`messages`, `llm_calls`, `first_message`). All probes for `/traces`, `…/messages`, `…/trace`, `/conversations/…` returned 404 — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json); [ledger](../../../../spikes/meko/out/ledger_snapshot.jsonl)
- The docs say: "There is no separate "decision log API" beyond those MCP tools". Decision traces are viewed in the portal (Datapack > Conversations > Decision trace, or Observe), and "Viewing decision traces in the portal is included on Free" — [Trace and resume](https://docs.mekodata.ai/build-agentic-apps/trace-and-resume/); [Conversations and traces](https://docs.mekodata.ai/concepts/traces/)
- Responses carry a `langfuse_project_id` per datapack, which confirms Langfuse is the trace backend — [out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)

### Inferences
- Use one conversation per case, `title = case id`. For each decision, write one turn: `input` = the evidence summary, `output` = the decision, `reasoning`, `plan` = the actions taken, `metadata` = the matched pattern ids and evidence memory ids. Our UI reads it back with `conversation_get` and links the evidence ids to `memory_get_by_id`. Show the portal's Langfuse trace as a bonus for the judges.
- Auto-extraction is double-edged. It shows off "learning from conversations", but it duplicates signals and mislabels the source agent. Keep raw signals out of turn `input` (reference ids instead), or keep decision conversations in a separate datapack. Alternatively, `datapack_update(conversation_search_opt_out=…)` may control it (untested).

### Gaps
- Whether `track_token_usage` data can be read back anywhere except the portal is unknown.
- Whether extraction can be turned off per datapack on Cloud was not tested.

## 9. Artifacts

### Takeaway
`artifact_put` and `artifact_get` work for small JSON case reports. They are content-addressed (sha256), idempotent, stored inline in the DB under 1 MB, and scoped to one datapack.

### Cited Findings
- `artifact_put` returned `{artifact_id, content_hash (sha256), filename, content_type, size_bytes:597, stored_in:"db"}`. A second put of the same bytes returned the same `artifact_id` — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- `artifact_get(content_hash)` returned `content_base64`, which decoded byte-identical to the original (590 ms) — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- REST `GET /datapacks/{id}/artifacts` lists artifacts with `created_at` and `last_accessed_at` — [out/08_artifacts_selflearning.json](../../../../spikes/meko/out/08_artifacts_selflearning.json)
- The documented size limit is 5,242,880 decoded bytes (`413 ARTIFACT_TOO_LARGE`) — [Datapack API](https://docs.mekodata.ai/reference/datapack-api/)

### Inferences
- Store the final case file (signals, matched pattern, decision, analyst) as an artifact, and put its `content_hash` into the decision turn's metadata. That gives a tamper-evident link from trace to evidence.

### Gaps
- Artifacts are not searchable, and there is no list-by-conversation filter on MCP (only REST list per datapack).

## 10. Datapack REST API, YSQL connection string, and Postgres (AMP)

### Takeaway
`datapack_ysql_connection_string`, `datapack_ysql_username` and `universe_id` are **always empty** on Meko Cloud, as the docs say they are. A real Postgres is available through **AMP** (`amp_*` MCP tools), and the free tier has a **0.5 vCPU** budget. But AMP is a separate database: it does **not** blend with datapack memory. In the original run nothing was created in AMP.

### Cited Findings
- Both new datapacks (REST and MCP describe) show `universe_id: ""`, `datapack_ysql_connection_string: ""` and `datapack_ysql_username: ""`. The `POST /datapacks` response has empty `db_access {user_name,password,conn_str}` — [out/datapack_rest_signals.json](../../../../spikes/meko/out/datapack_rest_signals.json); [out/datapack_describe_signals.json](../../../../spikes/meko/out/datapack_describe_signals.json)
- The docs say these fields "are empty" — [Datapack API](https://docs.mekodata.ai/reference/datapack-api/)
- `amp_core_budget` returned `{"tier":"free","next_tier":"standard","used_cores":0,"max_cores":0.5,"at_limit":false}`, and `amp_cluster_list` returned `[]` — [out/amp_core_budget.json](../../../../spikes/meko/out/amp_core_budget.json)
- `amp_cluster_create(name, with_writer=True)` defaults to 0.5 vCPU / 4Gi, "sized to fit the free tier". For laptop or app access you need `connectivity_mode="ingress_external"` plus `allowed_cidrs`, a create-time choice that can't be changed. TLS only, user `admin`/`cloud_admin`, and the password is shown once — [out/tools_schema.json](../../../../spikes/meko/out/tools_schema.json); [out/server_instructions.md](../../../../spikes/meko/out/server_instructions.md)
- "AMP is a Postgres database in a datapack" … "Memories, files, and team knowledge stay in the datapack tools, not in AMP." — [Connect to an AMP database](https://docs.mekodata.ai/use-meko/amp/)
- Other useful REST endpoints that worked: `GET /datapacks/{id}` (counts), `/datapacks/{id}/conversations`, `/datapacks/{id}/search-log`, `/datapacks/{id}/artifacts`, `/datapacks/{id}/knowledge-bases/documents`, `/memories?scope=learnings`, `/promoted-memories`, and `/agents` — [ledger](../../../../spikes/meko/out/ledger_snapshot.jsonl)

### Inferences
- "Postgres blending" for the judges likely means AMP Postgres as the system of record (customers, devices, transactions as synthetic tables) next to datapack memory. A free 0.5 vCPU AMP cluster with a public endpoint restricted to the dev machine's IP looks feasible. The orchestrator would join SQL facts with `memory_search` hits in code. This is not verified: creating one needs the user's IP, and the user should decide.
- Alternatively, keep a local Postgres or SQLite as the store and use Meko only for memory, KB and traces. That is cheaper and risks no quota, but it scores less on "Postgres blending".

### Gaps
- Still unknown: whether a free-tier AMP endpoint stays up for days (a next-day `--check` is pending), and what happens when the home IP changes.

### Follow-up spike (2026-12-09): AMP works as the event store
Script: `spikes/meko/test_10_amp.py`; output: [out/10_amp.json](../../../../spikes/meko/out/10_amp.json). Endpoint host, allow-listed IP and password are kept only in the local secrets file.
- `cpu` must be a **string** (`"0.5"`); a float fails pydantic validation before anything is created.
- `amp_cluster_create(with_writer=True, cpu="0.5", memory="4Gi", connectivity_mode="ingress_external", allowed_cidrs=["<home ip>/32"])` returned in **16.8 s**. The one-time password came in `cloud_admin_password`; the response also has a `password_notice`. `amp_compute_list` then returned the writer with `login_user: "admin"` and a public address `ep-<id>.db.mekodata.ai:<port>`.
- The public DNS name did **not resolve for about 1–2 minutes** after creation (the response's `dns_notice` warns about this). The first connection succeeded on the third try, 30 s apart.
- **DNS is flaky in the first minutes.** About 6 minutes after creation, every public resolver (1.1.1.1, 8.8.8.8, 9.9.9.9, 208.67.222.222) briefly answered NXDOMAIN again while `amp_compute_list` still showed the endpoint; a minute later 1.1.1.1 resolved it. Windows then kept serving its cached NXDOMAIN (flushing that cache needs admin), and DNS-over-HTTPS was blocked on this network. `test_10_amp.py` therefore falls back to `nslookup <host> 1.1.1.1` and connects by IP with the original host name kept for TLS (`hostaddr`). The app should do the same, or simply retry for a few minutes after creating an endpoint.
- `--check` about 11 minutes after creation (2026-12-09 13:04 UTC): reconnected as `admin`, **all 2,000 rows were still there**. The multi-day uptime check is still pending.
- Connected as `admin` with `sslmode=require` to database `postgres`: **PostgreSQL 18.2**, connect about 1.0 s from Slovakia.
- `COPY` of 2,000 synthetic events: **0.64 s**. A count, a per-customer 30-minute window function and a "password reset **or email change** within 1 h after a device sighting" self-join (the spike does not model first-seen devices) each took **185–225 ms**, which is mostly network round trip. (The original run recorded only row counts, so it does not show which of the two kinds matched; the script now records that, and the later `--check` recorded the row total of 2,000.)
- The free budget's whole 0.5 vCPU is now used by this cluster's writer endpoint (`budget_after` in the output: `at_limit: true`). Another cluster can still be created without a writer, and deleting just this endpoint (`amp_compute_delete`) frees the budget; per the AMP docs a re-created writer on the same root keeps the original password.
- **TLS identity is not verifiable with public CAs.** `sslmode=verify-full` with the system CA store failed with "certificate verify failed", so the connection uses `sslmode=require` (encrypted, but the server's identity is not checked). Ask Meko for its CA certificate; `test_10_amp.py` switches to `verify-full` when `AMP_SSLMODE` and `AMP_SSLROOTCERT` are set.
- The benchmark table now lives in its own schema, `spike.events`, so a rerun can never truncate a project table (the original load used `public.events`; it was moved with `ALTER TABLE ... SET SCHEMA`, and a later `--check` again counted 2,000 rows).
- Conclusion: AMP is fast enough to be the project's event store and the "Postgres inside the context" story. Plan for a fresh IP allow-list if the home IP changes (an endpoint setting is create-time only, so that means a new writer or cluster), and keep the identical SQL runnable against a local Postgres as a fallback.
- The portal was not inspected.

## 11. Latency, quota ledger, quirks and bugs

### Takeaway
MCP calls take 0.5–2.5 s each (searches about 1.0–1.5 s p50), and REST calls about 2 s from this machine. A 4-agent pipeline that does one search and one write per agent costs roughly 8–10 s if run serially, so parallelize per agent. The research used about a quarter of the allotted budget.

### Cited Findings
- Latency p50 per call (ms; n in brackets) from the ledger — [ledger_report.py](../../../../spikes/meko/ledger_report.py), [out/ledger_snapshot.jsonl](../../../../spikes/meko/out/ledger_snapshot.jsonl):

| Call | p50 | min–max | n |
|---|---|---|---|
| initialize (session) | 793 | 542–1184 | 11 |
| memory_add | 825 | 732–1067 | 10 |
| memory_search | 1084 | 850–1321 | 10 |
| context_search | 1542 | 777–1847 | 15 |
| knowledgebase_search | 1037 | 790–2251 | 4 |
| conversation_create | 1974 | 1753–2333 | 5 |
| conversation_add_message | 1014 | 602–1124 | 3 |
| conversation_get (with messages) | 1332 | – | 1 |
| memory_get_all / get_by_id | 668 / 1026 | 527–2256 | 6 / 5 |
| memory_update | 3029 | – | 1 |
| memory_promote | 622 | – | 1 |
| artifact_put / get | 1475 / 590 | 663–2287 | 2 / 1 |
| knowledgebase_upload_document | 2411 | – | 1 |
| KB indexing (1.1 KB .md) | about 5 s end to end | – | 1 |
| selflearning_status / verify | 1193 / 1817 | – | 2 / 1 |
| REST GET (most routes) | about 2000 | 914–2457 | about 35 |

- Final quota ledger (research budget / actual). context_search 15 / 60, plus 1 `selflearning_verify` replay that "counts against the user's search limit". memory_search 10 / 60. knowledgebase_search 4 / 30. Conversation turns 3 / 40 (one was a same-seed resend). memory_add 10 / 200, plus 7 server-extracted memories (whether they count is unknown). KB uploads 1 / 5. Datapacks created 2 / 3 (one extra `POST /datapacks` failed with 404 and created nothing). Conversations created 5. No AMP resources — [out/ledger_snapshot.jsonl](../../../../spikes/meko/out/ledger_snapshot.jsonl); [Self-learning](https://docs.mekodata.ai/concepts/how-meko-learns/self-learning/)
- The pricing page lists free-tier caps as 10 datapacks, 1,000 conversations, 10,000 memory adds, 10M workbench tokens, 100 MB knowledge and a 5 MB max file. It does not show search caps or reset behavior — [Pricing](https://mekodata.ai/pricing/)
- No HTTP 429 was hit; the helper throttles to 1 call per 1.1 s — [meko_client.py](../../../../spikes/meko/meko_client.py)

Tool → observed behavior summary:

| Tool | Real behavior |
|---|---|
| memory_add | Verbatim, synchronous, returns id; no dedup; metadata kept; `agent_id` stored (default `meko_agent`) |
| memory_search | Cross-agent within datapack; `agent_id` ignored; `run_id` = conversation filter; min-score 0.2 floor |
| context_search | 3 buckets plus `match_quality`/`agent_hint`/`token_savings`; band from raw score; conversation bucket always empty here; logged for self-learning |
| knowledgebase_search | Hybrid plus rerank, usually 1 chunk; finds promoted memories (bad distance) |
| memory_get_by_id | Ignores `datapack_id` |
| memory_update | Any agent can edit; original `agent_id` kept; no editor audit |
| memory_promote | Irreversible move to collective memory plus KB, new id; afterwards invisible to context_search |
| conversation_add_message | Async accepted; stores reasoning/plan/metadata; `seed` dedups; triggers LLM memory extraction |
| conversation_get | Returns turns with reasoning/plan/metadata; conversation metadata as Python-repr string |
| track_token_usage | `{"recorded": true}`; not visible via API |
| artifact_put/get | sha256 content-addressed, idempotent, datapack-scoped |
| selflearning_* | Work; useful gap analysis; verify's "improved" is over-optimistic |
| amp_* | Real Postgres; free 0.5 vCPU; separate from memory |
| datapack_describe etc. | Require `conversation_id`, errors returned in-band |

### Inferences
- Budget for live demos: one case run with this protocol is about 4 memory_add + 4 memory_search + 1 context_search + 2 turns. The binding meter is memory_search: 1,000 lifetime searches / 4 per case = about 250 case runs (minus what research already used), and conversation turns cap it at about 500. Use the cheaper per-case protocol in the report, and mocks or a cache for dev loops.

### Gaps
- There is no API to read remaining quota, so usage must be tracked client-side (as the ledger does).

## 12. Design recommendations for Remember the Attacker

### Takeaway
Build on `memory_add` + `memory_search` across two datapacks, one conversation per case for traces, the KB for the playbook, artifacts for case files, and the search log and self-learning for a "what we're missing" view. Avoid `memory_promote` for patterns, and don't gate decisions on Meko's `match_quality`.

### Cited Findings
- Recommendations are derived from sections 2–11 above, especially paraphrase recall ([out/05_patterns_semantic.json](../../../../spikes/meko/out/05_patterns_semantic.json)), the promotion bug ([out/09_promoted_and_verify.json](../../../../spikes/meko/out/09_promoted_and_verify.json)), auto-extraction ([out/07_conversations_traces.json](../../../../spikes/meko/out/07_conversations_traces.json)), and AMP ([Connect to an AMP database](https://docs.mekodata.ai/use-meko/amp/))

### Inferences
1. **Datapacks:** `rta-signals` (raw signals from 4 agents plus case conversations) and `rta-patterns` (confirmed patterns as memories, plus the fraud-playbook KB). Always pass `datapack_id`, and refuse calls without it.
2. **Agent identity:** use stable `agent_id`s (`login_agent`, `device_agent`, `transaction_agent`, `support_agent`, `decision_agent`) and also `metadata.source_agent`. Reads are cross-agent anyway, which is the "shared context".
3. **Signal format:** one short sentence per event, with the customer id, device or IP, and timestamp in the text (for the keyword and entity boost). Metadata: `{event_id, customer_id, signal_type, risk, ts, source_agent}`. Deduplicate by `event_id` client-side.
4. **Correlation step:** for each new signal, run `memory_search` in signals with the customer id plus the behavior, and in patterns with a behavior-only description. Accept a pattern when top-1 is ≥ about 0.40 with a margin over 2nd (calibrate on synthetic data). Ignore `agent_hint`. **Superseded by phase 2:** customer lookups go to SQL, and recalled patterns are candidates checked by rules plus the model, not accepted by score ([research_phase_2.md](research_phase_2.md), section 1).
5. **Confirmed pattern loop:** on analyst confirmation, `memory_add` the new or updated pattern to `rta-patterns` (metadata `pattern_id`, `confirmed_cases`), or `memory_update` the existing one. Do not `memory_promote` until the vector issue is fixed. If promotion is shown, keep a memory copy.
6. **Explainability:** one conversation per case. Each decision is one turn with `reasoning`, `plan`, and metadata holding `matched_patterns`, `evidence_memory_ids` and `artifact_hash`. The UI renders it from `conversation_get` and `memory_get_by_id`. Link the Meko portal trace for the deep Langfuse view.
7. **Auto-extraction:** don't paste raw signal text into turn `input`; reference ids instead. Otherwise Meko creates paraphrased duplicate memories attributed to `decision_agent`. Use extraction deliberately for analyst feedback ("customer always logs in from Bratislava"), which then becomes a reusable baseline memory. That is a nice "learning" demo.
8. **Knowledge:** upload the playbook markdown to the KB. One `context_search` per decision shows memory and KB side by side and feeds the self-learning panel.
9. **Postgres blending:** optionally provision one free AMP cluster (0.5 vCPU, `ingress_external` with the dev IP) for synthetic customers, devices and transactions. The orchestrator joins SQL rows with Meko memory hits. Ask the user before creating it. (**Historical; superseded:** the cluster exists since 2026-12-09 and AMP is the core event store with a local Postgres fallback, report decision 2.)
10. **Client plumbing:** one MCP session per agent process; a wrapper that unwraps `{"result": …}` and raises on in-band errors; a 1.1 s throttle or a token bucket; a client-side quota ledger; scrub `user_email` and `user_name` from anything shown in the UI.

### Gaps
- Score calibration on a realistic corpus (hundreds of signals, dozens of patterns) is still needed before fixing thresholds.
- Multi-user and member-role behavior and the restricted conversation source remain untested. AMP provisioning works (section 10, follow-up spike); its multi-day uptime is not yet checked.
