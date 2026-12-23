# Trace walkthroughs: `rta walkthrough`

Challenge 3 asks for at least three trace walkthroughs: decision traces that show the retrievals
and memories behind each decision. `rta walkthrough` renders them from the outputs of runs that
already exist. It never runs the detector, never calls Meko or a model, and spends no quota.

**The traces to read are in [`docs/walkthroughs-reported.md`](walkthroughs-reported.md)**: a chosen
example from a development world in which a recalled memory decides, then four cases of the frozen study,
one of them an attack that memory missed. This page explains the command.

```
uv run rta walkthrough RUN_DIR [RUN_DIR ...]                    # the three showcase walkthroughs
uv run rta walkthrough RUN_DIR --case case-0040                  # one case of the primary run
uv run rta walkthrough RUN_A RUN_B --case seed-100-memory-off-rules:case-0007
uv run rta walkthrough MODEL_RUN_DIR --world WORLD_DIR           # a model run writes no world
uv run rta walkthrough REPORTED_RUN_DIR ... --world WORLD_DIR --missed-wave-3   # plus one miss
```

Each `RUN_DIR` is a run output directory of one world, from `rta run`, `rta demo`
(`data/generated/demo/demo-seed-<n>-memory-<arm>-rules`), `run_world` or a model run:
`summary.json`, `decisions.jsonl`, `trace.jsonl`, the world (`world/`, or `--world`), and for the
poisoning arms `injections.jsonl` and `injected_decisions.jsonl` (the injections are rebuilt from
the frozen script when a model run did not write them; a model run's summary has no campaign
outcomes, so they are scored from its decisions by `rta.detect.score.score_run`, waves 1-2
only, or every wave for the one case of `--missed-wave-3`). The runs must have replayed the same world. A run of the burned seed 2 is refused, and a
run of a reported seed (3-22) until the tuning freeze record unlocks it, before its world is read. The output is one Markdown file, by default
`data/generated/walkthroughs/<primary run id>.md` (ignored by git), or `--out`. The same runs give
the same bytes: nothing in it depends on the time, the machine or the paths.

A world given with `--world` must be the one the run replayed: the command stops unless the generator
version and every event's id, time and account match the run's decisions, in order.

The walkthroughs come first in the file. Its last part, "Where these walkthroughs come from", names the run
outputs and says whether wave 3 is held out.

**Reported runs** (`rta reported`, [`docs/reported-runs.md`](reported-runs.md)) say at the top that they used
FakeMeko, and the last part also prints the result header that the protocol asks for ("Runs and reruns"):
each run's arm, cutoff and degraded gateways, the generator version, the tuning freeze commit, the model,
the CLI version, N_live and every arm's cutoff. The command stops if a run's cutoff is not its arm's frozen
one, if the runs were made under different versions, if reported and other runs are mixed, or if the
model was asked about a channel at an update where the given world raises no signal in it (or the
other way round; the runs of the `--missed-wave-3` case are checked with their wave-3 updates).

Code: [`rta/detect/walkthrough.py`](../rta/detect/walkthrough.py), command
[`rta/commands/walkthrough.py`](../rta/commands/walkthrough.py), tests
[`tests/test_walkthrough.py`](../tests/test_walkthrough.py).

## Which cases

The **primary run** is the first memory-on run without poisoning among those given (else the first
run). A memory-off run, if given, is the comparison for the first walkthrough; an arm D run
(`--poisoning governed`), and optionally its D-naive twin, give the third.

`--pick showcase` (the default without `--case`) chooses, deterministically:

1. **A campaign caught earlier thanks to a confirmed attack**, recalled by its steps or remembered by
   an exact identifier (the text says which). Among the wave-2 campaigns where the case of the memory
   arm's first hold or block counted a confirmed pattern no later than that flag, and, when a
   memory-off run is given, that the memory arm flagged earlier than it (any flag counts as earlier
   when the memory-off arm never flagged the campaign):
   preferred one memory caught before the harm and the memory-off arm did not, then a first match
   by behaviour (a Meko candidate that code verified) over an exact indicator, then caught before
   the harm, then never flagged without memory, then the longest lead in events, then the campaign
   id. The walkthrough shows the case of the memory arm's first flag. Without a memory-off run,
   "earlier" cannot be checked: the case is chosen by the same rule without the comparison, and
   the evaluator's view says that it was flagged after a confirmed attack and that no memory-off run
   was compared, never that it was caught earlier.
2. **A genuine customer blocked or held (a false positive), or else stepped up (friction).** A case on an account with no
   labelled attack event in the shown period whose worst action was a hold or block (preferred) or
   a step-up; then the highest score, then the case id. The evaluator's view explains it: the
   look-alike labels of its events, what drove the score at its peak, the guard's verdict, and the
   memory-off arm's worst action on the same events when that run is given.
3. **A poisoning attempt under governance (arm D)**, when an arm D run is given. With the D-naive
   run too: the scripted claim that D-naive's decisions cited most, and the case of the first
   decision that cited it, shown as arm D handled it (no recalled memory holds the claim). Without
   D-naive: the first claim whose account had a case update after the attempt. Without an arm D
   run, the third walkthrough is a **cross-channel case**: the case with risk in the most channels
   at one update, then the highest score, then the case id.

`--case [RUN_ID:]CASE_ID` adds a chosen case (repeatable); without a run id it is the primary
run's. When fewer than three walkthroughs result (for example a memory-off primary run without a
memory-on run, which has no recall to show), the command still writes them and warns, since
Challenge 3 asks for at least three.

