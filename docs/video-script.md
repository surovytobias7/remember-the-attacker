# Remember the Attacker · voice track

Read one line per cue. The first column gives seconds, the second names the camera view.
The clean cut leaves the bottom band free for subtitles. No sound is recorded.

```sh
uv run --with playwright playwright install chromium-headless-shell
uv run --extra ui --with playwright --with imageio-ffmpeg python scripts/record_demo.py --preview
uv run --extra ui --with playwright --with imageio-ffmpeg python scripts/record_demo.py --gif docs/images/demo.gif
```

Use `--fonts DIR` for Noto Color Emoji and Noto Sans Symbols 2 on Linux and `--out DIR` to
change the destination from `data/generated/demo-video`. The page
[docs/video/](https://surovytobias7.github.io/remember-the-attacker/video/) plays the captioned film from
`docs/video/remember-the-attacker.mp4`: after a new cut, replace that file and `poster.jpg`, and the lines on the page
(`tests/test_video_page.py` compares them with this script). Review the contact sheet after any UI change.
The preview makes two sheets. `first-minute.jpg` samples every two seconds and `contact-sheet.jpg`
shows the start, middle and end of each cue. The full run also makes `caption-frames.jpg` from
the middle of each cue in the encoded 30 fps film. Orange outlines mark the evidence while
the page stays still. The camera follows the
real clicks on a 1440 × 900 local page. The pointer travels to the measured click position and
the pressed frame comes from Chromium. Browser wait time is cut out.

The opening draws the times and scores from the W2-05 replay. The lower track stops at the
block. The diagram at 0:27 illustrates the handover before we press Start detector B.
The two banks have their own capture and cue block from 1:42 to 2:36. The five-second
comparison returns to the World 105 page. The study bars show
the share caught in time within each group. Each full track represents 100% of that group.

## A returning crew

[One attack](ui.md) and [the handover](second-detector.md) use the chosen
[world 105 example](submission.md#one-decision-in-one-minute) in the [README](../README.md).

6 | attack | You're a bank's fraud analyst. Eleven days ago you confirmed an account takeover.

5 | attack | The crew is back. New customer, new device, new payee. Would you spot them?

5 | timeline | Without memory, the detector asks for more proof but never stops them.

6 | timeline | With memory, it blocks the same attack 13 minutes before the cash-out.

5 | start | This is a simulation on FakeMeko, our local stand-in for Meko.

6 | start | After you confirm an attack, detector A saves its steps as a signed pattern.

6 | start | Meko keeps the lesson, the decisions it led to and its withdrawal together,

4 | start | so a bank can list whom a mistake touched.

6 | catch | A is offline. Detector B starts empty. Its only source for that lesson is Meko.

5 | match | B checks the signature. Four steps match, in order. That's enough to block.

5 | fake | Now we plant a pattern that frames a genuine customer.

5 | rejected | The search finds it. There's no signature, so B rejects it.


## Recorded on live Meko

[Three decisions](three-decisions.md) and [the live run](live-second-detector.md).
The two cropped portal pictures appear inside the recorded tab.

5 | live | We recorded this on live Meko on 24 December 2026.

6 | live | Fixed rules, one development world. The detectors ran in turn in one process.

5 | portal | Here's Meko's own portal. Detector two blocked using another detector's signed pattern.

6 | forged | We planted this forgery too. Meko returned it first to a third detector.

5 | unsigned | The detector rejected it. Meko ranks the hits. Our code decides what counts.

5 | miss | And here's a miss. Detector two fell one point short.

6 | late | The customer was locked out. The block came five minutes after the harm.


## Two banks

[World 101 and the review list](exchange.md), [the final catch](ui.md) and
[the comparison with a plain list](../README.md#does-sharing-help).

5 | banks | Back on FakeMeko, each bank keeps its own memory.

5 | banks | They share only signed patterns and withdrawals. What if a bank is wrong?

6 | mistake | Bank B's analyst marked a genuine customer as an attacker. Both banks used that lesson.

6 | list | Bank B withdraws it. Both detectors reject it now. Earlier decisions still stand.

5 | rows | The mistake touched five customers. Two attacks were confirmed by analysts.

5 | rows | Two other customers would still be blocked for other reasons.

5 | choice | One case remains. The list advises a hold. A person decides.

6 | decision | Here the analyst chooses release for C0020. The bank signs that decision.

5 | decision | You can trace every step. No bank system carries out the release here.

6 | end | And a good lesson from Bank A stops an attack at Bank B two minutes early.

5 | comparison | A plain shared list catches as many attacks in our comparison.


## Ask why

[Recorded investigator session](investigator.md), question four.

5 | ask | We can also ask questions afterwards. Why was this customer blocked?

5 | answer | Who taught us that? A Claude agent chose what to look up.

7 | warning | It names Bank A and volunteers a warning. Bank B withdrew a pattern behind that lesson.

5 | warning | Code checks that cited IDs came from lookups. The answer can still be wrong.


## Study and invitation

[Study table](../README.md#does-remembering-help) from [the results](results.md).
The [recorded steps](https://surovytobias7.github.io/remember-the-attacker/demo/) need no installation.

6 | study | Our study used one detector on FakeMeko across twenty simulated months, with sharing off.

7 | returning | For returning crews, memory caught 108 of 120 attacks in time, against 75 without.

7 | new | For new attacks it did worse. Two of 100 with memory, ten without.

7 | try | Try the recorded demo, or run it from the repository. Which decision would you make?

## One more sentence after the January run

The replication planned for January 2027 has a [separate runbook](live-january.md).
Once [results](results.md) report what finished, add one cue after the study comparison
and before the invitation. Name the completed worlds and any worse outcome. Label that cue
as a separate live run, update the duration test and regenerate both films and subtitles.
The two-bank recording has its own evidence and can be replaced independently.

## The slot for pictures of Meko's portal

[The Meko card and shot 10 do change](video-script-archive.md#the-slot-for-pictures-of-mekos-portal)
in the archived version referenced by the publishing checklist. Use `--archive` for that version.

The current film uses two crops from the live tab. A gap marks the omitted datapack breadcrumb.
There is no Meko card to update in this cut.
