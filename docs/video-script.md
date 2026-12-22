# Video script (2-3 minutes)

A shot-by-shot script for the submission video. It uses only offline material: the demo
(`rta demo`) on **development world 100**, the trace walkthroughs (`rta walkthrough`) over the
demo's two replays, and the published [results](results.md) of the frozen v1 study. The demo and
the walkthroughs run rules agents on FakeMeko, so recording needs no API key and spends no Meko
quota. Shots 2-7 show a development world, not a result; only shot 8 shows study results, read off
[`docs/results.md`](results.md) (all 120 reported runs on FakeMeko, not live Meko).

## The recorder

[`scripts/record_demo.py`](../scripts/record_demo.py) records the screen part by itself. It reads the
shots' times, the narration, the lower-third captions and the cards from this page, so an edit of
those here changes the video. The "Screen" paragraphs only describe the picture: the camera moves and
outlines are in the recorder (`film`), and so is the text of the README's loop (`GIF_STORY`).

```
uv run --with playwright playwright install chromium-headless-shell
uv run --extra ui --with playwright --with imageio-ffmpeg --with markdown-it-py python scripts/record_demo.py
```

The first command downloads a headless browser, once. The second replays world 100, starts the demo
on 127.0.0.1 and writes four files to `data/generated/demo-video/` (ignored by git; `--out` changes
the folder). It stops with a message when a place of a shot is missing from the demo or a spoken
figure is not on its page, so run it again after every change to the demo. `--preview` makes only the
contact sheet; `--gif docs/images/demo.gif` also makes the README's loop again. A Linux server without
emoji fonts needs `--fonts <folder>` with Noto Color Emoji and Noto Sans Symbols 2.

| File | Use it for |
|---|---|
| `demo-clean.mp4` | **The final cut:** record your voice over this one. It has the lower-third captions but no subtitles |
| `demo.srt` | The narration with its times: read it while you speak, then upload it as the subtitles of the finished video |
| `demo-captioned.mp4` | The same pictures with the narration burned in: a complete silent video if there is no voice. Do not add the `.srt` to it, the words would show twice |
| `contact-sheet.jpg` | The start, middle and end of every shot, to check at a glance |

If you speak more slowly than the subtitles, change the times of the shot here and run the recorder
again. The rest of this page is also enough to record by hand.

## Before recording by hand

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

Times are cumulative. The narration is about 350 words, about 2 minutes 35 seconds at a calm pace
of about 135 words a minute; the shots last 2 minutes 52 seconds, at most about 130 words a minute
in any shot. Shots 5 and 8 are slower, because there is more to read on the screen.

Two cards frame the shots. Each shows the project's name and one line:

- **Start card** (0:00-0:04, inside shot 1): "Fraud-detection agents that share a memory on Meko, to recognise attack rings when they come back."
- **End card** (2:52-2:56, no narration): "github.com/surovytobias7/remember-the-attacker"

### 1. The problem (0:00-0:17)

**Screen:** the start card, then the demo's title and opening paragraph only (no figures yet), as
large as the picture allows. In a 1600 × 900 page they are small, and the introduction and the four
header figures already show below: make the window narrow (about 560 px), zoom in and crop the
recording to the title and that paragraph.

**Narration:** "Account takeovers are run by crews and rings, and rings come back with the same
phone or the same mule account. Each channel sees only part of an attack, and most detectors forget
what the analyst confirmed." (37 words)

### 2. What you are looking at (0:17-0:40)

**Screen:** the top of the page, the sidebar (development world 100, memory off and memory on, the
action legend), then the introduction and the blue notice that wave 3 is held out of the demo (the
demo shows waves 1 and 2 only; the notice points to the results for wave 3). The lower-third caption
appears.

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

**Screen:** the third story card, then the timeline chart with the evaluator's note above it. Point
at the orange line (memory on) reaching a block at step 3 and the vertical line "memory on matches
pattern-1". Then the blue dotted line (memory off): it rises into the step-up band but flags only at
the cash-out. The chart does not write out the 59 minutes, so the header's "59 min" is laid over it
while they are spoken. End on the evaluator's note (another crew of the same ring).

**Narration:** "Twelve days later, a credential-stuffing takeover on another customer uses the same
phone. Memory on recognises confirmed pattern-1 and blocks at step 3. Memory off asks for step-ups
but first flags the cash-out itself, fifty-nine minutes later. The evaluator's view adds an honest
detail: this is another crew of the same ring, sharing its phone. Memory recognised the phone, not
the same attacker." (63 words)

### 5. Why? The decision trace (1:26-1:42)

**Screen:** start on "Why? The decision trace" at step 3, with nothing above its heading in the
picture: the end of the step table is there, and it shows an outcome without its "(evaluator)"
header. Follow memory on's column: the guard ("Block allowed: a verified confirmed-pattern match"),
the pattern-match sentence, the four channel agents' observations and the "Memories used" table with
its verification verdicts. Here the table lists six recalled memories and code accepted none
("listed only" or "rejected"): pattern-1 was matched by the device's exact identifier, looked up in
process, not by search.

**Narration:** "Every case update explains itself: why the guard allows a block, what each channel
agent saw, which memories were recalled, and whether code verified each one. Search scores never
count." (30 words)

### 6. Meko context (1:42-2:13)

**Screen:** tab "Meko context". Start on "What the system learned, and who confirmed it": its four
boxes (the analyst's confirmation, the pattern card that code wrote to the knowledge base, the later
case that matched the pattern, the cases with no confirmed pattern behind them), the table of the
three cards and the line "Explanation only". Then the open card pattern-1.md under that line, with
its ordered steps. End on the table "How Meko is used". Only the demo writes the cards and records
the retrieval gaps, on FakeMeko; every arm of the study ran without them. The shot has no time for
two more sections of the tab: "What our agents could not find" (a gap is not a missed attack: the arm
cannot know that) and "A case's Meko context" (what each update read, what code accepted, what it
wrote).

**Narration:** "In this demo, when the analyst confirms an attack, code writes a pattern card to the
knowledge base, and a later case that matches names it. The card only explains: it changes no score
and no action. Here is how the detector uses Meko: shared signals, confirmed-pattern search, one
conversation turn per case update, and in this demo a playbook knowledge base and case files."
(65 words)

### 7. Trace walkthroughs (2:13-2:27)

**Screen:** the walkthrough Markdown. The file is about a thousand lines, too long to scroll through
in this shot, so the recorder's page folds each case update to its heading and lists the three
walkthroughs on top (a campaign caught earlier, a genuine customer blocked, a cross-channel case); a
line under the list says that this was changed for the video. Hold on that list, then fade to the
second walkthrough's heading "Evaluator's view (ground truth, never seen by the detector)" and what
follows it; scrolling there would show the first walkthrough's outcomes without their label. The
narration's two figures are not in the walkthrough: they are the demo header's "Genuine customers
flagged" (5 of 139, +1 vs memory off), laid over the page while they are spoken.

**Narration:** "The walkthroughs are generated from the run files, never written by hand. One shows
a false alarm on a genuine customer: here memory on flags five, memory off four." (29 words)

### 8. What the study found (2:27-2:52)

**Screen:** [`docs/results.md`](results.md): the title, the "In short" list, then the chart of campaigns
caught before the harm per wave and arm, which stays to the end. The shot-8 lower-third caption
replaces the development one.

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
