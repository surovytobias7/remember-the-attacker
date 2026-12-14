# PB-AITM: Account takeover through a phishing proxy

Synthetic playbook written for this project. A phishing page relays the customer's login to the
real bank in real time, so the attacker captures the password and the one-time SMS code together.

## Signs

A password-only login or a login on a device new to the account, often from a hosting provider
network or from outside the home country, shortly after the customer's own login. Within hours
the attacker resets a credential or enrols a second factor, adds a new payee and sends a large
transfer to the recently added payee. Each step alone looks routine; the short
time between them does not.

## Step-up

SMS codes and codes typed into a page prove nothing here: the proxy relays them. Ask for a
factor that the proxy cannot relay: a security key or passkey bound to the bank's own domain, or
a confirmation in the banking app on a device the account used before the new login. Never accept
a code sent to a phone number or email address that changed in the last 72 hours.

## Hold

Hold any transfer to a payee added after the new-device login until the step-up succeeds on an
old device. Freeze further credential and contact changes for 24 hours.

## Analyst review

Check whether the new device or network also appears on other accounts, whether the customer
recently reported a suspicious message, and whether the first login and the changes came from
different places. Release the hold only after the customer confirms the changes through a
trusted channel; otherwise reset the credentials and remove the new payee.
