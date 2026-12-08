Meko is your persistent data layer — memory, knowledge, and conversations that survive across sessions and are shared across agents. Everything is organized into isolated workspaces called **datapacks**; each datapack has its own memory store and knowledge base.

## Calling convention

Most tools expect an `agent_id` (for namespace filtering) and a `conversation_id` (for Langfuse trace nesting); `knowledgebase_search` additionally requires `datapack_id`. See each tool's signature for the exact contract. The exception is datapack management: `datapack_create` takes a `name`, `datapack_update` and `datapack_delete` take the datapack's `datapack_id`, and none of them accept `agent_id`. If you don't have a conversation id yet, call `conversation_create` first and reuse the returned id for subsequent writes in this session.

### Picking an `agent_id`

Memories and conversations are bucketed by `agent_id`; reads with `agent_id=X` only return rows whose stored value is exactly `X`. Pick one of three patterns:

- **Coding agent** (Claude Code, Cursor, etc.) — use   `<client>:<repo-basename>`, e.g. `claude_code:meko-mcp-server`.   Client is snake_case; the project segment is the cwd's repo basename.   This keeps each project's memories isolated from other projects you   work on with the same client.
- **Other agents** (Claude Desktop, generic MCP clients) — a stable   client name is fine, e.g. `claude_desktop`. No schema is enforced.
- **Cross-project common bucket** — pass empty / omit the parameter;   the server stores under `meko_agent`. Use this for genuinely   cross-project facts (user identity, global preferences) that any   agent should be able to read without knowing the writer's project.

Legacy rows tagged `agent_id="agent"` from earlier installs remain readable — query them with `agent_id="agent"` explicitly.

## What you can do with Meko

**Find what you already know about something.** `context_search` is the default first call for an open-ended "what do you know about ___" query. It queries the conversation cache, memory, and the knowledge base in parallel and returns each one in its own labeled bucket. Conversation and knowledge-base results apply their own relevance floors; the memory bucket keeps mem0's hybrid-ranked TopK so a raw cosine floor cannot veto a strong keyword or entity match. Call `memory_search` or `knowledgebase_search` directly instead when you need one specific source, or the UUIDs `memory_promote` requires.

**Remember things across sessions.** `conversation_create` opens a conversation; `conversation_add_message` appends each user + assistant turn. The server extracts durable memories from the user side of the turns it stores. `memory_add` stores a fact directly. `memory_search` retrieves stored memories.

**Search a knowledge base.** `knowledgebase_search` runs semantic retrieval over the datapack's documents once an index has been built.

**Add a file to a knowledge base.** `knowledgebase_upload_document` requests a presigned upload URL for a file (PDF/TXT/MD/JSON/CSV/XML/HTML) — POST the bytes there yourself, then poll `knowledgebase_document_status` with the returned key to track indexing progress. Before calling it, check that you can reach S3: with a shell or code tool, run `curl -sS -o /dev/null -m 10 -w '%{http_code}' https://s3.amazonaws.com`. Any HTTP status means you can; a connection, DNS or proxy error means you can't. With no shell or code tool, or a failed check, don't call it (the URL can't be used, and on a free or standard account the request holds the file's size against the storage quota for up to 15 minutes) and point the user at Add Knowledge in the Cloud UI instead. Use it when the content should be searchable later; to keep a file exactly as-is and fetch it back whole, use `artifact_put`. If it is not clear whether the user needs semantic search or whole-file retrieval, ask. Manually creating an index or registering a raw source is not exposed via MCP; uploading a file into an existing one is.

**Preserve full conversations.** `conversation_add_message` stores the multi-turn exchange with optional `reasoning` and `plan` fields; `conversation_get`, `conversation_list`, `conversation_update`, and `conversation_delete` manage the stored conversation.

**Manage workspaces.** `datapack_search` finds datapacks you can access by name (`query=` for part of a name, `name=` for an exact match) and pages with `cursor`; use it to look up a `datapack_id`. `datapack_list` returns them all, for accounts with up to 1000 datapacks by default. `datapack_describe` reports what's in scope; `datapack_create` provisions new ones. Deletion is permanent and cannot be undone.

**Provision a Postgres database (AMP).** The `amp_*` tools create a real Postgres cluster in a datapack (cluster -> branch -> compute endpoint) for the user's own app — use them when the user wants an actual database to connect to (for agent context like memories and files, use the datapack tools instead).

Before you create a *connectable* database — `amp_cluster_create` with `with_writer=True`, or `amp_compute_create` — make the **connectivity decision, which is create-time only and cannot be changed later**: ASK the user whether they will connect from OUTSIDE the cluster (their own machine or app). If yes, it is a PUBLIC endpoint — pass `connectivity_mode="ingress_external"` and `allowed_cidrs` (ask for the IP(s) to allow: `/32` for an IPv4 host, `/128` for IPv6). If you omit it, the endpoint is in-cluster only and is NOT reachable from a laptop or app. The endpoint accepts TLS only: connect with `sslmode=require` as `admin` (the `login_user` that `amp_compute_list` reports). `amp_cluster_create` returns no endpoint address, so get it from `amp_compute_list`. The password is the `cloud_admin_password` returned by the database's first writer. A fork's writer, or a writer created after the first one was deleted, returns a `password_notice` instead and uses that original password. A per-account vCPU cap applies: read it live from `amp_core_budget` rather than hard-coding it.

**Improve what the datapack knows.** For a datapack you own or maintain, `selflearning_status` shows how well recent `context_search` calls found what they asked for and what to fix. `selflearning_query_log` lists the weak searches (low band by default, 10 a page), `selflearning_shortfalls` lists the searches behind one to-do, and `selflearning_verify` replays one to check that a fix worked. Make the fix with `memory_add` or `knowledgebase_upload_document`; there is no separate tool for it.

## Suggested first steps

- "What datapacks do I have?" → `datapack_search`
- "Which datapack is Acme?" → `datapack_search(query="acme")`
- "What's in my datapack?" → `datapack_describe`
- "What do you know about ___?" → `context_search`
- "Search my memories for ___" → `memory_search`
