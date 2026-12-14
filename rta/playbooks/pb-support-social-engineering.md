# PB-SUPPORT: Social engineering of the support desk

Synthetic playbook written for this project. The attacker calls or chats with support while
pretending to be the customer and talks the agent into resetting the second factor or changing
the phone number or email address.

## Signs

A support contact about the second factor, phone or email, often a support call from an
unregistered number, followed by a credential change after the support contact and a login on a
device new to the account. The caller is in a hurry, has partial personal details and presses the
agent to skip checks. The same caller number may already have been heard about another account.

## Step-up

Never verify a caller by details an attacker could have bought. End the call and call the
customer back on the number registered before the contact, or confirm in the banking app on a
known device. A reset requested by a caller from an unregistered number waits for that callback.

## Hold

Hold credential and contact changes made by support until the callback succeeds, and hold
transfers to new payees for 24 hours after such a change.

## Analyst review

Listen to or read the contact, compare the caller number with numbers heard about other
accounts, and check whether the support script followed the checks. Flag the agent's queue if the
same story repeats. Undo the reset if the registered customer does not confirm it.
