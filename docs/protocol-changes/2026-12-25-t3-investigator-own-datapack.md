# 2026-12-25: the investigator reads only its own bank's datapack and the shared one

Exploratory only: [the investigator](../investigator.md). No arm, no freeze record and no number of the study or of the
[exchange](../exchange.md) changes.

This corrects the last paragraph of [2026-12-25-t3-own-datapacks.md](2026-12-25-t3-own-datapacks.md), "What stays in the old
layout". It said that the memory which questions 4 and 5 read stays in the old layout.

**What changes.** If one of these two questions is asked now, the investigator reads as somebody of Bank B: Bank B's own
datapack and the one that both banks share. A new session records which datapacks it read. The dry run of question 4 on
FakeMeko makes the same metered calls as before, and opens 5 conversations instead of 10.

**What stays.** The recorded sessions of questions 4 and 5. They were asked when both banks used the same two datapacks,
and they are not changed or asked again.

**Why.** Since each bank keeps its own memory, an analyst of Bank B cannot read Bank A's, and neither may their investigator.

No arm result informed this.
