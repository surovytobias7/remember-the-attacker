# Meko carries the behaviour, PostgreSQL the identifiers

**Exploratory and opt-in.** Not part of the study, off in every arm and in the demo. Rules agents, FakeMeko (the
project's stand-in for Meko) and a local PostgreSQL 16. **It has not run on live Meko, nor on Meko's own Postgres.**

> **The question.** A second detector that starts empty catches 71 of 120 returning attackers with the first one's
> signed patterns from Meko ([the study](second-detector.md)). With the first one's exact identifiers besides it
> caught 105, but there the test itself carried them over, inside one program. How many does it catch when it reads
> them from a table in PostgreSQL, and only the rows that one of our detectors signed?

**Not counted yet.** The rule below comes first.

## The rule

Written and committed on 24 December 2026, before the code of the count existed and before anything on this page
was counted.

**The worlds, the handover, the cutoff and what is counted** are those of the [second detector's
rule](second-detector.md#the-rule), unchanged: the 20 development worlds 100 to 119, normal and without reuse, up to
wave 3; detector 2 starts empty after the last confirmation; 72 flags; 120 returning campaigns and 2,680 genuine
customers per kind, on the events after the handover only. No world is left out. Nothing is fitted.

**The rows.** The six rows of that study, counted again beside these two:

| Row | What it is |
|---|---|
| (f) PostgreSQL only | Neither detector has Meko. Detector 1 signs the identifiers of its confirmed attacks into the table, and detector 2 reads them there. |
| (g) Meko and PostgreSQL | (b), the signed patterns from Meko, and the table of (f). |

**Two ways, one count.** The new rows run twice: on a real PostgreSQL 16, and on a list in memory that takes the
table's place. The same code signs and checks the rows in both. Every decision and every trace line is compared.

**What would count against it**, and is then said at the top of this page:

1. (g) catches fewer than (d), the simulated handover, or flags more genuine customers. Then the simulation promised
   too much.
2. (f) catches as many as (g) in one of the two kinds of world. Then Meko adds nothing to a shared table there.
3. (g) flags more genuine customers than (b). Their number goes beside the catches.
4. (g) gets less than half of what separates (b) from the one detector in the normal worlds.
5. PostgreSQL and the list differ in one decision or trace line. Then one of them is wrong, and nothing is
   published before it is known which.

**What was known before.** This rule is not blind. (d) is published: 105 caught and 42 genuine customers flagged in the
normal worlds, 57 and 42 without reuse. (g) hands over the same identifiers by another way, so if the code is right
it should give the same. The count tests the handover, not the idea. (f) was never counted.

**All of it is reported, whatever it shows.** The counts of every world go into a file beside this page.
