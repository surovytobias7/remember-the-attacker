# Architecture & Engineering Playbook — "Remember the Attacker" on Meko (ContextCon, deadline Jan 17, 2027)

Scope: how to architect, build, evaluate, test and present a solo-built multi-agent account-takeover (ATO) detector that uses Meko shared memory. Research done 2026-12-08. Notes on sourcing: Meko facts come from docs.mekodata.ai pages fetched today; Claude API facts come from Anthropic platform docs as captured in the Claude API reference bundled with Claude Code (model table cached 2026-11-03); framework facts for LangGraph / OpenAI Agents SDK / CrewAI were **not** verified in this session and are flagged as such.

> **Quota update (2026-12-09):** the account is now on the Meko Standard plan until 1 Feb 2027, so quotas reset monthly. Statements below about one-time Free quotas describe the account at research time; the report's quota section has the current limits.

> **Superseded in part by phase 2 (2026-12-09):** the model choice and cost figures below assume Claude Haiku over the paid API. The project now calls **Claude Opus 5.5 through the local Claude Code CLI** at no extra cost, with a rules-only fallback, and does exact-entity lookups in SQL rather than Meko. See [research_phase_2.md](research_phase_2.md) and the report's decision 11. The seed plan in section 5 and the schedule in section 8 are superseded too: the report tunes on seeds 0–1, reports seeds 2–6 only after the tuning freeze commit at the start of W5, and has its own week plan.

---

## 1. Agent framework choice (Anthropic SDK + `mcp` client vs Claude MCP connector vs LangGraph vs Pydantic AI vs OpenAI Agents SDK vs CrewAI)

### Takeaway
Use the **plain Anthropic Python SDK + the official Python `mcp` client, wrapped in your own small `MemoryGateway` class**. Python code (not the model) decides when Meko memory is read or written. That gives reproducible evaluation, exact quota control, and easy record/replay. Use the LLM (Claude Haiku 5.5) only for structured judgments: per-channel observations and the final decision with an explanation. Optionally, add one "investigator" mode that uses the Claude **MCP connector** to show model-driven `context_search` in the demo, but keep it out of the evaluation runs.

### Cited Findings
**Meko connection facts**
- Meko's MCP server is at `https://mcp.mekodata.ai/mcp`. "Any MCP-capable framework can register with the Meko MCP server … using an API key." The page shows no code samples for any framework. — [Meko: Connect programmatically](https://docs.mekodata.ai/use-meko/connect/connect-programmatically/)
- API keys are created under Settings > API Keys and start with `mko_tkn_`. The REST API uses `Authorization: Bearer mko_tkn_…` and **requires a `User-Agent` header**; requests without one are rejected. — [Meko Datapack API](https://docs.mekodata.ai/reference/datapack-api/)
- The MCP tool reference lists 32 tools. Tools take a `datapack_id` parameter; the page mentions no header for this. Tool-level `scope` arguments were retired in v2.1.0. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)
- Tool parameters relevant to this design, from the same reference ([Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)):
  - `context_search(query, conversation_id, agent_id, datapack_id, limit, force_source=auto|conversation|memory|knowledge_base)`: searches memory, the knowledge base and past conversations in parallel and returns separate buckets.
  - `memory_add(text, conversation_id, agent_id, run_id, metadata, messages, datapack_id)`: stores a fact with **no duplicate check**.
  - `memory_search(query, …, limit (default 10), datapack_id, run_id)`: "An error response means the search failed, not that nothing matched."
  - `memory_get_all(…, promoted, page, page_size ≤100)`.
  - `memory_promote(conversation_id, memory_ids, agent_id, datapack_id)`: a **one-way** move of memories to the shared layer. Owners and maintainers only. The docs say to "preview and get confirmation first".
  - `conversation_create(agent_id, session_id, datapack_id, title, run_id, metadata)`.
  - `conversation_add_message(conversation_id, input, output, agent_id, reasoning, plan, metadata, seed, datapack_id)`: Meko extracts facts asynchronously.
  - `track_token_usage(conversation_id, name, input_tokens, output_tokens, total_tokens, model, message_id, datapack_id)`: attaches model spend to a conversation trace.
  - `artifact_put` / `artifact_get`: idempotent by SHA-256, ≤5 MB. Free-tier artifacts expire after 30 days without access.
  - `knowledgebase_upload_document`: returns a presigned URL valid 5 minutes. Free tier caps files at 5 MB.
  - `datapack_create(name, …, folder_id)`.
  - `selflearning_*`: Meko Cloud only; owner or maintainer required.
- `agent_id` on many tools is for **trace attribution, not filtering**. This applies to `conversation_list`, `memory_search` and `memory_get_all`. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)

