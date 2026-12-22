# Remember the Attacker

Account-takeover rings come back: the same phone, the same mule account, the same help-desk script,
on a new victim a week or two later. Remember the Attacker is a multi-agent detector that remembers
them.

Four channel agents (login, device, transaction, support) each write the risk signals they raise to
a shared memory on [Meko](https://docs.mekodata.ai/); a decider searches it for all four, and code
gives each agent the confirmed attack patterns it has verified against the case. Once an analyst has
confirmed an attack, a later campaign can be recognised because it reuses the same infrastructure (an
exact lookup, outside Meko) or follows the same steps (recalled from Meko), ideally before the money
leaves. Every decision cites its evidence, and every case update leaves a trace.

Built for [ContextCon: Remember Everything](https://www.hackerearth.com/lp/challenges/contextcon),
Challenge 3 (agentic fraud detection). All data is synthetic.

**For judges:** [the story on one page](docs/submission.md) ·
[four decisions of the study, traced step by step](docs/walkthroughs-reported.md), one of them a miss ·
[how we use Meko](docs/meko-usage.md) · [the full results](docs/results.md)

## Results

**With memory, the detector caught 108 of 120 returning campaigns before the harm. Without memory, it
caught 75.** It also caught them earlier, and flagged about the same share of genuine customers.

| Twenty synthetic worlds | With memory (arm C) | Without memory (arm A) |
|---|---|---|
| Returning campaigns caught before the harm (wave 2) | **108 of 120** | 75 of 120 |
| How early in wave 2, on average (a miss counts as 0) | 49.3 minutes, 3.48 steps | 13.5 minutes, 1.68 steps |
| Ring accounts flagged after the ring's first confirmed attack | 58 of 58 | 31 of 58 |
| Genuine customers flagged | 125 of 2,680 (4.7%) | 126 of 2,680 (4.7%) |
| **New attacks caught before the harm (wave 3)** | **2 of 100** | **10 of 100** |

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

**All these runs used FakeMeko, the in-process stand-in for Meko; none used live Meko.** Both arms use
the same model agents. The study's numbers are from [`docs/results.md`](docs/results.md).

![Campaigns caught before the harm, per wave and arm: C catches 108 of 120 wave-2 campaigns against A's 75; on wave 3 C catches 2 of 100 against A's 10](docs/images/results/early-catches.png)

- **The main test** was fixed before any of these runs. Each arm ran at its own frozen cutoff. The test
  rejects "memory makes no difference" in these worlds: +27.5 percentage points on wave 2,
  p = 0.000015, with the false-alarm guard passed.
- **What memory did not do: help against new attacks.** Wave 3 brings new playbooks on new
  infrastructure. The preregistered hypothesis that memory catches more of it (H2) was not confirmed,
  and the result points the other way (Holm-adjusted p = 0.0645). The counts depend on the cutoff,
  frozen at 89 with memory and at 88 without: in the exploratory
  [cutoff sweep](docs/results.md#cutoff-sweep-detection-against-false-positives), memory catches 8 and
  no memory 10 at cutoff 88 (where memory flags 5.3% of genuine customers, over the 5% budget), and 2
  and 1 at 89. At no cutoff within the budget does any arm catch more than 10 of 100.
- **What made the difference:** remembering confirmed attacks. Shared signals alone caught 77 returning
  campaigns; shared signals and confirmed patterns together caught 108 (H4). The detector with
  memory caught 35 returning campaigns before the harm that the detector without memory did not; the
  reverse happened twice. Of the 35, 30 had an exact identifier of a confirmed attack in the case, such
  as a caller's phone number. Code matches these without Meko; in 7 of the 30, a recalled memory had been
  verified too. Another 3 had no exact identifier, but a pattern recalled from memory (on FakeMeko), and
  2 had no memory evidence
  ([a description counted after the results, no test](docs/results.md#what-memory-evidence-the-catches-had-description-no-test)).
- **No confirmed difference:** shared signals alone against no memory (H3), and model agents without
  memory against plain rules (H5, 75 against 80).
- **Planted memories:** under simulated word-for-word extraction, no decision of the governed memory
  cited a planted claim, as designed, against 42 of the ungoverned one (H6).
- **Limits:** one generator of synthetic worlds, with [far more attacks](docs/world.md) than a real
  bank sees (about 11% of events). Arms A, B and C each go over the 5% false-alarm budget in 8 or 9 of
  the 20 worlds.

### What ran on live Meko

Arm C ran on live Meko, with the same model agents, on the two tuning worlds on 15-16 December 2026:
about 500 decision turns, 500 memory searches, 500 context searches and 500 memory writes in the two
runs that count. It caught as many campaigns and flagged as many genuine customers as on FakeMeko (12
of 12 returning campaigns, 12 of 268 customers). The cutoffs were fitted on these worlds, so this
checks the stand-in and is **not a study result** ([`docs/tuning-results.md`](docs/tuning-results.md)).
A live replication of arm C on worlds 3-5 of the study is
[planned for January 2027](docs/live-january.md), and a [live showcase](docs/live-showcase.md) of the
Meko features that the detector has used only on FakeMeko is prepared; neither has run yet.

## See it

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13 or newer (it installs
Python 3.13 if needed). The commands are the same in PowerShell.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501; stop it with Ctrl+C
```

![The demo in four steps. Wave 1: the analyst confirms an attack and memory on keeps it as pattern-2. Wave 2: the same crew returns and reuses no identifier, only the steps. Memory on recalls pattern-2, code checks the steps and blocks 13 minutes before the harm. Memory off never flags it: its score peaks at 71, one point under the cutoff](docs/images/demo.gif)

_One case from development world 105, chosen to show recall, with rules agents on FakeMeko: not a result.
Recall is the rarer kind: of the 35 campaigns that only memory caught early in the study, 30 had an exact
identifier of a confirmed attack, 3 only a recalled pattern and 2 neither._

The demo replays one development world (`--seed`, 100-119) with memory off and on, using rules agents on
FakeMeko: no API key, no Meko quota. It shows waves 1 and 2 only. More: [the demo](docs/ui.md),
[print a decision's trace](docs/submission.md#try-it), [the video's script](docs/video-script.md).

## How it works

- [Synthetic world](docs/world.md): a fictional bank, 150 customers, 30 days, three attack waves.
- [Detector](docs/detection.md): prefilter, four channel agents, a decider with a guard, and
  [trace walkthroughs](docs/walkthroughs.md) of its decisions.
- [Model mode](docs/model-mode.md): the channel agents as Claude Opus in a pinned, isolated CLI.
- [Meko gateway](docs/meko-gateway.md) and [how we use Meko](docs/meko-usage.md).
- [Poisoning arms](docs/poisoning.md): governed against naive memory.
- [Evaluation protocol](docs/evaluation-protocol.md), [harness](docs/evaluation-harness.md) and
  [tuning freeze](docs/tuning-freeze.md).
- [Event store](docs/event-store.md): the worlds and run results in PostgreSQL, with exact
  identifier joins in SQL (`rta run --store postgres`).

Every component has its own page in [`docs/`](docs/); research notes are in
[`docs/research/`](docs/research/) and the original Meko, AMP and model experiments in
[`spikes/`](spikes/). Exploratory v2 work ([hybrid detection](docs/hybrid.md),
[customer profiles](docs/v2-protocol.md), [v2 worlds](docs/v2-worlds.md),
[novel-attack detection](docs/v2-novel-detection.md)) is opt-in, uses no live Meko and changes none of
the results above.

## Development

```sh
uv sync
uv run rta --help              # every command (one module each in rta/commands/)
uv run rta world generate      # tuning worlds 0 and 1 into data/generated/seed-0 and seed-1
uv run pytest -m "not live"    # nothing calls Meko, AMP or a model
                               # (database tests run when RTA_TEST_DATABASE_URL is set)
uv run ruff check .
uv run ruff format --check .
```

Settings come from environment variables, a secrets file or `./.env`; [`.env.example`](.env.example)
lists and explains them. The default Meko mode is `fake`: nothing calls Meko or spends quota unless
`RTA_MEKO_MODE` is set to `record` or `live`. The demo always uses FakeMeko.

[MIT License](LICENSE).
