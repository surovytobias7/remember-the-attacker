# Meko gateway

`rta/memory/` is the only code that talks to Meko. It implements sub-problem 1 of the [research report](research/reports/Meko%20výskum%20Remember%20the%20Attacker.md) ("Meko gateway"), promoted from the spike client in `spikes/meko/meko_client.py`.

## What it offers

`MemoryGateway` (in `rta/memory/gateway.py`) has one method per use, and each method names its datapack:

| Method | Meko tool | Datapack | Metered as |
|---|---|---|---|
| `write_signal(key, text, metadata)` | `memory_add` | signals | `memory_add` |
| `write_pattern(key, text, metadata)` | `memory_add` | patterns | `memory_add` |
| `recall_behavior(query)` | `memory_search` | signals | `memory_search` |
| `recall_pattern_candidates(query)` | `context_search` | patterns | `context_search` |
| `log_turn(input, output, seed=...)` | `conversation_add_message` | signals (default) | `turns` |
| `put_case_file(filename, case)` | `artifact_put` | signals | not metered |
| `track_tokens(name, in, out)` | `track_token_usage` | signals | not metered |

Exact entity lookups (a device, an IP, an account) belong to the SQL event store, not to Meko. Pattern candidates are only candidates: research phase 2 showed that Meko's scores do not separate matches from non-matches, so a verification step accepts or rejects them.

## Rules it enforces

