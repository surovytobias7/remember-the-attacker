# Remember the Attacker

<!-- VIDEO LINK GOES HERE -->

Criminals take over a customer's bank account and move the money out. A week or two later the same crew tries
again on another customer, often with the same phone, receiving account or steps. A detector without memory
starts from zero.

This one remembers. Four agents watch logins, devices, transactions and support calls, and write what looks
risky to a memory on [Meko](https://docs.mekodata.ai/). When an analyst confirms an attack, its steps go there
too. For each suspicious case a decider searches that memory, and code checks every hit. Exact identifiers,
such as a phone number, need no Meko: code compares them. Every decision cites its evidence.

**With memory, the detector caught 108 of 120 attacks by returning crews before the harm. Without memory, the
same agents caught 75.** Memory did not help against new attacks.

| Study on twenty synthetic worlds | With memory | Without memory |
|---|---|---|
| Attacks by returning crews caught before the harm | **108 of 120** | 75 of 120 |
| Genuine customers flagged | 125 of 2,680 (4.7%) | 126 of 2,680 (4.7%) |
| **New attacks caught before the harm** | **2 of 100** | **10 of 100** |

<details>
<summary>The main test, versions and cutoffs</summary>

With memory is arm C of the study, without memory arm A. Attacks by returning crews (the same crews, or others
of their ring) are wave 2, new attacks wave 3. The main test, fixed beforehand, rejects "memory makes no
difference" for wave 2 here: +27.5 percentage points, p = 0.000015, each arm at its own frozen cutoff,
false-alarm guard passed. For wave 3 we expected memory to help; the test does not confirm a difference.

Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89.

</details>

All data is synthetic. The study ran on FakeMeko, our in-process stand-in, because Meko's standard quota does
not cover so many runs. The detector also [ran on live Meko](#what-ran-on-live-meko), on two other worlds.

**For judges:** [five traced decisions](docs/walkthroughs-reported.md) (one a miss),
[what ran on live Meko](docs/live-evidence.md), [how we use Meko](docs/meko-usage.md),
[the longer story](docs/submission.md), [the full results](docs/results.md).

![Bank events go to four channel agents, which write signals to Meko. The decider searches it, code checks every hit, and every case update is logged there. PostgreSQL, or the process itself, matches exact identifiers.](docs/images/architecture.svg)

Built for [ContextCon](https://www.hackerearth.com/lp/challenges/contextcon), Challenge 3.

## Behind the numbers

- **What memory recognised:** 35 attacks were caught in time only with memory, 2 only without it. 30 of the 35
  had an exact identifier of a confirmed attack, which needs no Meko
  ([counted after the results](docs/results.md#what-memory-evidence-the-catches-had-description-no-test)).
- **When crews reuse no identifier,** Claude agents with memory caught
  [50 of 120 returning attacks before the harm, against 6 without it](docs/no-reuse-model.md), and flagged 88 and
  96 of 2,680 genuine customers, each at its study cutoff. Rules agents caught 58 against 2. Nearly all are
  help-desk resets. With rules agents, code that goes through the detector's own records, with no search, [catches 61](docs/no-reuse.md#is-it-really-the-search).
  (Development worlds, FakeMeko; **not a study result**.)
- **Limits:** one generator, with [far more attacks](docs/world.md) than a real bank. An exact match raises no
  false alarm here, because genuine customers never share an identifier with an attacker;
  [in a real bank it can](docs/world.md#oracle-check). With or without memory, 8 or 9 of 20 worlds exceed the
  5% false-alarm budget. Claude agents did not beat plain rules (75 against 80, both without memory).

## What Meko adds

For one detector in one process, a list would do: see the 61 above. A second detector was not there when the
analyst confirmed the attacks. Counted after the last confirmation, of 120 attacks and 2,680 genuine customers:

| [The detector](docs/second-detector.md) | Caught | Caught, no identifier reused | Customers flagged |
|---|---|---|---|
| Second, [signed patterns](docs/shared-memory.md) from Meko | **71** | **57** | 42 and 42 |
| Second, Meko without them: only its own memory | 49 | 27 | 40 and 40 |
| Second, no Meko | 41 | 0 | 38 and 38 |
| First, never stopped | 110 | 58 | 58 and 58 |

The signed patterns add 22 and 30, nearly all help-desk resets; another shared store would do as well. This
opt-in mode rejects patterns without our signature. Development worlds, rules agents, FakeMeko;
**not a study result**.

## What ran on live Meko

On 15-16 December 2026 the detector ran with Claude agents on live Meko, on the two worlds where its cutoffs
were fitted: in the two runs that count, about 500 turns, 500 writes and 1,000 searches
([counts](docs/tuning-results.md)).

**99.5% of events got the same action as on FakeMeko (not a study result);** where the agents were asked, 97.0%.
The differences come from the model, not from Meko. But live Meko almost never returned another case's signal
that holds every word of the search question (1 of 89 times, FakeMeko 98 of 98); we have
[a suspect and a test](docs/search-probe.md), not yet run live.
[Limits and one live decision](docs/live-evidence.md).

## See it

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13+, but no API key.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501; Ctrl+C stops it
```

The first run also downloads the packages and, if it is missing, Python 3.13.

![The demo in four steps. One attack, replayed twice: without memory it is never flagged, with memory it is blocked 13 minutes before the cash-out. Why: an analyst had confirmed an earlier attack, and memory on kept it as pattern-2. The same crew came back and reused no identifier, only the steps. Code checked the steps: at step 5 of 6 the score is 76 with memory and 64 without; a block needs 72](docs/images/demo.gif)

_One case from development world 105, chosen to show recall, with rules agents on FakeMeko: not a result.
Recall is the rarer kind: of the 35 campaigns that only memory caught early in the study, 30 had an exact
identifier of a confirmed attack, 3 a recalled pattern instead and 2 neither._

"Never flagged" was close: without memory the score peaks at 71, and a hold or block needs 72. The bank still
asked for more proof five times; whether that stops an attacker, the study does not count.

With a Meko key, [a check on live Meko](docs/submission.md#with-a-meko-key) costs four metered calls.
More: [demo guide](docs/ui.md), [video script](docs/video-script.md), [the detector](docs/detection.md),
[protocol](docs/evaluation-protocol.md), [all pages](docs/).

## Development

```sh
uv sync
uv run pytest -m "not live" -n auto    # offline, several minutes
```

Settings: [`.env.example`](.env.example). Nothing calls Meko unless `RTA_MEKO_MODE` is `record` or `live`.

[MIT License](LICENSE).
