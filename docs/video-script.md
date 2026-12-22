# Video script (about 3 and a half minutes)

A shot-by-shot script for the submission video. It uses only offline material: the demo
(`rta demo`) on **development world 105**, the published [results](results.md) of the frozen v1 study
and the [results of the tuning runs](tuning-results.md), which include the runs on live Meko. The demo
runs rules agents on FakeMeko, so recording needs no API key and spends no Meko quota.

- **Shots 1, 9 and 11** show study results, read off [`docs/results.md`](results.md): all 120 reported
  runs, on FakeMeko, not on live Meko.
- **Shots 2 to 8** show one development world. It is an example, not a result. World 105 and its case
  W2-05 were chosen because a recalled pattern carried the catch. That is the rarer kind of catch, and
  shots 7 and 9 say so. Shot 6 is a what-if on the same world: a replay without one confirmation.
- **Shot 10** shows what ran on live Meko before the study. It is a check of the stand-in, not a
  result.

## The recorder

[`scripts/record_demo.py`](../scripts/record_demo.py) records the screen part by itself. It reads the
shots' times, the narration, the lower-third captions and the cards from this page, so an edit of
those here changes the video. The "Screen" paragraphs only describe the picture: the camera moves and
outlines are in the recorder (`film`), and so is the text of the README's loop (`GIF_STORY`).

```
uv run --with playwright playwright install chromium-headless-shell
uv run --extra ui --with playwright --with imageio-ffmpeg --with markdown-it-py python scripts/record_demo.py
```

