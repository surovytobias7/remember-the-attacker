Archived cut. See [the current voice track](video-script.md) for the submission.

# Video script (about 3 minutes 20 seconds)

A shot-by-shot script for the submission video. It uses only offline material: the demo
(`rta demo`) on **development world 105** and cards with published figures. The demo runs rules agents on
FakeMeko, so recording needs no API key and spends no Meko quota.

- **Shots 1, 3 to 7 and 11** show one development world. It is an example, not a result. World 105 and its
  case W2-05 were chosen because a recalled pattern carried the catch. That is the rarer kind of catch, and
  shot 7 says so. Shot 6 is a what-if on the same world: a replay without one confirmation, and
  then the replay with it again.
- **Shots 2, 9, 12 and 13** show study results, read off [`docs/results.md`](results.md): all 120 reported
  runs, on FakeMeko, not on live Meko.
- **Shot 8** shows a test on development worlds, read off
  [`docs/stress-worlds.md`](stress-worlds.md#ring-link-results-measured-13-dec-2026). It is not a study
  result.
- **Shot 10** shows what Meko does here and what of it ran on live Meko, read off the scorecard at the top of
  [`docs/meko-usage.md`](meko-usage.md#scorecard).
- **Shot 11** is a slot: pictures of Meko's own portal can take its place
  ([below](#the-slot-for-pictures-of-mekos-portal)). The video is complete without them.

## The recorder

[`scripts/record_demo.py`](../scripts/record_demo.py) records the screen part by itself. It reads the
shots' times, the narration, the lower-third captions and the cards from this page, so an edit of
those here changes the video. The "Screen" paragraphs only describe the picture: the camera moves and
outlines are in the recorder (`film`), and so is the text of the demo loop (`GIF_STORY`).

```
uv run --with playwright playwright install chromium-headless-shell
uv run --extra ui --with playwright --with imageio-ffmpeg python scripts/record_demo.py --archive
```

The first command downloads a headless browser, once. The second replays world 105, starts the demo
on 127.0.0.1 and writes four files to `data/generated/demo-video/` (ignored by git; `--out` changes
the folder). It stops with a message when a place of a shot is missing from the demo or a figure, spoken or
on a card, is not on its page, so run it again after every change to the demo.
[`tests/test_ui_recorder.py`](../tests/test_ui_recorder.py) looks for the same places, buttons and figures of
the demo without a browser. `--preview` makes only the contact sheet; `--gif docs/images/demo.gif` also makes
the demo loop again. A Linux server without emoji fonts needs `--fonts <folder>` with Noto Color Emoji and Noto Sans Symbols 2.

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

- Use a browser window of about 1100 × 900 with the sidebar closed, zoom 100%, light theme. Two places need
  a wider one, about 1600 × 900: shot 3 from "When an analyst confirms", with the sidebar open, and shot 5.
- Reload the page after shot 6: until then a green line above the tabs says that you taught the detector.
- The figures below are what world 105 showed when they were last checked, on 23 Dec 2026: W2-05 blocked at
  step 5, 13 minutes before the cash-out, never flagged with memory off, whose score peaks at 71; W2-05
  without the analyst's confirmation "confirmed-2": a step-up at 64 instead of a block at 76 at step 5, never
  flagged; W2-02 blocked at step 2, 34 minutes before the cash-out, with memory off only at the cash-out. If
  the demo shows other figures, read them off the screen instead; do not edit the narration to sound stronger.
- Every shot has a lower-third caption that stays on the screen from its first to its last picture. It says
  where the picture comes from and what it is not, so that a card need not repeat it:
  - shots 1, 3-5, 7 and 11: **"Development world 105, a chosen example · rules agents · FakeMeko · not a result"**
  - shot 6: **"What-if on development world 105 · rules agents · FakeMeko · not a result"**
  - shots 2, 9, 12 and 13: **"Frozen v1 study · 20 synthetic worlds · FakeMeko, not live Meko"**
  - shot 8: **"A test on 20 development worlds · rules agents · FakeMeko · not a study result"**
  - shot 10: **"What ran on live Meko, 8-24 December 2026 · not a study result"**

## Shots

Times are cumulative. The narration is about 370 words, and more when the numbers are spoken: "108 of
120" is nine words and "3.48" is four. With the numbers counted that way, no shot is faster than 125 words a
minute, which leaves time to breathe between the sentences.

Six cards fill six of the shots. Four show two figures as bars, each bar when its figure is spoken:

- **Result card** (shot 2): "Returning attack campaigns caught before the harm: 108 of 120 with shared memory,
  75 of 120 without shared memory. Genuine customers flagged: 4.7% in both."
- **No-identifier card** (shot 8): "Returning attackers who reuse no identifier, caught before the harm: 58 of
  120 with shared memory, 2 of 120 without shared memory. 54 of the 56 extra catches are one attack type,
  the help-desk reset. Genuine customers flagged: 102 of 2,680 with memory, 93 without."
- **Early card** (shot 9): "How early the first flag comes, on average over 120 returning campaigns: 3.48 steps
  with shared memory, 1.68 steps without shared memory. A miss counts as 0. Half of the lead comes from the
  points for an exact identifier. This is a description, not a test."
- **New-attacks card** (shot 12): "New attack campaigns caught before the harm: 2 of 100 with shared memory,
  10 of 100 without shared memory. The study's own test does not confirm a difference."

The end card (shot 13) has its sentence, the result card's bars and the address:

- **End card** (shot 13): "Attackers come back. Now the detector remembers them.
  github.com/surovytobias7/remember-the-attacker"

And one card is a table, on the screen for the whole of its shot:

- **Meko card** (shot 10): "What Meko does here, and what ran on live Meko"

| Part | What it does here | On live Meko |
|---|---|---|
| Shared memory | Four agents share what they see | in the detector |
| Conversations | One turn per case update: the decision trace | in the detector |
| Learning | A confirmed attack becomes a pattern | in the detector |
| Knowledge | Fraud playbooks explain a decision | in the detector |
| Artifacts | One case file per case update | in the detector |
| Postgres | Optional store: events, cases, identifiers | by hand: a load test |

- **Meko card's note:** "In the detector: on two tuning worlds; knowledge and artifacts once, on a development world with rules
  agents. By hand: with a script; the detector has used Postgres only locally."

### 1. One attack, twice (0:00-0:13)

**Screen:** the demo's tab "One attack, step by step" without its title, still, as large as the picture allows: "Never flagged"
beside "Blocked 13 min before the cash-out", the sentence on why, and the chart. An outline goes round each
result as it is spoken. Nothing else moves.

**Narration:** "The same crew attacks a bank again. Without memory, our detector never flags it. With memory,
it blocks the attack 13 minutes before the cash-out." (25 words)

### 2. The result (0:13-0:30)

**Screen:** the result card. Its bars appear when their figures are spoken.

**Narration:** "Across twenty synthetic worlds, memory caught 108 of 120 returning attacks before the harm.
Without memory, 75. False alarms stayed about the same. FakeMeko stood in for Meko." (28 words)

### 3. What you are looking at (0:30-0:48)

**Screen:** the top of the demo: its title, its opening line and the line "One chosen example, not a result".
Then the same page in a wide window, with the sidebar: point at the three analyst confirmations, then at
memory off and memory on.

**Narration:** "Four agents watch logins, devices, transactions and support contacts. They share a memory
built for Meko. When an analyst confirms an attack, memory keeps its pattern. Here is one chosen example,
replayed twice: memory off and on." (37 words)

### 4. The hard case: only the steps are the same (0:48-1:10)

**Screen:** open the fold "More: how memory recognised the chosen example, every event of this attack, and
the decision trace"; the next shot is in it too. "How memory recognised W2-05": the four story cards and the green box,
which ends with "No exact identifier of a confirmed attack matched by then". Then back to the chart of shot 1: memory on matches
confirmed-2 at step 5. End on memory off's last point, 71, one point under the cutoff of 72.

**Narration:** "In this attack, the crew reuses nothing: no device, no payee, no network address. But its steps
follow a confirmed attack. Memory recognises them at step 5. Without memory, the score peaks at 71, one point
under the cutoff." (39 words)

### 5. Why? The decision trace (1:10-1:30)

**Screen:** start on "Why? The decision trace" at step 5. Keep everything above this heading out of the
picture, because the step table just above it shows an outcome without its "(evaluator)" header. Then
memory on's "Memories used": code accepted 1 of 11 recalled memories. Three of the 11 are patterns:
pattern-2 is verified, the other two are rejected. The other eight are signals that are only listed. End
on "the search score plays no part".

**Narration:** "How did memory know? The detector searched it, and three patterns came back. Code
checked each one against the steps of this case. It accepted one and rejected two. The search score
plays no part. Every decision keeps such a trace." (41 words)

### 6. What if the analyst had not confirmed it? (1:30-1:42)

**Screen:** the same tab again, now with its title and the button beside it. The viewer is the analyst (see
[`docs/ui.md`](ui.md#what-you-can-try-in-one-minute)) and presses two buttons, each with an outline:

1. **Teach the detector yourself** takes the confirmation "confirmed-2" away. The yellow line says that nobody
   told the detector of the earlier attack, and that this is a what-if. The results and the chart show memory
   off against memory on without this confirmation: "Never flagged" twice. The demo replays the world with the
   shorter analyst feed; it does not filter the results.
2. **Confirm this attack** gives it back. The green line says "You taught the detector", and "Blocked 13 min
   before the cash-out" stands in its place again.

**Narration:** "What if nobody confirmed the earlier attack? The score is 64, not 76: no block. Confirm it, and
the block is back." (22 words)

### 7. The easy case: the same device (1:42-2:04)

**Screen:** the same tab for another attack, W2-02 (picker "Attack in the chart"): "Blocked only at
the cash-out" beside "Blocked 34 min before the cash-out", and the sentence "used the same device
(confirmed-1)". Then the decision trace: the identifier is "looked up in process, not by search", so not in
Meko.

**Narration:** "Another attack is simpler. Eleven days after a confirmed attack, the same device shows up at
another customer. Memory blocks 34 minutes before the cash-out. The device is an exact identifier: no search
needed. Most of memory's extra catches in the study had one." (44 words)

### 8. When attackers reuse no identifier (2:04-2:20)

**Screen:** the no-identifier card. Its heading is there with the question, its bars with their figures. Its
two notes belong to the figures. Say "memory", never "Meko's search" or "only Meko": in this same test, code that
goes through the detector's own records without any search
[catches 61](no-reuse.md#is-it-really-the-search).

**Narration:** "And when attackers reuse no identifier at all? In a test on development worlds, memory still
caught 58 of 120. Without memory, 2. Their steps gave them away." (28 words)

### 9. How early (2:20-2:37)

**Screen:** the early card. Its bars end at the harm, on the right, and reach as many steps back as the first
flag came early.

**Narration:** "In the study, memory's first flag came 3.48 steps before the harm, on average. Without memory,
1.68. Half of that lead is points for exact identifiers: no Meko needed." (29 words)

### 10. What Meko does (2:37-2:57)

**Screen:** the Meko card, all six rows from the first to the last picture of the shot. An outline goes round
each row as it is named. The card leaves out Meko's self-learning tools, of which the live
showcase could check only a part.

**Narration:** "Meko has six jobs here. Five ran on live Meko inside the detector: shared memory, decision
traces, learning from confirmed attacks, fraud playbooks, and case files. One ran live only by hand: a load test on
Postgres." (37 words)

### 11. What the memory holds (2:57-3:07)

**Screen:** tab "More", then "Meko context", with the fold "What the system learned, and what it could not find" opened: "What
the system learned, and who confirmed it" and its four boxes: the analyst's confirmation, the pattern card that
code wrote to the knowledge base, the later case that matched the pattern, and the cases with no confirmed
pattern behind them. This shot is the slot for pictures of Meko's portal.

**Narration:** "An analyst's confirmation becomes a card that people can read. The later case that matched it
names the card." (19 words)

### 12. What memory does not do (3:07-3:17)

**Screen:** the new-attacks card.

**Narration:** "One limit: against new attacks, memory caught 2 of 100. Without it, 10. There, memory did not
help." (18 words)

### 13. What to remember (3:17-3:23)

**Screen:** the end card: the sentence, the result card's two bars and the address of the repository.

**Narration:** "Attackers come back. Now the detector remembers them." (8 words)

## The slot for pictures of Meko's portal

Shot 11 is ten seconds long and stands on its own. After a run on live Meko, one to three screenshots of
Meko's own portal can take its place:

1. Take only pictures of a completed run of the detector whose outcome is on a page of `docs/`, not of a
   script that was run by hand. Which places of the portal to show, and what may be said about them, is in
   [`docs/live-second-detector.md`](live-second-detector.md#what-to-look-at-in-the-portal) and
   [`docs/live-showcase.md`](live-showcase.md#what-to-look-at-in-the-portal), each for its run.
2. **Cut out the account's name, its email address and every id of the account** before the pictures leave your
   computer. The recorder does not look for them.
3. Put them into a folder as PNG or JPEG files, named in their order (`1.png`, `2.png`, `3.png`), and add
   `--portal <folder>` to the recorder's command. It fits each into the picture and gives each the same time.
   Crop them to the part that matters: a full page is not readable in a few seconds.
4. The recorder then takes these two texts instead of the shot's own. They are written for two pictures of the
   [live run with two detectors](live-second-detector.md#the-live-result), which used world 100 with rules agents: the
   block on a signed pattern, then the forged pattern that is rejected. Both decisions are on
   [`docs/three-decisions.md`](three-decisions.md). For another run, name its world and its agents in the caption.
   When the pictures show less, say less.

**Caption with portal pictures:** "Live Meko's own portal, cropped · development world 100, chosen examples · rules agents ·
not a result"

**Narration with portal pictures:** "And this is live Meko's own portal: one detector blocks with another's signed
pattern, and a forged pattern is rejected." (20 words)

No other shot moves, so a voice that was recorded over the rest still fits. Do not say that live Meko finds the
same memories as FakeMeko, that the study used it, or what it costs.

**The Meko card and shot 10 do change,** with or without pictures: after such a run the scorecard in
[`docs/meko-usage.md`](meko-usage.md#scorecard) says that more ran on live Meko. After the live showcase of 24 December
2026 this page was changed so.

- The recorder stops until three things agree with the scorecard: its own `SCORECARD`, the last column of the
  card, and the two counts in shot 10's narration ("Five ran on live Meko inside the detector", "One ran live
  only by hand"). When no part is left that ran only by hand, the second sentence must go.
- It does not check the rest. Read these against the scorecard yourself: the parts that the narration names
  after each count, the card's note, and the dates in shot 10's caption. In the recorder, `film` ties the
  outlines to the words of shot 10, and `FIGURES` has a row for each count.

## One more sentence after the January run

A replication on live Meko, study worlds 3-5, is planned for January 2027 ([runbook](live-january.md)).
The video does not mention it, because that sentence would be out of date when the video is watched. When
[`docs/results.md`](results.md) has the outcome, one sentence can follow at the very end of shot 10, after
"a load test on Postgres.":

- **At most 10 words**, counted as they are spoken, which take 5 more seconds. Shot 10 then runs
  2:37-3:02 and every later shot starts 5 seconds later, so the video ends at 3:28.
- For example: "In January, three study worlds also ran on live Meko." Say only what the page says, name
  only the worlds that finished, and say so when the live counts were worse.
- Change in this page shot 10's narration and word count, the times of shots 10 to 13, the Meko card's note,
  which names no study world, and shot 10's caption, which names only December (the rules below and
  `tests/test_video_script.py` repeat it). In the recorder, `FIGURES` needs a row that ties the sentence to its
  page.

## Rules for the recording

- Run only development worlds 100-119. Other worlds appear only in published figures: the reported worlds in
  shots 2, 9, 12 and 13, read off [`docs/results.md`](results.md), and the tuning worlds in shot 10 (beside development world 105), read off
  [`docs/meko-usage.md`](meko-usage.md). Never enter a seed from 2 to 22 into a command or the demo, and never
  generate or replay a reported world for the recording.
- Do not show any panel that runs live Meko, a model, or reads a settings file. The demo needs none. Pictures
  of Meko's portal come from a run that is over, and only into the slot.
- Where a picture of the demo shows a campaign, crew, ring or outcome, keep an evaluator mark in it:
  "evaluator's view", "(evaluator)" or "evaluator's choice". The cards show published totals; their captions
  say where these come from.
- Every shot keeps its lower-third caption: "Development world 105, a chosen example · rules agents · FakeMeko ·
  not a result" in shots 1, 3-5, 7 and 11, "What-if on development world 105 · rules agents · FakeMeko · not a
  result" in shot 6, "Frozen v1 study · 20 synthetic worlds · FakeMeko, not live Meko" in shots 2, 9, 12 and
  13, "A test on 20 development worlds · rules agents · FakeMeko · not a study result" in shot 8, "What ran on
  live Meko, 8-24 December 2026 · not a study result" in shot 10.
- Write each caveat once into the picture, beside its figure: in the caption or on the card. The voice, and so
  its subtitle, may say it too, in a few words, for whoever only listens: "FakeMeko stood in for Meko" in
  shot 2, for example.
- Do not say or imply that the study's results come from live Meko, and keep the wave-3 result (fewer
  caught than without memory) in the narration.
- Keep the honest note: the case was chosen (the caption), and most of memory's extra catches in the study had
  an exact identifier (shot 7), whose points also make half of the lead in steps (shot 9).
- Do not call a wave-2 campaign "the same crew coming back" unless the evaluator's view says it is the same
  crew. On world 105 it says so of W2-05: crew "static" also ran W1-02, the confirmed attack that it resembles.
