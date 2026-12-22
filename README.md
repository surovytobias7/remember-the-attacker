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
caught 75.** It also caught them earlier and flagged about the same share of genuine customers.

| Twenty synthetic worlds | With memory (arm C) | Without memory (arm A) |
|---|---|---|
| Returning campaigns caught before the harm (wave 2) | **108 of 120** | 75 of 120 |
| How early in wave 2, on average (a miss counts as 0) | 49.3 minutes, 3.48 steps | 13.5 minutes, 1.68 steps |
| Genuine customers flagged | 125 of 2,680 (4.7%) | 126 of 2,680 (4.7%) |
| **New attacks caught before the harm (wave 3)** | **2 of 100** | **10 of 100** |

<sub>Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89. ([Protocol](docs/evaluation-protocol.md#runs-and-reruns): printed with every result table.)</sub>

**All these runs used FakeMeko, the in-process stand-in for Meko; none used live Meko.** Both arms use
the same model agents ([full results](docs/results.md)).

![Campaigns caught before the harm, per wave and arm: C catches 108 of 120 wave-2 campaigns against A's 75; on wave 3 C catches 2 of 100 against A's 10](docs/images/results/early-catches.png)

- **The main test,** fixed before any of these runs, rejects "memory makes no difference" on wave 2 in
  these worlds: +27.5 percentage points, p = 0.000015, each arm at its own frozen cutoff, false-alarm
  guard passed.
- **Memory did not help against new attacks,** although the study expected it to: 2 caught, against 10
  without it, a difference that its own test does not confirm. At no cutoff within the false-alarm budget
  does any arm [catch more than 10 of 100](docs/results.md#cutoff-sweep-detection-against-false-positives).
- **What made the difference:** remembering confirmed attacks: 108, against 77 with shared signals alone.
  Compared with no memory, the 108 include 35 new catches, and 2 were lost. In 30 of the 35, the case had
  an exact identifier of a confirmed attack, such as a caller's phone number, which code matches without
  Meko; in 3, a recalled pattern and no exact identifier; in 2, no memory evidence
  ([counted after the results, no test](docs/results.md#what-memory-evidence-the-catches-had-description-no-test)).
- **In a stress variant where returning attackers reuse no exact identifier,** memory catches 58 of 120
  before the harm and the detector without memory 2, with 102 against 93 of 2,680 genuine customers
  flagged ([development worlds](docs/stress-worlds.md#ring-link-results-measured-13-dec-2026), rules
  agents, FakeMeko; **not a study result**).
- **No confirmed difference:** shared signals alone against no memory (77 against 75), and model agents
  against plain rules, both without memory (75 against 80, so the rules were ahead).
- **Planted memories:** under simulated word-for-word extraction, no decision with governed memory cited a
  planted claim, as designed; 42 with ungoverned memory did.
- **Limits:** one generator of synthetic worlds, with [far more attacks](docs/world.md) than a real bank
  sees (about 11% of events). Genuine customers here never use an attacker's account, device, number or
  server, so an exact match with a confirmed attack cannot raise a false alarm;
  [in a real bank it can](docs/world.md#oracle-check). With or without memory, the detector goes over the
  5% false-alarm budget in 8 or 9 of the 20 worlds.

### What ran on live Meko

On 15-16 December 2026 the detector with memory and the same model agents ran on live Meko, on the two
tuning worlds. The two runs that count made about 500 each of decision turns, memory searches, context
searches and memory writes, and caught and flagged as many as on FakeMeko. The cutoffs were fitted on
these worlds, so this is **not a study result** ([details](docs/tuning-results.md)). Not run yet: a
[live replication](docs/live-january.md) on three study worlds, planned for January 2027, and a
[live showcase](docs/live-showcase.md) of the Meko features that the detector has used only on FakeMeko.

## See it

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13 or newer (it installs
Python 3.13 if needed). The commands are the same in PowerShell.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501; stop it with Ctrl+C
```

![The demo in four steps. One attack, replayed twice: without memory it is never flagged, with memory it is blocked 13 minutes before the cash-out. Why: an analyst had confirmed an earlier attack, and memory on kept it as pattern-2. The same crew came back and reused no identifier, only the steps. Code checked the steps: at step 5 of 6 the score is 76 with memory and 64 without; a block needs 72](docs/images/demo.gif)

_One case from development world 105, chosen to show recall, with rules agents on FakeMeko: not a result.
Recall is the rarer kind: of the 35 campaigns that only memory caught early in the study, 30 had an exact
identifier of a confirmed attack, 3 a recalled pattern instead and 2 neither._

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