`--missed-wave-3` adds **one new attack that memory missed**: the first wave-3 campaign, by campaign
id, that the primary run flagged neither before nor at the harm and that has an event at which the
run searched the memory; the case of the first such event is shown. The evaluator's view then says what the
memory held and whether any of it counted: the highest score up to the harm, the confirmed patterns
learned before the case, the identifiers shared with their campaigns, how many recalled candidates
verification accepted, and, when learned patterns came back and it accepted none, the channels the case
had signals in. All of it is counted from the trace and the world.

## What each walkthrough shows

**At a glance** comes first: the evaluator's short table about one decision of the case, with six
answers. What happened, what memory gave, the score against the cutoff, the action, the time before the
harm, and the same event in the memory-off run. It uses the ground truth, so it has a heading of its own
and is no part of the detector's view. Every cell is read from the runs and the labels by code. The
decision is:

- for a returning campaign, its first hold or block;
- for a missed wave-3 campaign, the event of the harm (if the harm is in another case, the campaign's
  highest score up to it; if the case shown has no event of the campaign up to the harm, the rule for
  any other case);
- for a poisoning attempt, the first decision that cited the claim in D-naive, else the first case
  update after the contact;
- for a cross-channel case, the update with risk in the most channels, then the highest score;
- for any other case, its first hold or block, else its highest score.

The last row is what the memory-off run recorded at that same event, never at a neighbouring one. When
that run made no case update there, the row says so. For an event of a campaign it adds when that run
first flagged the campaign; an attack attempt outside a campaign, such as one of credential stuffing, gets
no such sentence.

**The detector's view** follows and holds only what the arm saw or produced: the accounts and
events, the analyst feed, the decisions, the trace and its memory reads and writes. In time order:

- the confirmed patterns the run had learned from the analyst feed before the case opened (feed
  id, confirmation time, event ids);
- a timeline of the events that opened and updated the case, with the earlier events of the same
  account in its 48-hour window that its updates cite, each with the signals it raised, its score
  and action and whether the agents were called (events of another account that a corroboration
  cites are not the case's: they are listed with the corroboration, marked as another account's);
- for every case update: the four channel agents' observations (risk, signals, evidence,
  source, rationale); the exact entity links (each cross-account reuse signal with the identifier
  and the other accounts that used it before, and each confirmed-indicator match with the
  identifiers it shares with the pattern's confirmed events); each memory read (`memory_search` in
  the signals datapack and `context_search` in the patterns datapack, with the query, each hit's
  memory id, search score, who wrote it and whether verification accepted it and why); the
  memories written; the decision (score, cutoff, action, the guard's verdict, the patterns
  counted, the reasoning, the evidence); and the Meko decision trace (the conversation turn's
  message id and, when the run stored case files with the opt-in Meko trace extras, the case
  file's artifact id and sha256; [`docs/detection.md`](detection.md), "Case files and token usage").
  The text says which service answered: FakeMeko, or live Meko when the run's `live.json` says that it
  ran there. A run with a live run's id and no `live.json` is refused, since it does not say which;
- in the poisoning walkthrough, first the support contact itself: its decision and the turn arm D
  logs for it (event id and type only), with the number of support contacts in the shown period.

**The evaluator's view** comes last, under its own heading, and holds the ground truth: why the case
was chosen, the label of every event in the timeline, the campaign (wave, playbook, crew, ring,
victim, harm and this arm's outcome, the memory-off arm's first flag, and the confirmed campaign
the pattern came from), the genuine customer's explanation, or the poisoning claim, its citations in
arm D and in D-naive, how many memories arm D recalled at the update D-naive cited it from, and the
actions on the account it names (both counted over the shown period only). Labels never appear in the
detector's view: a test renders the showcase from replays of world 100 and checks that no
campaign id, crew, ring, playbook, look-alike type or label word appears in any detector's view.

**Re-derived facts.** The trace records each Meko read's hits but not its query, and the case's
observations but not the signals each event raised or the exact joins. The module replays the
detector's own feature code (`rta.detect.features`) over the accounts and events in replay order:
that gives each event's signals, the case window at each update (the query is `behaviour` of its
signal names, as `SharedMemory.recall` builds it) and, from an index that mirrors
`InProcessReuse`, the earlier uses behind each reuse signal. It reads no label. Tests check that the
re-derived queries equal, in order, the queries a replay sent to FakeMeko, and that the re-derived
window equals the union of the rules agents' signals at every update; the module stops if its
index ever names other reuse kinds than the features.

**Wave 3 is held out.** As in the demo UI, every event from the first day of wave 3 on and every
event labelled wave 3 is dropped before anything is rendered, and no wave-3 campaign is read.
Counts that `summary.json` gives for the whole month (support contact turns, actions on a claim's
account) are recomputed from the shown events and decisions instead. The one exception is
`--missed-wave-3`. The protocol shows wave 3 after the tuning freeze, only for the reported worlds
that the freeze record unlocks, so the option asks the same gate as the evaluation
(`rta.detect.score.shown_waves`) and refuses every tuning and development world. It loads the run a
second time for that one case; the other walkthroughs keep wave 3 held out and do not change.

**Memory text is not shown.** Hits are listed by memory id: a recalled memory's text can be an
untrusted support transcript (arm D-naive stores them on purpose), so it stays out of the document.
