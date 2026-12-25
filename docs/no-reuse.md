# Returning attackers who reuse no identifier, on live Meko

**Exploratory.** Not part of the study, no result of an arm, and nothing in an arm changes for it.

In the [stress study](stress-worlds.md#breaking-the-rings-link) one kind of world leaves memory no exact
identifier to recognise: the attackers who come back use new devices, payees, caller numbers and servers. There
arm C's memory still caught 58 of 120 returning campaigns before the harm, and the same rules without memory 2.
That was on FakeMeko only. This page prepares the same kind of world on live Meko. **`rta noreuse` has not run there.
Every number on this page is counted on FakeMeko or calculated.** One world of this kind did run on live Meko, with
two detectors: [its result](live-second-detector.md#the-live-result).

In short: without a search's answer the detector catches only the rules' 2, so on live Meko every catch above
that would come through Meko. [But that is how it is built, not the only way](#is-it-really-the-search): code
that goes through the detector's own records, with no Meko at all, catches 61. And the lead is almost entirely
one attack, the help-desk reset.

> **The question.** When returning attackers reuse no exact identifier, does the detector catch the same
> campaigns with live Meko's answers as with FakeMeko's, and what carried each catch?

## The rule

Written and committed on 22 December 2026 before anything on this page was counted.

**The world.** The variant `reuse-0-shown-ring-0` of the stress study, as `generate_stress` builds it: reuse
probability 0, ring link 0, every call shown. Rules agents, so no model is called. The replay stops at the first
second of wave 3's first day. That wave is held out on development worlds, so it is not even read here, and the
run costs less. Every campaign of waves 1 and 2 must be over by then; code checks it.

**The memory.** Arm C's shape and nothing else: shared signals, confirmed patterns and the decision turns. No
playbooks, pattern cards, case files, token records or retrieval gaps.

**Which worlds.** The development seeds in their order: 100, then 101, then 102, and so on, one live run each.
A world is started only when every world before it has a completed run. A completed world is never run again,
and no world is left out or replaced, whatever it shows. **How many** is set by the budget alone and written on
this page before the first live start.

**Changed on 23 December 2026, before any live run:** world 100 runs on live Meko with
[two detectors](live-second-detector.md) instead, and its result stands there. This page's worlds are therefore
101, then 102, and so on. One world fits into December, and two detectors ask more of a shared memory than one
does ([why](#what-the-live-run-can-show-and-what-it-cannot)). World 100 was not taken out for its counts: on
FakeMeko it has the same catches as the four after it.

This rule is not blind. The stress study published, for each of the 20 worlds, how many more campaigns arm C
caught than arm A. The first five have 3 more each, the mean is 2.8. So the first worlds are ordinary, slightly
above the mean.

**The cutoff.** 72, for memory on and off, as the stress study fitted it for this variant on its tuning worlds
0 and 1 (at most 5% of the genuine customers flagged there). Nothing is fitted to the live run.

**What is compared, campaign by campaign.** Three replays of the same world: memory off, arm C on FakeMeko, arm
C on live Meko. A campaign is caught when one of its events before the completion event scores at least 72. For
each of the six wave-2 campaigns:

- caught or not in each of the three;
- for a catch with memory, the evidence in force at its first flag, in the stress study's classes: an exact
  identifier of a confirmed attack, a recalled pattern, another customer's recent case, or none;
- which memory Meko returned that brought this evidence, by its id, to look it up in the portal.

Beside it: how many updates of wave-2 campaigns' cases had an exact identifier in force, the same counts for
wave 1, how many genuine customers each of the three flags, and how many events were decided otherwise on live
Meko than on FakeMeko.

**A check of the claim itself**, offline, over all 20 worlds, because "only memory can help here" is easily read
as "only Meko can". Two more replays, both with arm C's memory and cutoff:

- **no answers:** every search comes back empty. What this still catches needs no search;
- **no search:** code checks everything it holds in the process by itself, every confirmed pattern and every
  other customer's case it has seen, with the same checks. What this catches needs no Meko.

**All of it is reported, whatever it shows:** a completed run with its numbers, a failed one as failed, and a
search that Meko did not answer as such.

## The offline result

Counted on 22 December 2026, after the rule's commit, with `uv run rta noreuse`. All counts, for each of the 20
worlds, are in [`docs/results/no-reuse.json`](results/no-reuse.json).

The rule says that wave 3 "is not even read". That is true of the replay. The generator always builds the whole
month, and the count reads who the victims of wave 3 are, to leave them out of the genuine customers, as the
stress study does.

### The planned worlds

[Four worlds fit](#what-fits), so by the rule and its change they are 101 to 104. Returning campaigns (wave 2)
caught before completion, of six per world, and genuine customers flagged, of 134 per world:

| World | Memory off | FakeMeko | Brought by | Genuine customers flagged, off and FakeMeko |
|---|---|---|---|---|
| 101 | 0 | 3 | a recalled pattern, 3 | 5 and 5 |
| 102 | 0 | 3 | a recalled pattern, 3 | 5 and 5 |
| 103 | 0 | 3 | a recalled pattern, 3 | 4 and 5 |
| 104 | 0 | 3 | a recalled pattern, 3 | 4 and 4 |

The four look alike. Each time memory catches the three help-desk resets (W2-01, W2-03, W2-06) and misses the
other three campaigns. No update of a wave-2 case had an exact identifier of a confirmed attack in force: 0 of
103. In wave 1, which the variant does not change, it was 33 of 116.

The words of a support call can repeat: 19 of the 120 returning campaigns in all 20 worlds use a script that wave
1 used too. The detector never reads the words.

### Is it really the search

All 20 worlds, campaigns caught before completion. In the first two columns the stress study's catches come out
again:

| | Memory off | FakeMeko | No answers | No search |
|---|---|---|---|---|
| Wave 2, of 120 | 2 | 58 | 2 | 61 |
| of which not caught without memory: by a recalled pattern | | 49 | 0 | 49 |
| by another customer's recent case | | 7 | 0 | 10 |
| by an exact identifier | | 0 | 0 | 0 |
| Wave 1, of 100 | 49 | 53 | 51 | 53 |
| Genuine customers flagged, of 2,680, before wave 3 | 76 | 83 | 76 | 83 |

- **As arm C is built, every extra catch of wave 2 comes through a search.** When all searches come back empty,
  memory adds nothing there: 2, as without it. In no world do the exact identifiers that code keeps in the
  process help in wave 2. (In wave 1 they do: 2 of the 4 extra catches.)
- **But no search is needed for it.** The detector keeps the steps of every pattern and of every case in its own
  process, to check what a search returns. Code that goes through these records itself catches 61, all 58 and 3
  more, and flags the same number of genuine customers. The 3 are other customers' cases that the search did not
  bring among its ten.
- **The search for patterns never has to choose.** Three are confirmed per world and three are asked for
  ([more on this](meko-usage.md#the-pattern-search-never-had-to-choose)). It brought 49 of the 56 extra catches,
  and every one in the four planned worlds. The search for other customers' cases does choose. It brought the
  other 7, none of them in a planned world.
- **It is nearly all one attack.** 54 of the 56 are the help-desk reset (playbook A5), 2 the phishing proxy (A2):

| Wave 2 by playbook | Campaigns | Memory off | FakeMeko |
|---|---|---|---|
| A5, help-desk reset | 60 | 1 | 55 |
| A2, phishing proxy | 20 | 1 | 3 |
| A1, credential stuffing | 20 | 0 | 0 |
| A4, SIM swap | 20 | 0 | 0 |

The split by playbook is not in the rule; it was added after the count. The stress study has 93 and 102 flagged
genuine customers, because it counts the whole month.

### What the live run can show, and what it cannot

It can show that the detector works with the real service where exact identifiers do nothing: it writes what it
learned to live Meko, asks for it days later in the simulated time, gets it back, and flags returning attackers
whom the rules miss. Each such catch names the memory on Meko that brought it.

It cannot show:

- that Meko is **needed**. A loop over the process's own records does the same or better. A system of several
  processes has to keep a shared memory outside each of them, and that is what Meko is used for here. But this
  run's agents share one process, so it does not measure that either. [Two detectors](live-second-detector.md) come
  closer: they share only Meko and a signing key. They, too, run in one process, one after the other, and
  [ran on live Meko once](live-second-detector.md#the-live-result);
- how **well** Meko's search chooses. In these four worlds it has at most three patterns to return, and is asked
  for three. A result other than FakeMeko's would come from a pattern that did not come back, or from the search
  for other customers' cases. [The pattern library](pattern-library.md) asks about choosing;
- that memory helps against **attacks in general**, or in a real bank. The simulator's returning attackers repeat
  a playbook, and of the four playbooks this memory recognises mainly one;
- anything about **the study**. These are development worlds of a variant, with rules agents, not Claude.
  [The same worlds with the study's model agents](no-reuse-model.md) have a page of their own: memory caught 50 of
  120 there, and 6 without it, with 88 and 96 of 2,680 genuine customers flagged (waves 1 and 2, the study's cutoffs).
  That lead depends on the cutoff: at 72 and 80 both catch about the same.

## The live run

`rta noreuse --live-confirm --seed <world>` runs one world. It goes the way of
[the live showcase](live-showcase-runbook.md) and has its refusals, its time window and its log, with a traffic pool of
its own. It also refuses a world whose turn has not come, or one that has a completed run.

### What fits

| World | `memory_search` and `context_search`, each | Allocation, each | `turns` | `memory_add` | Minutes, about |
|---|---|---|---|---|---|
| 101 | 174 | 218 | 173 | 176 | 54 |
| 102 | 178 | 223 | 177 | 180 | 56 |
| 103 | 151 | 189 | 150 | 153 | 47 |
| 104 | 157 | 197 | 156 | 159 | 49 |

A run starts only when the month's balance holds its allocation, a quarter more than its count. Each world makes
two datapacks. Counted with both `RTA_MEKO_METER_*` settings `false`, as in the earlier live runs.

- **December: none.** After the showcase the month holds one more run of this size, and that is world 100 with
  [two detectors](live-second-detector-runbook.md#what-december-holds).
- **January: four, worlds 101 to 104.** Our cap is 2,500 of each search, and 1,710 are reserved for the study, so
  790 are left. The four take 660, and before the last one 287 are left for its 197. A fifth would not fit. They
  may start once worlds 3, 4 and 5 of the replication are complete, or from 11 January 00:00 UTC. The contest ends
  on 18 January at 07:59 UTC. The four take about three and a half hours.
- **If the run with two detectors does not happen in December,** January holds it first and then worlds 101 to 103.

So four worlds are planned, 24 returning campaigns. If the balance turns out smaller, for example after a failed
run, the last ones do not run, and this page says so.

### The commands

On the server, in the folder of the showcase, with the same two conditions: nothing else uses the Meko account,
and `<n>` is the number of datapacks that the portal lists now. If the portal's usage page shows a count above 0
this month, add it to the last two commands: `--portal memory_search=<count>`. `<commit>` is a commit of `main`
that has this page. Not while the showcase or another run goes on in the same folder.

```sh
cd ~/live-showcase     # without that folder: the first line of the showcase's commands makes it
git fetch origin && git checkout --detach <commit> && uv sync --frozen
RUNS="$PWD/data/generated/noreuse"; mkdir -p "$RUNS"
SEED=101               # then 102, 103 and 104

uv run rta noreuse                             # the offline count and the dry run: a minute, no quota
RTA_MEKO_MODE=live uv run rta noreuse --check --seed "$SEED" --datapacks <n>   # no Meko call; every line must say ok

systemd-run --user --collect --unit=rta-noreuse --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_MEKO_MODE=live --property=RuntimeMaxSec=4h \
  --property=StandardOutput=append:"$RUNS/noreuse.log" --property=StandardError=append:"$RUNS/noreuse.log" \
  "$PWD/.venv/bin/rta" noreuse --live-confirm --seed "$SEED" --datapacks <n> --out "$RUNS"
```

The log ends with the campaigns one by one: without memory, on FakeMeko and on live Meko. Then come the memories
that brought each wave-2 catch, with their ids and decision turns, to look them up in the two datapacks it names.
`INCOMPLETE` lines say how many searches Meko did not answer and what it did not store. A failed run is not
repeated on its own. `--again "<why>"` starts the same world again and costs as much as before, so the last world
may then not fit. What the showcase's page says about its messages holds here too.

### What may be said afterwards

Only for completed runs, all of them together, every number from their own logs:

> On `<dates>` `<n>` development worlds whose returning attackers reuse no device, payee, caller number or server
> ran on live Meko with rules agents. The rules alone caught `<n>` of `<n>` returning campaigns before the harm.
> With what live Meko gave back the detector caught `<n>`; with FakeMeko it was `<n>`. No exact identifier of a
> confirmed attack was in force in any of these cases. `<n>` of the catches were help-desk resets. Genuine
> customers flagged: `<n>` without memory, `<n>` with it. Exploratory, on development worlds: not a result of the
> study.

With all four worlds the FakeMeko side is 12 of 24 against 0, and 19 genuine customers against 18, of 536. Always
with it: **the same catches are possible without Meko**, by code that goes through its own records. Name what the
logs call `INCOMPLETE`, and a failed world as failed. The numbers go on this page beside the offline ones, and
fewer catches than on FakeMeko are said the same way.

Do not say that only Meko, or only its search, can catch these attackers, that the search found the right memory
among many, or that memory stops half of all returning attackers. Before the live run, say only that this was
counted on FakeMeko.
