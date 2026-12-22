# Remember the Attacker

<!-- VIDEO LINK GOES HERE -->

Account-takeover rings come back: the same phone, the same mule account, the same help-desk script,
on a new victim a week or two later. This multi-agent detector remembers them.

Four channel agents (login, device, transaction, support) write risk signals to a shared memory on
[Meko](https://docs.mekodata.ai/). Once an analyst confirms an attack, code can recognise a later one that
reuses an identifier, such as a phone number (an exact lookup, outside Meko), or follows the same steps
(recalled from Meko, then checked). Every decision cites its evidence.

Built for [ContextCon](https://www.hackerearth.com/lp/challenges/contextcon), Challenge 3. All data is
synthetic.

**For judges:** [the story on one page](docs/submission.md),
[four traced decisions](docs/walkthroughs-reported.md) (one a miss),
[how we use Meko](docs/meko-usage.md), [the full results](docs/results.md).

## Results

**With memory, the detector caught 108 of 120 returning campaigns before the harm. Without memory, the
same agents caught 75.** All these runs used FakeMeko, an in-process stand-in, not live Meko.

| Twenty synthetic worlds | With memory (arm C) | Without memory (arm A) |
|---|---|---|
| Returning campaigns caught before the harm (wave 2) | **108 of 120** | 75 of 120 |
| How early in wave 2, on average (a miss counts as 0) | 49.3 minutes, 3.48 steps | 13.5 minutes, 1.68 steps |
| Genuine customers flagged | 125 of 2,680 (4.7%) | 126 of 2,680 (4.7%) |
| **New attacks caught before the harm (wave 3)** | **2 of 100** | **10 of 100** |

<sub>Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89. ([Why this line](docs/evaluation-protocol.md#runs-and-reruns))</sub>

![Campaigns caught before the harm, per wave and arm](docs/images/results/early-catches.png)

- **The main test,** fixed before these runs, rejects "memory makes no difference" for returning campaigns here:
  +27.5 percentage points, p = 0.000015, at each arm's frozen cutoff, false-alarm guard passed.
- **Memory did not help against new attacks,** although we expected it to: 2 of 100, against 10 without it.
  Its test does not confirm the difference. At no cutoff within the false-alarm budget
  does any arm [catch more than 10](docs/results.md#cutoff-sweep-detection-against-false-positives).
- **What made the difference:** confirmed attacks. Shared signals alone caught 77, no confirmed gain over 75.
  35 campaigns were caught in time only with memory, 2 only without it. Of the 35, 30 had an exact identifier
  of a confirmed attack, which code matches without Meko; 3 had a recalled pattern instead, and 2 neither
  ([counted after the results, no test](docs/results.md#what-memory-evidence-the-catches-had-description-no-test)).
- **Memory also flags earlier.** Half of its lead in steps, about three quarters in minutes, goes away
  without the points that code adds for a memory match. Wherever these points made a flag earlier, those for
  an exact identifier, which needs no Meko, were enough
  ([also counted afterwards, no test](docs/results.md#how-much-earlier-the-points-for-memory-make-the-flags-description-no-test)).
- **Stricter cutoffs widen the gap (exploratory, no test).** With at most 1% of genuine customers flagged,
  memory caught 96 of 120 returning campaigns in time, against 27 without it; at most 2%, 104 against 50
  ([cutoffs read off these same worlds](docs/results.md#at-stricter-cutoffs-exploratory-no-test)).
- **An exact match raises no false alarm here,** at any cutoff: genuine customers never use an attacker's
  account, device, number or server. [In a real bank it can](docs/world.md#oracle-check).
- **In a stress variant where returning attackers reuse no identifier,** memory caught 58 of 120 campaigns
  before the harm, against 2 without it, with 102 against 93 of 2,680 genuine customers flagged
  ([development worlds](docs/stress-worlds.md#ring-link-results-measured-13-dec-2026), rules agents, FakeMeko;
  **not a study result**). Nearly all of that lead is [one attack](docs/no-reuse.md), the help-desk reset.
- **Model agents did not beat plain rules:** 75 against 80, both without memory.
- **Planted memories:** under simulated word-for-word extraction, 42 decisions with ungoverned memory cited a
  planted claim, none with governed memory, as designed.
- **Limits:** one generator, with [far more attacks](docs/world.md) than a real bank (about 11% of events).
  With or without memory, 8 or 9 of 20 worlds exceed the 5% false-alarm budget.

### What ran on live Meko

On 15-16 December 2026 the detector with memory and the same model agents ran on live Meko, on the two
tuning worlds. The two runs that count made about 500 each of decision turns, memory searches, context
searches and writes, and caught and flagged as many as on FakeMeko. The cutoffs were fitted on these
worlds, so this is **not a study result** ([details](docs/tuning-results.md)). Planned, not run yet: a
[live replication](docs/live-january.md) on three study worlds (January 2027) and a
[live showcase](docs/live-showcase.md) of the Meko features used only on FakeMeko so far.

## See it

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13 or newer.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501
```

![The demo in four steps. One attack, replayed twice: without memory it is never flagged, with memory it is blocked 13 minutes before the cash-out. Why: an analyst had confirmed an earlier attack, and memory on kept it as pattern-2. The same crew came back and reused no identifier, only the steps. Code checked the steps: at step 5 of 6 the score is 76 with memory and 64 without; a block needs 72](docs/images/demo.gif)

_One case from development world 105, chosen to show recall, with rules agents on FakeMeko: not a result.
Recall is the rarer kind: of the 35 campaigns that only memory caught early in the study, 30 had an exact
identifier of a confirmed attack, 3 a recalled pattern instead and 2 neither._

The demo replays waves 1 and 2 of one development world (`--seed`, 100-119) with memory off and on, rules
agents on FakeMeko: no API key or quota. More: [demo guide](docs/ui.md),
[print a trace](docs/submission.md#try-it), [video script](docs/video-script.md).

## How it works

- **Detector:** [agents](docs/detection.md), [model mode](docs/model-mode.md),
  [Meko gateway](docs/meko-gateway.md), [event store](docs/event-store.md),
  [walkthroughs](docs/walkthroughs.md).
- **Study:** [synthetic world](docs/world.md), [protocol](docs/evaluation-protocol.md),
  [harness](docs/evaluation-harness.md), [tuning freeze](docs/tuning-freeze.md),
  [poisoning arms](docs/poisoning.md).
- **Exploratory v2,** opt-in, not in the results above: [hybrid detection](docs/hybrid.md),
  [customer profiles](docs/v2-protocol.md), [v2 worlds](docs/v2-worlds.md),
  [novel attacks](docs/v2-novel-detection.md).
- **More:** [all pages](docs/), [research](docs/research/), [experiments](spikes/).

## Development

```sh
uv sync
uv run rta --help
uv run pytest -m "not live"    # offline
```

Settings: [`.env.example`](.env.example). Nothing calls Meko unless `RTA_MEKO_MODE` is `record` or `live`.

[MIT License](LICENSE).
