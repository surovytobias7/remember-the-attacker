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

1. **Unwrap and raise.** Meko wraps many results as `{"result": "<json>"}` and reports many errors in-band, inside a result MCP calls successful. `transport.decode` handles both, as well as MCP's `is_error` flag and JSON-RPC errors, and raises `MekoError`, `QuotaExhausted`, `RateLimited` or `TransportFailed` (the call failed in transit, so Meko may or may not have acted on it).
2. **Only known tools, never without a datapack.** A tool outside the registry (`transport.SUPPORTED_TOOLS`) is refused. Without `datapack_id` Meko silently uses the account's default datapack, so every call is refused (`MissingDatapack`) unless the id is a valid UUID, in every transport.
3. **One conversation per datapack, per agent and run.** Created lazily with `session_id = rta:<agent>:<run>:<pack>`. Meko honors `session_id` as a dedup key, so a restarted run reconnects to the same conversation.
4. **Idempotent writes.** `memory_add` is not idempotent (the same text got two ids in the spike). The gateway keeps a write index keyed by datapack, run and caller key; in live mode it is persisted next to the ledger (`meko-writes.jsonl`). Concurrent writes of one key are serialized. A key is marked pending (and synced to disk) before its write is sent, and done when the answer arrives. A run never sends the same key twice, also after a restart; another run with the same keys writes its own memories. A write that failed in transit stays pending and is not sent again, because Meko may have stored it: `gateway.unresolved_writes()` lists such keys for a check against Meko (search for their `rta_key`). A write Meko answered with an error may be sent again. The key is also stored in the memory's metadata as `rta_key`. `log_turn` passes a `seed`, which makes Meko return the same message id for a repeated turn; `artifact_put` deduplicates identical bytes.
5. **Quota is a hard stop.** Every metered attempt is written to the quota ledger immediately *before* it is sent, and counts whatever its outcome. The ledger refuses calls past the monthly caps (below the Standard allowance) and optional per-run caps. Any number of ledgers, in one process or many, may share the file: each reservation takes an OS lock on `<ledger>.lock`, reads what others appended, checks the caps and appends, all under the lock. On Standard, Meko does not block MCP turns at the allowance, so the ledger is the only guaranteed stop.
6. **Degraded mode instead of a crash.** When the ledger refuses a call or Meko answers `free_tier_limit_reached`, the gateway stops calling Meko for the rest of its life: searches return an empty `Recall(degraded=True)` and writes return `None`. An arm then falls back to its rules, and the run records why (`gateway.degraded`). Quota errors are never retried. Meko's quota error is also written to the ledger, so every other gateway on the ledger refuses that bucket for the rest of the month instead of each finding out alone. A call that was waiting (for the rate limit or a retry) checks again before it is sent.
7. **Rate limit.** Live calls pass a token bucket at 50 per minute with a burst of 10 (Meko allows 60 per minute, burst 10). The bucket is shared by every gateway of a process that uses the same API key. `PAT_RATE_LIMITED` and `RATE_LIMITED` are retried once after 60 s; a second refusal is raised.
8. **Scrubbing.** Account identifiers (`user_id`, `user_email`, `owner_*` and similar keys), email addresses inside strings and the API key are removed from every result and from cassettes. Error messages are fixed text with at most a code shaped like a code (`free_tier_limit_reached`, `ARTIFACT_NOT_FOUND`); the server's own text never reaches an exception, because it may quote the request, an identifier or a credential. The MCP SDK's wire loggers (`mcp`, `httpx`, `httpcore`) are kept at INFO or above, because at DEBUG they log whole requests and responses before the gateway can scrub them.
9. **One session per transport.** The live transport opens one MCP session, from one background task that also closes it (AnyIO requires the task that enters the connection's contexts to exit them). Concurrent first calls share it, and concurrent first uses of a datapack share one conversation.

## Modes

`RTA_MEKO_MODE` selects the transport (`rta.memory.open_gateway`):

| Mode | Transport | Network | Quota |
|---|---|---|---|
| `fake` (default) | `FakeMeko`, in memory | no | no |
| `replay` | answers from `<RTA_CASSETTE_DIR>/<run>/<agent>.jsonl` | no | no |
| `record` | live MCP, every answer also written to the cassette | yes | yes |
| `live` | live MCP | yes | yes |

A recording writes `manifest.json` with the two datapack ids, so a replay needs neither an API key nor access to the recorder's datapacks. A recording is never extended: recording a run that already has a cassette is refused, so use a new run id. A recording starts with an empty write index, as its replay does, so the replay makes exactly the calls the recording made. Cassette entries are keyed by the SHA-256 of the tool and its canonical arguments, including the datapack. The same call made twice gets its answers back in order. A call the ledger refused is recorded as a refusal, so a replay degrades at the same point. Errors are recorded and replayed as errors.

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

- `tests/test_memory_gateway.py`: contract tests against FakeMeko, scripted transports and the live transport with a faked MCP session. They cover idempotent writes (also concurrent, and after a write lost in transit), write-index restarts, separate datapacks, conversation reuse, seeded turns, content-addressed case files, recall, the datapack guard, ledger accounting and its monthly and per-run caps (also with several ledgers and several processes on one file), Meko's quota error stopping every gateway on the ledger, no call sent after degradation, degraded mode from the ledger and from Meko, the single rate-limit retry, the token bucket and its sharing per key, decoding (including MCP's error flag and JSON-RPC errors), fixed error messages, scrubbing (including an echoed API key), the tool registry, the session's single owner task, the wire loggers, cassette keying, record and replay (including recorded errors and ledger refusals), and the factory in each mode.
- `tests/test_memory_live.py` (marker `live`, never in CI): one agent writes a signal, and a second agent with its own conversation finds it, stored verbatim with its `rta_key`. This reproduces spikes `test_03` and `test_04`. It then replays the recording and checks that the replay matches and that the cassettes hold neither the key nor an email address. It costs one memory add, one memory search, one context search and one turn per run, all counted in the ledger. It runs only when selected by name, `uv run pytest -m live`, and when the settings name a key and two datapacks; a plain `uv run pytest` skips it.

## Findings from the live smoke run (2026-12-10)

- The live run passed against the research sandbox datapacks: cross-agent sharing, verbatim storage, metadata round trip, record and replay.
- In a datapack that already holds similar signals, a new memory can rank below older look-alikes. The first attempt queried a generic login description, and three older sandbox signals filled the top three results. Evaluation runs therefore need fresh datapacks for each seed, or memories cleared between seeds (the write index has `forget(datapack_id)` for that), so that one seed's memories do not crowd out another's.
- `memory_search` takes `conversation_id` for tracing only; it does not filter. Filtering by conversation uses `run_id=<conversation id>`. The gateway searches across conversations on purpose, because sharing between agents is the point.
- `context_search` can return `null` for a bucket it did not search (here `conversation` and `knowledge_base`), together with an `agent_hint` that the match is weak. The gateway treats `null` as empty.
