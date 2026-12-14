# 2026-12-14: the owner's live-day runbook, `rta meter`, and the tuning-freeze page brought up to date

- **[`docs/live-day.md`](../live-day.md)**, new: the owner's checklist for the first live session,
  run from the owner's computer (the server holds no Meko key): the prerequisites, pausing other
  Meko traffic, the isolated metering test (L8), the development measurement of M (L5), the live
  tuning runs of worlds 0 and 1 with the portal readings, `rta searchable`, `rta budget plan` and
  the record-only freeze PR, and `rta budget reconcile` before each live world in January, with
  what to send the coordinator after each step.
- **`rta meter`**, new (`rta/commands/meter.py`): it makes the calls of the isolated metering test,
  N calls of `datapack_describe` or of `memory_get_all` on the configured signals datapack (reads
  only), and prints them with the ledger's counts before and after. The ledger meters both tools
  during the test, whatever `RTA_MEKO_METER_*` says. With `RTA_MEKO_MODE=live` it needs
  `--live-confirm` and is refused inside a test run; with `fake` it runs on FakeMeko. The protocol
  asks for this test (step 1 of "How many worlds run live") and does not fix how it is made.
- **[`docs/tuning-freeze.md`](../tuning-freeze.md)**: rows A8, F7, L1, L3-L8, L10-L13 and P1, the
  state paragraph, Summary points 2 and 6, section 2's steps 4 and 6, its poll budget (now from the
  code's worst case, which counts every listing page: while `memory_get_all` is metered, S is 0 for
  the live tuning runs at the planned costs) and what blocks the runs, and the calendar from
  14 Dec 2026, as the code on `main` at `cd79fbd` shows them. Decision 2 notes the owner's decision
  of 14 Dec 2026 not to ask Meko for more quota in December. These are the row updates that
  `2026-12-14-build-live-arm-path.md`, `2026-12-14-build-time-to-searchable.md` and
  `2026-12-14-build-live-tuning-searchable.md` left to a later edit.

No rule of the protocol changes. No arm result informed this change: it was written from the code
and the protocol text, and `rta meter`'s tests run on FakeMeko only.
