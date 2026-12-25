# Two banks that teach each other

**Opt-in, and off in every arm.** It is tested on FakeMeko, the project's stand-in for Meko. On live Meko it
<!-- live-status -->has not run<!-- /live-status -->.

With the [shared patterns](shared-memory.md) detector A teaches a detector B that starts empty. Both hold one key, and a
wrong confirmation cannot be taken back. This mode answers three questions that a bank would ask:

1. **Who said so?** Every detector has its own key pair.
2. **What did it build on?** A pattern names the patterns it was derived from.
3. **What if the analyst was wrong?** The signer withdraws the pattern, and every detector stops using it.

No score, rule or weight is new. It helps where the attackers reuse no device or payee, and hardly otherwise; a plain
list that both can read catches as many ([the count](#does-it-help)).

To see it on one world, each detector in a process of its own (a few seconds, offline):

```sh
uv run rta exchange
```

## How it works

**Signatures.** When an analyst confirms an attack, the detector writes the attack's steps to Meko, signed with its
private key (Ed25519). The public keys that it trusts, and their names in the trace, are its own configuration, never
read from Meko: anybody who can write to the account could put a key there.

**Lineage.** B catches an attack with a pattern of A, and B's analyst confirms it. B then signs a pattern of its own
that names A's as its parent: signer, run, number and a hash of the content. B's pattern stands on B's own confirmation,
so it stays valid when A withdraws the parent. The trace then says so.

**Withdrawal.** A signed statement names the pattern by its hash and says when and why. There are two fixed reasons
(genuine customer, wrong events), because free text could name a customer. The statement goes into the shared
datapack. A search returns only three memories, so a detector lists the whole datapack (`memory_get_all`) before
anything recalled can count, and looks past up to 20 withdrawn patterns, copies, statements and patterns of an unknown
signer in a search. An open case loses the pattern at its next event: the agents look at it again without the pattern.
The signer also forgets the exact identifiers of that confirmation.

If Meko does not take the statement, the signer stops using the pattern all the same, names it in its summary and sends
the statement again before its next listing (after a used-up quota: restart it and withdraw again). Until then the
pattern counts for the others.

**What the trace shows.** For each recalled pattern: its signer, its confirmation, its parents and what became of them,
and who withdrew it, when and why. The decision turn on Meko holds the same for each pattern that counted. A pattern
holds no device, payee, phone number, customer or event.

## What each bank can read

| Datapack in Meko | What is in it | Who opens it |
|---|---|---|
| Bank A's own | its signals, decision turns and case files, and what its analyst decides | Bank A |
| shared | the signed patterns and withdrawals, and whatever somebody plants there | both banks |
| Bank B's own | as Bank A's | Bank B |

No program of one bank gets the address of the other's own datapack. A [test](../tests/test_exchange_packs.py) looks at
every call of the detectors, the review list and the person's decision. A signed pattern still shows the other bank an
attack's steps, when they were confirmed, and whose detector says so. The [investigator](investigator.md) reads as
somebody of Bank B, so only Bank B's own datapack and the shared one. Its recorded sessions of questions 4 and 5 were
asked before, when both banks used the same two datapacks.

## The whole decision in Meko

Opt-in. Each detector then keeps its whole decision in Meko, [as the live
showcase does](live-showcase.md#the-decision-turn): a complete decision turn and a case file. The turn also says who
taught the detector:

- for each pattern that counted: the signer and their public key, the hash of the signed content, and the parents;
- each withdrawn pattern that a search brought back, and each withdrawal of one named here: by whom, when and why;
- what the case lost when a pattern was withdrawn, with the score before and after.

This tells the story and then prints the decision of its third point, read back from Meko:

```sh
uv run rta exchange --complete-turns
```

It changes no decision. A turn is not signed, so it is a note of what code saw. The proof is the pattern's signature.

## The review list

A withdrawal stops a pattern, but whoever it blocked stays blocked until a person acts. This lists them:

```sh
uv run rta exchange --review
```

Each bank reads its complete decision turns from its own datapack and finds every case in which the withdrawn pattern
counted, by its hash. The detector's own code scores these decisions again without it. Then a fixed rule advises. What the
bank's own analyst has confirmed as an attack stays: the bank knows that itself and does not read it from Meko. Else the
two actions decide: release (with or without one more proof), lower to a hold, keep because other reasons are enough, or
look again. A turn names no customer: each bank finds its own in its case list.

**In world 101 the mistake touched five customers.** Three were blocked without it, too. Two would be holds without it.
One of them stays blocked, C0086: Bank B's analyst confirmed that attack a day after the block. So one is left, the
genuine customer C0020: "lower to a hold". A pattern derived from the mistake counted for five more customers: three
confirmed attacks, and two for a look.

**This example is chosen.** In 5 of the 20 development worlds, the same in both kinds, such a mistake changed what a case
comes to: 6 of the 17 cases that it touched, 4 of them of genuine customers (`--review --count`,
[numbers](results/exchange-review.json)). The list advises to change 5 of the 6. The fifth (C0150, world 107) was
really attacked, but no analyst had confirmed it, so the list advises to release the customer and ask for one more proof.

**What it cannot say.** The score is that of a replay without the mistake in 63 of 66 decisions. In the others the search
would have found another pattern, or no case would have been open. No detector's turn is signed: a forged one can make the
advice wrong. A case in which only a derived pattern counted is missing if that came from the mistake over one that only the
other bank used: 3 such cases in 2 of the 40 worlds.

## A person decides

The list only advises. `uv run rta exchange --review --decide release` (or `advice`, or `keep`) lets a person finish it:
in world 101 the analyst of Bank B decides about C0020, whom the wrong pattern had blocked. The bank keeps the decision in
Meko (here FakeMeko) as a turn of its own, signed with the bank's key, not the person's. It says which case and decisions,
the withdrawn pattern by its hash, the advice, what was decided, why in a fixed word, and when. It names no customer. The
command reads it back and prints the case's whole life: who taught the detector, whom it blocked, who withdrew the
pattern, who decided what.

**What counts.** Code checks the signature and that the case is on the bank's own case list. An unsigned, changed or
foreign one and a copy are named and do not count. If the bank decides again, the later one counts.

**What it does not do.** It changes no score and no later decision of a detector, and no bank system carries it out here.
In the replay C0020's next events, from 12 November, are allowed anyway: the decision is about the stopped one. A person
can also release an attacker. We chose C0020 because the customer is genuine, which is the evaluator's view. With
`--world 113` or `114` the rule itself advises to release a genuine customer, with one more proof.

## The live run

The story can run on live Meko once, up to the attack that it is about. Each bank's detector is an operating-system
process with a key, a run id and a connection to Meko of its own. They share the Meko account and one datapack. Each has
another of its own, so the run makes three. One works while the other waits, because every event has its place in time.
The run also measures how long after its write a pattern and the withdrawal show up in a listing and in a search.

After each write, also the other bank's, a detector waits 14 seconds before it reads, as in every live run of the
project. If the listing is still late, the withdrawn pattern counts until a listing holds the withdrawal.

**What was run before.** Tests run the story on a FakeMeko that is slow, lists late, has no quota left or fails in the
middle, and they end the detectors' processes. There the detectors reach FakeMeko through the parent process. [Another
test](../tests/test_exchange_local.py) takes the live run's own path up to an early event: live settings, and each
bank's process with connections of its own over HTTP, to an MCP server on the same machine with FakeMeko in it. On 25
December 2026 the whole story went over that server three times, started by hand: twice when both banks still used the
same two datapacks, without the 14-second waits and with them, in 23 minutes; and once in today's layout, without them.
All three were complete, with the calls and the block of their dry run.

**The runbook.** It needs the owner's yes.

1. The dry run on FakeMeko. It prints the most calls of each quota bucket, and whether January holds them beside the
   live replication:

   ```sh
   uv run rta exchange --memory live
   ```

2. Count the datapacks that the Meko portal lists. Ask what would refuse the run now; this calls nothing:

   ```sh
   RTA_MEKO_MODE=live uv run rta exchange --memory live --check --datapacks <N>
   ```

3. Start it, about 35 minutes. Give it a service of its own: it must outlive the shell.

   ```sh
   RTA_MEKO_MODE=live uv run rta exchange --memory live --live-confirm --datapacks <N>
   ```

4. **If it fails**, it is not repeated. Its `live.json` says `failed` and why, and files that end with
   `.partial.jsonl` hold what the detectors had decided. Another start needs a reason: `--again "<why>"`. If the
   run's own process is killed, no `live.json` is written: the folder has only the `.partial.jsonl` files.
5. **When it is complete**, write the result below from the run's folder, read it, and open a pull request:

   ```sh
   uv run rta exchange --publish data/generated/exchange/<run>
   ```

A complete run is never run again, also not for a better number. Afterwards the investigator can be asked [who taught
Bank B](investigator.md#on-live-meko).

<!-- live-result: `rta exchange --publish` writes this section, never by hand -->

**Never run:** any of this against Meko itself. No test shows how Meko ranks these memories, how late it lists them and
how it answers two banks' processes.

<!-- /live-result -->

## Does it help?

**Where the attackers reuse no device or payee, yes. Otherwise hardly.** Two banks split the customers of 20 development
worlds, each world in two kinds. Rules agents, FakeMeko, cutoff 72. Exploratory, not a result of the study. The
[rule](#the-rule-of-the-count) was written before the count.

Returning attackers caught before the harm, of 120, and genuine customers flagged, of 2,680:

| | Normal worlds: caught | Genuine flagged | No reuse: caught | Genuine flagged |
|---|---|---|---|---|
| each detector alone | 96 | 51 | 46 | 51 |
| one way, A to B | 99 | 53 | 53 | 53 |
| one way, B to A | 97 | 53 | 51 | 52 |
| **exchange** | **100** | **55** | **58** | **54** |
| a plain list for Meko | 100 | 55 | 59 | 54 |
| one detector for both banks | 111 | 84 | 59 | 83 |
| exchange with a wrong confirmation | 101 | 57 | 59 | 56 |
| the same, withdrawn and planted again | 100 | 55 | 58 | 54 |

**What counts against the idea**, by the rule:

- **It flags more genuine customers** than the detectors alone: 55 against 51, and 54 against 51.
- **It is mostly one attack.** Of the 16 attacks that only the exchange catches, 13 are the help-desk reset (playbook
  A5): 2 of 4 in the normal worlds and 11 of 12 in the others.
- **It need not be Meko.** With a plain list that both can read it is as many catches in the normal worlds and one more in
  the others. What helps is *a* shared store.
- **One detector for both banks catches more**, 111 and 59. It also flags 84 and 83 genuine customers, and it needs both
  banks' customers in one place.

**The withdrawal does what it should.** 37 of the 40 worlds have a wrong confirmation, and 36 go on after its
withdrawal. After the time of its withdrawal 25 genuine customers are flagged in each kind if it stands, and 22 if it is
withdrawn, as many as without the mistake. No case update counts the pattern any more, also not the planted copy; if it
stands, 89 and 100 do.

**What was changed after the first count.** A search returns three memories. In the first count, patterns that could not
count took places among them: withdrawn ones and their copies, and in the one-way rows the patterns of the bank that is
not trusted there. They hid good patterns. Now a search looks past both, and everything was counted again. In the worlds
without reuse one way went from 50 to 51 and from 46 to 49, and the row "withdrawn" from 46 to 58; in the normal worlds
"withdrawn" went from 97 to 99. No other number of the table changed.

**What changed with a datapack for each bank.** Until then both banks wrote to the same two datapacks. A search for
signals returns the few best, and signals of the other bank, which can never count, took places among them. With a
datapack of its own a bank finds more of its own signals. In the row "exchange" 111 of 62,515 scores went up and none went
down: one more attack is caught (normal worlds, 99 before), and one more genuine customer is flagged in each kind (54 and
53 before). One way went from 97 to 99 and from 96 to 97, and without reuse from 51 to 53 and from 49 to 51. That the new
layout stays whatever the numbers say was [written down before the
count](protocol-changes/2026-12-25-t3-own-datapacks.md).

**The example** that `rta exchange` tells is the one of the rule below: world 101, W2-03. (In the first count it was
world 100, W2-06. That detector catches the attack alone too, and missed it one way only because of the hidden
patterns.) Only 4 attacks fit, all in the worlds without reuse, and the detector misses all 4 alone. In none of
these 4 did the other bank stop its own attack with the first bank's pattern: the pattern counted later in that case, or
at the harm itself. The told example also rests partly on the mistake: the withdrawn pattern is one of the two parents
of the pattern that stops the attack.

To count again, about a minute on three processor cores: `uv run rta exchange --count`. All numbers are in
[`exchange.json`](results/exchange.json).

## What is rejected

| `rejected` in the trace | What it means |
|---|---|
| `unsigned` | It says it is a pattern, but has no signature or names no signer. |
| `unknown_signer` | Signed with a key that this detector does not trust, or no longer trusts. |
| `bad_signature` | Changed after it was signed, or signed by somebody else than it says. |
| `other_datapack` | A genuine pattern, copied here from another datapack. |
| `text_changed` | The memory's text is not the one that was signed. |
| `withdrawn` | Its signer took it back. That goes for every copy, also one that is planted again. |
| `withdrawals_unread` | The list of withdrawals could not be read, so nothing recalled counts now. |
| `malformed: …`, `too_few_steps`, `not_a_pattern` | As for the [shared patterns](shared-memory.md#what-is-rejected). |

A withdrawal is checked as strictly. Only the pattern's own signer can make one.

A parent that was never read is shown as `not_seen`. The pattern still counts, or deleting one parent would switch off
everything learned from it.

These are tests, on [single memories](../tests/test_exchange.py) and [whole
detectors](../tests/test_exchange_detector.py). A genuine customer's steps with a valid signature get the customer
flagged. Withdrawn, planted again, or signed by a detector that is no longer trusted, they change no decision.

## When the list cannot be read

**The detector decides as without the patterns** until it can. It may miss an attack, but blocks nobody on a pattern
that may have been withdrawn.

## What this does not cover

- **Two Meko accounts.** Here one account holds all three datapacks, so what keeps the banks apart is which address each
  program gets, not an access right. Real banks would have an account each, and one would [invite the
  other](https://docs.mekodata.ai/use-meko/datapacks/#share-a-datapack) to the shared datapack only. As we read Meko's
  documentation, a member finds another member's memory only [after it was
  promoted](https://docs.mekodata.ai/concepts/memory/), so the exchange would have to change for that. We have not tried
  it.
- **Somebody deletes or overwrites the withdrawal.** For a detector that starts later, the pattern then counts.
- **Somebody fills the datapack.** The listing gets slow and uses up the quota, which switches the patterns off. More
  than 20 copies of a withdrawn pattern, or three unsigned memories, can also fill a search.
- **The time until it is seen.** A customer who was blocked before that has to be released by a person. The [review
  list](#the-review-list) says whom to look at.
- **A trusted detector that lies.** Its patterns count until its public key is taken out of the configuration.
- **The cost.** About one listing for each case update: one memory search for each 100 memories, or two when there are
  more than 100.

## The rule of the count

Written and committed on 25 December 2026, before the code of the count existed and before anything was counted.

**The worlds** are those of the [second detector's count](second-detector.md#the-rule): development worlds 100 to 119,
each normal and without reused identifiers, up to the first second of wave 3. Rules agents, cutoff 72, FakeMeko. No
world is left out.

**The two detectors.** Customers with an odd number belong to bank A, those with an even number to bank B. Each detector
sees the events of its own customers only. Both start on day 0 and run on the world's clock: every event, confirmation
and withdrawal happens in the order of time, and what one writes the other can find at once.

**The analysts.** Each bank has its own.

- A wave-1 attack is confirmed exactly as in the study, to the bank whose customer it hit.
- A wave-2 attack is confirmed 24 hours after its last event, the delay of the study's feed, if its detector had by then
  flagged at least one of its events (a score of 72 or more). An attack that the detector did not flag is never
  confirmed. This holds in every row, for the detector as it runs in that row.

**The wrong confirmation.** One per world, chosen from the row "exchange" without it: of the genuine customers (never a
victim), in the order of their first flagged event, the first one whose case then goes on to have at least four steps
over three channels. Their analyst confirms the events of these steps as an attack 24 hours after the last of them, and
withdraws that 72 hours later. In the same second somebody plants a kept copy of the pattern again. A world without such
a customer has no wrong confirmation, and a world that ends before the withdrawal is counted as it is.

**The rows.** In all of them a detector also learns from its own analyst.

| Row | What it is |
|---|---|
| alone | Each detector has a Meko of its own. |
| one way, A to B | Both use one Meko, but only B takes the other's patterns, as in the existing mode. |
| one way, B to A | The other way round. |
| **exchange** | Both take each other's patterns. |
| a plain list | As the exchange, with a list that both can read in place of Meko. It returns everything. |
| one detector | One detector for the customers of both banks. |
| wrong confirmation | The exchange with the wrong confirmation, never withdrawn. |
| withdrawn | The same, withdrawn and planted again. |

**What is counted.** Wave-2 attacks caught before the harm, of 120 per kind, and beside them genuine customers flagged,
of 2,680, both over the whole replay and defined as in the second detector's count. The catches by bank and by playbook,
and the evidence at the first flag. For the wrong confirmation also the genuine customers flagged after the moment of
the withdrawal.

**What would count against the idea**, and is then said at the top of the result:

1. The exchange catches no more than the detectors alone, or no more than the better one way, in one of the two kinds.
2. It flags more genuine customers than the detectors alone. The number stands beside the catches in any case.
3. More than three quarters of the attacks that only the exchange catches, and not the detectors alone, are one
   playbook.
4. The plain list catches as many. Then any shared store would do.
5. One detector for all customers catches more. Then the exchange does not make up for the split.
6. After the withdrawal more genuine customers are flagged than if nobody had confirmed anything wrongly.
7. No attack fits the example below.

**The example** for the demo is an attack that one detector catches in the row "exchange" with a pattern of the other
bank counting at its first flag, where that pattern is derived from a pattern of the detector's own bank, and which the
detector does not catch when the other bank teaches it nothing (the one-way row in which it only gives). The first one
is taken: normal worlds before the others, then by seed, then by time, among the worlds that have a wrong confirmation
withdrawn before the end. If none fits, the page says so, and the example is the first attack that fits without the
condition that the pattern is derived.

**What was known before.** The [second detector's results](second-detector.md#the-result) on the same worlds: there the
signed patterns brought 22 and 30 more catches, nearly all of one playbook, and a plain list as many. The tests of this
mode replay worlds 100 and 105 without splitting the customers. No split world had been run.

## Turning it on

Give `exchange_memory` of [`exchange_detector.py`](../rta/detect/exchange_detector.py) to its `ExchangePipeline`; the
plain pipeline takes no withdrawals. Each detector needs its private key in `RTA_EXCHANGE_KEY` and the public keys it
trusts, its own among them, in `RTA_EXCHANGE_TRUST`, as `bank-a=<public key>,bank-b=<public key>`. To make a pair,
private key first:

```sh
uv run python -c "from rta.detect.exchange import new_key; k, p = new_key(); print(k.hex(), p)"
```

A restarted detector needs a new run id. It can withdraw a pattern of an earlier run once a search has returned it.
Until then the withdrawal waits, and then the pattern never counts. If it gets the same confirmation again, it signs
again: withdraw both.
