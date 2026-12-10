# The synthetic world

`rta world generate` builds a fictional EU neobank: 150 customers, four channels (login, device,
transaction, support) and 30 days, about 1,900 events per seed. All data is synthetic. Addresses
are in the IPv6 documentation range and AS numbers in the documentation ranges, so nothing points
at a real network. Every number is a design choice in [`rta/world/world.toml`](../rta/world/world.toml),
not a measured fact. The design follows the research spec in
[`ato_fraud_domain.md`](research/research_notes/Meko%20výskum%20Remember%20the%20Attacker/ato_fraud_domain.md), section 7.

About 13% of events belong to attacks. Sift measured 0.39% for fintech in 2025, so the world has
far more attacks than a real bank; that is on purpose, so there is something to measure.

## Files

| File | Who reads it | Content |
|---|---|---|
| `accounts.jsonl` | detectors | Day-0 snapshot: home country, second factor, registered phone and email (hashed), known devices, payees |
| `events.jsonl` | detectors | Time-ordered events with one envelope (`event_id`, `ts`, `channel`, `account_id`, `session_id`, `device_fp`, `ip`, `asn`, `asn_type`, `geo_*`, `ua_family`, `os`) and a channel payload |
| `labels.jsonl` | evaluation only | Per event: attack or not, campaign, playbook, wave, step, completion, ring, look-alike type |
| `campaigns.json` | evaluation only | Per campaign: victim, playbook, crew, completion event, analyst confirmation, online-banking freeze, step-up factors the attacker holds (a phishing proxy holds SMS codes but not a push victim's approval), indicators used and which were reused |
| `manifest.json` | anyone | Seed, generator version, counts and SHA-256 of each file |

Event ids are assigned after sorting by time, so an id never reveals how an event was made.

## Attacks

Three crews run 16 campaigns in three waves.

| Wave | Days | Campaigns | Purpose |
|---|---|---|---|
| 1 | 3-10 | A1 stuffing (ring), A2 phishing proxy, A4 SIM swap, A5 help-desk reset (ring), A5 | Learning: the analyst confirms 3 of 5 |
| 2 | 12-20 | A5 (ring) ×2, A1 (ring), A4, A2, A5 | Repeat attackers: each piece of a crew's wave-1 infrastructure is reused with probability 0.5 |
| 3 | 22-28 | A3 stolen-cookie replay ×2, A6 push bombing, a slow A5 over five days, a reordered A2 | Held out: fresh infrastructure, no reuse |

The ring is one operation behind several campaigns. It cashes out through two mule accounts
(M1, M2) and enrols one Android phone. Every wave-2 ring campaign is linked to wave 1: it either
pays mule M1, which wave 1 used, or enrols the ring's phone. A test checks this.

Each playbook targets the customers it can work on: credential stuffing needs an older account
that still logs in with a password alone (8% of customers), a SIM swap needs SMS codes, push
bombing needs push approval. Each credential-stuffing campaign also adds 60 failed logins on 20 other
accounts (two such campaigns per seed). Residential-proxy exits are fresh for each login and sit in the victim's own country
and ISP, as real residential proxies do, so an IP or ISP from one campaign says little about the
next. Stolen-cookie replay (A3) runs only through such proxies.

A campaign is **complete** at its first irreversible harm (spec section 7): a transfer of at
least €500 to one of the campaign's mule payees, or the lockout point where a credential
(password or second factor) has been changed and the victim has lost both recovery channels,
phone and email. A SIM swap therefore completes when the attacker changes the email, before any
money moves.

## Keeping the label out of the data

- Benign traffic has look-alike episodes throughout all three waves: travel, new phone
  (sometimes with a new number), forgotten password, new payee with a large first transfer,
  salary bursts, genuine help-desk resets with chat follow-ups, push retries, VPN hops, new
  devices, genuine contact changes and browser fingerprint drift. Their customers are chosen
  before the attack plan, which then avoids them, so every campaign has one clear story. The
  genuine traffic of customers who are never victims does not depend on whom the attackers
  pick (a test changes the plan and checks that their events stay the same). A victim's own
  traffic does react to the attack: a stolen-cookie (A3) victim without an earlier session gets
  one ordinary login in the days before, and a victim whose phone number or password the
  attacker changed is locked out step by step (see below).
- After a SIM swap the SMS codes go to the attacker, so the victim's SMS logins fail (a
  password-only login on a trusted device, or a push approval, still works). After a password
  reset the old password fails for every fresh login and the victim's older sessions end, with
  what would have happened in them. After the first failure the victim calls support
  (from their own number, which is no longer the registered one). The call opens a fraud case,
  and the bank freezes online banking once its fraud team acts: after the call and after the
  attacker's last step (`online_banking_frozen_at` in `campaigns.json`; null when the call or
  the freeze would fall after the world's end). From then on no session activity follows on the
  account, the attacker's included, while card purchases go on.