**Python and Claude SDK options**
- The official Python MCP SDK requires Python 3.11+. Its current README shows a high-level client: `from mcp import Client`, then `async with Client("http://…/mcp") as client: await client.call_tool("add", {...})`. "A URL means Streamable HTTP." The README does not show how to pass auth headers. — [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk)
- The Anthropic Python SDK ships MCP conversion helpers. With `pip install anthropic[mcp]` (Python 3.10+), `from anthropic.lib.tools.mcp import async_mcp_tool` wraps MCP tools for the SDK's beta tool runner. The SDK docs recommend these helpers over the server-side connector "when you need local MCP servers, prompts, resources, or more control over the MCP connection." — [anthropic-sdk-python](https://github.com/anthropics/anthropic-sdk-python), via the Claude API reference bundled with Claude Code
- **Claude MCP connector** (beta `mcp-client-2025-11-20`): Anthropic makes the MCP connection server-side. It needs `mcp_servers=[{"type":"url","url":…,"name":…,"authorization_token":…}]` **plus** `tools=[{"type":"mcp_toolset","mcp_server_name":…}]`; omitting the toolset is a validation error. The toolset accepts `default_config: {"enabled": false}` and per-tool `configs` for allowlisting. — [Anthropic MCP connector docs](https://platform.claude.com/docs/en/agents-and-tools/mcp-connector), via the bundled Claude API reference
- The MCP connector is beta on the Claude API. It is not available on Bedrock or Vertex. — Claude API reference (platform availability table) bundled with Claude Code; [Anthropic docs](https://platform.claude.com/docs/en/agents-and-tools/mcp-connector)

**Pydantic AI**
- Pydantic AI connects to remote MCP servers via `MCPToolset(url)`: Streamable HTTP by default, SSE if the path ends in `/sse`. Static headers go in `headers=`. `auth=` takes a bearer token, an `httpx2.Auth`, `'oauth'`, or a per-run function. Tool lists are cached once per agent run (`cache_tools=False` to disable). `.prefixed('name')` avoids name clashes. A `process_tool_call` hook can intercept calls. Tracing uses Logfire (`logfire.instrument_pydantic_ai()`). The page documents **no general model-free "direct call"** of arbitrary MCP tools; `call_tool_for_app` exists only for app-visible tools. — [Pydantic AI MCP client docs](https://pydantic.dev/docs/ai/mcp/client/)

**Claude Haiku 5.5 behavior**
- Claude Haiku 5.5 (`claude-haiku-5-5`) costs $0.10 / $0.50 per million input/output tokens for prompts up to 100K tokens, and $0.50 / $2.50 beyond that.
  - Thinking is adaptive and **on by default**, with default effort `medium`. It can be turned off only at effort `high` or below.
  - Use `output_config.format` (structured outputs) or `strict: true` tools for schema-valid JSON.
  - Assistant prefill returns a 400 on current models.
  - Source: [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing) and models table, via the Claude API reference bundled with Claude Code (cached 2026-11-03)

### Inferences
**Comparison matrix** (this is my judgment; the LangGraph, OpenAI Agents SDK and CrewAI rows rely on prior knowledge not re-verified this session):

| Option | MCP maturity | Who controls memory I/O | Tracing | Solo-dev simplicity | Windows |
|---|---|---|---|---|---|
| Anthropic SDK + `mcp` client (own loop) | Official SDKs on both sides | **Your code** (deterministic) | Your own JSONL trace plus Meko traces | High: fewest abstractions | Pure Python, fine |
| Claude MCP connector | Beta; server-side connection | **Model** decides tool calls | Tool-use blocks in the response; Meko traces | Very high for demos | N/A (server-side) |
| Pydantic AI | Good (`MCPToolset`, headers/auth) | Mostly the model; hooks possible | Logfire/OTel | Medium | Fine |
| LangGraph + langchain-mcp-adapters | Good (unverified) | Graph nodes can call deterministically | LangSmith (paid tiers) | Medium-low: more concepts | Fine |
| OpenAI Agents SDK | Good MCP support (unverified); Claude via LiteLLM adapter | Mostly the model | Built-in tracing goes to OpenAI by default (unverified) | Medium; awkward with Claude | Fine |
| CrewAI | MCP adapter exists (unverified) | The model/crew | Own | Low control; nondeterministic | Fine |

- The project needs deterministic control over **when** memory is touched. The free-tier quota is one-time (see Q2), and the with/without-memory comparison must change only one variable. Model-decided memory calls (MCP connector, CrewAI, default Pydantic AI agents) make the number of Meko calls per run variable and the evaluation non-reproducible.
- Recommended layering:
  1. A `MemoryGateway` Python class that wraps `mcp.Client` against `https://mcp.mekodata.ai/mcp`. Pass the bearer key via a custom httpx client or headers; verify this in a spike, because the README does not document auth headers.
  2. The gateway exposes typed methods: `write_signal()`, `recall_entity()`, `recall_patterns()`, `promote()`, `log_turn()`, `track_tokens()`. (**Superseded by phase 2:** `recall_entity()` becomes a SQL lookup outside the gateway; see the report's sub-problem 1.)
  3. The gateway adds rate limiting, an on-disk cache, and record/replay modes.
  4. Agents are plain functions: build prompt → call `client.messages.create(model="claude-haiku-5-5", output_config={"format": …})` → return a Pydantic model.
- The "multi-agent" story comes from separate role prompts, separate Meko `agent_id`s (for trace attribution), and a shared datapack. It does not need a heavy framework. Judges score "use of Meko" (30%) on what Meko does, not on which agent framework is used.
- Demo flourish (optional): an "Ask the investigator" box in the UI uses the MCP connector with an allowlist of `context_search`, `memory_search` and `memory_get_all` only (`default_config: {"enabled": false}` plus `configs`). An analyst can ask "Have we seen this device before?" and Claude queries Meko live. This shows MCP-native use without affecting the evaluation. Never let the connector call `memory_delete_*`, `datapack_delete` or `memory_promote`.
- Haiku 5.5 settings: for per-event classification, use effort `low` (or disable thinking at ≤`high` effort) and keep outputs short. This keeps cost predictable.

### Gaps
- Exact auth header format for the **MCP** endpoint (as opposed to REST) is not stated on the Meko pages fetched. Assume `Authorization: Bearer mko_tkn_…` and verify in the Day-1 spike.
- Meko connector pages for LangChain / CrewAI / Pydantic AI / Strands were not found in the docs navigation. The navigation lists Connect, API keys and Build-agentic-apps pages, but no per-framework connector pages surfaced.
- How to pass custom headers with the new `mcp.Client` high-level API was not shown in the README. The lower-level streamable-HTTP client with an httpx client factory may be needed.
- LangGraph, OpenAI Agents SDK and CrewAI MCP specifics were not re-verified in this session.

---

## 2. Orchestration pattern, event bus, replay, idempotency/caching, quota math

### Takeaway
Use a **deterministic pipeline**: replay → SQL/Python feature extraction and rules prefilter → only suspicious "cases" go to LLM channel agents → a Meko read/write protocol at fixed points → a decision agent. Use an in-process `asyncio.Queue` as the bus. Budget Meko calls per case, not per event, and put a content-addressed cache in front of every Meko search.

### Cited Findings
**Meko quotas and limits**
- Free-tier quotas are **one-time totals** (paid plans reset monthly). The meters are: conversation turns, memory adds and searches, knowledge base searches, searchable conversation turns, and Workbench tokens. Context searches are capped at 1,000 on Free. When a limit is hit the tool returns `free_tier_limit_reached`. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)
- The only MCP rate limit stated is for `selflearning_verify` (about 10/min per datapack per user). — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)
- REST limits: **60 requests/min per API key with a burst of 10** (the error is `PAT_RATE_LIMITED` with `Retry-After: 60`), and 10 req/s per client IP with a burst of 20 (`RATE_LIMITED`). — [Meko Datapack API](https://docs.mekodata.ai/reference/datapack-api/)
- Free tier allows 10 datapacks per account, and **deleting a datapack does not restore the slot**. Knowledge base storage is 100 MB total on Free. — [Meko Datapack API](https://docs.mekodata.ai/reference/datapack-api/)
- `memory_add` has no duplicate check. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)
- `conversation_add_message` triggers asynchronous fact extraction. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)

**Claude caching and batching**
- Claude prompt caching works on prefix match (tools → system → messages). The minimum cacheable prefix on Claude Haiku 5.5 is 512 tokens. The Message Batches API runs asynchronously at 50% cost. — Claude API reference bundled with Claude Code; [Anthropic prompt caching docs](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)

### Inferences
**Pipeline**
1. **Replayer** reads `events` ordered by `ts` from the event store. It emits each event into an `asyncio.Queue`, sleeping `(ts_i − ts_{i−1}) / speed`. `speed` is a UI slider (e.g. 1×, 60×, 600×, "max"). Use a seeded RNG for anything stochastic.
2. **Feature extractors** (pure Python or SQL window queries) compute per-account rolling features, for example:
   - new device fingerprint, new ASN or geo, impossible travel
   - failed-login burst, password reset after a support contact, MFA method change
   - new payee + large transfer within N minutes of a credential change
   - device seen on another account (the cross-account signal that shared memory is meant to catch)
3. **Rules prefilter** produces a risk score. Below threshold, the event is auto-allowed with no LLM and no Meko call. Above threshold, a **case** opens (or updates) for the account/session.
4. **Channel agents** run on the case: Login, Device, Transaction, Support. Each returns a structured `Observation{channel, entities, indicators, severity, rationale}`.
5. **Meko protocol** (fixed points, so quota is predictable):
   - (a) on case open, one `context_search` / `memory_search` over **confirmed patterns** keyed by an entity-signature query string. **Superseded by phase 2:** candidates come from one `context_search` in `rta-patterns` with a behavior-only query, checked by a verification step (rules plus the model); `memory_search` in signals is optional behavior recall only
   - (b) one `memory_search` over **raw signals** for the case's entities (device FP, IP/ASN, payee, phone). **Superseded by phase 2:** lookup by a customer, device or payee identifier was unreliable (top-1 in 2 of 10), so entity lookups are SQL and (a) uses a behavior-only query; see [research_phase_2.md](research_phase_2.md), section 1
   - (c) after observations, one `memory_add` per channel with `metadata={account, device_fp, ip, payee, event_ids, run_id, seed}` into the raw-signals datapack
   - (d) on decision, one `conversation_add_message` with `reasoning`/`plan`, plus one `track_token_usage`
6. **Decision agent** gets observations, recalled memories and recalled patterns. It returns `Decision{action: allow|step_up|hold|block, confidence, cited_memory_ids, explanation}`. A deterministic guard (e.g. block requires ≥2 independent channels, or a confirmed-pattern match) makes outcomes stable. **Updated in phase 2 (the report's approval policy):** the guard decides only whether a block may be *recommended*; executing it needs analyst approval. Allow and step-up run automatically, and a hold is temporary and goes to an analyst's review queue.

**Quota math** (assumptions: 2,000 events, 10–15% prefilter pass rate, cases grouped per account session, so roughly 60–150 cases per run)
- About 2–3 searches per case gives roughly 150–450 searches per live run. The **1,000 one-time context-search quota supports only about 2–5 full live runs.**
- Therefore:
  - Do live Meko runs only for the headline evaluation and the recorded demo.
  - Use a **record/replay cache**: key = sha256(tool, normalized args, datapack, memory_state_version). Store responses in `cache/meko/*.json`.
  - Use a local **"FakeMeko" stub** (same interface, simple local similarity search over stored memories) for development and multi-seed sweeps, clearly labeled in the README.
- Split meters deliberately. Use `memory_search` on the raw-signals pack and `context_search` on the patterns pack, so the work spreads across separate 1,000-unit meters (the meters are listed separately in the docs).
- Rate limiting: put a token bucket at about 50 calls/min (below the documented 60/min REST limit, conservatively applied to MCP too) with exponential backoff on `PAT_RATE_LIMITED` / `RATE_LIMITED`. 150 cases × ~5 calls ≈ 750 calls, so a live run takes about 15 minutes. Run it as a pre-recorded batch, not live on stage, and replay the recorded run in the UI at any speed.
- Idempotency:
  - Because `memory_add` has no duplicate check, the gateway keeps a local ledger `(run_id, case_id, channel) → memory_id` and skips re-adds on retries.
  - Put `run_id` and `seed` in every write so a run's memories can be wiped with `memory_delete_all(run_id=…)`.
  - Use a fresh datapack per experiment arm only sparingly: there are 10 datapacks max, and slots are not restored on delete.
- Asynchronous fact extraction from `conversation_add_message` means do not rely on extracted facts being searchable immediately. Write explicit `memory_add` facts for anything the next case must recall.
- Event bus: an `asyncio.Queue` is enough for one process and about 2,000 events. Redis adds a container for no judging benefit. Postgres LISTEN/NOTIFY is a nice "Postgres in the loop" touch only if the DB supports it (see Gaps).
- LLM budget estimate (Haiku 5.5):
  - About 150 cases × 5 LLM calls ≈ 750 calls per run.
  - About 2.5K input tokens each ≈ 1.9M input tokens ≈ $0.19. About 400 output tokens each ≈ 0.3M ≈ $0.15. **Roughly $0.35–$0.60 per full run.**
  - 20–30 runs fit comfortably inside $5–20.
  - Keep a ≥512-token stable system prompt per role to benefit from caching. Batch API (50%) is an option for offline eval sweeps.

### Gaps
- Whether MCP tool calls count against the same 60 req/min per-key limit as REST is not documented. The task brief's "~60 req/min" is assumed to apply.
- Whether `context_search` and `memory_search` really draw from separate quota meters should be confirmed in the Meko portal usage page.
- Whether YugabyteDB YSQL supports `LISTEN/NOTIFY` was not verified this session. Treat it as unsupported unless proven. **Resolved in phase 2:** `LISTEN/NOTIFY` works on AMP (one notification arrived between two connections: 114.7 ms in an earlier probe with a fixed channel, 124.5 ms in the committed rerun with a per-run channel); see [research_phase_2.md](research_phase_2.md), section 2.

---

## 3. Data layer: local Postgres vs YugabyteDB (yugabyted in Docker) vs Meko AMP / datapack YSQL

> **Historical recommendation, superseded:** the AMP spike (2026-12-09) passed, so the event store is **AMP**, with the same vanilla SQL runnable on local Postgres as the fallback (report, decision 2). The text below is the phase 1 reasoning.

### Takeaway
Store raw events and features in **YugabyteDB via `yugabyted` in Docker** (the sponsor's database, Postgres wire protocol on port 5433). Keep all SQL vanilla Postgres-compatible so `DATABASE_URL` can point to plain Postgres or SQLite-free local Postgres as a fallback. Treat Meko **AMP** (a Postgres database inside a datapack) as a stretch goal. The brief's `datapack_ysql_connection_string` is documented as **empty**.

### Cited Findings
**YugabyteDB in Docker on Windows**
- The official Docker quick start runs `yugabytedb/yugabyte` with `-p 5433:5433` (among other ports) and `bin/yugabyted start --background=false`. 5433 is the YSQL (PostgreSQL-compatible) port. — [YugabyteDB Docker quick start](https://docs.yugabyte.com/stable/quick-start/docker/); [YugabyteDB default ports](https://docs.yugabyte.com/latest/reference/configuration/default-ports/)
- On Windows + Docker, a Yugabyte staff member said running on Windows + Docker "isn't totally supported", citing clock-sync and performance issues; the user reported port 5433 closing after heavy writes. — [Yugabyte forum: 5433 port closed after 10000 writes](https://forum.yugabyte.com/t/5433-port-was-closed-after-write-data-10000-times/1123)
- A separate report has `ysqlsh` refusing connections because `localhost` resolved to IPv6 `::1` after a Docker update. A workaround is to run `ysqlsh` inside the container (`docker exec -it yugabyte bash -c 'ysqlsh -h $(hostname) -p 5433'`). — [Yugabyte forum: connection refused](https://forum.yugabyte.com/t/ysqlsh-could-not-connect-to-server-connection-refused/848)

**Meko AMP and the datapack YSQL field**
- **AMP** is "a Postgres database that lives in a datapack"; memories, files and knowledge stay in the datapack tools. Constraints:
  - Each tier has a compute budget summed across datapacks; creating or resizing past it is refused.
  - Only the datapack owner can create databases.
  - A default `cluster_ip` endpoint is reachable only inside Meko. Connecting from your machine needs a public `ingress_external` writer with an allow-list no broader than /24 (IPv4).
  - The writer password is shown **once**.
  - Source: [Meko AMP](https://docs.mekodata.ai/use-meko/amp/)
- The Datapack API's "Read a datapack" response includes a `datapack_ysql_connection_string` field, but the docs say it is empty; the create response's `db_access` is also empty. — [Meko Datapack API](https://docs.mekodata.ai/reference/datapack-api/)
- Meko runs on YugabyteDB, but "You use the MCP tools, not the database." — [Meko docs home](https://docs.mekodata.ai/)
- Meko traces capture the full turn "from user prompt, chain of thought, Meko MCP tool invocations", plus underlying API calls and SQL executions. — [Meko Traces](https://docs.mekodata.ai/concepts/traces/)

### Inferences
- **Recommended**: `docker compose up` with a single-node `yugabyted` service, plus the Python app reading/writing via `psycopg` (v3) to `postgresql://yugabyte@127.0.0.1:5433/yugabyte`.
  - Use `127.0.0.1`, not `localhost`, to avoid the IPv6 issue.
  - The load is about 2,000 events, far below the "heavy writes" problem reported.
  - Fallback: `postgres:16` on 5432 with the same schema. Ship both in `docker-compose.yml` profiles (`--profile yb` default, `--profile pg` fallback), so judges without a working Yugabyte container can still run it.
- Docker Desktop on Windows 11 needs WSL2. Allocate ≥4 GB RAM in WSL settings. Yugabyte is heavier than Postgres. (General Docker knowledge, not re-verified this session.)
- **"Blend Postgres into context"** pattern judges will recognize (a sponsor theme), in four steps:
  1. Raw facts live in SQL: `events`, `accounts`, `devices`, and `cases`, `decisions`, `feedback`.
  2. Per case, a SQL query builds a compact "account dossier" (last 24h logins, devices, payees, support contacts) that goes into the agent prompt.
  3. The distilled cross-channel *learning* is written to Meko memory with SQL row ids in `metadata`, so every Meko memory links back to the exact rows.
  4. The UI shows "SQL evidence ↔ Meko memory ↔ decision" side by side.
- Optional AMP stretch: create an AMP database inside the patterns datapack to hold the `confirmed_patterns` table. This puts structured patterns and semantic memory in the same Meko datapack, and Meko traces may then show the SQL executions. Only attempt it after the core works. Risks: compute budget, one-time password, IP allow-list changes when your home IP changes.
- Datapack layout (fits within 10 slots, with spares):
  - `rta-raw-signals`: per-channel observations; private memories per agent
  - `rta-confirmed-patterns`: promoted/curated attacker patterns and playbooks
  - optional `rta-kb`: fraud playbook docs uploaded to the knowledge base, so `context_search` returns knowledge-base hits too
  - `rta-eval-sandbox`: for experiments
  - Keep 4+ slots spare.

### Gaps
- No Meko doc fetched explains how to obtain a working YSQL connection string per datapack. The field is documented as empty. AMP is the documented route.
- AMP's free-tier compute budget size is not stated on the page.
- Exact Yugabyte image tag and memory needs on Docker Desktop/WSL2 were not verified.

---

## 4. UI for the demo

### Takeaway
**Streamlit** is the fastest route to a polished, single-language (Python) demo, with Plotly for the timeline and charts. Next.js + FastAPI looks better but roughly doubles the UI effort for a solo developer.

### Cited Findings
- No UI-framework documentation was fetched in this session (tool budget spent on Meko, Claude API and data-layer sources). See Gaps.
- Meko's portal already shows decision traces (data operations, latencies, per-interaction token usage, LLM reasoning, MCP tool execution logs), and "Viewing decision traces in the portal is included on Free." — [Meko Traces](https://docs.mekodata.ai/concepts/traces/)

### Inferences
- **Recommended screens** (Streamlit multipage or tabs):
  1. **Live replay**: a speed slider, an event timeline (Plotly scatter: x = time, y = channel lanes login/device/transaction/support, color = risk), and an **agent activity feed** (st.chat_message-style cards: "Device agent: device FP d-91 seen on 3 other accounts (Meko memory #…)").
  2. **Attack story view** for one account: the ordered event chain with the step where the system acted ("blocked before transfer completed").
  3. **"Why?" panel**: a plain-language explanation (3 bullets max) plus an evidence table with three columns (SQL rows, Meko memories recalled with score, confirmed pattern matched) and a link/screenshot to the Meko portal trace. Aim for a non-engineer to read it in two minutes.
  4. **Memory ON vs OFF**: grouped bar chart (ATOs caught before completion, false positives, median events-to-detection, cost per 1k events) across seeds with error bars, plus a table.
  5. **Analyst review / promotion**: a queue of candidate patterns with a "Confirm & promote" button. This calls the HITL promotion flow, mirroring Meko's documented "preview and get confirmation first" for `memory_promote` ([Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)).
- Polish tips: use a dark theme in `.streamlit/config.toml`, use `st.metric` deltas for "with memory vs without", and use `st.status` for agent steps. Pre-compute runs and load them from JSONL so the UI never waits on Meko or LLM during the video.
- Gradio is weaker for dashboards. A React timeline alone needs a backend anyway. Next.js is only worth it if Streamlit is finished by week 4 and time remains. Do not plan for it.

### Gaps
- No current (Dec 2026) Streamlit/Next.js/Gradio docs were consulted. Component availability (e.g. `st.status`, `st.chat_message`) is from prior knowledge and should be confirmed against the installed version.

---

## 5. Evaluation harness (baseline vs Meko, seeds, metrics, charts, cost accounting)

### Takeaway
Use three experimental arms over the same seeded synthetic world:
- **A**, isolated agents with no shared memory
- **B**, shared raw-signal memory
- **C**, shared memory + confirmed patterns

Report detection *before completion*, false-positive rate, time-to-detect and cost. Use local FakeMeko for multi-seed sweeps and real Meko for 1–2 headline runs, and disclose this in the README.

### Cited Findings
- `track_token_usage` records `input_tokens`, `output_tokens`, `total_tokens` and `model` against a conversation trace. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)
- Meko traces include per-interaction token usage and per-stage latencies (embedding, search, retrieval). — [Meko Traces](https://docs.mekodata.ai/concepts/traces/)
- `run_id` is accepted by `memory_add`, `memory_search` and `memory_delete_all`, which lets runs be isolated and cleaned up. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)
- Haiku 5.5 pricing is $0.10 / $0.50 per million tokens (≤100K-token prompts). — [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing), via the bundled Claude API reference

### Inferences
- **Synthetic world design per seed**:
  - About 300 legitimate users and about 1,700 benign events.
  - About 25 ATO campaigns run by a handful of **attacker personas**. Each persona reuses some infrastructure (device FP, ASN, mule payee, SIM-swap support script) across victims and **staggers campaigns over time**.
  - Shared memory pays off precisely when campaign k+1 reuses artifacts from campaign k, seen by a *different channel agent*.
  - Include "hard negatives": a legit user on a new phone, travel, or a real support call.
  - Ground truth labels go in a separate table that agents never read.
- **Metrics** (per arm, per seed):
  - (1) **ATO caught before completion** (blocked or stepped-up before the fraudulent transfer event)
  - (2) recall at campaign level
  - (3) false-positive rate and **step-up friction on legit users**
  - (4) median events/minutes from first attacker touch to action
  - (5) **repeat-attacker recall** (campaigns 2..n of a persona), the headline "remember the attacker" metric
  - (6) LLM $ and tokens per 1k events, and Meko calls per case
  - (7) latency per case
- **Seeds**: use 5 seeds with FakeMeko for all arms (≈15 runs × ~$0.5 ≈ $7.5 of LLM; cut cost by caching LLM responses keyed by prompt hash, since arm A's prompts repeat). Then do one live-Meko run of arm C (and optionally B) on seed 0 for the demo and the "real Meko" row of the results table.
- Implementation:
  - `rta eval --arms A,B,C --seeds 0-4 --meko fake|live` writes `runs/<arm>/<seed>/decisions.jsonl` plus `metrics.json`.
  - `rta report` produces matplotlib PNGs and a Markdown table injected into the README between `<!-- results:start -->` markers.
  - Keep cost accounting in a single `usage.jsonl` (one row per LLM call: model, tokens in/out/cache, $) and also push it to Meko via `track_token_usage` for live runs.
- Honesty matters for "Impact" and "Technical execution". Report variance, and show at least one failure case where memory caused a false positive (e.g. shared device in a family). Then show how confirmed-pattern gating (arm C vs B) fixes it.

### Gaps
- No public benchmark for synthetic ATO detection was consulted. The metrics are a proposed design, not an industry standard pulled from a source.
- Whether Meko's `selflearning_*` tools (status, shortfalls, verify) could provide an extra "memory quality" metric was not explored; they are documented as owner/maintainer, Cloud-only ([Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)).

---

## 6. Testing strategy (unit, record/replay, eval set, CI)

### Takeaway
Most code (generator, features, rules, guardrails, metrics) is deterministic and unit-testable. Put LLM and Meko behind interfaces that have **Fake** and **Recorded** implementations, so CI never spends quota or needs secrets.

### Cited Findings
- Meko returns `free_tier_limit_reached` when a quota is hit, and quotas on Free are one-time. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)
- The MCP Python SDK speaks Streamable HTTP for URL targets. — [modelcontextprotocol/python-sdk](https://github.com/modelcontextprotocol/python-sdk)
- Structured outputs (`output_config.format`) and strict tools guarantee schema-valid JSON from Claude, which makes LLM outputs assertable. — Claude API reference bundled with Claude Code; [Anthropic docs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)

### Inferences
- **Test layers**:
  1. **Unit tests** (pytest): generator determinism (same seed gives an identical event hash), each feature extractor on hand-made fixtures, rules thresholds, the decision guard, metrics math, the replayer clock (with a fake clock).
  2. **Contract tests** for `MemoryGateway` against `FakeMeko`: idempotent `write_signal`, cache keying, rate-limiter behavior, handling `free_tier_limit_reached` (falls back to cache or a degraded mode and surfaces a UI banner).
  3. **Record/replay**: the gateway and the LLM client each have `mode=live|record|replay`. Recording writes `tests/cassettes/<sha>.json`.
     - Prefer recording at **your interface** (tool name + args → JSON result) rather than HTTP-level VCR. Streamable-HTTP/SSE and session IDs make HTTP cassettes brittle.
     - For the Anthropic SDK, HTTP-level recording (e.g. vcrpy/respx on httpx) is possible but the interface-level cache is simpler.
  4. **Small eval set** (`tests/eval/`): about 12 hand-crafted cases (5 ATO, 5 hard negatives, 2 repeat-attacker), each with an expected action and replayed LLM outputs. Plus a nightly/manual `make eval-live` that spends real quota.
- **GitHub Actions**: `ubuntu-latest`, Python 3.11, `uv sync`, `ruff`, `pytest -m "not live"`, no secrets needed. Optionally add a job that builds the Docker compose (Postgres profile) and runs a 200-event smoke replay with fakes. A green CI badge in the README helps the "code quality" impression.
- Windows dev loop: use `uv` for environments and add a `Makefile` equivalent as `tasks.py`/`justfile` or plain `python -m rta …` commands, because `make` is not native on Windows.

### Gaps
- vcrpy/respx compatibility with the current `mcp` streamable-HTTP client was not verified. Hence the interface-level recording recommendation.

---

## 7. Repo & presentation practices that win hackathons

### Takeaway
Judges reward real-world impact, careful architecture with guardrails, and deep use of the sponsor technology "in ways that would require multiple [systems] otherwise". Make the README a judge's scoring sheet: problem → demo GIF → architecture → **Meko feature-by-feature table** → results → 5-minute quickstart → limitations.

### Cited Findings
- TiDB AgentX Hackathon 2025 had 219 submissions and about 2,100 participants. Winners:
  - 1st PetFit AI: multi-agent pet health with Kafka ingestion + TiDB TTL
  - 3rd AutoIR: noisy AWS logs → explainable incident reports, with guardrails
  - 4th Heydesk: a solo developer
  - Source: [TiDB AgentX 2025 recap](https://www.pingcap.com/blog/tidb-agentx-hackathon-2025-recap/)
- Judges' signals in that recap: top picks "didn't just build something cool, they actually solved real problems"; "Projects didn't just call an LLM, they coordinated specialized agents, implemented safety guardrails"; "Winning teams thought about operational concerns from day one"; "Winners leveraged TiDB in ways that would require multiple databases otherwise." — [TiDB AgentX 2025 recap](https://www.pingcap.com/blog/tidb-agentx-hackathon-2025-recap/)
- Winners "combined vector search with full-text search rather than relying on semantic matching alone." — [TiDB AgentX 2025 recap](https://www.pingcap.com/blog/tidb-agentx-hackathon-2025-recap/)
- Meko's `knowledgebase_search` is hybrid (semantic + keyword), and `context_search` merges memory, knowledge base and conversations in one call. — [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/)

### Inferences
- **README structure**:
  1. One-line pitch plus a badge row (CI, license, Python version).
  2. **The problem** in three sentences, with a stat on ATO losses. A source is needed from another researcher.
  3. **Demo GIF** (≤15 s: attack timeline → block → "why") plus a link to the video.
  4. **Results table** (memory OFF vs ON vs ON+patterns) plus one chart.
  5. **Architecture diagram** (Mermaid in README, renders on GitHub): event store (AMP Postgres; decision 2 in the report) → features/rules → channel agents → Meko (raw-signals datapack, confirmed-patterns datapack, conversations/traces) → decision → UI. Mark the HITL promotion arrow.
  6. **"How we use Meko" table**, one row per tool group: `memory_add`/`memory_search` (shared raw signals), `context_search` (patterns + KB; its conversation bucket, meant for past cases, came back empty and "restricted" in every test, so past cases come from the case store instead), `memory_promote` (HITL-confirmed patterns), `conversation_*` + `track_token_usage` (traces and cost), `knowledgebase_*` (fraud playbook), `artifact_put` (case reports), datapacks (raw vs confirmed separation), AMP Postgres as the event store (decision 2; earlier drafts called it optional). Each row says *why* and links to a code line. This directly targets the 30% "Use of Meko" criterion.
  7. **Quickstart in under 5 minutes**:
     ```
     git clone
     cp .env.example .env    # set MEKO_API_KEY, ANTHROPIC_API_KEY
     docker compose up -d
     uv run rta seed --seed 0
     uv run rta demo         # opens Streamlit with a pre-recorded run, no keys needed
     ```
     Live mode is optional.
  8. **Reproducing results** (`rta eval …`) and cost.
  9. **Limitations and ethics**: synthetic data, FakeMeko for sweeps, false-positive handling, privacy.
  10. Roadmap and license.
- **Video (<5 min)**:
  - 0:00–0:30, the problem and the attacker hook ("the same attacker hit 4 customers through 4 different channels; siloed agents missed it").
  - 0:30–1:00, architecture in one diagram.
  - 1:00–3:00, live replay: campaign 1 is caught late, an analyst confirms the pattern and promotes it, campaign 2 is put on a temporary hold at the login/device stage before the transfer, and the analyst approves the recommended block (the phase 2 approval policy); open the "Why?" panel and the Meko portal trace.
  - 3:00–3:45, results chart, memory OFF vs ON.
  - 3:45–4:30, how Meko is used (the feature table) and cost ($ per 1k events).
  - 4:30–4:50, limitations and next steps.
  - Record at 1080p from pre-computed runs, script every line, and keep a backup of every clip.
- Reproducibility: seeded data generator, pinned dependencies (`uv.lock`), `.env.example`, `docker-compose.yml`, recorded runs committed under `demo_runs/` so judges can see everything without any API key.

### Gaps
- No Elastic Agent Builder or Devpost winner write-ups were fetched (tool budget). Demo-video and repo tips above are practitioner judgment, not sourced.
- No ContextCon-specific judging rubric text was fetched here; the weights are taken from the task brief.

---

## 8. Decomposition into sub-problems, with tools, effort, risks, spikes, and a schedule to Jan 17, 2027

### Takeaway
There are 12 sub-problems, about 21–26 focused dev-days in total. **Front-load the Meko and Yugabyte spikes in week 1**, freeze features on **Jan 11**, and submit by **Jan 16** (one day of buffer before Jan 17, 11:59 PM PT).

### Cited Findings
- Key Meko constraints that shape the plan:
  - one-time free quotas (1,000 context searches)
  - `memory_promote` is one-way and owner/maintainer-only, with preview + confirm
  - 10 datapacks with no slot restore on delete
  - 5 MB free-tier KB files
  - 60 req/min per key (REST)
  - Sources: [Meko MCP server reference](https://docs.mekodata.ai/reference/mcp-server/); [Meko Datapack API](https://docs.mekodata.ai/reference/datapack-api/)
- Windows + Docker Yugabyte instability reports. — [Yugabyte forum](https://forum.yugabyte.com/t/5433-port-was-closed-after-write-data-10000-times/1123)

### Inferences

**Sub-problems** (effort in focused dev-days):

| # | Sub-problem | Goal | Approach & tools | Effort | Key risks | De-risking spike (do first) |
|---|---|---|---|---|---|---|
| 1 | **Meko gateway** | One typed Python API over Meko with caching, rate limiting, record/replay, idempotency, FakeMeko | `mcp` Python SDK (Streamable HTTP), `httpx`, `tenacity` for backoff, `diskcache` or JSON files, Pydantic models | 2 | Auth header format; MCP client API changes (SDK v2 `Client`); quota burn while developing | Day 1: script that lists the 32 tools, creates 2 datapacks, does `memory_add` → `memory_search` → `context_search` → `conversation_create`/`add_message` → `track_token_usage`. Confirm the trace shows in the portal and check the usage counter delta |
| 2 | **Synthetic world generator** | ~2,000 seeded events: users, devices, attacker personas reusing infrastructure, hard negatives, labels | Python + `numpy` RNG, `Faker`; YAML scenario config; output Parquet/CSV plus SQL load | 2.5 | Too easy (rules alone win, memory adds nothing) or too hard | Generate 1 seed. Check that a rules-only baseline misses ≥40% of repeat-attacker campaigns while memory-aware oracle logic catches them, which proves the memory signal exists |
| 3 | **Event store** | Schema plus loaders on YugabyteDB with Postgres fallback (**historical; superseded:** AMP with local Postgres as the fallback, report decision 2) | `docker compose` (`yugabytedb/yugabyte`, `postgres:16` profile), `psycopg[binary]` v3, plain SQL migrations | 1 | Yugabyte on Docker Desktop/WSL2 flakiness; IPv6 localhost | Day 2: `docker compose up`, connect to `127.0.0.1:5433`, insert 2k rows, run a window query. If flaky, switch default to Postgres and keep YB as an option |
| 4 | **Replayer + bus** | Time-ordered replay at adjustable speed into an `asyncio.Queue`; deterministic | asyncio, a fake clock for tests | 0.5 | Async complexity with Streamlit | Replay 2k events at "max" speed into a counter in under 2 s |
| 5 | **Signal extractors + rules prefilter** | Per-channel features and risk score; only ~10–15% of events open cases | SQL window functions + Python; thresholds in config | 2 | Prefilter too aggressive or too lax | Precision/recall of the prefilter vs labels on seed 0 |
| 6 | **Channel agents** (Login, Device, Transaction, Support) | Structured `Observation` per case per channel | Anthropic SDK, `claude-haiku-5-5`, `output_config.format` JSON schema, effort `low`, stable cached system prompts. **Superseded by phase 2:** Opus 5.5 through the local Claude Code CLI with `--json-schema`, plus a rules-only mode (report, decision 11) | 2 | Inconsistent outputs; prompt bloat | 10 cases through the Device agent: 100% schema-valid, cost per call logged |
| 7 | **Shared-memory protocol** | When and what to read/write; memory text and metadata format; entity-keyed queries; raw vs confirmed datapacks | Gateway from #1; memory text template "ENTITY device_fp=… seen with ATO indicators X on account A via channel C at T"; metadata with SQL row ids | 1.5 | Semantic search mismatch on IDs (hashes don't embed well) | Write 20 memories, query by the same device FP from another agent, and measure hit@3. If weak, add natural-language tokens to memory text and filter by metadata. **Phase 2 result:** weak (a device-FP query found none of its 3 rows among 181), so entity lookups move to SQL; see [research_phase_2.md](research_phase_2.md) |
| 8 | **Pattern confirmation + HITL promotion** | Analyst confirms a candidate pattern; it is promoted and/or copied into the confirmed-patterns datapack; later cases match it | `memory_promote` (one-way, owner/maintainer) in a UI button with a preview dialog, plus `memory_add` into the patterns pack; optional KB upload of the fraud playbook | 1.5 | One-way promote mistakes; role permissions | Promote one test memory in a sandbox datapack and verify `memory_get_all(promoted=true)` and `context_search` return it |
| 9 | **Decision engine + guardrails** | allow / step_up / hold / block, with confidence and cited memory ids; deterministic guard rules (phase 2 policy: allow and step-up automatic, hold temporary and queued for an analyst, block recommended by the guard and executed only after analyst approval) | Decision agent (Haiku; **superseded by phase 2:** Opus 5.5 through the Claude Code CLI, rules-only fallback) + Python policy (e.g. block needs a confirmed pattern or ≥2 channels; else step-up) | 1.5 | LLM over-blocking | Run 50 labeled cases; FP rate on hard negatives ≤ target |
| 10 | **Trace and explanation layer** | Plain-language "why" plus evidence; Meko conversation per case with reasoning; token tracking | `conversation_create`/`add_message(reasoning, plan, metadata)`, `track_token_usage`; local `trace.jsonl`; optional `artifact_put` of a case report (Markdown/PDF) | 1.5 | Portal trace not deep-linkable; fact extraction async | Create one case trace and screenshot it in the portal. Record whether a URL can be linked |
| 11 | **Evaluation harness** | Arms A/B/C × seeds; metrics; charts; cost table; README injection | Python CLI (`typer`), `pandas`, `matplotlib`; FakeMeko for sweeps, live for the headline | 2 | Quota exhaustion; nondeterminism | Run arm A vs C on seed 0 with FakeMeko end-to-end; metrics JSON produced |
| 12 | **UI** | Timeline, activity feed, "Why?" panel, memory on/off chart, analyst promotion queue | Streamlit + Plotly; reads pre-computed JSONL; optional live mode | 3 | Polish time sink; Streamlit rerun model vs async | A static page that renders seed-0 timeline + decisions from JSONL |
| 13 | **Repo, docs, video** | README per Q7, Mermaid diagram, GIF, video <5 min | Mermaid, ScreenToGif/OBS, Clipchamp/DaVinci; GitHub Actions CI | 2.5 | Last-minute crunch | Write the README skeleton with placeholder sections in week 1 |

Total ≈ 25 dev-days; trim #8 KB upload, AMP and the investigator chat if behind. (**Historical; superseded:** AMP is now the core event store with a local Postgres fallback, report decision 2, and the investigator chat is dropped, decision 10.)

**Week-by-week schedule** (today is Tue Dec 8, 2026; deadline Sun Jan 17, 2027, 11:59 PM PT):

| Week | Dates | Deliverables | Exit criterion |
|---|---|---|---|
| W1 | Dec 8–13 | Spikes #1 (Meko), #3 (Yugabyte/Postgres), #6 (Haiku structured output); repo skeleton (uv, ruff, pytest, CI); generator v0 (#2); README skeleton | All three spikes green; quota usage per call measured and recorded |
| W2 | Dec 14–20 | Event store + loaders; replayer; feature extractors + prefilter; channel agents v1 against FakeMeko; decision engine v1 | End-to-end run on seed 0 with FakeMeko produces decisions.jsonl |
| W3 | Dec 21–27 (holidays, plan ~50% capacity) | Shared-memory protocol on real Meko; raw vs patterns datapacks; HITL promotion; trace layer | One live run of 1 attacker persona showing campaign-2 caught earlier because of memory |
| W4 | Dec 28–Jan 3 | Eval harness (arms A/B/C, 5 seeds on FakeMeko); results charts; UI v1 (timeline, feed, Why panel) | Results table exists, and the memory benefit is visible (if not, tune the generator, not the metrics) |
| W5 | Jan 4–10 | Headline live-Meko run(s) recorded; UI polish + promotion queue; tests + CI green; README complete with diagram, Meko table, results | **Feature freeze Sun Jan 10/Mon Jan 11** |
| W6 | Jan 11–17 | Video script (Jan 11), recording (Jan 12–13), edit (Jan 14), fresh-clone quickstart test on a clean machine/VM (Jan 14), submit **Jan 16**; Jan 17 = buffer only | Submission confirmed on HackerEarth ≥24 h before the deadline |

**Global risk register**
- Free-tier Meko quota exhaustion: mitigate with the cache, FakeMeko and a per-call usage log. Consider asking the organizers about hackathon credits early (week 1).
- Yugabyte on Windows: the Postgres fallback profile.
- Memory adds no measurable benefit: design the generator so infrastructure reuse across channels is the main detectable signal, and validate in the W1 spike (#2).
- LLM cost overrun: cap via a `max_cases_per_run` setting and a per-run $ ceiling check in the LLM client.
- Scope creep: the investigator chat, AMP and a Next.js UI are explicitly post-freeze "nice-to-haves". (**Historical; superseded:** AMP is core since decision 2; the chat is dropped, decision 10.)

### Gaps
- Effort estimates are judgment-based, for a solo developer using Claude/ChatGPT coding assistants. No source.
- Whether HackerEarth/Yugabyte offer raised Meko quotas for participants was not researched; ask in the hackathon Discord ([Meko Discord linked from docs](https://docs.mekodata.ai/)).
- Meko "Learnings", "Self-learning" and "Trace and resume" pages exist in the docs navigation but were not fetched. They may offer extra Meko-feature hooks (e.g. a self-learning shortfalls report as a "memory quality" slide). — [Meko docs navigation](https://docs.mekodata.ai/)