1. **Unwrap and raise.** Meko wraps many results as `{"result": "<json>"}` and reports many errors in-band, inside a result MCP calls successful. `transport.decode` handles both, as well as MCP's `is_error` flag and JSON-RPC errors, and raises `MekoError`, `QuotaExhausted`, `RateLimited` or `TransportFailed` (the outcome is unknown, so Meko may or may not have acted on it). Quota and rate-limit codes are read only from explicit error fields (`error`, `error.code`, `error.error`, `code`, a JSON-RPC error's `data`), never searched for in text, where an echoed request could contain one. JSON-RPC errors without such a code, including the ones the MCP SDK makes up after the request was sent (`CONNECTION_CLOSED`, an HTTP error status, an unparsable answer), count as `TransportFailed`.
2. **Only known tools, never without a datapack.** A tool outside the registry (`transport.SUPPORTED_TOOLS`) is refused. Without `datapack_id` Meko silently uses the account's default datapack, so every call is refused (`MissingDatapack`) unless the id is a valid UUID, in every transport.
3. **One conversation per datapack, per agent and run.** Created lazily with `session_id = rta:<agent>:<run>:<pack>`. Meko honors `session_id` as a dedup key, so a restarted run reconnects to the same conversation.
4. **Idempotent writes.** `memory_add` is not idempotent (the same text got two ids in the spike). The gateway keeps a write index keyed by datapack, run and caller key; in live mode it is persisted next to the ledger (`meko-writes.jsonl`) and shared by every gateway, in one process or many: claiming a key rereads the file under an OS lock (`meko-writes.jsonl.lock`) and marks it pending (synced to disk) in the same step, so two gateways can never both send it. Completion and `forget()` take the same lock. Concurrent writes of one key in one gateway wait for the first and get its id. A key is done when the answer arrives. A run never sends the same key twice, also after a restart; another run with the same keys writes its own memories. A write whose outcome is unknown (lost connection, an error without a known refusal code) stays pending and is not sent again, because Meko may have stored it: `gateway.unresolved_writes()` lists such keys for a check against Meko (search for their `rta_key`). A write is released for a later attempt only when it never left the gateway (a ledger refusal, degraded mode, a cancellation before sending) or Meko's answer says it refused it (`free_tier_limit_reached`, `PAT_RATE_LIMITED`, `RATE_LIMITED`, `conversation_id_required`). The key is also stored in the memory's metadata as `rta_key`. `log_turn` passes a `seed`, which makes Meko return the same message id for a repeated turn; `artifact_put` deduplicates identical bytes.
5. **Quota is a hard stop.** Every metered attempt is written to the quota ledger immediately *before* it is sent, and counts whatever its outcome. The ledger refuses calls past the monthly caps (below the Standard allowance) and optional per-run caps. Any number of ledgers, in one process or many, may share the file: every reservation and every read takes an OS lock on `<ledger>.lock` (and a thread lock), reads what others appended, checks the caps and appends, all under the lock. New records are counted only after all of them were read and checked; a record that cannot be read makes the ledger refuse every metered call (`LedgerCorrupt`, so the gateway degrades) until the file is repaired. A last line without its newline was left by a writer that died before sending, and is cut off. The caps are checked and the record stamped with one clock reading. An attempt reserved in the last 10 minutes of a UTC month counts in the next month too, because it may reach Meko after midnight. On Standard, Meko does not block MCP turns at the allowance, so the ledger is the only guaranteed stop.
6. **Degraded mode instead of a crash.** When the ledger refuses a call or Meko answers `free_tier_limit_reached`, the gateway stops calling Meko for the rest of its life: searches return an empty `Recall(degraded=True)` and writes return `None`. An arm then falls back to its rules, and the run records why (`gateway.degraded`). Quota errors are never retried. Meko's quota error is also written to the ledger, so every other gateway on the ledger refuses that bucket for the rest of the month instead of each finding out alone. A call that was waiting (for the rate limit or a retry) checks again before it is sent.
7. **Rate limit.** Live calls pass a token bucket at 50 per minute with a burst of 10 (Meko allows 60 per minute, burst 10). The bucket is shared by every gateway of a process that uses the same API key, in any event loop or thread: refill and debit happen under a thread lock, waiters sleep outside it and check again when they wake. `PAT_RATE_LIMITED` and `RATE_LIMITED` are retried once after 60 s; a second refusal is raised.
8. **Scrubbing.** Account identifiers (`user_id`, `user_email`, `owner_*` and similar keys), email addresses inside strings and the API key are removed from every result and from cassettes. Keys are scrubbed like values, since a server can echo an email or the key as a key. Responses are scrubbed before they are classified. Error messages are fixed text with at most a known public code (`errors.KNOWN_CODES`, such as `free_tier_limit_reached` or `ARTIFACT_NOT_FOUND`); any other value in an error field is dropped, and the server's own text never reaches an exception or a cassette, because it may quote the request, an identifier or a credential. The MCP SDK's wire loggers (`mcp`, `httpx`, `httpcore` and their descendants) are kept at INFO or above, because at DEBUG they log whole requests and responses, and their records reach the application only as fixed text without message or traceback: the SDK's parse errors log the raw response with `logger.exception`.
9. **One session per transport.** The live transport opens one MCP session, from one background task that also closes it (AnyIO requires the task that enters the connection's contexts to exit them). Opening is one shared task: concurrent first calls share it, a caller cancelled while it opens does not start a second session, and closing waits for an opening in progress and then closes that session. Concurrent first uses of a datapack share one conversation.

## Modes

`RTA_MEKO_MODE` selects the transport (`rta.memory.open_gateway`):

| Mode | Transport | Network | Quota |
|---|---|---|---|
| `fake` (default) | `FakeMeko`, in memory | no | no |
| `replay` | answers from `<RTA_CASSETTE_DIR>/<run>/<agent>.jsonl` | no | no |
| `record` | live MCP, every answer also written to the cassette | yes | yes |
| `live` | live MCP | yes | yes |

A recording writes `manifest.json` with the two datapack ids, so a replay needs neither an API key nor access to the recorder's datapacks. A recording is never extended: recording a run that already has a cassette is refused, so use a new run id. A recording starts with an empty write index, as its replay does, so the replay makes exactly the calls the recording made. Cassette entries are keyed by the SHA-256 of the tool and its canonical arguments, including the datapack, and an invocation ordinal taken before the call can suspend. The n-th invocation of the same call gets the n-th answer, whatever order the answers arrived in, so concurrent identical calls replay as they ran. A call the ledger refused is recorded as a refusal, so a replay degrades at the same point. Errors are recorded and replayed as errors.

`FakeMeko` mirrors the shapes and behaviours the spikes measured, not Meko's retrieval: it ranks with a bag-of-words cosine. Results measured on FakeMeko must be calibrated against live Meko before they are reported.

## Quota ledger

The ledger file is `RTA_LEDGER_FILE` (default `~/.rta/meko-ledger.jsonl`, outside the repository, shared by every checkout). `uv run rta usage` shows this month's counts against the caps. It counts only calls made through the gateway: the Meko portal and the research spikes draw on the same allowance, which is why the caps sit below it.

| Bucket | Monthly cap |
|---|---|
| `turns` | 9,000 |
| `memory_search` | 2,500 |
| `context_search` (including `selflearning_verify`) | 2,500 |
| `kb_search` | 2,500 |
| `memory_add` (including `memory_update`) | 30,000 |

## Tests

- `tests/test_memory_gateway.py`: contract tests against FakeMeko, scripted transports and the live transport with a faked MCP session. They cover idempotent writes (also concurrent, and after a write lost in transit), write-index restarts, separate datapacks, conversation reuse, seeded turns, content-addressed case files, recall, the datapack guard, ledger accounting and its monthly and per-run caps (also with several ledgers and several processes on one file), Meko's quota error stopping every gateway on the ledger, no call sent after degradation, degraded mode from the ledger and from Meko, the single rate-limit retry, the token bucket and its sharing per key, decoding (including MCP's error flag and JSON-RPC errors), fixed error messages with known codes only, codes never taken from text, scrubbing (including an echoed API key and secrets used as keys), the tool registry, the session's single owner task (also when the first caller is cancelled or the transport is closed while opening), the wire loggers (including the SDK's own parser path), an unreadable or torn ledger, the month boundary, a write whose connection closed after sending, a write index shared by gateways and by processes, a token bucket shared by two event loops in two threads, cassette ordinals for concurrent identical calls, the live-test gate under compound marker expressions, cassette keying, record and replay (including recorded errors and ledger refusals), and the factory in each mode.
- `tests/test_memory_live.py` (marker `live`, never in CI): one agent writes a signal, and a second agent with its own conversation finds it, stored verbatim with its `rta_key`. This reproduces spikes `test_03` and `test_04`. It then replays the recording and checks that the replay matches and that the cassettes hold neither the key nor an email address. It costs one memory add, one memory search, one context search and one turn per run, all counted in the ledger. It runs only with the explicit option, `uv run pytest --live -m live`, and when the settings name a key and two datapacks; without `--live` it is skipped whatever the marker expression says (`-m live`, `-m "not (live and not live)"`).

## Findings from the live smoke run (2026-12-10)

- The live run passed against the research sandbox datapacks: cross-agent sharing, verbatim storage, metadata round trip, record and replay.
- In a datapack that already holds similar signals, a new memory can rank below older look-alikes. The first attempt queried a generic login description, and three older sandbox signals filled the top three results. Evaluation runs therefore need fresh datapacks for each seed, or memories cleared between seeds (the write index has `forget(datapack_id)` for that), so that one seed's memories do not crowd out another's.
- `memory_search` takes `conversation_id` for tracing only; it does not filter. Filtering by conversation uses `run_id=<conversation id>`. The gateway searches across conversations on purpose, because sharing between agents is the point.
- `context_search` can return `null` for a bucket it did not search (here `conversation` and `knowledge_base`), together with an `agent_hint` that the match is weak. The gateway treats `null` as empty.