- Family members share a laptop, colleagues share an office NAT address, some customers use
  VPNs or run their own VPN on a rented server, and some raise their transfer limit.
- Genuine customers add new payees in ordinary sessions and usually pay them straight away. With
  the look-alike episodes, seeds 0 and 1 have 82 and 63 genuine new payees against 16 attack
  payees each. Some recipients are shared: six (a letting agency, a school, a sports club, a
  utility) are paid by many customers, so a payee that another account added earlier is not
  attack infrastructure by itself. Some pay a new payee in two parts within the hour (a deposit, then the rest).
- Support notes for benign and attack contacts come from one pool. A crew reuses a favourite
  script, which is a weak signal because benign callers draw from the same pool.
- Benign customers also log in from hosting providers (one, every world, with Chrome on Linux
  behind their own VPN), use Chrome on Linux, change their email
  in the app, enrol a phone through support (also from family's wifi elsewhere in the country)
  and pay someone new right afterwards, add a payee minutes after changing their email or after
  a small online card purchase, raise their limit to €15,000, add a payee after
  their browser fingerprint changes (also in sessions days old), resume sessions minutes or days
  later (also on devices added during the month, sometimes adding a payee in the resumed
  session), log in from residential addresses the bank has not seen, in their own city or
  elsewhere in their country (5% of sessions: at family or friends, or on a new home
  connection, just like rented residential proxies), add a payee minutes after missed push
  approvals, sometimes retry a push approval five times before it goes through,
  mistype their password (6% of logins), and are sometimes active at night (4% of activity, plus
  a forgotten password and a push retry on a new phone between midnight and 5 a.m.). The
  look-alike episodes guarantee each of these shapes rather than leaving them to chance.
- A test (`test_no_event_shape_reveals_the_label`) checks, pooled over seeds 0 and 1, that every
  shape an attack event has also occurs in benign traffic: every categorical payload field, and
  the joints of fields a detector sees on one event (channel and network type, authentication
  method with result and whether the device was known on day 0 or since, support medium with
  intent and caller number, the limit amount, whether the session's fingerprint changed, how
  old a resumed session is, the time of day, the network type with how the change was made and
  whether the event is in the account's home country and home city (a hosting provider's city is
  left out, since it is wherever the data centre is), the browser or app and operating system
  per network type, and the login factor against the account's day-0 second factor). Pooled over the 20 development seeds 100-119
  the same check finds no attack-only shape either; single development seeds show occasional
  gaps in rare combinations, such as a phone change in a given time band.
  Identifiers, hashes, free text and amounts are left out. There are two exceptions:
  - the bot user agent of the stuffing bots: real bots give themselves away like this too;
  - counts of push prompts and failed logins are one shape from five upwards. Genuine retries
    reach five or six prompts, push bombing sends 5-15. A longer burst is how push bombing is
    detected in practice, and the rules use five or more as a signal.
- A second test (`test_attack_joins_have_genuine_counterparts`) checks simple joins across
  events that once matched attacks only: a residential address elsewhere in the home country, a
  payee added after a cookie resume on a device unknown on day 0, a fingerprint change in a
  session older than six hours, a payee added within an hour of a denied push on the same
  device (fourth review), and from the fifth review: a help-desk enrolment on a residential
  address elsewhere in the home country, a payee added within an hour of an enrolment on the
  same device, of an email change, or of an online card purchase under €5, and a second payment
  within an hour to a payee added in the same session; from the sixth review, a payee added
  after an online card purchase under €5 made while the payee's session was already open; and
  from the seventh, the same with the session opened on a device unknown on day 0, and an
  instant transfer on a residential address in a session opened on a hosting provider. Each also matches genuine activity, on
  seeds 0-1 and pooled over the development seeds 100-119.
- **Scope of these checks.** Every single-event shape and every join listed above must also
  occur in genuine traffic; a failure there is a bug. Longer sequences across events are where
  the signal of a real takeover lives, and there are endlessly many of them, so they are not
  all given genuine counterparts. A newly found sequence that matches attacks only goes into the
  list below: a detector may use it, and the results should be read with it in mind. Known
  attack-only sequences:
  - a phone change, then a password reset, then an email change on the same account (eighth
    review: 4 attack and 0 genuine sequences on seeds 0-1, 40 and 0 on seeds 100-119). This is
    the classic takeover that locks the owner out, and the rules score it on purpose.
- Every world also keeps these rules, checked on seeds 0-1 and, by `pytest -m sweep` (in CI too),
  on the 300 development seeds 100-399: every campaign finds a victim; a genuine fresh login uses
  the account's current second factor, or the password alone on a device the bank already
  trusts. Support enrolling a push app moves the customer to push from whatever they used before
  (a genuine counterpart of the help-desk takeover, which does the same), and while a lost phone
  is being replaced no push or passkey login succeeds; a genuine password reset ends the
  account's older sessions; no transfer exceeds the limit last set on the account; victims are
  locked out as described above; every world has an out-of-town help-desk enrolment.
- Events follow their causes: nothing is moved or clamped to fit the 30 days, so a payee always
  comes before the transfer to it. Phone and email changes start from the value the account has
  at that moment.
- Nothing before wave 2 depends on the plan of wave 2: each wave's victims, stuffing targets and
  start days come from its own random stream, and so does the choice of confirmed wave-1
  campaigns. The amount of credential-stuffing noise is fixed per A1 campaign, so it does not
  depend on how many A1 campaigns later waves run. A test removes each wave-2 campaign in turn
  and checks that every event, label and rule score before wave 2 stays the same (on seeds 0-1
  and development seed 121). A fixed number of customers whose second factor some playbook
  needs exclusively (password-only for stuffing, SMS for SIM swap, push for MFA fatigue;
  `attacks.victim_reserve`) are kept back from the look-alike episodes, so every development
  seed finds a victim for every campaign. The number is a setting, not a count of the planned
  campaigns, so it does not change when later waves change; the generator refuses a reserve
  smaller than the campaigns need. A look-alike episode takes a reserved customer only when no
  other one is free, and a campaign that can target several second-factor kinds leaves reserved
  customers alone while it has a choice. The config check refuses overlapping or out-of-order
  waves, a wave too short for the five-day slow help-desk campaign or for A3 (which starts on its
  wave's second day), and a completion threshold above the lowest transfer limit (every transfer
  stays within the limit last set, so such a cash-out could never complete).

## Seeds

Seeds 0 and 1 are for tuning. The reported seeds 2-21 (see the
evaluation protocol, PR #13) must not be generated, examined or used for
tuning before the tuning freeze commit, so the generator refuses them. Other seeds, such as
100-119, may be used to check the generator itself. The same seed gives byte-identical files on
Windows and Linux: the generator avoids floating-point library functions whose last bits differ
between platforms, and CI pins the output digests of seeds 0 and 1 on both systems.

## Oracle check

`rta world oracle` is the test gate of build sub-problem 2: does the world give memory something
to find? Two detectors read the same events:

- **rules**: account-local rules with fixed weights and no memory of earlier campaigns;
- **oracle**: the same rules, plus exact knowledge of the payees, devices, IPs and caller numbers
  of the wave-1 campaigns the analyst confirmed, from the moment each confirmation lands.

The oracle reads ground truth, so it shows what remembering confirmed attackers *can* add, not
what a detector achieves.

- **Benign cohort**: every customer who is never a campaign victim (134 of 150 per seed). A
  false positive is a cohort customer with at least one flag on their own, genuine activity; a
  flag on a credential-stuffing attempt against them is a correct flag, not a false one. Flags
  on the ordinary activity of victims are reported separately.
- **Threshold**: one for both arms, calibrated without looking ahead. It is the lowest at which
  the rules flag at most the false-positive budget during the days before wave 2, with the budget
  scaled to the length of that slice. Calibration uses only what is known by then: customers
  attacked before wave 2 are left out, and whom later campaigns target changes nothing.
- **Gate**: the oracle must catch at least 40% more wave-2 campaigns before completion (at least
  one more), and on every seed *both* arms must stay within the budget over the whole 30 days.
  An oracle that buys catches with false alarms fails.

Wave-2 campaigns caught before completion (world-v0, threshold calibrated at each budget), and
the share of the benign cohort the rules actually flag over the whole month at that setting. The
oracle flags the same benign customers in every row.

| Calibration budget | Seeds 0-1 (12 campaigns): rules → oracle | actual FP | Seeds 100-119 (120 campaigns): rules → oracle | actual FP |
|---|---|---|---|---|
| 1% | 0 → 11 | 0.4% | 7 → 95 | 0.4% |
| 2% | 4 → 12 | 1.9% | 21 → 96 | 1.3% |
| 4% | 9 → 12 | 5.2% | 52 → 104 | 3.1% |
| 5% (default) | 9 → 12 | 5.2% | 52 → 104 | 3.1% |
| 6% | 9 → 12 | 6.7% | 76 → 108 | 5.4% |
| 8% | 9 → 12 | 9.0% | 89 → 110 | 6.7% |
| 10% | 10 → 12 | 10.1% | 101 → 111 | 9.4% |

At the default budget of 5% **the gate fails on both seed sets**, each time narrowly:

1. **Seeds 0-1: one campaign short and over budget by one customer.** The rules catch 9
   wave-2 campaigns early and the oracle all 12; a 40% lift needs 13. Both seeds have 7 false
   positives where 6 are allowed. Twelve campaigns is a small sample: earlier versions of this
   world passed or failed this set by one campaign either way.
2. **Seeds 100-119: over budget on some seeds.** The lift is there (52 → 104, 73 needed), but
   the days before wave 2 have few false positives, so the threshold they give is coarse and does
   not hold the budget on every seed: 4 of the 20 seeds have 7-9 false positives where 6 are
   allowed. Pooled, the rules flag 3.1% of the benign cohort.

The oracle never adds a false positive: both arms flag the same benign customers. It can only
help with campaigns that reuse infrastructure of a wave-1 campaign the analyst confirmed. The
zero is partly a property of this world, not only of exact recall: genuine customers share
recipients with each other, but never with attackers, so no genuine customer ever touches a
mule account, attacker device or attacker caller number the oracle remembers. Real banks see
such collisions (a mule account that also receives genuine payments, a shared VPN exit), so
the real arms' false positives from memory have to be measured, not assumed to be zero.

What the numbers do show: at a strict setting the oracle catches most wave-2 campaigns early
while the rules catch few (0 → 11 on seeds 0-1 at 0.4% actual false positives; 7 → 95 on seeds
100-119 at 0.4%). To catch at least as many wave-2 campaigns early as the oracle does at 5%, the
rules need an 11% calibration budget on the development seeds (107 against 104, at 10.6% actual
false positives against 3.1%) and 16% on seeds 0-1 (12 against 12, at 16.8% against 5.2%). This
matches the counts, not the campaigns: on the development seeds the two sets share 96 of the
oracle's 104 campaigns, on seeds 0-1 all 12. Remembering confirmed
attackers catches about as many campaigns, mostly the same ones, with about a third of the
false alarms. Earlier versions of this world gave other numbers, partly through shortcuts that
let a single event shape give away an attack. Those are fixed (see above), and the gate result is
reported as it is. The headline metric for the reported seeds 2-21 is fixed in the
evaluation protocol (PR #13), before the tuning freeze and before those seeds
are generated.

The oracle adds nothing on wave 3 (fresh infrastructure), as expected: exact recall cannot
generalise. That gap is what behaviour-level recall in Meko is meant to close, and the wave-3
results of the real arms will show whether it does.
