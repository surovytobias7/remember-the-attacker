# Time-to-searchable bookkeeping

Code: [`rta/detect/searchable.py`](../rta/detect/searchable.py). Tests: `tests/test_searchable.py`
(FakeMeko and a fake clock only). It builds items L4, L7, L10, L11 and L13 of
[`docs/tuning-freeze.md`](tuning-freeze.md), under the [evaluation protocol](evaluation-protocol.md)'s
"Measuring time-to-searchable" and "Poll budget".

Not done yet: wiring the measurement into the replay of a live tuning run (holding the replay
while it runs, picking the sample in replay order, the listing before each sampled turn and the
final listing 600 seconds after the last one). Live tuning runs stay refused
([`docs/live-runs.md`](live-runs.md)). S and M are inputs here; M itself (L5) needs a live
development measurement, and S (L6) is fitted with `fit_sample_size` once the month's balance is known.

## The measurement (L4)

- **Polls** are planned at 5, 15, 35, 75, 155, 315 and 600 seconds after a write, or after the end
  of a turn. Each wait counts from the previous poll's actual send (waits of 5, 10, 20, 40, 80, 160
  and 285 seconds). A time-to-searchable is the actual send time of the poll that found it,
  measured from the write or the end of the turn; anything found by the seventh poll counts. The
  actual send time is that of the call's answered attempt: the clock reading of the last check
  immediately before the transport sent it (below), so a throttle wait, a retry, a rate-limit wait
  or a pause after the gateway stamped the attempt counts.
