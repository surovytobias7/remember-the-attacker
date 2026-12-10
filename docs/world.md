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
| 2 | 12-20 | A5 (ring) ×2, A1 (ring), A4, A2, A5 | Repeat attackers: each piece of a crew's wave-1 infrastructure is reused with probability 0.5; ring campaigns always pay the ring's two mule accounts |
| 3 | 22-28 | A3 stolen-cookie replay ×2, A6 push bombing, a slow A5 over five days, a reordered A2 | Held out: fresh infrastructure, no reuse |

Credential stuffing adds about 120 failed logins on 40 other accounts. Residential-proxy exits
are fresh for each login and sit in the victim's own country and ISP, as real residential
proxies do, so an IP or ISP from one campaign says little about the next.

A campaign is **complete** at its first irreversible harm: a transfer of at least €500 to an
attacker payee, or the lockout point where both a credential (password or second factor) and a
contact detail (phone or email) have been changed. A SIM swap therefore completes at the
password reset, before any money moves.

## Keeping the label out of the data

- Benign traffic has look-alike episodes on non-victims throughout all three waves: travel, new
  phone (sometimes with a new number), forgotten password, new payee with a large first
  transfer, salary bursts, genuine help-desk resets with chat follow-ups, push retries, VPN
  hops, new devices, genuine contact changes and browser fingerprint drift.
- Family members share a laptop, colleagues share an office NAT address, some customers use
  VPNs or run their own VPN on a rented server, and some raise their transfer limit.
- Support notes for benign and attack contacts come from one pool. A crew reuses a favourite
  script, which is a weak signal because benign callers draw from the same pool.
- A test (`test_no_event_shape_reveals_the_label`) checks that every event shape an attack uses
  also occurs in benign traffic. The only exception is the `HeadlessChrome` user agent of the
  stuffing bots: real bots give themselves away like this too.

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

Both use the same threshold: the lowest at which the rules raise a false flag on at most a given
share of customers (the false-positive budget). The oracle reads ground truth, so it shows what
remembering confirmed attackers *can* add, not what a detector achieves.

Wave-2 campaigns caught before completion (world-v0):

| False-positive budget | Seeds 0-1 (12 campaigns): rules → oracle | Seeds 100-119 (120 campaigns): rules → oracle |
|---|---|---|
| 1% | 0 → 6 | 0 → 77 |
| 3% | 0 → 6 | 9 → 78 |
| 5% | 6 → 8 | 36 → 80 |
| 8% | 7 → 9 | 80 → 98 |
| 10% | 11 → 11 | 102 → 110 |

The gate asks for at least 40% more campaigns caught early. With the default budget of 5%, it
**fails narrowly on the tuning seeds 0-1** (6 → 8, 9 needed), because 12 campaigns is a small
sample. It **passes on the 20 development seeds** (36 → 80). At a budget of 3% or less it passes
on both. At 5%, rules alone need an 8-10% budget to catch as many wave-2 campaigns early as the
oracle does. Remembering confirmed attackers catches the same attacks with about half the false
alarms.

The oracle adds nothing on wave 3 (fresh infrastructure), as expected: exact recall cannot
generalise. That gap is what behaviour-level recall in Meko is meant to close, and the wave-3
results of the real arms will show whether it does.
