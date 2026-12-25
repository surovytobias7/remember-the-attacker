# Two detectors that teach each other

**Opt-in, and off in every arm.** It is tested on FakeMeko, the project's stand-in for Meko, never on live Meko.

With the [shared patterns](shared-memory.md) detector A teaches a detector B that starts empty. Both hold one key, and a
wrong confirmation cannot be taken back. This mode answers three questions that a bank would ask:

1. **Who said so?** Every detector has its own key pair.
2. **What did it build on?** A pattern names the patterns it was derived from.
3. **What if the analyst was wrong?** The signer withdraws the pattern, and every detector stops using it.

No score, rule or weight is new.

## How it works

**Signatures.** When an analyst confirms an attack, the detector writes the attack's steps to Meko, signed with its
private key (Ed25519). The public keys that it trusts, and their names in the trace, are its own configuration, never
read from Meko: anybody who can write to the account could put a key there.

**Lineage.** B catches an attack with a pattern of A, and B's analyst confirms it. B then signs a pattern of its own
that names A's as its parent: signer, run, number and a hash of the content. B's pattern stands on B's own confirmation,
so it stays valid when A withdraws the parent. The trace then says so.

**Withdrawal.** A signed statement names the pattern by its hash and says when and why. There are two fixed reasons
(genuine customer, wrong events), because free text could name a customer. The statement goes into the patterns
datapack. A search returns only three memories, so a detector lists the whole datapack (`memory_get_all`) before
anything recalled can count, and looks past up to 20 withdrawn patterns, copies and statements in a search. An open case
loses the pattern at its next event: the agents look at it again without the pattern. The signer also forgets the exact
identifiers of that confirmation.

If Meko does not take the statement, the signer stops using the pattern all the same, names it in its summary and sends
the statement again before its next listing (after a used-up quota: restart it and withdraw again). Until then the
pattern counts for the others.

**What the trace shows.** For each recalled pattern: its signer, its confirmation, its parents and what became of them,
and who withdrew it, when and why. The decision turn on Meko holds the same for each pattern that counted. A pattern
holds no device, payee, phone number, customer or event.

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

- **Somebody deletes or overwrites the withdrawal.** For a detector that starts later, the pattern then counts.
- **Somebody fills the datapack.** The listing gets slow and uses up the quota, which switches the patterns off. More
  than 20 copies of a withdrawn pattern can also fill a search.
- **The time until it is seen.** A customer who was blocked before that has to be released by a person.
- **A trusted detector that lies.** Its patterns count until its public key is taken out of the configuration.
- **The cost.** About one listing for each case update: one memory search for each 100 memories, or two when there are
  more than 100.

## Turning it on

Give `exchange_memory` of [`exchange_detector.py`](../rta/detect/exchange_detector.py) to its `ExchangePipeline`; the
plain pipeline takes no withdrawals. Each detector needs its private key in `RTA_EXCHANGE_KEY` and the public keys it
trusts, its own among them, in `RTA_EXCHANGE_TRUST`, as `bank-a=<public key>,bank-b=<public key>`. To make a pair,
private key first:

```sh
uv run python -c "from rta.detect.exchange import new_key; k, p = new_key(); print(k.hex(), p)"
```

A restarted detector needs a new run id. It can withdraw a pattern of an earlier run once a search has returned it. If
it gets the same confirmation again, it signs again: withdraw both.
