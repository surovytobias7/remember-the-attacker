# 2026-12-22: what the points for memory do to arm C's flags, and a table at strict cutoffs

After the tuning freeze, and after the reported results were known. The protocol asks for neither. Both are
added descriptions: no rule, arm, cutoff, prompt, test, verdict or published number changes, and no arm is
run.

**A conclusion is corrected.** When the code has verified a memory match in a case, it adds points to the
case's score (memory's weight). The entry [2026-12-22-t3-report-evidence-split.md](2026-12-22-t3-report-evidence-split.md)
counts the catches of arm C that "needed memory's own weight": those that no event before completion would
give without it. In the reported runs there are none, at arm C's own cutoff. The count is right, but
[`docs/results.md`](../results.md) concluded from it that "memory's effect lies in the model's answers".
That does not follow: the points can still decide **when** a campaign is flagged, and at a stricter cutoff
also **whether**. The count of that entry stays; the page's wording is corrected, and this entry adds what
was missing.

- **The rule** (`rta/eval/weight.py`), for wave 2 of arm C's saved runs of the 20 reported worlds. Every
  decision gets the score that its recorded channel risks give without the points, by the pipeline's own
  `score_case`. An event that is no case update carries its case's standing score, so it gets that of the
  case's last update; an event outside a case keeps its score. Then, with the harness's own functions:
  - **the first flag** at arm C's cutoff: of the campaigns that arm C caught early, at how many the first
    flagged event before completion stays the same, at how many it is a later one, and at how many none is
    left. Over the later ones: how much later, in steps (events of the campaign) and minutes;
  - **the mean time early** over all 120 campaigns, with the points and without, by the published measure
    (first flag to completion; a miss counts as zero), next to arm A's published one;
  - **every cutoff**: the campaigns caught early and the share of genuine customers flagged, without the
    points.
- **Three additions after the count.** The later flags are split by the strongest memory evidence at the
  first flag, because an exact identifier needs no Meko. The report counts the genuine customers whose case
  had an exact match with a confirmed attack (none, as [`docs/world.md`](../world.md) says of the world). And,
  after a review: a case with an exact identifier can also have the points for a recalled signal, so the
  report counts at how many of the later flags the identifier's points alone put the flag where arm C had
  it. No other count or definition changed.
- **What it cannot say.** The model had been told the confirmed patterns that the code had verified in the
  case when it gave its risks. So the score without the points is not arm C without memory, and what is left
  of arm C's lead over arm A mixes memory's effect on the answers with the difference between two runs of a
  model.
- **The table at strict cutoffs** takes numbers that the published sweep already has: for each arm, the
  lowest cutoff at which at most 1%, 2% and 5% of the genuine customers are flagged, pooled over the worlds,
  and what the arm catches there. All three shares are shown, so that none is picked for its result. The
  same rule gives a line for arm C without the points. The cutoffs are read off the reported worlds
  themselves, so the table is exploratory: no cutoff of the study is chosen from it, and it changes no test.
- **Where it goes.** A new key of `eval.json`, `descriptive.memory_weight`, a section of `eval.md`, and
  [`docs/results.md`](../results.md): the section on memory evidence, the cutoff sweep and the limitations,
  whatever the counts show. The limitations also name an advantage of the synthetic world that only
  [`docs/world.md`](../world.md) had named: genuine customers never touch an account, device or number of a
  remembered attacker, so an exact match cannot raise a false alarm there.

**What informed it.** Known before: all published results, with the sweep of every arm; that no catch is
lost without the points at arm C's cutoff; that at 61 of the 108 catches the score at the first flag is below
the cutoff without them, from an earlier look at the saved runs, so that about as many first flags should
come later; and one example, the first of the [reported walkthroughs](../walkthroughs-reported.md), whose
first block has a score of 91 at a cutoff of 89, and 80 without the points. Not known: how much later the
flags come, the mean time early without the points, and anything about the other cutoffs without them. With
the rules agents, whose risks do not depend on memory, the rescored arm C must be arm A, and on two
development worlds it is, at every cutoff and in its time early; a test holds that. The rule, the code, its
tests and this entry, without the three additions, were committed before the saved runs were read for it.