- **The measurement gateway.** The measurement polls through a gateway of its own (so that its
  refusals never degrade the arm's), whose transport meters its calls, as live Meko's does
  (`guard_polls` refuses any other). It installs a cutoff guard on that gateway's throttle, gives
  the gateway a copy of its ledger that refuses the named month (`refuse_months`), wraps its
  transport so that every call carries a last check, which the transport makes immediately before
  the call leaves, and gives the gateway and that ledger the measurement's clock.
- **An explicit write** (`measure_write`) is polled with the arm's own read: `memory_search` for the
  signals datapack, `context_search` for the patterns datapack, with the write's text as the query
  and the arm's top-k. It is found when a hit carries its `rta_key`. Otherwise it is `not_found`
  after the seventh poll.
- **A logged turn** (`measure_turn`): each poll reads the signals datapack's memory count
  (`datapack_describe`). Only when the count differs from the last one seen (at the first poll, that
  of the listing taken just before the turn, `take_listing`) does it list the datapack
  (`memory_get_all`, every page). The turn's memories are the ids listed that were not in that
  listing; their number is logged (a `listed` line) as soon as it grows, so a failure later in the
  measurement cannot lose it. Each memory is searched with its own text at that poll and every later
  one, until a hit carries its id; it is found at that search's actual send. Listing continues to
  the seventh poll.
  - A turn is `found` when every memory was found; its time is that of its last memory.
  - It is `non_extracting` when it produced no memory; such a turn does not enter the maximum.
  - It is `not_found` when one of its memories was never found. Once a search at the seventh poll
    comes back without its memory, the turn is not found whatever becomes of that poll's searches
    still to come (they are still made): if one is refused or stopped, the turn is still recorded
    as `not_found`, and a refusal then also raises `PollRefused`.
- **Late memories** (`late_memories`) are ids that appear between two listings and are not the
  memory id of an explicit write made in between. Each one is logged.
- **A poll's result is decided by the clock read once the call has come back**, however it came
  back: an answer, a refusal, an error, a degraded gateway or the cutoff guard. At or after the
  cutoff (below), the measurement stops without a result (`stopped`), whatever the cause: an
  answer that comes back after 23:50 is not used, even for a poll sent before it. The one
  exception, here and wherever a measurement stops: a turn already missed at its seventh poll is
  recorded as `not_found` (see above).
- **A clock that goes back** stops the measurement without a result too (`stopped`, or
  `not_found` for a turn already missed at its seventh poll). The
  measurement gateway has one clock for the gateway itself, its ledger, the cutoff guard and the
  measurement, and every reading through it is kept in order. From the write or the end of the
  turn on, each reading must be no more than `CLOCK_TOLERANCE` (0.1 seconds) earlier than the
  latest moment seen. A wait may end late but not more than the tolerance before its planned
deadline, and the deadline then counts as seen. So an actual send time
  is never more than 0.1 seconds before an earlier reading or before the planned poll; anything
  further back means the times cannot be trusted.
- **A refused poll** is not a "not found". Before the cutoff, Meko or the ledger refusing it (a
  Meko error, a rate limit whose retry was refused too, retries that ran out) or the gateway
  degrading, for this poll or earlier, raises `PollRefused`, and the tuning run is an
  infrastructure failure. Its attempts are logged with their outcomes. A call refused before
  the gateway made an attempt for it (the gateway degraded already, or its budget check refused
  the call or a later listing page) is logged as a `skipped` line with no send time.
- **Only attempts that left count as sent.** An attempt left when the last check before the send
  passed, immediately before the transport sent it; its line has that check's clock reading as its
  send time (and its month). An attempt that never got there (`ledger_refused`, `skipped`, one the
  cutoff refused, or a `not_sent` one whose session closed or whose reservation expired) has none,
  and `polls_sent` in the report counts only attempts that left. The measurement gateway sends
  one poll at a time.

## No poll in the named month (L13)

`polls_allowed(now)` refuses every poll in the named month, January 2027 (`NAMED_MONTH`). It also
refuses them from ten minutes before that month starts (`MONTH_END_MARGIN`, the time from which the
quota ledger counts an attempt in both months), so no poll goes out from 31 Dec 2026 23:50 UTC. The
rule applies to every attempt the measurement gateway makes, metered or not: a first attempt, a
rate-limit retry, a retry after a session that could not be opened or a call lost in transit, every
listing page, and the conversation the gateway opens before its first read. It is checked three
times:

1. The measurement gateway's ledger refuses an attempt that would count in the named month
   (`QuotaLedger(refuse_months=...)`, scope `named-month`), both in its early check and in the
   reservation. It decides with the same clock reading that sets the months the attempt counts in.
   The refused month comes before every cap, so the refusal is the cutoff even when a cap is used
   up as well. A tool the ledger does not meter (`conversation_create`, or a poll tool left out
   of the ledger after the isolated test) is refused the same way, and nothing is recorded or charged for it.
2. The cutoff guard on the throttle refuses the attempt after the throttle's wait.
3. The last check, at the send, refuses the attempt if the clock falls in the named month
   immediately before the call leaves. For live Meko's transport, no await separates that check
   from the send. This is the final clock reading before the send, so no slow step after the
   ledger (a stalled disk, a paused process) can carry a poll past 23:50, metered or not.

Such an attempt is not sent: a metered one stays counted (the ledger may overcount, never
undercount), and an unmetered one charges nothing. Its line in the log has no send time. A
poll starting at or after the cutoff is not attempted at all. The measurement always ends
without a result (`stopped`), never as a refused poll, and its write or turn needs a wait like an
unmeasured one; only a turn already missed at its seventh poll is recorded as `not_found`. Each sent attempt's line in the log names its month.

## The poll budget (S and M)

`worst_case(world, S, M)` counts, per ledger bucket, every call one tuning world's measurement can
make:

- seven searches for each sampled write, in the bucket of the datapack's search tool;
- for each sampled turn, the listing before it, seven memory-count reads, seven listings and
  7 × M searches;
- the final listing.

A listing counts all of its pages (at most 100 memories each) for a signals datapack that holds
every explicit write and M memories per turn. Every call counts five times, once for each retry.
`datapack_describe` and `memory_get_all` count in the buckets `POLL_BUCKETS` names, unless a
setting left them unmetered after the isolated test (`unmetered`; naming any other tool there is
refused).

`fit_sample_size` lowers S from 20 until the worst case of the worlds, plus their expected own
cost, fits the month's unreserved balance in every bucket. S = 0 means no polls: the runs only take
the waits. `fits` is the check repeated with that S before every later live tuning run. M is at
least 10, and `SearchableLog.largest_turn()` gives the most memories one turn produced in live
tuning, which replaces M in later checks when it is larger.

## The measurement log (L10)

`meko-searchable.jsonl` sits next to the quota ledger (`SearchableLog.beside`). It is append-only,
written under a file lock and synced to disk. It holds:

- `sample` lines: a run's S and M;
- `poll` lines: every attempt of every call the measurement makes (each retry and each listing page
  is an attempt of its own), with its tool, attempt number, actual send time and month (none for an
  attempt never sent), outcome and whether the ledger metered it, so every poll and retry can be
  taken out of the per-world cost;
- `listed` lines: a sampled turn's memories so far;
- `measured` lines: one per write or turn, with its status, seconds and number of memories;
- `late` lines: one per late memory;
- `wait` lines: one per tuning wait.

It keeps every live tuning run, superseded ones included, because Meko's timing does not depend on
the arm's configuration. Nothing is removed. Every record is checked against one schema
when it is written and when it is read: each event has exactly its fields, with their types (a
poll's tool and outcome among the gateway's, its month that of its send), no key appears twice, a
time is a number of seconds from 0 to a week (`MAX_SECONDS`; a wait, twice the longest time, up
to two weeks) and only a found write or turn has one, and counts are not negative. The bound keeps
every doubled time and every wait finite. Records must also be consistent. An attempt never sent (`not_sent`,
`ledger_refused`, `skipped`) has no send time, one Meko answered (`answered`, `rate_limited`,
`quota`) has one, and attempt 0 is only a `skipped` call. A wait's part still to sleep is no more than the wait. A write has no memories of its own and
is never `non_extracting`. A turn is in the signals datapack. A `non_extracting` turn has no memory,
a `found` or `not_found` turn has at least one, and a `stopped` turn has any number so far (none
if it stopped before its first listing found one).
A record that fails it is never written (`ValueError`, the file unchanged). A line it cannot read
(not UTF-8, blank, or not such a record) makes every read fail (`SearchableLogUnreadable`) until the file is repaired. So does a last
line without its newline, which also refuses every append: such a line is neither cut off nor
written onto, since the record it holds, whole or torn, may be one the freeze needs (a late memory,
say). Nothing in it is secret: it holds run ids,
keys, memory ids, tools and times.

From the log:

- `longest()` is the longest time-to-searchable over all runs.
- `assumption_failed()` is true when a write or a turn's memory was not found, or a late memory
  appeared. With `final=True` it is also true when no time-to-searchable was measured at all (no
  write or turn found in any run).
- `largest_turn()` is the most memories one turn produced (from the `listed` lines too).
- `report()` gives what the freeze commit states: S per run, the writes and turns measured per
  datapack and run, the poll attempts (logged and sent), the longest time, the last wait, the
  settle time and the assumption. The freeze commit uses `report(final=True)`, since no live tuning
  run can be measured any more; then no time measured at all means the assumption failed.

## The waits (L7) and the settle time (L11)

`Waits` holds one run's waits. A write or turn needs a wait when it was not measured, when it was
measured and not found, when it is a turn with no memory, or when its measurement stopped. Before
each model call or memory read (`before_read`), the run waits, counted from the last write or turn
that needs one, `wait_seconds()`: twice the longest time-to-searchable so far in any live tuning
run, or 10 minutes before the first measurement. Time in which the replay was held counts toward
it. Each wait is logged once per write or turn it counts from, with its length and the part still
slept, also one the hold used up (slept 0), since the settle time must reach its length. `settle_time()` is twice the
longest time-to-searchable and at least the last logged wait (L11).
