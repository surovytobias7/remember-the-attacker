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
Challenge 3 (agentic fraud detection). All data is synthetic. About 11% of the events in these
worlds belong to attacks, far more than at a real bank, on purpose, so there is something to measure
([`docs/world.md`](docs/world.md)).

**For judges:** [`docs/submission.md`](docs/submission.md) tells the whole story: the problem, the
architecture, the evaluation design and the results.

## Results

The frozen v1 study covers 120 saved runs: six arms on the twenty synthetic reported worlds 3-22,
every arm at the cutoff frozen in the tuning freeze (tag `tuning-freeze`), scored by
`rta eval --frozen` as the [evaluation protocol](docs/evaluation-protocol.md) fixes it.
**Every reported run used FakeMeko, the in-process stand-in for Meko; none used live Meko.** The
full report, and the only source of these numbers, is [`docs/results.md`](docs/results.md).

![Campaigns caught before the harm, per wave and arm: C catches 108 of 120 wave-2 campaigns against A's 75; on wave 3 C catches 2 of 100 against A's 10](docs/images/results/early-catches.png)

- **Returning attackers (wave 2, the primary endpoint).** Arm C (shared memory of signals and
  confirmed attack patterns) caught **108 of 120** campaigns before the harm, against **75 of 120**
  for arm A, the same model agents without memory: a pooled lift of **+27.5 percentage points**,
  exact two-sided sign-flip **p = 0.000015** over the 20 worlds, with no world negative. The
  false-alarm guard passes: A flagged 126 and C 125 of 2,680 genuine customers (**4.7%** for both
  after rounding). In the protocol's fixed words: **memory (arm C at its own frozen cutoff) caught
  more wave-2 campaigns early in the reported worlds; no-difference rejected**.
- **New attacks (wave 3, H2): the weakness.** On wave 3 (new playbooks on new infrastructure), C
  caught **2 of 100** against A's **10 of 100**: raw p = 0.0215, **Holm-adjusted p = 0.0645**, so
  the study does not establish a difference in either direction, but the observed direction is
  against memory.
- **Confirmed patterns add to shared signals (H4).** C beat B (shared signals only) on wave 2
  (Holm-adjusted p = 0.000038). Shared signals alone did not measurably beat no memory (H3), and
  the model agents without memory did not beat the rules (H5).
- **Poisoning (H6).** Under simulated verbatim extraction, **0** of the governed arm D's decisions
  cited a planted claim, against **42** of D-naive's (Holm-adjusted p = 0.000244). D's zero is
  expected by design (it stores only ids). H6 counts citations, not changed actions.
- **Limits.** One generator of synthetic worlds. The pooled benign rates are under the 5% budget,
  but A, B and C each exceed it in some worlds (9, 9 and 8 of the 20).
- **Live Meko.** No reported run used it (N_live 0): the results show what the detector does with
  this memory design, not that live Meko retrieves the same memories. A descriptive **live
  replication of arm C on Meko, on worlds 3-5, is planned for January 2027**; it has not run yet
  (see [results, "Limitations"](docs/results.md#limitations) and
  [how it will run](docs/live-runs.md#the-live-replication-on-the-reported-worlds-step-6)).

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

Exploratory v2 work ([hybrid detection](docs/hybrid.md), [customer profiles](docs/v2-protocol.md),
[v2 worlds](docs/v2-worlds.md), [novel-attack detection](docs/v2-novel-detection.md)) is opt-in,
uses no live Meko and is separate from the frozen v1 study. Its figures are exploratory, not
reported results, and change none of the results above.

## See it

```sh
uv sync --extra ui
uv run --extra ui rta demo                  # development world 100, opens http://127.0.0.1:8501
uv run rta demo --prepare-only --seed 100   # only the two replays, no UI
uv run rta walkthrough data/generated/demo/demo-seed-100-memory-patterns-rules data/generated/demo/demo-seed-100-memory-off-rules
```

![The demo in four steps. Wave 1: the analyst confirms an attack and memory on keeps it as pattern-1. Wave 2: another crew of the same ring uses the same phone. Memory on recognises pattern-1 and blocks at step 3. Memory off first flags the cash-out, 59 minutes later](docs/images/demo.gif)

_One example from development world 100, with rules agents on FakeMeko: not a result._

The demo replays one development world (100-119, `--seed`) with memory off and on, using rules
agents on FakeMeko: no API key, no Meko quota. It shows waves 1 and 2 only (wave 3 stays held out). The
walkthrough command writes trace walkthroughs of the replays to `data/generated/walkthroughs/`.
See [`docs/ui.md`](docs/ui.md), [`docs/walkthroughs.md`](docs/walkthroughs.md) and the demo video's
script, [`docs/video-script.md`](docs/video-script.md).

## How it works

- [Synthetic world](docs/world.md): a fictional bank, 150 customers, 30 days, three attack waves.
- [Detector](docs/detection.md): prefilter, four channel agents, a decider with a guard.
- [Model mode](docs/model-mode.md): the channel agents as Claude Opus in a pinned, isolated CLI.
- [Meko gateway](docs/meko-gateway.md) and [how we use Meko](docs/meko-usage.md).
- [Poisoning arms](docs/poisoning.md): governed against naive memory.
- [Evaluation protocol](docs/evaluation-protocol.md), [harness](docs/evaluation-harness.md) and
  [tuning freeze](docs/tuning-freeze.md).
- [Event store](docs/event-store.md): the worlds and run results in PostgreSQL, with exact
  identifier joins in SQL (`rta run --store postgres`).

Every component has its own page in [`docs/`](docs/); research notes are in
[`docs/research/`](docs/research/) and the original Meko, AMP and model experiments in
[`spikes/`](spikes/).

## Development

Requirements: [uv](https://docs.astral.sh/uv/) 0.13 or newer; uv installs Python 3.13 if needed.

```sh
uv sync
uv run rta --help              # every command (one module each in rta/commands/)
uv run rta world generate      # tuning worlds 0 and 1 into data/generated/seed-0 and seed-1
uv run pytest -m "not live"    # nothing calls Meko, AMP or a model
                               # (database tests run when RTA_TEST_DATABASE_URL is set)
uv run ruff check .
uv run ruff format --check .
```

Settings come from environment variables, then the secrets file named by `RTA_ENV_FILE` (default
`~/.secrets/remember-the-attacker.env`), then `./.env`, in that order of precedence; a blank value
counts as unset. [`.env.example`](.env.example) lists them. The default Meko mode
(`RTA_MEKO_MODE`) is `fake`; `replay` is offline too, and only `record` and `live` call Meko and
spend quota, so nothing does unless one of them is set on purpose. The demo reads no settings
file and always uses FakeMeko.

[MIT License](LICENSE).
