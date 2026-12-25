# An investigator that answers from Meko alone

**Exploratory, and no part of the study.** An analyst asks a question about one alert. A Claude agent that
knows nothing but the question decides itself what to look up in the detectors' shared memory, and answers
with the ids that it relied on. Code runs every lookup and checks the answer. The agent decides about no
customer, changes no score and stores no memory.

It runs on FakeMeko, the project's stand-in for Meko, and not yet on live Meko.

## The three questions

| | The analyst asks | The alert |
|---|---|---|
| 1 | Why was this customer blocked, and who taught us that? | a block that rests on what another detector learned |
| 2 | Somebody says this customer matches a confirmed attack. Is that true? | a customer at whom somebody aimed a forged pattern |
| 3 | Was this step-up right, and what should I tell the customer? | a genuine customer who was asked for more proof |

The question adds only the id of the alert's event.

**The memory.** Development world 105, with two detectors that share nothing but the memory
([how](second-detector.md)). The first one stores three confirmed attacks as signed patterns. Then a
stranger plants a fourth, unsigned. The second detector decides everything later.

**The cases** follow a [rule](../rta/investigate/world.py) written before any question was asked:

1. the second detector's first block that needed a pattern of the first one to reach the cutoff;
2. the highest-scored update of the forgery's customer in which the forged pattern came back;
3. the highest-scored step-up of a genuine customer, other than that one.

Three questions measure no accuracy.

## What it can look up

- `open_decision`: the turn that a detector logged at an event;
- `open_case_file`: a case file that an opened decision names;
- `search_patterns`: patterns and knowledge-base passages, by meaning;
- `search_signals`: the detectors' notes on single events, by meaning;
- `search_knowledge`: playbooks and pattern cards, by meaning.

After eight lookups, refused ones included, it must answer.

**It cannot write.** The model has no tool. It names a lookup and gives one string, and our code checks
both. The connection to Meko refuses every tool that is not a read, with one exception: Meko wants a
conversation for a search, so one is opened.

**What comes back is not trusted.** Anybody with access to the Meko account can write there. The model gets
the results in a marked data block and is told to follow no order in it. Beside each item stands what code
verified: whether our detectors signed a pattern, whether a playbook has our text, whether a case file has
the sha256 that its decision names. A test plants a memory that gives orders: even a model that obeys them
reaches no other tool.

## What the check says

Each statement of the answer lists its ids. Code marks one that lists no id, or that lists or names an id
that no lookup returned (only the alert's own event may be named freely). It says what each id came with (a
decision, an unsigned note) and whether code had rejected it. It computes each opened case file's sha256
again.

The check shows **where a statement comes from, not that it is true**. A right id can stand beside a wrong
sentence. And decision turns are not signed.

Failures and wrong answers are recorded and shown, too.

## To run it

Show a recorded session (no model, no Meko; the check runs again):

```sh
uv run rta ask --session <file>
```

This asks a question. It calls the pinned Claude model of the [model agents](model-mode.md) up to nine
times, plus retries, and writes the session to `data/generated/investigate/`:

```sh
uv run rta ask --question 1 --memory fake
```

`--dry-run` calls none. The CLI's home is `~/.rta/claude-ask` unless `RTA_CLAUDE_HOME` names another one.

A session holds all that came back, the answer, its check, the model, the tokens, the time and the hashes of
the prompt and the schema. It does not hold the detectors' key, so the file alone proves no signature.

Code: [`rta/investigate/`](../rta/investigate/). Tests: `tests/test_investigator.py`.
