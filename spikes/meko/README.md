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
