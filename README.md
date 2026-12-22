# Remember the Attacker

<!-- VIDEO LINK GOES HERE -->

Account-takeover rings come back: the same phone, the same mule account, the same help-desk script,
on a new victim a week or two later. This multi-agent detector remembers them.

Four channel agents (login, device, transaction, support) write risk signals to a shared memory on
[Meko](https://docs.mekodata.ai/). Once an analyst confirms an attack, code recognises the next one by a
reused identifier (an exact lookup, outside Meko) or by the same steps (recalled from Meko, then checked).
Every decision cites its evidence.

Built for [ContextCon](https://www.hackerearth.com/lp/challenges/contextcon), Challenge 3. All data is
synthetic.

**For judges:** [the story on one page](docs/submission.md) ·
[four decisions of the study, traced step by step](docs/walkthroughs-reported.md), one of them a miss ·
[how we use Meko](docs/meko-usage.md) · [the full results](docs/results.md)

## Results

**With memory, the detector caught 108 of 120 returning campaigns before the harm. Without memory, the
same agents caught 75.** All these runs used FakeMeko, the in-process stand-in for Meko; none used live
Meko.

| Twenty synthetic worlds | With memory (arm C) | Without memory (arm A) |
|---|---|---|
| Returning campaigns caught before the harm (wave 2) | **108 of 120** | 75 of 120 |
| How early in wave 2, on average (a miss counts as 0) | 49.3 minutes, 3.48 steps | 13.5 minutes, 1.68 steps |
| Genuine customers flagged | 125 of 2,680 (4.7%) | 126 of 2,680 (4.7%) |
| **New attacks caught before the harm (wave 3)** | **2 of 100** | **10 of 100** |

<sub>Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89. ([Protocol](docs/evaluation-protocol.md#runs-and-reruns): printed with every result table.)</sub>

![Bar chart: campaigns caught before the harm, per wave and arm](docs/images/results/early-catches.png)

- **The main test,** fixed before these runs: +27.5 percentage points on wave 2, p = 0.000015, each arm at
  its own frozen cutoff, false-alarm guard passed.
- **Memory did not help against new attacks,** although we expected it to. Its test does not confirm the
  difference, and within the false-alarm budget no arm
  [catches more than 10 of 100](docs/results.md#cutoff-sweep-detection-against-false-positives).
- **What made the difference:** confirmed attacks. Of the 35 campaigns that only memory caught in time (it
  lost 2), 30 had an exact identifier of a confirmed attack, such as a caller's phone number, which code
  matches without Meko; 3 had a recalled pattern instead, and 2 neither
  ([counted after the results](docs/results.md#what-memory-evidence-the-catches-had-description-no-test)).
- **Why earlier:** half of the lead in steps goes away without the points that code adds for a memory match.
  For every flag they made earlier, the points for an exact identifier, which needs no Meko,
  [are enough](docs/results.md#how-much-earlier-the-points-for-memory-make-the-flags-description-no-test).
- **Stricter cutoffs widen the gap (exploratory).** With at most 1% of genuine customers flagged: 96 of 120
  with memory, 27 without. At most 2%: 104 and 50
  ([cutoffs read off these same worlds](docs/results.md#at-stricter-cutoffs-exploratory-no-test)). Genuine
  customers here never use an attacker's account, device, number or server, so an exact match raises no
  false alarm; [in a real bank it can](docs/world.md#oracle-check).
- **When returning attackers reuse no identifier:** 58 of 120 with memory, 2 without, and 102 against 93 of
  2,680 genuine customers flagged
  ([development worlds](docs/stress-worlds.md#ring-link-results-measured-13-dec-2026), rules agents,
  FakeMeko; **not a study result**).
- **No confirmed difference:** shared signals alone against no memory (77 against 75), or model agents
  against plain rules, both without memory (75 against 80).
- **Planted memories:** 42 decisions cited a planted claim with ungoverned memory, none with governed
  memory, as designed (simulated extraction).
- **Limits:** one generator, with [far more attacks](docs/world.md) than a real bank (about 11% of events).
  With or without memory, 8 or 9 of the 20 worlds exceed the 5% false-alarm budget.

### What ran on live Meko

On 15-16 December 2026 the detector with memory and the same model agents ran on the two tuning worlds. The
two runs that count made about 500 each of decision turns, memory searches, context searches and memory
writes, and caught and flagged as many as on FakeMeko. The cutoffs were fitted on these worlds, so this is
**not a study result** ([details](docs/tuning-results.md)). Not run yet: a
[live replication](docs/live-january.md) (January 2027) and a [live showcase](docs/live-showcase.md) of the
features used only on FakeMeko.

## See it

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13 or newer (it installs
Python 3.13 if needed). PowerShell works too.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501; stop it with Ctrl+C
```

![The demo in four steps. Wave 1: the analyst confirms an attack and memory on keeps it as pattern-2. Wave 2: the same crew returns and reuses no identifier, only the steps. Memory on recalls pattern-2, code checks the steps and blocks 13 minutes before the harm. Memory off never flags it: its score peaks at 71, one point under the cutoff](docs/images/demo.gif)

_One case from development world 105, chosen to show recall, with rules agents on FakeMeko: not a result.
Recall is the rarer kind: of the 35 campaigns that only memory caught early in the study, 30 had an exact
identifier of a confirmed attack, 3 a recalled pattern instead and 2 neither._

The demo replays one development world (`--seed`, 100-119), waves 1 and 2 only, without an API key or Meko
quota. More: [the demo](docs/ui.md), [print a decision's trace](docs/submission.md#try-it),
[the video's script](docs/video-script.md).

## How it works

- **Detector:** [agents, decider and guard](docs/detection.md), [model mode](docs/model-mode.md),
  [Meko gateway](docs/meko-gateway.md), [event store](docs/event-store.md),
  [trace walkthroughs](docs/walkthroughs.md).
- **Study:** [synthetic world](docs/world.md), [protocol](docs/evaluation-protocol.md),
  [harness](docs/evaluation-harness.md), [tuning freeze](docs/tuning-freeze.md),
  [poisoning arms](docs/poisoning.md).
- **Exploratory v2,** opt-in, not in the results above: [hybrid detection](docs/hybrid.md),
  [customer profiles](docs/v2-protocol.md), [v2 worlds](docs/v2-worlds.md),
  [novel attacks](docs/v2-novel-detection.md).
- **More:** [all pages](docs/), [research notes](docs/research/), [first experiments](spikes/).

## Development

```sh
uv sync
uv run rta --help              # every command
uv run pytest -m "not live"    # nothing calls Meko, AMP or a model
uv run ruff check .
uv run ruff format --check .
```

Settings: [`.env.example`](.env.example). Nothing calls Meko or spends quota unless `RTA_MEKO_MODE` is set
to `record` or `live`.

[MIT License](LICENSE).
