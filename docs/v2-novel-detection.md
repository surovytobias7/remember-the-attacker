# Novel attacks without model calls: local anomaly scoring and step-up reassessment

This is an offline v2 experiment beside the [hybrid](hybrid.md) and the [v2 plan](v2-protocol.md).
It asks whether model-free local logic can catch more novel (wave 3) campaigns early without new
model calls. A uses no memory. On the 20 reported worlds A caught 10 of 100 novel campaigns early
and C caught 2. The hybrid restored 10 but flagged 136 of 2,680 benign customers. In wave 3 every
campaign reached the agents and 69 of 100 were stepped up without a hold. In 49 of them more
events arrived after the step-up.

The frozen v1 study, its arms, prompts, rules, cutoffs, freeze record and results are unchanged.
Everything here is new opt-in code. The frozen pipeline imports none of it.

## What was built

- **Local anomaly scorer** (`rta/detect/anomaly.py`). For each account it compares events with
  the trusted day-0 snapshot ([customer profiles](v2-protocol.md), `rta/detect/profiles.py`).
  It reads the snapshot and the events up to the current one, in replay order (timestamp, then
  event id). Each event can raise evidence of one of three takeover stages:
  - *Access:* a device the account did not have on day 0, a foreign non-VPN country, a hosting
    network, a session continued on another fingerprint, authentication pressure (bursts of
    failed passwords or denied pushes, or a success after many prompts) or a sensitive support
    call from an unregistered number.
  - *Change:* a sensitive support request, a credential change, a contact change or a limit
    change.
  - *Money:* adding a payee unknown on day 0, or a transfer to a payee added in the window.

  The score sums the weights of the distinct kinds in the window. Each ordered stage pair on
  distinct events adds a bonus: access before change, access before money and change before
  money. Three or more suspicious events on two or more channels within an hour add a velocity
  bonus. The weights are fixed priors on the scale of the frozen detector's signals. The scorer
  never adds observed devices or payees to the trusted set.

  A *direct hold* needs four things. The current event must raise change or money evidence that
  completes a stage pair. The window must hold evidence from at least two channels and two
  events. The score must reach `hold_at`.
- **Step-up reassessment** (`rta/detect/reassess.py`). The baseline first steps up an event in a
  case. A later event of the same account and case, within the window after that first step-up,
  triggers a hold only when all of these hold:
  - The event itself raises an evidence kind the case has not shown before. "Shown" covers every
    event of the case, plus the kinds active in the window when the case began, not only the
    scorer's window.
  - The local score reaches `reassess_at`, with evidence from at least two channels.

  These never escalate:
  - The step-up itself, repeated or standing step-ups, or repeated evidence.
  - Elapsed time, or a missing challenge outcome. Silence is never read as a failed challenge.
  - Another case, another account, or an event after the window ends.

  Each case gets at most one reassessment. It ends for good when it escalates, when its window
  ends, or when the baseline holds or blocks. A continuing step-up in the same case never
  starts another. A new case starts afresh.
- **Policies on saved decisions** (`rta/eval/novel.py`). Each policy keeps a floor's action. It
  may only raise an allow or a step-up to a hold. The floors are A and `indicator_only` from the
  [v2 plan](v2-protocol.md). The extras are `anomaly`, `reassess` and `combined`. Reassessment
  always follows A's own cases and step-ups. Floor holds and blocks are never lowered.
  `compare` counts event-level downgrades against A for every policy and refuses to report if
  any policy other than C has one. Tests cover every combination of A action, C action,
  indicator match and extra hold.
- **Command** `rta novel` (`rta/commands/novel.py`):
  - `--calibrate` reruns the threshold grid on rules-only replays of worlds 100–119 and 0–1. It
    refuses every other world before it replays anything.
  - `--runs DIR` is the read-only diagnostic on saved runs. It uses the frozen parameters and
    accepts no overrides.

  The command prints JSON. It never calls Claude or Meko and writes no run.

## Calibration (development worlds 100–119, tuning worlds 0–1 only)

No model decisions exist for these worlds, and none were created. Calibration used rules-only B0
replays as the floor and as the source of step-ups. B0 ran with memory off at its frozen cutoff
72, in memory, writing nothing. On these worlds the protocol scores only waves 1 and 2, so wave 3
never entered any choice. Labels were used only for scoring.

