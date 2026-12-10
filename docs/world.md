# The synthetic world

`rta world generate` builds a fictional EU neobank: 150 customers, four channels (login, device,
transaction, support) and 30 days, about 1,800 events per seed. All data is synthetic. Addresses
are in the IPv6 documentation range and AS numbers in the documentation ranges, so nothing points
at a real network. Every number is a design choice in [`rta/world/world.toml`](../rta/world/world.toml),
not a measured fact. The design follows the research spec in
[`ato_fraud_domain.md`](research/research_notes/Meko%20výskum%20Remember%20the%20Attacker/ato_fraud_domain.md), section 7.

About 14% of events belong to attacks. Sift measured 0.39% for fintech in 2025, so the world has
far more attacks than a real bank; that is on purpose, so there is something to measure.

## Files

| File | Who reads it | Content |
|---|---|---|
| `accounts.jsonl` | detectors | Day-0 snapshot: home country, second factor, registered phone and email (hashed), known devices, payees |
| `events.jsonl` | detectors | Time-ordered events with one envelope (`event_id`, `ts`, `channel`, `account_id`, `session_id`, `device_fp`, `ip`, `asn`, `asn_type`, `geo_*`, `ua_family`, `os`) and a channel payload |
| `labels.jsonl` | evaluation only | Per event: attack or not, campaign, playbook, wave, step, completion, ring, look-alike type |
| `campaigns.json` | evaluation only | Per campaign: victim, playbook, crew, completion event, analyst confirmation, indicators used and which were reused |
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
bombing needs push approval. Credential stuffing also adds about 120 failed logins on 40 other
accounts. Residential-proxy exits are fresh for each login and sit in the victim's own country
and ISP, as real residential proxies do, so an IP or ISP from one campaign says little about the
next. Stolen-cookie replay (A3) runs only through such proxies.

A campaign is **complete** at its first irreversible harm (spec section 7): a transfer of at
least €500 to one of the campaign's mule payees, or the lockout point where a credential
(password or second factor) has been changed and the victim has lost both recovery channels,
phone and email. A SIM swap therefore completes when the attacker changes the email, before any
money moves.

## Keeping the label out of the data

- Benign traffic has look-alike episodes on non-victims throughout all three waves: travel, new
  phone (sometimes with a new number), forgotten password, new payee with a large first
  transfer, salary bursts, genuine help-desk resets with chat follow-ups, push retries, VPN
  hops, new devices, genuine contact changes and browser fingerprint drift.
- Family members share a laptop, colleagues share an office NAT address, some customers use
  VPNs or run their own VPN on a rented server, and some raise their transfer limit.
- Genuine customers add new payees in ordinary sessions and usually pay them straight away. With
  the look-alike episodes, seeds 0 and 1 have 58 and 76 genuine new payees against 16 attack
  payees each.
- Support notes for benign and attack contacts come from one pool. A crew reuses a favourite
  script, which is a weak signal because benign callers draw from the same pool.
- Benign customers also log in from hosting providers, use Chrome on Linux, change their email
  in the app, enrol a phone through support, raise their limit to €15,000, add a payee after
  their browser fingerprint changes, resume sessions on devices added during the month, and
  sometimes retry a push approval five times before it goes through. The look-alike episodes
  guarantee each of these shapes rather than leaving them to chance.
- A test (`test_no_event_shape_reveals_the_label`) checks, pooled over seeds 0 and 1, that every
  shape an attack event has also occurs in benign traffic: every categorical payload field, and
  the joints of fields a detector sees on one event (channel and network type, authentication
  method with result and whether the device was known on day 0 or since, support medium with
  intent and caller number, the limit amount, and whether the session's fingerprint changed).
  Identifiers, hashes, free text and amounts are left out. There are two exceptions:
  - the bot user agent of the stuffing bots: real bots give themselves away like this too;
  - counts of push prompts and failed logins are one shape from five upwards. Genuine retries
    reach five or six prompts, push bombing sends 5-15. A longer burst is how push bombing is
    detected in practice, and the rules use five or more as a signal.
- Events follow their causes: nothing is moved or clamped to fit the 30 days, so a payee always
  comes before the transfer to it.

## Seeds

Seeds 0 and 1 are for tuning. The reported seeds 2-6 must not be generated, examined or used for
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
  false positive is a cohort customer with at least one flagged event. Flags on the ordinary
  activity of victims are reported separately.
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
| 1% | 6 → 10 | 3.7% | 25 → 99 | 0.9% |
| 2% | 10 → 11 | 4.5% | 67 → 108 | 2.9% |
| 4% | 12 → 12 | 9.0% | 90 → 113 | 4.3% |
| 5% (default) | 12 → 12 | 9.0% | 90 → 113 | 4.3% |
| 6% | 12 → 12 | 13.8% | 96 → 115 | 6.0% |
| 8% | 12 → 12 | 13.8% | 103 → 116 | 8.6% |
| 10% | 12 → 12 | 13.8% | 110 → 116 | 10.6% |

**The gate fails at the default budget of 5%, on both seed sets**, for two reasons:

1. **Budget.** The days before wave 2 have few false positives, so the threshold they give is
   coarse, and it does not hold on every seed over the whole month. At 5% (6 of 134 customers),
   seeds 0 and 1 have 14 and 10 false positives, and 8 of the 20 development seeds have 7-13.
   Pooled over the development seeds the calibration roughly holds (4.3%). The oracle never adds
   a false positive: both arms flag the same benign customers.
2. **Ceiling.** On seeds 0-1 the rules catch all 12 wave-2 campaigns at that threshold, so the
   oracle cannot add anything. On seeds 100-119 the rules catch 90 of 120 and the oracle 113,
   short of the 126 a 40% lift needs. The oracle can only help with campaigns that reuse
   infrastructure of a wave-1 campaign the analyst confirmed.

What the numbers do show: on the 20 development seeds, at a strict setting the oracle catches
four times as many wave-2 campaigns early (25 → 99 at 0.9% actual false positives). The rules
need an 11% calibration budget, where they actually flag 11.9% of the benign cohort, to catch
as many as the oracle does at 5% (4.3% actual). Remembering confirmed attackers catches the same
attacks with about a third of the false alarms. Earlier versions of this world passed the gate,
but partly through shortcuts that let a single event shape give away an attack. Those are fixed
(see above), and the gate result is reported as it is. The headline metric for the reported
seeds 2-6 will be fixed before the tuning freeze and before those seeds are generated.

The oracle adds nothing on wave 3 (fresh infrastructure), as expected: exact recall cannot
generalise. That gap is what behaviour-level recall in Meko is meant to close, and the wave-3
results of the real arms will show whether it does.
