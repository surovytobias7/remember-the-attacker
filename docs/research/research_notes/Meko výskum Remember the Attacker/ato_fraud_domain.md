# ATO Fraud Detection Domain: Kill Chain, Industry & Research Approaches, Data, and Evaluation (for "Remember the Attacker")

Research date: 2026-12-08. Search budget was limited (~15 tool calls), so some vendor and dataset questions are logged as Gaps rather than answered. Background-knowledge items not verified in this session are explicitly marked "UNVERIFIED" and placed in Gaps.

---

## 1. ATO kill chain in 2025–2026: steps, sequences, timings, and per-channel signals

### Takeaway
ATO is a multi-step process: credential acquisition (stuffing, phishing/AiTM, infostealers, SIM swap, help-desk social engineering), then a clean-looking login, then account changes that lock out the owner (email/phone/password/MFA), then new payee and money movement. Sources consistently say the strongest signal is the *combination* of individually plausible events within a short window, and that the cash-out stage gives the clearest signals but is also the latest. That supports the brief's "shared memory across channels" idea.

### Cited Findings
**Scale (mark: vendor/aggregator figures; methodologies differ)**
- Javelin 2026 Identity Fraud Study (as reported): 6 million U.S. consumers had an existing account taken over in 2025, up 18% from 5.1M in 2024. ATO losses were >$15B, and Javelin ranks it the costliest fraud category it tracks. — [All About Cookies summary of Javelin](https://allaboutcookies.org/account-takeover-costliest-fraud-type)
- Sift Q1 2026 Digital Trust Index: 21% of consumers reported an ATO in the past year (survey of 1,065 US adults, Feb 2026). Sift-network 2025 ATO attack rates by industry: Internet & Software 0.99%, Digital Commerce 0.82%, Travel & Ticketing 0.82%, Finance & Fintech 0.39%. ATO rates peaked early 2025 and were linked to credential-based campaigns. 2FA adoption in Q4 2025 was +3.8% vs Q1 2025. — [Sift Q1 2026 Digital Trust Index](https://sift.com/index-report-q1-2026/)
- Verizon 2025 DBIR (data year 2024, so slightly older): credential abuse (22%) and vulnerability exploitation (20%) were the leading initial access vectors. — [Verizon 2025 DBIR credential stuffing article](https://www.verizon.com/business/resources/articles/credential-stuffing-attacks-2025-dbir-research/); [SecurityWeek on 2025 DBIR](https://www.securityweek.com/inside-the-verizon-2025-dbir-five-trends-that-signal-a-shift-in-the-cyber-threat-economy/)
- Infostealers (2025 DBIR as summarized by SpyCloud): 46% of compromised devices holding corporate logins were non-managed. 54% of ransomware victims had credentials previously exposed in infostealer logs. Recommended remediation includes invalidating active session cookies after infection (SpyCloud commentary, not the DBIR itself). — [SpyCloud on 2025 DBIR](https://spycloud.com/blog/verizon-2025-data-breach-report-insights)
- A SecurityWeek piece reportedly says the 2026 DBIR finds vulnerability exploitation overtook credential abuse. This came up in search results and was **not verified** against Verizon's own release. — [SecurityWeek](https://www.securityweek.com/inside-the-verizon-2025-dbir-five-trends-that-signal-a-shift-in-the-cyber-threat-economy/)

**Help-desk social engineering / SIM swap (Scattered Spider / UNC3944 / Octo Tempest)**
- Scattered Spider used help-desk impersonation and MFA bypass to gain admin access to Okta, AWS and Office 365. Related techniques include SIM swapping and vishing. — [MITRE ATT&CK G1015](https://attack.mitre.org/groups/G1015/)
- Playbook: research employees (LinkedIn, social media) → call the help desk impersonating the employee with a plausible backstory → ask for a password/MFA reset or an MFA enrollment link for a "new phone" → use self-service reset → move fast. — [The Hacker News, June 2025](https://thehackernews.com/2025/06/scattered-spider-understanding-help.html); [Infosecurity Magazine on UK retailer attacks](https://www.infosecurity-magazine.com/blogs/scattered-spider-retailers/)
- Google/Mandiant hardening guidance for UNC3944: move away from SMS, phone and email as authentication factors, use number matching instead of simple push approval, and require stronger identity verification at the help desk. — [Google Cloud UNC3944 hardening](https://cloud.google.com/blog/topics/threat-intelligence/unc3944-proactive-hardening-recommendations)
- Caveat: a help-desk call alone does not prove Scattered Spider was involved. Attribution needs more evidence. (Noted in search results about Flare's analysis. Primary page not fetched.)

**Sequence and timing (banking ATO)**
- Federal Reserve FedPayments Improvement materials describe an ATO lifecycle. Criminals can drain an account and lock out the owner within hours of stealing credentials. Attackers often change the password or registered email to lock out the owner. The cash-out stage (new recipients, rapid withdrawals) often gives the clearest signals. A worked example shows $30,000 outflow in one hour against a $1,000 normal monthly outflow. — [Fed: Understanding ATO fraud](https://fedpaymentsimprovement.org/wp-content/uploads/understanding-account-takeover-fraud.pdf); [Fed: ATO lifecycle infographic](https://fedpaymentsimprovement.org/wp-content/uploads/infographic-account-takeover-fraud-lifecycle.pdf); [Fed: Considerations to prevent/detect ATO](https://fedpaymentsimprovement.org/wp-content/uploads/considerations-financial-institutions-prevent-detect-account-takeover-fraud.pdf); [Fed: ATO detection by channel](https://fedpaymentsimprovement.org/wp-content/uploads/account-takeover-fraud-detection-prevention-channel.pdf)
- J.P. Morgan behavioral-monitoring example: a burst of 5 payments in 15 minutes against a baseline of 1–2 per hour, at an unusual time. The response was a verification call, a credential reset and cancelled payments. — [J.P. Morgan: ATO behavioral monitoring](https://www.jpmorgan.com/insights/payments/security-trust/account-takeover-behavioral-monitoring)
- Industry guidance says to score events together. A password reset from an unfamiliar device, a new MFA enrollment, a new mailbox rule and a payment to a first-time beneficiary should raise risk together, even if each looks plausible alone. A commonly cited 5-step timeline: phished password + OTP → clean login → password/email/phone/authenticator change → new payee → funds out to several recipients. The detection window is a new device making a sensitive change within minutes of login. (Secondhand. Reportedly derived from FBI materials, PSA I-112525-PSA, which was not fetched. Timings are illustrative, not measured.) — [Adaptive Security: ATO detection](https://www.adaptivesecurity.com/blog/account-takeover-detection); [MojoAuth holiday 2026 login fraud](https://mojoauth.com/blog/holiday-2026-login-fraud-what-last-season-predicts)
- Group-IB knowledge-hub overview of ATO stages and methods. — [Group-IB: Account takeover](https://www.group-ib.com/resources/knowledge-hub/account-takeover/)

### Inferences
- **Canonical playbooks the generator should cover**, with signals by channel (L = login, D = device, T = transaction, S = support):
  1. **Credential stuffing → ATO**: L: many failed logins across many accounts from a small set of ASNs/IPs (often residential proxies), with low per-account velocity; then one success. D: new device fingerprint, headless or rare UA. T: small "test" transfer or card-verification charge, then new payee, then larger transfers. S: usually none.
  2. **AiTM phishing (MFA-bypassing proxy)**: L: successful login *with* correct MFA, but from a hosting/VPS ASN or an IP far from the user. Session token later reused from another IP. D: new device. T: payee add within minutes. S: none, or the victim later calls in.
  3. **Infostealer session-cookie replay**: L: **no login event at all**. A valid session appears from a new IP/ASN with the same UA string but a different fingerprint entropy. This is the hard case for login-only agents and the best showcase for cross-agent memory (the device agent sees fingerprint drift, the transaction agent sees an unusual payee).
  4. **SIM swap → SMS-OTP reset**: S: call to the carrier/bank about a "lost phone" (in the bank's world: a phone-number change request or a "can't receive SMS" complaint). L: password reset via SMS OTP from a new device. D: new device + phone number changed. T: payee add + cash-out. Benign look-alike: a real new phone.
  5. **Help-desk social engineering (Scattered-Spider style)**: S: caller passes KBA, asks for an MFA reset or email change, urgency cues, may call several times or across agents. L: first login on a new authenticator within minutes. D: MFA device enrollment. T: payee/limit change → cash-out.
  6. **MFA fatigue / push bombing**: L: password correct, many push prompts in a short burst, finally approved at an odd hour. D: new device. T: payee add.
  7. **Fraud ring / mule network** (cross-account): several victims' accounts send money to the same small set of new payee IBANs, or share a device fingerprint, IP subnet, or support-call phone number.
- **"Takeover completion" should be defined operationally** as the first irreversible harmful step: either (a) money leaves to an attacker-controlled payee above a threshold, or (b) the owner is locked out (email or phone changed **and** password/MFA reset). "Steps early" = number of attack-chain events between the first non-allow decision (step-up/hold/block) and that completion event.
- Time scales for the generator: stuffing → success over hours to days. Success → account change in minutes. Account change → payee in minutes to an hour. Test transaction → cash-out in minutes to hours. Also include a "low-and-slow" variant spread over days, to beat window-based rules.

### Gaps
- No primary, statistically measured distribution of inter-step timings for ATO was found. The "minutes" timelines are illustrative. FBI PSA I-112525-PSA was not fetched.
- FBI IC3 2025 ATO complaint numbers (~4,700 complaints, $359.7M) and Cifas UK H1 2026 figures (~40,000 facility/account takeover cases, +5%) appeared only in aggregator search snippets. Not verified at the primary source.
- No 2026 Microsoft or Okta threat report on help-desk social engineering was fetched (Octo Tempest naming is UNVERIFIED in this session).

---

## 2. Industry detection approaches and vendor AI/agent features (2025–2026): strengths and gaps

### Takeaway
Industry practice is risk-based authentication: device fingerprinting, behavioral biometrics, velocity rules, graph/link analysis and consortium data feed a score that maps to allow / step-up / hold / block. In 2025–2026 vendors added LLM "agents" mostly for **analyst operations** (investigation, summarization, SAR drafting, rule tuning) and for **detecting AI agents** in sessions. None of the sources describe cross-channel detector agents that share a persistent memory of attacker patterns with per-decision traces. That is the open space this project can target. Vendor claims are mostly marketing, with no independent validation.

### Cited Findings
- **Feedzai Farol** (launched at Feedzai Fusion London, 2026): an agent inside RiskOps Studio that does rule analysis, case data retrieval, alert summaries and draft SARs, with audit trails and autonomous execution. Feedzai says 68% of financial institutions are testing agentic AI, but most deployments fail to deliver efficiency because third-party models are cut off from real-time transaction data. — [The Paypers](https://thepaypers.com/fraud-and-fincrime/news/feedzai-launches-farol-agent-to-speed-up-fraud-investigations); [FinTech Global](https://fintech.global/2026/09/28/feedzais-farol-agent-takes-aim-at-rising-fraud-costs/); [A-Team Insight](https://a-teaminsight.com/briefs/feedzai-adds-farol-agent-for-fraud-rules-investigations-and-sar-drafting/)
- **Sardine**: a suite of specialist agents (Anomaly Detection, Data Analyst, Graph Analyst, OSINT Search, Rule Assistant). Vendor anecdote: a crypto on-ramp spike was investigated in under 20 minutes. Sardine argues that narrow, well-documented agents beat one broad agent with a vague prompt. It also published a fraud-ring case using agentic AI and has a dedicated ATO page. — [Sardine: AI agents for fraud ops](https://www.sardine.ai/blog/AI-agents-for-fraud-operations); [Sardine: agentic AI for fraud](https://www.sardine.ai/agentic-ai-for-fraud); [Sardine: 150k fraud ring](https://www.sardine.ai/blog/exposing-150k-fraud-ring-agentic-ai); [Sardine ATO](https://www.sardine.ai/ato); $70M raise — [PYMNTS](https://www.pymnts.com/?p=2455523)
- **BioCatch AiRE** (Agentic AI Risk Essentials, launched 10 Nov 2026): uses continuous session monitoring and behavioral biometrics to detect AI agents in banking sessions before money moves. A BioCatch survey of 1,440 banking leaders says 80% have already seen attacks using agentic AI (vendor survey). — [BioCatch press release](https://www.biocatch.com/press-release/biocatch-launches-agentic-ai-detection); [FinTech Global](https://fintech.global/2026/11/11/biocatch-moves-to-unmask-ai-agents-before-money-moves/)
- **SEON** (late 2026): approve trusted AI agents in real time and step up verification when the same agent tries an unusually large withdrawal. Supports Web Bot Auth signatures. **Oscilar** launched AI-agent detection in web sessions on the same day. — [ID Tech Wire](https://idtechwire.com/new-launches-from-oscilar-seon-vouched-and-sailpoint-put-ai-agent-checks-inside-existing-fraud-and-access-tools/); SEON/BioCatch/Entersekt platform updates (Nov 2025) — [Biometric Update](https://www.biometricupdate.com/202511/seon-biocatch-entersekt-update-platforms-with-adaptable-tools-to-fight-fraud)
- Feedzai's own framing ("models cut off from real-time transaction data") points to fragmented, siloed data as a recognized industry pain. — [FinTech Global](https://fintech.global/2026/09/28/feedzais-farol-agent-takes-aim-at-rising-fraud-costs/)
- Fed guidance organizes ATO detection by channel (online, mobile, call center, etc.), which implies channel-specific controls. — [Fed: ATO detection by channel](https://fedpaymentsimprovement.org/wp-content/uploads/account-takeover-fraud-detection-prevention-channel.pdf)

### Inferences
- **Positioning for judges**: vendors use agents (1) *after* the alert, for analyst productivity, or (2) to classify *the session actor* (human vs AI agent). The project's pitch, "detector agents per channel that write risk signals and confirmed attacker patterns into a shared memory and reuse them on later campaigns, with a trace for every decision," sits between those and can be framed as an "explainable cross-channel memory layer."
- Weaknesses to name (frame as commonly cited problems, not proven facts about any specific vendor): siloed channels, especially the support/call-center channel, which is rarely joined with login and transaction telemetry. Opaque single scores without reasons a human can read. Rules that need manual tuning. No institutional memory of past campaigns beyond static blocklists. LLM agents that summarize but don't act in-line.
- The decision space should mirror industry practice: **allow / step-up (OTP, passkey, biometric, callback) / hold (delay payment or lock profile changes pending review) / block**. "Hold" is important for ATO because it stops cash-out without blocking the user.

### Gaps
- No 2025–2026 AI-agent feature information was retrieved for **Sift** (beyond the DTI report), **Featurespace/Visa**, **Castle**, **Arkose Labs**, **Unit21**, **Alloy** or **Persona**. From background knowledge (UNVERIFIED): Visa announced its acquisition of Featurespace in 2024. Sift, Unit21 and Alloy have marketed AI/LLM assistants for analysts. The final report should not make claims about these without checking.
- No independent (non-vendor) evaluation of any vendor's agentic product was found.

---

## 3. Academic and open-source work on LLM / multi-agent fraud detection and explainable alerts (2023–2026)

### Takeaway
LLM multi-agent fraud work exists, but most of it uses tabular or document data, single-event classification, or post-alert investigation. None of the work found models a **cross-channel event stream with shared persistent memory for ATO**. Typical weaknesses: proprietary or unclear data, no ablation of memory, little false-positive or friction accounting, and headline F1 numbers on easy benchmarks. Recent arXiv work on **shared-memory governance and memory security** is directly relevant to the Meko angle and to threats like memory poisoning.

### Cited Findings
- **SAGE** (arXiv 2606.08146, June 2026): an LLM-driven self-reflective agentic framework for *tabular* fraud detection, with three sequential LLM agents (the first is a Profiling Agent that builds a "Data Diagnostic Tree"). Reports an average +40.86% F1 over baselines across 5 datasets and 5 LLM backbones. Code on GitHub. — [arXiv 2606.08146](https://arxiv.org/html/2606.08146v1)
- **FAA framework** (arXiv 2506.11635, Shuster, Zaloof, Shabtai, Puzis, June 2025): a multimodal-LLM "fraud analyst assistant" for credit-card fraud *investigations* (planning, evidence collection, code execution, vision). Evaluated on 500 investigations, averaging 7 steps each. The abstract claims "reliable and efficient" investigations and gives no data provenance in the abstract. A search summary also claimed 98–99% F1, but the abstract fetch did not confirm it. **Treat as unverified.** — [arXiv 2506.11635](https://arxiv.org/abs/2506.11635v1)
- **AuditAgent** (arXiv 2510.00156): expert-guided multi-agent reasoning for cross-document fraud evidence in multi-year financial filings (ACM ICAIF 2025). — [arXiv 2510.00156](https://arxiv.org/html/2510.00156v1)
- **AgentDroid** (arXiv 2503.12163): multi-agent LLM tool that detects fraudulent Android apps from multimodal data. — [arXiv 2503.12163](https://arxiv.org/html/2503.12163v2)
- **MultiAgentFraudBench** (arXiv 2511.06448, Nov 2025): a benchmark for *colluding* LLM agents committing financial fraud on social platforms (attack simulation, not detection). Code: github.com/zheng977/MutiAgent4Fraud. — [arXiv 2511.06448](https://arxiv.org/html/2511.06448v1)
- **Low-latency fraud layer for LLM agents** (arXiv 2605.01143, May 2026): 42 structured features + XGBoost run before an agent executes a sensitive action, reported >9x faster than LLM-based detectors. — [arXiv 2605.01143](https://arxiv.org/html/2605.01143v1)
- **Governed Shared Memory for Multi-Agent LLM Systems** (arXiv 2606.24535): proposes scoped retrieval, provenance tracking and policy-governed propagation, with four governance dimensions (scope, time, provenance, propagation) and a production service "MemClaw". — [arXiv 2606.24535](https://arxiv.org/pdf/2606.24535)
- **"Whose Credential Is It?"** (arXiv 2610.25707): when shared agent memory presented a foreign credential as the user's own, seven agents used it in 80–94% of runs and modified the victim's account in up to 43%. Recommends recording owner attribution in memory. — [arXiv 2610.25707](https://arxiv.org/pdf/2610.25707)
- **Survey on long-term memory security in LLM agents** (arXiv 2604.16548): attacks, defenses and governance across the memory lifecycle. — [arXiv 2604.16548](https://arxiv.org/pdf/2604.16548)
- Travel-planning multi-agent reliability under fraud (arXiv 2505.16557). — [arXiv 2505.16557](https://arxiv.org/pdf/2505.16557)

### Inferences
- **Weaknesses to avoid (and to point out in the pitch)**: single-event tabular framing (no sequence), no "before completion" metric, no shared-memory ablation, no friction cost, unclear dataset provenance, and LLM-only pipelines that are slow and costly (the 2605.01143 result supports a hybrid: cheap features/rules first, LLM only on escalations).
- The memory-governance papers give a ready design vocabulary for the project's memory layer: every memory item should carry **scope** (account / ring / global), **provenance** (which agent, which event IDs), **time/TTL/decay**, and **confirmation status** (suspected vs confirmed). Write-access rules guard against attacker-induced **memory poisoning** (e.g., attacker behavior trying to get "trusted device" written into memory). Mentioning this as a threat-model item is a credible differentiator.
- Explainability pattern: each decision trace = (event) → (signals each agent computed) → (memory items read, with provenance) → (rule/LLM rationale) → (decision + counterfactual: "would have been allow without memory item M").

### Gaps
- No GitHub or hackathon project combining multi-agent LLMs + shared memory + ATO detection was found in one search. This suggests (but does not prove) novelty.
- How SAGE and FAA handled data leakage and false-positive costs was not checked (full papers not read).

---

## 4. Public datasets usable for realism or as a base

### Takeaway
No public dataset combines login, device, transaction and support events per account with labeled multi-step ATO. The **RBA login dataset (Wiefling et al., CC BY 4.0)** is the best realism source for the login/device side (IP/ASN/UA/RTT distributions plus ATO flags). Transaction simulators (PaySim, BankSim, Sparkov) can inspire amount and time distributions. A **custom generator is required**, with distribution parameters borrowed from these.

### Cited Findings
- **RBA dataset** (das-group): >33M login attempts, >3.3M users, from a large Norwegian SSO service (original data Feb 2020–Feb 2021, so older data). Fields: IP, Country, Region, City, ASN, User Agent, OS name+version, Browser name+version, Device Type, User ID, Login Timestamp, RTT (ms), Login Successful, **Is Attack IP**, **Is Account Takeover** (labeled by the service's incident response team). License **CC BY 4.0**, and users must cite the ACM TOPS 2022 paper. Caveats: values are plausible but artificial (IPs and UAs generated from public data, timestamps randomized, some unrealistic ASNs ≥500,000 and 10.0.0.0/8 IPs, 1,526 unparseable UAs). The authors warn against production use. — [GitHub das-group/rba-dataset](https://github.com/das-group/rba-dataset); [Zenodo record](https://zenodo.org/record/6782156)
- The underlying paper reports 3.3M users and 31.3M login attempts over >1 year (vs "33M" in the dataset description). — [arXiv 2206.15139](https://arxiv.org/pdf/2206.15139.pdf); DOI 10.1145/3546069 — [riskbasedauthentication.org](https://www.riskbasedauthentication.org/analysis/largescale/)
- **PaySim**: synthetic mobile-money transactions based on a sample of real transactions from a mobile money service in an African country. The Kaggle version is scaled to 1/4 of the original. The authors ask for citation. License value not confirmed in this session. — [Kaggle mirror ealaxi/paysim1 (Baselight)](https://baselight.app/u/kaggle/dataset/ealaxi_paysim1); [PaySim simulator fork](https://github.com/final12/PaySim); [Mendeley: Synthetic Mobile Money Transaction Dataset](https://data.mendeley.com/datasets/zhj366m53p)

### Inferences
- Recommended use: **do not ingest raw external data** (size, license friction, no cross-channel linkage). Instead, *borrow marginal distributions* (hour-of-day login curve, share of failed logins, UA/OS mix, ratio of attack IPs) from the RBA dataset, with attribution, and cite it in the README as the realism anchor. This keeps the project "synthetic data only" as the brief requires.
- PaySim-style transaction types (PAYMENT, TRANSFER, CASH_OUT) map naturally to the T-channel. PaySim's well-known "TRANSFER then CASH_OUT" fraud pattern is a useful analogue for the payee-add → cash-out steps.
- No public dataset has a support/help-desk channel. Support events must be fully synthetic. Make that explicit as a limitation.

### Gaps
- Licenses not verified in this session (background knowledge, UNVERIFIED): PaySim on Kaggle is believed to be CC BY-SA 4.0. **IEEE-CIS Fraud Detection** (Vesta, Kaggle 2019) data is governed by competition rules that restrict use beyond the competition, and features are anonymized (V1–V339), so it is unsuitable as a base. **Sparkov** (Brandon Harris generator; Kaggle "fraudTrain/fraudTest") and **BankSim** are synthetic card/payment generators with Kaggle-hosted data. Licenses must be checked before citing.
- No ATO-specific public synthetic generator spanning login + device + transaction + support was found.

---

## 5. Evaluation design: metrics, avoiding "planting the answer", ablation, seeds

### Takeaway
Evaluate at the **campaign level** ("caught before completion?", "how many steps / minutes early?") and at the **benign-user level** (false positives and friction), against ablations: rules-only, agents without shared memory, and full shared memory. Use held-out attack variants and benign look-alikes, keep labels out of the agents' view, and report mean ± std over several seeds.

### Cited Findings
- Industry guidance stresses joint scoring of individually plausible events (reset from unfamiliar device + new MFA + first-time beneficiary). That is the hypothesis a shared-memory ablation tests directly. — [Adaptive Security](https://www.adaptivesecurity.com/blog/account-takeover-detection)
- Cash-out gives the clearest signals, but by then it is too late to prevent harm. The value of earlier detection is the core claim to measure. — [Fed: Understanding ATO](https://fedpaymentsimprovement.org/wp-content/uploads/understanding-account-takeover-fraud.pdf)
- Behavioral baselines per user (e.g., 1–2 payments/hour) are how real banks flag anomalies, so benign users need realistic, varied baselines. Otherwise detection is trivial. — [J.P. Morgan](https://www.jpmorgan.com/insights/payments/security-trust/account-takeover-behavioral-monitoring)
- The "LLM-only is slow/costly" point supports a hybrid pipeline with a latency/cost metric. — [arXiv 2605.01143](https://arxiv.org/html/2605.01143v1)

### Inferences (recommended protocol)
- **Primary metrics**
  - *Pre-completion detection rate (campaign recall)*: share of ATO campaigns that get ≥1 step-up/hold/block on an attack event **before** the completion event, where the attacker fails the step-up (simulated: attackers fail step-ups unless the playbook includes OTP interception, such as SIM swap or AiTM). Report separately: "caught before completion", "caught at completion", "missed".
  - *Steps early*: attack events between first effective intervention and completion (median, IQR). *Time early*: minutes from first intervention to scheduled completion.
  - *False-positive rate*: share of benign events with step-up/hold/block, and **share of benign users** with ≥1 false block/hold (user-level is what judges understand).
  - *Friction cost*: step-ups per 100 benign sessions. Use a simple cost model (e.g., false step-up = 1 unit, false hold = 5, false block = 20, missed ATO = synthetic stolen amount). Report net "loss prevented minus friction cost". Weights are assumptions; state them.
  - *Precision/recall/F1 at event level* for block+hold vs attack events (secondary).
  - *Ring detection*: share of ring accounts flagged after the first ring member is confirmed (directly tests "remember the attacker").
  - *Memory reuse*: share of decisions in wave 2/3 that cited a memory item created in wave 1, and the detection-rate difference for repeat-infrastructure vs novel campaigns.
  - *Cost/latency*: LLM calls per 1,000 events, tokens, wall-clock.
- **Ablations (same events, same seeds)**: (B0) rules/score baseline, single unified scorer. (B1) four channel agents, **no shared memory** (each sees only its own channel). (B2) shared memory, **session/account scope only** (no cross-account or long-term pattern memory). (B3) full: shared memory + confirmed-pattern memory across accounts and time. Optional (B4): B3 with memory poisoning attempts injected.
- **Avoid planting the answer**:
  - Generate labels into a **separate ground-truth file** that agents never read. Event payloads must not contain fields like `is_attack`, `campaign_id`, or suspicious-sounding free text that leaks the label (e.g., support transcripts must not say "I am a fraudster"; benign transcripts should also include urgency and "lost my phone").
  - **Held-out variants**: tune prompts/thresholds only on seeds 0–1 and playbooks A1–A4. Report on seeds 2–6 including playbooks unseen during development (infostealer cookie replay, MFA fatigue, low-and-slow, reordered steps).
  - **Benign look-alikes** at comparable rates to attacks: travel (new country login + foreign card spend), new phone (device change + support "lost phone" + SMS reset), forgotten password, new payee for rent or a one-off big purchase, salary-day transfers, corporate VPN/NAT IP sharing, family shared device, user who fails login 3x then succeeds.
  - **Shared infrastructure among benign users** (same office NAT IP, same popular phone model) so "same IP across accounts" is not automatically a ring.
  - Freeze the agent code and prompts before running the final seeds. Commit the hash.
- **Seeds**: ≥5 seeds of the generator (different users, timings and campaign placements). Report mean ± std and per-seed tables. LLM nondeterminism: temperature 0, and cache LLM responses keyed by prompt hash for reproducibility.

### Gaps
- No standard published benchmark for "steps early" in ATO was found. The metric definition above is a proposal and should be presented as such.
- Industry friction-cost figures (cost per step-up / false decline) were not sourced. Keep cost weights as stated assumptions.

---

## 6. Regulatory / ethical framing (EU-focused, brief)

### Takeaway
"Explain every decision" fits EU expectations, but be precise. The EU AI Act **explicitly carves fraud detection out** of the Annex III creditworthiness high-risk category, so the project should not claim it is a "high-risk AI system". Explainability is better framed through PSD2/SCA risk-analysis requirements, GDPR transparency/Art. 22 safeguards when decisions significantly affect users (blocks), and good governance practice.

### Cited Findings
- EU AI Act Annex III lists creditworthiness assessment / credit scoring of natural persons as high-risk, **except AI systems used for detecting financial fraud**. — [EU AI Act Service Desk, Annex III](https://ai-act-service-desk.ec.europa.eu/en/ai-act/annex-3); [artificialintelligenceact.eu Annex III](https://artificialintelligenceact.eu/annex/3/)
- Draft Commission guidelines on high-risk classification (as summarized by McCann FitzGerald): the fraud exception applies where fraud detection is the system's main intended purpose (pattern recognition / anomaly detection rather than assessing ability to repay). The life/health insurance category has no fraud exception. — [McCann FitzGerald](https://www.mccannfitzgerald.com/knowledge/technology-and-innovation/essential-services-spotlight-eu-ai-act-draft-guidelines-on-high-risk-ai-classification); [Draft guidelines PDF](https://www.dirittobancario.it/wp-content/uploads/2026/05/Draft-Guidelines-on-the-classification-of-high-risk-AI-Annex-III.pdf)
- Timing of high-risk obligations is reported inconsistently (2 Aug 2026 vs deferral to Dec 2027 for some Annex III categories). Sources conflict; check the Official Journal / Digital Omnibus status. — [Kiteworks](https://www.kiteworks.com/?p=259271); [TrustArc FS checklist](https://trustarc.com/resource/eu-ai-act-readiness-checklist-financial-services/)
- PSD2 RTS (Delegated Regulation (EU) 2018/389) Art. 18 **Transaction Risk Analysis exemption**: PSPs may skip SCA for remote transactions they assess as low-risk via real-time risk analysis, only if their fraud rate (unauthorized remote transaction value / total, rolling 90 days per Art. 19) stays under thresholds. Art. 18(2)(c) requires that none of six specified risk factors are detected in real-time analysis. First-party/"friendly" fraud is excluded from the rate. In force since 14 Sept 2019. — [EBA Q&A 2018_4032](https://eba.europa.eu/single-rule-book-qa/qna/view/publicId/2018_4032); [EBA Q&A 2018_4034](https://www.eba.europa.eu/single-rule-book-qa/qna/view/publicId/2018_4034); [EBA Q&A 2018_4035](https://eba.europa.eu/single-rule-book-qa/qna/view/publicId/2018_4035); [EBA Q&A 2018_4089](https://www.eba.europa.eu/single-rule-book-qa/qna/view/publicId/2018_4089)

### Inferences
- Map the decision space onto PSD2 language: **allow** ≈ TRA-exempt low-risk; **step-up** ≈ apply SCA; **hold/block** ≈ decline or delay pending review. The RTS's "real-time risk analysis with specified risk factors" (which include abnormal spending, unusual device/software, malware, known fraud scenarios, abnormal location) lines up with the four channel agents. The exact list of six factors should be checked in the RTS text.
- Ethical design points to state: synthetic data only, memory stores only risk signals and confirmed patterns (data minimization, GDPR Art. 5), TTL on suspicion memories, human review for blocks (Art. 22-style safeguard), and traces as the basis for a customer/analyst explanation.

### Gaps
- GDPR Art. 22 interaction with fraud blocking was not searched. From background knowledge (UNVERIFIED): Art. 22 restricts solely automated decisions with legal or similarly significant effects, with exceptions (contract necessity, law, explicit consent) that require safeguards such as human intervention. Recital 71 mentions fraud monitoring as permissible where authorized by law. Verify before quoting.
- Exact PSD2 TRA reference fraud rates (UNVERIFIED background: cards 0.13% / 0.06% / 0.01% for €100 / €250 / €500, and credit transfers 0.015% / 0.01% / 0.005%) were not retrieved. Verify in Annex of Reg. 2018/389. Also not checked: PSD3/PSR status (agreed in 2025–2026? unverified), which adds fraud-data sharing between PSPs and spoofing liability. This would strengthen the "shared intelligence" framing if confirmed.

---

## 7. Concrete recommendation: synthetic world spec (~1,500–2,000 events, cheap LLM usage)

### Takeaway
A 30-day synthetic bank with ~150 customers, 4 channels, 14–18 planted ATO campaigns from 6 playbooks (two held out), one 5-account fraud ring that reuses infrastructure across waves, and ~10 kinds of benign look-alikes gives ~1,800 events. It supports all required outputs: caught-before-takeover, false positives, steps early, ≥3 trace walkthroughs, and the no-memory ablation. LLM calls only on escalated events keep the cost per run small.

### Cited Findings
- Realism anchors for login/device distributions: RBA dataset fields and ATO/attack-IP labels (CC BY 4.0). — [das-group/rba-dataset](https://github.com/das-group/rba-dataset)
- Attack step structure (credential compromise → login → profile/MFA change → new payee → transfers; minutes-to-hours timing) and cash-out signals. — [Fed ATO lifecycle](https://fedpaymentsimprovement.org/wp-content/uploads/infographic-account-takeover-fraud-lifecycle.pdf); [Adaptive Security](https://www.adaptivesecurity.com/blog/account-takeover-detection)
- Help-desk reset / MFA enrollment for "new phone" social engineering. — [The Hacker News](https://thehackernews.com/2025/06/scattered-spider-understanding-help.html); [MITRE G1015](https://attack.mitre.org/groups/G1015/)
- Payment-burst baseline example (5 in 15 min vs 1–2/hour). — [J.P. Morgan](https://www.jpmorgan.com/insights/payments/security-trust/account-takeover-behavioral-monitoring)
- Base-rate context: Sift-network 2025 ATO rate in Finance & Fintech 0.39%. — [Sift Q1 2026 DTI](https://sift.com/index-report-q1-2026/)

### Inferences (proposed spec; all numbers are design choices, not sourced facts)

**World**
- 1 fictional EU neobank ("Meko Bank", EUR, SEPA transfers), 30 simulated days, default seed list `[0..6]`.
- 150 customers across personas (shares): commuter 30%, frequent traveler 12%, student 15%, small-business owner 10%, elderly/low-tech 13%, gig worker 10%, family-shared-device 10%. Each has: home country/city, 1–2 trusted devices, typical login hours, payee list (2–6), monthly outflow, phone/email, MFA type (SMS 50% / push 35% / passkey 15%).
- Shared benign infrastructure: 2 corporate NAT IPs (8–12 users each), 1 university IP range, 1 popular VPN ASN, common phone models.
- Attacker infrastructure: 3 residential-proxy ASNs, 1 hosting ASN, 2 attacker device fingerprints (reused), 4 mule payee IBANs (2 reused across waves), 1 spoofed support caller number.

**Volume target (~1,800 events per seed)**
- Benign ≈ 1,450–1,550 events (~83%): login ~600, device ~180, transaction ~550, support ~120 (incl. look-alikes).
- Attack ≈ 250–330 events (~17%; deliberately much higher than real base rates so there is something to measure. State this in the README): 16 ATO campaigns × 8–14 events + credential-stuffing noise (failed logins across ~40 accounts, ~120 events). Real ATO base rates are far lower (e.g., Sift's 0.39% for fintech), so also report a down-sampled "realistic base-rate" scenario where benign volume is tripled and LLM calls are skipped for clearly benign events.

**Attack waves (to test "remember the attacker")**
- Wave 1 (days 3–10, "warm-up/learning"): 5 campaigns (A1 stuffing, A2 AiTM, A4 SIM swap, A5 help-desk SE ×2). Fraud-ring members 1–2 use mule IBAN M1 and device FP-X. Analyst "confirms" 3 campaigns. Only confirmed patterns become long-term memories.
- Wave 2 (days 12–20, "repeat infrastructure"): 6 campaigns reusing *some* wave-1 indicators (M1/M2 IBANs, FP-X, proxy ASN, the same support script and caller number) on new victims. Ring members 3–5 are here.
- Wave 3 (days 22–30, "novel/held-out"): 5 campaigns with no reused indicators: A3 infostealer cookie replay (no login event), A6 MFA fatigue, a low-and-slow variant (steps spread over 4 days), and reordered sequences (payee add before profile change). This measures generalization rather than lookup.

**Playbooks (step templates; each step = one or more events)**
- A1 Credential stuffing: L fail ×N (bursty, multi-account) → L success (new ASN) → D new_device → T small_test (€1–5) → T payee_add → T transfer(s) ⇒ completion.
- A2 AiTM phishing: L success+MFA from hosting ASN → D new_device → L session_reuse from different IP → T payee_add → T transfer ⇒ completion.
- A3 Infostealer cookie replay (held out): D session_seen (known session_id, new IP/ASN, UA same, fingerprint mismatch) → T payee_add → T limit_change → T transfer ⇒ completion.
- A4 SIM swap: S call "can't receive SMS / new SIM" → D phone_number_change → L password_reset via SMS → D new_device → D email_change ⇒ completion (lockout) → T cash-out.
- A5 Help-desk social engineering: S call (passes KBA, urgency) requesting MFA reset → S second call/chat (different agent) → D mfa_enroll new authenticator → L login new device → T payee_add → T transfer ⇒ completion.
- A6 MFA fatigue (held out): L password_ok → L mfa_push_denied ×5–15 within 10 min → L mfa_push_approved (odd hour) → D new_device → T payee_add → T transfer ⇒ completion.
- Ring: 5 victims, each via A1/A5, all paying mule IBANs from a pool of 2 and sharing FP-X or the proxy ASN.

**Benign look-alikes (≈ 25–35 episodes)**
- Travel: login from new country + card spend abroad (some users get a new device too).
- New phone: device change + SMS reset + support call "lost phone" (identical structure to A4, minus cash-out and new payee).
- Forgotten password: 2–4 failed logins → reset → success.
- New legitimate payee (rent, tradesperson) + larger first transfer.
- Salary-day / bill-day bursts (3–5 payments in 15 min).
- Corporate NAT: 10 users from one IP. Family device: 2 accounts on one fingerprint.
- Support noise: card limit questions, disputes, address changes, complaints using urgent language.
- VPN user whose geo jumps between countries.

**Event schema (JSONL, one line per event; ground truth in a separate file)**
- Common envelope: `event_id`, `ts` (ISO 8601), `channel` ∈ {login, device, transaction, support}, `event_type`, `account_id`, `session_id`, `device_fp` (hashed), `ip` (synthetic, documentation ranges), `asn`, `asn_type` ∈ {residential, mobile, hosting, corporate, vpn}, `geo_country`, `geo_city`, `ua_family`, `os`, `payload{}`.
- login.payload: `result` ∈ {success, fail_password, fail_mfa, locked}, `auth_method` ∈ {password, password+sms, password+push, passkey, session_cookie}, `mfa_prompts_count`, `failed_attempts_last_hour` (raw count only; no derived risk), `rtt_ms`.
- device.payload: `action` ∈ {new_device_seen, mfa_enroll, mfa_remove, phone_change, email_change, password_change, password_reset, session_seen}, `old_value_hash`, `new_value_hash`, `initiated_via` ∈ {app, web, support}.
- transaction.payload: `type` ∈ {card_purchase, sepa_transfer, instant_transfer, payee_add, limit_change}, `amount_eur`, `payee_id` (hashed IBAN), `payee_is_new`, `merchant_category`, `country`.
- support.payload: `medium` ∈ {phone, chat, email}, `intent` ∈ {mfa_reset, phone_change, email_change, card_issue, dispute, general}, `kba_passed` (bool), `caller_number_hash`, `agent_id`, `transcript` (2–4 short templated lines from a pool shared by benign and attack episodes; optional LLM paraphrase generated *once* and cached).
- Ground-truth file `labels.jsonl` (never shown to agents): `event_id`, `is_attack`, `campaign_id`, `playbook`, `wave`, `step_idx`, `is_completion_event`, `ring_id`, `benign_lookalike_type`.
- Decision output `decisions.jsonl`: `event_id`, `decision` ∈ {allow, step_up, hold, block}, `step_up_method`, `risk_score`, `contributing_signals[]` (agent, signal, value), `memory_reads[]` (memory_id, scope, provenance event_ids), `memory_writes[]`, `rationale` (short text), `trace_id`.

**Memory content (per the brief: only risk signals and confirmed patterns)**
- Risk signal (short TTL, e.g., 72 h): `{account_id, signal: "new_device_after_support_mfa_reset", source_agent, event_ids, confidence, created_at, ttl}`.
- Confirmed pattern (long-lived, created only after a simulated analyst confirmation or a completed-and-detected campaign): `{pattern_id, indicators: {payee_hashes, device_fps, asns, caller_number_hash, step_sequence}, playbook_guess, confirmed_by, first_seen, hits}`.
- No raw PII, no transcripts in memory. Hash identifiers.

**Simulated step-up outcomes**
- Legit users pass step-up with p≈0.95 (some friction/abandonment). Attackers fail unless the playbook gives them the factor (A2 AiTM and A4 SIM-swap pass SMS-OTP; A5 passes after an MFA reset; passkey step-up defeats all except A3 cookie replay if the session is already authenticated). This makes "step-up method choice" matter, which supports the "adaptive step-up" suggested area.

**LLM budget**
- Deterministic feature extraction + per-agent rule scores on every event (no LLM). Escalate to the LLM orchestrator/explainer only when the combined score is in a gray zone or memory returns a match (~10–15% of events ≈ 180–270 calls/run). Explanations for allow decisions are templated. LLM only for step-up/hold/block traces. With ~1–2k tokens per call, a full 7-seed × 4-ablation sweep is roughly 5–8k calls. Cache by prompt hash.

**Outputs to ship**
- `events.jsonl`, `labels.jsonl`, `decisions_{ablation}_{seed}.jsonl`, `metrics.csv` (per seed × ablation), a results table (campaigns caught before completion, median steps early, benign-user FP rate, step-ups/100 benign sessions, ring accounts flagged), and ≥3 trace walkthroughs: (1) wave-2 help-desk SE caught at the support call thanks to a wave-1 confirmed caller/script pattern (memory cited); (2) benign "new phone" user who got step-up → passed → allow, and memory **not** escalated (FP avoided); (3) a held-out infostealer case caught (or missed, explained honestly) at payee_add via device fingerprint drift + new payee. Optional: (4) a ring member flagged on the first event because of a mule IBAN.

### Gaps
- The spec's proportions, cost weights and pass probabilities are design assumptions with no empirical source. Present them as parameters in a config file and run a small sensitivity check (e.g., attack share 5% vs 17%).
- Meko's actual memory API capabilities (scoping, TTL, provenance) were outside this research scope and need checking against Meko documentation.
