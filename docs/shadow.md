# Try it on your own past events

`rta shadow` reads a file of past events and reports what the detector would have done, with fixed rules
alone and with memory. Nobody is blocked. It needs no key, no model and no network. No bank has used it yet.

```bash
uv run rta shadow --sample                 # the sample files, in a second
uv run rta shadow --template my-files      # empty files, with every column explained
uv run rta shadow events.csv --confirmed confirmed.csv --customers customers.csv --fraud fraud.csv
```

| File | One row is | Needed columns |
|---|---|---|
| `events.csv` | something that happened | `time`, `customer`, `channel`, `event` |
| `confirmed.csv` | an attack your team confirmed; memory uses it only from then on | `customer`, `confirmed_at` |
| `customers.csv` | what you knew before: country, phone number, devices | `customer` |
| `fraud.csv` | an attack of the period, to count catches and false alarms | `customer`, `attack_from`, `harm_at` |

Only `events.csv` is required. Its other ten columns, such as `device`, `payee` and `phone`, are optional; the report
says what the detector cannot see without them. Times need a zone, or `--timezone`. A row that cannot be used is
skipped, with its line and the reason.

## The report

The first lines for [the sample](../rta/shadow/sample/report.md), a simulated bank:

> **With memory, 8 of 11 attacks would have been held or blocked before the harm; with the rules alone, 7.** Genuine customers held or blocked: 5 of 139 with memory, 5 without. Of the cases that both stopped, memory stopped 6 earlier, by 58 minutes (median).

|  | Rules alone | With memory |
| --- | --: | --: |
| Attacks held or blocked before the harm, of 11 | 7 | 8 |
| Alerts per day: asked for more proof | 1.3 | 1.3 |
| Alerts per day: held | 0.3 | 0.2 |
| Alerts per day: blocked | 0.5 | 0.6 |

Below them is each case that memory stopped alone or earlier, with its steps and the confirmed attack it follows,
then the false alarms that memory added and the attacks it still missed. In five of the six cases an
identifier came back, which a plain list would find too.

The sample is one development world, exported by [a script](../rta/shadow/sample.py): an example, not a
[result of the study](results.md).

## Your data

The output folder holds `report.md` and `report.html`, and no copy of your events. Customers appear as
"Customer 7" with a line number, or by id with `--show-ids`. Devices, payees, phone numbers and addresses are
never printed.

## What it cannot tell

- **How well it fits your bank.** Rules and cutoff were tuned on a simulated bank.
- **What a real hold would have changed.**
- **Anything about live Meko or the Claude agents.** Memory is FakeMeko, our in-process stand-in.

The limit is 100,000 events or 50 MB. A file of 31,000 events with many attacks took a minute.
