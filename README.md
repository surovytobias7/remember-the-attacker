# Remember the Attacker

<!-- VIDEO LINK GOES HERE -->

Criminals who empty one bank account try another customer a week or two later. A detector without memory starts from
zero. Ours keeps confirmed attacks on [Meko](https://docs.mekodata.ai/), a shared memory for AI agents. If a bank
switches sharing on, another detector can use them too, after checking each signature.

A shared list could pass on the patterns too. We keep the pattern, the decision it led to and its withdrawal all in
Meko. So a bank can ask who taught it a block, and whom a mistake touched.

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

**The same on live Meko**, in one run on another month, with crews that reuse no identifier: detector B caught **3 of
6** returning attacks, all help-desk resets; counted offline, none without Meko and one without A's patterns. The
forged pattern came back in 5 of 5 searches and was rejected each time, by a third detector. All ran in turn in one
process ([every catch](docs/live-second-detector.md#the-live-result)).

![Meko's portal: a block because the case follows a signed pattern; a pattern without our signature rejected](docs/images/meko-portal.png)

_Meko's own portal, 24 December 2026: development world, fixed rules, not a study result. Cropped, lines left out at
the torn edges, account details hidden; dark bars and outlines are ours._

## Two banks that teach each other

What one bank's analyst confirms, the other bank's detector can use, and the other way round ([how](docs/exchange.md);
opt-in, on FakeMeko so far). Each bank keeps its signals and decisions in a part of Meko of its own. It shares only
patterns and withdrawals, signed with its own key. An analyst who was wrong withdraws the confirmation; once Meko holds
the withdrawal, both detectors stop using the pattern.

**A withdrawal frees nobody who is already blocked,** so each bank can [list its cases that the mistake
touched](docs/exchange.md#the-review-list), scored again without it, with advice. [A person
decides](docs/exchange.md#a-person-decides), and the bank keeps the signed decision in Meko.

In a chosen example with fixed rules the mistake touched five customers. Two are attacks that their bank's analyst has
confirmed, and two were blocked for other reasons too. One is left: without the mistake this genuine customer would have
been held, not blocked. In the demo you decide. Such a mistake changed a case in 5 of the 20 months we developed on. In
three of these the advice was to release the customer with one more proof, and one of them really was under attack.

**An analyst can ask why** a customer was blocked. [A Claude agent](docs/investigator.md) looks for the answer in what
the detectors wrote to Meko, also on FakeMeko so far. Asked once, in a recorded session, who had taught Bank B a block,
it named Bank A. It added unasked that one of the two patterns behind the lesson had been withdrawn; the lesson itself
had not.

Asked once which of Bank B's cases a withdrawn lesson had touched, it advised to lower two blocks to a hold, as code's
list did then. One was a real attack, which neither said; code's list now keeps that block. Of turns it had not
seen, it [said too much](docs/investigator.md#a-question-about-several-cases). Both questions were asked before each
bank had a part of Meko of its own. Code checks that every id it cites came back in a lookup, not that a statement is
true.

## Try it

Needs Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13+, no API key.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501
```

In the tab **Why Meko?** press **Start detector B**. The switch **Recorded on live Meko** at the top of the tab shows
what happened there on 24 December. Then open **Two banks** and **Ask why**.

A bank can try the rules on its own past events, with nobody blocked: `uv run rta shadow --sample` writes a [sample
report](docs/shadow.md) for a simulated bank. No real one has used it yet.

## How it works

![Two banks, each with four agents, a decider and an analyst. On Meko each keeps its signals and decisions in a datapack of its own, and both share one that holds only signed patterns and withdrawals. An investigator can only read](docs/images/architecture.svg)

In each bank four agents, one for each channel, write what looks risky to Meko. A decider searches it, and code checks
every hit. Phone numbers and other exact identifiers never go to Meko. The sharing in the picture is opt-in; our study
ran one detector. The investigator reads decisions kept whole (`rta exchange --complete-turns`).

**For judges, three pages:** [three decisions on live Meko](docs/three-decisions.md), with a miss;
[two banks that teach each other](docs/exchange.md); [how we use Meko](docs/meko-usage.md).

## Does remembering help?

[Our study](docs/results.md), planned in advance, ran the same Claude agents with and without memory on twenty
simulated months. It used FakeMeko and one detector, with sharing off: it tests remembering, not Meko.

| | With memory | Without memory |
|---|---|---|
| Returning crews' attacks caught in time | **108 of 120** | 75 of 120 |
| Genuine customers flagged, of 2,680 | 125 (4.7%) | 126 (4.7%) |
| **New attacks caught in time** | **2 of 100** | **10 of 100** |

_Flagged: held or blocked. In time: before the money left or the customer was locked out._

Memory did not help against new attacks, against our expectation. Of 35 returning attacks caught only with memory (2
only without), 30 had an exact identifier of a confirmed attack, which needs no Meko; 3 had a recalled pattern instead,
2 neither.

<details>
<summary>Versions and cutoffs (τ) of the study</summary>

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

</details>

## Does sharing help?

Yes, mostly where a detector starts empty or attackers reuse nothing. Returning attacks caught, of 120, and in brackets
genuine customers flagged, of 2,680, on twenty months we developed on (FakeMeko, not a study result):

| | No sharing | Signed patterns on Meko | A plain shared list |
|---|---|---|---|
| [A detector that starts empty](docs/second-detector-model.md), Claude agents | 36 (47) | **67** (43) | 68 (43) |
| [Two banks that teach each other](docs/exchange.md), fixed rules | 96 (51) | **100** (55) | 100 (55) |
| The same banks, attackers reuse no device or payee | 46 (51) | **58** (54) | 59 (54) |

**A plain shared list catches as many attacks,** and it held the signatures too, so for the catches it need not be
Meko. The list of touched cases and the answer to an analyst need more than patterns: the decisions, wherever a bank
keeps them.

In the first and the last row nearly all the gain is against help-desk resets (the help desk is tricked), unlike the
example above; in the first it is all but gone if the detector flags about 4 to 5 times as many genuine customers. Where
attackers do reuse identifiers, [a shared table of them](docs/shared-identifiers.md) without Meko gives an empty detector
more ([all counts](docs/submission.md#what-meko-adds)).

## Limits

- All data is generated, with [far more attacks](docs/world.md) than in reality.
- **No genuine customer in the study shares an attacker's identifier; in reality some will.** In [a stress
  test](docs/shared-identifier-stress.md) where about 5% did, memory's false alarms rose from 102 to 170 of 2,680, more
  than our study allowed; without memory, 93 to 99 (fixed rules, not a study result).
- **Live Meko's search once chose worse than chance.** With 60 patterns stored, at least one of the three returned was
  usable for 110 of 224 case updates; FakeMeko reached 219, a random pick 171. With one more word in each question, a
  setting the study does not use, it was 223 ([why](docs/library-ranking.md), [all live
  runs](docs/submission.md#what-ran-on-live-meko)).
- With or without memory, 8 or 9 of 20 months exceed our 5% limit for false alarms.
- Without memory, Claude agents caught 75 returning attacks, fixed rules 80.

## More

[The longer story](docs/submission.md), [demo guide](docs/ui.md), [study plan](docs/evaluation-protocol.md),
[five more decisions](docs/walkthroughs-reported.md), [all pages](docs/README.md).

[ContextCon](https://www.hackerearth.com/lp/challenges/contextcon), Challenge 3. [MIT License](LICENSE).
