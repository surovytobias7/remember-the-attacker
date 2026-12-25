# Demo UI: `rta demo`

`rta demo` replays one development world twice, without memory (arm A's setting in the study) and with
it (arm C's: shared signals and confirmed attacks), and opens a Streamlit app. It opens on
[a second detector](#why-meko-a-second-detector). Its tab **One attack, step by step** shows one attack:
the result without and with memory in one line each, a sentence on why, and both runs' scores on a
timeline. The story behind it: the analyst confirms a wave-1 campaign, a wave-2 campaign follows its
steps or reuses some of its infrastructure, and the run with memory, which knows only that the case
matches the confirmed pattern, flags it earlier than the run without. The default is world
105, chosen because the story there is a recall from Meko's memory that counted; most of memory's
extra catches are not of that kind ([The showcase campaign](#the-showcase-campaign)).

```
uv run --extra ui rta demo                  # world 105, opens http://127.0.0.1:8501
uv run --extra ui rta demo --seed 107       # another development world (100-119)
uv run rta demo --prepare-only              # only produce the two replays (no Streamlit needed)
uv run --extra ui rta demo --refresh        # replay both arms again
# the app alone; replays if needed
uv run --extra ui streamlit run rta/ui/app.py --server.showEmailPrompt false -- --seed 105
```

The sidebar opens any other development world, and so does the page's address:
`http://127.0.0.1:8501/?world=100` shows world 100 whatever the default is. The address follows the
sidebar.

It needs no API key and spends no Meko quota: both replays use rules agents on FakeMeko through
`rta.detect.run.run_world`, as `rta run` and `rta pilot` do, at the default cutoff 72 (the
cutoff the pilot fitted for both arms on the tuning worlds). The demo builds its own FakeMeko
settings and reads no settings file, so it stays on FakeMeko even when `RTA_MEKO_MODE` says
otherwise. A replay takes a few seconds; the outputs go to `data/generated/demo/` (ignored by
git), one `rta run` output per arm in a directory named `demo-seed-<n>-memory-<arm>-rules`, so
the demo never takes an `rta run` directory for one of its own. Streamlit and Plotly are the optional `ui` extra, so the
detector and its tests do not need them. CI runs the whole suite without the extra, then installs it
for the tests that open the app or draw the result charts.

**Only complete, current replays are shown.** Each replay is written to a temporary directory,
stamped (`demo-stamp.json`: seed, arm, rules agents, cutoff, the playbook explanation, the case
files and, with memory on, the pattern cards and the retrieval gaps being on, generator version and a
SHA-256 of the code that produces a replay: `rta/world`, `rta/detect`, `rta/memory`, `rta/playbooks`
and `rta/replay.py`) and
only then moved into place, so a replay that stopped half-way is never shown; the previous
replay is kept until its replacement is in place. The app refuses a replay that lacks any file
the loader reads (the stamp, `summary.json`, `decisions.jsonl`, `trace.jsonl` and the world's
manifest, accounts, events, labels and campaigns), whose world files differ from the SHA-256 in
its manifest, whose stamp differs from what this code would write, whose summary or manifest
names another world or arm, or whose decisions and trace lines are not exactly one per event and
one per agent call; `rta demo` replays such an arm again, and `--refresh` replays both. A directory under a demo name without a
demo stamp is never replaced: `rta demo` stops and says so.

**Nothing leaves the machine.** `rta demo` starts Streamlit on 127.0.0.1 only, with usage
statistics off and with its secrets search pointed at a file name in a new private temporary
directory, which is empty and removed when the app stops, so Streamlit reads no `~/.streamlit/secrets.toml` or `.streamlit/secrets.toml`
(it would otherwise copy their values into the environment). A set address also keeps a headless
Streamlit from looking up the machine's external IP address online. `.streamlit/config.toml`
sets the same for a direct `streamlit run` from the repository root (`[secrets] files = []`). Both
also hide Streamlit's "Deploy" button and developer menu.
`rta demo` also turns off Streamlit's first-run question for an email address: on a machine where
Streamlit never ran, the terminal would wait for an answer, with no app served until then. A direct
`streamlit run` needs `--server.showEmailPrompt false` for that, as in the command above.
Where a coding agent is installed, Streamlit opens a pop-up, "Help agents write better apps", over the page's
buttons. `rta demo` turns it off with `--logger.hideWelcomeMessage true` and prints the page's address itself,
which that option hides too. A direct `streamlit run` can show the pop-up.

![The tab with one attack on development world 105: what the page is, the button to teach the detector, the five tabs, one attack's result without memory (never flagged, with 5 step-ups) and with memory (blocked 13 minutes before the cash-out), the sentence on why, the timeline of both runs' scores, and the switches for the analyst's confirmations in the sidebar](images/ui-journey.png)

## What you can try in one minute

The page opens on a second detector that you start and try to deceive
([below](#why-meko-a-second-detector)). In the tab beside it you are the analyst of
[two banks](#two-banks). In the steps below, all in the tab **One attack, step by step**, you teach one detector: you confirm an attack and see what it does with it.
Everything else in the demo is a replay to watch.

1. Open the demo (world 105) and its tab **One attack, step by step**. The attack in the chart is W2-05:
   memory on blocks it 13 minutes before the harm, and memory off never flags it.
2. Press **Teach the detector yourself**, beside the title. The world is replayed in a few seconds without
   confirmed-2, the confirmation that the example matched. In the same place, the block is gone: at step 5
   the score is 64 instead of 76, a step-up, and it peaks at 71, one point under the cutoff. Memory on now
   scores every event of W2-05 as memory off does. A yellow line under the title says which earlier attack
   nobody told the detector of, with the day it began, and a fold under the chart lists its seven events.
3. Press **Confirm this attack**. The block appears, and a green line says what your confirmation changed.
   **Start again** takes the confirmation away again.
4. The switches under **Analyst confirmations** in the sidebar do the same for any confirmation, or for
   several. They are shown only in the tabs that they change. Try the others, or open world 100 in the sidebar:

| World | Withheld | Wave 2 caught before the harm | What changes |
|---|---|---|---|
| 105 | confirmed-1 | 6 of 6 (was 6) | Nothing is lost. W2-02 and W2-03 matched an exact identifier of confirmed-1's attack; confirmed-3's attack used one that they match too |
| 105 | confirmed-2 | 5 of 6 (was 6) | W2-05 is lost: only the recalled pattern-2 carried it |
| 105 | confirmed-3 | 5 of 6 (was 6) | W2-06 is lost: it is flagged only at the harm. W2-01 is caught two steps later |
| 105 | all three | 3 of 6 (was 6) | What the channels alone catch, as many as with memory off |
| 100 | confirmed-1 | 3 of 6 (was 4) | W2-02, the case shown there, is lost: it is flagged only at the harm. W2-01 and W1-03 are caught two steps later, W1-01 three |
| 100 | confirmed-2 | 4 of 6 (was 4) | Nothing: no decision has another score. confirmed-3's attack takes over for W2-06 |
| 100 | confirmed-3 | 4 of 6 (was 4) | Nothing is lost; one decision has another score |

In each of these cases the genuine customers flagged are the same as with all confirmations: 4 of 139 on
world 105 and 5 of 139 on world 100. These are two development worlds with rules agents on FakeMeko, an
illustration and not a result.

On 8 of the 20 development worlds the attack in the chart is flagged at the same step without the
confirmation: on seven another confirmed attack takes over (worlds 101, 104, 112, 113, 114, 116 and 117),
and the green line says that the result is the same either way; on world 103 a shared signal gives a hold
instead of a block.

**It is a real replay with a shorter feed, not a filter on the results.** The app builds the same
pipeline as for the saved memory-on replay (same events, accounts, rules agents, cutoff and extras, a
new FakeMeko) and gives it the analyst feed without the withheld item, so the arm never learns that
pattern. It gets nothing from the labels and is not told that anything was withheld. With nothing
withheld it writes the saved replay's decisions and trace lines, field by field, and with a confirmation
withheld every decision and trace line before that confirmation is the saved one too; tests check both.
What-if replays stay in the app's memory: they are never written to disk and never replace the saved
replays, which stay the default. Wave 3 stays held out. After **Confirm this attack** the page shows the
saved replay again, the one with every confirmation; a test compares its charts, tables and figures with
those that the page opened with.

While a confirmation is withheld, a yellow line under the title takes the place of the line that says what
the page is: it says what is missing and repeats that this is no result, a synthetic world, FakeMeko and
no wave 3. The green line after a confirmation repeats it too. The result lines and the chart show memory
off in every state, so only memory on changes. The three figures compare with all confirmations instead
of with memory off, and the rest of that tab shows before and after: the attack that was selected,
step by step, every wave-2 campaign with why its catch is lost or stays (another pattern, an exact
identifier of another confirmed attack, a shared signal, or the channels alone), any wave-1
campaign that changed, the genuine customers, and both replays' reasons at one step. The first three tabs
in **More** show the what-if replay too, and each says so. The second detector's tab and the Meko context stay on the
replay with all confirmations and say so. The tab with the two banks has a world of its own. A pattern keeps the number it has with all confirmations, so one number means
one attack on both sides.

## Why Meko? A second detector

One detector keeps what it learns in its own process, so it could do without Meko. The first tab shows a
detector that could not: it was not there when A learned. Three steps, each on one screen in a window of
1440 x 900 pixels (the folds with more are below it), and each with its one button in the same place:

1. **Detector A is off.** It wrote the steps of three confirmed attacks to Meko, each with a signature. Press
   **Start detector B**. B starts empty: no events, no cases and no patterns. With A it shares Meko and the
   key that signs patterns, and nothing else. It replays everything that comes after A, once without Meko and
   once with it.
2. **B meets the demo's main attack**, W2-05. Without Meko it never flags it. With Meko it blocks it 13 minutes
   before the cash-out: at step 5 of 6 the score is 76 instead of 64, and 72 is needed. Beside the chart stands
   what B got from Meko at that step: confirmed-2, its signature checked, and which of its six steps the case
   shows (four). Press **Plant a forged pattern**.
3. **B rejects the forgery.** Somebody has written a "confirmed attack" to the same datapack. Its steps are
   those of a genuine customer, C0062. The search for C0062's case brings it back first, and B rejects it,
   because nobody signed it (`unsigned` in the trace). C0062 keeps the score 65, a step-up, and all 751
   decisions of B are the same as before. Beside it stands a control: the same memory signed with our key
   gets C0062 blocked, at 77. So the signature is what stops it. The switch **Copied signature** plants
   another one, A's signature with other steps under it, which is a `bad_signature`.

**Real replays.** A and B are the two detectors of [`rta second`](second-detector.md) (`detector-1` and
`detector-2`), with the same code, and the signed patterns are those of [the shared memory](shared-memory.md).
A test compares B's decisions and trace lines with the study's own rows. They run on FakeMeko with rules
agents when you press the button, take a second or two, stay in the app's memory and end before wave 3. The
page opens as fast as without them, and the saved replays do not change.

**The rule for the example.** An attack fits if B holds or blocks it before the harm with one of A's patterns
in force, and does so neither without Meko nor on the same Meko without taking patterns. The attack of the
tab with one attack is shown if it fits, else the first on that world that does, else none, and the tab says so (on
worlds 104, 109, 116, 117 and 119). The rule was written before the tab, but not blind: the
[count](second-detector.md#the-result) of every attack was known.

**The rule for the forgery.** It copies the genuine customer whose steps are long enough to be matched and who
comes closest to a flag without getting one. On world 104 there is none, so there is no forgery to plant.

**What the tab says against itself.** One chosen example is not a result, and this one is unusual: 19 of the
22 attacks that the patterns add in the count are a help-desk reset, and W2-05 is not. For
catching attacks a plain list that both detectors can read does as well as Meko. The sentence on the screen says so, after
what Meko is for: it keeps each pattern, the decisions it led to and its withdrawal, and from these a bank can list the
cases that a mistake touched ([Two banks](#two-banks)). The counts are in the fold. And a rejected memory can still do something: it takes a place in a
search. On world 100 that changes one of B's 1,040 decisions, and the tab says so there.

![The second detector on development world 105: three boxes for detector A, Meko and detector B, the button to plant a forged pattern, detector B without Meko (never flagged) and with Meko (blocked 13 minutes before the cash-out), the chart of both scores with the moment B takes confirmed-2 from Meko, beside it the signature check and the steps that matched, and under it the sentence that says what Meko is for and that for catching attacks alone a plain shared list does as well](images/ui-second-detector.png)

### Recorded on live Meko

The switch at the top of the tab, **Recorded on live Meko**, shows what happened when detectors of this kind ran on
[live Meko on 24 December 2026](live-second-detector.md#the-live-result). It is a recording: nothing runs, and nothing
asks Meko. Three screens, each with one button that goes on:

1. **The block.** Detector 2 blocks an attack with score 79, with two patterns that detector 1 had signed. An offline
   replay without Meko gives 68, and a block needs 72. Beside it stands what Meko's own portal shows for this decision.
   Press **Next: a forged pattern**.
2. **The forgery.** We had planted an unsigned pattern with a genuine customer's steps. Meko returned it first, and
   detector 3 rejected it: nobody signed it. Press **Next: an attack it missed**.
3. **The miss.** Detector 2 stays one point under the cutoff. The case showed only 3 steps in 2 channels of the pattern
   that Meko returned first. The block, with that pattern, came 5 minutes after the harm.

Each screen has the customer's events, the risk by channel, the score and the action, and every pattern that Meko
returned with its memory id, its search score and what our code made of it. A fold gives the decision's whole record,
and another one the whole run and what speaks against it. The line under the title says what the recording is: fixed
rules, a synthetic bank on one development world (100), not a result, and all detectors in one process, one after the
other. The sidebar adds that it is the variant of that world whose attackers reuse no device, payee or phone number, so
it is not the world 100 of the picker. What only the evaluator knows is marked as in the rest of the demo.

The numbers are read from the two committed files of that run,
[`three-decisions.json`](results/three-decisions.json) and [`second-live.json`](results/second-live.json). A
[test](../tests/test_ui_live_run.py) compares every one with them, and with the page
[Three decisions](three-decisions.md). The pictures are those of that page, cut at the torn edges that mark where lines
are left out.

![The recording on its first screen: detector 2 blocked an attack with score 79, the customer's five events with their times, and beside them Meko's own portal with the block and the two accepted patterns, signed, with their memory ids](images/ui-live-meko.png)

## Two banks

The tab beside it goes one step further: [two banks teach each other](exchange.md). Each has a detector, an analyst
and a signing key of its own, and they share only signed lessons. You are both analysts. Five screens,
four clicks and about a minute:

1. **Nothing has run.** Three boxes say what each bank keeps for itself in Meko and what both share. Press
   **Let both detectors run**.
2. **A mistake stands.** Bank B's analyst has confirmed a genuine customer as an attack, and both detectors trust the
   wrong pattern. It has turned the holds of two genuine customers into blocks (evaluator's view), and one of these
   blocks would have come later anyway. The picture shows the pattern in red, beside it Bank B's second pattern, and
   the attack that Bank A's detector blocked on 9 November, in whose case both counted after the block. Press
   **Withdraw the mistake**.
3. **It is withdrawn, and the screen lists whom it touched.** The table is the
   [review list](exchange.md#the-review-list) of both banks: five customers in whose cases the wrong pattern counted, with
   what the detector did, what it would have done without the mistake, and what a fixed rule advises. Meko's turns
   name no customer; each bank finds them in its own case list. Only one case is left to change, Bank B's C0020:
   "lower to a hold". For two it is "keep: your analyst has confirmed this attack", for two "keep: other reasons are
   enough". The last column, who is genuine, is the evaluator's view. Below, in folds: five more customers in whose
   cases a pattern derived from the mistake counted, two of them for a look; and what each detector
   did with the withdrawn pattern. Both reject it from then on, also a copy that somebody plants again: they met it in
   32 and 33 case updates and counted it 0 times. A later event of the customer confirmed by mistake is allowed with
   score 0; if the mistake stood, it would be a step-up with score 56. The rule releases nobody, so the block of
   C0020 still stands. You decide: **Release C0020**, **As advised: lower to a hold**, or **Keep the block**.
4. **A person has decided.** Bank B [signs the decision](exchange.md#a-person-decides) and keeps it in its own part of
   Meko. Four boxes tell the case's whole life with its ids: who taught the detectors the wrong lesson, whom that
   blocked, who withdrew it, and who decided what. The list moves into a fold. The bank's key signs, not the person's;
   no detector decides differently for it, and no bank system carries it out. C0020 is chosen because the customer is
   genuine, which is the evaluator's view. Press **Confirm Bank A's attack**.
5. **Bank B stops an attack with Bank A's new pattern,** 2 minutes before the harm: score 79. Without your
   confirmation the score is 68 there, and the attack is blocked only at the harm. The picture is the lineage of that
   block: who confirmed what, derived from what, and what was withdrawn. A fold under it gives the same from the
   trace. The screen also says what speaks against it: Bank A would have blocked its own attack alone.

**Real replays.** It is the story of `uv run rta exchange`, on development world 101 without reused identifiers, whatever
world the other tabs show: here the sidebar has no picker and no switches, and says which world this is. Rules agents,
FakeMeko, waves 1 and 2 only. Both choices are compared with a replay in which they were not made. In the demo both detectors run in one process; a test compares them with the command's two
processes. It is one chosen example, and a fold says how it was chosen and what speaks against it
([the count](exchange.md#does-it-help)).

![The tab Two banks after the withdrawal: the three buttons with which Bank B's analyst decides about C0020, and the table of the five customers whom the mistake touched, with the bank, the time, what the detector did, what it would have done without the mistake, what to do, and the evaluator's view; under it what the advice is not, and three closed folds](images/ui-review-list.png)

![The tab Two banks after the decision: Bank B's analyst has decided to release C0020; four boxes with who taught the detectors a wrong lesson, whom that blocked, who withdrew it and who decided to release, each with its time and ids; under them what the decision is not, and four closed folds](images/ui-person-decides.png)

![The end of the tab Two banks: the attack blocked only at the harm without the confirmation and in time with it, the picture of the signed patterns of both banks with arrows for what was derived from what and the withdrawn one crossed out, and two folds: the chain from the trace, and how the example was chosen](images/ui-two-banks.png)

## What it shows

The header is short, so that in the tab with one attack the default attack's result and its whole chart are in sight without
scrolling in a browser window with room for 1280 x 720 pixels of page. It says what the project is in one
sentence, and what the open tab is and is not in a second: one chosen example and not a result, a synthetic bank, rules
agents, a stand-in for Meko (FakeMeko), wave 3 not shown. That second line follows the open tab and is the one place
where a tab says these things. **Ask why** differs: its line speaks of recorded examples, and each session says itself
that a language model answered and that the memory was FakeMeko's. A [test](../tests/test_ui_tabs.py) counts them on every screen. The sidebar follows
the open tab too. It has the world, what memory off and memory on mean, the switches for the analyst's confirmations,
how to read the actions, and the two views. In a tab that the world or the switches do not change, they are not there,
and they come back as they were. 🧠 marks memory on recognising
a confirmed pattern in the highlights, the Why panels, the analyst queue and the Meko context. The texts
come from [`rta/ui/verdict.py`](../rta/ui/verdict.py) (the result and its reason),
[`rta/ui/lesson.py`](../rta/ui/lesson.py) (the button beside the title and what it says) and
[`rta/ui/guide.py`](../rta/ui/guide.py). Then five tabs, and four more inside the last one. The
page's address follows them, so a link can open any of them: `?tab=Two banks`, or `?tab=Meko context` for one inside
**More**.

1. **Why Meko?** A second detector: detector A has stopped, and a new detector B has only what A wrote to
   Meko: one attack without and with it, and a forged pattern that B rejects. A switch shows
   [what was recorded on live Meko](#recorded-on-live-meko) instead. It has
   [a section of its own](#why-meko-a-second-detector).
2. **Two banks.** Two detectors that share only signed patterns and withdrawals learn from each other, and take back what was
   wrong. It has [a section of its own](#two-banks).
3. **Ask why**: five recorded sessions of an [investigator agent](investigator.md) that answers an analyst from
   (Fake)Meko alone: what it chose to look up, its answer with the ids, code's check and our own reading of the
   answer. The tab calls no model. The first session is about the [two banks](exchange.md) in world 101: a switch opens
   the decision as the agent read it in (Fake)Meko. The second asks which cases a withdrawn lesson of theirs touched, and
   shows the answer's cases beside the list that code made afterwards, and says where today's list differs. The other three are about world 105: there the
   switch opens the decision in the run that the agent read about, and if the other tabs show another world, this one
   links to it.
4. **One attack, step by step.** In this order:
   - **The result**, one line for each run: how long before the harm it held or blocked the attack, that
     it did so only at or after the harm, or that it never flagged it. A small line under each result
     counts the step-ups: all that the attack got if it was never flagged (5 of W2-05's 6 events without
     memory), else those before the first hold or block. A step-up asks for one more proof. The demo and
     the study do not count whether that stops an attacker ([results](results.md#still-not-reported)).
     Then one sentence says what
     memory on had (a confirmed attack with the same steps or the same identifier, a signal from another
     customer's case, or nothing that mattered), names a confirmed attack both as the analyst's
     confirmation and as memory's pattern (confirmed-2 and pattern-2), and compares the two scores at
     memory on's first flag. For an attack that memory on never flags, it gives the two peak scores
     and the score that a hold or block needs, and says nothing about what memory had.
   - **The timeline** of the attack's events with each run's score (line) and action (marker shape:
     ○ allow, ◆ step-up, ■ hold, × block), the cutoff, the step-up level, the harm (marked as the
     evaluator's), both scores and actions at memory on's first flag and, for the chosen example, the update
     where memory on first counted the confirmed pattern.
   - **The attack in the chart** can be changed under it.
   - **One closed fold** holds all the rest, "More: how memory recognised the chosen example, every event of this
     attack, and the decision trace". The story in it stays the chosen example's when another attack is in the chart;
     on a world without a chosen example the title leaves it out. While a confirmation is withheld, the fold is
     "More: the wave-2 attacks before and after, and the decision trace", and the withheld attacks' events stand above
     it in folds of their own.

   In the fold:
   - **Three figures of the whole world**, memory on against memory off: wave-2 campaigns caught before
     the harm, genuine customers flagged before wave 3, and the confirmed attacks memory on kept. The
     first two are the evaluator's view and say so.
   - Two folds. **Why this case?** has in its title how many genuine customers more memory flagged on this
     world. Inside: why this case is shown (a recalled pattern carried the catch; or none did on this
     world, and memory on caught it before the harm and memory off did not; or neither, and it has the
     longest lead), what carried memory's 30 extra catches in the pilot (22 exact identifiers, 7 recalled
     patterns, 1 shared signal; the generator links the ring's later campaigns to wave 1 by
     construction), memory's gain on this world against the pilot's average, that it is a development
     world and not a result, and what memory cost here: each genuine customer flagged with memory on
     only, with both runs' scores and what memory added, with the pilot's figures (102 of 2,680 genuine
     customers flagged with memory on, 93 with memory off). **What am I looking at?** gives six lines: a
     development world (not a result), the two runs and the actions, what memory adds, the two views kept
     apart, when wave 3 begins, and where to start.
   - **How memory recognised it**, in four beats: the confirmed wave-1 campaign, the analyst's
     confirmation, the wave-2 campaign memory on recognised, the earlier flag; where memory off never
     flags the campaign, how close its score came to the cutoff. The beats say what
     memory on itself knew (the identifier or the behaviour that matched the confirmed pattern) and,
     marked as the evaluator's view, who ran each campaign: a reused identifier does not mean the
     same attacker, since the generator gives a ring's crews shared infrastructure. A green
     **Attack pattern remembered** box then says, in the arm's view only, which case memory on
     recognised as which confirmed pattern, learned from which analyst feed item, by what (the
     matched identifier or the behaviour), what it did and, for a behaviour match, how many patterns the
     search returned, where this one ranked and what code accepted; a caption under it, marked as the
     evaluator's view, names the confirmed wave-1 campaign the pattern came from and how the crews
     and the ring relate; only for an exact indicator match across two crews of one ring does it add
     that the identifier is infrastructure the ring's crews share (world 100's case).

   A table then lists each event with both runs' decisions. **Why?** explains either arm's decision on any event of the campaign from its
   trace (an event whose case counts a confirmed pattern, at that update or kept from an earlier
   one, opens with a green 🧠 **Memory recognised a confirmed attack pattern** line naming the
   pattern, its feed item and how it matched): score
   and action, the guard's verdict, confirmed-pattern matches, the four channel
   agents' observations, the memories used with their verification verdicts and writers (how many code
   accepted, then those it accepted, then the patterns it rejected; the recalled signals that are only
   listed are folded into one line with their number and best search score), the
   memories written, the evidence ids and the best-matching fraud-playbook section with its text
   (explanation only; [`docs/playbooks.md`](playbooks.md)). A pattern match says how it was found (an exact
   indicator looked up in process, or a search candidate code verified because the case follows
   the pattern's ordered steps: its opening step, then its steps in order and at its tempo, at
   least 4 steps over 3 channels; [`docs/detection.md`](detection.md), "Behaviour-level
   recall"), the feed item it was learned from, where the case first counted it as a match of
   that kind (a case keeps a verified match on later updates, which carry the evidence ids of
   that first update; a behaviour match replaced by a later indicator match of the same pattern
   is counted from the indicator's update) and what it adds to the score (one pattern weight per
   update: the indicator weight if any match is an indicator match, else the behaviour weight,
   however many patterns match). A recalled signal counts only when code verifies it as a
   corroboration: the event it names belongs to another account's recent case whose steps this
   case follows. The case's one corroboration adds weight 2 and never allows a block on its own;
   the verdict column says which signals were verified. Every other recalled signal is listed for
   transparency only and changes nothing. Recalled signals are not passed to the channel agents.
   An event without new signals shows the case update whose standing
   score applies; an event outside a case says so.
5. **More.** The four tabs below.

Inside **More**:

1. **Memory on vs off.** Campaigns caught before the harm per wave and arm (waves 1 and 2), the
   genuine customers flagged and stepped up per arm before wave 3, and every wave-1 and wave-2
   campaign with each arm's outcome, first flag and lead (with what the lead is measured
   against) and what carried the lead: the strongest memory evidence at memory on's first flag, in the
   classes of `rta recall` (exact identifier, recalled pattern, shared signal). The genuine customers
   flagged with memory on only are named with the cause. A genuine customer is any customer who
   is not the victim of a wave-1 or wave-2 campaign; they count as flagged (or stepped up) when an
   event of theirs before wave 3, not labelled as an attack, got a hold or block (or a step-up).
   This is not the protocol's whole-month benign figure in `summary.json`, which reaches into
   wave 3 and leaves out wave-3 victims.
2. **Analyst queue.** Every case an arm opened before wave 3, the most severe first: blocks, holds,
   step-ups, then the rest, each with the higher peak score first, and the first one is open below the table (the
   protocol's analyst cases are alerts for review whatever the cutoff). It has the most severe
   action so far, first hold or block, peak score, the confirmed patterns memory
   recognised (🧠 with the match kind), the first two signals with the number of the others, and
   updates. A
   toggle keeps only the cases with a hold or block, another only the cases where memory
   recognised a confirmed pattern, another adds the evaluator's verdict (the
   campaigns among the case's events, or "no labelled attack events in this case", which may still
   be ordinary activity on a victim's account) and, for each recognised pattern, the wave-1
   campaign it came from with its crew and ring; a case
   opens with all its signals and in the Why panel at its first hold or block, or at its
   highest-scoring update.
3. **What memory learned.** Each pattern: when it was learned, in how many cases it counted (by
   indicator or behaviour), and how many search candidates code verified or rejected; the case
   updates that counted a pattern over time; and how many signals each channel agent wrote, how
   often other cases recalled them and how often code accepted one as a corroboration. A line under the
   charts gives both rates: on world 105 code accepted 38 of 623 signal recalls and 12 of 408 pattern
   candidates, on world 100 21 of 685 and 30 of 488. Most of what a search returns changes nothing.
4. **Meko context.** What one case stored in Meko and read from it: the case, six boxes and four
   folds with the details. On the default world 105 the tab opens as one screen in a window of 1440 x 900
   pixels; on most other worlds, and for some other cases, longer texts in the boxes push the last fold's
   edge or title below the window. A line at its top says where the live runs are listed. FakeMeko is an
   in-process stand-in that answers the same tools as Meko. The figures cover waves 1 and 2 of the
   development world.
   - **The case.** Pick a run and a case. It opens on the chosen example's case with memory on. Each case is
     labelled with its account, its most severe action and, after 🧠, the confirmed patterns memory
     recognised in it. A case picked for one run stays, found again by its first event, when the other run is
     chosen. Where a recalled pattern carried the chosen example, a line under the picker says
     that the case was chosen for that, and how rare such a catch was in the pilot. The line stands there
     for this case with memory on only.
   - **The six parts of Meko**, one box each, in the order of [the scorecard](meko-usage.md#scorecard):
     conversations, memory, learning, knowledge, artifacts and decision traces. A box says what is stored for
     this case, how much there is in waves 1 and 2 of the replay, and the Meko tools behind it. For W2-05's case: 5
     conversation turns; 5 signals written, 18 memories found by its searches (a memory found twice counts
     once), of which code accepted pattern-2; the match with pattern-2, learned from confirmed-2; the
     playbook and the pattern card that its updates cited; 5 case files; and the score of its first block. Where a
     case matched a pattern by an exact identifier and code accepted that pattern from none of the case's
     searches, the memory box says that the match needed no search. Where no confirmed
     attack explained a case that was stepped up, held or blocked, the learning box says so, and what a later
     confirmation changed: it closed the gap, it confirmed the case although code cannot match its steps, or
     it came from another case whose pattern these steps match, a reason to look again. With memory off
     the boxes say that nothing is in Meko.
   - **This case, update by update** (fold). A legend says what a case update
     does in the chosen run (with memory off: no Meko call at all), and each update's fold title counts its
     memory reads, the hits code accepted and the memories written. A line counts the
     recalled memories code accepted in the case; where it accepted none although the case matched a
     confirmed pattern, the line says that the match was an exact identifier looked up in process, not
     a recall.
     A table lists the case's decision trace: each update with its score, action, conversation
     turn id and case-file artifact (none with memory off, and the tab says why); each update
     also names its case file's sha256. Each update then shows its
     memory reads (`memory_search` in the signals datapack and `context_search` in the patterns
     datapack, by `rta-decider`, with the query and every hit's memory id, search score, writer or
     pattern, and whether code verification accepted it, written out as "✓ accepted" or
     "✗ not accepted" and why; the search with an accepted hit first, its accepted hits before the
     others, and the signals that are only listed in a fold), the knowledge-base playbook section attached to it with its text, the
     pattern cards it names, its retrieval gap if it has one, and the memories written with their agent, channel and datapack. The update of the case's first hold
     or block is open; the others are folded. The evaluator's verdict on the case sits in its own
     expander, marked as the evaluator's view.
   - **What the system learned, and what it could not find** (fold), in two parts. *What the system
     learned, and who confirmed it*: four boxes tell one pattern's story in
     the arm's view: the analyst's feed item that confirmed the attack, the pattern code built from
     it and the card it wrote to the knowledge base, a later case that matched the pattern and
     names the card in its trace, and how many flagged or stepped-up cases still have no confirmed
     pattern behind them. The story follows the showcase's pattern and case. A table then lists every
     pattern card: its feed item, steps, upload state, the cases that matched its pattern (by
     indicator or behaviour) and in how many of them the case's own search also returned the card. Each card
     opens as the text that was uploaded. The cards are explanation only
     ([`docs/playbooks.md`](playbooks.md#pattern-cards-what-the-system-learned-written-down)).

     *What our agents could not find*: the [retrieval gaps](retrieval-gaps.md), in the arm's view:
     first a gap that a confirmation was checked against, before and after (what was searched and came
     back then, what the confirmation added, what the same search finds now, whether code accepts it,
     and Meko's own verdict with its caveat), then every gap not closed, the most severe first, with
     what came back, why code accepted none of it and what would close the gap. Five are in sight and the
     others in a fold; another fold has what each case searched for and the search log's rating. Cases that a pattern
     explained at a later update are counted, not listed, unless a confirmation had already been checked
     against their gap. A note says that a gap is not a missed attack: the arm cannot know that.
   - **How Meko is used: every feature, agent and call** (fold). One row per Meko feature, with its tools,
     its datapack and each arm's
     count: shared memory (signals written to the signals datapack, behaviour searches, hits from
     other cases and how many code accepted as a corroboration), confirmed-pattern memory
     (patterns written from the analyst feed, pattern searches, candidates returned and verified,
     case updates that counted a pattern), the knowledge base (playbooks uploaded and their
     sections, case updates explained by a passage of their own pattern search), the pattern cards
     (cards written, case updates that name one), self-learning (the retrieval gaps, their searches
     looked up in Meko's search log and replayed after a confirmation), conversations as
     decision traces (one turn per case update), artifacts (one case file per case update,
     stored by the decider; its sha256 is in the turn's metadata; [`docs/detection.md`](detection.md),
     "Case files and token usage") and token-usage tracking, which says 0 and why: rules agents
     call no model. A table lists which agent
     reads or writes which datapack (each channel agent `rta-<channel>` writes the signals it
     raised; `rta-decider` searches both datapacks, writes the confirmed patterns, uploads the
     playbooks, checks each upload's indexing state once, logs the turns and stores the case files;
     `rta-curator` uploads the pattern cards, checks each one once and makes the retrieval gaps'
     calls; the gateway opens one
     conversation per agent and datapack on FakeMeko, which never loses one), and a bar chart of memory on's Meko calls per tool has
     a table of both arms' calls beside it. Memory off makes no Meko call, and the rows say so. A
     test checks that these calls, with nothing held out, equal tool by tool what FakeMeko
     received in the replays.
   - **Trace walkthroughs, to read or download** (fold). One button downloads
     `rta walkthrough --pick showcase` over
     the two replays (memory on as the primary run, memory off as its comparison) as Markdown,
     with a note that it is a FakeMeko development illustration; a scrolling box shows the same text
     in the app. Each walkthrough starts with the evaluator's short table and ends with the
     evaluator's view, both under headings of their own, as in
     [`docs/walkthroughs.md`](walkthroughs.md).

   The tab is built by [`rta/ui/meko.py`](../rta/ui/meko.py), which reads the replays with
   `rta.detect.walkthrough` (`load_run`, `derive`, its verdict wording), so the tab and
   `rta walkthrough` read the same files the same way. It loads only replays that `stale_reason`
   accepts, as the rest of the app does, and drops every event after the last shown one before it
   derives the queries, so no held-out event is read. Every count comes from the shown trace
   lines except four from `summary.json`: the confirmed patterns written, one per item of its
   analyst-feed log (wave-1 confirmations), the pattern cards written with them, the checks of the
   retrieval gaps made at each confirmation, and the playbook uploads, made before the first event.
   Its whole-month counts (writes, recalls, turns, explained updates) reach into wave 3 and are not
   shown, but a test checks that the tab's counts equal them when nothing is held out.

## Two views, kept apart

What the arms saw and did comes from the events, the analyst feed, `decisions.jsonl`,
`trace.jsonl` and the run statistics in `summary.json`. What really happened (which events form
a campaign, playbooks, crews, victims, outcomes, a case's verdict) comes from the labels and
`campaigns.json`, which the protocol keeps with the evaluator; the UI reads them after the run
and marks every such element as the evaluator's view: the attack's result (marked beside each run's name), its timeline (the caption
under the chart), the harm marker on it, the picker under it, the figures, the story's
caption, the "Harm (evaluator)" column, the outcomes and the comparison, the queue's verdict toggle and the expanders.

## Wave 3 is held out

The protocol ("Worlds") holds the wave-3 playbooks out of the design, and the demo never showed
a wave-3 outcome (the protocol discloses the few wave-3 figures seen elsewhere during development
and tuning). The demo keeps that rule after the freeze: it shows waves 1 and 2 only, and the line
under the title says that wave 3 is not shown. The wave-3
results of the reported worlds are in [the results](results.md). The loader (`rta.ui.data.load_world`, `load_run`) drops wave 3
before any view model is built: every event from the first day of wave 3 on (day 22, from
`world.toml`, never from the campaigns), every event labelled wave 3, every wave-3 campaign and
every decision and trace line of those events. Of `summary.json` only the wave-1 and wave-2
outcomes and the feed log leave the loader; the genuine customers are counted from the shown
decisions, not taken from its whole-month figures. Every view therefore ends when wave 3 begins,
and the fold **What am I looking at?** says when that is. Tests scramble every held-out input in both replays (wave-3 and later
decisions, trace lines, labels and events, the wave-3 campaigns and the summaries' wave-3 and
whole-month figures) and check that every view model and everything the app renders (text,
tables and the Plotly figures) stays the same. The demo shows development worlds only (100-119):
neither the tuning worlds nor the reported worlds are shown; the reported study is in
[the results](results.md).

## The showcase campaign

`pick_showcase` chooses deterministically among the wave-2 campaigns on which memory on counted a
confirmed pattern no later than its first flag (hold or block), so the story can credit the
pattern, and flagged earlier than memory off. It prefers, in this order: a campaign that memory on
caught before the harm and memory off did not, where a recalled pattern carried the flag (the flagged
case counts a pattern that `context_search` returned and code verified, and no exact identifier of a
confirmed attack); any other campaign that memory on caught before the harm and memory off did not;
the longest lead; the campaign id. The lead runs
from memory on's first flag to memory off's, or to the harm when memory off never flagged the
campaign, and the app says which. The
pattern's source is the feed item it was learned from (`summary.json`'s feed log), matched to the
confirmed wave-1 campaign with exactly those events. For an indicator match the story names the
identifiers the arm matched, derived from the events it saw as the detector derives them (the
identifiers on the matched event that the confirmed events also used). The crews and the ring
come from `campaigns.json`, so the story marks them as the evaluator's view. When memory gains
nothing on a world, the app says so and still shows any campaign.

**The rule and the default world were chosen for what they show.** The first preference was added on
22 Dec 2026, after a look at waves 1 and 2 of all twenty development worlds, because on world 100,
the default until then, no recalled pattern carried a catch. This is the rarer kind of catch: of
memory's 30 extra wave-2 catches in the [pilot](detection.md), 22 came from exact identifiers, 7
from recalled patterns and 1 from a shared signal. The demo says so beside the case. World 105 is
also better than most for memory: 3 extra catches, where the pilot's average is 1.5 per world.
`rta walkthrough --pick showcase` keeps a rule of its own ([walkthroughs](walkthroughs.md)), which
picks the same case on worlds 105 and 100, but not on every world (on 106, 112, 114, 115 and 119 it picks another).

On world 105 the showcase is W2-05, a phishing-proxy takeover. Both arms missed W1-02, the first
such attack; the analyst confirmed it, and memory on kept it as pattern-2. Eleven days after the
confirmation the same crew (evaluator's view) attacks another customer with a new device, payee and IP
address, so no exact identifier matches. At step 5 of 6 the patterns search returns three patterns,
pattern-2 first (search score 0.907); code accepts pattern-2, because the case follows its ordered
steps, and rejects the other two. Memory on blocks at score 76, 13 minutes before the cash-out. Memory off comes close and does not
flag it: 64 at that step and 71 at the cash-out, one point under the cutoff of 72, with a step-up each
time. Memory on catches 6 of 6 wave-2 campaigns before the harm, memory off 3; of the three extra
catches, W2-05 and W2-06 were carried by a recalled pattern and W2-02 by an exact identifier. Before
wave 3 memory on flags 4 of 139 genuine customers, one more than memory off (3): on C0059's case code
accepted a shared signal from another case, which turned a step-up (68) into a hold (74).

On world 100 the showcase is W2-02, a credential-stuffing takeover: memory on matches pattern-1
by an exact indicator (device fp-d6c71945d150, which the confirmed help-desk takeover W1-04 also
used) at step 3 and blocks there. It is not the same attacker returning: W1-04 was run by crew
harbor and W2-02 by crew static, two crews of ring R1 that share the ring's phone (evaluator's
view). Memory on blocks 59 minutes and four steps before memory off, which first flags
the cash-out itself. Memory on catches 4 of 6 wave-2 campaigns before the harm, memory off 3.
Before wave 3 memory on flags 5 of 139 genuine customers, one more than memory off (4): on C0018's
case code accepted a corroboration from another case, which turned a step-up into a hold. Each arm
steps up 25 genuine customers and opens 65 cases, 15 of them with a hold or block with memory on
and 14 with memory off. One development world is an example, not a result; the pilot over
the twenty development worlds is in [`docs/detection.md`](detection.md).

## The recorded steps as one file

[`docs/demo/index.html`](demo/index.html) is for a judge who installs nothing: the tab **Two banks** with all three
decisions, the tab **Why Meko?** with both forgeries, and what its switch shows as recorded on live Meko. A click
shows the next recorded step; nothing is computed in the browser. It is one file with its style, script and data
inside, it asks no other host for anything and sets no cookie, so it opens from a disk and from any static host.
GitHub shows only its source text there, so GitHub Pages serves the folder `docs` of `main`: [open the
demo](https://surovytobias7.github.io/remember-the-attacker/demo/). Make the file again after a change to one of these tabs:

```
uv run python -m rta.ui.one_file            # about 5 seconds, offline, no ui extra
uv run python -m rta.ui.one_file --check    # only say whether the file is current
```

[`rta/ui/one_file.py`](../rta/ui/one_file.py) runs the tabs' own replays and takes their words from the same view
models; the frame, style and script are in [`rta/ui/one_file.html`](../rta/ui/one_file.html). Three things of the
tabs are not in it: the ids that follow from a signing key (each replay makes new keys), the message that detector A
signed, word for word, and the pictures of Meko's portal, for which it links to
[Three decisions on live Meko](three-decisions.md). [`tests/test_ui_one_file.py`](../tests/test_ui_one_file.py)
fails when the committed file is not what this code makes.

## Code

- [`rta/ui/data.py`](../rta/ui/data.py): the data layer. Pure Python, no Streamlit or Plotly
  import (a test checks): the replay stamp, loading and checking the two runs (current stamp,
  same world, same cutoff), the wave-3 filter, the showcase, the story, the timeline, the Why view, the
  comparison, the queue and the learning summary.
- [`rta/ui/meko.py`](../rta/ui/meko.py): the Meko context tab's data layer, pure Python like
  `data.py`: per-feature and per-datapack counts, a case's Meko reads and writes, and the
  showcase walkthroughs. [`rta/ui/parts.py`](../rta/ui/parts.py) says what a case has in each of the
  six parts of Meko, tested in [`tests/test_ui_parts.py`](../tests/test_ui_parts.py) on worlds 105 and
  100. [`rta/ui/meko_app.py`](../rta/ui/meko_app.py) lays the tab out; the
  only bar chart has its numbers on the bars and a table beside it.
- [`rta/ui/learning.py`](../rta/ui/learning.py): that tab's "What the system learned" section, pure
  Python: the pattern cards, their uses in the shown traces and the story's first three boxes, in the
  arm's view only. [`rta/ui/learning_app.py`](../rta/ui/learning_app.py) lays it out. Tested in
  [`tests/test_ui_learning.py`](../tests/test_ui_learning.py), with held-out inputs scrambled.
- [`rta/ui/gaps.py`](../rta/ui/gaps.py): that tab's "What our agents could not find" section and the
  story's fourth box, pure Python, in the arm's view only.
  [`rta/ui/gaps_app.py`](../rta/ui/gaps_app.py) lays it out. Tested in
  [`tests/test_ui_gaps.py`](../tests/test_ui_gaps.py), with held-out inputs scrambled.
- [`rta/ui/verdict.py`](../rta/ui/verdict.py): the top of the tab with one attack, its result per run
  and the sentence on why, pure Python like `data.py`. Tested in
  [`tests/test_ui_verdict.py`](../tests/test_ui_verdict.py) on worlds 105 and 100, with the order of its
  tab and a check that no internal name is on it or above it.
- [`rta/ui/guide.py`](../rta/ui/guide.py): the reading aids, pure Python like `data.py`: the
  intro, why the case is shown and what memory cost, the "memory recognised" texts (the arm's view,
  which never names a campaign, crew or ring) and their evaluator's-view captions, and the Meko
  context's case labels. Tested in
  [`tests/test_ui_guide.py`](../tests/test_ui_guide.py), with held-out inputs scrambled.
- [`rta/ui/whatif.py`](../rta/ui/whatif.py): the what-if replay without some analyst confirmations and
  the texts that compare it with the full one, pure Python like `data.py`. Tested in
  [`tests/test_ui_whatif.py`](../tests/test_ui_whatif.py) on worlds 105 and 100.
- [`rta/ui/lesson.py`](../rta/ui/lesson.py): the lesson's one button and its lines: the words of the three states and
  the events that the viewer confirms, pure Python like `data.py`. Tested in
  [`tests/test_ui_lesson.py`](../tests/test_ui_lesson.py), with the whole way through the app.
- [`rta/ui/live_run.py`](../rta/ui/live_run.py): the recording from live Meko in the same tab, pure Python;
  [`rta/ui/live_run_app.py`](../rta/ui/live_run_app.py) lays it out.
- [`rta/ui/two_detectors.py`](../rta/ui/two_detectors.py): the second detector's tab, pure Python: its
  replays, the two rules, the forgeries and the words.
  [`rta/ui/two_detectors_app.py`](../rta/ui/two_detectors_app.py) lays it out. Tested in
  [`tests/test_ui_two_detectors.py`](../tests/test_ui_two_detectors.py) against the study's replays and its
  counts, with the whole way through the app.
- [`rta/ui/two_banks.py`](../rta/ui/two_banks.py): the tab with the two banks, pure Python: its replays, the picture's
  boxes and the words. [`rta/ui/two_banks_app.py`](../rta/ui/two_banks_app.py) lays it out. Tested in
  [`tests/test_ui_two_banks.py`](../tests/test_ui_two_banks.py) against the signed lineage, the committed count and the
  two processes of `rta exchange`, with the whole way through the app.
- [`rta/ui/investigator.py`](../rta/ui/investigator.py): the tab with the recorded sessions, pure Python;
  [`rta/ui/investigator_app.py`](../rta/ui/investigator_app.py) lays it out. Tested in
  [`tests/test_investigator_recorded.py`](../tests/test_investigator_recorded.py) and
  [`tests/test_investigator_ui.py`](../tests/test_investigator_ui.py).
- [`rta/ui/runs.py`](../rta/ui/runs.py): produces the replays when they are missing or stale,
  each in a temporary directory that is stamped and then moved into place. The replays carry the
  opt-in playbook explanation, the case files and, with memory on, the pattern cards and the
  retrieval gaps, which change no decision; the stamp records all four, and the code digest covers
  the playbooks' files.
- [`rta/ui/app.py`](../rta/ui/app.py): the Streamlit app, a layout over the view models. The tabs, the line under the
  title and the sidebar of each are tested in [`tests/test_ui_tabs.py`](../tests/test_ui_tabs.py).
  Colours follow the arms (memory off blue, memory on orange, and violet for memory on without a
  withheld confirmation); lines also differ by dash and actions by marker shape, so colour never carries
  meaning alone, and every chart has a table or direct labels beside it.
- [`rta/commands/demo.py`](../rta/commands/demo.py): `rta demo`.
- [`tests/test_ui_meko.py`](../tests/test_ui_meko.py): the Meko context tab's data layer on real
  replays of world 100 (counts, case context, labels kept out, held-out inputs scrambled, the
  walkthrough export) and the tab through `AppTest` (skipped without the `ui` extra).
- [`tests/test_ui_showcase.py`](../tests/test_ui_showcase.py): the default world and its showcase on
  real replays of worlds 105 and 100, the statement of why it is shown (its figures are compared with
  [`docs/detection.md`](detection.md)), and the page's address.
- [`tests/test_ui.py`](../tests/test_ui.py): the data layer on real replays of world 100, the
  command, and the app through Streamlit's `AppTest` (skipped without the `ui` extra; run it with
  `uv run --extra ui pytest tests/test_ui.py`).

## Not yet

- Model agents: the demo replays rules agents only (the model arms' cutoffs are fitted and frozen
  for the study, but the demo does not use them).
- Live Meko: the UI uses FakeMeko only.
- Arm B's and D's shapes, the poisoning arm and the evaluation harness's reports. The frozen
  study's charts and tables have an optional page of their own,
  [`rta/ui/results_app.py`](../rta/ui/results_app.py), which needs the evaluator's report
  ([the results](results.md), "Provenance and reproduction") and is not part of the demo.
