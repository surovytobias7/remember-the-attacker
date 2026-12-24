# The synthetic world

`rta world generate` builds a fictional EU neobank: 150 customers, four channels (login, device,
transaction, support) and 30 days, about 2,000 events per seed. All data is synthetic. Addresses
are in the IPv6 documentation range and AS numbers in the documentation ranges, so nothing points
at a real network. Every number is a design choice in [`rta/world/world.toml`](../rta/world/world.toml),
not a measured fact. The design follows the research spec in
[`ato_fraud_domain.md`](research/research_notes/Meko%20výskum%20Remember%20the%20Attacker/ato_fraud_domain.md), section 7.

About 11% of events belong to attacks (474 of 4,287 on seeds 0-1, 4,803 of 42,076 on the
development seeds 100-119; 10.7-11.8% per seed). Sift measured 0.39% for fintech in 2025, so the
world has far more attacks than a real bank; that is on purpose, so there is something to measure.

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
(M1, M2) and works from one Android phone (device FP-X). A ring help-desk campaign enrols FP-X
when it reuses it, otherwise a fresh phone. Every wave-2 ring campaign is linked to wave 1: it
either pays mule M1, which wave 1 used, or uses the ring's phone, with or without an enrolment.
A test checks this. Only a stress variant can break this link (the generator's `ring_link_prob`,
1 here; see [`docs/stress-worlds.md`](stress-worlds.md), "Breaking the ring's link").

Each playbook targets the customers it can work on: credential stuffing needs an older account
that still logs in with a password alone (8% of customers), a SIM swap needs SMS codes, push
bombing needs push approval. The stuffing bots try the victim's password a few times; once it
works, the attacker comes back by hand one to five hours later. Each credential-stuffing campaign
also adds 60 failed logins on 20 other accounts (two such campaigns per seed). The slow help-desk
campaign takes one step a day, in working hours. Residential-proxy exits sit in the victim's own country
and ISP, as real residential proxies do. Each campaign draws its own (each failed attempt of the
stuffing bots draws a new one; a campaign's hand-made session keeps one exit throughout), and an
exit is never carried over to another campaign, so an IP or ISP from one campaign says little about the next. Stolen-cookie replay (A3) runs only through such proxies.

A campaign is **complete** at its first irreversible harm (spec section 7): a transfer of at
least €500 to one of the campaign's mule payees, or the lockout point where a credential
(password or second factor) has been changed and the victim has lost both recovery channels,
phone and email. A SIM swap therefore completes when the attacker changes the email, before any
money moves. A cash-out is never smaller than the completion threshold, so a campaign that cashes
out completes at any threshold the config accepts (up to the lowest transfer limit, €2,000; a test
generates worlds at that bound).

## Keeping the label out of the data

- Benign traffic has look-alike episodes throughout all three waves: travel, new phone
  (sometimes with a new number), forgotten password, new payee with a large first transfer,
  salary bursts, genuine help-desk resets with chat follow-ups, push retries, VPN hops, new
  devices, genuine contact changes, browser fingerprint drift, and (shared episodes, below) a
  relative calling for two parents, a household's shared new laptop and flatmates paying one new
  recipient. Their customers are chosen
  before the attack plan, which then avoids them, so every campaign has one clear story. The
  genuine traffic of customers who are never victims does not depend on whom the attackers
  pick (a test changes the plan and checks that their events stay the same). A victim's own
  traffic does react to the attack: a stolen-cookie (A3) victim without an earlier session gets
  one ordinary login in the days before, and a victim whose phone number or password the
  attacker changed is locked out step by step (see below).
- After a SIM swap the SMS codes go to the attacker, so the victim's SMS logins fail (a
  password-only login on a trusted device, or a push approval, still works). After support enrols
  the attacker's push app (A5), every login of the victim that needs a second factor asks for a push
  on the attacker's phone and fails (a password-only login on a trusted device still works). After a
  password reset the old password fails for every fresh login and the victim's older sessions end,
  with what would have happened in them. After the first failure the victim calls support (from
  their own number, which is no longer the registered one if the attacker changed it). The call
  opens a fraud case, and the bank freezes online banking once its fraud team acts: after the call
  and after the attacker's last step (`online_banking_frozen_at` in `campaigns.json`; null when the
  call or the freeze would fall after the world's end). From then on no session activity follows on
  the account, the attacker's included, while card purchases go on.
- Family members share a laptop, colleagues share an office NAT address, some customers use
  VPNs or run their own VPN on a rented server, and some raise their transfer limit.