The weights and features were set during development on worlds 100–119. Plain sequence rules
cost 35 to over 800 extra benign customers there, for about 20 to 50 extra early catches. The world
generates genuine look-alikes of every attack shape ([world](world.md#keeping-the-label-out-of-the-data)).
Examples are help-desk resets onto a new phone and household laptops paying someone new.

The grid (`rta/eval/novel_calibration.py`):

| Parameter | Values |
|---|---|
| `hold_at` | 12, 14, 15, 16, off |
| `reassess_at` | 12, 14, 15, 16, off |
| window | 6 h, 24 h, 48 h, 7 days |
| minimum stage pairs for a direct hold | 1, 2, 3 |

The selection rule was written into the code before the grid ran:

1. On worlds 100–119 pooled, keep configurations that add at most 0.3% of the benign cohort over
   B0 (8 of 2,680). That is the headroom between A's 126 and the 134 allowed on the reported
   worlds.
2. Among them, take the most early catches added in waves 1 and 2. Break ties by fewer added
   benign customers, then stricter thresholds, then the shorter window.
3. Check the choice on worlds 0–1: B0 plus the policy must stay within the pooled 5% budget.

**The primary rule selected nothing.** Every configuration that added a catch broke the 0.3%
limit. Direct holds never fit at any threshold: at `hold_at` 16 they add at most one catch, and at 15
or lower they add 35 or more benign customers. After seeing this, and before reading any reported
decision, we added a disclosed secondary rule with the same steps and a 0.5% limit (13 of
2,680). Its choice is frozen in `rta.detect.anomaly.FROZEN`:

| Parameter | Frozen value |
|---|---|
| direct holds | off (`hold_at` 99) |
| `reassess_at` | 14 |
| window | 6 hours |

| Worlds | Policy | Wave 1 early | Wave 2 early | Benign customers flagged |
|---|---|---:|---:|---:|
| 100–119 | B0 | 49 / 100 | 80 / 120 | 93 / 2,680 |
| 100–119 | B0 + reassess | 70 / 100 | 99 / 120 | 106 / 2,680 |
| 0–1 | B0 | 5 / 10 | 7 / 12 | 10 / 268 |
| 0–1 | B0 + reassess | 6 / 10 | 10 / 12 | 11 / 268 (within 5%) |

The parameters were committed in `82e4e77` before the diagnostic below ran.
`uv run rta novel --calibrate` reproduces the grid. It reports the primary rule's empty choice,
the secondary choice and whether `FROZEN` matches it.

## Retrospective diagnostic on the reported runs (exploratory)

The diagnostic first ran once, after the freeze, with no tuning afterwards. Review round 1 then
found two defects in the step-up reassessment of that code (`1731256`):

- A continuing step-up could start a second reassessment in the same case after the first had
  expired.
- Evidence the case had shown before the scorer's window could count as new again.

Both fixes make reassessment stricter and change no parameter. Rerunning `rta novel --calibrate`
after the fixes gave the same choice and the same development and tuning numbers. The diagnostic
then ran a second and final time with the corrected code (`519a6ad`). The table below shows the
corrected run. The first run differed only in benign customers flagged: 169 instead of 167 for
every `reassess` and `combined` row. The command, with the usual folder:

```sh
uv run rta novel --runs data/generated/reported
```

It needs the saved reported runs, which are not in the repository ([reported runs](reported-runs.md)).

It read the saved runs and wrote nothing into them. File listings taken before and after each run
were identical. Setup: FakeMeko, worlds 3–22, world-v1.1, freeze
`bebcd298d20bcd1dcb9b6a0eddf343397ceef897`, `claude-opus-5-5`, CLI 2.1.346, N_live 0. Frozen
cutoffs: B0 72, A 88, B 88, C 89, D 89 and D-naive 89. There were no degraded worlds. The A, C,
hybrid and `indicator_only` rows match [hybrid](hybrid.md) and [v2 plan](v2-protocol.md).

| Policy | Wave 1 early / 100 | Wave 2 early / 120 | Wave 3 early / 100 | Benign customers flagged / 2,680 | Downgrades vs A |
|---|---:|---:|---:|---:|---:|
| A | 42 | 75 | 10 | 126 | 0 |
| C | 47 | 108 | 2 | 125 | 207 |
| hybrid | 51 | 108 | 10 | 136 | 0 |
| indicator_only | 51 | 105 | 10 | 126 | 0 |
| A+anomaly | 42 | 75 | 10 | 126 | 0 |
| A+reassess | 69 | 92 | 29 | 167 | 0 |
| A+combined | 69 | 92 | 29 | 167 | 0 |
| indicator_only+anomaly | 51 | 105 | 10 | 126 | 0 |
| indicator_only+reassess | 75 | 112 | 29 | 167 | 0 |
| indicator_only+combined | 75 | 112 | 29 | 167 | 0 |

The `anomaly` rows equal their floors because direct holds are frozen off. `combined` therefore
equals `reassess`.

**No candidate meets all targets.** For `indicator_only+reassess` against each target:

- **Wave 2:** 112 of 120 (93%) meets the 90% target.
- **Wave 3:** 29 of 100 misses the 30% target by one campaign. That is still 19 more than A, the
  hybrid or `indicator_only`.
- **Benign:** 167 of 2,680 (6.2%) misses the 5% target (134) by 33 customers.
- **Downgrades vs A:** zero, as required.

On the development worlds, the B0 proxy added 13 benign customers. On the reported worlds,
A's step-ups added 41. The model steps up far more genuine customers than the rules do, so a
rules-only calibration underestimated the benign cost. Leave every variant offline.

### Limitations

- These worlds were inspected before ([hybrid](hybrid.md#exploratory-results-on-previously-inspected-data)),
  and the wave 3 limitations there apply to every row. Wave 3 changes playbooks and
  infrastructure, and [world](world.md) describes the wave 3 playbook families. Those
  descriptions were visible while the features were designed, so the features may reflect them.
  No wave 3 label from any world was scored during design or calibration.
- The secondary selection rule was added after the primary rule selected nothing. This was based
  on development results only, but it is still a post-hoc change.
- B0 stands in for A during calibration, and the two differ. The reported benign cost was more
  than three times the development cost.
- Equal counts can cover different campaigns. Counts are pooled. The diagnostic reports no
  uncertainty and no per-world results.

## Gated reassessment on fresh calibration data (opt-in, version `reassess-gated-v1`)

This section adds a second, opt-in reassessment beside the frozen one above. It changes no frozen
v1 code and none of the parameters frozen above (`rta.detect.anomaly.FROZEN`). The aim is fewer
genuine customers flagged with no lost early catch. The reported numbers above are spent: this work
did not read, run or score the reported runs or the v1 seeds 2–22, and it generated and scored no
v2 test world.

### Data and stand-ins

- **Seed sets.** The eight v2 calibration worlds `v2/cal/01`–`v2/cal/08` ([v2 worlds](v2-worlds.md)),
  scored on waves 1–3, and the development worlds 100–119, scored on waves 1 and 2 only. The
  calibration worlds' wave 3 holds only the calibration families, so scoring it is allowed. No
  tuning world (0–1) is used here. The calibration worlds were written once with
  `uv run rta v2worlds generate --all-calibration`; the calibration code rebuilds them in memory
  from the same scenario ids, which gives the same worlds.
- **Floor.** Rules-only B0 replays (memory off, frozen cutoff 72), in memory, writing nothing.
  This work used no model decision on these worlds and created none. The model runs of the
  [v2 calibration](v2-calibration.md) were made later, on 24 December 2026, and are not part of it.
- **Two stand-ins for A's step-ups.** B0 under-stated the benign cost of the frozen reassessment
  (13 extra customers on worlds 100–119 against 41 on the reported worlds), because A steps up far
  more events than B0. So every configuration is scored twice:
  - `S0`: B0's own actions.
  - `S40`: B0's actions, with every allowed event inside a case whose score is 40 or more raised to a
    step-up. This pessimistic stand-in was fixed before it was run. In the prototype, 30 instead
    of 40 gave the same counts. A step-up is not a flag, so
    the floor's own counts do not change; only the reassessment sees more step-ups.

### Diagnosis: why reassessment holds genuine customers

`rta novelgated --diagnose` counts the frozen reassessment's holds on these worlds with its
look-alike type (from the labels, read for scoring only). Holds on the victims of development wave
3 are left out, so no development wave-3 label is used. One such row was printed once, by mistake,
in an early version of the diagnostic script. That early version also counted, pooled into
totals, the evidence kinds of holds on development wave-3 victims. Neither was used for any choice.

On the scored campaigns and genuine customers, every hold of the frozen reassessment was
triggered by *money* evidence: either a new payee, or a transfer to a payee added in the window.
The useful holds and the costly ones differ in which of the two fired:

- **Attack holds.** Every hold on an attack event in waves 1 and 2 was raised by a new payee being
  added, after an access or change step-up (a help-desk takeover or a foreign login on a new
  device). No attack hold on these worlds was triggered by `transfer_new` alone. Neither policy held
  an event of a calibration wave-3 family.
- **Genuine holds under `S40`.** The largest group was fingerprint drift (11 holds on calibration,
  28 on development). A browser update inside a running session raises `session` (weight 3) and
  `device`. The genuine customer then adds a payee and pays it in the same session, so the
  first-time transfer is the "new" evidence that escalates. Routine, travel, shared new payee,
  new phone and contact-update holds were rarer and had the same `transfer_new` trigger. So did
  three device-upgrade holds on each seed set.
- **Genuine holds under both stand-ins.** Help-desk resets, relatives calling support for a parent,
  and device upgrades behind a self-hosted VPN followed by a new payee. They raise the same evidence
  kinds, in the same order, as the help-desk takeover and the foreign-login playbooks. No local
  gate tried here separates them from attacks.
- **No hold reached a new customer.** Their day-0 snapshot has no devices or payees, so they raise
  no device or payee evidence.

Holds by what they hit, pooled per seed set (`rta novelgated --diagnose`). "Customers" counts
genuine customers flagged by the policy and not by the floor. The other columns count held events.

| Seed set | Stand-in | Policy | Attack holds (waves 1/2/3) | Customers | Fingerprint drift | Help-desk / relative calls | Device upgrade | Other genuine |
|---|---|---|---|---:|---:|---:|---:|---:|
| v2/cal/01–08 | S0 | frozen | 6 / 2 / 0 | 7 | 0 | 7 | 6 | 0 |
| v2/cal/01–08 | S0 | gated v1 | 6 / 2 / 0 | 4 | 0 | 7 | 3 | 0 |
| v2/cal/01–08 | S40 | frozen | 6 / 2 / 0 | 20 | 11 | 7 | 6 | 2 |
| v2/cal/01–08 | S40 | gated v1 | 6 / 2 / 0 | 4 | 0 | 7 | 3 | 0 |
| 100–119 | S0 | frozen | 21 / 19 / – | 13 | 1 | 12 | 9 | 0 |
| 100–119 | S0 | gated v1 | 21 / 19 / – | 9 | 0 | 12 | 6 | 0 |
| 100–119 | S40 | frozen | 21 / 19 / – | 46 | 28 | 12 | 9 | 7 |
| 100–119 | S40 | gated v1 | 21 / 19 / – | 9 | 0 | 12 | 6 | 0 |

"Other genuine" includes one genuine event of a wave-1 or wave-2 victim (development, `S40`).

### Gates

The gated reassessment (`rta/detect/reassess_gates.py`) is the frozen one plus three optional gates:

- **Session gate (`same_agent`).** A session continued on another fingerprint raises `session`
  evidence only when the user agent family or the operating system changed too. A browser or app
  update changes the fingerprint and keeps both. The other evidence is unchanged.
- **Trigger gate (`no_transfer_new`).** A transfer to a payee added in the window still counts in
  the score, but cannot be the new evidence that escalates a case on its own.
- **Cross-channel gate.** The new evidence must arrive on a channel other than the channel of the
  case's first step-up.

A trigger that a gate rejects does not end the reassessment. A later event in the window may still
escalate the case. As in the frozen reassessment, every kind an event raises counts as shown for
the rest of the case, rejected or not. A kind a gate rejected once is therefore never new again in
that case. For the cross-channel gate, this means a kind first raised on the step-up's channel
cannot escalate later on another channel.

### Grid and selection rule (fixed before the grid ran)

| Parameter | Values |
|---|---|
| session gate | off, `same_agent` |
| trigger gate | all kinds, `no_transfer_new` |
| cross-channel gate | off, on |
| `reassess_at` | 13, 14, 15, 16 |
| window | 6 h, 24 h |

Direct holds stay off (`hold_at` 99), and the weights are the frozen ones. The reference is the
frozen reassessment, scored the same way. An *evaluation* is one seed set under one stand-in, so
there are four.

1. **Eligible** configurations meet all of these:
   - In every evaluation and every scored wave, early catches are at least the reference's.
   - In every evaluation, added benign customers are at most the reference's.
   - Pooled over the four evaluations, added benign customers are strictly fewer than the
     reference's.
2. **Choice.** Take the fewest added benign customers under `S40`, pooled over both seed sets. Break
   ties in this order:
   1. fewer added benign customers under `S0`, pooled;
   2. more added early catches, pooled over all four evaluations;
   3. fewer gates on;
   4. `reassess_at` closer to 14, the higher one on equal distance;
   5. the shorter window.
3. **No choice.** If nothing is eligible, nothing is selected and the gated policy stays disabled.
   There is no secondary rule.
4. **Reported only.** For each evaluation, whether the floor plus the policy stays within 5% of the
   benign cohort. This check does not enter the choice.

**Disclosure.** While diagnosing, before this rule was written, an exploratory prototype scored
the session and trigger gates at `reassess_at` 14–16 with the 6-hour window on these same worlds.
That prototype treated a rejected trigger as ending the reassessment. The rule above was written
after those numbers were seen. The final grid runs on the committed code.

### Grid results

`uv run rta novelgated --calibrate` runs the grid in about four minutes and prints every row. The
grid first ran on commit `1fb8548`, after the rule above was committed in `eb4687b`.

**The rule selected one configuration**, frozen as `rta.eval.novel_gated.GATED_V1`
(version `reassess-gated-v1`):

| Parameter | Value |
|---|---|
| session gate | off |
| trigger gate | `no_transfer_new` |
| cross-channel gate | off |
| `reassess_at` | 14 (as frozen) |
| window | 6 hours (as frozen) |
| weights, direct holds | the frozen ones (`hold_at` 99) |

24 of the 64 configurations were eligible. Three others tied with the choice on every count:
the trigger gate combined with the session gate, the cross-channel gate or both. The rule's
"fewer gates" step then chose the trigger gate alone. Every configuration with `reassess_at` 15 or
16 lost early catches. The session gate alone (14, 6 h) was eligible but added more
genuine customers (7, 7, 12, 12) than the choice.

Added benign customers over the floor for some of the rows, with waves 1/2(/3) early catches added.
Every row listed keeps the reference's catches: 6/2/0 on calibration and 21/19 on development.

| Configuration (`reassess_at` 14, 6 h) | cal S0 | cal S40 | dev S0 | dev S40 | Eligible |
|---|---:|---:|---:|---:|---|
| reference: frozen reassessment | 7 | 20 | 13 | 46 | – |
| session gate | 7 | 7 | 12 | 12 | yes |
| cross-channel gate | 4 | 8 | 10 | 13 | yes |
| **trigger gate (chosen)** | **4** | **4** | **9** | **9** | **yes** |
| trigger + session + cross-channel | 4 | 4 | 9 | 9 | yes |
| trigger gate, `reassess_at` 15 | 2 | 2 | 6 | 6 | no: loses 2 / 0 and 10 / 5 catches |

### Calibration tables per seed set

Calibration worlds `v2/cal/01`–`08`, all three waves scored. The cohort is 1,072 genuine
customers, so 5% is 53. There are 40 wave-1, 48 wave-2 and 40 wave-3 campaigns.

| Stand-in | Policy | Wave 1 early | Wave 2 early | Wave 3 early | Benign customers flagged | Within 5% |
|---|---|---:|---:|---:|---:|---|
| – | B0 floor | 16 / 40 | 36 / 48 | 20 / 40 | 46 / 1,072 | yes |
| S0 | B0 + frozen reassess | 22 / 40 | 38 / 48 | 20 / 40 | 53 / 1,072 | yes |
| S0 | B0 + gated v1 | 22 / 40 | 38 / 48 | 20 / 40 | 50 / 1,072 | yes |
| S40 | B0 + frozen reassess | 22 / 40 | 38 / 48 | 20 / 40 | 66 / 1,072 | no |
| S40 | B0 + gated v1 | 22 / 40 | 38 / 48 | 20 / 40 | 50 / 1,072 | yes |

Development worlds 100–119, waves 1 and 2 scored. The cohort is 2,680, so 5% is 134. There are
100 wave-1 and 120 wave-2 campaigns.

| Stand-in | Policy | Wave 1 early | Wave 2 early | Benign customers flagged | Within 5% |
|---|---|---:|---:|---:|---|
| – | B0 floor | 49 / 100 | 80 / 120 | 93 / 2,680 | yes |
| S0 | B0 + frozen reassess | 70 / 100 | 99 / 120 | 106 / 2,680 | yes |
| S0 | B0 + gated v1 | 70 / 100 | 99 / 120 | 102 / 2,680 | yes |
| S40 | B0 + frozen reassess | 70 / 100 | 99 / 120 | 139 / 2,680 | no |
| S40 | B0 + gated v1 | 70 / 100 | 99 / 120 | 102 / 2,680 | yes |

Per calibration world, the gated policy gave the same counts under both stand-ins:

| World | Wave 1 / 5 | Wave 2 / 6 | Wave 3 / 5 | Benign flagged: floor → gated v1 (of 134) |
|---|---:|---:|---:|---|
| v2/cal/01 | 2 | 5 | 2 | 5 → 6 |
| v2/cal/02 | 3 | 5 | 3 | 4 → 4 |
| v2/cal/03 | 2 | 5 | 2 | 8 → 8 |
| v2/cal/04 | 2 | 5 | 3 | 5 → 7 |
| v2/cal/05 | 3 | 5 | 2 | 7 → 7 |
| v2/cal/06 | 3 | 4 | 3 | 6 → 7 |
| v2/cal/07 | 4 | 4 | 2 | 6 → 6 |
| v2/cal/08 | 3 | 5 | 3 | 5 → 5 |

### The opt-in policy

`rta.eval.novel_gated.gated_policy(accounts, events, floor, params=GATED_V1)` raises the floor
(A, or a hybrid on A) to a hold on the events that the gated reassessment of the floor's own cases
holds. It raises only an allow or a step-up, so it never downgrades the floor. It checks this on
every call. Nothing calls it by default. The frozen `rta novel` command, its parameters
(`rta.detect.anomaly.FROZEN`) and its diagnostic are unchanged.

Tests (`tests/test_novel_gated.py`) cover these points:

- Zero downgrades against A, on B0, `S40` and randomly shuffled floors of a calibration and a
  development world.
- With every gate off, the gated reassessment holds exactly the events the frozen one holds.
- Each gate, on synthetic events: the session gate on and off; a rejected trigger keeps the case
  open; the cross-channel gate; no gate reopens a closed case or extends the window.
- `GATED_V1` on a calibration and a development world, under both stand-ins: it holds no more
  events than the frozen reassessment, and each of its holds raised a new kind other than
  `transfer_new`. The added benign counts themselves come from `rta novelgated --calibrate`.
- The world guard refuses v2 test worlds, other calibration ids and every v1 seed outside
  100–119.
- The selection rule's steps and tie-breaks, and that `GATED_V1` is the documented choice.

### What this does and does not show

- **Gain.** On these worlds, B0 plus the gated policy keeps every early catch of the frozen
  reassessment. It flags 3 (calibration) and 4 (development) fewer genuine customers with B0's own
  step-ups. With the pessimistic stand-in, it flags 16 and 37 fewer. With the gate, the extra cost
  no longer depends on how many events the floor steps up: under `S40` it is the same as under `S0`.
- **Confirmation needs model runs, which this work did not do.** A's step-ups differ from both
  stand-ins. The [v2 calibration](v2-calibration.md#the-result) of 24 December 2026 ran A and C on
  `v2/cal/01`–`08` later, but did not score this gate, and its failed budget check stopped the
  [v2 plan](v2-protocol.md). No v2 test world opens under that plan, so confirming the gain would need a
  new plan, written before any new test world is opened.
- **Possible cost on novel attacks.** On these worlds no attack hold depended on a first transfer
  to a new payee alone, but a novel family could. Example: a session hijack that pays a payee added
  earlier in the window. The gate gives up such a trigger. The calibration families do not test it,
  and the reported wave-3 holds were not examined.
- **Over-fitting.** The gate was chosen after a diagnosis on the same worlds that scored it. Eight
  calibration worlds and twenty development worlds are small samples. The counts carry no
  uncertainty.
- **Look-alikes remain.** Help-desk resets, relatives' calls and VPN device upgrades still cost 4
  customers on calibration and 9 on development under both stand-ins.
- **Wave 3 on calibration.** Neither policy adds a wave-3 catch there. B0 alone catches 20 of 40.

## Next steps

These belong to a fresh v2 study ([v2 plan](v2-protocol.md)), not to these worlds:

- Calibrate reassessment on model step-ups from the v2 calibration worlds, not on B0.
- Require stronger new evidence after a step-up. For example, a verified challenge outcome
  that arrives later, where a future world provides one.
- Test whether the scorer helps only as a gate on memory escalations, never alone.
