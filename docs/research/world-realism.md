# How realistic is the synthetic world? Attacker infrastructure reuse against real evidence

Research note, 12 Dec 2026. It compares the assumptions of the synthetic world
([`docs/world.md`](../world.md), `world-v1.1`) with published evidence on how account-takeover
(ATO) and fraud campaigns reuse infrastructure across victims. The world exists to measure what
shared memory of confirmed attackers adds, so the question that matters most is whether real
attackers reuse what memory can recall (mule accounts, devices, caller numbers, servers) and
whether genuine customers share the same things.

**This note changes nothing.** Every change it suggests is a **proposal**. A change to the world
must go through the [Changes](../evaluation-protocol.md#changes) section of the evaluation
protocol before the tuning freeze, with its date, its reason and whether any arm result informed
it. No arm result informed this note: no arm, oracle or generator was run for it, no world was
generated, and no wave-3 campaign of a tuning world was looked at. The reasons come only from the
published sources below.

## How the evidence was checked

- Every number below was read in its source on 12 Dec 2026: an HTML page, or a PDF downloaded
  and converted to text, where the page number was checked against the PDF. Page numbers are the
  printed ones. Where only the PDF page is known, it says "PDF p.".
- Quotes are verbatim. A figure derived here from published numbers (an average, for example) is
  marked **derived**.
- Sources are labelled by type: **official** (regulator, central bank, law enforcement, industry
  body statistics), **academic** (peer-reviewed), or **vendor** (company telemetry or marketing,
  with methods that cannot be checked). Vendor figures are used only where nothing else exists, and
  are never the only support for a verdict of "supported".
- Verdicts: **supported** (evidence agrees, at least in kind), **plausible but unquantified** (the
  behaviour is documented but no rate was found), **contradicted** (evidence disagrees). The gap
  says how far the world is from the evidence, as a number where one exists.

## Main findings

1. **Mule reuse is real, but the world puts mule accounts in the wrong place.** The FCA found that
   "some accounts had been used multiple times for mule activity before firms shut them down" [S1].
   That supports cross-victim mule reuse. But in the world every mule is an outside payee that no
   genuine customer ever pays. In reality challenger banks accounted for 33% of the customers that
   the firms in the FCA's survey offboarded as suspected mules in 2025 [S1], and smaller payment
   firms received 34% of UK APP-scam value while handling 19% of Faster Payments value [S8]. A neobank would hold mule
   accounts among its own customers, some with years of genuine history.
2. **Exact recall of a caller number is the weakest of the world's links.** A contact-centre vendor
   reports that withheld numbers make up 2.8% of inbound calls but 58% of suspicious calls, and
   that attackers spoof customers' numbers [S18, vendor]. In the world every attack call shows a
   caller number (the crew's or a fresh one), and none is withheld or spoofed.
3. **The world's SIM swap (A4) is a bank help-desk phone change, not a SIM swap.** Real SIM swaps
   happen at the mobile operator, through social engineering, bribed staff or phishing of operator
   staff [S11]. The bank's registered number does not change; the bank can ask the operator
   whether the SIM changed recently [S13]. In the world the attacker calls the bank and
   changes the number. That puts a caller number, and so a memory link, where a real SIM swap has
   none.
4. **Amounts and speed are realistic; geography is not.** The average fraudulent credit transfer
   in the EEA was EUR 2,155 in 2024 [S7], inside the world's EUR 900-4,900 cash-out range, and the
   world's minutes-to-hours kill chain matches the Federal Reserve's "within hours" [S19] and
   Microsoft's "as little time as five minutes" from session theft to use [S14]. But 40-50% of
   credit-transfer fraud value in the EEA goes to a beneficiary in another country [S7]. In the
   world every cash-out stays in the victim's country.
5. **No public source gives the rates that decide memory's value.** No source found says how many
   victims one mule account, device or caller number serves, or what share of ATO comes from repeat
   infrastructure. The world's reuse probability of 0.5 per piece is a design choice. The only
   related figure is a vendor's: "almost 20%" of suspicious calls come from fraudsters already
   identified by another contact centre [S18, vendor]. If reuse is nearer that than 0.5, memory's
   measurable lift on wave 2 would shrink. A sensitivity run is the honest answer (proposal P4).

## 1. Assumptions against evidence

World sections refer to [`docs/world.md`](../world.md) and parameters to
[`rta/world/world.toml`](../../rta/world/world.toml); `attacks.py` is
[`rta/world/attacks.py`](../../rta/world/attacks.py). Source ids ([S1]...) are listed in
[Sources](#sources).

### Attack volume and money

| # | World assumption | Real-world evidence | Verdict | Gap |
|---|---|---|---|---|
| W1 | About 12% of events are attacks; 16 campaigns against 150 customers in 30 days (intro; § Attacks). | EEA credit-transfer fraud rate "0.002%" by value and volume in 2024 [S7, p. 15]. UK remote-banking fraud: 37,646 cases in 2025 [S6, p. 31]. Cifas: "More than 78,000 facility (account) takeover cases were reported in 2025" in the UK, across sectors [S4]. | Contradicted on purpose, and disclosed in world.md | Orders of magnitude. world.md says so and quotes Sift's 0.39% (not re-checked here). No change proposed. |
| W2 | A cash-out is drawn evenly between EUR 900 and EUR 4,900, from the same sampler as genuine larger payments to new payees (§ Keeping the label out of the data). | "The average value for a fraudulent credit transfer amounted to EUR 2,155" in 2024 [S7, p. 15]. UK remote banking 2025: £104.4m over 37,646 cases [S6, p. 31], about £2,773 per case (**derived**); mobile banking £43.9m over 25,180 cases [S6, p. 32], about £1,743 (**derived**). The Federal Reserve: attackers "avoid triggering alerts by staying within normal transaction patterns, such as typical payment amounts or timing" [S19, PDF p. 3]. | Supported | The averages sit inside the range. The range's mean is EUR 2,900 (**derived**; before the transfer-limit cap), a little above the EBA average. The real distribution is not published. |
| W3 | Every transfer, cash-outs included, goes to a payee in the account's own country (§ Keeping the label: "a transfer's country is the account's own"). | Around 20% of credit-transfer value is cross-border, but cross-border fraud "ranged between 40% and 50% of the total value of credit transfers and 13% and 21% in volume terms" [S7, p. 41]. Europol: mules transfer "the proceeds from their jurisdiction to the criminal's home country" [S9]. The FCA saw international cash-out destinations "South Asia, West Africa and the Middle East" at later hops [S1]. | Contradicted | World: 0% cross-border. EEA: 40-50% of fraud value, 13-21% of fraud volume. |
| W4 | Mule payees are accounts outside the bank. No genuine customer ever pays one, and none is a customer of the bank (§ Oracle check: genuine customers "share recipients with each other, but never with attackers"). | FCA: "Over 230,000 suspected mules were offboarded in 2025"; "Challenger banks accounted for 33% of customers offboarded in 2025"; "45.4% of customer accounts" at retail banks and building societies were "offboarded after more than 2 years", and "we cannot see whether longer-tenure accounts had always been used for mule activity, or whether it happened after a period of legitimate use" [S1]. PSR: "Non-directed PSPs received 34% of total fraud value, despite handling only 19% of consumer Faster Payments by value" [S8, p. 4]. | Contradicted | World: 0 mule accounts among its 150 customers, 0 genuine payments into a mule. Real neobanks hold mule accounts, many with earlier genuine use. world.md already names the missing collisions as a limit. |

### Reuse across victims

| # | World assumption | Real-world evidence | Verdict | Gap |
|---|---|---|---|---|
| W5 | Crews reuse mule payees across victims: the ring pays two mules (M1, M2) across its campaigns, and each crew's wave-1 mule is reused in wave 2 with probability 0.5 (§ Attacks; `attacks.reuse_prob`). | FCA, finding 5, "Repeat mule accounts suggest organised criminal infrastructure": "Some accounts had been used multiple times for mule activity before firms shut them down, and there were accounts across multiple scam and fraud types" [S1]. Funds were "usually cashing out between the second and fifth account" [S1]. Europol EMMA 7: mules laundered money for "sim-swapping, man in the middle attacks, e-commerce fraud and phishing" [S10]. | Supported in kind; rate unquantified | No public figure on victims per mule account was found. FCA: in 2025, 47.1% of offboarded accounts were closed within their first year (55,353 within 3 months) [S1]. Within a 30-day world, reuse is plausible. |
| W6 | In wave 1 the harbor crew calls the help desk about every victim from one caller number; in wave 2 each call reuses it with probability 0.5, otherwise it uses a fresh number (`attacks.py`, `caller()`). A caller number heard about several accounts is a known attack-only sequence (§ Attacks; § Keeping the label, "Known attack-only sequences"). | Smartnumbers (vendor, 2023): "52% of fraudsters have actively targeted multiple contact centers"; "almost 20% of suspicious calls are made by fraudsters who have been identified by another contact center"; "On average, these fraudsters make 26 calls before executing an attack"; "Withheld numbers, which make up only 2.8% of inbound calls, are responsible for a staggering 58% of all suspicious calls"; fraudsters are "spoofing customer numbers" [S18]. | Plausible, but partly contradicted (vendor evidence only) | World: every attack call carries a number, none is withheld or spoofed, and a campaign makes one or two support contacts. Vendor: most suspicious calls withhold the number, and an attack comes after many calls. |
| W7 | Crews reuse a device fingerprint across victims: the ring's phone FP-X, and each crew's device with probability 0.5 in wave 2. Wave 3 uses fresh devices (§ Attacks). | Browser Polygraph (IMC '24): attackers load stolen browser profiles into "anti-detect browsers", which the authors call fraud browsers, "to bypass risk-based authentication and commit ATO fraud". "Genesis Market (through which over 80 million stolen profiles ... were traded before the site was shut down by the FBI in 2023)". "financial institutions are one of the most impacted sectors" [S20, PDF pp. 1-2]. | Plausible for a phone enrolled as an authenticator (A5); optimistic for browser crews | Browser crews can show a new or victim-cloned fingerprint for every victim. No reuse rate was found. The world's A3 already clones the victim's browser string with a new fingerprint. |
| W8 | The static crew relays its phishing proxy (A2) through one rented server, reused in wave 2 with probability 0.5 (§ Attacks; `attacks.py`, `hosting()`). | Microsoft: an AiTM campaign "attempted to target more than 10,000 organizations since September 2021" using "the Evilginx2 phishing kit as their AiTM infrastructure" [S14]. The post lists phishing domains but no hosting providers or IPs, and says nothing on server reuse across victims. | Plausible but unquantified | One kit serves many victims, but how long one server or IP lasts was not found. |
| W9 | Residential-proxy exits sit in the victim's country and ISP, are fresh for each campaign (each stuffing attempt draws its own), and are never recorded as indicators (§ Attacks). | Mi et al. (IEEE S&P 2019) found "6 million RESIP IPs across 230+ countries and 52K+ ISPs" [S21, PDF p. 1] by sending "62 million requests", and warn of "IP churn" [S21, PDF p. 11]. Okta, 2024: "most of the traffic in these credential stuffing attacks appear to originate from the mobile devices and browsers of everyday users, rather than from the IP space of VPS providers" [S15]. | Supported | None. Not remembering proxy exits is the realistic choice. |
| W10 | Wave 2 is six campaigns by repeat crews (each piece reused with probability 0.5); wave 3 is five campaigns on fresh infrastructure (§ Attacks). | No public share of ATO coming from repeat infrastructure was found. The nearest figure is vendor data from contact centres, across organisations: "almost 20%" of suspicious calls come from fraudsters already identified elsewhere [S18]. | Unquantified | The world's mix of repeat and fresh campaigns is a design choice, and the one related figure (about 20%) is below 0.5. See P4. |

### Playbooks and step-up

| # | World assumption | Real-world evidence | Verdict | Gap |
|---|---|---|---|---|
| W11 | Steps follow each other within minutes to hours: the stuffing attacker returns 1-5 hours later, a stolen session is used within 5-60 minutes, and the payee is added and paid within minutes (`attacks.py`, playbooks). | Federal Reserve: "Within hours of stealing login credentials, a criminal can drain a bank account, lock out the legitimate owner and vanish without a trace" [S19, PDF p. 1]. Microsoft: "it took as little time as five minutes after credential and session theft for an attacker to launch" follow-on activity [S14]. | Supported | No measured distribution of step timings was found, as in `ato_fraud_domain.md` § 1. |
| W12 | A4 "SIM swap": the attacker calls the **bank**, support changes the registered phone number, then the attacker resets the password by SMS (`attacks.py`, `_a4`). | FBI: "Criminal actors primarily conduct SIM swap schemes using social engineering, insider threat, or phishing techniques" against the mobile carrier, for example by tricking "the mobile carrier into switching the victim's mobile number" [S11]. ENISA: banks can query the operator, which "checks whether a SIM swap has recently occurred on the customer's MSISDN", with a threshold "(e.g. 24 hours)" [S13, p. 18]; "online banking is the service most affected by fraudulent SIM swapping" [S13, p. 16]. Cifas: "1,055%" rise in unauthorised SIM swaps in 2024, "Nearly 3,000 cases" [S3]; "up 38%" in 2025 [S4]; "402% uplift" in H1 2026 [S5]. | Contradicted in mechanism | In a real SIM swap the bank's registered number stays the same and no call reaches the bank. The world's A4 matches a help-desk contact change instead, which gives it a caller number to remember that a real SIM swap would not have. |
| W13 | A5 help-desk reset: the attacker passes or fails the security questions, support enrols the attacker's phone, then a login and a cash-out follow (`attacks.py`, `_a5`). | CISA/FBI: Scattered Spider actors "convince IT help desk personnel to reset passwords and/or transfer MFA tokens" and "transfer the employee's MFA to a device they control" [S12]. | Supported in kind | The advisory covers corporate help desks, not retail banks. No rates. |
| W14 | The phishing proxy (A2) passes SMS-code and push victims at login but not passkey victims; later it keeps passing SMS step-ups but not push step-ups (`attacks.py`, `ATTACKER_FACTORS`, `VICTIM_MFA`). | Microsoft: "this is not a vulnerability in MFA"; "the attacker gets authenticated to a session on the user's behalf, regardless of the sign-in method the latter uses"; MFA becomes "phish-resistant" with "Fast ID Online (FIDO) v2.0 and certificate-based authentication" [S14]. UK Finance: "social engineering to extract one-time passcodes" is "a prevalent means of compromising credit and debit cards" [S6, p. 15]. | Login: supported. Later step-ups: plausible but unquantified | A fresh SMS code goes to the victim's phone. The attacker needs a new phish or a call to get it, and a caller can also talk a push user into approving. The asymmetry is a modelling choice. |
| W15 | Push bombing (A6): 5-15 denied prompts, then the approval; genuine retries go up to 9 (§ Keeping the label, exceptions). | CISA/FBI: "Sent repeated MFA notification prompts leading to employees pressing the 'Accept' button (also known as MFA fatigue)" [S12]. | Plausible but unquantified | No count of prompts per attack was found. |
| W16 | Credential stuffing: the bots try the victim 1-3 times; each campaign adds 60 failed logins on 20 other accounts; the bots' client is HeadlessChrome on Linux, a stated exception of the label tests (§ Attacks; § Keeping the label, exceptions). | Verizon 2025 DBIR: "the median daily percentage of credential stuffing accounted for 19% of all authentication attempts", 25% in enterprises and 12% in small businesses (n=2,301 organisations); "these types of attacks will only try to authenticate once against a specific user account" [S16]. Okta lists a stuffing user agent that is an ordinary desktop Firefox string, "Mozilla/5.0 (Windows NT 10.0; rv:102.0) Gecko/20100101 Firefox/102.0" [S15]. Cloudflare (vendor): "95% of login attempts involving leaked passwords are coming from bots" [S17]. | Contradicted on volume and client | World: about 120 stuffing failures in a world of about 2,000 events, 3 per account, from a headless client. Real stuffing tries each account once, at a far larger share of logins, from ordinary browser strings. |
| W17 | A campaign is complete once money reaches a mule or the owner is locked out (credential changed, and both phone and email changed). The victim then notices, calls, and the bank freezes the account (§ Attacks; § Keeping the label). | Federal Reserve: "Criminals may change contact information, update passwords, register their own devices or alter authentication preferences"; this "does 'start the clock,' as authorized account holders attempting to log back in will most likely then contact their financial institution" [S19, PDF p. 3]. | Supported | None. |

### Genuine traffic that looks like attacker infrastructure

| # | World assumption | Real-world evidence | Verdict | Gap |
|---|---|---|---|---|
| W18 | Genuine customers share devices (family laptops, households' new laptops, a relative's phone for two parents), office NAT addresses and mobile ranges (§ Keeping the label, shared episodes). | Matthews et al. (CHI '16): "device and account sharing was common", "a median 14 sharing instances per participant over the 21-day study period", and "an average of 42.0% per participant involved phones" [S22, PDF pp. 1, 4-5]. A participant "uses her friends' phones when out" and their browser "to check her accounts" [S22, PDF p. 5]. Richter et al. (IMC '16): "more than 90% of all cellular ASes deploying CGNs" and "17-18% of all Eyeball ASes" [S23, PDF p. 2]. | Supported in kind | No rate for banking specifically. With carrier-grade NAT many unrelated mobile users share one public IPv4 address; the world uses IPv6 ranges, where each customer's mobile addresses come from one of 39 /64 ranges per carrier, so some customers share one. |
| W19 | Six popular recipients (a letting agency, a school, a sports club, a utility) are paid by many customers; flatmates pay one new recipient (§ Keeping the label). | No source quantifying shared payees among one bank's customers was found. | Plausible but unquantified | None measurable. Common payees are ordinary banking (rent, utilities), but their share is unknown. |
| W20 | Half of browser sessions, and a fifth of app sessions, resumed an hour or more later come back with a new fingerprint (§ Keeping the label; `updated_on_resume_share`). | FP-Stalker data (Vastel, 2019): "After one day, at least one transition occurs in 57.35 % of the observed fingerprints. The 90th percentile is observed after 9.8 days"; "22.6% change in less than two days" per browser instance [S24, p. 73]. | Supported for gaps of a day; probably high for gaps of a few hours | The study measures days, not hours. |
| W21 | The analyst confirms 3 of 5 wave-1 campaigns, 24 hours after each campaign's last event (`attacks.confirmed_in_wave1`, `attacks.confirmation_delay_hours`). | No source on how long banks take to confirm an ATO case, or what share they confirm, was found. | Unquantified | None measurable. |

## 2. Proposals for the generator

**These are proposals, not decisions.** Each must go through the evaluation protocol's
[Changes](../evaluation-protocol.md#changes) process before the tuning freeze. That means an entry
with its date and reason, a statement that no arm result informed it (true for every proposal
here; if an arm result is later used to choose between variants, that must be disclosed, as the
`world-v1` entry does), updated golden hashes, and the generator's own label-leak tests passing.
Every new attack attribute needs genuine counterparts, or the shape tests will (rightly) fail. The
reported seeds stay ungenerated.

Order is by how much each change matters to a judge's first question, "would memory help on real
data?", weighed against cost. Each proposal says honestly whether it would make memory look better
or worse.

| # | Proposal | Why (rows above) | Expected effect on memory's measured value |
|---|---|---|---|
| P1 | **Put mule accounts inside the bank, and give some of them a genuine history.** Some mule payees become customers of the bank: an account opened during the month (FCA: EMIs and PIs offboarded most mule accounts within 6 months), or an older account with weeks of genuine activity that starts receiving victims' money. A few genuine customers pay a mule account for ordinary reasons (it sells goods, it is a flatmate's account). The receiving side becomes visible: inbound transfers from several victims, then quick outbound payments. | W4, W5 | **Mixed, and more honest.** Memory gains a new link (a confirmed mule seen again as the *receiver*), but exact recall loses its "never a false positive" property: a genuine customer paying a remembered mule gets flagged. The oracle's zero false positives (§ Oracle check) would end, and revocation and scope governance would finally have something to show. |
| P2 | **Make attack calls realistic: withhold or spoof some numbers.** A share of attack calls comes with no caller number, and some spoof the victim's registered number (so "rang from the registered number" becomes true for an attacker). Genuine calls from withheld numbers exist too. Keep crew-number reuse for the rest. The shares need a source; the only one found is vendor data (2.8% of inbound calls are withheld, against 58% of suspicious ones [S18]). | W6 | **Worse for memory.** Fewer caller-number hits in wave 2 for A5, and the cross-account caller sequence (a known attack-only sequence) weakens. The rules' own "unregistered number" signal weakens too. Memory would have to rely more on scripts and behaviour. |
| P3 | **Split A4 into a real SIM swap and a help-desk contact change.** A real SIM swap needs no call to the bank and no phone change: the attacker resets the password by SMS from a new device while the registered number stays. Give the bank an observable that ENISA describes, a "SIM changed in the last 24 hours" answer from the operator on SMS logins and step-ups, with genuine counterparts (customers who replace a lost SIM). Keep today's A4 as a separately named help-desk contact-change playbook. | W12 | **Worse for memory on SIM swaps.** No caller number exists to remember, so the crew link must come from the mule or the device. Rules gain a strong local signal, so arm A catches more. That is realistic: banks buy the operator check for exactly this reason. |
| P4 | **Report memory's value across reuse rates instead of at one value.** On development worlds only, generate at `reuse_prob` 0.2 and 0.5 and report the oracle's wave-2 lift at each. If the protocol allows, report the frozen arms' lift at both as a description. 0.2 is the order of the only related figure (about 20% of suspicious calls from known fraudsters [S18, vendor]); no source supports 0.5. | W5-W8, W10 | **Shows how much memory's value depends on reuse.** At 0.2 the measurable lift on wave 2 will be smaller. Saying so up front is stronger with expert judges than one favourable number. This changes no reported world if it stays on development seeds. |
| P5 | **Make credential stuffing look like real stuffing.** Draw the bots' client from ordinary browser strings, not HeadlessChrome on Linux; try each account once, not three times; spread more attempts over more accounts (one try each). The label tests' bot exception can then go. | W16 | **Neutral for memory.** Proxies are not remembered, so stuffing gives memory nothing either way. The rules of every arm lose a free giveaway on A1. If that changes the gap between arm A and the memory arms, it is a side effect in the hoped direction and must be disclosed like `world-v1`. |
| P6 | **Send some cash-outs abroad.** A share of mule payees sit in another EEA or non-EEA country, and so do some genuine payments (savings abroad, family, travel). EBA: 40-50% of credit-transfer fraud value is cross-border. The shape tests then check that the destination country, compared with home, is never attack-only. | W3 | **Neutral to slightly worse for memory.** It adds a non-memory signal that rules can use. Realism gain for judges is large for a "fictional EU neobank". |
| P7 | **Let browser crews rotate or clone fingerprints.** The static crew shows a new fingerprint per victim in some campaigns, or the victim's own browser string with a new fingerprint (as A3 does), the way fraud browsers do. Physical phones enrolled through support (A5, ring phone FP-X) keep being reused. | W7 | **Worse for memory on credential crews.** Fewer exact device hits; value moves to mule and behaviour recall. |
| P8 | **Add reconnaissance calls.** A crew calls about some accounts days before it attacks them (balance questions, security-question attempts) from its number, and sometimes about accounts it never attacks. Genuine customers make similar calls. | W6 | **Better for memory**, and for arm A's cross-account joins. It favours the hoped direction, so it must be paired with P2 and disclosed as such. Lowest priority for that reason. |
| P9 | **Re-check two benign rates against their sources.** The fingerprint drift on resumes of a few hours (W20: the study measures days), the counts of shared episodes (three of each kind) and the six shared recipients (W18, W19) are design choices without a banking source. Keep them, but say so in world.md. | W18-W20 | No change to memory's value; documentation only. |

What would make memory look worse, in short: P1 (memory false positives), P2, P3, P4 at 0.2, and
P7. What would make it look better: P8. A world with P1-P3 and P7 would give memory less to recall
exactly and more chances to recall wrongly. That is the world in which governance (confirmation
status, scope, revocation) has to earn its place, which is the project's claim.

## 3. Quotable facts for the README and video

Each line is verbatim or a plain restatement of one quoted number, with its source.

1. "Over 230,000 suspected mules were offboarded in 2025, up from around 185,000 in 2023." FCA,
   *Money mules: mule activity and cashing out findings*, 23 Sep 2026, Summary [S1].
2. "Some accounts had been used multiple times for mule activity before firms shut them down." FCA,
   same review, finding 5 of the cell [S1].
3. Challenger banks accounted for 33% of the customers offboarded as suspected mules in 2025. FCA,
   same review, Annex, "Money mules offboarded" [S1].
4. Stolen money was "usually cashing out between the second and fifth account." FCA, same review,
   cell finding 1 [S1].
5. "The average value for a fraudulent credit transfer amounted to EUR 2,155" in 2024. EBA and ECB,
   *2025 Report on Payment Fraud*, EBA/REP/2025/40, p. 15 [S7].
6. In the EEA, cross-border credit-transfer fraud "ranged between 40% and 50% of the total value",
   while only around 20% of credit-transfer value is cross-border. EBA and ECB, same report, p. 41
   [S7].
7. "Within hours of stealing login credentials, a criminal can drain a bank account, lock out the
   legitimate owner and vanish without a trace." Federal Reserve, FedPayments Improvement,
   *Understanding Account Takeover Fraud*, PDF p. 1 [S19].
8. "It took as little time as five minutes after credential and session theft for an attacker to
   launch" follow-on activity. Microsoft Security Blog, 12 Jul 2022 [S14].
9. Unauthorised SIM swaps reported to Cifas rose 1,055% in 2024, to nearly 3,000 cases. Cifas,
   7 May 2025 [S3].
10. "Non-directed PSPs received 34% of total fraud value, despite handling only 19% of consumer
    Faster Payments by value." Payment Systems Regulator, *2024 APP scam performance data*,
    Feb 2026, p. 4 [S8].
11. Europol's EMMA 8 action identified 8,755 money mules and 222 recruiters and arrested 2,469
    people, with around 1,800 banks and financial institutions taking part. Europol press release,
    5 Dec 2022 [S9].
12. Vendor figure, to be labelled as such: "almost 20% of suspicious calls are made by fraudsters
    who have been identified by another contact center." Smartnumbers, reposted by Genesys,
    31 Oct 2023 [S18].

## What could not be verified

- **Victims per mule account, device or caller number.** No official, academic or vendor source
  with a number was found. The FCA review says mule accounts are reused but gives no count [S1].
- **Share of ATO from repeat versus new infrastructure.** Not found. Only the vendor contact-centre
  figure in [S18] is related.
- **Per-attempt success rate of credential stuffing.** The often-quoted 0.1-2% appears only in
  secondary blogs; no primary source was found, so it is not used.
- **How long banks take to confirm an ATO case**, and what share they confirm (W21). Not found.
- **ENISA survey details beyond those quoted** (time between swap and fraud, attack methods by
  share). The report gives counts per operator in bands, not rates [S13, pp. 11-12].
- **Sift's 0.39% fintech ATO rate** is quoted in world.md and was not re-checked here.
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
| S1 | O | Financial Conduct Authority, *Money mules: mule activity and cashing out findings* (multi-firm review: survey of 35 firms, cell of 22 firms tracing 140 cases), published 23 Sep 2026 | Summary; "What we found: the survey" 1-3; "What we found: the cell" 1, 4, 5; Annex | https://www.fca.org.uk/publications/multi-firm-reviews/money-mules-activity-cashing-out-findings |
| S2 | O | Cifas, *Fraudscape 2025: Reported fraud hits record levels*, 3 Apr 2025 | Press page | https://www.cifas.org.uk/newsroom/fraudscape-2025-record-fraud-levels |
| S3 | O | Cifas, *1,055% surge in unauthorised SIM swaps as mobile and telecoms sector hit hard by rising fraud*, 7 May 2025 | Press page | https://www.cifas.org.uk/newsroom/huge-surge-see-sim-swaps-hit-telco-and-mobile |
| S4 | O | Cifas, *Fraudscape 2026* (2025 data), 12 Mar 2026 | Press page | https://www.cifas.org.uk/newsroom/fraudscape2026 |
| S5 | O | Cifas, *Fraudscape 2026 six-month update* (H1 2026 data), Aug 2026 (the page header says 4 Aug, the text 5 Aug) | Press page | https://www.cifas.org.uk/newsroom/fraudscape-2026-6-month-update |
| S6 | O | UK Finance, *Annual Fraud Report 2026* (2025 data), June 2026 | pp. 15, 31, 32 | https://www.ukfinance.org.uk/system/files/2026-06/UK%20Finance%20Fraud%20Report%202026.pdf |
| S7 | O | European Banking Authority and European Central Bank, *2025 Report on Payment Fraud*, EBA/REP/2025/40, Dec 2025 | pp. 15, 41 | https://www.ecb.europa.eu/press/intro/publications/pdf/ecb.ebaecb202512.en.pdf |
| S8 | O | Payment Systems Regulator, *2024 APP scam performance data - before the reimbursement requirement was implemented*, Feb 2026 | p. 4 (Key takeaways) | https://www.psr.org.uk/media/b50p3mlm/psr-2024-app-scam-performance-data-february-2026.pdf |
| S9 | O | Europol, *2 469 money mules arrested in worldwide crackdown against money laundering* (EMMA 8), 5 Dec 2022, hosted by the European Banking Federation | Press release, p. 1-2 | https://ebf.eu/wp-content/uploads/2022/12/PRESS-RELEASE-EC3-EMMA8-FINAL-CLEAN.pdf |
| S10 | O | Europol, *European Money Mule Action leads to 1 803 arrests* (EMMA 7), 1 Dec 2021, hosted by the European Banking Federation | Press release, p. 1 | https://ebf.eu/wp-content/uploads/2021/12/EMMA-7-press-release-.pdf |
| S11 | O | FBI, Internet Crime Complaint Center, *Criminals Increasing SIM Swap Schemes to Steal Millions of Dollars from US Public*, PSA I-020822-PSA, 8 Feb 2022 | Whole page | https://www.ic3.gov/PSA/2022/PSA220208 |
| S12 | O | CISA and FBI, *Scattered Spider*, advisory AA23-320A, 16 Nov 2023, last revised 29 Jul 2025 | Overview; Reconnaissance, Resource Development, and Initial Access | https://www.cisa.gov/news-events/cybersecurity-advisories/aa23-320a |
| S13 | O | ENISA, *Countering SIM-Swapping*, Dec 2021 | pp. 11, 12, 16, 18 | https://www.enisa.europa.eu/sites/default/files/publications/ENISA_REPORT-Countering_SIM_Swapping.pdf |
| S14 | V | Microsoft Security Blog, *From cookie theft to BEC: Attackers use AiTM phishing sites as entry point to further financial fraud*, 12 Jul 2022 | Blog post | https://www.microsoft.com/en-us/security/blog/2022/07/12/from-cookie-theft-to-bec-attackers-use-aitm-phishing-sites-as-entry-point-to-further-financial-fraud/ |
| S15 | V | Okta Security, *How to Block Anonymizing Services using Okta*, 27 Apr 2024 | Whole page; "TTPs used in Recent Attacks" | https://sec.okta.com/blockanonymizers |
| S16 | V | Verizon, *Additional 2025 DBIR research on credential stuffing* (2025, undated page) | Article text; Figure 3 | https://www.verizon.com/business/resources/articles/credential-stuffing-attacks-2025-dbir-research/ |
| S17 | V | Cloudflare, *Password reuse is rampant: nearly half of observed user logins are compromised*, 17 Mar 2025 (data Sep-Nov 2024) | Blog post | https://blog.cloudflare.com/password-reuse-rampant-half-user-logins-compromised |
| S18 | V | Smartnumbers (Matthew Addison), *Combating Phone Fraud in the Contact Center*, reposted on the Genesys blog, 31 Oct 2023; figures attributed to Smartnumbers' own research and platform data | Blog post | https://genesys.com/blog/post/combating-contact-center-fraud-on-the-phone-channel |
| S19 | O | Federal Reserve, FedPayments Improvement, *Understanding Account Takeover Fraud* (ATO mitigation toolkit, undated PDF) | PDF pp. 1, 3 | https://fedpaymentsimprovement.org/wp-content/uploads/understanding-account-takeover-fraud.pdf |
| S20 | A | F. Kalantari et al., *Browser Polygraph: Efficient Deployment of Coarse-Grained Browser Fingerprints for Web-Scale Detection of Fraud Browsers*, ACM IMC '24, Nov 2024, doi:10.1145/3646547.3688455 | PDF pp. 1-2 | https://adamdoupe.com/publications/browser-polygraph-imc2024.pdf |
| S21 | A | X. Mi et al., *Resident Evil: Understanding Residential IP Proxy as a Dark Service*, IEEE S&P 2019 | PDF p. 1 (abstract), PDF p. 11 (§ V.A) | https://cse.buffalo.edu/faculty/xmi/files/resi_paper.pdf |
| S22 | A | T. Matthews et al., *"She'll just grab any device that's closer": A Study of Everyday Device & Account Sharing in Households*, ACM CHI '16, doi:10.1145/2858036.2858051 | PDF pp. 1, 4-5 | https://research.google.com/pubs/archive/44670.pdf |
| S23 | A | P. Richter et al., *A Multi-perspective Analysis of Carrier-Grade NAT Deployment*, ACM IMC '16 (arXiv:1605.05606) | PDF p. 2 | https://arxiv.org/pdf/1605.05606 |
| S24 | A | A. Vastel, *Traçage versus Sécurité: Explorer les Deux Facettes des Empreintes de Navigateurs*, PhD thesis, Université de Lille, 2019 (French title, English text); § 3.1 reports the FP-Stalker data (published as Vastel et al., IEEE S&P 2018) | § 3.1, p. 73 | https://pepite-depot.univ-lille.fr/LIBRE/EDSPI/2019/50376-2019-Vastel.pdf |

S2 is listed for context: its 2024 figures ("up 76% in 2024, with over 74,000 cases recorded"; "more than 34,000 filings of
suspected money mule activity") were read but are not used in the tables, since S4 has 2025 data.
Cifas changed its mule filing category in 2025, so mule counts from different years are not
comparable [S1, S4].
