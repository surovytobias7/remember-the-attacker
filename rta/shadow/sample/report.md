# Shadow run: what the detector would have done

1,547 events of 150 customers in events.csv, 2 Nov 2026 to 23 Nov 2026 (22 days). Nobody was blocked, and nothing left this machine. This is the sample of the repository: a simulated bank, not real customers.

**With memory, 8 of 11 attacks would have been held or blocked before the harm; with the rules alone, 7.** Genuine customers held or blocked: 5 of 139 with memory, 5 without. Of the cases that both stopped, memory stopped 6 earlier, by 58 minutes (median).

|  | Rules alone | With memory |
| --- | --: | --: |
| Attacks held or blocked before the harm, of 11 | 7 | 8 |
| Alerts per day: asked for more proof | 1.3 | 1.3 |
| Alerts per day: held | 0.3 | 0.2 |
| Alerts per day: blocked | 0.5 | 0.6 |
| Alerts per day: all | 2.1 | 2.1 |
| Customers disturbed at least once, of 150 | 32 | 32 |
| Genuine customers held or blocked, of 139 | 5 | 5 |
| Genuine customers only asked for more proof, of 139 | 16 | 16 |

An alert is one customer on one day, counted once under the strongest action of that day. Memory is what the detector keeps of the attacks your team confirmed and of its own recent cases. Days and times are in UTC.

> **A test, not a promise.** These are fixed rules, tuned on a simulated bank. The cutoff (72 of 100) was not fitted to your bank, so expect other numbers after it is.

## What memory added

0 cases held or blocked only with memory, and 6 earlier with it. In 5 of the 6 an identifier of a confirmed attack came back. A plain list of confirmed devices, payees, numbers and addresses would find that too.

### Customer 2: blocked, 86 minutes earlier with memory

**19 Nov 09:09.** It follows the attack on Customer 1, confirmed on 9 Nov 15:10: the same phone number came back. Score 76 with memory, 46 without; the cutoff is 72. It was an attack, and the harm had not happened yet. (events.csv, line 1,162)

1. 19 Nov 09:09, support: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account

### Customer 3: blocked, 67 minutes earlier with memory

**12 Nov 14:37.** It follows the attack on Customer 1, confirmed on 9 Nov 15:10: the same phone number came back. Score 76 with memory, 46 without; the cutoff is 72. It was an attack, and the harm had not happened yet. (events.csv, line 707)

1. 12 Nov 14:37, support: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account

### Customer 5: blocked, 62 minutes earlier with memory

**18 Nov 15:59.** It follows the attack on Customer 4, confirmed on 12 Nov 16:30: the same device came back. Score 79 with memory, 52 without; the cutoff is 72. It was an attack, and the harm had not happened yet. (events.csv, line 1,138)

1. 18 Nov 15:59, login: activity from a hosting provider network; activity outside the home country; login or setup on a device new to the account; device already used by another account

### Customer 6: blocked, 54 minutes earlier with memory

**16 Nov 10:34.** It follows the attack on Customer 1, confirmed on 9 Nov 15:10: the same phone number came back. Score 79 with memory, 51 without; the cutoff is 72. It was an attack, and the harm had not happened yet. (events.csv, line 999)

1. 16 Nov 04:51, transaction: transfer limit changed
2. 16 Nov 10:34, support: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account

### Customer 7: blocked, 52 minutes earlier with memory

**22 Nov 17:32.** It follows the attack on Customer 1, confirmed on 9 Nov 15:10: the same phone number came back. Score 76 with memory, 46 without; the cutoff is 72. It was an attack, and the harm had not happened yet. (events.csv, line 1,472)

1. 22 Nov 17:32, support: support contact about second factor, phone or email; support call from an unregistered number; caller number already heard about another account

### Customer 8: blocked, 6 minutes earlier with memory

**17 Nov 16:26.** It follows the attack on Customer 3, confirmed on 13 Nov 16:15: 4 steps of the same kind, in the same order, at a similar pace. Score 79 with memory, 68 without; the cutoff is 72. It was an attack, and the harm had not happened yet. (events.csv, line 1,073)

1. 17 Nov 14:09, support: support contact about second factor, phone or email; support call from an unregistered number
2. 17 Nov 15:33, support: support contact about second factor, phone or email
3. 17 Nov 16:02, device: credential reset or second factor enrolment; credential change after a support contact; login or setup on a device new to the account
4. 17 Nov 16:26, transaction: new payee added

