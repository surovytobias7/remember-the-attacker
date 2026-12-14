# PB-STUFFING: Credential stuffing with leaked passwords

Synthetic playbook written for this project. The attacker tries large lists of leaked email and
password pairs from other breaches against the login page, hoping that customers reused them.

## Signs

A burst of failed password logins, across many accounts from the same hosting provider network or
on one account from many networks, then a successful password-only login on a new device. Older
accounts that never enrolled a second factor are the usual targets. A successful login is
followed by a look at balances and, later, a new payee.

## Step-up

After a burst of failed logins, require a second factor that the customer already holds before
the first new-device login succeeds. Prefer the banking app on a known device or a security key;
an SMS code to the phone on file is acceptable when the phone did not change recently.

## Hold

Hold the first transfer to a new payee and any credential change made from the new device until
the step-up succeeds. Rate-limit logins from the network that produced the burst.

## Analyst review

Check how many accounts the same network or device touched and whether any of them succeeded.
Force a password reset on every account with a successful login from it, and tell the customers
to stop reusing passwords. A burst with no successful login needs no customer contact.
