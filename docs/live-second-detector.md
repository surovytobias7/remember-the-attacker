# Two detectors that share only Meko, once on live Meko

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it. This page prepares
one live run of the case that [`docs/second-detector.md`](second-detector.md) counts offline. **It <!-- live-status -->ran on live Meko on 24 December 2026 ([the live result](#the-live-result)). Every other number<!-- /live-status --> on this page is counted on FakeMeko or calculated, except what [Meko's portal](#what-to-look-at-in-the-portal) showed after the run.** All times are UTC.

> **The question.** One detector learns from the analysts and stores what it learned on Meko. Another one starts
> empty and can reach nothing of the first but that. Does live Meko give it back in a form that the second detector
> can check and use, and does it reject a pattern that somebody else put there?

In the project's other live runs one process both wrote the memories and read them, and it kept its own copy of each
pattern. So they could not show this.

<!-- live-result: `rta publish` writes this section, never by hand -->

## The live result

> On 24 December 2026 two detectors ran on live Meko on one development world, with rules agents. The first learned three attacks from the analysts' confirmations. The second started empty and shared only two Meko datapacks and a signing key with it. It caught 3 of 6 returning attackers before the harm; on FakeMeko 3, and offline 0 without Meko and 1 with Meko but without the signed patterns. It flagged 4 of 134 genuine customers. A pattern planted without a signature came back in 5 of 5 searches and was rejected each time. Exploratory, one development world: not a result of the study.

| World 100, all rows but the last offline or on FakeMeko | Caught of 6 | Genuine flagged of 134 |
| --- | --- | --- |
| one detector that ran all the time | 3 | 5 |
| (a) detector 2 without Meko | 0 | 3 |
| (c) with Meko, no rebuild | 1 | 4 |
| (b) with Meko and the rebuild, on FakeMeko | 3 | 4 |
| **(b) on live Meko** | 3 | 4 |

Detector 2 caught as many attackers as on FakeMeko and flagged as many genuine customers as on FakeMeko.

| Returning attack | Live Meko | FakeMeko |
| --- | --- | --- |
| W2-01 (A5) | **caught**: block at 83 | caught |
| W2-02 (A1) | missed | missed |
| W2-03 (A5) | **caught**: block at 79 | caught |
| W2-04 (A4) | missed | missed |
| W2-05 (A2) | missed | missed |
| W2-06 (A5) | **caught**: block at 79 | caught |

What each catch rests on:

- **W2-01**, `ev-01053` of `case-0016`, scores 83; offline 74 without the signed patterns and 68 without Meko. It counts the pattern of `confirmed-3`, signed by detector 1 (memory `06787892-211c-466a-a7d3-4b11a95a7717`).
- **W2-03**, `ev-01545` of `case-0041`, scores 79; offline 68 without the signed patterns and 68 without Meko. It counts the pattern of `confirmed-1`, signed by detector 1 (memory `d2b6192c-57bb-4469-b36c-4e68729e46e3`) and `confirmed-3`, signed by detector 1 (memory `06787892-211c-466a-a7d3-4b11a95a7717`).
- **W2-06**, `ev-01453` of `case-0038`, scores 79; offline 68 without the signed patterns and 68 without Meko. It counts the pattern of `confirmed-1`, signed by detector 1 (memory `d2b6192c-57bb-4469-b36c-4e68729e46e3`) and `confirmed-3`, signed by detector 1 (memory `06787892-211c-466a-a7d3-4b11a95a7717`).

| What Meko gave detector 2, which never stored a pattern | Live Meko | FakeMeko |
| --- | --- | --- |
| Its first signal search: signals of detector 1 | 3 | 3 |
| Its first pattern search: signed patterns that code accepted | 3 | 3 |
| Pattern searches with all three signed patterns | 124 of 124 | 124 of 124 |
| Pattern searches with none of them | 0 of 124 | 0 of 124 |
| Patterns that code rejected | none | none |
| Signals in all searches: of detector 1, its own, of neither | 279, 296, 0 | 237, 338, 0 |

Events decided otherwise than in the same run on FakeMeko: 0 of 611 by detector 1, 3 of 1,042 by detector 2 and 0 of 8 by detector 3.

**The planted pattern:** it came back in 5 of 5 searches (FakeMeko: 5 of 5), and code said: 5 unsigned. In the last search, with five places, code accepted 3 of the 3 other memories that came back. The genuine customer it was aimed at, C0107, scores 71 and is not flagged (FakeMeko: 71). Had one of our detectors signed it, the score would be 81 (offline).

The run calls nothing of it incomplete.

It took 54 minutes. Every number of this section is from [`results/second-live.json`](results/second-live.json).
<!-- /live-result -->

**Three of its decisions, step by step:** [a catch, a forgery and a miss](three-decisions.md), two of them with
pictures from Meko's own portal.

## The rule

Written on 23 December 2026, before any live run. The offline counts of this world were known.

**The world.** Development world 100 without reused identifiers (the variant `reuse-0-shown-ring-0`), up to the first
second of wave 3's first day, with rules agents and the cutoff 72. It is the first world of the offline count, and it
has the count's [one example](second-detector.md#one-of-the-catches).

**Three detectors, one after the other**, on the same two new datapacks:

1. **Detector 1** gets every event up to the last analyst confirmation (the handover), and all three confirmations.
   It signs each confirmed pattern ([how](shared-memory.md)).
2. **Detector 2** starts empty and gets every event after the handover. It takes a pattern from Meko only if the
   signature is right. This is row (b) of the offline count.
3. **A stranger** then writes one more pattern into the datapack, without a signature. It holds the steps of a genuine
   customer, C0107, and calls them a confirmed attack. After the handover no genuine customer comes closer to being
   flagged without it (71 of the 72 points; C0012 comes as close, and the later case was taken). **Detector 3** starts
   empty and gets only this customer's eight events. It asks Meko at four of them, and then once more with five
   places, so that all four patterns have one.

The planted pattern comes last on purpose. A search returns three patterns, and a fourth one would push out a genuine
one before detector 2 is done.

Each detector has a run id, gateways and a memory of its own. They share the datapacks, and the key that signs. The
key is made for the run, stays in the process and is written nowhere. All of them run in one process on one server,
one after the other. The key and the control below apart, no state passes between them in it.

**What is compared:**

- the returning campaigns that detector 2 catches before the harm, and the genuine customers it flags, beside the
  offline rows of the same world: one detector, (a) without Meko, (c) without the rebuild, (b) on FakeMeko;
- for each catch: which confirmation it rests on, which run signed it, and the memory's id on Meko;
- what Meko gave detector 2 in its first two searches, before it had stored anything, and how often its pattern
  searches returned all three patterns. It never stores a pattern, so each one that comes back is somebody else's;
- how often the planted pattern came back to detector 3, and what the trace says about it each time. The control is
  offline: the same pattern with our signature gets C0107 flagged, at 81 instead of 71.

**All of it is reported, whatever it shows**, on this page: a completed run with its numbers and a failed one as
failed. If Meko changes a signed pattern so that it is rejected, or does not return it, that is the result. A
completed run is never run again.

## What it should show

On FakeMeko, of 6 returning campaigns and 134 genuine customers:

| World 100, after the handover | Caught | Genuine flagged |
|---|---|---|
| one detector that ran all the time | 3 | 5 |
| (a) detector 2 without Meko | 0 | 3 |
| (c) with Meko, no rebuild | 1 | 4 |
| **(b) with Meko and the rebuild** | **3** | **4** |

- The first two searches of detector 2 return 3 signals and all 3 signed patterns of detector 1. All 124 of its
  pattern searches return all three.
- The planted pattern comes back in all 4 searches of detector 3, and is rejected as `unsigned` each time. In the
  last search the three genuine ones are accepted beside it. C0107 scores 71 and is not flagged.

Live Meko ranks otherwise than FakeMeko, and it can leave out a memory that holds every word of the question
([seen for signals](live-evidence.md), and [tested](search-probe.md)). The planted pattern holds every word of detector 3's questions. If it never
comes back, the log says `INCOMPLETE`, and its rejection is not shown.

## What it costs

Counted by the dry run with both `RTA_MEKO_METER_*` settings `false`, as in the earlier live runs. The run may use at
most its allocation, a quarter more than its count, over all detectors together.

| Bucket | Calls | Allocation | Our monthly cap |
|---|---|---|---|
| `turns` | 175 | 219 | 9,000 |
| `memory_search` | 176 | 220 | 2,500 |
| `context_search` | 177 | 222 | 2,500 |
| `memory_add` | 179 | 224 | 30,000 |

About 56 minutes, by calculation: a wait of 14 seconds after the writes of each case update and about 1.2 seconds per
call. It makes two datapacks, which stay used, of the plan's 50. It also opens 26 conversations; no quota counts
them.

### What December holds

It takes the place of the December run of [`rta noreuse`](no-reuse.md#what-fits), which was planned for the same
world with one detector. There is room for one of the two. On 23 December 577 memory searches were left by the
server's ledger, and about 625 context searches [by the published counts](live-showcase.md#what-it-costs). In this
order, each run with its count:

| Run | Memory / context searches left before it | Needed to start | Counted |
|---|---|---|---|
| `rta showcase` | 577 / 625 | 293 / 415 | 234 / 332 |
| `rta searchprobe` | 343 / 293 | 20 / 8 | 16 / 6 |
| `rta secondlive` | 327 / 287 | 220 / 222 | 176 / 177 |
| `rta library` | 151 / 110 | 0 / 67 | 0 / 53 |

**All four fit.** If the runs before use more than counted:

- with fewer than **244** context searches left before this run, [the pattern library](pattern-library.md) gives way.
  It is last;
- with fewer than **220** memory or **222** context searches left, this run gives way: it is refused, and nothing is
  spent. The library can still run.

A showcase that fails late and is started again takes this run's place in December. This run then comes first in
January, once worlds 3, 4 and 5 of the replication are complete or from 11 January 00:00, and `rta noreuse` runs
one world fewer. The dry run prints this table; `--check` reads the real balance.

### If Meko makes no new datapack

From 22 December until the afternoon of the 24th `datapack_create` almost always failed
([yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589)). The run makes both datapacks before anything
else:

- **A failure there spends nothing.** The run ends before its first metered call, with exit code 4.
- **The next start is the same command**, without `--again`. Any other failed run needs a reason.
- What stays: a line in the live-run log, and one used datapack if the first was made and the second was not. The log
  says how many were made. Count them again for `--datapacks`.

`rta live check --connect --try-datapacks` ([for January](live-january.md#on-the-day)) makes two datapacks that
nothing uses, to see whether Meko makes any. It is not needed here: this run's own start is that test, it is as free,
and a pass would use up two more of the 50 without promising the next two.

**It cannot do with fewer.** The signals and the patterns need a datapack each: in one, signals would take the three
places of the pattern search, and the gateway refuses it. It cannot take existing ones either. The probes ask for
empty ones, because the run shows what detector 2 gets from detector 1 and from nobody else, and a datapack that
served a run is never used again. The showcase needs two new ones as well and runs first: if it got them, this run
probably gets them too.

## The commands

```sh
uv run rta secondlive      # FakeMeko: offline and free, a few seconds. The counts above, and the December table
```

**Live, only on the owner's go.** On the server, in the folder of the showcase, while nothing else uses the Meko
account. `<n>` is the number of datapacks that the portal lists now. If the portal's usage page shows a count above 0
this month, add it to the last two commands: `--portal memory_search=<count>`. `<commit>` is a commit of `main` that
has this page.

```sh
cd ~/live-showcase     # without that folder: the first line of the showcase's commands makes it
git fetch origin && git checkout --detach <commit> && uv sync --frozen
RUNS="$PWD/data/generated/second"; mkdir -p "$RUNS"

RTA_MEKO_MODE=live uv run rta secondlive --check --datapacks <n>   # no Meko call; every line must say ok

systemd-run --user --collect --unit=rta-second --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_MEKO_MODE=live --property=RuntimeMaxSec=4h \
  --property=StandardOutput=append:"$RUNS/second.log" --property=StandardError=append:"$RUNS/second.log" \
  "$PWD/.venv/bin/rta" secondlive --live-confirm --datapacks <n> --out "$RUNS"
```

It goes the way of [the live showcase](live-showcase.md) and has its refusals, its time window (no start from 31
December 18:00 until the replication's worlds are complete or its end date has passed) and its log, with a traffic
pool of its own. No setting for a key is needed.

| What you see | What to do |
|---|---|
| `second run refused (nothing was spent)` | Mend what the line names and start again. |
| `second run ended before its first metered call` | Meko made no new datapack. Give the same command again later. |
| `second run failed` | Its calls are spent. Another start needs `--again "<why>"` and the whole allocation. |
| `INCOMPLETE: ...` in a completed run | Meko did not store or answer that part. Name it, and do not claim it. |

The run's folder holds `live.json` (the result), the decisions and the trace of each detector, and every call. What
was paid for is written first, after each detector.

## What to look at in the portal

The log names the two datapacks, the catches, and the id of each memory that a catch rests on or that was planted.

1. **Signals datapack, conversations:** `rta-decider second-100-<start>-detector-2, turns 81-120`. Open the turn of
   `ev-01545` (campaign W2-03; the log names the conversation). It says `BLOCK`, and that two patterns were accepted:
   which detector's they are, which confirmation they were signed for, and their memory ids. Screenshot: this turn.
2. **The same with `-detector-3, turns 1-40`:** each of its four turns names the planted memory and why it was
   rejected: it `carries no signature of our detectors`. Screenshot: one of them.
3. **Patterns datapack, memories:** three patterns of `rta-decider` with `signed` and `signature` in their metadata,
   and one of `not-a-detector` without them. Screenshot: a signed one beside the planted one.

The turns hold [the whole decision](live-showcase.md#the-decision-turn), as in the showcase, 40 to a conversation. To
show that a turn needs none of our files, save its conversation as that page describes. This prints the decision from
it alone, or compares all its turns with the run's own trace:

```sh
uv run rta decision conversation.json --event ev-01545
uv run rta decision conversation.json --trace "$RUNS"/<run id>/detector-2.trace.jsonl
```

On the evening of 24 December 2026, after the run, the turn of 1. and the four turns of 2. were opened. They say what
the list expects ([two pictures](three-decisions.md)). Of the patterns datapack only the overview was opened: it counts
4 memories, but does not show their metadata. For the signals datapack the portal counts 350 memories. Together that is
354, and the run was to write [179](#what-it-costs): Meko probably adds some of its own, [as after the showcase](live-showcase.md#numbers-of-the-portal-that-need-an-explanation).
Before anything is published, cut out the account's name, email address and ids.

## What may be said afterwards

Only for a completed run, with the numbers of its own log, and without the parts it calls `INCOMPLETE`:

> On `<date>` two detectors ran on live Meko on one development world, with rules agents. The first learned three
> attacks from the analysts' confirmations. The second started empty and shared only two Meko datapacks and a signing
> key with it. It caught `<n>` of 6 returning attackers before the harm; on FakeMeko `<n>`, and offline 0 without Meko
> and 1 with Meko but without the signed patterns. It flagged `<n>` of 134 genuine customers. A pattern planted
> without a signature came back in `<n>` of 5 searches and was rejected each time. Exploratory, one development world:
> not a result of the study.

Do not say:

- that only Meko can do this. A plain list that both detectors read [does as well](second-detector.md#in-short);
- that the two ran on two machines, or at the same time;
- that all returning attackers are caught this way. The three catches are one attack, the help-desk reset, and without
  the exact identifiers a second detector [misses most others](second-detector.md#what-the-second-detector-lacks);
- that Meko rejects a planted pattern. Our code does. Meko stores it and returns it like any other. Nor is every
  attack on the memory stopped: whoever has the account's key can still delete memories or crowd out genuine ones
  ([more](shared-memory.md#what-a-signature-does-not-do)).

Before the live run, say only that this was counted on FakeMeko.
