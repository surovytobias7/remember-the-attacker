# 2026-12-22: what arm C's memory searches had to choose from

After the tuning freeze, and after the reported results were known. The protocol does not ask for this
count. It is an added description: no rule, arm, search limit, cutoff, prompt, test, verdict or published
number changes, and no arm is run.

- **The question.** A memory search returns a fixed number of memories at most, best first; the search for
  shared signals also drops those below a lowest score. The pattern search asks for three (`RECALL_LIMIT`,
  `rta/detect/memory.py`), and the analyst confirms three campaigns in a world, so it returns every
  pattern there is, and its ranking decides nothing. No page said so. How often did a search of the
  reported runs leave anything out?
- **The rule** (`rta/eval/searches.py`). For arm C's saved runs of the 20 reported worlds, from their
  traces and each world's analyst feed:
  - **confirmed patterns:** the case updates whose search returned at least one pattern, and on how many of
    them it returned every pattern confirmed by then, that is, every campaign the feed had delivered before
    the update. An update whose search returned no pattern is not counted. FakeMeko's pattern search has no
    lowest score, so with a pattern stored it always returns one, and no omission is hidden there;
  - **signals of other cases:** the same for the shared signals, against every signal that other cases had
    stored by then. The detector drops a case's own signals from what a search returned, so they are left
    out on both sides. An update whose search returned only those, or nothing, cannot be told apart from
    one that searched nothing, and is not counted. The count therefore understates how often signals were
    left out, and the trace does not say why one was: a better-ranked hit, the limit or the lowest score;
  - for both: how many memories were returned, how many of them the code accepted, the median number to
    choose from, the most that one search returned, and the most that a world held at its end.
- **On development worlds** the events of wave 3, which is withheld there, and the signals stored on them
  are left out. The reported worlds show every wave.
- **Where it goes.** A new key of `eval.json`, `descriptive.memory_searches`, a section of `eval.md`, and a
  few sentences in [`docs/results.md`](../results.md), next to the memory evidence and in the limitations,
  whatever the count shows. The frozen evaluator reads no new file for it, and refuses a trace that names a
  memory which its run did not have by then.

**What informed it.** Known before: the reported results, the
[split of the memory evidence](2026-12-22-t3-report-evidence-split.md) of the same day, and a count by a
reader of this repository on development worlds 100-109, in which the pattern search returned every pattern
seen so far on 2,083 of 2,083 updates. The same is expected here, by construction. This rule on the 20
development worlds, with the rules agents: patterns on 3,826 of 3,826 updates; signals on 31 of 4,267, with
a median of 110 to choose from. Of the saved runs, one trace row had been read for its format; it listed
three patterns and three signals. The rule, the code, its tests and this entry were committed before the
saved runs were read for the count.
