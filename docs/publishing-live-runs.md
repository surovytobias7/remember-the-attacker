# From a completed live run to its published result

For the coordinator. Three live runs outside the study start by themselves once Meko makes datapacks again. This page
is the way from "run completed" to a pull request, for each of them. All of it is offline: no Meko call, no key, no
quota.

| Run | Its page, which gets the result | The results file |
|---|---|---|
| `rta showcase` | [`live-showcase.md`](live-showcase.md) | `docs/results/showcase-live.json` |
| `rta secondlive` | [`live-second-detector.md`](live-second-detector.md) | `docs/results/second-live.json` |
| `rta library` | [`pattern-library.md`](pattern-library.md) | `docs/results/library-live.json` |

One pull request per run, as soon as it is complete. They do not depend on each other. The submission is due on 17
January, 23:59 PT (18 January, 07:59 UTC).

## The steps

1. **Is it complete?** The run's log on the server ends with `written to <folder>`, and that folder's `live.json` says
   `"status": "completed"`. `rta live runs` lists it as completed. If it failed, see [below](#if-a-run-failed).
2. **A new branch** from the latest `main`, in a worktree of its own. Not in `~/live-showcase`: that folder stays at
   the commit that the runs use, which can be older than this command.
3. **Write the result.** `<run>` is the run's own folder, for example `showcase-105-20261228T090000Z-1a2b3c`:

   ```sh
   uv sync --frozen
   uv run rta publish ~/live-showcase/data/generated/showcase/<run>   # after rta showcase
   uv run rta publish ~/live-showcase/data/generated/second/<run>     # after rta secondlive
   uv run rta publish ~/live-showcase/data/generated/library/<run>    # after rta library
   ```

   It reads the run's `live.json`, and writes the results file and two marked places of the page: the sentence that
   says it has not run, and the section "The live result". The same command again writes the same files.
4. **Read both.** Is every number the one in the run's log? Does the text still read right if a number is bad? Never
   edit the section or the file by hand: a test builds the section again from the file.
5. **Change the sentences** of [the table below](#which-sentences-change) for this run. Take numbers only from the
   section just written.
6. **Add an entry** `docs/protocol-changes/<date>-<branch>.md` ([how](protocol-changes/README.md)): what ran, once,
   outside the study, and that no arm, rule, cutoff or reported number changes.
7. **Check:** `uv run pytest -m "not live" -q`, `uv run ruff check .` and `uv run ruff format --check .`. Then the
   draft pull request and its review, as [`AGENTS.md`](../AGENTS.md) says.

## Which sentences change

A sentence in quotation marks is in the file today and becomes untrue. "Add" is a sentence that becomes true.
`git grep` finds each. The replacement says what the section says, also when that is worse than on FakeMeko.

### After `rta showcase`

| File | Now | After |
|---|---|---|
| `README.md` | nothing becomes untrue | Add under "On live Meko": "On `<date>` one development world ran on live Meko with rules agents and every extra on: case files, playbooks and pattern cards ([what it stored](docs/live-showcase.md#the-live-result); a demonstration, **not a result**)." Leave out what the section calls INCOMPLETE. |
| `docs/submission.md` | nothing becomes untrue | Add the section's quoted sentence to "What ran on live Meko", with a link to it. |
| `docs/meko-usage.md` | "The pipeline has not used these three on live Meko yet" | It did once, in the showcase: a link. Not for a part that is INCOMPLETE. |
| `docs/meko-usage.md` | "of all three is prepared and has not run" | It ran on `<date>`. |
| `docs/meko-usage.md` | "FakeMeko only, no live upload through the gateway yet" | The numbers of playbooks and cards indexed. |
| `docs/meko-usage.md` | "FakeMeko only, its self-learning tools modelled from the recorded replies, no live run" | The searches found in Meko's log. Unchanged for a run `--without-gaps`. |
| `docs/meko-usage.md` | "(demo only, off in every arm), FakeMeko tests only" | The number of case files stored. |
| `docs/meko-usage.md` | "(demo only), FakeMeko tests only" | The number of token records, 0 tokens each. |
| `docs/detection.md` | "which has not run live yet" | It ran on `<date>`. |
| `docs/playbooks.md` | "which is prepared but has not run live. So far no card has been uploaded to live Meko." | It ran, and `<n>` cards were indexed. |
| `docs/playbooks.md` | "No live upload has been made from this code." | One run made them. |
| `docs/playbooks.md` | "Pattern cards have run on FakeMeko only." | The same. |
| `docs/retrieval-gaps.md` | "So it has run on FakeMeko only, never on live Meko." | It ran once. Unchanged for a run `--without-gaps`. |

If the run used the event store on AMP and the section says so, the row "AMP Postgres" of `docs/meko-usage.md` changes
too: "the detector's AMP run is still to be measured". If the store stopped, say nothing of the database anywhere.

### After `rta secondlive`

| File | Now | After |
|---|---|---|
| `README.md` | "Neither it nor the forgery has been tried on live Meko." | "On live Meko it ran once ([result](docs/live-second-detector.md#the-live-result))." If the planted pattern never came back or its part ended early, add: "the forgery was not shown there". |
| `README.md` | nothing else | Add under "On live Meko": "On `<date>` a second detector that shared only Meko and a key with the first caught `<n>` of 6 returning attackers on live Meko, and `<n>` on FakeMeko (one development world, fixed rules; **not a study result**)." |
| `docs/submission.md` | "study and in `rta run`, and has run on FakeMeko only." | Off in the study and in `rta run`; it ran on live Meko once: the section's quoted sentence, with a link. |
| `docs/meko-usage.md` | "That mode is off in the study and in `rta run`, and has run on FakeMeko only." | The same. |
| `docs/second-detector.md` | "**It has not run on live Meko.**" | One world of it ran there: a link. The counts of that page stay FakeMeko's. |
| `docs/shared-memory.md` | "It has not run on live Meko: everything here is tested on FakeMeko." | One live run: a link. |
| `rta/ui/two_detectors.py` | "**It has not run on live Meko.** FakeMeko finds a memory the moment it is written, and never fails." | "**This demo runs on FakeMeko,** which finds a memory the moment it is written, and never fails." |

"[A second detector with Claude agents](second-detector-model.md)" and its numbers stay FakeMeko's everywhere: the live
run has rules agents and one world.

### After `rta library`

| File | Now | After |
|---|---|---|
| `README.md` | nothing becomes untrue | Nothing to add: the README does not speak of the library. |
| `docs/submission.md` | nothing becomes untrue | That the study's search "never had to choose" stays true. Add the section's quoted sentence to "What ran on live Meko", with a link. |
| `docs/meko-usage.md` | "asks a library of up to 60 patterns, on FakeMeko only so far" | It asked live Meko once: a link. |
| `docs/results.md` | "on development worlds and FakeMeko only" | On development worlds, and once on live Meko. |

## If the numbers are bad

They are published the same way: the runs' pages promise it. The section says "fewer than on FakeMeko", lists each
attack that was missed, says when the planted pattern never came back, and names everything the run calls INCOMPLETE.
Do not soften it, do not start the run again for a better number, and do not add a reason that the files do not give.

## If a run failed

`rta publish` refuses it. Its page is still told, by hand, in one sentence after the one that says it has not run:
the day, that it failed, and the reason of `rta live runs` in plain words, without an id. Whether to start it again
is on the run's page. If a later start completes, the section says that it was not the first, and that sentence stays.

## If `rta publish` refuses

Nothing was written. The message names the place in `live.json`, not the value.

| It says | What to do |
|---|---|
| `the run failed` | [Above](#if-a-run-failed). |
| `live.json does not say that the run completed` | `rta live runs` decides. If it says completed, the last write of `live.json` failed: ask the owner, and do not edit the file. |
| `the run did not use live Meko` | It is a dry run. |
| `has a field that this command does not know`, `lacks the field`, `is not of the form that may be published` | Look at the value on the server. If it is harmless, for example an INCOMPLETE line in new words, add its form to [`rta/detect/publish_live.py`](../rta/detect/publish_live.py) with a test, in the same pull request. If it is a key, a path or an address, stop and tell the owner. |
| `the text to publish holds what looks like` | The same. |
| `holds another run already` | A result is published once. Ask the owner before anything is replaced. |

## What it publishes

A list of allowed fields, each with a form that its value must have. Published are the run's id, its start and length,
counts, ids of the simulated world, and for each catch of `rta secondlive` the id of the memory on Meko that it rests
on, as [that page](live-second-detector.md#the-rule) announced before the run. Not published, and refused if found
in the text: datapack ids and names, conversations, the server's folders, the reason given for another start, anything
like a key or an email address. The reason why a database stopped is left out of its INCOMPLETE line.

**What a run's file does not hold:** the showcase's file has no numbers of FakeMeko but the count of events decided
otherwise, and the file of the two detectors has none for the planted pattern. The command has those of the dry run,
and a test counts them again. The showcase's file also does not say why a case is not among those stopped on a
recalled pattern alone; its `trace.jsonl` does.

## A rehearsal

With a dry run in place of a live one, into another folder. The files and the text say REHEARSAL, and `docs/` is
refused as the folder:

```sh
uv run rta showcase --out data/generated/rehearsal/runs
uv run rta publish data/generated/rehearsal/runs/<run> --rehearsal data/generated/rehearsal
```

The same with `rta secondlive` and `rta library`. [`tests/test_publish.py`](../tests/test_publish.py) does it for all
three, with worse, missing and incomplete results, and with a key, a path and an id planted in the file.
