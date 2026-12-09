# Agent Memory / Shared-Context Landscape vs. Meko (as of Dec 2026)

Scope note: Researched 2026-12-08. Most product facts come from vendor pages fetched this session; vendor benchmark numbers are marked "vendor-reported". A few classic papers (MemGPT, Generative Agents, A-MEM, Zep, Mem0 papers) are cited by their arXiv IDs from background knowledge and were **not re-fetched this session**. They are flagged "[not re-verified]".

## Q1. Products and libraries: architecture, multi-agent story, provenance, governance, benchmarks, pricing

### Takeaway
The commodity layer is per-user/per-agent fact extraction plus hybrid retrieval: Mem0, Zep/Graphiti, LangMem, Supermemory and Cognee all do it. Multi-agent sharing mostly comes down to scoping IDs (Mem0), attaching the same block (Letta) or mounting the same store with read/write scopes (Claude Managed Agents). None of the products found combine evidence-backed, governed promotion of learnings from private to shared memory with decision traces in one store. That combination is the open space.

### Cited Findings

**Mem0 (incl. graph memory, OpenMemory)**
- Memory comes in working, episodic, semantic, procedural and hierarchical layers. Facts are extracted in a single pass, and agent-generated facts are weighted equally to user-stated ones. — [Mem0 State of AI Agent Memory 2026](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- Retrieval runs semantic, BM25 and entity-matching passes in parallel and fuses them into one score. Graph support is now built-in entity linking rather than an external graph store. Relations affect ranking but can't be traversed, which the post itself calls a regression for teams that needed the graph interface. — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- **Multi-agent:** memories are scoped by `user_id`, `agent_id`, `run_id`/`session_id` and `app_id`/`org_id`, and scopes can be combined at query time. Group Chat uses the message `name` field to attribute memories to users or agents, separating user-stated facts from agent inferences. — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- OpenMemory is a local-first MCP memory server for Claude Desktop, Cursor and similar tools, with a dashboard. — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- **Vendor-reported (April 2026 algorithm):** LoCoMo 92.5 at about 6,956 tokens/query; LongMemEval 94.4 at about 6,787; BEAM-1M 64.1; BEAM-10M 48.6. Gains are mostly on temporal (+29.6) and multi-hop (+23.1) questions. The eval harness is open (github.com/mem0ai/memory-benchmarks). — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- **Independent counter-claim:** a DEV Community author reports Mem0's open-source edition at 32.4% on LongMemEval, against 93.4% self-reported for the managed platform. — [DEV Community](https://dev.to/everest_an/-i-benchmarked-ai-agent-memory-in-2026-and-the-numbers-tell-a-different-story-than-the-marketing-2ae4) (single blogger; seen in a search summary, not fetched)
- Mem0's own list of open problems: temporal abstraction at scale; treating a change (e.g. moving cities) as an evolution rather than a replacement; benchmark scores not predicting domain performance; privacy and consent left to applications; cross-session/cross-device identity; stale high-relevance memories that decay doesn't fix. — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)

**Zep / Graphiti (temporal knowledge graph)**
- Graphiti is Zep's open-source temporal KG. Edges are **bi-temporal** (real-world validity time plus transaction time). On contradiction, old edges are invalidated with timestamps, not deleted, which allows point-in-time queries. Conflict detection is an LLM call per new edge against similar existing edges. Retrieval is semantic + BM25 + graph traversal. — [graphiti-core on PyPI](https://pypi.org/project/graphiti-core); [Zep blog](https://blog.getzep.com/beyond-static-knowledge-graphs/); [GitHub getzep/graphiti](https://github.com/getzep/graphiti)
- Zep paper: arXiv 2501.13956 [not re-verified]. — [arXiv](https://arxiv.org/abs/2501.13956)
- **Benchmarks (conflicting, vendor-adjacent):** Mem0's post lists Zep at LoCoMo 80.32% (189 ms), up to 83% depending on config, and LongMemEval 71.2 (GPT-4o). — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026). Meko's homepage lists Zep at 94.7 on LoCoMo with gpt-5.4 and Zep's own grader, which Meko flags as "not comparable". — [mekodata.ai](https://mekodata.ai/)

**Letta (ex-MemGPT)**
- **Shared memory blocks:** attaching one block (same `block_id`) to several agents makes it shared, and edits appear for all of them. The docs suggest one owner for heavy edits while other agents append via `memory_insert`. Patterns include a supervisor writing tasks for workers to read and a shared domain-knowledge block. — [Letta docs: shared memory](https://docs.letta.com/guides/agents/multi-agent-shared-memory); [shared memory blocks guide](https://docs.letta.com/guides/agents/shared-memory-blocks)
- **Sleep-time agents:** background agents share the primary agent's memory blocks and rewrite them asynchronously. — [Letta docs: sleep-time](https://docs.letta.com/guides/agents/architectures/sleeptime/index.md)
- LoCoMo 74.0 (gpt-4o-mini, filesystem-based storage); no published LongMemEval result. — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- MemGPT paper (virtual context / OS-style paging between core and archival memory): arXiv 2310.08560 [not re-verified]. — [arXiv](https://arxiv.org/abs/2310.08560)

**Anthropic first-party (Claude Managed Agents memory stores; memory tool)**
- Public beta since Apr 23, 2026. Stores can be shared across agents with different access scopes, e.g. a read-only org-wide store plus read-write per-user stores. Several agents can write to the same store concurrently without overwriting each other. Up to 8 stores per session, attached at session creation, and they can't be changed mid-session. Memories are files and can be exported, managed via API, and audited through version history with redaction. — [Claude blog](https://claude.com/blog/claude-managed-agents-memory); [Platform docs](https://platform.claude.com/docs/en/managed-agents/memory); [Changelog](https://claude.com/changelog/managed-agents-memory-beta); [SD Times](https://sdtimes.com/anthropic/anthropic-adds-memory-to-claude-managed-agents/)

**OpenAI (ChatGPT memory)**
- LoCoMo 52.9, per Mem0's table. Mem0 itself says the sourcing should be confirmed. — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)

**Cognee, Supermemory, MemOS, LangMem, CrewAI** (secondary sources only; comparison blogs that often disagree)
- Cognee: graph-based, self-hosted/local, open source. Licensing is reported inconsistently. — [Graphlit survey](https://www.graphlit.com/blog/survey-of-ai-agent-memory-frameworks); [Atlan](https://atlan.com/know/best-ai-agent-memory-frameworks-2026/); [Cognee's own guide](https://www.cognee.ai/best-memory-tools-for-chatgpt-style-conversational-agents)
- Supermemory: hosted memory-plus-RAG API, MCP plus Claude Code/OpenCode plugins, pitched at coding agents. Its benchmarks are self-reported. Meko's table lists Supermemory at LoCoMo 77.1 with no grader listed. — [Open Source AI Review](https://opensourceaireview.com/blog/agent-memory-sdk-comparison-2026); [mekodata.ai](https://mekodata.ai/)
- MemOS: grouped with Letta and MIRIX as "memory OS" systems where the agent manages its own tiered memory. Flagged as token-expensive. — [akitaonrails/ai-memory comparison](https://github.com/akitaonrails/ai-memory/blob/main/docs/comparison.md)
- LangMem: MIT, tied to the LangGraph store, no built-in graph or temporal reasoning. Last PyPI release reportedly October 2025, so it may be stagnating. — [akitaonrails comparison](https://github.com/akitaonrails/ai-memory/blob/main/docs/comparison.md); [Open Source AI Review](https://opensourceaireview.com/blog/agent-memory-sdk-comparison-2026)
- CrewAI: memory built into the orchestration framework ("unified, scoped memory with LLM-assisted inference"), not a standalone engine. — [Open Source AI Review](https://opensourceaireview.com/blog/agent-memory-sdk-comparison-2026)

**Benchmark validity**
- An audit attributed to Penfield Labs reports that the LoCoMo LLM judge accepts up to 63% of intentionally wrong answers, and that about 6.4% of LoCoMo ground-truth answers contain errors. LongMemEval is seen as the harder complementary standard. — via [DEV Community](https://dev.to/everest_an/-i-benchmarked-ai-agent-memory-in-2026-and-the-numbers-tell-a-different-story-than-the-marketing-2ae4) and [EverMind leaderboard](https://evermind.ai/blogs/top-ai-memory-systems-benchmarked-in-2026) (seen in a search summary; primary audit not fetched)
- Mem0 itself says independent runs vary widely with dataset revision, answer model, top-k, reranking, prompts and judge. — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)

### Inferences
- "Agents share a memory" is already a commodity. Letta shared blocks, Mem0 `org_id` and Claude memory stores all do it. A demo that only shows agent A writing and agent B reading will not look innovative.
- Claude Managed Agents memory has the most similar governance primitives: read-only and read-write scopes plus version history. But it is a file store with no retrieval scoring, no decision traces and no promotion workflow.
- Graphiti's bi-temporal invalidation is the proven idea worth borrowing for "attack pattern was valid from T1 until it was disproven at T2."
- Mem0 weights agent-inferred facts equally to user-stated ones by default. That is exactly the weakness an attacker can exploit, and a fraud project should contrast with it.

### Gaps
- No primary-source detail was gathered for Microsoft AutoGen / Agent Framework memory, ChatGPT memory internals, or the pricing of Zep, Letta Cloud, Supermemory and Cognee.
- MemOS's own paper and repo were not fetched.
- Independent, fixed-judge LongMemEval numbers for Zep, Letta and Meko were not found.
- I found no 2026 newcomer beyond those listed (EverMind, Hindsight, Lyzr Cognis, Leto, H-Mem appear in results but were not investigated).

## Q2. How Meko positions itself; where it is differentiated and where it is weaker

### Takeaway
Meko presents itself as a "context engine": a single governed **datapack** that combines conversations, private/shared memory, hybrid-search knowledge, decision traces and versioned artifacts on YugabyteDB, served over remote MCP. It is not positioned as a better memory extractor; it uses mem0 underneath for extraction. Its strongest real differentiators are:
- one store for memory, knowledge, traces and artifacts, with Postgres/SQL access;
- decision traces;
- retrieval relevance scoring with "explain what's missing" (self-learning shortfalls).

Its weaker points: its LoCoMo numbers are self-run; its approval and governance story is thin in the primary docs; and it is early-stage.

### Cited Findings
- A datapack holds Conversations (verbatim, auto-tiered), Memory (private and shared), Knowledge (hybrid search), Decision traces (reasoning and tokens) and Artifacts (versioned). Every agent (Claude, Cursor, Codex, custom) "shares the same datapack". — [mekodata.ai](https://mekodata.ai/)
- Self-learning loop: Search → Score (relevance 0–1) → Explain weak scores → Ask (list of missing info) → Ingest. Example: relevance 0.31, "top hit was an old log, not a fact; current release runbook missing." — [mekodata.ai](https://mekodata.ai/)
- Datapack = "a portable, multi-tenant data store that persists per-agent memory while making knowledge shareable across the entire agent system". "Per-agent memory plus shared knowledge is the mechanism; collective memory is the outcome." — [Yugabyte blog, Dec 2, 2026](https://www.yugabyte.com/blog/what-to-do-when-your-ai-agents-have-amnesia/)
- "Decision traces record the prompt, plan, tool calls, reasoning steps, and what was learned and propagated." They are framed as an audit trail that "maps well to" EU AI Act documentation expectations; that is a mapping claim, not a certification. — [Yugabyte blog](https://www.yugabyte.com/blog/what-to-do-when-your-ai-agents-have-amnesia/)
- "Memory starts private, and learnings that help everyone are promoted into shared knowledge." The blog describes **no human approval step** for promotion and does not address conflict resolution between learnings. — [Yugabyte blog](https://www.yugabyte.com/blog/what-to-do-when-your-ai-agents-have-amnesia/)
- **Conflicting source on human approval:** a third-party tips site says "agents propose what they learn; humans approve it with evidence attached; only approved knowledge becomes shared context". — [yugabytedb.tips](https://yugabytedb.tips/meet-meko-shared-context-for-ai-agents-that-work-and-learn-together/) (seen in a search summary only). Neither the homepage nor the FAQ mentions an approval workflow. — [Meko FAQ](https://mekodata.ai/faq/)
- Meko "uses mem0 under the hood for memory extraction", adding hosted multi-tenancy, graph memory, a shared KB, conversation persistence, selective sharing and observability. — [Meko FAQ](https://mekodata.ai/faq/). "The default implementation is mem0, and it is pluggable." — [Yugabyte blog](https://www.yugabyte.com/blog/what-to-do-when-your-ai-agents-have-amnesia/)
- Agents can write to the datapack knowledge base directly over MCP. Traces appear in a visual portal, from the "human-issued prompt to the LLM's chain of thought". Every context search is scored, and weak results explain what is missing. — [Meko FAQ](https://mekodata.ai/faq/)
- **Vendor-reported LoCoMo** (1,540 questions, overall J):
  - Meko run 2: 85.4 (gpt-5.6, paper grader on gpt-4.1).
  - Meko run 3: 82.7.
  - Meko baseline with Mem0's lenient grader: 92.7.
  - Meko's table also lists Lyzr Cognis 79.4, Mem0 2025 paper 66.9, Supermemory 77.1, Zep 94.7 (own grader), Mem0 v3 92.5 (own grader).
  - 97.9% session recall means the answer's session is in the top-50 results.
  - "Up to 90%" input-token savings, with conditions not stated on the homepage.
  - Meko itself notes that only the first group uses a standard grader. — [mekodata.ai](https://mekodata.ai/)
- Pricing: Free ($0, 10 datapacks, 100 MB knowledge); Standard ($25/mo, 50 datapacks, 5 GB); Pro (custom: roles, SSO). Role-based team sharing is Pro-only. — [mekodata.ai](https://mekodata.ai/); [Meko FAQ](https://mekodata.ai/faq/)
- Open source (Apache 2.0, github.com/yugabyte/meko). The binary runs on Linux x64/arm64 and macOS 14+ Apple Silicon; **Windows is not listed**. Bring-your-own-cloud is on the roadmap. — [Meko FAQ](https://mekodata.ai/faq/); [GitHub yugabyte/meko](https://github.com/yugabyte/meko)
- Timeline: self sign-up opened Jul 6, 2026; "Agent Memory with Built-in Discernment" published Jun 4, 2026. None of the Meko blog posts compare against named memory products or discuss fraud/security use cases. Other posts cover reviewer overrides ("stops re-raising findings a reviewer overruled"), agent handoff, and deterministic context persistence with a trace audit. — [Meko blog category](https://www.yugabyte.com/blog/category/meko/)
- An analyst notes Meko competes indirectly with memory built into LangChain, Microsoft and Salesforce frameworks and sits alongside Yugabyte's AMP serverless DB. — [Efficiently Connected](https://www.efficientlyconnected.com/yugabyte-meko-agentic-ai-context-engine/) (seen in a search summary)

### Inferences
- **Genuinely differentiated:**
  1. Decision traces stored next to memory and knowledge in the same governed store. Competitors keep traces in separate observability tools, or don't keep them at all.
  2. Retrieval-quality self-assessment (score → explain → ask → ingest), which no other product reviewed exposes as a first-class feature.
  3. SQL/Postgres access to the same data, so structured fraud signals (transactions, device fingerprints) can sit beside agent memory.
  4. An explicit private → shared promotion concept.
- **Weaker / less mature:**
  1. Extraction is Mem0's, so memory quality is not a differentiator.
  2. LoCoMo numbers are self-run, and its standard-grader score (85.4) is below the lenient-grader marketing numbers of rivals.
  3. Approval/HITL governance is not documented in the primary sources.
  4. Roles/RBAC are Pro-only.
  5. The product is early-stage (no Windows binary; Discord "early builds").
- **The hackathon project can fill Meko's documented gaps:** evidence-backed HITL promotion, conflict and contradiction handling, and trust/provenance-weighted retrieval. Built on top of datapacks and traces, these show "Use of Meko" while adding innovation.

### Gaps
- The actual MCP tool list and API for private vs. shared memory and promotion in Meko were not verified; check the GitHub repo.
- The methodology behind the 90% token savings was not fetched.
- Whether Meko has built-in approval states (proposed/approved) is unresolved because the sources conflict.

## Q3. Research literature 2024–2026 on multi-agent shared memory: failure modes and mitigations

### Takeaway
Recent research (2025–2026) has moved from "how to remember" to "who may read and write, how far to trust it, and how to trace it". The key designs are:
- access-controlled private/shared tiers with provenance (Collaborative Memory);
- ancestry graphs with separate hard permission and graded trust, plus action-time risk gates (MAP-Graph);
- lifecycle authorization (MAPLE-Guard).

Insider memory poisoning, where a team member plants false "lessons" in shared memory, is now empirically demonstrated.

### Cited Findings
- **Collaborative Memory** (Rezazadeh et al., May 2025):
  - private and shared tiers;
  - asymmetric, time-evolving access encoded as bipartite user–agent–resource graphs;
  - each fragment carries provenance (contributing agents, accessed resources, timestamps) for retrospective permission checks;
  - read policies produce filtered views, and write policies decide retention/sharing and can transform content.
  - Claims "provable adherence" and "full auditability"; no results in the abstract. — [arXiv 2505.18279](https://arxiv.org/abs/2505.18279)
- **MAP-Graph** (Wang et al., Aug 2026):
  - typed provenance graph (`derived_from`, `summarized_from`, `invalidated_by`) plus a vector store;
  - retrieval does a hard CanRead filter first, then ranks by similarity × path-trust;
  - trust penalties compound for poisoned (×0.25), private (×0.45) and revoked (×0.15) ancestors;
  - an action-time gate uses thresholds of 0.30 (answer), 0.60 (low/medium risk) and 0.85 (high risk) and returns Allow / Block / Reverify / Redact / AskUser;
  - affected descendants are marked for audit, not deleted.
  - Results on a synthetic 2,700-task benchmark: TSR 94.96% vs 74.67% for the best baseline; 0% ASR, leakage and unauthorized access.
  - Removing the permission filter *raised* TSR to 96% but allowed 100% of unauthorized reads, meaning utility metrics can mask access failures.
  - Limitations: synthetic and templated; single runs; no contradiction resolution; no cross-session accumulation. — [arXiv 2608.10509](https://arxiv.org/html/2608.10509v1)
- **MAPLE-Guard**: access control at each lifecycle stage (write, retrieval, private→shared promotion, cross-agent reuse), tracking provenance, trust and utility. — [arXiv 2608.00426](https://arxiv.org/html/2608.00426) (seen in a search summary)
- Other 2026 work (titles/snippets only): "Governed Shared Memory for Multi-Agent LLM Systems" — [arXiv 2606.24535](https://arxiv.org/pdf/2606.24535); "Audience-Bound Persistent Memory: Authorization Across the Memory Lifecycle" — [arXiv 2609.36373](https://arxiv.org/pdf/2609.36373); "Agent Zero Memory: Provenance-Aware Long-Term Memory" — [arXiv 2608.29606](https://arxiv.org/pdf/2608.29606); survey "From Agent Traces to Trust: Evidence Tracing and Execution Provenance in LLM Agents" — [arXiv 2606.04990](https://arxiv.org/pdf/2606.04990)
- **Classic foundations [not re-verified]:**
  - Generative Agents memory stream with recency × importance × relevance retrieval and reflection — [arXiv 2304.03442](https://arxiv.org/abs/2304.03442)
  - MemGPT — [arXiv 2310.08560](https://arxiv.org/abs/2310.08560)
  - A-MEM: Zettelkasten-style linked, self-evolving notes — [arXiv 2502.12110](https://arxiv.org/abs/2502.12110)
  - Mem0 paper — [arXiv 2504.19413](https://arxiv.org/abs/2504.19413)
- **Failure modes documented:**
  - Stale high-relevance memories, and changes treated as replacement rather than evolution — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
  - Contradictions. Graphiti answers with invalidate-not-delete — [graphiti-core](https://pypi.org/project/graphiti-core)
  - Scale degradation (BEAM 64.1 → 48.6 from 1M to 10M tokens) — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
  - In shared working memory, it is hard to tell which agent accessed which facts, which enables covert poisoning — [arXiv 2603.09002 (NIST RFI response)](https://arxiv.org/html/2603.09002v1)
  - "Induced Misalignment": poisoned shared memory yields policy-violating output while every filter passes (MAJB-64 benchmark) — [arXiv 2605.22842](https://arxiv.org/html/2605.22842)

### Inferences
- The mitigations the literature converges on:
  1. Provenance on every memory record (who/what/when/source evidence).
  2. Separate hard authorization from soft trust.
  3. Gate promotion from private to shared.
  4. Re-check trust at action time, scaled by action risk.
  5. Invalidate rather than delete, and propagate taint to descendants.
  6. Measure safety metrics, not just recall/accuracy.
- All of these map naturally onto Meko primitives (datapacks, private/shared memory, decision traces, SQL). That makes them cheap to demo.

### Gaps
- Full texts of Collaborative Memory, MAPLE-Guard and the Governed Shared Memory paper were not read, so their quantitative results are unknown.
- No forgetting/decay study was fetched specifically.

## Q4. Security/fraud context: attacker-shaped learning, HITL promotion, provenance, safe learning

### Takeaway
In an ATO system, shared "confirmed attack patterns" are a high-value target. An attacker who can influence what agents store (via support chats, crafted transactions, or benign-looking sessions) can whitelist themselves or get legitimate users flagged. The research shows insider poisoning succeeds at high rates when "successful collaboration" records are trusted wholesale. Evidence-bound, human-approved promotion with taint propagation is the credible defense.

### Cited Findings
- **MIMPA** (insider memory poisoning). A malicious team member using only its normal responses plants a payload (signature + correction + scope) in up to 3 prior tasks.
  - Basic memory: storage 98.5–100%, retrieval 86.6–100%.
  - ASR with gpt-5.4-nano: up to 79.5% (TruthfulQA) and 79.1% (MedMCQA) on basic memory; 22–40% on G-Memory. Gemma4-31B: 87.8–92.6%.
  - A post hoc auditing agent only partly helps: ASR stays 45.8–67.2% on two benchmarks.
  - The authors recommend statement-level provenance verification before reuse, because "a successful outcome validates the team's final answer, not every statement in the collaboration".
  - Limitations: debate and multiple-choice tasks only; single runs. — [arXiv 2611.31307](https://arxiv.org/html/2611.31307)
- Origin-bound, non-malleable authority for memory entries against poisoning. — [arXiv 2606.24322](https://arxiv.org/pdf/2606.24322) (title/snippet only)
- "Provenance-capped poisoning defense" with reliability-conditional belief updating. — [arXiv 2606.22030](https://arxiv.org/pdf/2606.22030) (title only)
- MAP-Graph's action-time gate (high-risk threshold 0.85; AskUser/Reverify outcomes) is a direct template for "block transaction vs. step-up auth vs. ask analyst". — [arXiv 2608.10509](https://arxiv.org/html/2608.10509v1)
- Mem0 weights agent-generated facts equally with user-stated facts by default. — [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- Meko's own Jev blog shows a "reviewer overruled → don't re-raise" pattern: humans overriding agent findings becomes durable memory. — [Meko blog category](https://www.yugabyte.com/blog/category/meko/)

### Inferences
- Concrete ATO poisoning scenarios to demo:
  1. An attacker uses the support channel ("I always log in from new devices while travelling, please note it") to get an exception stored as shared memory.
  2. An attacker runs low-and-slow benign sessions from a device so the device agent learns "trusted device".
  3. An attacker triggers false positives against a victim pattern so analysts suppress a real pattern.
- How to demonstrate safe learning:
  1. Every learning is a *proposal* carrying source agent, evidence links (trace IDs, transaction IDs) and a channel trust level. Customer-supplied support-channel claims are low trust.
  2. Only human-approved (analyst) or multi-signal corroborated proposals get promoted to the shared "attack pattern" pack.
  3. Patterns carry a validity interval (Graphiti-style) and can be revoked. Revocation taints derived decisions, which are then shown in traces.
  4. Retrieval for high-risk actions requires a higher trust threshold (MAP-Graph-style).
  5. A red-team scenario in the demo shows the poisoning attempt being quarantined. Report safety metrics (poison ASR, false-promotion rate) next to detection latency.

### Gaps
- I found no published fraud- or ATO-specific study of agent memory poisoning. The evidence is from generic QA/workflow benchmarks, so transfer to fraud is inferred.
- I found no data on analyst workload for HITL promotion in fraud operations.

## Q5. Most compelling demoable innovation angle (~5 weeks, solo)

### Takeaway
The strongest angle combines what Meko already uniquely offers (one datapack with memory, knowledge and decision traces, plus relevance scoring) with what neither Meko's docs nor the competitors provide: **"poison-resistant collective memory"**. Agents across channels propose attack-pattern learnings with evidence. Learnings are promoted to shared memory only after human or corroborated approval. Each pattern carries provenance and a validity window, and revocations propagate through traces. A live red-team poisoning attempt gets caught.

### Cited Findings
- Commodity baseline that is *not* novel: shared blocks/stores and scoped IDs. — [Letta docs](https://docs.letta.com/guides/agents/multi-agent-shared-memory); [Mem0 blog](https://mem0.ai/blog/state-of-ai-agent-memory-2026); [Claude Managed Agents memory](https://claude.com/blog/claude-managed-agents-memory)
- Meko's documented concept is "memory starts private … learnings … promoted into shared knowledge", with no documented approval or conflict handling. — [Yugabyte blog](https://www.yugabyte.com/blog/what-to-do-when-your-ai-agents-have-amnesia/); [Meko FAQ](https://mekodata.ai/faq/)
- Research gives evidence that poisoning is real and that provenance-gated promotion and risk-tiered action gates work in synthetic settings. — [MIMPA](https://arxiv.org/html/2611.31307); [MAP-Graph](https://arxiv.org/html/2608.10509v1)
- Bi-temporal invalidation is a proven pattern for stale or contradicted facts. — [graphiti-core](https://pypi.org/project/graphiti-core)
- Meko's Search → Score → Explain → Ask → Ingest loop exists and can show "what the agent didn't know". — [mekodata.ai](https://mekodata.ai/)

### Inferences
Ranked candidate angles, by value relative to effort for one person in about 5 weeks:

1. **Evidence-gated promotion + poisoning red-team (highest value).**
   - Build it as a proposal → review → promote state machine on top of Meko private/shared memory and traces. Add a small analyst approval UI.
   - Run one scripted poisoning attack via the support channel and show it being quarantined.
   - This maps directly to the judging criteria: Use of Meko (datapack, traces, shared memory) and Innovation (safe collective learning).
2. **Provenance-weighted, risk-tiered retrieval.** Attach a trust score from source channel, corroboration count and approval status. Gate actions as allow / step-up / block / ask-analyst using MAP-Graph-like thresholds. Low incremental cost if (1) exists.
3. **Pattern lifecycle with validity windows and revocation taint.** When analysts mark a pattern as a false positive, it is invalidated (not deleted), and past decisions that relied on it are flagged in the traces. This is strong for "explain decisions via traces".
4. **Use Meko's relevance score/shortfall loop as an early-warning signal.** For example, when the device agent's context search scores low ("no history for this device in the pack"), that gap itself becomes a risk feature. This is novel but depends on how exposed the Meko scoring API is; verify in the repo.
5. **Avoid:** a generic "4 agents share one memory" chat demo; building a custom vector/graph store (it duplicates Meko and loses Use-of-Meko points); chasing LoCoMo numbers (judges and benchmarks are unreliable).

- Suggested evaluation to show (small, self-built): a scripted scenario set of N ATO sequences plus K poisoning attempts. Metrics:
  - time-to-detect with shared memory vs. isolated agents;
  - reuse rate of confirmed patterns;
  - poisoning attempts promoted (target 0);
  - false-positive suppression via analyst overrides.

### Gaps
- Not verified: whether Meko's open-source build exposes the private/shared promotion APIs and relevance scores programmatically (vs. only via MCP tools or the portal). This determines how much of angles 1, 2 and 4 is native Meko vs. custom code.
- Not verified: whether Meko runs natively on Windows (the FAQ lists only Linux/macOS). The developer may need WSL or Meko Cloud.
