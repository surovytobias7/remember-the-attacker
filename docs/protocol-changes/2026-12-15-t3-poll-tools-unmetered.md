# 2026-12-15: the poll tools are left unmetered on Meko's documentation, not on the portal test

Written before the first live tuning run, so before S is set.

**What the isolated test showed (L8).** On 15 Dec 2026, 10 calls each of `datapack_describe` and
`memory_get_all` moved no counter of the Meko portal. That would have meant that neither is metered,
but the portal's counters for turns, memory searches and memory adds were still 0 hours after live
development runs that made some 600 turns, 600 memory adds and 600 searches of each kind by the
ledger's count. A counter that never moves cannot show which call it ignores. The test is
inconclusive, for every tool.

**What is used instead.** Meko's MCP reference ("Usage quotas",
https://docs.mekodata.ai/reference/mcp-server/, read on 15 Dec 2026) lists what each meter counts:
memory searches are "One for each `memory_search` call", and a context search "doesn't count as a
memory search". Neither `datapack_describe` nor `memory_get_all` is in any meter. The page does not
say outright that a tool it leaves out is free; that is our reading. Nor has the page's list been
checked against this account: the portal, the one place that could confirm it, does not show the
calls the page says it counts.

**The change.** The protocol left a poll tool unmetered only after the isolated test showed that Meko
does not meter it. For these two tools, Meko's documentation now takes the place of the test. The
live tuning runs set `RTA_MEKO_METER_DATAPACK_DESCRIBE=false` and
`RTA_MEKO_METER_MEMORY_GET_ALL=false`, and the freeze record's `poll.portal_meters` is false for both.
`memory_search` and `context_search` calls, polls included, stay metered by the ledger.

**What it decides.** On the ledger's balance before the first live tuning run (1,840 memory and 1,886
context searches left of 2,500 each), S is 1 instead of 0. The live tuning runs then measure
time-to-searchable, and the settle time rests on measurements instead of failing untested. S = 1 is a
small sample: one signal write, one pattern write and one turn per world.

**If the reading is wrong.** The polls would use up Meko's own memory-search allowance unseen by the
ledger. The owner's portal shows an allowance of 5,000 memory searches a month and the ledger stops at
2,500 metered ones, so about 2,500 unmetered calls fit before Meko would refuse any. At S = 1 the
unmetered polls of both worlds are at most about 550, or 2,770 if every one of them needed all five
sends. Two things would show it: the portal reading before each live run, which the ledger
adopts when it is higher than its own count, and a quota refusal (`free_tier_limit_reached`), which
puts the gateway into degraded mode and is recorded. No arm result informed this change.
