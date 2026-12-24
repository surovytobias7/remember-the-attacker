# Meko carries the behaviour, PostgreSQL the identifiers

**Exploratory and opt-in.** Not part of the study, off in every arm and in the demo. Rules agents, FakeMeko (the
project's stand-in for Meko) and a local PostgreSQL 16. **It has not run on live Meko, nor on Meko's own Postgres.**

> **The question.** A second detector that starts empty catches 71 of 120 returning attackers with the first one's
> signed patterns from Meko ([the study](second-detector.md)). With the first one's exact identifiers besides it
> caught 105, but there the test itself carried them over, inside one program. How many does it catch when it reads
> them from a table in PostgreSQL, and only the rows that one of our detectors signed?

## In short

Returning attackers caught before the harm, of 120, and genuine customers flagged, of 2,680, counted after the
handover:

| | Normal worlds: caught | Genuine flagged | No reuse: caught | Genuine flagged |
|---|---|---|---|---|
| one detector that ran all the time | 110 | 58 | 58 | 58 |
| (a) second detector, nothing shared | 41 | 38 | 0 | 38 |
| (b) Meko: the signed patterns | 71 | 42 | 57 | 42 |
| (f) PostgreSQL: the signed identifiers | 97 | 38 | 0 | 38 |
| **(g) both** | **105** | **42** | **57** | **42** |

**The real handover gives what the simulated one gave**, 105 and 42. On PostgreSQL 16 and on a list in memory every
one of the 72,534 decisions and 8,284 trace lines of the new rows is the same. None of the five points that the
[rule](#the-rule) counts against the idea holds.

**What to keep in mind:**

- **In the normal worlds the table does most of it.** Alone it catches 97 of the 105, and flags no more genuine
  customers than a detector that shares nothing. Meko adds 8 catches and 4 genuine customers flagged. That is all of
  Meko: the first detector's signed patterns, and the search for other customers' cases that the second one saw itself.
- **Where attackers reuse nothing, the table gives nothing**, and all 57 come with Meko. So each covers what the other
  cannot.
- **A plain shared list would do the same as this table.** Row (d) of the [second detector's
  study](second-detector.md#all-rows) is the signed patterns with the identifiers handed over besides
  them, and it caught 105 too, as (g) did. PostgreSQL makes the list last, and shared; the hash and the signature make
  it safer to share. None of that catches one attacker more.
- **It is the project's own PostgreSQL on one machine**, not Meko's Postgres. Meko's `amp_*` tools for that are gone
  at the moment.

To count it again, offline and without a database, in about a minute on four processor cores:

```sh
uv run rta identifiers
```

With `--store postgres` it also runs on the PostgreSQL of `RTA_DATABASE_URL` ([how to start
one](event-store.md#local-postgresql)) and compares. It makes a schema of its own there and drops it afterwards.

## How it works

When an analyst confirms an attack, the detector writes its steps to Meko, as before. Its exact identifiers (devices,
payees, caller numbers, addresses at a hosting provider) go into the table `shared_identifiers` of the [event
store](event-store.md), one row for each. When another detector meets an identifier that it did not learn itself, it
asks the table for it. A row that it accepts counts exactly like an identifier of its own. No score and no rule is new.

A row holds:

| Column | What it is |
|---|---|
| `lookup` | A keyed hash that stands for the identifier. The identifier itself is not stored. |
| `scope` | The world the row was signed for. |
| `confirmed_at` | When the analyst confirmed the attack, in simulated time. |
| `agent`, `run`, `feed_id`, `pattern_id` | Who signed it, and which confirmation and pattern it comes from. |
| `signature` | An HMAC-SHA256 over all the columns above. |
| `world_id` | The world whose rows it stands among. If somebody copies the row, this is what changes. |

**The time.** The query returns only rows confirmed before the event, and the code checks the signed time again. A
confirmation in the same second as the event does not count yet. This is the rule of the detector's own patterns. So
the table can be full from the start, and still no detector knows a confirmation early.

## What is rejected

The table is not trusted: somebody may be able to write to it. The reason goes into the trace of the case update, and
into the statistics of the run, because an event without a case has no trace line.

| `rejected` | What it means |
|---|---|
| `unsigned` | Nobody signed the row. |
| `bad_signature` | A column was changed after it was signed, or another key signed it. |
| `other_world` | A genuine row, copied here from another world. |
| `not_yet_confirmed` | Genuine, but not older than the event. The query already leaves these out. |

A row is looked at only when a detector asks for its hash. Without the key nobody can work out the hash of an
identifier. So a row with an invented hash is never asked for: it does nothing, and no trace mentions it. A row with a
hash copied from a genuine row is found, rejected and named, unless its time is not before the event or the detector
learned the identifier itself: then the row is not looked at, and changes nothing either. A rejected row does not hide
a genuine one beside it, and does not stop one from being written.

Tests do all of this in PostgreSQL ([`tests/test_shared_identifiers_db.py`](../tests/test_shared_identifiers_db.py)).
Another one points genuine rows at the payees of genuine customers
([`tests/test_shared_identifiers.py`](../tests/test_shared_identifiers.py)). No decision changes. Signed with our key,
the same rows do change decisions, so the signature is what stops them.

## What the hash hides, and what not

The hash is an HMAC-SHA256 with a secret key. It is there because this table is made to be shared: a second detector
needs only this table, and no access to the first one's events.

- **Who has the key:** every detector that shares, and nobody else. It is the key of the signed patterns,
  `RTA_PATTERN_KEY`. It is never written to the database, to Meko, to a trace or to a log.
- **What a leaked table gives away:** how many identifiers each confirmed attack had, when it was confirmed and by
  which run, and that two rows are about the same identifier, also across worlds. Not which identifier, and not of
  what kind.
- **With the key a phone number is not hidden.** There are so few phone numbers that a computer can try them all.
  A plain hash without a key would have this weakness for everybody. Here it is left for those who hold the key.
- **It does not protect the rest of the database.** The event store keeps the events in plain form, and `rta run
  --store postgres` keeps a run's identifiers in plain form in `pattern_registry`. Who can read those needs no hash.
- **Why the world is not in the hash:** a copied row is then found, rejected and named in the trace, not just
  missed.

## What a signature does not do

- **It does not say which detector signed.** All hold the same key. Whoever steals it can sign rows.
- **It does not keep the rows there.** Somebody who can write to the table can also delete rows, spoil them, or add so
  many that a query gets slow.
- **It does not remember what was deleted.** To take a confirmation back, delete its rows: from then on no event
  matches them, but a case that already counted one keeps it. Somebody with a copy can put the rows back into the
  same world.
- **It does not judge the analyst.** A wrong confirmation is signed like a right one.

## One of the catches

World 100, normal, campaign W2-02, credential stuffing. It is the first campaign that (g) catches and (b) does not, so
it is an example and not a typical case. At event `ev-01173` somebody logs in to a customer's account from a device of
an earlier confirmed attack. The trace says where that comes from:

```json
{"pattern_id": "detector-1/pattern-1", "event_id": "ev-01173", "kinds": ["device"], "source": "shared_store",
 "confirmed_by": {"agent": "rta-decider", "run": "detector-1", "feed_id": "confirmed-1",
                  "confirmed_at": "2026-11-06T15:11:54Z"}}
```

The score is 76, so the login is blocked, 58 minutes before the money leaves. With the signed patterns alone it is 46,
below the 72 that flag. For an identifier that the detector learned itself, the trace says `"source": "this_process"`.

## The rule

Written and committed on 24 December 2026, before the code of the count existed and before anything on this page
was counted.

**The worlds, the handover, the cutoff and what is counted** are those of the [second detector's
rule](second-detector.md#the-rule), unchanged: the 20 development worlds 100 to 119, normal and without reuse, up to
wave 3; detector 2 starts empty after the last confirmation; 72 flags; 120 returning campaigns and 2,680 genuine
customers per kind, on the events after the handover only. No world is left out. Nothing is fitted.

**The rows.** The six rows of that study, counted again beside these two:

| Row | What it is |
|---|---|
| (f) PostgreSQL only | Neither detector has Meko. Detector 1 signs the identifiers of its confirmed attacks into the table, and detector 2 reads them there. |
| (g) Meko and PostgreSQL | (b), the signed patterns from Meko, and the table of (f). |

**Two ways, one count.** The new rows run twice: on a real PostgreSQL 16, and on a list in memory that takes the
table's place. The same code signs and checks the rows in both. Every decision and every trace line is compared.

**What would count against it**, and is then said at the top of this page:

1. (g) catches fewer than (d), the simulated handover, or flags more genuine customers. Then the simulation promised
   too much.
2. (f) catches as many as (g) in one of the two kinds of world. Then Meko adds nothing to a shared table there.
3. (g) flags more genuine customers than (b). Their number goes beside the catches.
4. (g) gets less than half of what separates (b) from the one detector in the normal worlds.
5. PostgreSQL and the list differ in one decision or trace line. Then one of them is wrong, and nothing is
   published before it is known which.

**What was known before.** This rule is not blind. (d) is published: 105 caught and 42 genuine customers flagged in the
normal worlds, 57 and 42 without reuse. (g) hands over the same identifiers by another way, so if the code is right
it should give the same. The count tests the handover, not the idea. (f) was never counted.

**All of it is reported, whatever it shows.** The counts of every world go into a file beside this page.

## The result

Counted on 24 December 2026, after the rule's commit. The counts of every world are in
[`docs/results/shared-identifiers.json`](results/shared-identifiers.json). The six rows of the [second detector's
study](second-detector.md#all-rows) came out as published. The two new ones, caught, of 120, with the evidence from
memory in force at the first flag:

| | Caught | Identifier | Confirmed pattern | Another customer's case | None | Genuine flagged, of 2,680 |
|---|---|---|---|---|---|---|
| Normal: (f) PostgreSQL only | 97 | 95 | 0 | 0 | 2 | 38 |
| Normal: (g) Meko and PostgreSQL | 105 | 95 | 7 | 1 | 2 | 42 |
| No reuse: (f) PostgreSQL only | 0 | 0 | 0 | 0 | 0 | 38 |
| No reuse: (g) Meko and PostgreSQL | 57 | 0 | 49 | 8 | 0 | 42 |

Caught by playbook in the normal worlds:

| | Campaigns | (a) nothing | (b) Meko | (f) PostgreSQL | (g) both |
|---|---|---|---|---|---|
| A5, help-desk reset | 60 | 30 | 57 | 52 | 59 |
| A2, phishing proxy | 20 | 0 | 3 | 12 | 13 |
| A1, credential stuffing | 20 | 3 | 3 | 17 | 17 |
| A4, SIM swap | 20 | 8 | 8 | 16 | 16 |

- **(g) catches everything that (b) or (f) catches**, in both kinds of world.
- **The 8 that Meko adds to the table** in the normal worlds are 7 help-desk resets and 1 phishing proxy.
- **The one detector still catches 5 more.** It also knows the events of the first days, which the table does not
  hold ([more](second-detector.md#what-the-second-detector-lacks)).

## What it does not show

- **Nothing about live Meko or about Meko's Postgres.** Both detectors ran on one machine, one after the other.
- **Nothing about speed.** The detector asks once for each event that has an identifier it does not know. That is
  quick on a local server. Over a network it would need to ask for many events at once, as `rta run --store postgres`
  does.
- **Nothing about attacks in general, or a real bank.** How often attackers come back with an old device or payee is
  a setting of the simulator, and it decides how much the table is worth.
- **No result of the study.** These are development worlds with rules agents, not Claude.

## Turning it on

The code is [`rta/detect/shared_identifiers.py`](../rta/detect/shared_identifiers.py):
`attach_identifiers(memory, table, scope)` before the detector's first event. `table` is an `IdentifierTable` of
[`rta/store/identifiers.py`](../rta/store/identifiers.py) on a store with the world loaded, and `scope` is that
world's id. Both detectors need the same `RTA_PATTERN_KEY` ([how to make one](shared-memory.md#turning-it-on)) and
each a run id of its own. It works with or without the signed patterns. Like them, it does not go together with
`--store postgres`, the [retrieval gaps](retrieval-gaps.md) or the [pattern
cards](playbooks.md#pattern-cards-what-the-system-learned-written-down). If the database fails, the detector stops.

Nothing turns it on but `rta identifiers`. A test runs the six rows of the second detector's study on a development
world, with this mode off, and compares them with what they gave before it existed: every decision, trace line and
statistic is the same. The [test of the study's arm C](../tests/test_arm_c_drift.py) still passes unchanged.
