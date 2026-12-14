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
- The figures below are what world 100 shows at the time of writing (see
  [`docs/ui.md`](ui.md), "The showcase campaign"). If the demo shows other figures, read them off
  the screen instead; do not edit the narration to sound stronger.

## Shots

Times are cumulative. The narration is about 330 words, about 2 minutes 20 seconds at a calm pace.

### 1. The problem (0:00-0:20)

**Screen:** the demo's title and opening paragraph, then slowly scroll to the four header figures.

**Narration:** "Account takeovers are run by crews and rings, and rings come back. The same phone,
the same mule account, the same help-desk script, on a new victim a week later. But each channel
sees only part of an attack, and most detectors forget what the analyst confirmed. Remember the
Attacker gives four channel agents a shared memory on Meko."

### 2. What you are looking at (0:20-0:35)

**Screen:** the sidebar (development world 100, memory off and memory on, the action legend), then
the blue notice "Wave 3 is held out until the tuning freeze".

**Narration:** "This is a replay of a synthetic bank, development world 100. The same detector runs
twice: memory off, and memory on. Rules agents, FakeMeko, no live calls. The third attack wave is
hidden: it is held out for the final evaluation. This is a development world, not a result."

### 3. Wave 1: the analyst confirms an attack (0:35-0:55)

**Screen:** tab "From wave 1 to wave 2". Hold on the first two story cards: the confirmed wave-1
campaign and the analyst's confirmation.

**Narration:** "In week one, a help-desk takeover hits a customer. The analyst confirms it. Memory
on turns the confirmed events into a pattern: its steps go to Meko, its identifiers, like the
device, stay in process for exact lookups."

### 4. Wave 2: memory recognises the pattern (0:55-1:25)

**Screen:** the third and fourth story cards, then the timeline chart. Point at the orange line
(memory on) jumping to a block at step 3, the vertical line "memory on matches pattern-1", and the
blue dotted line (memory off) staying low until the cash-out.

**Narration:** "A week later, a credential-stuffing takeover on another customer uses the same
phone. Memory on recognises it as confirmed pattern-1 and blocks at step 3, fifty-nine minutes and
four steps before memory off, which first flags the cash-out itself. The evaluator's view, read
only after the run, adds an honest detail: this is another crew of the same ring, sharing the
ring's phone. Memory recognised the phone, not 'the same attacker'."

### 5. Why? The decision trace (1:25-1:50)

**Screen:** scroll to "Why? The decision trace" at step 3. Show memory on's column: the guard
("Block allowed: a verified confirmed-pattern match"), the pattern-match sentence, the four channel
agents' observations, and the "Memories used" table with its verification verdicts.

**Narration:** "Every decision explains itself. Here: the guard allows a block because a confirmed
pattern matched. The four channel agents' observations, the memories recalled, and whether code
verified each one. Search scores never count. A recalled memory counts only after code checks it
against the case."

### 6. Meko context (1:50-2:10)

**Screen:** tab "Meko context". Show the "How Meko is used" table and the bar chart of Meko calls
per tool, then the case section opened on the showcase case, with one update expanded (memory
reads with "✓ accepted" or "✗ not accepted", memories written, the conversation turn and the case
file).

**Narration:** "Here is how the detector uses Meko: shared signals, confirmed-pattern search, a
fraud-playbook knowledge base, one conversation turn per decision and a case file per update. For
any case you can see what it read, what code accepted, and what it wrote."

### 7. Trace walkthroughs (2:10-2:25)

**Screen:** the walkthrough Markdown: scroll past the headings of the three walkthroughs (the
case caught earlier, a genuine customer stepped up or held, a cross-channel case) and stop on the
heading "Evaluator's view (ground truth, never seen by the detector)".

**Narration:** "The walkthroughs are generated from the run files, not written by hand. Each keeps
the detector's view apart from the ground truth. One shows a false alarm on a genuine customer,
because memory has costs too."

### 8. How it will be judged (2:25-2:45)

**Screen:** [`docs/submission.md`](submission.md), section "The evaluation, and why it is
rigorous", then the empty "Results (filled after the freeze)" section.

**Narration:** "The evaluation was preregistered before any arm existed. Cutoffs are fitted on two
tuning worlds and frozen. The results come from twenty fresh worlds that do not exist until the
freeze, tested world by world with a false-alarm guard, plus a poisoning test of memory governance.
Final results in January."

## Rules for the recording

- Show only development worlds 100-119. Never type a seed from 2 to 22 anywhere, on screen or off.
- Do not show any panel that runs live Meko, a model, or reads a settings file. The demo needs none.
- Keep every "evaluator's view" label visible when showing campaigns, crews, rings or outcomes.
- Say "development world" or "not a result" whenever a number is on screen.
- Do not call a wave-2 campaign "the same attacker coming back" unless the evaluator's view says
  it is the same crew. On world 100 it is another crew of the same ring.
