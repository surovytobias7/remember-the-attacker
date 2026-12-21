# Video script (2-3 minutes)

A shot-by-shot script for the submission video. It uses only offline material: the demo
(`rta demo`) on **development world 100**, the trace walkthroughs (`rta walkthrough`) over the
demo's two replays, and the published [results](results.md) of the frozen v1 study. The demo and
the walkthroughs run rules agents on FakeMeko, so recording needs no API key and spends no Meko
quota. Shots 2-7 show a development world, not a result; only shot 8 shows study results, read off
[`docs/results.md`](results.md) (all 120 reported runs on FakeMeko, not live Meko).

## Before recording

```
uv sync --extra ui
uv run rta demo --prepare-only --seed 100    # the two replays, a few seconds
uv run rta walkthrough data/generated/demo/demo-seed-100-memory-patterns-rules data/generated/demo/demo-seed-100-memory-off-rules --out data/generated/walkthroughs-seed-100.md
uv run --extra ui rta demo --seed 100        # opens http://127.0.0.1:8501 (local only); runs until Ctrl+C
```

- Use a browser window of about 1600 × 900, zoom 100%, light theme.
- Open the walkthrough Markdown in an editor with a Markdown preview, or use the demo's own
  "Show the walkthroughs here" expander on the Meko context tab.
- The figures below (W2-02 blocked at step 3, 59 minutes and four steps before memory off; genuine
  customers flagged: five with memory on, four with memory off) are what world 100 showed when they
  were last checked, on 21 Dec 2026. If the demo shows other figures, read them off the screen
  instead; do not edit the narration to sound stronger.
- Add one lower-third caption, **"Development world 100 · FakeMeko · not a result"**, and keep it on
  screen in shots 2-7, whenever a number can be seen. In shot 8 replace it with **"Frozen v1 study ·
  worlds 3-22 · FakeMeko, not live Meko"**.

## Shots

Times are cumulative. The narration is about 330 words, about 2 minutes 25 seconds at a calm pace
of about 135 words a minute; the shots last 2 minutes 45 seconds, at most about 130 words a minute in any shot, which leaves room for pauses.

### 1. The problem (0:00-0:17)

**Screen:** the demo's title and opening paragraph only (no figures yet). In a 1600 × 900 page the
four header figures already show at the bottom edge: crop or zoom the recording to the title.

**Narration:** "Account takeovers are run by crews and rings, and rings come back with the same
phone or the same mule account. Each channel sees only part of an attack, and most detectors forget
what the analyst confirmed." (37 words)

### 2. What you are looking at (0:17-0:40)

**Screen:** the sidebar (development world 100, memory off and memory on, the action legend), then
the blue notice that wave 3 is held out of the demo (the demo shows waves 1 and 2 only; the
notice points to the results for wave 3). The lower-third caption appears.

**Narration:** "Remember the Attacker gives four channel agents a shared memory on Meko. This is a
replay of a synthetic bank, development world 100, run twice: memory off and memory on. Rules
agents on FakeMeko. The demo hides the third attack wave. A development world, not a result."
(47 words)

### 3. Wave 1: the analyst confirms an attack (0:40-0:56)

**Screen:** tab "From wave 1 to wave 2". Hold on the first two story cards: the confirmed wave-1
campaign and the analyst's confirmation.

**Narration:** "In wave 1, a help-desk takeover hits a customer, and the analyst confirms it.
Memory on turns it into a pattern: its steps go to Meko, its identifiers, like the device, stay in
process." (34 words)

### 4. Wave 2: memory recognises the pattern (0:56-1:26)

**Screen:** the third and fourth story cards, then the timeline chart. Point at the orange line
(memory on) reaching a block at step 3 and the vertical line "memory on matches pattern-1". Then
the blue dotted line (memory off): it rises into the step-up band but flags only at the cash-out.

**Narration:** "Twelve days later, a credential-stuffing takeover on another customer uses the same
phone. Memory on recognises confirmed pattern-1 and blocks at step 3. Memory off asks for step-ups
but first flags the cash-out itself, fifty-nine minutes later. The evaluator's view adds an honest
detail: this is another crew of the same ring, sharing its phone. Memory recognised the phone, not
the same attacker." (63 words)

### 5. Why? The decision trace (1:26-1:46)

**Screen:** scroll to "Why? The decision trace" at step 3. Show memory on's column: the guard
("Block allowed: a verified confirmed-pattern match"), the pattern-match sentence, the four channel
agents' observations and the "Memories used" table with its verification verdicts. Here the table
lists six recalled memories and code accepted none ("listed only" or "rejected"): pattern-1 was
matched by the device's exact identifier, looked up in process, not by search.

**Narration:** "Every case update explains itself: why the guard allows a block, what each channel
agent saw, which memories were recalled, and whether code verified each one. Search scores never
count." (30 words)

### 6. Meko context (1:46-2:06)

**Screen:** tab "Meko context". Show the "How Meko is used" table and the bar chart of Meko calls
per tool, then the case section opened on the showcase case with one update expanded (memory reads,
memories written, the conversation turn and the case file). Every hit of this case reads
"✗ not accepted" (see shot 5). To show a "✓ accepted" as well, pick case-0035 and open its update 4.

**Narration:** "Here is how the detector uses Meko: shared signals, confirmed-pattern search, one
conversation turn per case update, and in this demo a playbook knowledge base and case files. For
any case: what it read, what code accepted, what it wrote." (40 words)

### 7. Trace walkthroughs (2:06-2:20)

**Screen:** the walkthrough Markdown: scroll past the headings of the three walkthroughs (the case
caught earlier, a genuine customer blocked, a cross-channel case) and stop on the heading
"Evaluator's view (ground truth, never seen by the detector)" of the second. The narration's two
figures are the header's "Genuine customers flagged" (5 of 139, +1 vs memory off).

**Narration:** "The walkthroughs are generated from the run files, never written by hand. One shows
a false alarm on a genuine customer: here memory on flags five, memory off four." (29 words)

### 8. What the study found (2:20-2:45)

**Screen:** [`docs/results.md`](results.md): the "In short" list, then the chart of campaigns caught
before the harm per wave and arm. The shot-8 lower-third caption replaces the development one.

**Narration:** "The evaluation was preregistered and frozen. On twenty fresh FakeMeko worlds, shared
memory caught 108 of 120 returning campaigns early, against 75 without it, at about the same
false-alarm rate. Against new attacks it caught fewer: 2 of 100 against 10. Live replication is
planned for January." (47 words)

## Rules for the recording

- Run and show only development worlds 100-119. Reported-world figures appear only as the published
  [`docs/results.md`](results.md) page in shot 8. Never type a seed from 2 to 22 anywhere, on screen
  or off, and never generate or replay a reported world for the recording.
- Do not show any panel that runs live Meko, a model, or reads a settings file. The demo needs none.
- Keep every "evaluator's view" label visible when showing campaigns, crews, rings or outcomes.
- Whenever a number is on screen, the lower-third caption "Development world 100 · FakeMeko · not a
  result" is visible (shots 2-7), the caption "Frozen v1 study · worlds 3-22 · FakeMeko, not live
  Meko" in shot 8, and shot 1 shows no figures.
- Do not say or imply that the results come from live Meko, and keep the wave-3 result (fewer
  caught than without memory) in the narration.
- Do not call a wave-2 campaign "the same attacker coming back" unless the evaluator's view says
  it is the same crew. On world 100 it is another crew of the same ring.
