# Two detectors that teach each other

**Opt-in, and off in every arm.** No arm of the study, no `rta run` and no saved replay uses it. It is tested on
FakeMeko, the project's stand-in for Meko, and has not run on live Meko.

With the [shared patterns](shared-memory.md) detector A teaches a detector B that starts empty. Both hold one key, so a
signature does not say who signed, and a wrong confirmation cannot be taken back. This second mode answers three
questions that a bank would ask:

1. **Who said so?** Every detector has its own key pair.
2. **What did it build on?** A pattern names the patterns it was derived from.
3. **What if the analyst was wrong?** The signer withdraws the pattern, and every detector stops using it.

How a case is compared with a pattern does not change. No score, rule or weight is new.

## How it works

**Signatures.** When an analyst confirms an attack, the detector writes the attack's steps to Meko and signs them with
its private key (Ed25519), which never leaves it. The public keys that a detector trusts, and their names in the trace,
are its own configuration, never read from Meko: anybody who can write to the account could put a key there.

**Lineage.** Suppose B catches an attack with a pattern of A, and B's analyst confirms it. B then signs a pattern of its
own that names A's as its parent: signer, run, number and a hash of the signed content. B's pattern stands on B's
own confirmation, so it stays valid when A withdraws the parent. The trace says that the parent is withdrawn.

**Withdrawal.** A signed statement names the pattern by its hash and says when and why. The reason is one of two fixed
ones (the customer was genuine, or the wrong events were confirmed), because free text could name a customer. The
statement goes into the patterns datapack. A search returns only three memories, so a detector lists the whole datapack
(`memory_get_all`) before anything recalled can count. An open case loses the pattern at its next event and is scored
again without it. The detector that withdraws also forgets the exact identifiers of that confirmation.

**What the trace shows.** For each recalled pattern: whose signature it has, which confirmation it comes from and when,
its parents and what became of them, and, if it is withdrawn, when, by whom and why. The decision turn on Meko holds
the same for each pattern that counted. A pattern holds no device, payee, phone number, customer or event.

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

A withdrawal is checked as strictly. Only the pattern's own signer can make one. It may arrive before its pattern.

A parent that this detector never read is shown as `not_seen`. The pattern still counts, or deleting one parent would
switch off everything learned from it.

These attacks are tests, on [single memories](../tests/test_exchange.py) and on [whole
detectors](../tests/test_exchange_detector.py). One gives a genuine customer's steps a valid signature: they get the
customer flagged. Withdrawn, planted again after that, or signed by a detector that is no longer trusted, they change
no decision.

## When the list cannot be read

**The detector decides as it would without the patterns** until it can. It may miss an attack, but it does not block a
customer on a pattern that may have been withdrawn.

## What this does not cover

- **Somebody deletes the withdrawal.** A detector that has read it remembers it. For one that starts later, the pattern
  counts.
- **The time until it is seen.** The list is read when a pattern could count. A customer who was blocked before that has
  to be released by a person.
- **A trusted detector that lies.** Its patterns count, and its lineage is believed, until its public key is taken out
  of the configuration.
- **Places in the search.** A withdrawn pattern still takes one of the three places until its memory is deleted.
- **The cost.** About one more call to Meko for each case update, counted as a memory search.

## Turning it on

The code is [`rta/detect/exchange.py`](../rta/detect/exchange.py) and
[`rta/detect/exchange_detector.py`](../rta/detect/exchange_detector.py). Each detector needs its private key in
`RTA_EXCHANGE_KEY` and the public keys it trusts, its own among them, in `RTA_EXCHANGE_TRUST`, as
`bank-a=<public key>,bank-b=<public key>`. To make a pair, private key first:

```sh
uv run python -c "from rta.detect.exchange import new_key; k, p = new_key(); print(k.hex(), p)"
```

A restarted detector needs a new run id.

## The rule of the count

Written and committed on 25 December 2026, before the code of the count existed and before anything was counted.

**The worlds** are those of the [second detector's count](second-detector.md#the-rule): development worlds 100 to 119, each
normal and without reused identifiers, up to the first second of wave 3. Rules agents, cutoff 72, FakeMeko. No world is
left out.

**The two detectors.** Customers with an odd number belong to bank A, those with an even number to bank B. Each detector
sees the events of its own customers only. Both start on day 0 and run on the world's clock: every event,
confirmation and withdrawal happens in the order of time, and what one writes the other can find at once.

**The analysts.** Each bank has its own.

- A wave-1 attack is confirmed exactly as in the study, to the bank whose customer it hit.
- A wave-2 attack is confirmed 24 hours after its last event, the delay of the study's feed, if its detector had by then
  flagged at least one of its events (a score of 72 or more). An attack that the detector did not flag is never
  confirmed. This holds in every row, for the detector as it runs in that row.

**The wrong confirmation.** One per world, chosen from the row "exchange" without it: of the genuine customers (never a
victim), in the order of their first flagged event, the first one whose case then goes on to have at least four steps over
three channels. Their analyst confirms the events of these steps as an attack 24 hours after the last of them, and
withdraws that 72 hours later. In the same second somebody plants a kept copy of the pattern again. A world without
such a customer has no wrong confirmation, and a world that ends before the withdrawal is counted as it is.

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

**What is counted.** Wave-2 attacks caught before the harm, of 120 per kind, and beside them genuine customers flagged, of
2,680, both over the whole replay and defined as in the second detector's count. The catches by bank and by playbook,
and the evidence at the first flag. For the wrong confirmation also the genuine customers flagged after the moment of the
withdrawal.

**What would count against the idea**, and is then said at the top of the result:

1. The exchange catches no more than the detectors alone, or no more than the better one way, in one of the two kinds.
2. It flags more genuine customers than the detectors alone. The number stands beside the catches in any case.
3. More than three quarters of the attacks that only the exchange catches, and not the detectors alone, are one playbook.
4. The plain list catches as many. Then any shared store would do.
5. One detector for all customers catches more. Then the exchange does not make up for the split.
6. After the withdrawal more genuine customers are flagged than if nobody had confirmed anything wrongly.
7. No attack fits the example below.

**The example** for the demo is an attack that one detector catches in the row "exchange" with a pattern of the other bank
counting at its first flag, where that pattern is derived from a pattern of the detector's own bank, and which the
detector does not catch when the other bank teaches it nothing (the one-way row in which it only gives). The first one is
taken: normal worlds before the others, then by seed, then by time, among the worlds that have a wrong confirmation
withdrawn before the end. If none fits, the page says so, and the example is the first attack that fits without the
condition that the pattern is derived.

**What was known before.** The [second detector's results](second-detector.md#the-result) on the same worlds: there the
signed patterns brought 22 and 30 more catches, nearly all of one playbook, and a plain list as many. The tests of this
mode replay worlds 100 and 105 without splitting the customers. No split world had been run.
