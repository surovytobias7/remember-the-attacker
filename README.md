# Remember the Attacker

Multi-agent account-takeover detection with shared memory, built on [Meko](https://docs.mekodata.ai/) for the [ContextCon: Remember Everything](https://www.hackerearth.com/lp/challenges/contextcon) hackathon (Challenge 3: Agentic fraud detection).

Login, device, transaction and support-channel agents each see only part of an attack. Through a shared Meko context, they connect the signals, remember confirmed attack patterns, and explain every decision with a trace.

> Status: early setup. All data is synthetic.

## Development

Requirements: [uv](https://docs.astral.sh/uv/) 0.13 or newer. uv installs Python 3.13 for the project if needed.

```sh
uv sync                       # create .venv with the app and dev tools
uv run rta --help             # every command (one module each in rta/commands/)
uv run rta config             # show which settings are present (values are never printed)
uv run rta usage              # this month's Meko quota use, from the gateway's ledger
uv run pytest -m "not live"   # tests; nothing calls Meko, AMP or the Claude CLI
                              # (database tests run when RTA_TEST_DATABASE_URL is set)
uv run ruff check .
uv run ruff format --check .
```

## Synthetic world

```sh
uv run rta world generate          # writes data/generated/seed-0 and seed-1 (tuning seeds)
uv run rta world oracle            # does remembering confirmed attackers catch wave 2 earlier?
```

A seeded generator builds a fictional bank with 150 customers, four channels, 30 days and three
attack waves; detectors read `accounts.jsonl` and `events.jsonl`, while labels stay in separate
files. The reported seeds 2-21 are refused until the tuning freeze commit. The oracle check
currently fails its gate at the default 5% false-positive budget, narrowly on both seed sets, so
`rta world oracle` exits with status 1. See [`docs/world.md`](docs/world.md) for the design, the
results and why the gate fails.

Settings come from environment variables, the secrets file `~/.secrets/remember-the-attacker.env` (or the file named by `RTA_ENV_FILE`) and `./.env`, in that order of precedence. [`.env.example`](.env.example) lists them. The default Meko mode is `fake`, so nothing spends Meko quota unless `RTA_MEKO_MODE` is set to `record` or `live` on purpose.

The [Meko gateway](docs/meko-gateway.md) is the only code that calls Meko. It meters every live call in a quota ledger, switches to a degraded mode when a quota runs out, and can record live answers as cassettes and replay them without a key.

The event store is PostgreSQL: a local server for development (no Docker needed), a `postgres:16` container in CI, Meko AMP for real runs. See [`docs/event-store.md`](docs/event-store.md) for the schema, the `rta store` commands and how to start a local server.

Each component has its own page in [`docs/`](docs/). Research notes and the plan are in [`docs/research/`](docs/research/); the original Meko, AMP and model experiments are in [`spikes/`](spikes/). How the headline results will be computed is fixed in advance in [`docs/evaluation-protocol.md`](docs/evaluation-protocol.md).
