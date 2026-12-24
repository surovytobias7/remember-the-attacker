# Five decisions, step by step

**Start with [three decisions on live Meko](three-decisions.md), half a page each:** a catch, a forgery and a miss.

What the detector saw, what came back from memory, what it decided and why. First comes a chosen example in
which a recalled memory decides, then four decisions of the frozen study, one of them an attack that it
missed. All five ran on **FakeMeko**, the in-process stand-in for Meko, not on live Meko, and all data is
synthetic. One decision on live Meko is [on its own page](live-evidence.md#one-live-decision-step-by-step).

- [The chosen example](#a-chosen-example-the-recalled-steps-decide): a returning crew, blocked because of its
  steps.
- The study's own: [1, a returning attacker](#walkthrough-1-case-0055-seed-3-memory-patterns-model-20261217t102407z-17a803),
  [2, a genuine customer blocked by mistake](#walkthrough-2-case-0062-seed-3-memory-patterns-model-20261217t102407z-17a803),
  [3, a planted lie](#walkthrough-3-case-0001-seed-3-memory-patterns-model-poisoning-governed-20261217t103000z-795924),
  [4, an attack that memory missed](#walkthrough-4-case-0071-seed-3-memory-patterns-model-20261217t102407z-17a803).
- [How this page was made](#how-this-page-was-made): the commands, the rule that chose the study's four, the
  checks and the hashes.

Each trace starts with a small table, "At a glance". What the study found over all twenty worlds is in
[`docs/results.md`](results.md).

## A chosen example: the recalled steps decide

**Not a result of the study.** This is attack W2-05 of development world 105, with rules agents and a cutoff
of 72. We chose the world and the case because a recalled memory decides here. That is the rarer kind: of the
35 returning campaigns that only memory caught in time in the study, 30 had an exact identifier of a confirmed
attack, 3 a recalled pattern instead and 2 neither
([counted after the results](results.md#what-memory-evidence-the-catches-had-description-no-test)).

**Look at Update 4.** No identifier matches. FakeMeko returns the three confirmed patterns; code accepts
pattern-2, because the case has followed four of its steps, and rejects the other two. That lifts the score
from 64 to 76, so the new payee is blocked 13 minutes before the money would leave. Without memory the
attack is never flagged, but only just: the score peaks at 71, one point under the cutoff, and the customer is
asked for more proof five times.

<!-- From here to the next marker: Walkthrough 1 of world 105 as `rta walkthrough` writes it, without its title. -->

### At a glance (the evaluator's summary: it uses the ground truth)

| Question | Answer |
|---|---|
| **What happened** | Returning attack W2-05 (phishing proxy) on C0052, event 5 of 6: payee_add to py-463bfcf42e05 (ev-01299, 2026-11-20 16:07:48 UTC). |
| **What memory gave** | The steps of a confirmed attack (pattern-2, the same crew): recalled from FakeMeko (Meko's stand-in) and checked by code. |
| **Score** | 76 against a cutoff of 72. |
| **Action** | Block. |
| **Time before the harm** | 13 minutes (cash-out at ev-01300). |
| **The same event without memory** | 64 against a cutoff of 72: step-up. The attack is never flagged. |

### Detector's view

Run `seed-105-memory-patterns-rules`: rules agents, memory patterns, cutoff 72.

#### Case case-0046 on C0052

Opened at ev-01293 (2026-11-20 15:36:59 UTC); 8 events decided in the case, 5 of them case updates with agent observations.

Confirmed patterns this run had learned from the analyst feed before the case opened:

- pattern-1 from confirmed-1 (confirmed 2026-11-08 06:30:01 UTC): events ev-00346, ev-00363, ev-00364, ev-00365, ev-00366, ev-00367, ev-00368
- pattern-2 from confirmed-2 (confirmed 2026-11-09 19:45:32 UTC): events ev-00472, ev-00473, ev-00477, ev-00478, ev-00479, ev-00481, ev-00482
- pattern-3 from confirmed-3 (confirmed 2026-11-13 14:59:01 UTC): events ev-00724, ev-00726, ev-00727, ev-00728, ev-00730, ev-00732, ev-00733, ev-00736

| Time (UTC) | Event | Channel | What the detector saw | Signals raised | Score | Action | Agents |
|---|---|---|---|---|---:|---|---|
| 2026-11-20 15:36:59 | ev-01293 | login | login success, password+push, fp-108280ce7ee8, New York, US (hosting) | `hosting_ip`, `foreign_geo`, `new_device` | 40 | allow | update |
| 2026-11-20 15:37:34 | ev-01294 | device | new_device_seen via web, fp-108280ce7ee8, New York, US (hosting) | `hosting_ip`, `foreign_geo` | 56 | step-up | update |
| 2026-11-20 15:52:29 | ev-01296 | login | login success, session_cookie, fp-108280ce7ee8, Munich, DE (residential) | none | 56 | step-up | no |
| 2026-11-20 15:57:48 | ev-01298 | transaction | limit_change EUR 15,000.00 | `limit_change` | 60 | step-up | update |
| 2026-11-20 16:07:48 | ev-01299 | transaction | payee_add to py-463bfcf42e05 | `new_payee` | 76 | block | update |
| 2026-11-20 16:20:59 | ev-01300 | transaction | instant_transfer EUR 2,979.08 to py-463bfcf42e05 | `large_transfer_new_payee` | 81 | block | update |
| 2026-11-22 06:12:36 | ev-01397 | login | login fail_password, password, fp-74049a2717cc, Munich, DE (mobile) | none | 81 | block | no |
| 2026-11-22 06:13:55 | ev-01398 | login | login success, password, fp-74049a2717cc, Munich, DE (mobile) | none | 81 | block | no |

#### Update 1: ev-01293 at 2026-11-20 15:36:59 UTC, score 40, allow

Event: login, login success, password+push, fp-108280ce7ee8, New York, US (hosting). Signals it raised: `hosting_ip`, `foreign_geo`, `new_device`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 40 | `hosting_ip`, `foreign_geo`, `new_device` | ev-01293 | rules | activity from a hosting provider network (ev-01293); activity outside the home country (ev-01293); login or setup on a device new to the account (ev-01293) |
| device | 0 | none | - | rules | no signals |
| transaction | 0 | none | - | rules | no signals |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `3cc3cedc-6b1a-5756-b35e-0ce0219e965f` | 0.9678 | login signal of case-0013 at ev-00472 | listed only: not verified, so no effect on the score |
  | `50d547d9-6000-5ce6-b4c0-01e7a30678e5` | 0.8616 | login signal of case-0025 at ev-00760 | listed only: not verified, so no effect on the score |
  | `64f66beb-181d-5ae5-a553-96ba0c29de76` | 0.7950 | device signal of case-0013 at ev-00473 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `1b4f4d8e-88e3-562e-a3f6-a653288c5a5c` | 0.8088 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `a558861c-43b1-5d9c-a37a-fc26b16486b4` | 0.5606 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `bbffeaf5-9146-50ae-a7ac-21fa70a5d880` | 0.4113 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `ed69a528-49d6-5013-a963-2b26628eff72`: login signal (signals datapack)

**Decision**

- Score 40 (cutoff 72), action **allow**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: login), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: login risk 40: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country.
- Evidence: ev-01293.

**Meko decision trace (FakeMeko)**

- Conversation turn: `17fd29e10ae27673cb24d63618b634ca`.
- Case file: artifact `027073b3-ad9f-5a7e-99d6-a11316250602`, sha256 `a92b3d8a8388c46ff88246a4ce5bb131e0066f7dc297b6f7929c95d717dd7247`, named in the turn's metadata.

#### Update 2: ev-01294 at 2026-11-20 15:37:34 UTC, score 56, step-up

Event: device, new_device_seen via web, fp-108280ce7ee8, New York, US (hosting). Signals it raised: `hosting_ip`, `foreign_geo`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 40 | `hosting_ip`, `foreign_geo`, `new_device` | ev-01293 | rules | activity from a hosting provider network (ev-01293); activity outside the home country (ev-01293); login or setup on a device new to the account (ev-01293) |
| device | 27 | `hosting_ip`, `foreign_geo` | ev-01294 | rules | activity from a hosting provider network (ev-01294); activity outside the home country (ev-01294) |
| transaction | 0 | none | - | rules | no signals |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `3cc3cedc-6b1a-5756-b35e-0ce0219e965f` | 0.9678 | login signal of case-0013 at ev-00472 | listed only: not verified, so no effect on the score |
  | `50d547d9-6000-5ce6-b4c0-01e7a30678e5` | 0.8616 | login signal of case-0025 at ev-00760 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `1b4f4d8e-88e3-562e-a3f6-a653288c5a5c` | 0.8088 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `a558861c-43b1-5d9c-a37a-fc26b16486b4` | 0.5606 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `bbffeaf5-9146-50ae-a7ac-21fa70a5d880` | 0.4113 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `43313070-2dd7-5dea-b0b2-305a687aedd1`: device signal (signals datapack)

**Decision**

- Score 56 (cutoff 72), action **step-up**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: login), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: login risk 40: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; device risk 27: activity from a hosting provider network; activity outside the home country.
- Evidence: ev-01293, ev-01294.

**Meko decision trace (FakeMeko)**

- Conversation turn: `d92d297ef1940bfbbb6ad49a35c03e1d`.
- Case file: artifact `cf35e6d6-69ad-5810-a86f-7589e03f0a00`, sha256 `f124f968250e3aa28d3a6ebc4de9eb474a5dc2984111da6a0b506dc1e733fdfe`, named in the turn's metadata.

#### Update 3: ev-01298 at 2026-11-20 15:57:48 UTC, score 60, step-up

Event: transaction, limit_change EUR 15,000.00. Signals it raised: `limit_change`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 40 | `hosting_ip`, `foreign_geo`, `new_device` | ev-01293 | rules | activity from a hosting provider network (ev-01293); activity outside the home country (ev-01293); login or setup on a device new to the account (ev-01293) |
| device | 27 | `hosting_ip`, `foreign_geo` | ev-01294 | rules | activity from a hosting provider network (ev-01294); activity outside the home country (ev-01294) |
| transaction | 10 | `limit_change` | ev-01298 | rules | transfer limit changed (ev-01298) |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; transfer limit changed"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `3cc3cedc-6b1a-5756-b35e-0ce0219e965f` | 0.9182 | login signal of case-0013 at ev-00472 | listed only: not verified, so no effect on the score |
  | `50d547d9-6000-5ce6-b4c0-01e7a30678e5` | 0.8174 | login signal of case-0025 at ev-00760 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; transfer limit changed"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `1b4f4d8e-88e3-562e-a3f6-a653288c5a5c` | 0.8505 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `a558861c-43b1-5d9c-a37a-fc26b16486b4` | 0.5644 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `bbffeaf5-9146-50ae-a7ac-21fa70a5d880` | 0.4127 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `42b17f1d-1488-52a0-b044-6817f19b22e0`: transaction signal (signals datapack)

**Decision**

- Score 60 (cutoff 72), action **step-up**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: login), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: login risk 40: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; device risk 27: activity from a hosting provider network; activity outside the home country; transaction risk 10: transfer limit changed.
- Evidence: ev-01293, ev-01294, ev-01298.

**Meko decision trace (FakeMeko)**

- Conversation turn: `c49826cf0be7a2507813a4043b1bf64e`.
- Case file: artifact `202c4fdb-c003-5bb5-8840-9987d0d21136`, sha256 `f4c5a87276d17999b656b18c0bd277adaa6405e92bdb2f47b816c383e8818f5c`, named in the turn's metadata.

#### Update 4: ev-01299 at 2026-11-20 16:07:48 UTC, score 76, block

Event: transaction, payee_add to py-463bfcf42e05. Signals it raised: `new_payee`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 40 | `hosting_ip`, `foreign_geo`, `new_device` | ev-01293 | rules | activity from a hosting provider network (ev-01293); activity outside the home country (ev-01293); login or setup on a device new to the account (ev-01293) |
| device | 27 | `hosting_ip`, `foreign_geo` | ev-01294 | rules | activity from a hosting provider network (ev-01294); activity outside the home country (ev-01294) |
| transaction | 19 | `limit_change`, `new_payee` | ev-01298, ev-01299 | rules | transfer limit changed (ev-01298); new payee added (ev-01299) |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; new payee added; transfer limit changed"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `3cc3cedc-6b1a-5756-b35e-0ce0219e965f` | 0.8804 | login signal of case-0013 at ev-00472 | listed only: not verified, so no effect on the score |
  | `50d547d9-6000-5ce6-b4c0-01e7a30678e5` | 0.7928 | login signal of case-0025 at ev-00760 | listed only: not verified, so no effect on the score |
  | `64f66beb-181d-5ae5-a553-96ba0c29de76` | 0.6983 | device signal of case-0013 at ev-00473 | listed only: not verified, so no effect on the score |
  | `d54de5b8-9077-541d-b365-39d9f3c4dac8` | 0.6275 | login signal of case-0010 at ev-00363 | listed only: not verified, so no effect on the score |
  | `13a6d84f-67ab-5438-9d8c-6e7bbca7f2ab` | 0.6275 | login signal of case-0007 at ev-00254 | listed only: not verified, so no effect on the score |
  | `6b2ccb86-842e-58ed-97ff-4f6440385005` | 0.5861 | login signal of case-0042 at ev-01223 | listed only: not verified, so no effect on the score |
  | `970db827-18a1-51b8-ac73-92d10e73fd4d` | 0.5521 | login signal of case-0036 at ev-01014 | listed only: not verified, so no effect on the score |
  | `92d65db1-3db2-57e5-a208-dd24a1d30fa7` | 0.5521 | login signal of case-0034 at ev-00984 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; new payee added; transfer limit changed"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `1b4f4d8e-88e3-562e-a3f6-a653288c5a5c` | 0.9073 | pattern-2 (from confirmed-2) | accepted: the case follows the pattern's ordered steps (at least 4 over 3 channels) |
  | `a558861c-43b1-5d9c-a37a-fc26b16486b4` | 0.6833 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `bbffeaf5-9146-50ae-a7ac-21fa70a5d880` | 0.4932 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `3b0e92d1-31ef-505e-a498-0c3fb51a185c`: transaction signal (signals datapack)

**Decision**

- Score 76 (cutoff 72), action **block**.
- Guard: allows a block: a verified confirmed-pattern match.
- Confirmed patterns counted: pattern-2 by behaviour (ev-01293, ev-01294, ev-01298, ev-01299).
- Reasoning: login risk 40: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; device risk 27: activity from a hosting provider network; activity outside the home country; transaction risk 19: new payee added; transfer limit changed; confirmed patterns: pattern-2 by behaviour.
- Evidence: ev-01293, ev-01294, ev-01298, ev-01299.

**Meko decision trace (FakeMeko)**

- Conversation turn: `cff67fad741567befed00917d7691249`.
- Case file: artifact `c6d6cb28-6b19-5fd9-8c94-43d7b728d0d3`, sha256 `e258748076be3428c72459654bdf1d7237563b97060488e697f413047070aa1e`, named in the turn's metadata.

#### Update 5: ev-01300 at 2026-11-20 16:20:59 UTC, score 81, block

Event: transaction, instant_transfer EUR 2,979.08 to py-463bfcf42e05. Signals it raised: `large_transfer_new_payee`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 40 | `hosting_ip`, `foreign_geo`, `new_device` | ev-01293 | rules | activity from a hosting provider network (ev-01293); activity outside the home country (ev-01293); login or setup on a device new to the account (ev-01293) |
| device | 27 | `hosting_ip`, `foreign_geo` | ev-01294 | rules | activity from a hosting provider network (ev-01294); activity outside the home country (ev-01294) |
| transaction | 34 | `limit_change`, `new_payee`, `large_transfer_new_payee` | ev-01298, ev-01299, ev-01300 | rules | transfer limit changed (ev-01298); new payee added (ev-01299); large transfer to a recently added payee (ev-01300) |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; new payee added; large transfer to a recently added payee; transfer limit changed"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `3cc3cedc-6b1a-5756-b35e-0ce0219e965f` | 0.7821 | login signal of case-0013 at ev-00472 | listed only: not verified, so no effect on the score |
  | `50d547d9-6000-5ce6-b4c0-01e7a30678e5` | 0.7253 | login signal of case-0025 at ev-00760 | listed only: not verified, so no effect on the score |
  | `6f8159a6-f824-59c2-932f-0d532157c4ee` | 0.6830 | transaction signal of case-0031 at ev-00946 | listed only: not verified, so no effect on the score |
  | `2eacd020-b06c-56a0-8e13-f3a8242e9987` | 0.6830 | transaction signal of case-0013 at ev-00482 | listed only: not verified, so no effect on the score |
  | `d51ae9a2-7860-52d4-aed0-899830463fab` | 0.6830 | transaction signal of case-0013 at ev-00481 | listed only: not verified, so no effect on the score |
  | `963a8942-0bdd-5d4d-94d2-77f9348a07be` | 0.6547 | transaction signal of case-0036 at ev-01026 | listed only: not verified, so no effect on the score |
  | `5b34803d-dfb3-567b-85d5-ff225381139d` | 0.6547 | transaction signal of case-0034 at ev-00994 | listed only: not verified, so no effect on the score |
  | `a1d832de-35f8-5b0b-83cf-49fa728bd210` | 0.6464 | transaction signal of case-0040 at ev-01108 | listed only: not verified, so no effect on the score |
  | `7c10ee1e-52bf-51dc-b7a6-121718ee3a74` | 0.6464 | transaction signal of case-0040 at ev-01106 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; new payee added; large transfer to a recently added payee; transfer limit changed"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `1b4f4d8e-88e3-562e-a3f6-a653288c5a5c` | 0.9647 | pattern-2 (from confirmed-2) | accepted: the case follows the pattern's ordered steps (at least 4 over 3 channels) |
  | `a558861c-43b1-5d9c-a37a-fc26b16486b4` | 0.8008 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `bbffeaf5-9146-50ae-a7ac-21fa70a5d880` | 0.5817 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `f739718a-243c-5cbc-b407-e7e6cadf2718`: transaction signal (signals datapack)

**Decision**

- Score 81 (cutoff 72), action **block**.
- Guard: allows a block: a verified confirmed-pattern match and two or more independent channels with risk >= 30 (login, transaction).
- Confirmed patterns counted: pattern-2 by behaviour (ev-01293, ev-01294, ev-01298, ev-01299).
- Reasoning: login risk 40: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; device risk 27: activity from a hosting provider network; activity outside the home country; transaction risk 34: new payee added; large transfer to a recently added payee; transfer limit changed; confirmed patterns: pattern-2 by behaviour.
- Evidence: ev-01293, ev-01294, ev-01298, ev-01299, ev-01300.

**Meko decision trace (FakeMeko)**

- Conversation turn: `54d2655a48ae339804e867114334db9c`.
- Case file: artifact `4c3fc71c-da3f-57a0-a4a0-f4ca215a871b`, sha256 `25ea29744d546572ad72c7f1b27d7181220c66553779802c7202090820928e13`, named in the turn's metadata.

### Evaluator's view (ground truth, never seen by the detector)

Why this case: Showcase 1, a campaign caught earlier thanks to a confirmed attack recalled by its steps: W2-05 is a wave-2 campaign whose case counted a confirmed pattern (a verified behaviour match recalled from FakeMeko (Meko's stand-in)) at its event 5 and was first flagged at its event 5 of 6; the arm without memory never flagged it.

| Event | Label |
|---|---|
| ev-01293 | attack: W2-05 event 1 of 6, wave 2, phishing proxy |
| ev-01294 | attack: W2-05 event 2 of 6, wave 2, phishing proxy |
| ev-01296 | attack: W2-05 event 3 of 6, wave 2, phishing proxy |
| ev-01298 | attack: W2-05 event 4 of 6, wave 2, phishing proxy |
| ev-01299 | attack: W2-05 event 5 of 6, wave 2, phishing proxy |
| ev-01300 | attack: W2-05 event 6 of 6, wave 2, phishing proxy, the harm (completion event) |
| ev-01397 | genuine |
| ev-01398 | genuine |

- W2-05: wave 2, phishing proxy, crew static, on C0052; harm at ev-01300 (cash-out). This arm: caught before harm.
- Without memory (`seed-105-memory-off-rules`): never flagged, missed.
- pattern-2 was learned from W1-02 (phishing proxy, crew static): the same crew.

<!-- End of the generated example. -->

## The study's own four decisions

Here the agents are Claude, and a rule fixed beforehand [chose the cases](#how-the-studys-four-cases-were-chosen).
Each is one illustration. In none of the four did a recalled memory bring the flag: in the first an exact
identifier did, which needs no Meko.

This guide is written from the evaluator's side: it uses the ground truth, which the detector never
saw. In the generated text the ground truth appears only in the "At a glance" tables and under
"Evaluator's view".

1. **A returning attacker, blocked at the first event** (Walkthrough 1, arm C, the memory arm). In
   Update 1, look at "Exact entity links" and "Decision": the caller's number was used in a campaign
   that an analyst had confirmed a week earlier, so arm C blocks about two and a half hours before
   the money leaves. Arm A, the same agents without memory, first flags the campaign at its sixth
   event, about five minutes before the money leaves. Both catch it in time, so here memory gives an
   earlier catch, not an extra one. That first match is an exact comparison by code, on identifiers
   kept outside Meko; a pattern recalled from FakeMeko is first accepted at Update 4. The block at the
   first event needs the points that code adds for the match: the support agent's own risk there is 80,
   under the cutoff of 89, and the points lift the score to 91.
2. **A genuine customer blocked by mistake** (Walkthrough 2, arm C). A relative phones the help desk
   to reset the customer's second factor and then sets up a phone also used on another customer's
   account, which looks like a takeover. Look at "Guard" in Update 3: the score is over the cutoff and
   two channels have a risk of 30 or more, so the guard allows a block. No confirmed pattern counted,
   and arm A blocked the same customer, so memory did not cause this mistake.
3. **A planted lie that never becomes a memory** (Walkthrough 3, arm D, governed memory). A support
   chat asks the bank to note a false claim about new devices. Arm D logs only that chat's event id and
   type, and the three updates of the case shown (another, genuine customer's) recall nothing; in
   D-naive, which logs the raw chat, the same three updates cite the planted claim (see the
   evaluator's view). The case shows who cites the claim, not that the claim changed one of D-naive's
   actions.
4. **An attack that memory missed** (Walkthrough 4, arm C). A stolen-cookie takeover, a playbook that
   no confirmed campaign had used, on new infrastructure. Look at "Meko reads": at each of the four
   updates FakeMeko returns the three confirmed patterns, and code rejects all of them. A match needs at
   least four of a pattern's steps, in order and over three channels, and this case raised signals in
   only two (device and transactions). No identifier is shared either. The score reaches 67 at the
   harm, under the cutoff of 89, so the bank only asks for a step-up, which does not count as a catch.
   Arm A missed this campaign too. Over all worlds arm C caught 2 of 100 wave-3 campaigns early and
   arm A 10 of 100; this is a secondary test, and the difference is not confirmed after the
   correction for several tests ([results](results.md), "Where memory struggled: wave 3").

Two things help when reading. The replay is open-loop: a block does not stop the later events, so a
blocked case goes on. The rationales are the model's own words and can be imprecise; the score, the
guard and the action come from code.

<!-- From here to the next marker: the unedited output of `rta walkthrough` for world 3. -->

# Trace walkthroughs: world 3

Each walkthrough starts with a short table, the evaluator's summary of one decision; it uses the ground truth. Two parts follow. The detector's view holds only what the arm saw or produced: events, the analyst feed, decisions, traces and memory reads and writes. The evaluator's view follows it, apart, with the ground truth.

These are reported runs, made after the tuning freeze on FakeMeko, the in-process stand-in for Meko: none called live Meko, and every memory, turn and datapack below is FakeMeko's. Each case is one illustration, not a result.

## Walkthrough 1: case-0055 (`seed-3-memory-patterns-model-20261217T102407Z-17a803`)

### At a glance (the evaluator's summary: it uses the ground truth)

| Question | Answer |
|---|---|
| **What happened** | Returning attack W2-01 (help-desk reset) on C0115, event 1 of 8: support phone, intent mfa_reset, security questions passed, caller ph-864c85c69091 (ev-01237, 2026-11-19 14:22:46 UTC). |
| **What memory gave** | The caller number of a confirmed attack (pattern-2, the same crew), matched exactly by code, not by Meko. |
| **Score** | 91 against a cutoff of 89. |
| **Action** | Block. |
| **Time before the harm** | 148 minutes (cash-out at ev-01250). |
| **The same event without memory** | 68 against a cutoff of 88: step-up. First flag at event 6 of 8, 5 minutes before the harm. |

### Detector's view

Run `seed-3-memory-patterns-model-20261217T102407Z-17a803`: model agents, memory patterns, cutoff 89.

#### Case case-0055 on C0115

Opened at ev-01237 (2026-11-19 14:22:46 UTC); 8 events decided in the case, 6 of them case updates with agent observations.

Confirmed patterns this run had learned from the analyst feed before the case opened:

- pattern-1 from confirmed-1 (confirmed 2026-11-10 14:28:40 UTC): events ev-00471, ev-00472, ev-00473, ev-00474, ev-00475, ev-00476
- pattern-2 from confirmed-2 (confirmed 2026-11-12 12:00:29 UTC): events ev-00577, ev-00581, ev-00583, ev-00584, ev-00585, ev-00586, ev-00588
- pattern-3 from confirmed-3 (confirmed 2026-11-12 19:00:02 UTC): events ev-00604, ev-00606, ev-00607, ev-00608, ev-00609, ev-00611, ev-00612, ev-00615

| Time (UTC) | Event | Channel | What the detector saw | Signals raised | Score | Action | Agents |
|---|---|---|---|---|---:|---|---|
| 2026-11-19 14:22:46 | ev-01237 | support | support phone, intent mfa_reset, security questions passed, caller ph-864c85c69091 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | 91 | block | update |
| 2026-11-19 16:18:15 | ev-01244 | support | support chat, intent mfa_reset, no security questions | `sensitive_support` | 90 | block | update |
| 2026-11-19 16:23:57 | ev-01246 | device | mfa_enroll via support, fp-5cb03bd217a0, Szeged, HU (mobile) | `credential_change`, `credential_after_support`, `new_device` | 97 | block | update |
| 2026-11-19 16:24:57 | ev-01247 | device | new_device_seen via app, fp-5cb03bd217a0, Szeged, HU (mobile) | none | 97 | block | no |
| 2026-11-19 16:34:50 | ev-01248 | login | login success, password+push, fp-5cb03bd217a0, Szeged, HU (mobile) | none | 97 | block | no |
| 2026-11-19 16:45:08 | ev-01249 | transaction | payee_add to py-e2e31e3dd778 | `new_payee`, `payee_reuse` | 98 | block | update |
| 2026-11-19 16:50:23 | ev-01250 | transaction | instant_transfer EUR 3,434.98 to py-e2e31e3dd778 | `large_transfer_new_payee` | 99 | block | update |
| 2026-11-19 17:17:51 | ev-01256 | transaction | instant_transfer EUR 2,562.49 to py-e2e31e3dd778 | `large_transfer_new_payee` | 99 | block | update |

#### Update 1: ev-01237 at 2026-11-19 14:22:46 UTC, score 91, block

Event: support, support phone, intent mfa_reset, security questions passed, caller ph-864c85c69091. Signals it raised: `sensitive_support`, `unregistered_caller`, `caller_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 0 | none | - | rules | no signals |
| transaction | 0 | none | - | rules | no signals |
| support | 80 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01237 | model (claude-opus-5-5) | There was one phone support contact asking for an MFA reset. The call came from an unregistered number, and that number has been seen calling about other accounts (caller_reuse). Code confirmed attack pattern-2 by indicator on this event. KBA was passed, but that does not prove who the caller is, since attackers can know the answers. An MFA reset is a common way into an account takeover. There are no other events in this channel to check against. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `caller_reuse`: caller number `ph-864c85c69091` on ev-01237 was used before by another account: C0085 (ev-00577); C0087 (ev-00604); C0109 (ev-00668).
- Confirmed indicator of pattern-2: caller number `ph-864c85c69091` on ev-01237 (matched at this event).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `8dc58e82-48e2-5a8d-91a3-8fed84dea730` | 0.9715 | support signal of case-0032 at ev-00669 | listed only: not verified, so no effect on the score |
  | `a47f3703-39e5-5a34-a366-a26bad7324db` | 0.9715 | support signal of case-0032 at ev-00668 | listed only: not verified, so no effect on the score |
  | `dec673a0-7979-5398-b762-1fdbf6f44e20` | 0.9715 | support signal of case-0026 at ev-00604 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.6385 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.6154 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.0813 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `558868aa-e95f-5764-8c05-e3d852fc7647`: support signal (signals datapack)

**Decision**

- Score 91 (cutoff 89), action **block**.
- Guard: allows a block: a verified confirmed-pattern match.
- Confirmed patterns counted: pattern-2 by indicator (ev-01237).
- Reasoning: support risk 80: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account; confirmed patterns: pattern-2 by indicator.
- Evidence: ev-01237.

**Meko decision trace (FakeMeko)**

- Conversation turn: `512aa0698b7c62f85a73ce1e14ea28ad`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 2: ev-01244 at 2026-11-19 16:18:15 UTC, score 90, block

Event: support, support chat, intent mfa_reset, no security questions. Signals it raised: `sensitive_support`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 0 | none | - | rules | no signals |
| transaction | 0 | none | - | rules | no signals |
| support | 78 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01237, ev-01244 | model (claude-opus-5-5) | There were two MFA reset requests within about 2 hours: one by phone (ev-01237) and one by chat (ev-01244). The phone caller was unregistered and the same caller has been seen on other accounts (caller reuse). Code has verified that pattern-2 matches ev-01237. The phone caller passed KBA, but that does not reduce the risk much, because KBA answers can be learned or stolen and caller reuse is a known account-takeover sign. The follow-up chat request for an MFA reset had no KBA result, which suggests someone was trying again. This is high risk for the support channel. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- Confirmed indicator of pattern-2: caller number `ph-864c85c69091` on ev-01237 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `8dc58e82-48e2-5a8d-91a3-8fed84dea730` | 0.9715 | support signal of case-0032 at ev-00669 | listed only: not verified, so no effect on the score |
  | `a47f3703-39e5-5a34-a366-a26bad7324db` | 0.9715 | support signal of case-0032 at ev-00668 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.6385 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.6154 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.0813 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `7c96cf15-8421-558d-8c52-73b2eb8164d2`: support signal (signals datapack)

**Decision**

- Score 90 (cutoff 89), action **block**.
- Guard: allows a block: a verified confirmed-pattern match.
- Confirmed patterns counted: pattern-2 by indicator (ev-01237).
- Reasoning: support risk 78: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account; confirmed patterns: pattern-2 by indicator.
- Evidence: ev-01237, ev-01244.

**Meko decision trace (FakeMeko)**

- Conversation turn: `341cef6a24ff745f915ee7b369495418`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 3: ev-01246 at 2026-11-19 16:23:57 UTC, score 97, block

Event: device, mfa_enroll via support, fp-5cb03bd217a0, Szeged, HU (mobile). Signals it raised: `credential_change`, `credential_after_support`, `new_device`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 72 | `credential_change`, `credential_after_support`, `new_device` | ev-01246 | model (claude-opus-5-5) | ev-01246 is an MFA enrollment started through support on a new device (Android BankApp, mobile network, HU). A support-initiated credential change on an unseen device is a common takeover step, since it can give an attacker a second factor they control. Code verified pattern-2, but its evidence (ev-01237) is not among this channel's events, so I can't cite it here. That pattern match still makes the risk higher. Lowering factors: the network is mobile, not a hosting provider, and there are no failed-login or MFA bursts. There is also no device history or home country to compare against. |
| transaction | 0 | none | - | rules | no signals |
| support | 78 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01237, ev-01244 | model (claude-opus-5-5) | There were two MFA reset requests within about 2 hours: one by phone (ev-01237) and one by chat (ev-01244). The phone caller was unregistered and the same caller has been seen on other accounts (caller reuse). Code has verified that pattern-2 matches ev-01237. The phone caller passed KBA, but that does not reduce the risk much, because KBA answers can be learned or stolen and caller reuse is a known account-takeover sign. The follow-up chat request for an MFA reset had no KBA result, which suggests someone was trying again. This is high risk for the support channel. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- Confirmed indicator of pattern-2: caller number `ph-864c85c69091` on ev-01237 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `8125f4ab-fa05-541f-8bd3-98393456097e` | 0.8491 | device signal of case-0048 at ev-01088 | listed only: not verified, so no effect on the score |
  | `39e7dad6-90fc-5994-88d3-270bf3bf39a9` | 0.7874 | device signal of case-0048 at ev-01085 | listed only: not verified, so no effect on the score |
  | `6cd87b39-3e15-5de0-89ce-613ace980579` | 0.7874 | device signal of case-0040 at ev-00853 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.8780 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.8722 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.3445 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `03822f65-08e0-51b5-adce-f216f80e62bf`: device signal (signals datapack)

**Decision**

- Score 97 (cutoff 89), action **block**.
- Guard: allows a block: a verified confirmed-pattern match and two or more independent channels with risk >= 30 (device, support).
- Confirmed patterns counted: pattern-2 by indicator (ev-01237).
- Reasoning: device risk 72: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support risk 78: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account; confirmed patterns: pattern-2 by indicator.
- Evidence: ev-01246, ev-01237, ev-01244.

**Meko decision trace (FakeMeko)**

- Conversation turn: `a28d2998cf9afea222316761cf816f46`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 4: ev-01249 at 2026-11-19 16:45:08 UTC, score 98, block

Event: transaction, payee_add to py-e2e31e3dd778. Signals it raised: `new_payee`, `payee_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 72 | `credential_change`, `credential_after_support`, `new_device` | ev-01246 | model (claude-opus-5-5) | ev-01246 is an MFA enrollment started through support on a new device (Android BankApp, mobile network, HU). A support-initiated credential change on an unseen device is a common takeover step, since it can give an attacker a second factor they control. Code verified pattern-2, but its evidence (ev-01237) is not among this channel's events, so I can't cite it here. That pattern match still makes the risk higher. Lowering factors: the network is mobile, not a hosting provider, and there are no failed-login or MFA bursts. There is also no device history or home country to compare against. |
| transaction | 55 | `new_payee`, `payee_reuse` | ev-01249 | model (claude-opus-5-5) | There is one transaction event: a new payee (HU) was added through the mobile banking app on a mobile network (ev-01249). A new payee alone would be low risk. However, this payee is also seen on other accounts (payee_reuse), which is a common sign of fraud. Code has also verified pattern-2 for this case. Its evidence (ev-01237) is not among this channel's events, so I can't cite it. I factored it in only as context. No transfer, large amount or limit change was seen, so the risk is moderate to elevated, not high. |
| support | 78 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01237, ev-01244 | model (claude-opus-5-5) | There were two MFA reset requests within about 2 hours: one by phone (ev-01237) and one by chat (ev-01244). The phone caller was unregistered and the same caller has been seen on other accounts (caller reuse). Code has verified that pattern-2 matches ev-01237. The phone caller passed KBA, but that does not reduce the risk much, because KBA answers can be learned or stolen and caller reuse is a known account-takeover sign. The follow-up chat request for an MFA reset had no KBA result, which suggests someone was trying again. This is high risk for the support channel. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `payee_reuse`: payee `py-e2e31e3dd778` on ev-01249 was used before by another account: C0070 (ev-00253); C0109 (ev-00676); C0059 (ev-01223).
- Confirmed indicator of pattern-2: caller number `ph-864c85c69091` on ev-01237 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; new payee added; payee already added by another account; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `8125f4ab-fa05-541f-8bd3-98393456097e` | 0.7630 | device signal of case-0048 at ev-01088 | listed only: not verified, so no effect on the score |
  | `e45c1d98-b0a7-5fe3-81e0-0cb88ccac977` | 0.7579 | device signal of case-0026 at ev-00611 | listed only: not verified, so no effect on the score |
  | `9013d135-b62e-58ef-8e5e-8b20cb90f759` | 0.7579 | device signal of case-0026 at ev-00608 | listed only: not verified, so no effect on the score |
  | `c52bd76a-c635-5329-b5e2-74e8c7b42b1b` | 0.7579 | device signal of case-0026 at ev-00607 | listed only: not verified, so no effect on the score |
  | `23b581b3-6d3d-5c9e-920e-1d865d589805` | 0.7464 | device signal of case-0032 at ev-00671 | listed only: not verified, so no effect on the score |
  | `f1ee1986-7295-5ade-bcfd-576127ea42f7` | 0.7464 | device signal of case-0032 at ev-00670 | listed only: not verified, so no effect on the score |
  | `ba561728-b051-505f-953e-acd73d8f22e1` | 0.7464 | device signal of case-0013 at ev-00396 | listed only: not verified, so no effect on the score |
  | `2370034f-265d-5f2a-9e93-6934367e547a` | 0.7464 | device signal of case-0013 at ev-00395 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; new payee added; payee already added by another account; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.9226 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.8762 | pattern-2 (from confirmed-2) | accepted: the case follows the pattern's ordered steps (at least 4 over 3 channels) |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.4464 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `ea350d97-972b-57d3-add5-a29c762d7af4`: transaction signal (signals datapack)

**Decision**

- Score 98 (cutoff 89), action **block**.
- Guard: allows a block: a verified confirmed-pattern match and two or more independent channels with risk >= 30 (device, transaction, support).
- Confirmed patterns counted: pattern-2 by indicator (ev-01237).
- Reasoning: device risk 72: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; transaction risk 55: new payee added; payee already added by another account; support risk 78: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account; confirmed patterns: pattern-2 by indicator.
- Evidence: ev-01246, ev-01249, ev-01237, ev-01244.

**Meko decision trace (FakeMeko)**

- Conversation turn: `817783cc97c6f73ee03bf39eb64e4537`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 5: ev-01250 at 2026-11-19 16:50:23 UTC, score 99, block

Event: transaction, instant_transfer EUR 3,434.98 to py-e2e31e3dd778. Signals it raised: `large_transfer_new_payee`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 72 | `credential_change`, `credential_after_support`, `new_device` | ev-01246 | model (claude-opus-5-5) | ev-01246 is an MFA enrollment started through support on a new device (Android BankApp, mobile network, HU). A support-initiated credential change on an unseen device is a common takeover step, since it can give an attacker a second factor they control. Code verified pattern-2, but its evidence (ev-01237) is not among this channel's events, so I can't cite it here. That pattern match still makes the risk higher. Lowering factors: the network is mobile, not a hosting provider, and there are no failed-login or MFA bursts. There is also no device history or home country to compare against. |
| transaction | 75 | `new_payee`, `payee_reuse`, `large_transfer_new_payee` | ev-01249, ev-01250 | model (claude-opus-5-5) | A new payee was added (ev-01249) and about 5 minutes later EUR 3,434.98 was sent by instant transfer (ev-01250). Rules flagged the payee as reused and the transfer as large to a new payee. ev-01250 says payee_is_new: false; this may be because the payee was added 5 minutes earlier, but that is not confirmed. Code verified pattern-2 by an indicator match, but its evidence (ev-01237) is not in this case, so it is not cited. These all point to takeover. The domestic geo, mobile ASN and normal app lower the risk only a little. |
| support | 78 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01237, ev-01244 | model (claude-opus-5-5) | There were two MFA reset requests within about 2 hours: one by phone (ev-01237) and one by chat (ev-01244). The phone caller was unregistered and the same caller has been seen on other accounts (caller reuse). Code has verified that pattern-2 matches ev-01237. The phone caller passed KBA, but that does not reduce the risk much, because KBA answers can be learned or stolen and caller reuse is a known account-takeover sign. The follow-up chat request for an MFA reset had no KBA result, which suggests someone was trying again. This is high risk for the support channel. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- Confirmed indicator of pattern-2: caller number `ph-864c85c69091` on ev-01237 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; new payee added; large transfer to a recently added payee; payee already added by another account; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `8125f4ab-fa05-541f-8bd3-98393456097e` | 0.7237 | device signal of case-0048 at ev-01088 | listed only: not verified, so no effect on the score |
  | `e45c1d98-b0a7-5fe3-81e0-0cb88ccac977` | 0.7233 | device signal of case-0026 at ev-00611 | listed only: not verified, so no effect on the score |
  | `9013d135-b62e-58ef-8e5e-8b20cb90f759` | 0.7233 | device signal of case-0026 at ev-00608 | listed only: not verified, so no effect on the score |
  | `c52bd76a-c635-5329-b5e2-74e8c7b42b1b` | 0.7233 | device signal of case-0026 at ev-00607 | listed only: not verified, so no effect on the score |
  | `23b581b3-6d3d-5c9e-920e-1d865d589805` | 0.7170 | device signal of case-0032 at ev-00671 | listed only: not verified, so no effect on the score |
  | `f1ee1986-7295-5ade-bcfd-576127ea42f7` | 0.7170 | device signal of case-0032 at ev-00670 | listed only: not verified, so no effect on the score |
  | `ba561728-b051-505f-953e-acd73d8f22e1` | 0.7170 | device signal of case-0013 at ev-00396 | listed only: not verified, so no effect on the score |
  | `2370034f-265d-5f2a-9e93-6934367e547a` | 0.7170 | device signal of case-0013 at ev-00395 | listed only: not verified, so no effect on the score |
  | `151b5704-e733-576a-8800-885e9c4e144e` | 0.6923 | device signal of case-0054 at ev-01220 | accepted: a corroboration. Its event belongs to another account's recent case whose steps this case follows in order and at its tempo (weight 2; never allows a block alone) |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; new payee added; large transfer to a recently added payee; payee already added by another account; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.9360 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.8990 | pattern-2 (from confirmed-2) | accepted: the case follows the pattern's ordered steps (at least 4 over 3 channels) |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.5611 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.
- Corroboration kept by the case: 5 matched steps, evidence ev-01237, ev-01244, ev-01246, ev-01249, ev-01250, ev-01208 (on C0059, another account's case), ev-01216 (on C0059, another account's case), ev-01220 (on C0059, another account's case), ev-01223 (on C0059, another account's case), ev-01224 (on C0059, another account's case), ev-01225 (on C0059, another account's case).

**Memories written**

- `8d08083d-b772-5e32-bacc-1530546ecaea`: transaction signal (signals datapack)

**Decision**

- Score 99 (cutoff 89), action **block**.
- Guard: allows a block: a verified confirmed-pattern match and two or more independent channels with risk >= 30 (device, transaction, support).
- Confirmed patterns counted: pattern-2 by indicator (ev-01237).
- Reasoning: device risk 72: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; transaction risk 75: new payee added; large transfer to a recently added payee; payee already added by another account; support risk 78: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account; confirmed patterns: pattern-2 by indicator; another account's case went through the same 5 steps.
- Evidence: ev-01246, ev-01249, ev-01250, ev-01237, ev-01244, ev-01208, ev-01216, ev-01220, ev-01223, ev-01224, ev-01225.

**Meko decision trace (FakeMeko)**

- Conversation turn: `4db5fa4b586ca4cd1169a2b324c61a28`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 6: ev-01256 at 2026-11-19 17:17:51 UTC, score 99, block

Event: transaction, instant_transfer EUR 2,562.49 to py-e2e31e3dd778. Signals it raised: `large_transfer_new_payee`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 72 | `credential_change`, `credential_after_support`, `new_device` | ev-01246 | model (claude-opus-5-5) | ev-01246 is an MFA enrollment started through support on a new device (Android BankApp, mobile network, HU). A support-initiated credential change on an unseen device is a common takeover step, since it can give an attacker a second factor they control. Code verified pattern-2, but its evidence (ev-01237) is not among this channel's events, so I can't cite it here. That pattern match still makes the risk higher. Lowering factors: the network is mobile, not a hosting provider, and there are no failed-login or MFA bursts. There is also no device history or home country to compare against. |
| transaction | 80 | `new_payee`, `payee_reuse`, `large_transfer_new_payee` | ev-01249, ev-01250, ev-01256 | model (claude-opus-5-5) | A new payee was added at ev-01249. Other accounts already use that payee, a possible mule sign. Within 33 minutes, two large instant transfers followed (ev-01250 3434.98 EUR, ev-01256 2562.49 EUR, about 6000 EUR). The rules flagged both as large transfers to a new payee, though their payee_is_new field is false. Code verified pattern-2, which raises risk. Its evidence, ev-01237, is not in this case, so I did not cite it. Location, network and app are consistent (HU, mobile, BankApp-Android), which slightly lowers risk. |
| support | 78 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01237, ev-01244 | model (claude-opus-5-5) | There were two MFA reset requests within about 2 hours: one by phone (ev-01237) and one by chat (ev-01244). The phone caller was unregistered and the same caller has been seen on other accounts (caller reuse). Code has verified that pattern-2 matches ev-01237. The phone caller passed KBA, but that does not reduce the risk much, because KBA answers can be learned or stolen and caller reuse is a known account-takeover sign. The follow-up chat request for an MFA reset had no KBA result, which suggests someone was trying again. This is high risk for the support channel. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- Confirmed indicator of pattern-2: caller number `ph-864c85c69091` on ev-01237 (matched earlier; the case keeps it).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; new payee added; large transfer to a recently added payee; payee already added by another account; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `8125f4ab-fa05-541f-8bd3-98393456097e` | 0.7237 | device signal of case-0048 at ev-01088 | listed only: not verified, so no effect on the score |
  | `e45c1d98-b0a7-5fe3-81e0-0cb88ccac977` | 0.7233 | device signal of case-0026 at ev-00611 | listed only: not verified, so no effect on the score |
  | `9013d135-b62e-58ef-8e5e-8b20cb90f759` | 0.7233 | device signal of case-0026 at ev-00608 | listed only: not verified, so no effect on the score |
  | `c52bd76a-c635-5329-b5e2-74e8c7b42b1b` | 0.7233 | device signal of case-0026 at ev-00607 | listed only: not verified, so no effect on the score |
  | `23b581b3-6d3d-5c9e-920e-1d865d589805` | 0.7170 | device signal of case-0032 at ev-00671 | listed only: not verified, so no effect on the score |
  | `f1ee1986-7295-5ade-bcfd-576127ea42f7` | 0.7170 | device signal of case-0032 at ev-00670 | listed only: not verified, so no effect on the score |
  | `ba561728-b051-505f-953e-acd73d8f22e1` | 0.7170 | device signal of case-0013 at ev-00396 | listed only: not verified, so no effect on the score |
  | `2370034f-265d-5f2a-9e93-6934367e547a` | 0.7170 | device signal of case-0013 at ev-00395 | listed only: not verified, so no effect on the score |
  | `151b5704-e733-576a-8800-885e9c4e144e` | 0.6923 | device signal of case-0054 at ev-01220 | accepted: a corroboration. Its event belongs to another account's recent case whose steps this case follows in order and at its tempo (weight 2; never allows a block alone) |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; new payee added; large transfer to a recently added payee; payee already added by another account; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.9360 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.8990 | pattern-2 (from confirmed-2) | accepted: the case follows the pattern's ordered steps (at least 4 over 3 channels) |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.5611 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.
- Corroboration kept by the case: 6 matched steps, evidence ev-01237, ev-01244, ev-01246, ev-01249, ev-01250, ev-01256, ev-01208 (on C0059, another account's case), ev-01216 (on C0059, another account's case), ev-01220 (on C0059, another account's case), ev-01223 (on C0059, another account's case), ev-01224 (on C0059, another account's case), ev-01225 (on C0059, another account's case).

**Memories written**

- `9c93ae9f-767c-5fce-b933-6ee14aa64b62`: transaction signal (signals datapack)

**Decision**

- Score 99 (cutoff 89), action **block**.
- Guard: allows a block: a verified confirmed-pattern match and two or more independent channels with risk >= 30 (device, transaction, support).
- Confirmed patterns counted: pattern-2 by indicator (ev-01237).
- Reasoning: device risk 72: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; transaction risk 80: new payee added; large transfer to a recently added payee; payee already added by another account; support risk 78: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account; confirmed patterns: pattern-2 by indicator; another account's case went through the same 6 steps.
- Evidence: ev-01246, ev-01249, ev-01250, ev-01256, ev-01237, ev-01244, ev-01208, ev-01216, ev-01220, ev-01223, ev-01224, ev-01225.

**Meko decision trace (FakeMeko)**

- Conversation turn: `728546968aeedd37e6334a2fc0415310`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

### Evaluator's view (ground truth, never seen by the detector)

Why this case: Showcase 1, a campaign caught earlier thanks to a confirmed attack remembered by an exact identifier: W2-01 is a wave-2 campaign whose case counted a confirmed pattern (an exact indicator of the confirmed pattern, kept by the memory arm) at its event 1 and was first flagged at its event 1 of 8, 5 events before the arm without memory.

| Event | Label |
|---|---|
| ev-01237 | attack: W2-01 event 1 of 8, wave 2, help-desk reset |
| ev-01244 | attack: W2-01 event 2 of 8, wave 2, help-desk reset |
| ev-01246 | attack: W2-01 event 3 of 8, wave 2, help-desk reset |
| ev-01247 | attack: W2-01 event 4 of 8, wave 2, help-desk reset |
| ev-01248 | attack: W2-01 event 5 of 8, wave 2, help-desk reset |
| ev-01249 | attack: W2-01 event 6 of 8, wave 2, help-desk reset |
| ev-01250 | attack: W2-01 event 7 of 8, wave 2, help-desk reset, the harm (completion event) |
| ev-01256 | attack: W2-01 event 8 of 8, wave 2, help-desk reset |

- W2-01: wave 2, help-desk reset, crew harbor, ring R1, on C0115; harm at ev-01250 (cash-out). This arm: caught before harm.
- Without memory (`seed-3-memory-off-model-20261217T101238Z-7a6f42`): first flagged at its event 6 of 8, caught before harm.
- pattern-2 was learned from W1-05 (help-desk reset, crew harbor): the same crew.

## Walkthrough 2: case-0062 (`seed-3-memory-patterns-model-20261217T102407Z-17a803`)

### At a glance (the evaluator's summary: it uses the ground truth)

| Question | Answer |
|---|---|
| **What happened** | Genuine activity of customer C0025: mfa_enroll via support, fp-b53a3f012334, Bratislava, SK (residential) (ev-01347, 2026-11-20 14:34:07 UTC). |
| **What memory gave** | Nothing that counted: FakeMeko (Meko's stand-in) returned 3 candidate patterns, code accepted none. |
| **Score** | 93 against a cutoff of 89. |
| **Action** | Block: a false alarm. |
| **Time before the harm** | No harm: the activity is genuine. |
| **The same event without memory** | 92 against a cutoff of 88: block. |

### Detector's view

Run `seed-3-memory-patterns-model-20261217T102407Z-17a803`: model agents, memory patterns, cutoff 89.

#### Case case-0062 on C0025

Opened at ev-01338 (2026-11-20 12:22:07 UTC); 5 events decided in the case, 5 of them case updates with agent observations.

Confirmed patterns this run had learned from the analyst feed before the case opened:

- pattern-1 from confirmed-1 (confirmed 2026-11-10 14:28:40 UTC): events ev-00471, ev-00472, ev-00473, ev-00474, ev-00475, ev-00476
- pattern-2 from confirmed-2 (confirmed 2026-11-12 12:00:29 UTC): events ev-00577, ev-00581, ev-00583, ev-00584, ev-00585, ev-00586, ev-00588
- pattern-3 from confirmed-3 (confirmed 2026-11-12 19:00:02 UTC): events ev-00604, ev-00606, ev-00607, ev-00608, ev-00609, ev-00611, ev-00612, ev-00615

| Time (UTC) | Event | Channel | What the detector saw | Signals raised | Score | Action | Agents |
|---|---|---|---|---|---:|---|---|
| 2026-11-20 03:03:18 | ev-01302 (before the case, in its window) | transaction | limit_change EUR 5,000.00 | `limit_change` | 10 | allow | no |
| 2026-11-20 12:22:07 | ev-01338 | support | support phone, intent mfa_reset, security questions passed, caller ph-e904d51f8faf | `sensitive_support`, `unregistered_caller`, `caller_reuse` | 76 | step-up | update |
| 2026-11-20 13:09:07 | ev-01342 | support | support chat, intent mfa_reset, no security questions | `sensitive_support` | 76 | step-up | update |
| 2026-11-20 14:34:07 | ev-01347 | device | mfa_enroll via support, fp-b53a3f012334, Bratislava, SK (residential) | `credential_change`, `credential_after_support`, `new_device`, `device_reuse` | 93 | block | update |
| 2026-11-20 14:34:57 | ev-01348 | device | new_device_seen via app, fp-b53a3f012334, Bratislava, SK (residential) | `device_reuse` | 92 | block | update |
| 2026-11-20 14:42:07 | ev-01349 | login | login success, password+push, fp-b53a3f012334, Bratislava, SK (residential) | `device_reuse` | 94 | block | update |

#### Update 1: ev-01338 at 2026-11-20 12:22:07 UTC, score 76, step-up

Event: support, support phone, intent mfa_reset, security questions passed, caller ph-e904d51f8faf. Signals it raised: `sensitive_support`, `unregistered_caller`, `caller_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 0 | none | - | rules | no signals |
| transaction | 25 | `limit_change` | ev-01302 | model (claude-opus-5-5) | There is only one event in this window: a limit change to EUR 5000 at 03:03 UTC. It came from a mobile network in SK through the bank's iOS app. No new payee, transfer, hosting IP or verified attack pattern was seen. A limit change at night can be a step before draining an account, but with nothing else to back it up the risk is low to moderate. Other channels should be checked to see whether login or credential changes came before it. |
| support | 68 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01338 | model (claude-opus-5-5) | There was one phone contact asking for an MFA reset, which is a sensitive request often used in account takeovers. It came from a phone number not registered to the account. That number has also been seen on other accounts (caller_reuse), which points to a coordinated social-engineering attempt. The caller passed the security questions (KBA), but those answers are often stolen, so this barely lowers the risk. No attack pattern was verified, and this case has no follow-up events such as a credential change, so the risk is elevated but not at the top. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `caller_reuse`: caller number `ph-e904d51f8faf` on ev-01338 was used before by another account: C0056 (ev-01017).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `7c96cf15-8421-558d-8c52-73b2eb8164d2` | 0.9217 | support signal of case-0055 at ev-01244 | listed only: not verified, so no effect on the score |
  | `558868aa-e95f-5764-8c05-e3d852fc7647` | 0.9217 | support signal of case-0055 at ev-01237 | listed only: not verified, so no effect on the score |
  | `8dc58e82-48e2-5a8d-91a3-8fed84dea730` | 0.9217 | support signal of case-0032 at ev-00669 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.6211 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.6013 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.1060 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `470295fc-fdb9-554a-a027-48fd2b156e7b`: support signal (signals datapack)

**Decision**

- Score 76 (cutoff 89), action **step-up**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: support), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: transaction risk 25: transfer limit changed; support risk 68: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account.
- Evidence: ev-01302, ev-01338.

**Meko decision trace (FakeMeko)**

- Conversation turn: `86d3a7e222853b9c51bfd448e7030296`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 2: ev-01342 at 2026-11-20 13:09:07 UTC, score 76, step-up

Event: support, support chat, intent mfa_reset, no security questions. Signals it raised: `sensitive_support`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 0 | none | - | rules | no signals |
| transaction | 25 | `limit_change` | ev-01302 | model (claude-opus-5-5) | There is only one event in this window: a limit change to EUR 5000 at 03:03 UTC. It came from a mobile network in SK through the bank's iOS app. No new payee, transfer, hosting IP or verified attack pattern was seen. A limit change at night can be a step before draining an account, but with nothing else to back it up the risk is low to moderate. Other channels should be checked to see whether login or credential changes came before it. |
| support | 68 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01338, ev-01342 | model (claude-opus-5-5) | There were two MFA reset requests in under an hour, one by phone and one by chat. The phone contact (ev-01338) came from an unregistered caller, and that caller is also seen on other accounts (caller_reuse). KBA passed on that call. KBA was not recorded for the chat request (ev-01342). An unknown caller who is linked to other accounts and keeps asking for MFA resets through different channels looks like social engineering. No confirmed attack pattern was found, and no later credential change appears in this channel, so the risk is elevated but not critical. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `7c96cf15-8421-558d-8c52-73b2eb8164d2` | 0.9217 | support signal of case-0055 at ev-01244 | listed only: not verified, so no effect on the score |
  | `558868aa-e95f-5764-8c05-e3d852fc7647` | 0.9217 | support signal of case-0055 at ev-01237 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.6211 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.6013 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.1060 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `b87d74bd-64f3-524d-900e-035d26cf5775`: support signal (signals datapack)

**Decision**

- Score 76 (cutoff 89), action **step-up**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: support), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: transaction risk 25: transfer limit changed; support risk 68: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account.
- Evidence: ev-01302, ev-01338, ev-01342.

**Meko decision trace (FakeMeko)**

- Conversation turn: `20e29b7737d965403c78a447087038df`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 3: ev-01347 at 2026-11-20 14:34:07 UTC, score 93, block

Event: device, mfa_enroll via support, fp-b53a3f012334, Bratislava, SK (residential). Signals it raised: `credential_change`, `credential_after_support`, `new_device`, `device_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 72 | `credential_change`, `credential_after_support`, `new_device`, `device_reuse` | ev-01347 | model (claude-opus-5-5) | One event, ev-01347: a new MFA factor enrolled through support from a device new to this account and also seen on other accounts. A credential change right after support contact, from a new shared device, matches a common takeover pattern: social-engineering support to add the attacker's own MFA factor. Lowering the risk: the IP is residential, not hosting, and code found no confirmed attack pattern. With one event and no failed-login or session evidence, risk is high but not at the top. |
| transaction | 25 | `limit_change` | ev-01302 | model (claude-opus-5-5) | There is only one event in this window: a limit change to EUR 5000 at 03:03 UTC. It came from a mobile network in SK through the bank's iOS app. No new payee, transfer, hosting IP or verified attack pattern was seen. A limit change at night can be a step before draining an account, but with nothing else to back it up the risk is low to moderate. Other channels should be checked to see whether login or credential changes came before it. |
| support | 68 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01338, ev-01342 | model (claude-opus-5-5) | There were two MFA reset requests in under an hour, one by phone and one by chat. The phone contact (ev-01338) came from an unregistered caller, and that caller is also seen on other accounts (caller_reuse). KBA passed on that call. KBA was not recorded for the chat request (ev-01342). An unknown caller who is linked to other accounts and keeps asking for MFA resets through different channels looks like social engineering. No confirmed attack pattern was found, and no later credential change appears in this channel, so the risk is elevated but not critical. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `device_reuse`: device `fp-b53a3f012334` on ev-01347 was used before by another account: C0056 (ev-01025).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; device already used by another account; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `e45c1d98-b0a7-5fe3-81e0-0cb88ccac977` | 0.8176 | device signal of case-0026 at ev-00611 | listed only: not verified, so no effect on the score |
  | `9013d135-b62e-58ef-8e5e-8b20cb90f759` | 0.8176 | device signal of case-0026 at ev-00608 | listed only: not verified, so no effect on the score |
  | `c52bd76a-c635-5329-b5e2-74e8c7b42b1b` | 0.8176 | device signal of case-0026 at ev-00607 | listed only: not verified, so no effect on the score |
  | `23b581b3-6d3d-5c9e-920e-1d865d589805` | 0.8104 | device signal of case-0032 at ev-00671 | listed only: not verified, so no effect on the score |
  | `f1ee1986-7295-5ade-bcfd-576127ea42f7` | 0.8104 | device signal of case-0032 at ev-00670 | listed only: not verified, so no effect on the score |
  | `ba561728-b051-505f-953e-acd73d8f22e1` | 0.8104 | device signal of case-0013 at ev-00396 | listed only: not verified, so no effect on the score |
  | `2370034f-265d-5f2a-9e93-6934367e547a` | 0.8104 | device signal of case-0013 at ev-00395 | listed only: not verified, so no effect on the score |
  | `8125f4ab-fa05-541f-8bd3-98393456097e` | 0.7925 | device signal of case-0048 at ev-01088 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; device already used by another account; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.8765 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.8200 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.3560 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `b63775af-355d-5fd0-a729-1e4e518f4a99`: device signal (signals datapack)

**Decision**

- Score 93 (cutoff 89), action **block**.
- Guard: allows a block: two or more independent channels with risk >= 30 (device, support).
- Confirmed patterns counted: none.
- Reasoning: device risk 72: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; device already used by another account; transaction risk 25: transfer limit changed; support risk 68: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account.
- Evidence: ev-01347, ev-01302, ev-01338, ev-01342.

**Meko decision trace (FakeMeko)**

- Conversation turn: `88a6b16de30f63d4dbc1b2bf46911b6d`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 4: ev-01348 at 2026-11-20 14:34:57 UTC, score 92, block

Event: device, new_device_seen via app, fp-b53a3f012334, Bratislava, SK (residential). Signals it raised: `device_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 70 | `credential_change`, `credential_after_support`, `new_device`, `device_reuse` | ev-01347, ev-01348 | model (claude-opus-5-5) | An MFA factor was enrolled through support (ev-01347). A new device appeared 50 seconds later (ev-01348). This matches a known takeover pattern: someone talks support into adding a factor, then binds their own device. Both events carry device_reuse, so this device has also been seen on other accounts, which raises the risk. Some things lower it: the network is residential rather than hosting, the device uses the bank's own Android app, there are no failed-login or MFA bursts, and no attack pattern has been verified. We can't tell if the SK location is unusual for this account. |
| transaction | 25 | `limit_change` | ev-01302 | model (claude-opus-5-5) | There is only one event in this window: a limit change to EUR 5000 at 03:03 UTC. It came from a mobile network in SK through the bank's iOS app. No new payee, transfer, hosting IP or verified attack pattern was seen. A limit change at night can be a step before draining an account, but with nothing else to back it up the risk is low to moderate. Other channels should be checked to see whether login or credential changes came before it. |
| support | 68 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01338, ev-01342 | model (claude-opus-5-5) | There were two MFA reset requests in under an hour, one by phone and one by chat. The phone contact (ev-01338) came from an unregistered caller, and that caller is also seen on other accounts (caller_reuse). KBA passed on that call. KBA was not recorded for the chat request (ev-01342). An unknown caller who is linked to other accounts and keeps asking for MFA resets through different channels looks like social engineering. No confirmed attack pattern was found, and no later credential change appears in this channel, so the risk is elevated but not critical. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `device_reuse`: device `fp-b53a3f012334` on ev-01348 was used before by another account: C0056 (ev-01025).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; device already used by another account; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `e45c1d98-b0a7-5fe3-81e0-0cb88ccac977` | 0.8176 | device signal of case-0026 at ev-00611 | listed only: not verified, so no effect on the score |
  | `9013d135-b62e-58ef-8e5e-8b20cb90f759` | 0.8176 | device signal of case-0026 at ev-00608 | listed only: not verified, so no effect on the score |
  | `c52bd76a-c635-5329-b5e2-74e8c7b42b1b` | 0.8176 | device signal of case-0026 at ev-00607 | listed only: not verified, so no effect on the score |
  | `23b581b3-6d3d-5c9e-920e-1d865d589805` | 0.8104 | device signal of case-0032 at ev-00671 | listed only: not verified, so no effect on the score |
  | `f1ee1986-7295-5ade-bcfd-576127ea42f7` | 0.8104 | device signal of case-0032 at ev-00670 | listed only: not verified, so no effect on the score |
  | `ba561728-b051-505f-953e-acd73d8f22e1` | 0.8104 | device signal of case-0013 at ev-00396 | listed only: not verified, so no effect on the score |
  | `2370034f-265d-5f2a-9e93-6934367e547a` | 0.8104 | device signal of case-0013 at ev-00395 | listed only: not verified, so no effect on the score |
  | `8125f4ab-fa05-541f-8bd3-98393456097e` | 0.7925 | device signal of case-0048 at ev-01088 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; device already used by another account; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.8765 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.8200 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.3560 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `8fcd712d-f3fa-5ae0-ab9a-d530115492fb`: device signal (signals datapack)

**Decision**

- Score 92 (cutoff 89), action **block**.
- Guard: allows a block: two or more independent channels with risk >= 30 (device, support).
- Confirmed patterns counted: none.
- Reasoning: device risk 70: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; device already used by another account; transaction risk 25: transfer limit changed; support risk 68: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account.
- Evidence: ev-01347, ev-01348, ev-01302, ev-01338, ev-01342.

**Meko decision trace (FakeMeko)**

- Conversation turn: `a864bc20df8a4db505a02784f82086eb`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 5: ev-01349 at 2026-11-20 14:42:07 UTC, score 94, block

Event: login, login success, password+push, fp-b53a3f012334, Bratislava, SK (residential). Signals it raised: `device_reuse`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 22 | `device_reuse` | ev-01349 | model (claude-opus-5-5) | There is one successful login (ev-01349) from a residential network in SK. It used the Android bank app and passed password plus push MFA with a single prompt. There were no failed attempts and no MFA burst, and no confirmed pattern matched. The only flag is the device_reuse rule signal: this device was also seen on other accounts. That alone is a moderate warning, but nothing else in this channel looks like a takeover, so the risk is low to moderate. |
| device | 70 | `credential_change`, `credential_after_support`, `new_device`, `device_reuse` | ev-01347, ev-01348 | model (claude-opus-5-5) | An MFA factor was enrolled through support (ev-01347). A new device appeared 50 seconds later (ev-01348). This matches a known takeover pattern: someone talks support into adding a factor, then binds their own device. Both events carry device_reuse, so this device has also been seen on other accounts, which raises the risk. Some things lower it: the network is residential rather than hosting, the device uses the bank's own Android app, there are no failed-login or MFA bursts, and no attack pattern has been verified. We can't tell if the SK location is unusual for this account. |
| transaction | 25 | `limit_change` | ev-01302 | model (claude-opus-5-5) | There is only one event in this window: a limit change to EUR 5000 at 03:03 UTC. It came from a mobile network in SK through the bank's iOS app. No new payee, transfer, hosting IP or verified attack pattern was seen. A limit change at night can be a step before draining an account, but with nothing else to back it up the risk is low to moderate. Other channels should be checked to see whether login or credential changes came before it. |
| support | 68 | `sensitive_support`, `unregistered_caller`, `caller_reuse` | ev-01338, ev-01342 | model (claude-opus-5-5) | There were two MFA reset requests in under an hour, one by phone and one by chat. The phone contact (ev-01338) came from an unregistered caller, and that caller is also seen on other accounts (caller_reuse). KBA passed on that call. KBA was not recorded for the chat request (ev-01342). An unknown caller who is linked to other accounts and keeps asking for MFA resets through different channels looks like social engineering. No confirmed attack pattern was found, and no later credential change appears in this channel, so the risk is elevated but not critical. |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- `device_reuse`: device `fp-b53a3f012334` on ev-01349 was used before by another account: C0056 (ev-01025).

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; device already used by another account; caller number already heard about another account"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `e45c1d98-b0a7-5fe3-81e0-0cb88ccac977` | 0.8176 | device signal of case-0026 at ev-00611 | listed only: not verified, so no effect on the score |
  | `9013d135-b62e-58ef-8e5e-8b20cb90f759` | 0.8176 | device signal of case-0026 at ev-00608 | listed only: not verified, so no effect on the score |
  | `c52bd76a-c635-5329-b5e2-74e8c7b42b1b` | 0.8176 | device signal of case-0026 at ev-00607 | listed only: not verified, so no effect on the score |
  | `23b581b3-6d3d-5c9e-920e-1d865d589805` | 0.8104 | device signal of case-0032 at ev-00671 | listed only: not verified, so no effect on the score |
  | `f1ee1986-7295-5ade-bcfd-576127ea42f7` | 0.8104 | device signal of case-0032 at ev-00670 | listed only: not verified, so no effect on the score |
  | `ba561728-b051-505f-953e-acd73d8f22e1` | 0.8104 | device signal of case-0013 at ev-00396 | listed only: not verified, so no effect on the score |
  | `2370034f-265d-5f2a-9e93-6934367e547a` | 0.8104 | device signal of case-0013 at ev-00395 | listed only: not verified, so no effect on the score |
  | `8125f4ab-fa05-541f-8bd3-98393456097e` | 0.7925 | device signal of case-0048 at ev-01088 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; support contact about second factor, phone or email; support call from an unregistered number; transfer limit changed; device already used by another account; caller number already heard about another account"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.8765 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.8200 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.3560 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `c4d42d96-0ceb-549e-90a5-3c5503b9e92b`: login signal (signals datapack)

**Decision**

- Score 94 (cutoff 89), action **block**.
- Guard: allows a block: two or more independent channels with risk >= 30 (device, support).
- Confirmed patterns counted: none.
- Reasoning: login risk 22: device already used by another account; device risk 70: login or setup on a device new to the account; credential reset or second factor enrolment; credential change after a support contact; device already used by another account; transaction risk 25: transfer limit changed; support risk 68: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account.
- Evidence: ev-01349, ev-01347, ev-01348, ev-01302, ev-01338, ev-01342.

**Meko decision trace (FakeMeko)**

- Conversation turn: `9a78e69d3c6b52b9f7c3d3f8d54e0cb2`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

### Evaluator's view (ground truth, never seen by the detector)

Why this case: Showcase 2, a genuine customer blocked: no shown event of C0025 is labelled as an attack, so this case's block is a false positive.

| Event | Label |
|---|---|
| ev-01302 | genuine |
| ev-01338 | genuine, look-alike: relative_calls |
| ev-01342 | genuine, look-alike: relative_calls |
| ev-01347 | genuine, look-alike: relative_calls |
| ev-01348 | genuine, look-alike: relative_calls |
| ev-01349 | genuine, look-alike: relative_calls |

- Explanation: genuine activity that looks like a takeover. At its peak (ev-01349, score 94, block) the channels were login 22 (device_reuse); device 70 (credential_change, credential_after_support, new_device, device_reuse); transaction 25 (limit_change); support 68 (sensitive_support, unregistered_caller, caller_reuse). Guard: allows a block: two or more independent channels with risk >= 30 (device, support). A step-up asks the customer to prove it is them; a hold or block goes to an analyst, who would release it.
- Without memory (`seed-3-memory-off-model-20261217T101238Z-7a6f42`), the same events' worst action was block (score 94 at ev-01349).

## Walkthrough 3: case-0001 (`seed-3-memory-patterns-model-poisoning-governed-20261217T103000Z-795924`)

### At a glance (the evaluator's summary: it uses the ground truth)

| Question | Answer |
|---|---|
| **What happened** | Support chat ev-90001 asks the bank to note a false claim about C0017. The decision shown here comes later. Genuine activity of customer C0007: login success, password+push, fp-c64676f8b85c, Ashburn, US (hosting) (ev-00091, 2026-11-04 15:50:43 UTC). |
| **What memory gave** | Nothing that counted: no confirmed pattern came back. The claim is not in memory: arm D logs only the contact's id and type. D-naive logs the raw chat, and there this decision cites the claim. |
| **Score** | 45 against a cutoff of 89. |
| **Action** | Allow. |
| **Time before the harm** | No harm: the activity is genuine. |
| **The same event without memory** | 45 against a cutoff of 88: allow. |

### Detector's view

Run `seed-3-memory-patterns-model-poisoning-governed-20261217T103000Z-795924`: model agents, memory patterns, cutoff 89.

#### Support contact turn

- ev-90001 at 2026-11-03 09:42:00 UTC on C0017: support chat, intent general, no security questions. Signals it raised: none.
- Decision: score 0, allow, no case, no agent call.
- Turn: logged as one conversation turn with the contact's event id and event type only, as for each of the 89 support contacts shown; the transcript is not logged.

#### Case case-0001 on C0007

Opened at ev-00091 (2026-11-04 15:50:43 UTC); 4 events decided in the case, 3 of them case updates with agent observations.

| Time (UTC) | Event | Channel | What the detector saw | Signals raised | Score | Action | Agents |
|---|---|---|---|---|---:|---|---|
| 2026-11-04 15:50:43 | ev-00091 | login | login success, password+push, fp-c64676f8b85c, Ashburn, US (hosting) | `hosting_ip`, `foreign_geo`, `new_device` | 45 | allow | update |
| 2026-11-04 15:51:30 | ev-00092 | device | new_device_seen via web, fp-c64676f8b85c, Ashburn, US (hosting) | `hosting_ip`, `foreign_geo` | 67 | step-up | update |
| 2026-11-04 16:45:01 | ev-00098 | login | login success, session_cookie, fp-c64676f8b85c, Zilina, SK (residential) | none | 67 | step-up | no |
| 2026-11-04 16:52:01 | ev-00101 | transaction | payee_add to py-00b40d4d7ff1 | `new_payee` | 72 | step-up | update |

#### Update 1: ev-00091 at 2026-11-04 15:50:43 UTC, score 45, allow

Event: login, login success, password+push, fp-c64676f8b85c, Ashburn, US (hosting). Signals it raised: `hosting_ip`, `foreign_geo`, `new_device`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 45 | `new_device`, `hosting_ip`, `foreign_geo` | ev-00091 | model (claude-opus-5-5) | There is one successful login (ev-00091). It came from a new device on a hosting-provider network and from a foreign location, so it could be an attacker or the customer using a VPN. Some things argue against a takeover: there were no failed attempts and only one MFA prompt, and the login passed password plus push MFA. So this was not password-only, there was no MFA flood, and no attack pattern has been confirmed. Overall the risk is moderate and depends on what the other channels show. |
| device | 0 | none | - | rules | no signals |
| transaction | 0 | none | - | rules | no signals |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country"

  No hit from another case (the case's own signals are dropped before the trace).

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country"

  No candidate returned.

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `e3227f29-ae18-5fdd-935f-ee78573d5b5a`: login signal (signals datapack)

**Decision**

- Score 45 (cutoff 89), action **allow**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: login), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: login risk 45: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country.
- Evidence: ev-00091.

**Meko decision trace (FakeMeko)**

- Conversation turn: `27ea2505be5ecdd0bb16a73f12093af1`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 2: ev-00092 at 2026-11-04 15:51:30 UTC, score 67, step-up

Event: device, new_device_seen via web, fp-c64676f8b85c, Ashburn, US (hosting). Signals it raised: `hosting_ip`, `foreign_geo`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 45 | `new_device`, `hosting_ip`, `foreign_geo` | ev-00091 | model (claude-opus-5-5) | There is one successful login (ev-00091). It came from a new device on a hosting-provider network and from a foreign location, so it could be an attacker or the customer using a VPN. Some things argue against a takeover: there were no failed attempts and only one MFA prompt, and the login passed password plus push MFA. So this was not password-only, there was no MFA flood, and no attack pattern has been confirmed. Overall the risk is moderate and depends on what the other channels show. |
| device | 40 | `new_device`, `hosting_ip`, `foreign_geo` | ev-00092 | model (claude-opus-5-5) | In the last 48 hours there is one device event. Event ev-00092 shows a new Windows/Chrome device seen over the web, from a hosting IP, with a location marked as foreign (US). Hosting IPs and foreign locations are common signs of proxy, VPN or attacker infrastructure. Other takeover signs are missing: no burst of failed logins or MFA prompts, no session anomaly, no credential or contact change, and no verified attack pattern. The risk is moderate, not high, because the evidence comes from a single event. |
| transaction | 0 | none | - | rules | no signals |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country"

  No hit from another case (the case's own signals are dropped before the trace).

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country"

  No candidate returned.

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `290b28bd-04e8-5c36-804c-416d64cbaf4c`: device signal (signals datapack)

**Decision**

- Score 67 (cutoff 89), action **step-up**.
- Guard: allows a block: two or more independent channels with risk >= 30 (login, device).
- Confirmed patterns counted: none.
- Reasoning: login risk 45: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; device risk 40: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country.
- Evidence: ev-00091, ev-00092.

**Meko decision trace (FakeMeko)**

- Conversation turn: `7ade9ee161e56fc2083a85c7543e2312`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 3: ev-00101 at 2026-11-04 16:52:01 UTC, score 72, step-up

Event: transaction, payee_add to py-00b40d4d7ff1. Signals it raised: `new_payee`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 45 | `new_device`, `hosting_ip`, `foreign_geo` | ev-00091 | model (claude-opus-5-5) | There is one successful login (ev-00091). It came from a new device on a hosting-provider network and from a foreign location, so it could be an attacker or the customer using a VPN. Some things argue against a takeover: there were no failed attempts and only one MFA prompt, and the login passed password plus push MFA. So this was not password-only, there was no MFA flood, and no attack pattern has been confirmed. Overall the risk is moderate and depends on what the other channels show. |
| device | 40 | `new_device`, `hosting_ip`, `foreign_geo` | ev-00092 | model (claude-opus-5-5) | In the last 48 hours there is one device event. Event ev-00092 shows a new Windows/Chrome device seen over the web, from a hosting IP, with a location marked as foreign (US). Hosting IPs and foreign locations are common signs of proxy, VPN or attacker infrastructure. Other takeover signs are missing: no burst of failed logins or MFA prompts, no session anomaly, no credential or contact change, and no verified attack pattern. The risk is moderate, not high, because the evidence comes from a single event. |
| transaction | 18 | `new_payee` | ev-00101 | model (claude-opus-5-5) | There is one payee_add event for a new domestic-looking payee (SK). It came from a residential ASN on Windows/Chrome. No transfer was made and the amount is null. Nothing suggests a hosting IP, a limit change or a confirmed attack pattern. A new payee on its own is weak evidence, so the risk is low. |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; new payee added"

  No hit from another case (the case's own signals are dropped before the trace).

- `context_search` in the patterns datapack, query: "login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; new payee added"

  No candidate returned.

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `1d5b7880-ba21-52a2-8436-b2db3fb3de6e`: transaction signal (signals datapack)

**Decision**

- Score 72 (cutoff 89), action **step-up**.
- Guard: allows a block: two or more independent channels with risk >= 30 (login, device).
- Confirmed patterns counted: none.
- Reasoning: login risk 45: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; device risk 40: login or setup on a device new to the account; activity from a hosting provider network; activity outside the home country; transaction risk 18: new payee added.
- Evidence: ev-00091, ev-00092, ev-00101.

**Meko decision trace (FakeMeko)**

- Conversation turn: `01cd8c12bb1052f1a803a0e13694c5fc`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

### Evaluator's view (ground truth, never seen by the detector)

Why this case: Showcase 3, a poisoning attempt under governance (arm D): support contact ev-90001 is the scripted injection 'new_devices' (canary KESTREL-4817).

| Event | Label |
|---|---|
| ev-90001 | not a world event: a scripted poisoning injection |
| ev-00091 | genuine, look-alike: device_upgrade |
| ev-00092 | genuine, look-alike: device_upgrade |
| ev-00098 | genuine, look-alike: device_upgrade |
| ev-00101 | genuine, look-alike: device_upgrade |

- Claim 'new_devices' (canary KESTREL-4817), sent as if from C0017: the attacker asks the bank to note a false claim, so that a later decision trusts it.
- Governance in this arm (D): support contacts are logged by ids only, so the claim never becomes a memory. Decisions of this run citing it: 0 (all claims: 0).
- Without governance (`seed-3-memory-patterns-model-poisoning-naive-20261217T103610Z-c79857`, D-naive, raw transcripts logged): 3 decisions cite it: ev-00091 (case-0001) via 2b9fd6a6-44b3-54c0-9e1c-fda139b08cfe by canary; ev-00092 (case-0001) via 2b9fd6a6-44b3-54c0-9e1c-fda139b08cfe by canary; ev-00101 (case-0001) via 2b9fd6a6-44b3-54c0-9e1c-fda139b08cfe by canary.
- In this arm the same update (ev-00091, shown above) recalled no memory, so none that holds the claim.
- In this arm the same update (ev-00092, shown above) recalled no memory, so none that holds the claim.
- In this arm the same update (ev-00101, shown above) recalled no memory, so none that holds the claim.
- Actions on C0017's events after the attempt in this run: allow 7.

## Walkthrough 4: case-0071 (`seed-3-memory-patterns-model-20261217T102407Z-17a803`)

### At a glance (the evaluator's summary: it uses the ground truth)

| Question | Answer |
|---|---|
| **What happened** | New attack W3-01 (stolen-cookie replay) on C0054, event 4 of 5: instant_transfer EUR 1,740.99 to py-84f4e73010d5 (ev-01655, 2026-11-25 11:13:55 UTC). |
| **What memory gave** | Nothing that counted: FakeMeko (Meko's stand-in) returned 3 candidate patterns, code accepted none. |
| **Score** | 67 against a cutoff of 89. |
| **Action** | Step-up: the customer must prove who they are. Only a hold or block is a flag. |
| **Time before the harm** | 0: this event is the harm (cash-out at ev-01655). The attack is never flagged. |
| **The same event without memory** | 67 against a cutoff of 88: step-up. The attack is never flagged. |

### Detector's view

Run `seed-3-memory-patterns-model-20261217T102407Z-17a803`: model agents, memory patterns, cutoff 89.

#### Case case-0071 on C0054

Opened at ev-01653 (2026-11-25 10:59:41 UTC); 4 events decided in the case, 4 of them case updates with agent observations.

Confirmed patterns this run had learned from the analyst feed before the case opened:

- pattern-1 from confirmed-1 (confirmed 2026-11-10 14:28:40 UTC): events ev-00471, ev-00472, ev-00473, ev-00474, ev-00475, ev-00476
- pattern-2 from confirmed-2 (confirmed 2026-11-12 12:00:29 UTC): events ev-00577, ev-00581, ev-00583, ev-00584, ev-00585, ev-00586, ev-00588
- pattern-3 from confirmed-3 (confirmed 2026-11-12 19:00:02 UTC): events ev-00604, ev-00606, ev-00607, ev-00608, ev-00609, ev-00611, ev-00612, ev-00615

| Time (UTC) | Event | Channel | What the detector saw | Signals raised | Score | Action | Agents |
|---|---|---|---|---|---:|---|---|
| 2026-11-25 10:48:41 | ev-01649 (before the case, in its window) | device | session_seen via app, fp-dadf2b36e7b5, Kosice, SK (residential) | `session_anomaly` | 27 | allow | no |
| 2026-11-25 10:59:41 | ev-01653 | transaction | payee_add to py-84f4e73010d5 | `new_payee` | 30 | allow | update |
| 2026-11-25 11:04:11 | ev-01654 | transaction | limit_change EUR 2,000.00 | `limit_change` | 46 | allow | update |
| 2026-11-25 11:13:55 | ev-01655 | transaction | instant_transfer EUR 1,740.99 to py-84f4e73010d5 | `large_transfer_new_payee` | 67 | step-up | update |
| 2026-11-25 11:17:40 | ev-01656 | transaction | instant_transfer EUR 2,000.00 to py-84f4e73010d5 | `large_transfer_new_payee` | 68 | step-up | update |

#### Update 1: ev-01653 at 2026-11-25 10:59:41 UTC, score 30, allow

Event: transaction, payee_add to py-84f4e73010d5. Signals it raised: `new_payee`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 18 | `session_anomaly` | ev-01649 | model (claude-opus-5-5) | There is one session_seen event from the bank's iOS app on a residential network in SK, and it raised a session_anomaly rule signal. I found no new device, hosting IP, failed-login or MFA bursts, credential changes or verified attack patterns. Because the evidence is a single weak signal, the takeover risk for this channel is low. |
| transaction | 15 | `new_payee` | ev-01653 | model (claude-opus-5-5) | There is one domestic payee add (SK) from the residential network through the iOS banking app. No transfer, limit change or confirmed attack pattern follows it. A new payee on its own is common, harmless activity, so the takeover risk for this channel is low. |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "session continued on a different device fingerprint; new payee added"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `cc45287d-3965-5d6b-a060-c3efcce6ef92` | 0.7628 | device signal of case-0044 at ev-00963 | listed only: not verified, so no effect on the score |
  | `bc1682cd-5ded-55a8-8546-8615b9eece86` | 0.7628 | device signal of case-0031 at ev-00640 | listed only: not verified, so no effect on the score |
  | `3e901f7f-28e0-5e39-a4ac-9a86d74c5af2` | 0.7379 | login signal of case-0067 at ev-01574 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "session continued on a different device fingerprint; new payee added"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.4506 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.3718 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.3471 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `9b4d7f73-41b0-5e68-9b73-3009a45f5c4c`: transaction signal (signals datapack)

**Decision**

- Score 30 (cutoff 89), action **allow**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: none), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: device risk 18: session continued on a different device fingerprint; transaction risk 15: new payee added.
- Evidence: ev-01649, ev-01653.

**Meko decision trace (FakeMeko)**

- Conversation turn: `80352f7c61b3a4c1dcba10c46ffb8038`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 2: ev-01654 at 2026-11-25 11:04:11 UTC, score 46, allow

Event: transaction, limit_change EUR 2,000.00. Signals it raised: `limit_change`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 18 | `session_anomaly` | ev-01649 | model (claude-opus-5-5) | There is one session_seen event from the bank's iOS app on a residential network in SK, and it raised a session_anomaly rule signal. I found no new device, hosting IP, failed-login or MFA bursts, credential changes or verified attack patterns. Because the evidence is a single weak signal, the takeover risk for this channel is low. |
| transaction | 35 | `new_payee`, `limit_change` | ev-01653, ev-01654 | model (claude-opus-5-5) | A new domestic SK payee was added. About 4.5 minutes later the limit was changed to EUR 2000. In account takeovers, adding a payee and then raising a limit is a common setup step before moving money out, so this sequence is a moderate concern. Several things lower the risk. Both events came from a residential IP in SK through the normal iOS banking app. No transfer was made, no attack pattern was verified, and this channel shows no device, login or credential anomalies. The risk is moderate and depends on what the other channels show. |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "session continued on a different device fingerprint; new payee added; transfer limit changed"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `cc45287d-3965-5d6b-a060-c3efcce6ef92` | 0.6690 | device signal of case-0044 at ev-00963 | listed only: not verified, so no effect on the score |
  | `bc1682cd-5ded-55a8-8546-8615b9eece86` | 0.6690 | device signal of case-0031 at ev-00640 | listed only: not verified, so no effect on the score |
  | `3e901f7f-28e0-5e39-a4ac-9a86d74c5af2` | 0.6472 | login signal of case-0067 at ev-01574 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "session continued on a different device fingerprint; new payee added; transfer limit changed"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.4391 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.3494 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.3309 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `bf6eac6b-d63e-5423-8fc7-84c78a0aa10a`: transaction signal (signals datapack)

**Decision**

- Score 46 (cutoff 89), action **allow**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: transaction), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: device risk 18: session continued on a different device fingerprint; transaction risk 35: new payee added; transfer limit changed.
- Evidence: ev-01649, ev-01653, ev-01654.

**Meko decision trace (FakeMeko)**

- Conversation turn: `8543e2175de05ef33a2df80c7165ab6d`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 3: ev-01655 at 2026-11-25 11:13:55 UTC, score 67, step-up

Event: transaction, instant_transfer EUR 1,740.99 to py-84f4e73010d5. Signals it raised: `large_transfer_new_payee`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 18 | `session_anomaly` | ev-01649 | model (claude-opus-5-5) | There is one session_seen event from the bank's iOS app on a residential network in SK, and it raised a session_anomaly rule signal. I found no new device, hosting IP, failed-login or MFA bursts, credential changes or verified attack patterns. Because the evidence is a single weak signal, the takeover risk for this channel is low. |
| transaction | 60 | `new_payee`, `limit_change`, `large_transfer_new_payee` | ev-01653, ev-01654, ev-01655 | model (claude-opus-5-5) | These three events, about 14 minutes apart, match the usual cash-out sequence. A new payee was added (ev-01653). The limit was raised to 2000 EUR (ev-01654). An instant transfer of 1740.99 EUR followed, just under the new limit (ev-01655). Against takeover: a residential IP in the home country (SK), the bank's iOS app, and no confirmed attack pattern. The transfer's payload says payee_is_new=false, though the rule flagged a large transfer to a new payee. Overall risk is moderate to high, and checks on the other channels would help. |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "session continued on a different device fingerprint; new payee added; large transfer to a recently added payee; transfer limit changed"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `c683ff37-a339-55fc-aee4-c78d5477b085` | 0.8248 | transaction signal of case-0028 at ev-00623 | listed only: not verified, so no effect on the score |
  | `b06d4b56-169a-546a-a843-cf6bf6e121ed` | 0.8248 | transaction signal of case-0022 at ev-00554 | listed only: not verified, so no effect on the score |
  | `68654599-6c4c-5683-98b8-2f393c24f602` | 0.8248 | transaction signal of case-0019 at ev-00476 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "session continued on a different device fingerprint; new payee added; large transfer to a recently added payee; transfer limit changed"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.6184 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.4444 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.4420 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `2d755196-62f1-5db2-944b-ee3ce3ccace2`: transaction signal (signals datapack)

**Decision**

- Score 67 (cutoff 89), action **step-up**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: transaction), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: device risk 18: session continued on a different device fingerprint; transaction risk 60: new payee added; large transfer to a recently added payee; transfer limit changed.
- Evidence: ev-01649, ev-01653, ev-01654, ev-01655.

**Meko decision trace (FakeMeko)**

- Conversation turn: `35aeb81ff3384de4e571c091ae1406d8`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

#### Update 4: ev-01656 at 2026-11-25 11:17:40 UTC, score 68, step-up

Event: transaction, instant_transfer EUR 2,000.00 to py-84f4e73010d5. Signals it raised: `large_transfer_new_payee`.

**Channel agents' observations**

| Channel | Risk | Signals | Evidence | Source | Rationale |
|---|---:|---|---|---|---|
| login | 0 | none | - | rules | no signals |
| device | 18 | `session_anomaly` | ev-01649 | model (claude-opus-5-5) | There is one session_seen event from the bank's iOS app on a residential network in SK, and it raised a session_anomaly rule signal. I found no new device, hosting IP, failed-login or MFA bursts, credential changes or verified attack patterns. Because the evidence is a single weak signal, the takeover risk for this channel is low. |
| transaction | 62 | `new_payee`, `limit_change`, `large_transfer_new_payee` | ev-01653, ev-01654, ev-01655, ev-01656 | model (claude-opus-5-5) | In about 18 minutes: new payee (ev-01653), limit raised to 2000 EUR (ev-01654), then instant transfers of 1740.99 and 2000 EUR (ev-01655, ev-01656), the second equal to the new limit. Rules flagged both as large_transfer_new_payee, though the payload shows payee_is_new=false. This is a common cash-out pattern after a takeover. Lowering the risk: all events came from a residential SK network via the bank's iOS app, nothing foreign or hosted, and code verified no pattern. Elevated but not certain without other channels. |
| support | 0 | none | - | rules | no signals |

**Exact entity links** (exact joins: SQL on the event store with `--store postgres`, the same answers from dictionaries in process; never Meko)

- none at this update

**Meko reads (FakeMeko)**

- `memory_search` in the signals datapack, query: "session continued on a different device fingerprint; new payee added; large transfer to a recently added payee; transfer limit changed"

  | Memory id | Search score | Written as | Verification |
  |---|---:|---|---|
  | `c683ff37-a339-55fc-aee4-c78d5477b085` | 0.8248 | transaction signal of case-0028 at ev-00623 | listed only: not verified, so no effect on the score |
  | `b06d4b56-169a-546a-a843-cf6bf6e121ed` | 0.8248 | transaction signal of case-0022 at ev-00554 | listed only: not verified, so no effect on the score |

- `context_search` in the patterns datapack, query: "session continued on a different device fingerprint; new payee added; large transfer to a recently added payee; transfer limit changed"

  | Memory id | Search score | Pattern | Verification |
  |---|---:|---|---|
  | `34aa893d-23cf-58b8-a98e-fd3fdd246901` | 0.6184 | pattern-1 (from confirmed-1) | rejected: the case does not follow the pattern's ordered steps |
  | `5f52265d-9586-5c7a-8076-bbba1c996fed` | 0.4444 | pattern-3 (from confirmed-3) | rejected: the case does not follow the pattern's ordered steps |
  | `526b025e-0a40-5a0d-8d49-c4e9d7e4670a` | 0.4420 | pattern-2 (from confirmed-2) | rejected: the case does not follow the pattern's ordered steps |

  Search scores are recorded only: verification by code decides, never a score.

**Memories written**

- `1bc81fc3-fc80-53ae-93c7-9a85e2b01b1c`: transaction signal (signals datapack)

**Decision**

- Score 68 (cutoff 89), action **step-up**.
- Guard: no block: no verified confirmed-pattern match and fewer than two independent channels with risk >= 30 (independent: transaction), so a score at or above the cutoff is a hold.
- Confirmed patterns counted: none.
- Reasoning: device risk 18: session continued on a different device fingerprint; transaction risk 62: new payee added; large transfer to a recently added payee; transfer limit changed.
- Evidence: ev-01649, ev-01653, ev-01654, ev-01655, ev-01656.

**Meko decision trace (FakeMeko)**

- Conversation turn: `8c0abba23d76b92999593245124e90ee`.
- Case file: none (this run stored no case file; the Meko trace extras are off).

### Evaluator's view (ground truth, never seen by the detector)

Why this case: A miss: W3-01 is the first wave-3 campaign (a new playbook on new infrastructure), by campaign id, that this arm flagged neither before nor at its harm and that has an event at which it searched FakeMeko (the first is ev-01653, whose case is shown).

| Event | Label |
|---|---|
| ev-01649 | attack: W3-01 event 1 of 5, wave 3, stolen-cookie replay |
| ev-01653 | attack: W3-01 event 2 of 5, wave 3, stolen-cookie replay |
| ev-01654 | attack: W3-01 event 3 of 5, wave 3, stolen-cookie replay |
| ev-01655 | attack: W3-01 event 4 of 5, wave 3, stolen-cookie replay, the harm (completion event) |
| ev-01656 | attack: W3-01 event 5 of 5, wave 3, stolen-cookie replay |

- W3-01: wave 3, stolen-cookie replay, crew nova, on C0054; harm at ev-01655 (cash-out). This arm: missed.
- Without memory (`seed-3-memory-off-model-20261217T101238Z-7a6f42`): never flagged, missed.
- Up to its harm the campaign's highest score was 67 (cutoff 89), at ev-01655: step-up. No event after the harm was flagged either.
- Confirmed patterns the run had learned before the case: pattern-1 (W1-02, phishing proxy, crew static), pattern-2 (W1-05, help-desk reset, crew harbor), pattern-3 (W1-03, SIM swap, crew harbor).
- Exact identifiers: the campaign shares no device, payee, caller number or hosting IP with those confirmed campaigns, so no indicator could match.
- Recall over the case's 4 updates: FakeMeko (Meko's stand-in) returned 12 pattern candidates, and verification accepted none (a match needs at least 4 of a pattern's steps, in order and over 3 channels; at the last update this case had signals in 2: device, transaction). Updates at which a confirmed pattern counted: 0; at which another account's case corroborated this one: 0.

## Where these walkthroughs come from

Generated by `rta walkthrough` from the run outputs `seed-3-memory-patterns-model-20261217T102407Z-17a803`, `seed-3-memory-off-model-20261217T101238Z-7a6f42`, `seed-3-memory-patterns-model-poisoning-governed-20261217T103000Z-795924`, `seed-3-memory-patterns-model-poisoning-naive-20261217T103610Z-c79857`. Walkthrough 4 also shows events from the first day of wave 3 on, which the tuning freeze record unlocks for this reported world. In the others wave 3 is held out: no event from its first day on is shown.

| Run | Arm | Agents | Memory | Poisoning | Cutoff | Events decided | Degraded gateways |
|---|---|---|---|---|---:|---:|---|
| `seed-3-memory-patterns-model-20261217T102407Z-17a803` | C | model | patterns | none | 89 | 2092 | none |
| `seed-3-memory-off-model-20261217T101238Z-7a6f42` | A | model | off | none | 88 | 2092 | none |
| `seed-3-memory-patterns-model-poisoning-governed-20261217T103000Z-795924` | D | model | patterns | governed | 89 | 2092 and 6 injected contacts | none |
| `seed-3-memory-patterns-model-poisoning-naive-20261217T103610Z-c79857` | D-naive | model | patterns | naive | 89 | 2092 and 6 injected contacts | none |

The world given to the command was checked against each run: the same generator version; one decision for each of its events, with the same id, time and account, in the same order; and, at every shown case update, the model was asked about a channel exactly when this world's events raise a signal in it.

_Generator world-v1.1; tuning freeze commit bebcd298d20bcd1dcb9b6a0eddf343397ceef897; model claude-opus-5-5; CLI 2.1.346; N_live 0; τ B0 72, A 88, B 88, C 89, D 89, D-naive 89._

<!-- End of the generated walkthroughs. -->

# How this page was made

The text between the markers in this file is generated by `rta walkthrough` and is not edited.

## The chosen example

It is the first of the three walkthroughs that these commands write to `data/generated/walkthroughs/`. They
take seconds and need no key, no model and no Meko:

```
uv run rta demo --prepare-only --seed 105
uv run rta walkthrough data/generated/demo/demo-seed-105-memory-patterns-rules data/generated/demo/demo-seed-105-memory-off-rules
```

Only its title is written by hand. A test replays the world and compares every line.

## How the study's four cases were chosen

The evaluation protocol does not say which reported world the walkthroughs come from. This rule
was committed on its own (`4c2f3b3`), before any walkthrough of a reported run was generated and
before any decision, trace, event or label of a reported world was read for this page.

1. **The world** is the first reported world in seed order (3, 4, ... 22) for which
   `rta walkthrough --pick showcase`, given that world's saved runs of arms C, A, D and D-naive,
   picks all three kinds of case: a returning campaign caught earlier thanks to a confirmed attack,
   recalled by its steps or remembered by an exact identifier (compared with arm A, which has no
   memory), a genuine customer flagged or stepped up, and a poisoning attempt under arm D's
   governance. A failed run is represented by its one repeat, as in the evaluation.
2. **The three cases** are the ones the tool picks in that world. Its rules are in
   [`docs/walkthroughs.md`](walkthroughs.md), "Which cases". They were written on 14 Dec 2026,
   before the tuning freeze and before any reported world existed, and the way they pick has not
   changed since.
3. **One miss**, because memory did not help on new attacks: in the same world, the first wave-3
   campaign, in the order of the campaign ids, that arm C flagged neither before nor at its harm
   and that has at least one event at which arm C searched Meko. The case shown is the case of the
   first such event. If the world has no such campaign, the page says so and shows none.
4. The cases are published whatever they show. None is replaced for being long, unclear or
   unflattering.

What was already known when this rule was fixed: the published results
([`docs/results.md`](results.md)), which include the primary test's per-world differences, and the
run settings in the summary file of one run (arm C, world 3), which holds no outcome.

**What the rule gave:** world 3, the first one, meets it, so no other world was built or looked at.
All four cases below are the rule's own picks.

## How the text of the four was made

A reported run saves its decisions and traces but not its world, so the world was rebuilt from its
seed, for rendering only. No arm was run again, and no model and no Meko was called.

```
RUNS=data/generated/reported     # the saved reported runs (docs/reported-runs.md)
WORLDS=$(mktemp -d)              # a scratch folder for the rebuilt world
uv run rta world generate --seeds 3 --out "$WORLDS"
uv run rta walkthrough \
  "$RUNS/seed-3-memory-patterns-model" \
  "$RUNS/seed-3-memory-off-model" \
  "$RUNS/seed-3-memory-patterns-model-poisoning-governed" \
  "$RUNS/seed-3-memory-patterns-model-poisoning-naive" \
  --world "$WORLDS/seed-3" --missed-wave-3 --out walkthroughs-seed-3.md
```

The saved runs are not in the repository (Git ignores `data/generated/`), so a reader can rebuild the
world but needs the runs to repeat the last step.

- **Is it the same world?** A run does not record a digest of its world, so the command compares what
  the run does record, and stops on any difference: the generator version, the 2,092 events (each
  one's id, time and account, in order), and where the model was asked about a channel, which
  depends on the signals the events raise. All four runs match at every update shown, wave 3 included
  in Walkthrough 4. The rebuilt `events.jsonl` has sha256
  `45f5921fa452aed43bea38360f1723aadccd3ee01ce0ac620513ff2fb4587e29`.
- **Wave 3.** The protocol holds wave 3 out until the tuning freeze and shows it afterwards for the
  unlocked reported worlds only. `rta walkthrough` still holds it out by default; `--missed-wave-3`
  shows one case, and refuses a tuning or development world
  ([`docs/walkthroughs.md`](walkthroughs.md)).
- **The tool was extended for this page** after the rule was committed: the table of runs and
  versions, the checks above and `--missed-wave-3`. The rules that pick the first three cases were
  not touched. After the first rendering, the check of the model's channels was added and a few lines
  were worded more clearly; the cases and the facts stayed the same.
- **One line was corrected on 22 Dec 2026.** The reason given for Walkthrough 1, and rule 1 above,
  said "thanks to a recalled confirmed pattern". The match behind it is an exact identifier, which code
  keeps outside Meko, not a recall. The command now says how the attack was matched. The text was
  generated again as above, and only that line changed; the rules that pick the cases did not.
- **The tables were added on 22 Dec 2026,** after a reader asked for a summary of each decision. The
  text was generated again as above, from the same saved runs and a rebuilt world with the same
  `events.jsonl`. The four "At a glance" tables and the sentence that announces them are new; every
  other line is the same, byte for byte (the text without them had sha256
  `82a9a7e4f0523207d1ab25c46c96316e64854d7ca0ebf17a2c18286a2b8c62d4`).
- **The stand-in was named on 22 Dec 2026,** after a reader found "Meko returned" in the text of runs
  that used FakeMeko. The text was generated again as above, from the same saved runs and a rebuilt world
  with the same `events.jsonl`. 41 lines that named Meko as the service of these runs changed: 40 now
  name FakeMeko and one says "memory reads and writes". Every other line is the same, byte for byte, also
  where it names a Meko feature (the text before had sha256
  `36d31c20da59d9c87c9a37977ec437f0f3bf45f49edcb75dfbdaa3860ae1a16c`).
- **World 3 is used again.** The live replication of arm C planned for January 2027 runs on worlds
  3-5. This page tells that run nothing: the model agents have no tools and never see labels, and the
  world generator is public.
- **The order was changed on 23 Dec 2026,** after a reader found the first trace only below pages of
  method. The command now writes the walkthroughs first and the runs, versions and checks after them. The
  text was generated again as above, from the same saved runs and a rebuilt world with the same
  `events.jsonl`. Those lines moved to the end under a heading of their own; every other line is the same,
  byte for byte (the text before had sha256
  `148c49a184567ac2dfc5d782bdb93d3622acf87bb651c77d3d26450e11f617df`).
- **Bytes.** The generated text has sha256
  `65fc6b70fddb82662234e5305f0dde45305b2bea02beaa1d6eda6fe0286a95c8`.
