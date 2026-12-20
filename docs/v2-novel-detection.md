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
every `reassess` and `combined` row. Command:

```sh
uv run rta novel --runs /work/Projects/rta-reported/data/generated/reported
```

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

## Next steps

These belong to a fresh v2 study ([v2 plan](v2-protocol.md)), not to these worlds:

- Calibrate reassessment on model step-ups from the v2 calibration worlds, not on B0.
- Require stronger new evidence after a step-up. For example, a verified challenge outcome
  that arrives later, where a future world provides one.
- Test whether the scorer helps only as a gate on memory escalations, never alone.
