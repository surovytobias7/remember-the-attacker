# Draft: the README for submission

This is a proposal for the README that replaces [`README.md`](../README.md) once, before
submission. It is not the README yet. Its links are written for the repository root, where the
README will live, so they do not resolve from this page in `docs/`. Text in square brackets is filled after the tuning freeze,
from the frozen runs only. Everything else describes the code and the protocol as they are.

---

# Remember the Attacker

Account-takeover rings come back: the same phone, the same mule account, the same help-desk script,
on a new victim a week or two later. Remember the Attacker is a multi-agent detector that remembers
them.
Four channel agents (login, device, transaction, support) share a memory on
[Meko](https://docs.mekodata.ai/). When an analyst confirms an attack, the detector keeps it as a
pattern and can recognise a later campaign that reuses its infrastructure or follows its steps,
ideally before the money leaves. Every recalled memory is verified by code before it counts, every
decision cites evidence ids, and every case update comes with a trace.

Built for [ContextCon: Remember Everything](https://www.hackerearth.com/lp/challenges/contextcon),
Challenge 3 (agentic fraud detection). All data is synthetic.

**For judges:** [`docs/submission.md`](docs/submission.md) tells the whole story: the problem, the
architecture, the evaluation design and the results.

## Results

[From the frozen runs on reported worlds 3-22, FakeMeko, as the
[evaluation protocol](docs/evaluation-protocol.md) fixes them:]

- [Primary: wave-2 campaigns caught before completion, arm C against arm A: pooled lift in
  percentage points, per-world differences, sign-flip p-value, the false-alarm guard, and the
  protocol's fixed wording for the outcome.]
- [Secondary H2-H6, Holm-adjusted; H6 is the poisoning test.]
- [Live replication of arm C on worlds 3-5, with FakeMeko's agreement with live Meko. Descriptive.]
- [Versions: generator, tuning freeze commit, model id, CLI version, cutoffs.]

## See it

```sh
uv sync --extra ui
uv run --extra ui rta demo            # one development world, memory off against memory on
uv run rta walkthrough RUN_DIR ...    # trace walkthroughs from run outputs
```

The demo replays a development world (100-119) with rules agents on FakeMeko: no API key, no Meko
quota, and the held-out third wave hidden. See [`docs/ui.md`](docs/ui.md) and
[`docs/walkthroughs.md`](docs/walkthroughs.md). A 2-3 minute video follows
[`docs/video-script.md`](docs/video-script.md).

## How it works

- [Synthetic world](docs/world.md): a fictional bank, 150 customers, 30 days, three attack waves.
- [Detector](docs/detection.md): prefilter, four channel agents, a decider with a guard.
- [Model mode](docs/model-mode.md): the channel agents as Claude Opus in a pinned, isolated CLI.
- [Meko gateway](docs/meko-gateway.md) and [how we use Meko](docs/meko-usage.md).
- [Poisoning arms](docs/poisoning.md): governed against naive memory.
- [Evaluation protocol](docs/evaluation-protocol.md) and [harness](docs/evaluation-harness.md).

## Development

Requirements: [uv](https://docs.astral.sh/uv/) 0.13 or newer.

```sh
uv sync
uv run rta --help
uv run pytest -m "not live"   # nothing calls Meko, AMP or a model
uv run ruff check .
uv run ruff format --check .
```

Settings come from environment variables, the secrets file `~/.secrets/remember-the-attacker.env`
(or the file named by `RTA_ENV_FILE`) and `./.env`, in that order of precedence;
[`.env.example`](.env.example) lists them. The default Meko mode is `fake`, so nothing spends Meko
quota unless a live mode is set on purpose.
