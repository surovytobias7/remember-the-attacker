# How realistic is the synthetic world? Attacker infrastructure reuse against real evidence

Research note, 12 Dec 2026. It compares the assumptions of the synthetic world
([`docs/world.md`](../world.md), `world-v1.1`, and the generator in [`rta/world/`](../../rta/world/))
with published evidence on how account-takeover (ATO) and fraud campaigns reuse infrastructure
across victims. The world exists to measure what shared memory of confirmed attackers adds, so the
question that matters most is whether real attackers reuse what memory can recall (mule accounts,
devices, caller numbers, servers) and whether genuine customers share the same things.

**This note changes nothing.** Every change it suggests is a **proposal**. A change to the world
goes through the [Changes](../evaluation-protocol.md#changes) section of the evaluation protocol:
before the tuning freeze it is listed there with its date, its reason and whether any arm result
informed it; a change after the freeze is listed there too, and the results are then reported
under both versions. No arm result informed this note. For it, no arm, oracle, generator or model
was run, no world was generated, the reported seeds 2-21 were not touched, and no wave-3 campaign
event of the tuning seeds 0-1 was looked at. The reasons come only from the published sources
below and from reading the generator's code.

## How the evidence was checked

- Every number below was read in its source on 12 Dec 2026: an HTML page, or a PDF downloaded
  and converted to text, where the page number was checked against the PDF. Page numbers are the
  printed ones; where only the PDF page is known, it says "PDF p.".
- Text in quotation marks is verbatim; "..." marks a cut, and an excerpt that is not a whole
  sentence is not closed with a full stop inside the marks. A figure derived here from published
  numbers is marked **derived**.
- Sources are labelled by type: **official** (regulator, central bank, law enforcement, industry
  body statistics), **academic** (peer-reviewed, or a thesis reporting peer-reviewed work), or
  **vendor** (company telemetry or marketing, with methods that cannot be checked). Vendor figures
  are used only where nothing else exists, and are never the only support for a verdict of
  "supported".
- Verdicts: **supported** (evidence agrees, at least in kind), **plausible but unquantified** (the
  behaviour is documented but no rate was found), **contradicted** (evidence disagrees),
  **missing** (the world does not model it although the evidence says it matters). The gap says
  how far the world is from the evidence, as a number only where the two measure the same thing.
- Descriptions of the world come from the code at the reviewed base (`rta/world/attacks.py`,
  `rta/world/generator.py`, `rta/world/infra.py`, `rta/world/world.toml`), cited by function.

## Main findings

1. **Mule reuse is documented, but the world has no mule accounts inside the bank.** The FCA found
   that "Some accounts had been used multiple times for mule activity before firms shut them down"
   [S1]. That supports cross-victim mule reuse. In the world every mule is an opaque outside payee
   that no genuine customer pays. Yet challenger banks accounted for 33% of the customers that the
   35 surveyed firms offboarded as suspected mules in 2025 [S1], and in the PSR's 2024 data
   (scams before the reimbursement rules of 7 Oct 2024), smaller "non-directed" firms received 34%
   of APP-scam value while handling 19% of consumer Faster Payments value [S8]. A neobank is likely
   to hold mule accounts among its own customers. Whether such accounts had earlier genuine use is
   unknown: the FCA says it cannot see it [S1].
2. **The world's caller numbers are cleaner than real ones.** A contact-centre vendor reports that
   withheld numbers make up 2.8% of inbound calls but 58% of suspicious calls, and that fraudsters
   spoof customer numbers [S18, vendor]. In the world every attack phone call carries a number (the
   crew's or a fresh one), always different from the victim's registered number. No attack call is
   withheld, and none impersonates the victim's number.
3. **The world's SIM swap (A4) is a phone change through the bank's help desk.** Real SIM swaps
   happen at the mobile operator, through social engineering, bribed staff or phishing of operator
   staff [S11]. The swap itself needs no call to the bank and leaves the bank's registered number
   unchanged; ENISA describes banks asking the operator whether the SIM changed recently [S13]. In
   the world's A4 the attacker calls the bank and support changes the number, which gives the
   campaign a caller number that a real SIM swap would not need.
4. **Cash-out amounts fall in a plausible range; destination geography is missing.** The average
   of all fraudulent credit transfers in the EEA was EUR 2,155 in 2024 [S7], within the world's
   cash-out range of EUR 900-4,899.99; no source gives the distribution, so the world's amounts
   are not validated beyond that. Sources show that a takeover can escalate fast: a bank account
   drained "Within hours of stealing login credentials" [S19], and in one business email
   compromise case follow-on payment fraud began five minutes after the theft [S14]; no source
   gives a distribution of step timings. Across 2022-2024, 40-50% of the value of
   fraudulent EEA credit transfers was cross-border by the location of the two payment providers
   [S7], and the world has no destination country for a payee at all.
5. **No public source gives the reuse rates that decide memory's value.** No source found says how
   many victims one mule account, device or caller number serves, or what share of ATO comes from
   repeat infrastructure. The world's `reuse_prob` of 0.5 is a design choice (and the ring keeps a
   guaranteed link to wave 1 regardless). The only related number, a vendor's "almost 20%" of
   suspicious calls from fraudsters already identified by *another* contact centre [S18, vendor],
   measures something else and cannot calibrate it. A run at a lower reuse rate (P4) would show how
   much memory's measured lift depends on this choice.

## 1. Assumptions against evidence

World sections refer to [`docs/world.md`](../world.md), parameters to
[`rta/world/world.toml`](../../rta/world/world.toml), and functions to
[`rta/world/attacks.py`](../../rta/world/attacks.py) and
[`rta/world/generator.py`](../../rta/world/generator.py). Source ids ([S1]...) are listed in
[Sources](#sources).

### Attack volume and money

| # | World assumption | Real-world evidence | Verdict | Gap |
|---|---|---|---|---|
| W1 | About 11% of all events (logins, device, transaction and support events) belong to attacks: 16 campaigns against 150 customers in 30 days (world.md intro; `world.toml` header). | Different denominators, none comparable one-to-one: the EEA fraud rate of credit transfers by number was "0.002%" in 2024 [S7, p. 15] (by value, the "EU total" row of Table 1 gives 0.001% [S7, p. 45]); UK remote-banking fraud was 37,646 cases in 2025 [S6, p. 31]; Cifas recorded "More than 78,000 facility (account) takeover cases" in 2025 across UK sectors [S4]; Sift reports an "Average ATO Rate (2025)" of 0.39% for "Finance & Fintech" on its own network, without stating the denominator [S25, vendor]. | Deliberately enriched, and disclosed in world.md; not comparable with any cited rate | Not quantified here: the world's share counts all event types, while each source counts something else. No change proposed. |
| W2 | A cash-out is drawn evenly between EUR 900 and EUR 4,899.99, to the cent, from the same sampler as genuine larger payments to new payees, then capped by the account's transfer limit (`cash_out_sum`, `_respect_limits`; § Keeping the label out of the data). | "The average value for a fraudulent credit transfer amounted to EUR 2,155" in 2024 (per transfer, EEA) [S7, p. 15]. Context in another unit: UK remote banking lost £104.4m over 37,646 cases in 2025 [S6, p. 31], about £2,773 per case (**derived**), and mobile banking £43.9m over 25,180 cases [S6, p. 32], about £1,743 per case (**derived**); a case can hold several transfers. The Federal Reserve: attackers "avoid triggering alerts by staying within normal transaction patterns, such as typical payment amounts or timing" [S19, PDF p. 3]. | Range contains the EBA mean; distribution unvalidated | The EBA average (of all fraudulent credit transfers) lies within the range (the uncapped mean is about EUR 2,900, **derived**). No source gives the real distribution, so the uniform shape and the bounds are not validated. |
| W3 | A transfer has no destination country: the transaction record carries the account's home country, and a mule payee is an opaque id (`Builder.transaction`, `Run.payee_add`, `Run.transfer`; § Keeping the label: "a transfer's country is the account's own"). | Across all reference periods (2022-2024): "While only around 20% of the value of credit transfers were cross-border (around 4% in volume terms) across all periods, the share of fraud for this instrument ranged between 40% and 50% of the total value of credit transfers and 13% and 21% in volume terms" [S7, p. 41], i.e. of fraudulent credit transfers; cross-border means "the sending and receiving PSP ... are located in different Member States, either they are within or outside the EEA" [S7, p. 41, footnote 16]. Europol: mules transfer "the proceeds from their jurisdiction to the criminal's home country" [S9]. The FCA saw recurring international destinations, "South Asia, West Africa and the Middle East", at later hops [S1]. | Missing | The world cannot express a cross-border cash-out. EEA: 40-50% of fraudulent credit-transfer value and 13-21% of their number crossed borders by PSP location. |
| W4 | Mule payees are opaque outside payees. No genuine customer ever pays one, and no customer of the bank is a mule (§ Oracle check: genuine customers "share recipients with each other, but never with attackers"). | FCA survey of 35 firms: "Over 230,000 suspected mules were offboarded in 2025"; "Challenger banks accounted for 33% of customers offboarded in 2025"; of the accounts in the tenure data, retail banks and building societies offboarded "45.4% of customer accounts ... after more than 2 years", and the FCA adds that "we cannot see whether longer-tenure accounts had always been used for mule activity, or whether it happened after a period of legitimate use" [S1]. PSR, for "APP scams that took place before 7 October 2024 (and where the case was closed in 2024)": "Non-directed PSPs received 34% of total fraud value, despite handling only 19% of consumer Faster Payments by value" [S8, pp. 3-4]. | Missing | The world has no mule account among its 150 customers and no genuine payment into a mule. That a neobank holds mule accounts is well supported; that some had earlier genuine use, or receive genuine payments, is plausible but unquantified. world.md already names the missing collisions as a limit. |

### Reuse across victims

| # | World assumption | Real-world evidence | Verdict | Gap |
|---|---|---|---|---|
| W5 | Crews reuse mule payees: a crew's wave-1 mule is reused by each wave-2 campaign with probability 0.5 (`Run.mule`, `attacks.reuse_prob`). The ring is an exception: it pays mules by slot (both wave-1 members pay M1; in wave 2 the first pays M1, the second M2, later members either), so every wave-2 ring member stays linked to wave 1 (§ Attacks; `attacks.py` module docstring). | FCA cell finding 5, "Repeat mule accounts suggest organised criminal infrastructure": "Some accounts had been used multiple times for mule activity before firms shut them down, and there were accounts across multiple scam and fraud types" [S1]. Funds moved through "multiple accounts, usually cashing out between the second and fifth account" [S1]. Europol EMMA 7: mules laundered money for "sim-swapping, man in the middle attacks, e-commerce fraud and phishing" [S10]. | Supported in kind; rate unquantified | No public figure on victims per mule account was found, and none on the time between one account's uses: the FCA's account-age figures give the account's age at closure, not when the suspected activity took place [S1], so they do not show reuse within the world's 30 days (see W4 for them). |
| W6 | In wave 1 the harbor crew calls about every victim from one caller number; in wave 2 each call reuses it with probability 0.5, otherwise a fresh number (`Run.caller`). The number is always different from the victim's registered number; the attack module calls it "spoofed", but no event field marks spoofing. A5 makes one phone call and one chat, A4 one phone call (`_a4`, `_a5`). | Smartnumbers (vendor, 2023): "52% of fraudsters have actively targeted multiple contact centers"; "almost 20% of suspicious calls are made by fraudsters who have been identified by another contact center — but not by the current organization"; fraudsters make 26 calls on average "before executing an attack" (calls that include reconnaissance); "Withheld numbers, which make up only 2.8% of inbound calls, are responsible for a staggering 58% of all suspicious calls"; fraudsters are "spoofing customer numbers" [S18]. | Plausible; withheld calls and victim-number impersonation missing (vendor evidence only) | World: every attack call shows a number, none is withheld, none matches the victim's registered number, and a campaign makes one or two support contacts. The vendor's figures describe other organisations' call mixes and are not a rate for this bank. |
| W7 | Crews reuse a device fingerprint: each wave-2 crew campaign reuses its crew's device with probability 0.5; a wave-2 ring member that pays M2 always uses the ring's phone FP-X, one that pays M1 reuses it with probability 0.5; wave 3 uses fresh devices (`Run.device`). | Browser Polygraph (IMC '24): attackers load stolen browser profiles into anti-detect browsers, which the authors call fraud browsers, "to bypass risk-based authentication and commit ATO fraud" [S20, PDF pp. 1-2]. The UK National Crime Agency on Genesis Market: "having hosted approximately 80 million credentials and digital fingerprints stolen from over two million people", and it "provided users with a custom browser, which would mimic that of their victim" [S26]. | Plausible for a phone enrolled as an authenticator (A5); optimistic for browser crews | Browser crews can show a new or victim-like fingerprint for every victim. No reuse rate was found. The world's A3 already shows the victim's browser string with a new fingerprint. |
| W8 | The static crew relays its phishing proxy (A2) through one rented server; each wave-2 campaign reuses it with probability 0.5 (`Run.hosting`). | Microsoft: an AiTM campaign "attempted to target more than 10,000 organizations since September 2021", using "the Evilginx2 phishing kit as their AiTM infrastructure" [S14]. The post lists phishing domains but no hosting providers or IPs, and says nothing on server reuse across victims. | Kit reuse documented; reuse of one server or IP unverified | One kit served many targets; no source on reuse of one server or IP across victims, or on how long one lasts, was found. |
| W9 | Residential-proxy exits are fresh addresses on a residential network of the victim's home country (world.md: "in the victim's own country and ISP"), drawn per campaign (per attempt for the stuffing bots), never carried to another campaign and never recorded as indicators (`residential_exit`, `Run.proxy`; § Attacks). | Okta, 2024: "Millions of the requests were also routed through a variety of residential proxies", and "most of the traffic in these credential stuffing attacks appear to originate from the mobile devices and browsers of everyday users, rather than from the IP space of VPS providers" [S15]. Mi et al. (IEEE S&P 2019) detected "6 million RESIP IPs across 230+ countries and 52K+ ISPs" [S21, PDF p. 1] and note that, because of IP churn, their count of IPs "should only be considered as an upper bound of the number of RESIP hosts" [S21, PDF p. 11]. | Use of residential proxies supported; the other choices unquantified | No source says attackers match the victim's ISP, never reuse an exit, or that exit IPs carry no memory value. Those are design choices. |
| W10 | Wave 2 is six campaigns by repeat crews (exact pieces reused with probability 0.5, the ring always linked); wave 3 is five campaigns on fresh exact infrastructure, though a support script can coincide with an earlier one by chance (`Run.script`; § Attacks). | No public share of ATO coming from repeat infrastructure was found. The nearest figure is the vendor's "almost 20%" of suspicious calls from fraudsters identified by another contact centre [S18], which measures cross-organisation recognition of callers, not campaign-level reuse. | Unquantified | The mix of repeat and fresh campaigns is a design choice. See P4. |

### Playbooks and step-up

| # | World assumption | Real-world evidence | Verdict | Gap |
|---|---|---|---|---|
| W11 | In most playbooks the attack steps follow each other within minutes to hours. A1: each bot attempt is followed by 2 to under 20 minutes, then the attacker returns by hand after a further 1 to under 5 hours (62 minutes to under 5 h 20 min after the last bot attempt). A2: the phished session is replayed 5 to under 60 minutes after the relayed login. A3: the replayed session is a genuine one at least an hour old (or, if none exists, a benign login inserted 1 to under 3 days earlier, within the wave); that age is not attack time, and the replay reaches its first transfer within 7 to under 40 minutes. Payees are added and paid minutes later. The exception is the slow help-desk playbook (A5-slow), which spreads its steps over five calendar days: the call on the first, the chat, phone enrolment and new-device event on the second, then the login, the payee and the transfer one day each (`_a1`, `_a2`, `_a3`, `_a5`). | Federal Reserve: "Within hours of stealing login credentials, a criminal can drain a bank account, lock out the legitimate owner and vanish without a trace" [S19, PDF p. 1]. Microsoft, on business email compromise after AiTM: "it took as little time as five minutes after credential and session theft for an attacker to launch their follow-on payment fraud" (the fastest case seen, with a different end point from a bank cash-out) [S14]. | Fast escalation documented; timings unvalidated | No measured distribution of step timings was found (as in `ato_fraud_domain.md` § 1); the sources are examples of fast escalation. |
| W12 | A4 "SIM swap": the attacker phones the **bank** about a phone change, support changes the registered number, then the attacker resets the password by SMS from a new device and changes the email (`_a4`). | FBI: "Criminal actors primarily conduct SIM swap schemes using social engineering, insider threat, or phishing techniques" against mobile carriers, for example by "impersonating a victim and tricking the mobile carrier into switching the victim's mobile number" [S11]. ENISA describes a bank checking, when a customer starts a fund transfer, whether "a SIM swap has recently occurred on the customer's MSISDN", or within a "timing threshold (e.g. 24 hours)" [S13, p. 18]; its survey respondents name online banking as "the service most affected by fraudulent SIM swapping" [S13, p. 16]. Cifas: a "1,055%" rise in unauthorised SIM swaps in 2024, "Nearly 3,000 cases" [S3]; "up 38%" in 2025 [S4]; a "402% uplift" in H1 2026 [S5]. | Contradicted in mechanism | The swap itself happens at the operator: no bank call and no change of the bank's registered number are needed (an attacker may still call the bank for other reasons). The world's A4 is a help-desk contact change. |
| W13 | A5 help-desk reset: the attacker's phone call always passes the security questions (`kba_passed=True`), a follow-up chat has no security-question result, support enrols the attacker's phone, then a login and a cash-out follow (`Run.call`, `Run.chat`, `_a5`). | CISA/FBI: Scattered Spider actors "convince IT help desk personnel to reset passwords and/or transfer MFA tokens" and "transfer the employee's MFA to a device they control" [S12]. | Supported in kind | The advisory covers corporate help desks, not retail banks. No rate of passed security questions was found. |
| W14 | The phishing proxy (A2) targets customers with SMS codes or push and gets in by relaying their factor at login (`VICTIM_MFA`, `_a2`). `campaigns.json` also records which later step-up the attacker *would* pass (SMS codes yes, push no; `ATTACKER_FACTORS`); in the open-loop replay this is a descriptive count and changes no event (evaluation protocol, "Open-loop replay" and "Decisions and flags"). | Microsoft (a corporate example): "this is not a vulnerability in MFA"; "the attacker gets authenticated to a session on the user's behalf, regardless of the sign-in method the latter uses"; MFA becomes "phish-resistant" with "Fast ID Online (FIDO) v2.0 and certificate-based authentication" [S14]. UK Finance, about cards: intelligence points to "social engineering to extract one-time passcodes (OTPs for example), which are then used to register digital wallets or make one-off transactions, as a prevalent means of compromising credit and debit cards" [S6, p. 15]. | Login: plausible (vendor evidence only: one corporate case study; the UK Finance passage covers cards, not a relayed login). Later step-ups: plausible but unquantified | A fresh SMS code goes to the victim's phone, so passing a later SMS step-up needs another phish or a call, and a caller could also talk a push user into approving. The SMS-yes, push-no asymmetry is a modelling choice. |
| W15 | Push bombing (A6): 5-15 denied prompts, then the approved one (6-16 in all); genuine retries reach 9 prompts in all, the approved one included (`_a6`; `_push_retry`; § Keeping the label, exceptions). | CISA/FBI: "Sent repeated MFA notification prompts leading to employees pressing the 'Accept' button (also known as MFA fatigue)" [S12]. | Plausible but unquantified | No count of prompts per attack was found. |
| W16 | Credential stuffing: per A1 campaign the bots try the victim 1-3 times and add 60 failed logins on 20 other accounts (3 per account), so a world with two A1 campaigns has 120 background failures plus the two bursts on victims, among about 2,000 events of all channels. The bots' client is HeadlessChrome on Linux, a stated exception of the label tests (§ Attacks; § Keeping the label, exceptions; `_a1`). | Verizon 2025 DBIR, in its SSO sample: "the median daily percentage of credential stuffing accounted for 19% of all authentication attempts"; such attacks "will only try to authenticate once against a specific user account" [S16, vendor]. Okta lists one user agent seen in the attacks, an ordinary desktop Firefox string: "Mozilla/5.0 (Windows NT 10.0; rv:102.0) Gecko/20100101 Firefox/102.0" [S15, vendor]. Cloudflare: "95% of login attempts involving leaked passwords are coming from bots" [S17, vendor]. | Per-account pattern differs from the vendor description; volume gap unmeasured; client choice unquantified | The world tries each background account three times; Verizon describes one try per account. The volume gap is not measured: Verizon's 19% is a median daily share of authentication attempts in an SSO provider's sample, Cloudflare's 95% is the bot share among login attempts involving leaked passwords, and the world's count is of events of all channels, three different denominators. One example user agent does not establish how common headless clients are, but it shows stuffing need not announce itself. The checked-in detection features (`rta/detect/features.py`) have no rule on the HeadlessChrome client; it is a shortcut a detector could use. |
| W17 | Completion: a transfer of at least EUR 500 to the campaign's mule, or the lockout point (a credential changed and both phone and email changed). Simulated reaction: after a credential, phone or second-factor change, the victim's next login that needs it fails; the victim calls support 10 to under 60 minutes later, if that time falls inside the world; the bank's freeze time is then the later of 30 to under 120 minutes after the call and 30 to under 240 minutes after the attacker's last step, and the freeze is published only if that computed time falls inside the world (`attacks.completion_threshold_eur`; victim lockout in `attacks.py`; § Attacks; § Keeping the label). | Federal Reserve: "Criminals may change contact information, update passwords, register their own devices or alter authentication preferences", and this "does 'start the clock,' as authorized account holders attempting to log back in will most likely then contact their financial institution" [S19, PDF p. 3]. | Completion: a design choice consistent with the source. Victim call: supported in kind. Freeze: unquantified | The source gives no freeze policy or timing. |

### Genuine traffic that looks like attacker infrastructure

| # | World assumption | Real-world evidence | Verdict | Gap |
|---|---|---|---|---|
| W18 | Genuine customers share devices (family laptops, a household's new laptop, a relative's phone for two parents), office NAT addresses and mobile ranges (§ Keeping the label, shared episodes). A relative also calls about both parents from one number (`_relative_calls`), so a caller number heard about two accounts has genuine counterparts; the "known attack-only sequences" entry for caller numbers in world.md predates that episode. | Matthews et al. (CHI '16): "device and account sharing was common"; "a median 14 sharing instances per participant over the 21-day study period"; "an average of 42.0% per participant involved phones" [S22, PDF pp. 1, 4-5]. One participant "sometimes uses her friends' phones when out" and their phone browser "to check her accounts" [S22, PDF p. 5]. Richter et al. (IMC '16): "more than 90% of all cellular ASes deploying CGNs" and, in the results, a CGN penetration of 17-18% when considering only non-cellular eyeball ASes, with cellular use over 92% in all cases [S23, PDF pp. 2, 9]. | Supported in kind | No rate for banking was found. With carrier-grade NAT many unrelated mobile users share one public IPv4 address; the world uses IPv6 ranges in which each customer's mobile addresses come from one of 39 /64 ranges per carrier, so some customers share one. |
| W19 | Six popular recipients (a letting agency, a school, a sports club, a utility) are paid by many customers, and flatmates pay one new recipient (§ Keeping the label). | No source quantifying shared payees among one bank's customers was found. | Plausible but unquantified | Common payees are ordinary banking (rent, utilities); their share is unknown. |
| W20 | A routine browser session resumed an hour or more later draws a new fingerprint (an update) with probability 0.5, an app session with 0.2; later resumes keep an update, and separate drift episodes change a running session's fingerprint (`updated_on_resume_share`; the resume loop of routine traffic and `_carry_updates` in `generator.py`; `lookalikes.fingerprint_drift`). | FP-Stalker data (Vastel, thesis, 2019): after one day, at least one transition occurs in 57.35% of the observed fingerprints, with the 90th percentile after 9.8 days (over all fingerprints); and, per browser instance, "22.6% change in less than two days" [S24, p. 73]. | Browser drift supported in kind; the world's rates unvalidated | The study measures browser fingerprints over days, not per resume, and says nothing about app fingerprints. |
| W21 | The analyst confirms 3 of 5 wave-1 campaigns, 24 hours after each campaign's last event (`attacks.confirmed_in_wave1`, `attacks.confirmation_delay_hours`). | No source on how long banks take to confirm an ATO case, or what share they confirm, was found. | Unquantified | None measurable. |

## 2. Proposals for the generator

**These are proposals, not decisions.** Each goes through the evaluation protocol's
[Changes](../evaluation-protocol.md#changes) process: before the tuning freeze, an entry with its
date and reason and whether an arm result informed it (none did for these proposals; if an arm
result is later used to choose between variants, that must be disclosed, as the `world-v1` entry
does); after the freeze, an entry too, with results reported under both versions. A generator
change also updates the golden hashes and keeps the label-leak tests passing; every new attack
attribute needs genuine counterparts for the attributes and joins those tests cover. The reported
seeds 3-22 stay ungenerated until the freeze (seed 2 is burned and never generated), and nobody
examines the wave-3 campaign events of
the tuning seeds 0-1 while preparing or checking a change.

Order is by how much each change matters to a judge's first question, "would memory help on real
data?", weighed against cost. The effects on detectors are expectations from reading the code
(`rta/world/oracle.py`, `rta/detect/features.py`); any change in measured lift or false positives
is a hypothesis until measured.

| # | Proposal | Why (rows above) | Expected effect (hypotheses) |
|---|---|---|---|
| P1 | **Put some mule accounts inside the bank.** Some mule payees become customers of the bank, for example an account opened during the month (the FCA found EMIs and PIs offboarded 74.1% and 56.9% of suspected mule accounts within 6 months), and, as a plausible scenario, an older account with genuine activity that starts receiving victims' money. A few genuine customers pay such an account for ordinary reasons (it sells goods, it is a flatmate's). The receiving side then has events of its own: inbound transfers from several victims, then quick outbound payments. | W4, W5 | The oracle already matches a remembered mule by the sender's `payee_id`, so a genuine payment to a remembered mule after its confirmation becomes an oracle hit; it adds a false positive only if the payer is in the benign cohort and the rules did not already flag them. Using the receiving side needs a new observable (inbound transfers) and matching logic in the arms. Governance (scope, revocation) gets a real case to handle. |
| P2 | **Withhold some attack calls and let some impersonate the victim's number.** A share of attack phone calls has no caller number, and some carry the victim's registered number. Genuine calls with withheld numbers exist too. Crew-number reuse stays for the rest. The shares need a source; the only one found is vendor data (2.8% of inbound calls withheld, against 58% of suspicious ones [S18]). | W6 | Withheld and victim-number calls give memory no crew number to recall, so caller-number hits in wave 2 fall. In the current features a withheld number (null) still differs from the registered phone and so still counts as an unregistered caller; a call that shows the registered number does not. The net effect on each arm's catches is a hypothesis to measure. |
| P3 | **Split A4 into a real SIM swap and a help-desk contact change.** A real SIM swap needs no call to the bank and no phone change: the attacker resets the password by SMS from a new device while the registered number stays. Give the bank the observable ENISA describes, a "SIM changed recently" answer from the operator when a transfer is authorised; using it at login or step-up as well would be an extension. Genuine customers who replace a lost SIM give counterparts. Keep today's A4 as a separately named help-desk contact-change playbook. | W12 | No caller number exists in the real SIM swap, so memory must link it through the mule or the device. The net effect on each arm's catches before completion is unknown and can change through two routes. The event stream: the call and the support phone change disappear, and with them inputs the rules score today (a sensitive support call, an unregistered caller, a credential change soon after support), while the operator's answer would be a new input. The completion boundary: today's A4 completes at the email change (the lockout point, after a credential, phone and email change); with the registered phone kept it completes only at cash-out, so a flag at the email change would then count as early. |
| P4 | **Measure memory's value at a lower reuse rate.** On development seeds (100 and up) only, generate at `reuse_prob` 0.2 as well as 0.5 and report the oracle's wave-2 lift at each. 0.2 is an illustrative setting, not a calibrated one (no source measures campaign-level reuse). An arms pilot on these worlds, if run, is listed under Changes with its numbers, like the 12 Dec 2026 pilot. Nothing is set on them: no prompt, rule, prefilter, weight or cutoff changes because of these numbers. | W5-W8, W10 | Shows how much memory's value depends on the reuse rate; the lift at 0.2 has to be measured, not assumed. The ring's guaranteed link to wave 1 does not depend on `reuse_prob`, so that structural link survives the change. Its contribution to measured lift must be measured as well: the analyst confirms 3 of the 5 wave-1 campaigns, possibly neither ring member, the oracle learns only confirmed indicators, and an oracle hit adds nothing where the rules already flag the campaign as early. |
| P5 | **Make credential stuffing look more like vendor descriptions of it.** Draw the bots' client from ordinary browser strings rather than HeadlessChrome on Linux; try each background account once rather than three times; spread attempts over more accounts. The label tests' bot exception can then go. | W16 | The exact indicators memory recalls probably do not change, since proxy exits are not remembered. But fewer failed logins per account change the failed-login signals that the rules use (`failed_login_burst` in `rta/detect/features.py`, `failed_logins` in the oracle's rule baseline), so the gap between arm A and the memory arms can move either way; its direction is unknown until measured, and any change must be disclosed like `world-v1`. A detector that used the headless client would lose that shortcut; the checked-in features do not use it. |
| P6 | **Model destination countries.** Give each payee the country of its payment provider, with a share of mule payees in another EEA or a non-EEA country and some genuine payments abroad too (savings abroad, family, travel), and record the sending provider's country as well. Cross-border can then be computed as EBA defines it, sending and receiving providers in different countries, and compared with EBA's 40-50% of fraudulent credit-transfer value in 2022-2024. Comparing the destination with the customer's home country instead would only be a proxy and would leave those rates uncalibrated. The shape tests then check that neither comparison is attack-only on its own. | W3 | Adds a signal rules can use; memory is unaffected directly. The realism gain for a "fictional EU neobank" is large. |
| P7 | **Let browser crews rotate or mimic fingerprints.** In some campaigns the static crew shows a new fingerprint per victim, or the victim's own browser string with a new fingerprint (as A3 does), the way fraud browsers do. Physical phones enrolled through support (A5, the ring's FP-X) keep being reused. | W7 | Fewer exact device hits for credential crews; memory would rely more on mules and behaviour. |
| P8 | **Add reconnaissance calls.** A crew calls about some accounts days before it attacks them, and about some it never attacks, from its number; genuine customers make similar calls. The vendor's 26 calls before an attack [S18] and CISA's description of actors posing as employees to get sensitive information from help desks [S12] support the behaviour qualitatively. | W6 | More cross-account caller links, which memory can recall and which arm A's `caller_reuse` feature also scores, so the direction of the gap between the arms is unknown until measured. Because it adds the kind of link memory is built to recall, it should come with P2 and be disclosed as such. Lowest priority for that reason. |
| P9 | **Mark the benign rates without a banking source in world.md, and refresh a stale entry.** The fingerprint-drift shares (W20), the counts of shared episodes (three of each kind) and the six shared recipients (W18, W19) are design choices without a banking source; say so. The "known attack-only sequences" entry for caller numbers predates `relative_calls` and should be updated. | W18-W20 | Documentation only. |

In short, P2, P3, P4 and P7 would probably give memory fewer exact hits, P1 gives it a new kind of
hit and a new way to be wrong, and P8 gives it more caller links to recall. A world with P1-P3 and P7 would give
memory less to recall exactly and more chances to recall wrongly: the setting in which governance
(confirmation status, scope, revocation) has to earn its place, which is the project's claim.

## 3. Quotable facts for the README and video

Each item is either a verbatim excerpt (in quotation marks) or a plain restatement of one quoted
number, with its source.

1. "Over 230,000 suspected mules were offboarded in 2025, up from around 185,000 in 2023." FCA,
   *Money mules: mule activity and cashing out findings*, 23 Sep 2026, Summary [S1].
2. Some mule accounts "had been used multiple times for mule activity before firms shut them
   down". FCA, same review, cell finding 5 [S1].
3. Challenger banks accounted for 33% of the customers that the 35 surveyed firms offboarded as
   suspected mules in 2025. FCA, same review, Annex, "Money mules offboarded" [S1].
4. Criminals moved funds through multiple accounts, "usually cashing out between the second and
   fifth account". FCA, same review, cell finding 1 [S1].
5. "The average value for a fraudulent credit transfer amounted to EUR 2,155" in 2024. EBA and ECB,
   *2025 Report on Payment Fraud*, EBA/REP/2025/40, p. 15 [S7].
6. Across 2022-2024, 40-50% of the value of fraudulent credit transfers in the EEA was
   cross-border (sending and receiving payment providers in different countries), although only
   around 20% of all credit-transfer value is. EBA and ECB, same report, p. 41 [S7].
7. "Within hours of stealing login credentials, a criminal can drain a bank account, lock out the
   legitimate owner and vanish without a trace." Federal Reserve, FedPayments Improvement,
   *Understanding Account Takeover Fraud*, PDF p. 1 [S19].
8. In an AiTM phishing campaign, the fastest attacker launched follow-on payment fraud "as little
   time as five minutes after credential and session theft". Microsoft Security Blog,
   12 Jul 2022 [S14].
9. Unauthorised SIM swaps reported to Cifas rose 1,055% in 2024, to nearly 3,000 cases. Cifas,
   7 May 2025 [S3].
10. For UK APP scams before the reimbursement rules of 7 Oct 2024 (cases closed in 2024),
    "Non-directed PSPs received 34% of total fraud value, despite handling only 19% of consumer
    Faster Payments by value." Payment Systems Regulator, *2024 APP scam performance data*,
    Feb 2026, p. 4 [S8].
11. Europol's EMMA 8 action identified 8,755 money mules and 222 recruiters and arrested 2,469
    people, with around 1,800 banks and financial institutions taking part. Europol press release,
    5 Dec 2022 [S9].
12. Vendor figure, to be labelled as such: "almost 20% of suspicious calls are made by fraudsters
    who have been identified by another contact center — but not by the current organization".
    Smartnumbers, on the Genesys blog, 31 Oct 2023 [S18].

## What could not be verified

- **Victims per mule account, device or caller number.** No official, academic or vendor source
  with a number was found. The FCA review says mule accounts are reused but gives no count [S1].
- **Share of ATO from repeat versus new infrastructure.** Not found. The vendor contact-centre
  figure in [S18] measures something else.
- **Per-attempt success rate of credential stuffing.** The often-quoted 0.1-2% appears only in
  secondary blogs; no primary source was found, so it is not used.
- **How long banks take to confirm an ATO case**, what share they confirm, and when they freeze
  accounts (W17, W21). Not found.
- **ENISA survey details beyond those quoted** (time between swap and fraud, attack methods by
  share). The report gives incident counts per operator in bands, not rates [S13, pp. 11-12].
- **The denominator of Sift's 0.39%.** The page labels it "Average ATO Rate" without saying of
  what [S25].
- **Genesis Market totals.** The US Department of Justice release could not be read; the NCA's
  combined figure of about 80 million credentials and fingerprints [S26] is used instead of the
  "stolen profiles" count in [S20].
- **Europol EMMA results after EMMA 8**, Pindrop's contact-centre figures and the IC3 ATO figures
  for 2025 that `ato_fraud_domain.md` lists as unverified were not checked. The Cifas H1 2026
  figure it lists (about 40,000 takeover cases, up 5%) is confirmed: "nearly 40,000 cases" and "a
  5% increase" [S5].
- **Azad et al. 2020 ("Taming the Shape Shifter")** on anti-fingerprinting browsers was found in
  search results but not read, so it is not cited.

## Sources

Accessed 12 Dec 2026. Type: O = official, A = academic, V = vendor.

| Id | Type | Publisher, title, date | Where | URL |
|---|---|---|---|---|
| S1 | O | Financial Conduct Authority, *Money mules: mule activity and cashing out findings* (multi-firm review: survey of 35 firms on 2023-2025, and a public-private cell of 22 firms that traced 140 cases), published 23 Sep 2026 | Summary; "What we found: the survey" 1-3; "What we found: the cell" 1, 4, 5; Annex | https://www.fca.org.uk/publications/multi-firm-reviews/money-mules-activity-cashing-out-findings |
| S2 | O | Cifas, *Fraudscape 2025: Reported fraud hits record levels*, 3 Apr 2025 | Press page | https://www.cifas.org.uk/newsroom/fraudscape-2025-record-fraud-levels |
| S3 | O | Cifas, *1,055% surge in unauthorised SIM swaps as mobile and telecoms sector hit hard by rising fraud*, 7 May 2025 | Press page | https://www.cifas.org.uk/newsroom/huge-surge-see-sim-swaps-hit-telco-and-mobile |
| S4 | O | Cifas, *Fraudscape 2026* (2025 data), 12 Mar 2026 | Press page | https://www.cifas.org.uk/newsroom/fraudscape2026 |
| S5 | O | Cifas, *Fraudscape 2026 six-month update* (H1 2026 data), Aug 2026 (the page header says 4 Aug, the text 5 Aug) | Press page | https://www.cifas.org.uk/newsroom/fraudscape-2026-6-month-update |
| S6 | O | UK Finance, *Annual Fraud Report 2026* (2025 data), June 2026 | pp. 15, 31, 32 | https://www.ukfinance.org.uk/system/files/2026-06/UK%20Finance%20Fraud%20Report%202026.pdf |
| S7 | O | European Banking Authority and European Central Bank, *2025 Report on Payment Fraud*, EBA/REP/2025/40, Dec 2025 | pp. 15, 41 (with footnotes 15-16), 45 (Table 1) | https://www.ecb.europa.eu/press/intro/publications/pdf/ecb.ebaecb202512.en.pdf |
| S8 | O | Payment Systems Regulator, *2024 APP scam performance data - before the reimbursement requirement was implemented*, Feb 2026 | pp. 3-4 | https://www.psr.org.uk/media/b50p3mlm/psr-2024-app-scam-performance-data-february-2026.pdf |
| S9 | O | Europol, *2 469 money mules arrested in worldwide crackdown against money laundering* (EMMA 8), 5 Dec 2022, hosted by the European Banking Federation | Press release, pp. 1-2 | https://ebf.eu/sites/default/files/wpuploads/2022/12/PRESS-RELEASE-EC3-EMMA8-FINAL-CLEAN.pdf |
| S10 | O | Europol, *European Money Mule Action leads to 1 803 arrests* (EMMA 7), 1 Dec 2021, hosted by the European Banking Federation | Press release, p. 1 | https://ebf.eu/sites/default/files/wpuploads/2021/12/EMMA-7-press-release-.pdf |
| S11 | O | FBI, Internet Crime Complaint Center, *Criminals Increasing SIM Swap Schemes to Steal Millions of Dollars from US Public*, PSA I-020822-PSA, 8 Feb 2022 | Whole page | https://www.ic3.gov/PSA/2022/PSA220208 |
| S12 | O | CISA and FBI, *Scattered Spider*, advisory AA23-320A, 16 Nov 2023, last revised 29 Jul 2025 | Overview; Reconnaissance, Resource Development, and Initial Access | https://www.cisa.gov/news-events/cybersecurity-advisories/aa23-320a |
| S13 | O | ENISA, *Countering SIM-Swapping*, Dec 2021 | pp. 11, 12, 16, 18 | https://www.enisa.europa.eu/sites/default/files/publications/ENISA_REPORT-Countering_SIM_Swapping.pdf |
| S14 | V | Microsoft Security Blog, *From cookie theft to BEC: Attackers use AiTM phishing sites as entry point to further financial fraud*, 12 Jul 2022 | Blog post | https://www.microsoft.com/en-us/security/blog/2022/07/12/from-cookie-theft-to-bec-attackers-use-aitm-phishing-sites-as-entry-point-to-further-financial-fraud/ |
| S15 | V | Okta Security, *How to Block Anonymizing Services using Okta*, 27 Apr 2024 | Whole page; "TTPs used in Recent Attacks" | https://sec.okta.com/articles/blockanonymizers/ |
| S16 | V | Verizon, *Additional 2025 DBIR research on credential stuffing* (2025, undated page) | Article text; Figure 3 | https://www.verizon.com/business/resources/articles/credential-stuffing-attacks-2025-dbir-research/ |
| S17 | V | Cloudflare, *Password reuse is rampant: nearly half of observed user logins are compromised*, 17 Mar 2025 (data Sep-Nov 2024) | Blog post | https://blog.cloudflare.com/password-reuse-rampant-half-user-logins-compromised |
| S18 | V | Smartnumbers (Matthew Addison), *Combating Phone Fraud in the Contact Center*, on the Genesys blog, 31 Oct 2023; figures attributed to Smartnumbers' own research and platform data | Blog post | https://www.genesys.com/blog/post/combating-contact-center-fraud-on-the-phone-channel |
| S19 | O | Federal Reserve, FedPayments Improvement, *Understanding Account Takeover Fraud* (ATO mitigation toolkit, undated PDF) | PDF pp. 1, 3 | https://fedpaymentsimprovement.org/wp-content/uploads/understanding-account-takeover-fraud.pdf |
| S20 | A | F. Kalantari et al., *Browser Polygraph: Efficient Deployment of Coarse-Grained Browser Fingerprints for Web-Scale Detection of Fraud Browsers*, ACM IMC '24, Nov 2024, doi:10.1145/3646547.3688455 | PDF pp. 1-2 | https://adamdoupe.com/publications/browser-polygraph-imc2024.pdf |
| S21 | A | X. Mi et al., *Resident Evil: Understanding Residential IP Proxy as a Dark Service*, IEEE S&P 2019 | PDF p. 1 (abstract), PDF p. 11 (§ V.A) | https://cse.buffalo.edu/faculty/xmi/files/resi_paper.pdf |
| S22 | A | T. Matthews et al., *"She'll just grab any device that's closer": A Study of Everyday Device & Account Sharing in Households*, ACM CHI '16, doi:10.1145/2858036.2858051 | PDF pp. 1, 4-5 | https://research.google.com/pubs/archive/44670.pdf |
| S23 | A | P. Richter et al., *A Multi-perspective Analysis of Carrier-Grade NAT Deployment*, ACM IMC '16 (arXiv:1605.05606) | PDF pp. 2, 9 | https://arxiv.org/pdf/1605.05606 |
| S24 | A (thesis) | A. Vastel, *Traçage versus Sécurité: Explorer les Deux Facettes des Empreintes de Navigateurs*, PhD thesis, Université de Lille, 2019 (French title, English text); § 3.1 reports the FP-Stalker data, also published as Vastel et al., IEEE S&P 2018 | § 3.1, p. 73 | https://pepite-depot.univ-lille.fr/LIBRE/EDSPI/2019/50376-2019-Vastel.pdf |
| S25 | V | Sift, *Q1 2026 Digital Trust Index: Payment Fraud & ATO* (2025 data, undated page) | "Industry Ranking by Average ATO Rate (2025)" | https://sift.com/index-report-q1-2026 |
| S26 | O | UK National Crime Agency, *Notorious criminal marketplace selling victim identities taken down in international operation*, 5 Apr 2023 | Press page | https://www.nca.gov.uk/news/notorious-criminal-marketplace-selling-victim-identities-taken-down-in-international-operation |

S2 is listed for context: its 2024 figures ("up 76% in 2024, with over 74,000 cases recorded";
"more than 34,000 filings of suspected money mule activity") were read but are not used in the
tables, since S4 has 2025 data. Cifas introduced a dedicated mule filing category in 2025, so mule
counts from different years are not comparable [S1, S4].
