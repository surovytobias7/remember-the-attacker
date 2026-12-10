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

1. **Unwrap and raise.** Meko wraps many results as `{"result": "<json>"}` and reports many errors in-band, inside a result MCP calls successful. `transport.decode` handles both and raises `MekoError`, `QuotaExhausted` or `RateLimited`.
2. **No call without a datapack.** Without `datapack_id` Meko silently uses the account's default datapack. Every datapack tool is refused (`MissingDatapack`) unless the id is a valid UUID, in every transport.
3. **One conversation per datapack, per agent and run.** Created lazily with `session_id = rta:<agent>:<run>:<pack>`. Meko honors `session_id` as a dedup key, so a restarted run reconnects to the same conversation.
4. **Idempotent writes.** `memory_add` is not idempotent (the same text got two ids in the spike). The gateway keeps a write index keyed by datapack, run and caller key, persisted next to the ledger in live and record modes (`meko-writes.jsonl`). A run never sends the same key twice, also after a restart; another run with the same keys writes its own memories. The key is also stored in the memory's metadata as `rta_key`. `log_turn` passes a `seed`, which makes Meko return the same message id for a repeated turn; `artifact_put` deduplicates identical bytes.
5. **Quota is a hard stop.** Every metered attempt is written to the quota ledger *before* it is sent, and counts whatever its outcome. The ledger refuses calls past the monthly caps (below the Standard allowance) and optional per-run caps. On Standard, Meko does not block MCP turns at the allowance, so the ledger is the only guaranteed stop.
6. **Degraded mode instead of a crash.** When the ledger refuses a call or Meko answers `free_tier_limit_reached`, the gateway stops calling Meko for the rest of its life: searches return an empty `Recall(degraded=True)` and writes return `None`. An arm then falls back to its rules, and the run records why (`gateway.degraded`). Quota errors are never retried.
7. **Rate limit.** Live calls pass a token bucket at 50 per minute with a burst of 10 (Meko allows 60 per minute, burst 10). `PAT_RATE_LIMITED` and `RATE_LIMITED` are retried once after 60 s; a second refusal is raised.
8. **Scrubbing.** Account identifiers (`user_id`, `user_email`, `owner_*` and similar keys) and email addresses inside strings are removed from every result, from error messages and from cassettes. A transport error is reported by its type only, because it may quote the request.

## Modes

`RTA_MEKO_MODE` selects the transport (`rta.memory.open_gateway`):

| Mode | Transport | Network | Quota |
|---|---|---|---|
| `fake` (default) | `FakeMeko`, in memory | no | no |
| `replay` | answers from `<RTA_CASSETTE_DIR>/<run>/<agent>.jsonl` | no | no |
| `record` | live MCP, every answer also written to the cassette | yes | yes |
| `live` | live MCP | yes | yes |

A recording writes `manifest.json` with the two datapack ids, so a replay needs neither an API key nor access to the recorder's datapacks. Cassette entries are keyed by the SHA-256 of the tool and its canonical arguments, including the datapack. The same call made twice gets its answers back in order. A call the ledger refused is recorded as a refusal, so a replay degrades at the same point. Errors are recorded and replayed as errors.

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

- `tests/test_memory_gateway.py`: contract tests against FakeMeko and scripted transports. They cover idempotent writes, write-index restarts, separate datapacks, conversation reuse, seeded turns, content-addressed case files, recall, the datapack guard, ledger accounting and its monthly and per-run caps, degraded mode from the ledger and from Meko, the single rate-limit retry, the token bucket, decoding, scrubbing, cassette keying, record and replay (including recorded errors and ledger refusals), and the factory in each mode.
- `tests/test_memory_live.py` (marker `live`, never in CI): one agent writes a signal, and a second agent with its own conversation finds it, stored verbatim with its `rta_key`. This reproduces spikes `test_03` and `test_04`. It then replays the recording and checks that the replay matches and that the cassettes hold neither the key nor an email address. It costs one memory add, one memory search, one context search and one turn per run, all counted in the ledger. Run it with `uv run pytest -m live` when the settings name a key and two datapacks.

## Findings from the live smoke run (2026-12-10)

- The live run passed against the research sandbox datapacks: cross-agent sharing, verbatim storage, metadata round trip, record and replay.
- In a datapack that already holds similar signals, a new memory can rank below older look-alikes. The first attempt queried a generic login description, and three older sandbox signals filled the top three results. Evaluation runs therefore need fresh datapacks for each seed, or memories cleared between seeds (the write index has `forget(datapack_id)` for that), so that one seed's memories do not crowd out another's.
- `memory_search` takes `conversation_id` for tracing only; it does not filter. Filtering by conversation uses `run_id=<conversation id>`. The gateway searches across conversations on purpose, because sharing between agents is the point.
- `context_search` can return `null` for a bucket it did not search (here `conversation` and `knowledge_base`), together with an `agent_hint` that the match is weak. The gateway treats `null` as empty.
