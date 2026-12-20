# Draft: the README for submission

This is a proposal for the README that replaces [`README.md`](../README.md) once, before
submission. It is not the README yet. Its links are written for the repository root, where the
README will live, so they do not resolve from this page in `docs/`. The results come from the frozen runs only
([`docs/results.md`](results.md)). Everything else describes the code and the protocol as they are.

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

From the frozen runs on reported worlds 3-22, all on FakeMeko, scored by
`rta eval --frozen` as the [evaluation protocol](docs/evaluation-protocol.md) fixes it. The full
write-up, with the main tables, the limitations and how to reproduce it, is
[`docs/results.md`](docs/results.md).

![Campaigns caught before the harm, per wave and arm](docs/images/results/early-catches.png)

- **Primary (wave 2, C against A):** arm C (shared memory of signals and confirmed attack
  patterns) caught 108 of 120 returning campaigns before the harm, arm A (no memory) 75: a pooled
  lift of +27.5 percentage points, exact two-sided sign-flip p = 0.000015 over 20 worlds, no world
  negative. False-alarm guard passes (genuine customers flagged: A 126, C 125 of 2,680, both 4.7%
  after rounding). In the
  protocol's words: **memory (arm C at its own frozen cutoff) caught more wave-2 campaigns early in
  the reported worlds; no-difference rejected.**
- **Secondary H2-H6, Holm-adjusted:** C beat B on wave 2 (H4, adjusted p = 0.000038). Shared
  signals alone did not beat no memory (H3), nor did the model agents beat the rules (H5). On wave
  3, new playbooks on new infrastructure, C caught 2 of 100 against A's 10 (H2, adjusted
  p = 0.0645, not a finding either way): in these worlds memory did not help against attacks it
  had not seen.
- **Poisoning (H6):** under simulated verbatim extraction, 0 of the governed arm D's decisions
  cited a planted claim, against 42 of D-naive's (adjusted p = 0.000244). This counts citations,
  not changed actions.
- **Live Meko:** no reported run used it. Arm C ran on live Meko in tuning (worlds 0 and 1);
  a descriptive live replication of arm C on worlds 3-5 is planned for January 2027.
- **Versions:** generator world-v1.1, tuning freeze commit `bebcd298d20b`, model claude-opus-5-5
  (CLI 2.1.346), cutoffs B0 72, A 88, B 88, C 89, D 89, D-naive 89.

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
