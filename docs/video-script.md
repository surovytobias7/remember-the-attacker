# Video script (2-3 minutes)

A shot-by-shot script for the submission video. It uses only offline material: the demo
(`rta demo`) on **development world 100** and the trace walkthroughs (`rta walkthrough`) over the
demo's two replays. Both run rules agents on FakeMeko, so recording needs no API key and spends no
Meko quota. The video makes no claim about results: the reported worlds do not exist before the
tuning freeze, and every figure on screen is from a development world.

## Before recording

```
uv sync --extra ui
uv run --extra ui rta demo --seed 100        # opens http://127.0.0.1:8501 (local only)
uv run rta walkthrough data/generated/demo/demo-seed-100-memory-patterns-rules \
                       data/generated/demo/demo-seed-100-memory-off-rules \
                       --out walkthroughs-seed-100.md
```

- Use a browser window of about 1600 × 900, zoom 100%, light theme.
- Open the walkthrough Markdown in an editor with a Markdown preview, or use the demo's own
  "Show the walkthroughs here" expander on the Meko context tab.
- The showcase figures below (W2-02 blocked at step 3, 59 minutes and four steps before memory off)
  are what world 100 showed at the time of writing. If the demo shows other figures, read them off
  the screen instead; do not edit the narration to sound stronger.
- Add one lower-third caption, **"Development world 100 · FakeMeko · not a result"**, and keep it on
  screen from shot 2 to the end, whenever a number can be seen.

## Shots

Times are cumulative. The narration is about 320 words, about 2 minutes 25 seconds at a calm pace
of about 135 words a minute; the shots last 2 minutes 40 seconds, at most about 130 words a minute in any shot, which leaves room for pauses.

### 1. The problem (0:00-0:17)

**Screen:** the demo's title and opening paragraph only (no figures yet).

**Narration:** "Account takeovers are run by crews and rings, and rings come back with the same
phone or the same mule account. Each channel sees only part of an attack, and most detectors forget
what the analyst confirmed." (37 words)

### 2. What you are looking at (0:17-0:40)

**Screen:** the sidebar (development world 100, memory off and memory on, the action legend), then
the blue notice "Wave 3 is held out until the tuning freeze". The lower-third caption appears.

**Narration:** "Remember the Attacker gives four channel agents a shared memory on Meko. This is a
replay of a synthetic bank, development world 100, run twice: memory off and memory on. Rules
agents on FakeMeko. The third attack wave stays hidden for the final evaluation. A development
world, not a result." (50 words)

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
agents' observations and the "Memories used" table with its verification verdicts.

**Narration:** "Every case update explains itself: why the guard allows a block, what each channel
agent saw, which memories were recalled, and whether code verified each one. Search scores never
count." (30 words)

### 6. Meko context (1:46-2:06)

**Screen:** tab "Meko context". Show the "How Meko is used" table and the bar chart of Meko calls
per tool, then the case section opened on the showcase case with one update expanded (memory reads
with "✓ accepted" or "✗ not accepted", memories written, the conversation turn and the case file).

**Narration:** "Here is how the detector uses Meko: shared signals, confirmed-pattern search, one
conversation turn per case update, and in this demo a playbook knowledge base and case files. For
any case: what it read, what code accepted, what it wrote." (40 words)

### 7. Trace walkthroughs (2:06-2:20)

**Screen:** the walkthrough Markdown: scroll past the headings of the three walkthroughs (the case
caught earlier, a genuine customer stepped up or held, a cross-channel case) and stop on the heading
"Evaluator's view (ground truth, never seen by the detector)" of the second.

**Narration:** "The walkthroughs are generated from the run files, never written by hand. One shows
a false alarm on a genuine customer: detectors have costs too." (25 words)

### 8. How it will be judged (2:20-2:40)

**Screen:** [`docs/submission.md`](submission.md), section "The evaluation, and why it is
rigorous", then the empty "Results (filled after the freeze)" section.

**Narration:** "The evaluation was preregistered. Cutoffs will be fitted on two tuning worlds and
frozen. Then twenty fresh worlds, which do not exist yet, are run on FakeMeko and tested world by
world with a false-alarm guard, plus a poisoning test. Results in January." (43 words)

## Rules for the recording

- Show only development worlds 100-119. Never type a seed from 2 to 22 anywhere, on screen or off.
- Do not show any panel that runs live Meko, a model, or reads a settings file. The demo needs none.
- Keep every "evaluator's view" label visible when showing campaigns, crews, rings or outcomes.
- Whenever a number is on screen, the lower-third caption "Development world 100 · FakeMeko · not a
  result" is visible (shots 2-8), and shot 1 shows no figures.
- Do not call a wave-2 campaign "the same attacker coming back" unless the evaluator's view says
  it is the same crew. On world 100 it is another crew of the same ring.
