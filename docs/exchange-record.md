# The two banks: the record

What stands behind [two banks that teach each other](exchange.md): the rule of the count, what was changed after it, the
runbook of the live run, and how to turn the mode on. It is there to be looked up.

## The rule of the count

Written and committed on 25 December 2026, before the code of the count existed and before anything was counted.

**The worlds** are those of the [second detector's count](second-detector.md#the-rule): development worlds 100 to 119,
each normal and without reused identifiers, up to the first second of wave 3. Rules agents, cutoff 72, FakeMeko. No
world is left out.

**The two detectors.** Customers with an odd number belong to bank A, those with an even number to bank B. Each detector
sees the events of its own customers only. Both start on day 0 and run on the world's clock: every event, confirmation
and withdrawal happens in the order of time, and what one writes the other can find at once.

**The analysts.** Each bank has its own.

- A wave-1 attack is confirmed exactly as in the study, to the bank whose customer it hit.
- A wave-2 attack is confirmed 24 hours after its last event, the delay of the study's feed, if its detector had by then
  flagged at least one of its events (a score of 72 or more). An attack that the detector did not flag is never
  confirmed. This holds in every row, for the detector as it runs in that row.

**The wrong confirmation.** One per world, chosen from the row "exchange" without it: of the genuine customers (never a
victim), in the order of their first flagged event, the first one whose case then goes on to have at least four steps
over three channels. Their analyst confirms the events of these steps as an attack 24 hours after the last of them, and
withdraws that 72 hours later. In the same second somebody plants a kept copy of the pattern again. A world without such
a customer has no wrong confirmation, and a world that ends before the withdrawal is counted as it is.

**The rows.** In all of them a detector also learns from its own analyst.

| Row | What it is |
|---|---|
| alone | Each detector has a Meko of its own. |
| one way, A to B | Both use one Meko, but only B takes the other's patterns, as in the existing mode. |
| one way, B to A | The other way round. |
| **exchange** | Both take each other's patterns. |
| a plain list | As the exchange, with a list that both can read in place of Meko. It returns everything. |
| one detector | One detector for the customers of both banks. |
| wrong confirmation | The exchange with the wrong confirmation, never withdrawn. |
| withdrawn | The same, withdrawn and planted again. |

**What is counted.** Wave-2 attacks caught before the harm, of 120 per kind, and beside them genuine customers flagged,
of 2,680, both over the whole replay and defined as in the second detector's count. The catches by bank and by playbook,
and the evidence at the first flag. For the wrong confirmation also the genuine customers flagged after the moment of
the withdrawal.

**What would count against the idea**, and is then said at the top of the result:

1. The exchange catches no more than the detectors alone, or no more than the better one way, in one of the two kinds.
2. It flags more genuine customers than the detectors alone. The number stands beside the catches in any case.
3. More than three quarters of the attacks that only the exchange catches, and not the detectors alone, are one
   playbook.
4. The plain list catches as many. Then any shared store would do.
5. One detector for all customers catches more. Then the exchange does not make up for the split.
6. After the withdrawal more genuine customers are flagged than if nobody had confirmed anything wrongly.
7. No attack fits the example below.

**The example** for the demo is an attack that one detector catches in the row "exchange" with a pattern of the other
bank counting at its first flag, where that pattern is derived from a pattern of the detector's own bank, and which the
detector does not catch when the other bank teaches it nothing (the one-way row in which it only gives). The first one
is taken: normal worlds before the others, then by seed, then by time, among the worlds that have a wrong confirmation
withdrawn before the end. If none fits, the page says so, and the example is the first attack that fits without the
condition that the pattern is derived.

**What was known before.** The [second detector's results](second-detector.md#the-result) on the same worlds: there the
signed patterns brought 22 and 30 more catches, nearly all of one playbook, and a plain list as many. The tests of this
mode replay worlds 100 and 105 without splitting the customers. No split world had been run.

## What was changed since the first count

**A search looks past what cannot count.** A search returns three memories. In the first count, patterns that could not
count took places among them: withdrawn ones and their copies, and in the one-way rows the patterns of the bank that is
not trusted there. They hid good patterns. Now a search looks past both, and everything was counted again. In the worlds
without reuse one way went from 50 to 51 and from 46 to 49, and the row "withdrawn" from 46 to 58; in the normal worlds
"withdrawn" went from 97 to 99. No other number of the table changed.

**A datapack for each bank.** Until then both banks wrote to the same two datapacks. A search for
signals returns the few best, and signals of the other bank, which can never count, took places among them. With a
datapack of its own a bank finds more of its own signals. In the row "exchange" 111 of 62,515 scores went up and none went
down: one more attack is caught (normal worlds, 99 before), and one more genuine customer is flagged in each kind (54 and
53 before). One way went from 97 to 99 and from 96 to 97, and without reuse from 51 to 53 and from 49 to 51. That the new
layout stays whatever the numbers say was [written down before the
count](protocol-changes/2026-12-25-t3-own-datapacks.md).

**The example** that `rta exchange` tells is the one of [the rule](#the-rule-of-the-count): world 101, W2-03. (In the
first count it was world 100, W2-06. That detector catches the attack alone too, and missed it one way only because of
the hidden patterns.) Only 4 attacks fit, all in the worlds without reuse, and the detector misses all 4 alone. In none of
these 4 did the other bank stop its own attack with the first bank's pattern: the pattern counted later in that case, or
at the harm itself. The told example also rests partly on the mistake: the withdrawn pattern is one of the two parents
of the pattern that stops the attack.

## Before the live run

**What was run before.** Tests run the story on a FakeMeko that is slow, lists late, has no quota left or fails in the
middle, and they end the detectors' processes. There the detectors reach FakeMeko through the parent process. [Another
test](../tests/test_exchange_local.py) takes the live run's own path up to an early event: live settings, and each
bank's process with connections of its own over HTTP, to an MCP server on the same machine with FakeMeko in it. On 25
December 2026 the whole story went over that server three times, started by hand: twice when both banks still used the
same two datapacks, without the 14-second waits and with them, in 23 minutes; and once in today's layout, without them.
All three were complete, with the calls and the block of their dry run.

**The runbook.** The owner said yes to one run on 25 December 2026. `--check` refused it that day: our own monthly cap
left 15 context searches for December, and the run reserves 144. The same yes covers a start in January,
after the [live replication](live-january.md).

1. The dry run on FakeMeko. It prints the most calls of each quota bucket, and whether January holds them beside the
   live replication:

   ```sh
   uv run rta exchange --memory live
   ```

2. Count the datapacks that the Meko portal lists. Ask what would refuse the run now; this calls nothing:

   ```sh
   RTA_MEKO_MODE=live uv run rta exchange --memory live --check --datapacks <N>
   ```

3. Start it, about 35 minutes. Give it a service of its own: it must outlive the shell.

   ```sh
   RTA_MEKO_MODE=live uv run rta exchange --memory live --live-confirm --datapacks <N>
   ```

4. **If it fails**, it is not repeated. Its `live.json` says `failed` and why, and files that end with
   `.partial.jsonl` hold what the detectors had decided. Another start needs a reason: `--again "<why>"`. If the
   run's own process is killed, no `live.json` is written: the folder has only the `.partial.jsonl` files.
5. **When it is complete**, write [the live result](exchange.md#the-live-run) from the run's folder, read it,
   and open a pull request:

   ```sh
   uv run rta exchange --publish data/generated/exchange/<run>
   ```

A complete run is never run again, also not for a better number. Afterwards the investigator can be asked [who taught
Bank B](investigator.md#on-live-meko).

## Turning it on

Give `exchange_memory` of [`exchange_detector.py`](../rta/detect/exchange_detector.py) to its `ExchangePipeline`; the
plain pipeline takes no withdrawals. Each detector needs its private key in `RTA_EXCHANGE_KEY` and the public keys it
trusts, its own among them, in `RTA_EXCHANGE_TRUST`, as `bank-a=<public key>,bank-b=<public key>`. To make a pair,
private key first:

```sh
uv run python -c "from rta.detect.exchange import new_key; k, p = new_key(); print(k.hex(), p)"
```

A restarted detector needs a new run id. It can withdraw a pattern of an earlier run once a search has returned it.
Until then the withdrawal waits, and then the pattern never counts. If it gets the same confirmation again, it signs
again: withdraw both.
