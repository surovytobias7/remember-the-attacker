# Remember the Attacker

<!-- VIDEO LINK GOES HERE -->

Criminals take over a customer's bank account and move the money out. A week or two later the same crew tries
another customer. A detector without memory starts from zero. Ours keeps confirmed attacks on
[Meko](https://docs.mekodata.ai/), a shared memory for AI agents. With an opt-in mode, even a detector that never
saw the first attack can recognise a later one.

The bank is simulated. Except under "On live Meko", everything here ran on **FakeMeko**, our local stand-in for
Meko.

## One attack, two detectors

1. **Detector A learns.** An analyst confirms three attacks. A writes the steps of each to Meko, signed: a
   *pattern*. It names no device, payee, phone number or customer.
2. **A goes off, detector B starts empty.** They share only Meko and the signing key.
3. **A crew comes back** with a new device and payee. B finds A's pattern on Meko, checks the signature and
   compares the steps. Four of six match: B blocks the attack 13 minutes before the money leaves.
4. **Somebody plants a forged pattern** to get a genuine customer blocked. It is not signed, so B rejects it.

**Without Meko, B never holds or blocks this attack.** Its score reaches 71 and needs 72. It asks for more proof
five times; whether that would stop the attacker, we do not count.

![The demo's second tab: without Meko, detector B never flags the attack; with A's signed pattern it blocks it](docs/images/ui-second-detector.png)

_One chosen example, not a result; the agents follow fixed rules. [Sharing patterns](docs/shared-memory.md) is off
in our study. It ran on live Meko once, in another
month: [see below](#on-live-meko)._

## Try it

You need Git and [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13+, but no API key.

```sh
git clone https://github.com/surovytobias7/remember-the-attacker.git
cd remember-the-attacker
uv run --extra ui rta demo      # opens http://127.0.0.1:8501; Ctrl+C stops it
```

The first run downloads the packages and, if missing, Python 3.13. Open the tab **Why Meko? A second detector** and
press **Start detector B**.

## How it works

![Four agents write signals to Meko; a decider searches it, and code checks every hit](docs/images/architecture.svg)

Four agents watch logins, devices, transactions and support calls, and write notes on what looks risky to Meko. For
each suspicious case a decider searches Meko, and code checks every hit. Exact identifiers, such as phone numbers,
never go to Meko: code compares them. Every decision cites its evidence.

**For judges:** [five traced decisions](docs/walkthroughs-reported.md) (one a miss),
[how we use Meko](docs/meko-usage.md), [the longer story](docs/submission.md).

## Does remembering help?

[Our study](docs/results.md), planned in advance, ran the same Claude agents with and without memory on twenty
simulated months. Meko's standard quota does not cover it, so it used FakeMeko. One detector saw every event, so
this tests remembering, not Meko. *Flagged* means held or blocked; *caught* means flagged before the money left or the
customer was locked out.

| The study | With memory | Without memory |
|---|---|---|
| Attacks by returning crews caught | **108 of 120** | 75 of 120 |
| Genuine customers flagged (false alarms) | 125 of 2,680 (4.7%) | 126 of 2,680 (4.7%) |
| **New attacks caught** | **2 of 100** | **10 of 100** |

Memory did not help against new attacks, though we had expected it to. A separate test, not a study result, covers
[crews that reuse no identifier](docs/no-reuse-model.md).

**What a bank could gain,** over the same twenty months. Neither row is a test. We chose the first one after seeing
the results, and its cutoffs are read off these same months. Of the three limits we counted, 1% shows the widest gap:
at 2% the row would read 104, 50 and 61, and at 5% 108, 75 and 80.

| | With memory | Without memory | Fixed rules, no agents |
|---|---|---|---|
| Attacks by returning crews caught if [at most 1% of genuine customers](docs/results.md#at-stricter-cutoffs-exploratory-no-test) may be flagged | **96 of 120** | 27 of 120 | 44 of 120 |
| [Money sent after the first flag](docs/results.md#descriptive-results-no-test), of €1.36 million sent to attackers | **€795,000** | €662,000 | €711,000 |

The second row counts all attacks, first, returning and new, at the study's cutoffs, where the agents flag 4.7% of
genuine customers and the rules 3.7%. It is what holds could have stopped; a replay stops nothing. In a real bank the
gap may be smaller: genuine customers [can share](docs/world.md#oracle-check) a payee account, a device or a network
address with an attacker. Here they share none with a remembered attacker.

<details>
<summary>Test and versions</summary>

Returning crews: +27.5 percentage points, p = 0.000015. New attacks: no confirmed difference. Variant C has memory, A
none ([all variants](docs/submission.md#the-arms-what-is-compared)); τ is the score from which each flags in the study.
The bank table's row with at most 1% flagged uses others: 97 with memory, 94 without, 83 for the fixed rules.

Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89.

</details>

![The same attack, one detector: never flagged without memory, blocked with it](docs/images/demo.gif)

_Development world 105, fixed rules, FakeMeko; chosen to show recall, not a result. Of the attacks by
returning crews, the study caught 35 only with memory and 2 only without. Of the 35, 30 had an exact identifier of a
confirmed attack, which needs no Meko; 3 had a recalled pattern instead, 2 neither._

## Does sharing help?

On twenty other simulated months, [a second detector with Claude agents](docs/second-detector-model.md) started empty:

| The second detector | Returning attacks caught, of 120 | Genuine customers flagged, of 2,680 |
|---|---|---|
| **with A's signed patterns from Meko** | **67** | 43 |
| with Meko, but without taking A's patterns | 34 | 38 |
| without Meko | 36 | 47 |

With Meko the detector flags from a score of 89, without it from 88, as in our study; at 89 the detector without Meko
would catch 30 and flag 36 genuine customers ([every cutoff](docs/second-detector-model.md)). A detector that never
stopped caught 110 and flagged 61: it saw the earlier attacks itself, with their exact identifiers. With fixed rules
the three rows are [71, 49 and 41 caught](docs/second-detector.md), and 42, 40 and 38 flagged.

Nearly all that A's patterns add is against one kind of attack: the help desk is talked into a reset (the attack above
is of another kind). Any shared list would do as well. With Claude agents, if the score needed is lowered to 80 or 72,
far more genuine customers are flagged and the patterns add one attack or none. (FakeMeko, months we developed on;
**not a study result**.)

**Exact identifiers can be shared too, without going to Meko.** A signs and hashes them into a PostgreSQL table. With
fixed rules, Meko and the table together, the second detector catches [105 of 120](docs/shared-identifiers.md)
returning attacks and still flags 42 of 2,680 genuine customers. The table alone gives 97 caught. Where crews reuse no
identifier the table gives nothing, and all 57 catches come with Meko. (Same months, FakeMeko, a local PostgreSQL;
**not a study result**.)

## On live Meko

**Two detectors, one Meko** (24 December 2026, fixed rules, one development month whose crews reuse no device,
payee or number). Detector B started empty and shared only Meko and a key with A. It caught **3 of 6** returning
attacks, all three a help-desk reset, as on FakeMeko. Counted offline, it catches none without Meko and one without
A's signed patterns. A forged pattern, tried on a third detector, came back in 5 of 5
searches and was rejected each time
([every catch](docs/live-second-detector.md#the-live-result)).

**A demonstration the same day**, another development month with fixed rules: a case file for each of its 233 decisions,
six playbooks and three pattern cards were stored on Meko
([what it stored, and what is incomplete](docs/live-showcase.md#the-live-result)).

**With many patterns stored, live Meko chose badly**, also on 24 December. In one run with 60 patterns (16 different
texts), one of the three it returned was usable for 110 of 224 case updates. On FakeMeko it was 219, and three picked at
random would do for 171 ([the count](docs/pattern-library.md#the-live-result)). Our months hold three patterns each, so
none was left out.

**On 15-16 December** one detector with Claude agents ran on live Meko, on the two months where its cutoffs were
set ([details](docs/live-evidence.md)). None of these runs is a study result.

- **When a case changed and the agents were asked, 97.0% of actions were the same as on FakeMeko.** Over all events,
  most of which open no case, it is 99.5%. With the agents' answers held fixed, live Meko changes no action.
- **Recalled memories decided little.** Without their points in the score, one action in 446 case updates (new
  attacks left out) changes, and that one was a mistake: a genuine customer blocked. What they add through the agents' answers is not counted.
- **Live Meko almost always left out other cases' notes that hold every word of the question.** It returned one for 1 of 89 such
  questions, FakeMeko for 98 of 98. [A live test with made-up notes](docs/search-probe.md) showed a cause: a note with
  every word got about half its score (3 of 3 questions). One extra word in the question put it first again.

## Limits

- One generator made all the data, with [far more attacks](docs/world.md) than a real bank has.
- **A remembered device, payee or address can also be a genuine customer's.** Here none shares one with a remembered
  attacker; in a real bank [they can](docs/world.md#oracle-check). In [a stress test](docs/shared-identifier-stress.md)
  we let about 5% of them do so, once each. Memory then flagged 170 of 2,680 genuine customers instead of 102, and
  still caught 110 of 120 attacks by returning crews. Without memory the flags went from 93 to 99, with 80 caught: 71
  fewer false alarms, a wider gap than our study allows. An option that
  [asks for proof instead of blocking](docs/ask-on-exact-match.md) brings the 170 down to 124, but catches 107 and
  flags many attacks later, so it stays off. (Fixed rules, FakeMeko, months we developed on; **not a study result**.)
- The 4.7% is an average: 8 or 9 of the 20 study months exceed our 5% limit, with or without memory.
- Claude agents did not beat fixed rules: 75 against 80 attacks by returning crews caught,
  both without memory.

## More

[Demo guide](docs/ui.md), [the detector](docs/detection.md), [study plan](docs/evaluation-protocol.md),
[tests](docs/testing.md), [a check with your Meko key](docs/submission.md#with-a-meko-key), [settings](.env.example),
[all pages](docs/).

Built for [ContextCon](https://www.hackerearth.com/lp/challenges/contextcon), Challenge 3. [MIT License](LICENSE).
