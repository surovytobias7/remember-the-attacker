# Remember the Attacker

<!-- VIDEO LINK GOES HERE -->

Criminals who empty one bank account try another customer a week or two later. A detector without memory starts from
zero. Ours keeps confirmed attacks on [Meko](https://docs.mekodata.ai/), a shared memory for AI agents. In an opt-in
mode, off in our study, even a detector that never saw the first attack can recognise the next.

The bank is simulated. Except where we say live Meko, everything ran on **FakeMeko**, our local stand-in.

## One attack, two detectors

1. **Detector A learns.** An analyst confirms three attacks. A writes the steps of each to Meko as a signed
   *pattern*, without phone numbers or devices.
2. **Detector B starts empty.** It shares only Meko and the signing key with A.
3. **A crew comes back** with a new device and payee. B finds A's pattern on Meko and checks the signature. The attack
   follows four of its six steps: B blocks it 13 minutes before the money leaves.
4. **Somebody plants a forged pattern** to get a genuine customer blocked. It is unsigned, so B rejects it.

**Without Meko, B never holds or blocks this attack.** It only asks for more proof; we do not count
whether that stops it.

![Detector B without and with Meko](docs/images/ui-second-detector.png)

_One chosen example, fixed rules, not a result._

**The same on live Meko**, in another month:

![Meko's portal: a block because the case follows a signed pattern; a pattern without our signature rejected](docs/images/meko-portal.png)

_Meko's own portal, 24 December 2026: development world, fixed rules, not a study result. Cropped, lines left
out at the torn edges, account details hidden; dark bars and outlines are ours. Two detectors, and
both had started empty ([both decisions](docs/three-decisions.md))._

## Try it

Needs Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13+, no API key.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501
```

Open the tab **Why Meko? A second detector**; press **Start detector B**.

## How it works

![Four agents, Meko, a decider, and code that checks every hit](docs/images/architecture.svg)

Four agents watch logins, devices, transactions and support calls, and write notes on what looks risky to Meko. A
decider searches it, and code checks every hit. Phone numbers and other exact identifiers never go to Meko.

**For judges:** [three decisions on live Meko](docs/three-decisions.md) and
[five on FakeMeko](docs/walkthroughs-reported.md) (four from the study), each set with a miss;
[how we use Meko](docs/meko-usage.md); [the longer story](docs/submission.md).

## Does remembering help?

[Our study](docs/results.md), planned in advance, ran the same Claude agents with and without memory on twenty
simulated months. It used FakeMeko and one detector, so it tests remembering, not Meko.
*Flagged*: held or blocked. *In time*: before the money left or the customer was locked out.

| | With memory | Without memory |
|---|---|---|
| Returning crews' attacks caught in time | **108 of 120** | 75 of 120 |
| Genuine customers flagged, of 2,680 | 125 (4.7%) | 126 (4.7%) |
| **New attacks caught in time** | **2 of 100** | **10 of 100** |

Of 35 returning attacks caught only with memory (2 only without), 30 had an exact identifier of a confirmed attack,
which needs no Meko; 3 had a recalled pattern instead, 2 neither. Memory did not help against new attacks, against our
expectation.

**What a bank could gain:** with at most 1% of genuine customers flagged, memory catches
[96 of 120](docs/results.md#at-stricter-cutoffs-exploratory-no-test) returning attacks, the same agents without it 27,
fixed rules 44. No test: we picked the limit with the widest gap after seeing the results.

<details>
<summary>Versions</summary>

Variant C has memory, A none ([all variants](docs/submission.md#the-arms-what-is-compared)); τ is the score from which
each flags.

Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89.

</details>

![The same attack: never flagged without memory, blocked with it](docs/images/demo.gif)

_Development world 105, fixed rules, FakeMeko; chosen to show recall, not a result._

## Does sharing help?

_Not a study result: FakeMeko, twenty months we developed on._

[A second detector with Claude agents](docs/second-detector-model.md) started empty:

| | Returning attacks caught, of 120 | Genuine customers flagged, of 2,680 |
|---|---|---|
| **with A's patterns from Meko** | **67** | 43 |
| with Meko, without A's patterns | 34 | 38 |
| without Meko | 36 | 47 |
| one detector running throughout | 110 | 61 |

Nearly all the gain is against help-desk resets (the help desk is tricked), unlike the attack above. Any shared list
would do as well. If we flag about 4 to 5 times as many genuine customers, the patterns add one attack or none.

With fixed rules instead of Claude agents, a signed PostgreSQL table of exact identifiers catches 97, Meko 71, both
[105 of 120](docs/shared-identifiers.md).

## On live Meko

_Not study results: single runs on development or tuning months. The first three: 24 December 2026, fixed rules._

- **Two detectors, one Meko.** In a month whose crews reuse no identifier, detector B caught **3 of 6** returning
  attacks, all help-desk resets; counted offline, none without Meko and one without A's patterns. A forged pattern came
  back in 5 of 5 searches and was rejected each time ([every catch](docs/live-second-detector.md#the-live-result)).
- **A demonstration.** Meko stored 233 decisions and their case files, six playbooks and three pattern cards
  ([what is incomplete](docs/live-showcase.md#the-live-result)).
- **With 60 patterns stored, live Meko first chose worse than chance.** At least one of the three it returned was usable
  for 110 of 224 case updates; FakeMeko reached 219, a random pick 171
  ([the count](docs/pattern-library.md#the-live-result)). Likely cause: it about halves the score of a memory that holds
  every word of the question. With one more word in each question (an opt-in, not in the study), a second run reached
  223 ([why](docs/library-ranking.md)).
- **With Claude agents** (15-16 December), 97.0% of actions on case updates matched FakeMeko's. Points for recalled
  memories changed one action in 446, wrongly blocking a genuine customer (new attacks left out). In
  these runs, live Meko almost always left out other cases' notes that hold every word of the question
  ([details](docs/live-evidence.md)).

## Limits

- All data is generated, with [far more attacks](docs/world.md) than in reality.
- **No genuine customer in the study shares an attacker's identifier; in reality some will.** In
  [a stress test](docs/shared-identifier-stress.md) where about 5% did (not a study result), memory's false alarms rose
  from 102 to 170 of 2,680, beyond our study's margin; without memory, 93 to 99 (fixed rules).
- With or without memory, 8 or 9 of 20 months exceed our 5% limit for false alarms.
- Without memory, Claude agents caught 75 returning attacks, fixed rules 80.

## More

[Demo guide](docs/ui.md), [study plan](docs/evaluation-protocol.md), [all pages](docs/).

[ContextCon](https://www.hackerearth.com/lp/challenges/contextcon), Challenge 3. [MIT License](LICENSE).