- **Genuine customers share what crews reuse across victims** (shared look-alike episodes, added
  so that a join across accounts is not attack infrastructure by itself). Crews reuse one caller
  number, one phone and their mule payees, so a detector can ask "did this number already call
  about another account?", "did another account already use this device?" or "did another account
  already add this payee?". Before these episodes, genuine traffic gave such a join almost never
  for a caller number and rarely for a payee, so the join alone found the ring. Each world now has
  three episodes of each kind, two customers each, chosen after the single-customer episodes from
  random streams of their own. Those episodes and the routine traffic built before them keep
  their random draws (times, amounts, choices). Ids come from one shared stream, so later ids can
  change; the pass that makes some payments larger walks every payment, the episodes' too, so it
  can redraw a few routine amounts built after them (three on seed 0); and whom the attackers
  pick changes, since they avoid these customers too:
  - `relative_calls`: a relative who is not a customer calls support for two parents (elderly
    customers first, in one country), days apart, from one number: a second-factor reset or a
    lost phone, with what follows (a new phone enrolled, a login on it, sometimes someone new
    paid). In the first two episodes the relative bought one phone for both parents (an Android
    phone running the app in the first) and support resets each parent's second factor onto it.
    The help desk hears one unregistered number about two accounts, with a sensitive intent, as
    with a social engineer, and one phone the bank did not know enrols on two accounts, as a
    crew's phone does.
  - `household_device`: a household's new laptop (a family pair first). One partner sets it up;
    one to five days later the other signs in to their own account on it and pays someone new
    (always in the first three episodes). The second laptop runs Edge, at relatives' in another city, where the
    bank checks the browser session and the partner raises the transfer limit; the third runs
    Safari and the partner raises the limit too. Before, no genuine limit change ran on Edge or
    Safari and no genuine browser session was checked at a residential address away from home,
    which a replayed cookie of an Edge user gave away once victims changed.
  - `shared_new_payee`: flatmates (students first, in one city) add the same new recipient
    within days and each pays it a sum drawn like a cash-out; in the first episode the second
    pays instantly from a laptop bought this month.

  `test_cross_account_joins_have_genuine_counterparts` checks, pooled over seeds 0-1 and
  100-119, that every form of the three joins an attack matches (by intent, by the bank's app or
  a browser and by event, by transfer kind) also matches genuine events. Two smaller changes came
  with them, for the label checks below: a routine login on a phone or laptop bought this month
  is sometimes preceded by a mistyped password (`typo_share`, from its own random stream), and
  the fourth `device_upgrade` (a new laptop behind the customer's own VPN, with SMS codes)
  mistypes the password once on it. Before, a first login on a device the account did not know with one
  failed password in the hour before was attack-only on development seeds 104 and 107: there the
  attacker's login followed a failed one of the victim, locked out by the attacker's reset.
- Genuine customers add new payees in ordinary sessions and usually pay them straight away. With
  the look-alike episodes, seeds 0 and 1 have 113 and 97 genuine new payees against 16 attack
  payees each. Some recipients are shared: six (a letting agency, a school, a sports club, a
  utility) are paid by many customers, so a payee that another account added earlier is not
  attack infrastructure by itself. Some pay a new payee in two parts within the hour (a deposit, then the rest).
- Support notes for benign and attack contacts come from one pool. A crew reuses a favourite
  script, which is a weak signal because benign callers draw from the same pool. Notes agree
  with `kba_passed` (`world-v1.1`): "Passed the security questions" stays only on a phone call
  that passed them (chats and emails ask none), and "Agent verifies identity" is dropped from a
  phone call that failed them. Before, on seeds 0-1 and 100-399, 807 contacts said the questions
  were passed (777 chats, 25 emails, 5 failed calls) and 42 failed calls said the agent verified
  the caller's identity. Only the text changed, with no random draw: the oracle and the detector
  never read support notes, so every number measured at `world-v1` holds.
- Four customers per world run their own VPN on a rented server (two with SMS codes, two with
  push; the server sometimes sits in their own country), so they log in from hosting providers
  like phishing proxies do. Each sets up a new laptop through it, with Chrome on Linux or Chrome
  on Windows (the browsers of the two phishing kits), and goes on minutes later once the VPN
  drops, from home or from family's internet in another city, where they raise their limit or
  pay someone new.
- Benign customers also use Chrome on Linux, change their email in the app (also on a phone
  bought this month, on mobile data, in town or in another city), enrol a phone through support
  (help-desk resets on mobile data, at home, at family or friends in town and in another city;
  each aims at a different second factor, but when no customer with that factor is free it takes
  another customer, so a world can have two of one factor and none of another: development seed
  121 has none on a password-only account) and pay someone new right afterwards, add a payee minutes
  after changing their email or after a small online card purchase, raise their limit to
  €15,000, add a payee after their browser fingerprint changes (also in sessions days old),
  resume sessions minutes or days later (also on devices added during the month, sometimes
  adding a payee or raising the limit in the resumed session; half of the browser sessions and a
  fifth of the app sessions resumed an hour or more later come back on an updated browser or
  app, with a new fingerprint), log in from residential addresses the bank has not seen, in their
  own city or elsewhere in their country (5% of sessions: at family or friends, or on a new home
  connection, just like rented residential proxies), add a payee minutes after missed push
  approvals, sometimes retry a push approval six to eight times before it goes through (twice a
  world, on family's or friends' internet, once at night), mistype their password (6% of
  logins), and are sometimes active at night (4% of activity, plus a forgotten password, a push
  retry and sometimes a new laptop between midnight and 5 a.m.). The look-alike episodes
  guarantee each of these shapes rather than leaving them to chance.
- Amounts are drawn continuously, so genuine transfers reach every amount between their smallest
  and largest (eleventh review: they skipped €4,356-4,950, where cash-outs fall).
- **Cash-out sums and genuine payments to someone new share one sampler** (thirteenth review:
  pooled over seeds 0-1 and 100-159, an instant transfer of €2,900-2,999.99 from a device and to a
  payee both missing on day 0 was 40 attack events in 40 campaigns and no genuine one, and one of
  €4,500-4,599.99 34 and none). `cash_out_sum` in `rta/world/generator.py` draws a sum evenly
  between €900 and €4,900, to the cent and never below the completion threshold. Attackers draw
  every cash-out with it (in every playbook, instant or SEPA; there is no rounding and no "just
  below a limit" step), and genuine customers every larger sum they pay to a payee added during
  the month, each side from its own random stream, so the two have the same distribution by
  construction. The transfer limit caps both alike: above a €2,000 limit, a cash-out and a genuine
  payment are both €2,000.00. An attacker's card test and a genuine small online purchase (an app,
  a subscription, a parking ticket: a tenth of card purchases at home) share a sampler too. The
  one attack amount drawn otherwise is the reordered phishing takeover's test payment of €100-400,
  the size of routine payments; the narrow-band test below covers it too.
- The genuine payments drawn with it: any genuine payment to a payee added during the month is
  such a larger sum with probability 25%, whatever the device, place or hour (twelfth review: no
  genuine instant transfer of €4,000-4,800 went from a device to a payee both missing from the
  day-0 snapshot); the password-only customer who sets up a new laptop pays someone new such a
  sum instantly on it minutes later (twelfth review: no genuine instant transfer of €4,400-4,800
  left an account without a second factor); and, new with the thirteenth review, in some genuine
  sessions on a phone or laptop the bank did not know on day 0 (bought this month, or a browser or
  app whose update changed its fingerprint) the customer adds someone new and pays them such a
  sum, instantly four times in five, in two parts within the hour half the time, as cash-outs
  often come. Every cash-out goes from such a device to such a payee, and genuine transfers of
  that kind were far fewer (on the reviewed commit, pooled, from accounts with SMS codes: 59
  genuine against 618 attack instant transfers of €900-4,900 from a device and to a payee both
  missing on day 0), so a narrow band of cash-outs was often empty of genuine ones. The share of
  such sessions is set per second factor (`new_device_payee_share`: 25% with SMS codes, 30% with
  push, 45% with a passkey, 90% with the password alone), so that every second factor has genuine
  payments of this kind in numbers close to its cash-outs (from two thirds as many with SMS codes
  to twice as many with a passkey; see the narrow-band test below). Password-only customers are
  few (8%), have few sessions on new devices, and credential stuffing takes over two of them in
  every world, so nearly every such session of theirs carries a payment. Other genuine larger
  sums, to someone the customer already paid on day 0 (savings to their own account at another
  bank, a car), are drawn evenly between €500 and €6,000: a quarter of the customers move one,
  half of them instantly, and any other genuine payment to a day-0 payee is one with probability
  5% (twelfth review: drawn around a median of €1,500, genuine large sums thinned out above
  €3,000).
- A phone or laptop a customer gets during the month becomes part of their routine from the next
  day on: half of their usual logins open on it, with the usual payments, sometimes to someone new
  (before, genuine payments came almost only from devices the bank knew on day 0, and no cash-out
  does). Each of these draws from its own random stream, so the rest of the traffic keeps its
  draws.
- Two tests check that no single event gives an attack away by its shape, exhaustively within a
  stated scope (tenth review; before, a test listed hand-picked joins, and each review found one
  more). An event is described by every categorical attribute a detector can read off it, given
  the day-0 snapshot and the events before it: channel, event type, network type, browser or
  app, operating system, client class (bot, app or browser), whether the event is in the
  account's home country and in its home city (a hosting provider's city is left out, since it
  is wherever the data centre is), every categorical payload field, whether the device was known
  on day 0 and whether it was known by then, whether the payee was on the account's day-0 list
  (twelfth review; whether it was known by then needs no attribute, since money only goes to a
  payee added before), whether the session's fingerprint changed since it was opened, how old a
  resumed session is, the time of day (night, morning, day, evening), whether a caller rang from
  the number registered on day 0, the account's day-0 second factor, and the amount and
  round-trip time (below). Identifiers, hashes, free text and raw places (country and city names,
  addresses, AS numbers: who the victim is says where they live) are left out. A transaction's
  country was checked by name until the twelfth review; it is now compared with the home country,
  like the event's location (a transfer's country is the account's own, so its name only says
  who the victim is). A limit change's new limit is checked alone.
  - `test_no_event_shape_reveals_the_label`: pooled over seeds 0 and 1, every value and every
    pair of values an attack event has also occur together on some genuine event, and so do the
    wider joins of four or five attributes that earlier reviews found attack-only (for example
    authentication method, result, network type, browser and operating system, which the tenth
    review found).
  - `test_no_triple_of_event_attributes_reveals_the_label`: the same for every combination of up
    to three attributes, pooled over seeds 0-1 and the 60 development seeds 100-159.
  - Numeric fields (eleventh review): both tests also check every number a detector can read off
    an event other than a capped count or a new limit: the amount of a card purchase, a SEPA
    transfer and an instant transfer, and a login's round-trip time. A value is put in a band on a
    log scale, from 1 (euro or millisecond) upwards, each band a fixed factor wider than the one
    below, and every band an attack event falls in must also hold a genuine event of the same
    transaction type (for round-trip times, of the same client class: app or browser). The pair
    test uses bands a factor 1.5 wide on seeds 0-1 (€1-1.50, 1.50-2.25, ...), the triple test bands
    a factor 1.1 wide (about 10%) pooled over seeds 0-1 and 100-159. A gap in genuine values wider
    than the square of the factor (1.21 for the pooled check) always contains a whole band, so it
    is found once an attack value falls in that band; the gap the review found, €4,356-4,950,
    contains the band €4,390.93-4,830.02. On the commit the review checked, the check finds three
    bands: card tests of €1.50-2.25 (2 attack events, 0 genuine) and instant transfers of
    €2,216.84-3,325.26 (10 and 0) on seeds 0-1, and instant transfers of €4,390.93-4,830.02 pooled
    (159 and 0). The generator now draws amounts continuously, and genuine customers move larger
    sums and make small online purchases (see above).
  - Joined numbers (twelfth review: the amount alone was not attack-only, but pooled over seeds
    0-1 and 100-159 an instant transfer of €4,000-4,800 from a device and to a payee both missing
    from the day-0 snapshot had 283 attack events in 263 campaigns and no genuine one, and one of
    €4,400-4,800 from an account without a second factor on day 0 had 34 and none). The amount
    (with its transaction type) and the round-trip time (with its client class) are now ordinary
    attributes of both tests: they take part in every pair and every triple with all the
    attributes above, day-0 facts included. Joined, a number is matched within a window centred
    on the attack value: some genuine event with the same context and the same other values must
    have a number within a factor 4 of it, either way, in the pair test on seeds 0-1, and within a
    factor 2 in the triple test pooled over seeds 0-1 and 100-159 (values are compared on a grid
    of eighth-octaves, so a window may reach one 9% step further). A window matches nothing
    further away than a fixed band of the same factor does, but it has no edge for a value to
    fall just inside: the band of 8-16 ms holds only browser round-trips of 15 ms, so a rare join
    with it goes unmatched by chance. Joins need wider windows than single bands because a join
    of three holds far fewer genuine events than a transaction type: at the twelfth review's
    changes, pooled, a window of a factor 1.41 still left 4 combinations (two stolen-cookie
    cash-outs in sessions on Edge, of which the 62 worlds had 14 genuine instant transfers) and one
    of 1.19 left 18 (now 1 and 5). On the commit the twelfth review checked, the windows find no
    pair and 2 triples (one stolen-cookie cash-out on Edge); fixed bands a factor 2 wide find 19
    pairs and 27 triples there. Both are clean after the changes above.
  - Narrow bands of transfer amounts (thirteenth review: instant transfers of €2,900-2,999.99 and
    of €4,500-4,599.99 from a device and to a payee both missing on day 0 were attack-only, while
    the window of a factor 2 matched them with genuine payments far outside those bands).
    `test_narrow_bands_of_cash_out_sums_hold_genuine_transfers` puts every transfer, pooled over
    seeds 0-1 and 100-159, into its band of €100 (€0-99.99, €100-199.99, ...) with its type
    (instant or SEPA), joined with every subset of three facts from the day-0 snapshot: whether the
    device was on the account's list, whether the payee was, and the account's second factor.
    Every band with five or more attack transfers must also hold a genuine one; 648 bands have
    that many, the review's two among them. On the commit the review checked, 73 of them have no
    genuine transfer (404 attack transfers in 368 campaigns, all instant; 36 bands with all three
    facts). Now none is empty, and the review's two bands hold 37 and 35 genuine transfers. Since
    cash-outs and genuine payments to someone new share one sampler (see above), a band can only
    be empty by chance, when a join has too few genuine transfers: pooled, instant transfers of
    €900-4,899.99 from a device and to a payee both missing on day 0 are now 431 genuine against
    618 attack on accounts with SMS codes, 402 against 421 with push, 395 against 307 with the
    password alone and 175 against 84 with a passkey (59, 70, 47 and 5 genuine on the reviewed
    commit). The emptiest band still holds 3 genuine transfers, and bands of €100 shifted by €25
    or €50 have none empty either. A test (`test_the_narrow_band_check_finds_a_band_without_genuine_transfers`)
    checks that the check reports a band genuine transfers avoid.
  - Not covered: triples on seeds 0-1 alone, combinations of four or more attributes other than
    the listed joins, and frequency (a shape genuine traffic has once and attacks have a hundred
    times passes). On seeds 0-1 alone 116 triples are attack-only (47 attack events; 285 and 81 at
    the twelfth review's changes). They combine values that two worlds of 150 customers rarely draw
    together on genuine events: push bombing at night from Chrome on Windows, a stolen-cookie
    replay from Safari, a stuffing takeover at night on an account without a second factor, or a
    cash-out of a given size with one of them. Genuine traffic produces every one of them on the
    pooled seeds; on seeds 0-1 and 100-119 alone, 5 stolen-cookie triples on Safari or macOS (a
    limit change in the morning or in another city, a cash-out of just over €900 in another city) are
    still missing (14 at the twelfth review's changes). Making
    the two tuning seeds clean would mean pinning look-alike episodes to those values on those
    seeds, which tunes the world to its own test rather than closing a shape. On the commit the
    tenth review checked, the pair check finds 17 attack-only shapes (16 pairs and the
    five-attribute join above) and the triple check 58; all are fixed in the generator. For
    numbers, not covered: joins finer than the windows above other than the narrow bands of
    transfers, single bands narrower than the bands above (on seeds 0-1 alone, bands a factor 1.1
    wide now leave none; at the twelfth review's changes one, instant transfers of €2,048-2,253
    with 3 attack events), exact values (round sums; a transfer equal to the limit occurs on both
    sides), how values spread within a band, and how often they occur. The narrow bands of
    transfers do not cover bands narrower than €100 (with bands of €50, two bands of cash-outs
    have no genuine transfer: instant transfers of €2,550-2,599.99 with SMS codes, 5 attack
    events, and of €2,750-2,799.99 with push, 7) or other attributes joined with a band. With
    whether the device was seen by then (a `new_device_seen` event before the transfer) added to
    the three facts, no band is attack-only now; on the commit the sixteenth review checked, two
    were, an instant transfer of €2,600-2,699.99 on an account without a second factor (9 attack
    events) and one of €3,900-3,999.99 with push (7). Credential stuffing registers its device
    before cashing out, and genuine password-only customers rarely set up a device during the
    month. The twelfth review's two joins are finer than the windows:
    on its commit, genuine instant transfers from a device and to a payee both missing on day 0
    jumped from €3,905 to €4,933 (a factor 1.26), and those from accounts without a second factor
    from €4,389 to €4,904; a window of a factor 2 spans both gaps. With fixed bands about 9% wide
    and no window, the review's resolution, the triple check finds 853 attack-only combinations on
    that commit (146 of them shared by ten or more attack events), 428 at the twelfth review's
    changes (9 shared by ten or more) and 112 now (2). Most are a few attack events in a narrow band
    of a rare join that genuine traffic of this size misses by chance (11 push-bombing logins at
    night from a browser with five or more prompts and a round-trip of 21-23 ms, though round-trip
    times are drawn alike for both). A dedicated test
    (`test_reviewed_large_instant_transfers_occur_in_genuine_traffic`) keeps the twelfth review's
    two joins: pooled over seeds 0-1 and 100-159 they now hold 253 genuine (and 276 attack) and 51
    genuine (and 35 attack) instant transfers. Large transfers are no longer rare in genuine
    traffic: transfers of €2,000 or more are 132 genuine and 35 attack on seeds 0-1, 1,325 and 336
    on seeds 100-119.
  There are two exceptions:
  - the stuffing bots' client (HeadlessChrome on Linux) and whatever only their events have: real
    bots give themselves away like this too;
  - counts of push prompts and failed logins are one shape from five upwards. Genuine retries reach
    up to nine prompts, push bombing sends 5-15 denied prompts and then the one the victim approves
    (6-16 in all). A longer burst is how push bombing is detected in practice, and the rules use
    five or more as a signal.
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
- **Scope of these checks.** Every single-event shape within the scope of the two shape tests,
  every narrow band of transfers within the scope of the narrow-band test, and every join listed
  above must also occur in genuine traffic; a failure there is a bug.
  Longer sequences across events are where the signal of a real takeover lives, and there are
  endlessly many of them, so they are not all given genuine counterparts. A newly found sequence
  that matches attacks only goes into the list below: a detector may use it, and the results
  should be read with it in mind. Known attack-only sequences:
  - a phone change, then a password reset, then an email change on the same account (eighth
    review: 4 attack and 0 genuine sequences on seeds 0-1, 40 and 0 on seeds 100-119; the same
    at the tenth and eleventh). This is
    the classic takeover that locks the owner out, and the rules score it on purpose.
  - a phone call to support about a second-factor reset, then a support enrolment one to three
    days later (tenth review: 2 attack and 0 genuine on seeds 0-1, 20 and 0 on seeds 100-119; the
    same at the eleventh). This is the slow help-desk takeover, which spreads its steps over days
    to stay under window-based rules; a genuine reset enrols the new phone the same day (10 attack
    and 11 genuine same-day pairs on seeds 0-1).
  - a transfer, then an email change, then a larger transfer to the same payee, all within an
    hour on one account (eleventh review: 2 attack and 0 genuine on seeds 0-1, 60 and 0 on seeds
    100-159). This is the reordered phishing-proxy takeover (A2-reordered in wave 3), which tests
    the payee with a small sum and changes the email before cashing out.
  - one caller number on support calls about different accounts (sixteenth review: on seeds 0-1
    every caller number heard about more than one account belongs to an attacker). An attacker's
    phone calls about each victim, and the oracle knows confirmed campaigns' caller numbers; this
    cross-account link is the kind of signal shared memory is meant to find.
- Every world also keeps these rules, checked on seeds 0-1 and, by `pytest -m sweep` (in CI too),
  on the 300 development seeds 100-399: every campaign finds a victim; a genuine fresh login uses
  the account's current second factor, or the password alone on a device the bank already
  trusts. Support enrolling a push app moves the customer to push from whatever they used before
  (a genuine counterpart of the help-desk takeover, which does the same), from the enrolment on:
  after it no login on the account, genuine or not, uses SMS codes or a passkey (tenth review:
  on development seed 1266 a passkey was still used minutes after the enrolment). While a lost
  phone is being replaced (from the call about it, also one asking for a new number, until
  support enrols the new phone) no push or passkey login succeeds; a genuine password reset ends
  the account's older sessions; no transfer exceeds the limit last set on the account; victims
  are locked out as described above; every world has an out-of-town help-desk enrolment.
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
  wave's second day), a wave that ends too late for its campaigns' last steps (eleventh review:
  with wave 2 on the world's last day, day 29, and no wave 3, an A1 campaign ran past the end
  during generation; A1 starts at any hour and runs until up to 32 hours after the start of the
  day it starts, so a wave with A1 must end by day 28), and a completion threshold above the
  lowest transfer limit (every transfer stays within the limit last set, so such a cash-out could
  never complete). How far each playbook runs is a table in the config (`PLAYBOOK_REACH_HOURS`);
  the generator refuses a campaign step beyond it, so the table cannot fall behind the playbooks.

## Seeds

Seeds 0 and 1 are for tuning. The reported seeds 3-22 (see the
evaluation protocol, PR #13) must not be generated, examined or used for
tuning before the tuning freeze commit, so the generator refused them until the freeze record
unlocked them (PR #81, 17 Dec 2026). Seed 2 is burned: tests
generated it before the freeze, so the owner replaced it with seed 22 on 14 Dec 2026, and the
generator refuses it forever, also after the freeze. The seeds are defined once, in
[`rta/seeds.py`](../rta/seeds.py). Other seeds, such as
100-119, may be used to check the generator itself. The same seed gives byte-identical files on
Windows and Linux: the generator avoids floating-point library functions whose last bits differ
between platforms, and CI pins the output digests of seeds 0 and 1 on both systems.

## Oracle check

`rta world oracle` is the test gate of build sub-problem 2: does the world give memory something
to find? Two detectors read the same events:

- **rules**: account-local rules with fixed weights and no memory of earlier campaigns;
- **oracle**: the same rules, plus exact knowledge of the payees, devices, hosting IPs and caller
  numbers of the wave-1 campaigns the analyst confirmed, from the moment each confirmation lands.
  The IPs it knows are the hosting servers a campaign used; residential-proxy and mobile exits
  are not recorded as indicators: they are drawn afresh per campaign from networks genuine users share.

The oracle reads ground truth, so it shows what remembering confirmed attackers *can* add, not
what a detector achieves.

- **Benign cohort**: every customer who is never a campaign victim (134 of 150 per seed). A
  false positive is a cohort customer with at least one flag on their own, genuine activity; a
  flag on a credential-stuffing attempt against them is a correct flag, not a false one. Flags
  on the ordinary activity of victims are reported separately.
- **Threshold**: one for both arms, calibrated on the days before wave 2. It is the lowest at
  which the rules flag at most the false-positive budget in that slice, with the budget scaled to
  the slice's length. Nothing after the slice and nothing about whom later campaigns target
  changes it. The calibration is retrospective (eleventh review): it reads the slice's ground
  truth, so it leaves out every customer attacked before wave 2 and every flag on an attack event
  (credential-stuffing attempts included), not only those of the three wave-1 campaigns the
  analyst confirms. A bank would know only the confirmed ones. A calibration on those alone would
  count the flags on the two unconfirmed victims of each seed as false alarms, so it would set the
  same threshold or a higher one, and the rules would catch fewer campaigns early or as many.
  Measured at the default 5% budget (with what the analyst has confirmed when wave 2 starts), it
  raises the threshold on seed 1 and on 16 of the seeds 100-119, never lowers it, and the rules
  then catch 8 instead of 9 wave-2 campaigns early on seeds 0-1 and 17 instead of 58 on seeds
  100-119 (the oracle 12 and 102 instead of 12 and 106), with fewer false positives (4.9% and
  1.5% of the cohort). The retrospective calibration is thus the stricter one for the lift:
  with the confirmation-only one, the oracle would clear it on both seed sets (8 → 12 with 12
  needed, 17 → 102 with 24 needed). The gate would still fail on seeds 0-1, since seed 1
  (8 false positives) would be over budget, but it would pass on seeds 100-119, where every seed
  stays within the budget; at the twelfth review's changes both seed sets passed it this way. The
  gate keeps the retrospective calibration, and the results below use it.
- **Gate**: the oracle must catch at least 40% more wave-2 campaigns before completion (at least
  one more), and on every seed *both* arms must stay within the budget over the whole 30 days.
  An oracle that buys catches with false alarms fails.

Wave-2 campaigns caught before completion (world-v1, threshold calibrated at each budget), and
the share of the benign cohort the rules actually flag over the whole month at that setting. The
oracle flags the same benign customers in every row. Rerun after the thirteenth review's
changes: genuine customers now pay someone new cash-out-sized sums from phones and laptops the bank
did not know on day 0 far more often, as cash-outs do, so at 5% the rules catch fewer wave-2
campaigns early on the development seeds (58 instead of 63) and flag more genuine customers on
seeds 0-1 (26 instead of 22; on the development seeds the share stays at 3.8%, but 7 seeds
instead of 4 exceed the budget); the oracle's counts moved by at most one. Rerun again after the
sixteenth review's change (a resumed session keeps an updated fingerprint for its later
resumes): at 5% the days before wave 2 now give seed 0 a threshold of 8 instead of 7, so the
rules catch 9 instead of 10 wave-2 campaigns early on seeds 0-1 and flag 19 instead of 26 genuine
customers there; on the development seeds the rules still catch 58 and the oracle 106, the share
stays at 3.8%, and 6 seeds instead of 7 exceed the budget. Rerun for world-v1 (the shared
look-alike episodes and the two typo changes above): the oracle's rules have no join across
accounts, so what changes is mostly the look-alikes they flag. A relative's calls for two parents
look like two help-desk takeovers, so the days before wave 2 now set a threshold of 9-11 on 9 of
the 20 development seeds, and at 5% the rules catch far fewer wave-2 campaigns
early there (50 instead of 58) while the oracle catches about as many (102 instead of 106); the
share flagged is 3.9% instead of 3.8%, and 6 seeds exceed the budget, as before. On seeds 0-1
the counts of campaigns stay, and the rules flag 28 genuine customers instead of 19.

| Calibration budget | Seeds 0-1 (12 campaigns): rules → oracle | actual FP | Seeds 100-119 (120 campaigns): rules → oracle | actual FP |
|---|---|---|---|---|
| 1% | 5 → 11 | 6.0% | 6 → 95 | 0.7% |
| 2% | 8 → 12 | 6.7% | 24 → 100 | 2.5% |
| 4% | 9 → 12 | 10.4% | 50 → 102 | 3.9% |
| 5% (default) | 9 → 12 | 10.4% | 50 → 102 | 3.9% |
| 6% | 9 → 12 | 10.4% | 64 → 106 | 4.9% |
| 8% | 10 → 12 | 13.4% | 77 → 109 | 5.9% |
| 10% | 10 → 12 | 13.4% | 79 → 109 | 7.0% |

At the default budget of 5% **the gate fails on both seed sets**:

1. **Seeds 0-1: the lift is short and both seeds are over budget.** The rules catch 9 wave-2
   campaigns early and the oracle all 12; a 40% lift needs 13, more than there are. Seed 0 has 8
   false positives and seed 1 has 20, where 6 are allowed (at world-v0: 5 and 14). Even the
   strictest calibration leaves 6.0% actual false positives here: the days before wave 2 have too
   few false alarms to set the threshold for the month. At world-v1, 9 of the 28 are the six
   customers of seed 1's and three of seed 0's relative calls; the rest are the kinds listed next. Most of the month's false positives are look-alike
   episodes the rules are meant to find hard. At world-v0, of the 19 (26 at the thirteenth review, 22 at the
   twelfth, 20 at the eleventh, 14 at the ninth), nine are lost phones and help-desk resets (a
   call, often from another number, then a new device), three self-hosted VPN laptops and one a
   fingerprint update followed by a new payee and a higher limit; the tenth review's look-alikes
   add a long push retry and two routine sessions resumed on an updated browser, the twelfth
   review's changes add seed 1's password-only customer who pays someone new a larger sum minutes
   after setting up a new laptop, and the thirteenth review's add two travellers who pay someone
   new cash-out-sized sums from a device the bank did not know on day 0 within two days of a login
   abroad. Seven of seed 0's twelve at the thirteenth review are no longer flagged. Twelve
   campaigns is a small sample: earlier versions of this world passed or failed this set by one
   campaign either way.
2. **Seeds 100-119: over budget on some seeds.** The lift is there (50 → 102, 70 needed), but
   the threshold the days before wave 2 give does not hold the budget on every seed: 6 of the 20
   seeds have more than the 6 false positives allowed (113 has 7; 108, 111, 114 and 119 have 8;
   109 has 9). Pooled, the rules flag 3.9% of the benign cohort.

The oracle never adds a false positive: both arms flag the same benign customers. It can only
help with campaigns that reuse infrastructure of a wave-1 campaign the analyst confirmed. The
zero is partly a property of this world, not only of exact recall: genuine customers share
recipients with each other, but never with attackers, so no genuine customer ever touches a
mule account, attacker device or attacker caller number the oracle remembers. Nor is one ever at an
attacker's hosting server: the generator never creates the same network address twice (`Network.address`
in [`rta/world/infra.py`](../rta/world/infra.py)), and gives no attacker's server to a customer. Real banks see
such collisions (a mule account that also receives genuine payments, a shared VPN exit), so
the real arms' false positives from memory have to be measured, not assumed to be zero.
[A stress test](shared-identifier-stress.md) puts such customers into the development worlds and counts them.

What the numbers do show: at a strict setting the oracle catches most wave-2 campaigns early
while the rules catch few (6 → 95 on seeds 100-119 at 0.7% actual false positives; on seeds 0-1
the strictest setting gives 5 → 11, but at 6.0%, see above). At world-v1 the rules need a 19%
calibration budget on the development seeds to catch as many wave-2 campaigns early as the oracle
does at 5% (102 against 102, at 18.1% actual false positives against 3.9%), and never reach 12
on seeds 0-1 at any budget up to 20% (at world-v0 they needed an 18% budget on the development seeds, 108 against 106
at 16.6% actual false positives against 3.8%, and never reached 12 on seeds 0-1). Earlier
versions of this world gave other numbers, partly through shortcuts that let a single event shape
give away an attack. Those are fixed (see above), and the gate result is reported as it is. The
headline metric for the reported seeds 3-22 is fixed in the evaluation protocol (PR #13), before
the tuning freeze and before those seeds were generated.

The oracle adds nothing on wave 3 (fresh infrastructure), as expected: exact recall cannot
generalise. That gap is what behaviour-level recall in Meko is meant to close, and the wave-3
results of the real arms will show whether it does.
