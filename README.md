# Remember the Attacker

<!-- VIDEO LINK GOES HERE -->

Criminals who empty one bank account try another customer a week or two later. A detector without memory starts from
zero. Ours keeps confirmed attacks on [Meko](https://docs.mekodata.ai/), a shared memory for AI agents. In an opt-in
mode, off in our study, even a detector that never saw the first attack can recognise the next.

**Who it is for:** a bank's fraud analyst, who confirms an attack once and then sees which later cases follow it. In
2025 the FBI received about 4,700 complaints of account takeover, with $359.7 million in losses
([IC3 report, page 12](https://www.ic3.gov/AnnualReport/Reports/2025_IC3Report.pdf#page=12)).

Our bank is simulated. Except where we say live Meko, everything ran on **FakeMeko**, our local stand-in.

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

**The same on live Meko**, in another month. The detectors ran one after the other in one process, and a third one,
also empty at first, met the forgery ([both decisions](docs/three-decisions.md)):

![Meko's portal: a block because the case follows a signed pattern; a pattern without our signature rejected](docs/images/meko-portal.png)

_Meko's own portal, 24 December 2026: development world, fixed rules, not a study result. Cropped, lines left
out at the torn edges, account details hidden; dark bars and outlines are ours._

**Two banks can teach each other, too** ([how](docs/exchange.md); opt-in, on FakeMeko so far). Each signs with its own
key, and Meko holds how an attack went, never whose account it was. The trace shows which pattern was derived from
which. An analyst who was wrong withdraws the confirmation; once Meko holds the withdrawal, both detectors stop using
the pattern.

**An analyst can ask why** a customer was blocked. [A Claude agent](docs/investigator.md) looks for the answer in what
the detectors wrote to the shared memory, also on FakeMeko so far. Asked once, in a recorded session with the two banks,
why a customer was blocked and who had taught that, it named the other bank. It added unasked that one of the two
patterns behind the lesson had been withdrawn; the lesson itself had not. It can only read. Code checks that every id it
cites came back in a lookup: that shows where a statement comes from, not that it is true.

## Try it

Needs Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13+, no API key.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501
```

In the tab **Why Meko?** press **Start detector B**. The switch **Recorded on live Meko** at the top of the tab shows
what happened there on 24 December. Then open **Two banks** and **Ask why**.

## How it works

![Two banks, each with four agents, a decider and an analyst, share signals, signed patterns, withdrawals and decision turns on Meko; an investigator reads them](docs/images/architecture.svg)

In each bank four agents, one for each channel, write what looks risky to Meko. A decider searches it, and code checks
every hit. Phone numbers and other exact identifiers never go to Meko. The picture shows the opt-in mode with two banks;
its investigator reads the decisions that the detectors kept whole (`--complete-turns`). Our study ran one detector.

**For judges:** [three decisions on live Meko](docs/three-decisions.md), then
[five on FakeMeko](docs/walkthroughs-reported.md) (four from the study), each set with a miss;
[how we use Meko](docs/meko-usage.md); [the longer story](docs/submission.md).

## Does remembering help?

[Our study](docs/results.md), planned in advance, ran the same Claude agents with and without memory on twenty
simulated months. It used FakeMeko and one detector: it tests remembering, not Meko.

| | With memory | Without memory |
|---|---|---|
| Returning crews' attacks caught in time | **108 of 120** | 75 of 120 |
| Genuine customers flagged, of 2,680 | 125 (4.7%) | 126 (4.7%) |
| **New attacks caught in time** | **2 of 100** | **10 of 100** |

_Flagged: held or blocked. In time: before the money left or the customer was locked out._

Of 35 returning attacks caught only with memory (2 only without), 30 had an exact identifier of a confirmed attack,
which needs no Meko; 3 had a recalled pattern instead, 2 neither. Memory did not help against new attacks, against our
expectation.

With at most 1% of genuine customers flagged, memory catches
[96 of 120](docs/results.md#at-stricter-cutoffs-exploratory-no-test) returning attacks, the same agents without it 27,
fixed rules 44. No test: we picked the limit with the widest gap after seeing the results.

<details>
<summary>Versions and cutoffs (τ) of the study</summary>

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

</details>

![The same attack: never flagged without memory, blocked with it](docs/images/demo.gif)

_Development world 105, fixed rules, FakeMeko; chosen to show recall, not a result._

## Does sharing help?

Yes, mostly where a detector starts empty or attackers reuse nothing, but a plain list helps as much. Returning attacks
caught, of 120, and in brackets genuine customers flagged, of 2,680, on twenty months we developed on (FakeMeko, not a
study result):

| | No sharing | Signed patterns on Meko | A plain shared list |
|---|---|---|---|
| [A detector that starts empty](docs/second-detector-model.md), Claude agents | 36 (47) | **67** (43) | 68 (43) |
| [Two banks that teach each other](docs/exchange.md), fixed rules | 96 (51) | **99** (54) | 100 (55) |
| The same banks, attackers reuse no device or payee | 46 (51) | **58** (53) | 59 (54) |

So it need not be Meko. The two banks' signatures, which show who confirmed an attack and let a bank take its mistake
back, are our own code, and the list held them too. With Meko but without the signed patterns the empty detector caught 34; one that
ran all the time caught 110.

For the empty detector, and for banks whose attackers reuse nothing, nearly all the gain is against help-desk resets (the
help desk is tricked), unlike the example above. If the empty detector flags about 4 to 5 times as many genuine
customers, the patterns add one attack or none to it. Where attackers reuse identifiers, for the same detector with fixed
rules, [a table of exact identifiers](docs/shared-identifiers.md) without Meko catches more: 97 of 120, against 71 with
A's patterns from Meko.

## On live Meko

_Single runs of 24 December 2026, development data, fixed rules; not study results.
[All live runs](docs/submission.md#what-ran-on-live-meko)._

- **Two detectors and a forgery.** With crews that reuse no identifier, detector B caught **3 of 6** returning attacks,
  all help-desk resets; counted offline, none without Meko and one without A's patterns. The forged pattern came back
  in 5 of 5 searches and was rejected each time ([every catch](docs/live-second-detector.md#the-live-result)).
- **A search that chose worse than chance.** With 60 patterns stored, at least one of the three returned was usable
  for 110 of 224 case updates; FakeMeko reached 219, a random pick 171. Likely cause: Meko about halves the score of a
  memory that holds every word of the question. In a second run with one more word in each question,
  a setting the study does not use, it was 223 of 224 ([why](docs/library-ranking.md)).

## Limits

- All data is generated, with [far more attacks](docs/world.md) than in reality.
- **No genuine customer in the study shares an attacker's identifier; in reality some will.** In
  [a stress test](docs/shared-identifier-stress.md) where about 5% did, memory's false alarms rose from 102 to 170 of
  2,680, more than our study allowed; without memory, 93 to 99 (fixed rules, not a study result).
- With or without memory, 8 or 9 of 20 months exceed our 5% limit for false alarms.
- Without memory, Claude agents caught 75 returning attacks, fixed rules 80.

## More

[Demo guide](docs/ui.md), [study plan](docs/evaluation-protocol.md), [all pages](docs/README.md).

[ContextCon](https://www.hackerearth.com/lp/challenges/contextcon), Challenge 3. [MIT License](LICENSE).
