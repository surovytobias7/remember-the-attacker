# One memory for more than one detector

**Opt-in, and off in every arm.** No arm of the study, no `rta run` and no saved replay of the demo uses it. The
[count of a second detector](second-detector.md) and the demo's tab [Why Meko? A second
detector](ui.md#why-meko-a-second-detector) do. It ran on
live Meko once ([two detectors](live-second-detector.md#the-live-result)); everything else here is tested on FakeMeko.

When an analyst confirms an attack, the detector writes the attack's steps to Meko as a confirmed pattern. Until
now a pattern that came back from Meko counted only if the *same process* had learned it. So a restarted
detector, or a second one, got the patterns back and threw them all away.

With this mode a detector takes the pattern from the memory itself. It then checks the case against it as
before: the case must open like the pattern and follow at least four of its steps, over three channels, in their
order and at a similar pace. It may skip some. No score and no rule is new. For one detector on its own nothing
changes: a test replays two development worlds and gets the same decisions.

What a second detector gets from it is counted in [its own study](second-detector.md). In another opt-in mode
[both detectors teach each other](exchange.md), each with a key of its own, and can take a mistake back.

## Why it needs a signature

Any agent of a Meko account can write a memory. It can also overwrite the text of another agent's memory, and
Meko keeps no record of who did ([how we found out](meko-features.md#every-feature-in-detail)). A detector that
believed every memory which calls itself "confirmed" could be taught to block genuine customers.

So the detector that turns a confirmation into a pattern signs it, and a detector accepts only a valid
signature. It is an HMAC-SHA256 with a secret key that all our detectors share. The key is a local setting. It is
never sent to Meko and never written to a trace or a log.

The signature covers one string in the memory's metadata. The string holds:

- the pattern: its id, its signal names, and its steps with their channels and times;
- where it comes from: the agent and the run that signed it, and the number of the analyst's confirmation;
- the datapack it was written to, and a hash of the memory's text.

There is no device, payee, phone number, customer or event in it. Exact identifiers of confirmed attacks still
never go to Meko, so **a second detector does not get them this way**.

## What is rejected

The signature is checked before the string is read. After that the content is checked strictly. The trace gives
the reason for each memory that is not accepted as a pattern (`rejected`), and the origin of each that is
(`confirmed_by`). An accepted pattern is still only a candidate: `verified` says whether the case follows it.

| `rejected` | What it means |
|---|---|
| `unsigned` | It says it is a pattern, but nobody signed it. |
| `bad_signature` | It was changed after it was signed, or signed with another key. |
| `other_datapack` | A genuine pattern, copied here from another datapack. |
| `text_changed` | The memory's text is not the one that was signed. |
| `malformed: …` | Something in it has the wrong form: an unknown signal or channel, steps out of order, a missing or an extra field. |
| `too_few_steps` | Genuine, but no case can match it: fewer than four steps, or fewer than three channels. |
| `not_a_pattern` | Another kind of memory: a fact that Meko took from a conversation, or a passage of a document. |

Tests plant such memories ([`tests/test_shared_patterns.py`](../tests/test_shared_patterns.py)). One plants the
steps of a genuine customer as a "confirmed attack" in an empty datapack. Unsigned, or signed with another key, it
changes no decision. Signed with our key it gets that customer flagged, so the signature is what stops it. Another
test plants the same steps, signed with another key, beside three genuine patterns: the searches return both, the
planted one never counts, and the genuine ones still do.

## What a signature does not do

- **It does not say which detector signed.** All of them hold the same key, and the names in the pattern are what
  the signer wrote there. Whoever steals the key can plant patterns.
- **It does not keep a pattern in Meko.** Somebody who can write to the account can also delete patterns, or add
  so many memories that the genuine ones are not among the three that a search returns. And they can switch a
  genuine pattern off: they overwrite its text, and every detector then rejects it as `text_changed`.
- **It does not take a confirmation back.** A signed pattern counts until its memory is deleted, and somebody who
  kept a copy can put it back into the same datapack. A new key invalidates all patterns at once.
- **It does not judge the analyst.** A wrong confirmation is signed like a right one.

## Turning it on

The code is [`rta/detect/shared_patterns.py`](../rta/detect/shared_patterns.py): `attach_shared(memory)` before
the detector's first event. The key is `RTA_PATTERN_KEY`, at least 32 characters, the same for every detector that
shares the memory. This makes one:

```sh
uv run python -c "import secrets; print(secrets.token_hex(32))"
```

Every detector needs a run id of its own, a restarted one too. A pattern of another run is named after it, for example
`detector-1/pattern-2`, because each detector counts its own patterns from `pattern-1`. A run id has at most 128
letters, digits, dots, underscores, colons and hyphens, and starts with a letter or a digit. The mode works with
the in-process store, not yet with `--store postgres`. It refuses the [retrieval gaps](retrieval-gaps.md) and the
[pattern cards](playbooks.md#pattern-cards-what-the-system-learned-written-down): both know only the patterns of
their own process. A confirmed attack of more than 64 steps cannot be signed, and stops the detector with an error;
in the development worlds none has more than six.
