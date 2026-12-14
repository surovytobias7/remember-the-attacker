# PB-SIM-SWAP: SIM swap and phone number hijack

Synthetic playbook written for this project. The attacker moves the customer's phone number to a
new SIM card at the mobile carrier and then receives every SMS code and call meant for the
customer.

## Signs

A phone or email change, or a credential reset confirmed by SMS, followed by a login on a device
new to the account. The genuine customer's phone often loses service at the same time, so the
customer stays silent. A new payee and a large transfer to the recently added payee follow within
hours.

## Step-up

Treat SMS and voice codes as compromised for 72 hours after any phone change or credential reset.
Use a confirmation in the banking app on a device registered before the change, a security key,
or a check at a branch. If none is available, call the customer back on a second number on file
or by email confirmation to an address that did not change.

## Hold

Hold transfers to new payees and transfer limit increases for 24 to 72 hours after the change.
Block a second phone change in the same window.

## Analyst review

Ask the carrier, where an agreement exists, whether the SIM was replaced recently. Compare the
new device with devices seen on other accounts. Restore the old number and second factor only
after an identity check that does not rely on the phone.
