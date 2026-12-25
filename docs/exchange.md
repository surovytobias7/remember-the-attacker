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

Keys for a pair of your own: [turning it on](exchange-record.md#turning-it-on).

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

It was rehearsed on FakeMeko, also over a local MCP server, and has [a
runbook](exchange-record.md#before-the-live-run). It needs the owner's yes, and a complete run is never run again.
Afterwards the investigator can be asked [who taught Bank B](investigator.md#on-live-meko).

<!-- live-result: `rta exchange --publish` writes this section, never by hand -->

**Never run:** any of this against Meko itself. No test shows how Meko ranks these memories, how late it lists them and
how it answers two banks' processes.

<!-- /live-result -->

## Does it help?

**Where the attackers reuse no device or payee, yes. Otherwise hardly.** Two banks split the customers of 20 development
worlds, each world in two kinds. Rules agents, FakeMeko, cutoff 72. Exploratory, not a result of the study. The
[rule](exchange-record.md#the-rule-of-the-count) was written before the count.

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

**The example** that `rta exchange` tells, world 101, is chosen: only 4 attacks fit [the
rule](exchange-record.md#the-rule-of-the-count), all in the worlds without reuse. It also rests partly on the mistake: the
withdrawn pattern is one of the two parents of the pattern that stops the attack.

What was changed since the first count, and which numbers moved, is in [the
record](exchange-record.md#what-was-changed-since-the-first-count). To count again, about a minute on three processor
cores: `uv run rta exchange --count`. All numbers are in [`exchange.json`](results/exchange.json).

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
