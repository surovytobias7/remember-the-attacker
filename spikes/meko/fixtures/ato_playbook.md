# Synthetic ATO Fraud Playbook (research fixture)

All content is synthetic and made up for testing.

## PB-01 Impossible travel
If two successful logins for the same customer come from locations more than 800 km apart within
60 minutes, treat the second session as suspicious. Required step: step-up authentication with a
passkey or the bank app on the trusted device. Do not use SMS codes for this step.

## PB-02 Mule beneficiary
A first-time payee whose IBAN received money from three or more unrelated customers in 7 days is a
suspected money-mule account. Required step: hold the transfer for manual review and notify the
fraud desk within 15 minutes.

## PB-03 Recovery lockout window
After any email, phone or password change, outgoing transfers above 500 EUR are blocked for 24 hours
unless the customer confirms the change from a device that was trusted before the change.

## PB-04 Evidence for a case file
Every confirmed account-takeover case must record: the trigger signals with timestamps, the agents
that raised them, the matched pattern id, the decision and the analyst who confirmed it.