The first command downloads a headless browser, once. The second replays world 105, starts the demo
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
uv run rta demo --prepare-only --seed 105    # the two replays, a few seconds
uv run --extra ui rta demo --seed 105        # opens http://127.0.0.1:8501 (local only); runs until Ctrl+C
```

- Use a browser window of about 1600 × 900, zoom 100%, light theme.
- The figures below are what world 105 showed when they were last checked, on 22 Dec 2026: W2-02
  blocked at step 2, 34 minutes before memory off; W2-05 blocked at step 5, 13 minutes before the harm,
  never flagged with memory off, whose score peaks at 71; W2-05 without the analyst's confirmation
  "confirmed-2": a step-up at 64 instead of a block at 76 at step 5, never flagged; genuine customers
  flagged: four with memory on, three with memory off. If the demo shows other figures, read them off the
  screen instead; do not edit the narration to sound stronger.
- Every shot has a lower-third caption that stays on the screen from its first to its last picture:
  - shots 2-5, 7 and 8: **"Development world 105 · FakeMeko · not a result"**
  - shot 6: **"What-if on development world 105 · FakeMeko · not a result"**
  - shots 1, 9 and 11: **"Frozen v1 study · worlds 3-22 · FakeMeko, not live Meko"**
  - shot 10: **"Tuning worlds 0-1 · live Meko · a check, not a result"**

## Shots

Times are cumulative. The narration is about 400 words, and more when the numbers are spoken: "108 of
120" is nine words. With the numbers counted that way, no shot is faster than 125 words a minute,
which leaves time to breathe between the sentences.

Four cards belong to the shots. All but the start card show two figures as bars; the end card has the
result card's bars under its sentence:

- **Start card** (0:00-0:03, inside shot 1): "Fraud-detection agents that share a memory on Meko, to recognise attack rings when they come back."
- **Result card** (0:03-0:17, inside shot 1): "Returning attack campaigns caught before the harm: 108 of
  120 with shared memory, 75 of 120 without shared memory. On 20 synthetic worlds, with FakeMeko, a
  stand-in for Meko."
- **New-attacks card** (inside shot 9, with the words "Against new attacks"): "New attack campaigns caught
  before the harm: 2 of 100 with shared memory, 10 of 100 without shared memory. The same 20 synthetic
  worlds, with FakeMeko."
- **End card** (3:18-3:24, all of shot 11): "Attackers come back. Now the detector remembers them.
  github.com/surovytobias7/remember-the-attacker"

### 1. The result (0:00-0:17)

**Screen:** the start card, then the result card. Its bars appear when their figures are spoken; its note
about the synthetic worlds and FakeMeko is there from the start.

**Narration:** "Attackers come back. On synthetic worlds, with shared memory, our detector caught 108
of 120 returning campaigns before the harm. Without memory, 75. FakeMeko stood in for Meko." (28 words)

### 2. What you are looking at (0:17-0:38)

**Screen:** the demo's title, its opening paragraph and the line under it ("Replay of development
world 105 ..."), as large as the picture allows: make the window narrow (about 560 px), zoom in and
crop the recording to them. Then the top of the page in a wide window: the sidebar with memory off and
memory on, and the four figures with the note that the first three are the evaluator's view.

**Narration:** "Four agents watch logins, devices, transactions and support contacts. They share what
they see through Meko. When an analyst confirms an attack, memory keeps its pattern. Here is one
development world, replayed twice: memory off and memory on. An example, not a result." (43 words)

### 3. The easy case: the same phone (0:38-0:59)

**Screen:** tab "From wave 1 to wave 2", the picker "Campaign on the timeline" set to W2-02, and its
chart. Laid over the chart is what the login agent saw at step 2: a device already used by another
account. It is the phone of the confirmed campaign W1-01; the demo does not name that campaign here, so
the recorder checks it in the world's labels. Point at the orange line (memory on), which blocks at
step 2, then at the blue dotted line (memory off), which blocks only at the cash-out, with the row of
W2-02 from the table on the tab "Memory on vs off": 34 minutes, "exact identifier". End on the decision
trace: the identifier is "looked up in process, not by search", so not in Meko.

**Narration:** "First, the easy case. Eleven days after a confirmed attack, its phone shows up at
another customer. Memory blocks at step 2. Without memory, the block comes 34 minutes later, at the
cash-out. No search needed: the phone is an exact identifier." (42 words)

### 4. The hard case: only the steps are the same (0:59-1:24)

**Screen:** the same tab with its own story, W2-05: the box "Why this case?", the four story cards and
the green box, which ends with "No exact identifier of a confirmed attack matched by then". Then the
timeline: memory on blocks at step 5, where it matches pattern-2. The header's "13 min" is laid over
the chart while it is spoken. End on memory off's last point, 71, one point under the cutoff of 72.

**Narration:** "The next day, the same crew returns and reuses nothing: no device, no payee, no network
address. But its steps follow a confirmed attack. Memory recognises them, and blocks 13 minutes before
the harm. Memory off never flags this case. Its score peaks at 71, one point under the cutoff."
(50 words)

### 5. Why? The decision trace (1:24-1:44)

**Screen:** start on "Why? The decision trace" at step 5. Keep everything above this heading out of the
picture, because the step table just above it shows an outcome without its "(evaluator)" header. Then
memory on's "Memories used": code accepted 1 of 11 recalled memories. Three of the 11 are patterns:
pattern-2 is verified, the other two are rejected. The other eight are signals that are only listed. End
on "the search score plays no part".

**Narration:** "How did memory know? The detector searched it, and three patterns came back. Code
checked each one against the steps of this case. It accepted one and rejected two. The search score
plays no part. Every decision keeps such a trace." (41 words)

### 6. What if the analyst had not confirmed it? (1:44-1:56)

**Screen:** the first tab with the switch **confirmed-2** off (sidebar, "Analyst confirmations"; see
[`docs/ui.md`](ui.md#what-you-can-try-in-one-minute)): its heading with the evaluator's-view line, the
summary, and the two boxes side by side at step 5: 76 and a block with all confirmations, 64 and a
step-up without confirmed-2. The demo replays the world with the shorter analyst feed; it does not
filter the results.

**Narration:** "What if the analyst never confirmed the earlier attack? In that replay, the block is gone: the
score is 64, not 76." (22 words)

### 7. The honest note (1:56-2:11)

**Screen:** the box "Why this case?" as large as the picture allows: why the case was chosen, the
split of the pilot's 30 extra catches (22 exact identifiers, 7 recalled patterns, 1 shared signal)
and what memory cost here, one more genuine customer flagged.

**Narration:** "We chose this case to show recall. It is the rarer kind: most extra catches have an
exact identifier. And memory has a price: here, one more genuine customer flagged." (30 words)

### 8. How the demo uses Meko (2:11-2:33)

**Screen:** tab "Meko context". Start on "What the system learned, and who confirmed it": its four
boxes (the analyst's confirmation, the pattern card that code wrote to the knowledge base, the later
case that matched the pattern, the cases with no confirmed pattern behind them), the table of the
three cards and the line "Explanation only". Then fade to the table "How Meko is used". Only the demo
writes the cards, the playbooks and the case files, on FakeMeko; every arm of the study ran without
them. The shot has no time for the section "What our agents could not find" (a gap is not a missed
attack: the arm cannot know that).

**Narration:** "This is how the demo uses Meko. The analyst confirms an attack. Code writes a pattern,
and a card that explains it. A later case that matches names the card. The card changes no score. Meko
also keeps signals, playbooks, conversation turns and case files." (45 words)

### 9. What the study found (2:33-3:05)

**Screen:** [`docs/results.md`](results.md): the table "What memory evidence the catches had" and the
point "What this means for the use of Meko" under it: a list kept next to the detector gives an exact
identifier without Meko, and in 3 of the 35 only the recall had found something. The page adds that an
identifier in the case is no proof that it caused the catch, so do not say that the list or the recall
"did" the work. Then the first point of "In short" with both false-alarm rates (C with memory, A
without), then the new-attacks card.

**Narration:** "In the study, 35 campaigns were caught early only with memory. 30 had an exact
identifier, 3 a recalled pattern instead, 2 neither. For a bank: a plain list of confirmed attacks matches
most of them. In a few, only recall found something. False alarms stayed about the same. Against new
attacks, memory did not help: 2 of 100 caught, against 10 without it." (64 words)

### 10. What ran on live Meko (3:05-3:18)

**Screen:** [`docs/tuning-results.md`](tuning-results.md) from its title to the table of the cutoffs, in
a narrow column so that the table is large. Point at arm C's row on live Meko, then at the two tuning
worlds, then at the counts of arm C on FakeMeko and on live Meko, which are equal. End on "not a result
of the study".

**Narration:** "The memory arm also ran on live Meko, on two tuning worlds, with the same counts as on
FakeMeko. That is a check, not a result." (26 words)

### 11. What to remember (3:18-3:24)

**Screen:** the end card: the sentence, the result card's two bars with their note about the synthetic
worlds and FakeMeko, and the address of the repository.

**Narration:** "Attackers come back. Now the detector remembers them." (8 words)

## One more sentence after the January run

A replication on live Meko, study worlds 3-5, is planned for January 2027 ([runbook](live-january.md)).
The video does not mention it, because that sentence would be out of date when the video is watched. When
[`docs/results.md`](results.md) has the outcome, one sentence can follow at the very end of shot 10, after
"That is a check, not a result.":

- **At most 10 words**, counted as they are spoken, which take 5 more seconds. Shot 10 then runs
  3:05-3:23 and the end card 3:23-3:28, so the video stays under 3:30.
- For example: "In January, three study worlds also ran on live Meko." Say only what the page says, name
  only the worlds that finished, and say so when the live counts were worse.
- Change in this page shot 10's narration, word count and "Screen" paragraph, the times of shots 10 and 11
  and of the end card, and shot 10's caption, which names only the tuning worlds (the rules below and
  `tests/test_video_script.py` repeat it). The introduction and two of the rules below also say that shot
  10 shows only the tuning worlds and the runs of December. In the recorder, `FIGURES` needs a row that
  ties the sentence to its page, and `film` can show that page.

## Rules for the recording

- Run only development worlds 100-119. Other worlds appear only in published text and figures: the
  reported worlds in shots 1, 9 and 11, read off [`docs/results.md`](results.md), and the tuning worlds
  in shot 10, read off [`docs/tuning-results.md`](tuning-results.md). Never enter a seed from 2 to 22 into
  a command or the demo, and never generate or replay a reported world for the recording.
- Do not show any panel that runs live Meko, a model, or reads a settings file. The demo needs none.
  Shot 10 shows a page with the counts of runs that ended on 16 December 2026.
- Where a picture of the demo shows a campaign, crew, ring or outcome, keep an evaluator mark in it:
  "evaluator's view", "(evaluator)" or "evaluator's choice". The cards and the results pages (shots 1, 9, 10
  and 11) show published totals; their captions say where these come from.
- Every shot keeps its lower-third caption: "Development world 105 · FakeMeko · not a result" in shots
  2-5, 7 and 8, "What-if on development world 105 · FakeMeko · not a result" in shot 6, "Frozen v1 study ·
  worlds 3-22 · FakeMeko, not live Meko" in shots 1, 9 and 11, "Tuning worlds 0-1 · live Meko · a check, not
  a result" in shot 10.
- Do not say or imply that the study's results come from live Meko, and keep the wave-3 result (fewer
  caught than without memory) in the narration.
- Keep the honest note: this case was chosen to show recall, and exact identifiers carry most of
  memory's extra catches.
- Do not call a wave-2 campaign "the same attacker coming back" unless the evaluator's view says
  it is the same crew. On world 105 it says so: one crew ran W2-02 and W2-05, and both confirmed
  campaigns that they resemble.
