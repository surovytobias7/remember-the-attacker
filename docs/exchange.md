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
