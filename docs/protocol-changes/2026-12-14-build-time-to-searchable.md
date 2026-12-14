# 2026-12-14: Time-to-searchable bookkeeping

New code, `rta/detect/searchable.py` ([`docs/time-to-searchable.md`](../time-to-searchable.md)),
builds the bookkeeping of "Measuring time-to-searchable" and "Poll budget" (L4, L7, L10, L11 and
L13 of [`docs/tuning-freeze.md`](../tuning-freeze.md)). It covers:

- the measurement of one sampled write and one sampled turn, with polls planned at 5 to 600
  seconds, the listings and the late memories;
- the worst case of a tuning world's polls per bucket, with S and M as inputs, and the largest S
  that fits the month's balance;
- no poll in the named month (January 2027) and none from 31 Dec 2026 23:50 UTC;
- an append-only log next to the quota ledger, which keeps every poll, measurement, late memory
  and wait of every live tuning run, superseded ones included;
- the tuning waits (twice the longest time so far, 10 minutes before the first measurement);
- a settle time of at least the last wait.

It follows the protocol as written and changes none of its rules. The measurement is not yet wired
into the replay of a live tuning run, and live tuning runs stay refused. No arm result informed
this change: it was written from the protocol text, and its tests run on FakeMeko with a fake
clock.
