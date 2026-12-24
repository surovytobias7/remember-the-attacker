# Returning attackers who reuse no identifier, with the study's model agents

**Exploratory.** Not part of the frozen study, no result of an arm, and nothing in an arm changes for it.

> **The question.** When returning attackers reuse no exact identifier, does memory's lead hold with the
> study's detector, whose agents are Claude, as it did with rules agents?

Memory matters most in this case. It was first [counted with rules agents](no-reuse.md#the-offline-result): of 120
returning campaigns they caught 58 before the harm with memory and 2 without it. They flagged 83 and
76 of 2,680 genuine customers. All of this, here and there, is on FakeMeko, not on live Meko.

<!-- result: written by `rta noreusemodel score` -->
- **The lead holds with model agents.** With memory they caught 50 of 120 returning campaigns before the harm, without it 6: 44 more (95% interval 31 to 55). They flagged 88 and 96 of 2,680 genuine customers.
- Every campaign caught only with memory had memory evidence in force.
- The rules agents' lead was 56, with 83 and 76 genuine customers flagged. The model agents' lead is smaller.
- Campaigns caught only without memory: 4.

Development worlds, FakeMeko, waves 1 and 2. Cutoffs: 88 without memory, 89 with it,
and 72 for the rules agents.

|  | Model, memory off | Model, memory on | Difference (95%) | Rules, memory off | Rules, memory on |
| --- | --- | --- | --- | --- | --- |
| **Wave 2 caught**, of 120 | 6 | 50 | +44 (31 to 55) | 2 | 58 |
| Wave 1 caught, of 100 | 36 | 45 | +9 | 49 | 53 |
| Genuine customers flagged, of 2,680 | 96 | 88 | -8 (-18 to 2) | 76 | 83 |

| Returning campaigns caught only with memory, by | Model agents | Rules agents |
| --- | --- | --- |
| a recalled pattern | 48 | 49 |
| another customer's case | 0 | 7 |
| an exact identifier | 0 | 0 |
| no memory evidence | 0 | 0 |
| Caught only without memory | 4 | 0 |
| Genuine customers flagged, memory off and on, of 2,680 | 96 and 88 | 76 and 83 |

Of the 56 campaigns that the rules agents caught only with memory, the model agents with
memory caught 49, and 48 of these not without it.

| Wave 2 by playbook | Campaigns | Model, memory off | Model, memory on | Rules, memory off | Rules, memory on |
| --- | --- | --- | --- | --- | --- |
| A1, credential stuffing | 20 | 0 | 0 | 0 | 0 |
| A2, phishing proxy | 20 | 0 | 2 | 1 | 3 |
| A4, SIM swap | 20 | 4 | 0 | 0 | 0 |
| A5, help-desk reset | 60 | 2 | 48 | 1 | 55 |
| Genuine customers flagged, of 2,680 |  | 96 | 88 | 76 | 83 |

Both arms at the same cutoff, from the same runs:

| Cutoff | Wave 2 caught, of 120: off | on | Genuine customers flagged, of 2,680: off | on |
| --- | --- | --- | --- | --- |
| 72 | 95 | 96 | 389 | 386 |
| 80 | 86 | 87 | 270 | 270 |
| 85 | 24 | 79 | 155 | 153 |
| 88 | 6 | 56 | 96 | 99 |
| 89 | 1 | 50 | 83 | 88 |
| 90 | 1 | 49 | 66 | 76 |
| 95 | 0 | 49 | 5 | 20 |

World by world:

| World | Wave 2 caught, of 6: off | on | Genuine customers flagged, of 134: off | on |
| --- | --- | --- | --- | --- |
| 100 | 0 | 3 | 7 | 6 |
| 101 | 0 | 3 | 4 | 4 |
| 102 | 1 | 3 | 6 | 4 |
| 103 | 0 | 3 | 1 | 3 |
| 104 | 0 | 3 | 3 | 3 |
| 105 | 0 | 4 | 4 | 4 |
| 106 | 0 | 4 | 4 | 4 |
| 107 | 0 | 3 | 3 | 3 |
| 108 | 1 | 2 | 4 | 3 |
| 109 | 1 | 1 | 4 | 4 |
| 110 | 0 | 3 | 10 | 7 |
| 111 | 0 | 3 | 6 | 4 |
| 112 | 0 | 3 | 7 | 8 |
| 113 | 1 | 1 | 4 | 4 |
| 114 | 1 | 3 | 6 | 4 |
| 115 | 0 | 1 | 5 | 5 |
| 116 | 0 | 3 | 6 | 6 |
| 117 | 0 | 1 | 1 | 2 |
| 118 | 0 | 3 | 8 | 7 |
| 119 | 1 | 0 | 3 | 3 |

How the 40 runs went, 2026-12-23T16:56:21Z to 2026-12-23T23:45:44Z:

- 8,714 calls of claude-opus-5-5 (Claude Code 2.1.346)
- calls without a valid answer: 5; cut off when a process ended: 0
- pauses at a limit: 1; runs started more than once: 0
- inputs answered more than once: 0
- code: 06129f273323ed0db0acfd570f4cef04f12755e0

Every campaign is in [`docs/results/no-reuse-model.json`](results/no-reuse-model.json).
<!-- end of the result -->

## The rule

Written on 23 December 2026, before any model call for this page.

**The worlds.** All 20 development worlds, seeds 100 to 119, of the stress study's variant
`reuse-0-shown-ring-0` ([what it changes](stress-worlds.md#breaking-the-rings-link)). They are the worlds of the
count with rules agents, read by the same code. A replay stops at the first second of wave 3's first day. That
wave is held out on development worlds: it reaches no replay and is not counted. The customers who are victims
only there are left out of the genuine customers.

**The arms.** The study's arm A (model agents, no memory) and arm C (the same agents, with shared signals and
confirmed patterns): the frozen prompts, rules and [pinned model](model-mode.md), and a new, empty FakeMeko for
each run. Nothing else is switched on.

**The cutoffs.** The frozen ones of [`rta/tuning-freeze.json`](../rta/tuning-freeze.json): **88** without memory
and **89** with it. The question is about the study's detector, and these cutoffs are part of it. The stress study
fitted its cutoffs on the variant's own tuning worlds 0 and 1. That is not done here, for two reasons:

- It would ask almost the same questions again. A fit reads genuine customers only. In worlds 0 and 1 they
  have 309 case updates, and between the main world and the variant the agents' input is the same in all 309,
  with and without memory, except for the numbers of events and cases. The memory evidence that code adds to the
  score is the same in 308. So a new fit would differ from the frozen one mostly by the model's chance.
- It costs 1,233 more calls. So it is not reported as a check either.

Instead, the page shows both arms at each of the cutoffs 72, 80, 85, 88, 89, 90 and 95, from the same runs. This
table decides nothing.

**The runs.** One run per world and arm, 40 in all, world by world, first without memory. The command takes no
seed and no arm, so none can be chosen, repeated or left out. No run uses another run's answers. A model call
never falls back to the rules.

**A failed run.** At a usage limit a run waits. A run that fails or is killed is started again and keeps the answers
it has. Only the open questions are asked again, also those that the model refused or answered in a wrong form. A
complete run is never run again. The page says how many runs were started more than once and how many calls
failed. **Nothing is counted before all 40 runs are complete**, and until then the command shows no outcome. If a
run cannot be completed, this page names it and says why, and it reports no numbers from the others.

**What is counted.** For both arms:

- the returning campaigns (wave 2) caught before the harm: one of the campaign's events before its completion
  scores at least the arm's cutoff;
- the genuine customers flagged at least once, beside every such number;
- for each catch with memory, the strongest memory evidence in force at the first flag: an exact identifier of a
  confirmed attack, a recalled pattern, another customer's recent case, or none;
- the campaigns caught only with memory, and those caught only without it;
- as a description: wave 1, the playbooks, each world, and how many of the campaigns that the rules agents caught
  only with memory are caught here.

**The uncertainty.** 20 whole worlds are drawn from the 20 with replacement, 10,000 times (seed 20261223). Both
runs of a world stay together. The interval goes from the 250th lowest to the 250th highest total. It shows how
much the numbers depend on which worlds were drawn. It does not show how a second run of the same worlds would
differ.

**The answer.** The model's answers vary by chance, so an arm can catch a campaign that the other one misses
without any help from memory. That is why the lead is counted twice: once in full, and once without the extra
catches that had no memory evidence. The campaigns caught only without memory are subtracted both times.

- *The lead holds:* the whole interval is above zero for both.
- *Memory did worse:* the whole interval of the full lead is below zero.
- *Not shown:* everything else.

**What counts against memory,** and is said in the result whatever the answer is:

- an interval that reaches zero, for either lead;
- a smaller lead than the rules agents' 56;
- more than 5% of the genuine customers flagged with memory, the limit at which the cutoffs were fitted;
- more than one percentage point more genuine customers flagged with memory than without it, the study's limit
  for a price too high;
- campaigns caught only without memory.

**This rule is not blind.** The rules agents' result on these 20 worlds is known, campaign by campaign. 54 of
their 56 extra catches are one attack, the help-desk reset.

## What it cannot show

- That live Meko does the same. FakeMeko answers here.
- That Meko's search is needed. With rules agents, code that goes through the detector's own records
  [catches the same campaigns and 3 more](no-reuse.md#is-it-really-the-search).
- That memory helps against attacks in general. The simulator's returning attackers repeat a playbook that wave 1
  used, and these are development worlds of one variant.
- The false alarms of a whole month. The replay ends before wave 3, so fewer genuine customers are flagged than in
  the study's 30 days, in both arms.

## Running it

```sh
uv run rta noreusemodel plan      # counts the calls and makes none
uv run rta noreusemodel run       # makes every run that is not complete; the same command resumes
uv run rta noreusemodel status    # which runs are complete; shows no outcome
uv run rta noreusemodel score     # counts the 40 runs; makes no call
```

`plan` counts **8,709 calls** before retries: 4,216 without memory and 4,493 with it. The study's reported runs took
1.24 and 1.30 seconds per call at 4 calls at a time ([results](results.md)), which gave an estimate of about 3 hours. A usage
limit adds its pause, up to 3.2 hours in those runs. The 40 runs took 6 hours 49 minutes, with one pause.

As a service on a server that is [set up for model runs](model-mode.md#running-on-a-server), in a folder of its own
that stays on one commit:

```sh
export RTA_CLAUDE_HOME="$HOME/.rta/claude-noreuse"   # every start empties this folder, so no other run may use it
uv run rta model check                               # must confirm the pin and print "login: token"; no model call
systemd-run --user --collect --unit=rta-noreuse-model --working-directory="$PWD" \
  --setenv=PATH="$PATH" --setenv=RTA_CLAUDE_HOME="$RTA_CLAUDE_HOME" \
  --property=Restart=on-failure --property=RestartSec=5min --property=RestartPreventExitStatus=2 \
  --property="RestartForceExitStatus=SIGTERM SIGINT SIGHUP" \
  --property=StartLimitIntervalSec=1d --property=StartLimitBurst=10 \
  --property=StandardOutput=append:"$PWD/noreuse-model.log" \
  --property=StandardError=append:"$PWD/noreuse-model.log" \
  "$PWD/.venv/bin/rta" noreusemodel run --parallel 4
```

- **A usage limit** needs nothing: the run waits for the reset and goes on.
- **A failure or a kill:** the service starts again after 5 minutes, with at most 10 starts a day. After that, after
  a reboot, or after `systemctl --user stop rta-noreuse-model`, give the same command again. Exit code 2 is a
  refusal, for example another CLI version than the pinned one, and is not repeated.
- **The folder:** the runs are in `data/generated/noreuse-model/`, the answers in `data/generated/model-cache/` and
  the calls in `data/generated/model-calls/`. Keep all three until the count is published. With a scripted model they
  took about 2.5 MB per run, so 100 MB in all.

After the last run, `uv run rta noreusemodel score --publish docs` writes
`docs/results/no-reuse-model.json` and the result on this page from the same numbers.