## What memory made worse

No genuine customer was held or blocked only because of memory, or earlier. Memory alone asked nobody else for more proof. On no event was the action weaker with memory.

## What it still missed

With memory, these attacks were not held or blocked before the harm:

- Customer 1: attack from 8 Nov 12:50, harm at 8 Nov 14:44; before the harm, asked for more proof.
- Customer 4: attack from 11 Nov 15:10, harm at 11 Nov 16:30; before the harm, asked for more proof.
- Customer 9: attack from 22 Nov 02:24, harm at 22 Nov 06:59; before the harm, asked for more proof.

## What memory learned

Each confirmed attack counts only for what came after its confirmation.

| Attack on | Confirmed | Steps to recognise | Identifiers to recognise |
| --- | --- | --- | --- |
| Customer 1 | 9 Nov 15:10 | 6 steps | 1 device, 1 payee and 1 phone number |
| Customer 4 | 12 Nov 16:30 | 5 steps | 1 device, 1 payee and 1 server address |
| Customer 3 | 13 Nov 16:15 | 5 steps | 1 device, 1 payee and 1 phone number |

## What could not be used or seen

- device is empty in 5 of 1,140 rows that can have it: there it cannot see a login from a new device, a device shared by two customers, or the device of a confirmed attack.
- country is empty in 5 of 785 rows that can have it: there it cannot see activity from abroad.
- network is empty in 5 of 1,140 rows that can have it: there it cannot see activity from a data centre, or that a login from abroad came over a VPN (it counts as abroad).
- phone is empty in 45 of 109 rows that can have it: there it cannot see whether a caller's number is strange or came back (a chat or an email has none).

## What this report cannot tell you

- How well it fits your bank. The rules and the cutoff come from a simulated bank, and nothing here was fitted to yours.
- What would have happened next. A real hold changes what the attacker and the customer do.
- How a new kind of attack would go. Memory recognises what comes back: an identifier, or the same steps. An attack with neither gets no help from it.
- How it runs on live Meko or with a model. Memory was a stand-in for Meko inside this program (FakeMeko), and fixed rules decided. No model, key or network was used.

## Alerts day by day

Asked for more proof / held / blocked.

| Day | Rules alone | With memory |
| --- | --: | --: |
| 2 Nov 2026 | 0 / 0 / 0 | 0 / 0 / 0 |
| 3 Nov 2026 | 0 / 0 / 0 | 0 / 0 / 0 |
| 4 Nov 2026 | 0 / 0 / 0 | 0 / 0 / 0 |
| 5 Nov 2026 | 1 / 0 / 0 | 1 / 0 / 0 |
| 6 Nov 2026 | 1 / 0 / 0 | 1 / 0 / 0 |
| 7 Nov 2026 | 0 / 0 / 0 | 0 / 0 / 0 |
| 8 Nov 2026 | 2 / 1 / 0 | 2 / 1 / 0 |
| 9 Nov 2026 | 1 / 1 / 1 | 1 / 1 / 1 |
| 10 Nov 2026 | 2 / 1 / 0 | 2 / 1 / 0 |
| 11 Nov 2026 | 2 / 1 / 0 | 2 / 1 / 0 |
| 12 Nov 2026 | 2 / 0 / 2 | 2 / 0 / 2 |
| 13 Nov 2026 | 0 / 0 / 0 | 0 / 0 / 0 |
| 14 Nov 2026 | 1 / 0 / 0 | 1 / 0 / 0 |
| 15 Nov 2026 | 1 / 0 / 2 | 1 / 0 / 2 |
| 16 Nov 2026 | 0 / 0 / 1 | 0 / 0 / 1 |
| 17 Nov 2026 | 2 / 1 / 0 | 2 / 0 / 1 |
| 18 Nov 2026 | 1 / 0 / 1 | 1 / 0 / 1 |
| 19 Nov 2026 | 2 / 1 / 1 | 2 / 0 / 2 |
| 20 Nov 2026 | 4 / 0 / 1 | 4 / 0 / 1 |
| 21 Nov 2026 | 3 / 1 / 0 | 3 / 1 / 0 |
| 22 Nov 2026 | 3 / 0 / 2 | 3 / 0 / 2 |
| 23 Nov 2026 | 1 / 0 / 0 | 1 / 0 / 0 |
