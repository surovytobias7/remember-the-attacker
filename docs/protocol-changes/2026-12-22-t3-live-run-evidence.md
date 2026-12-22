# 2026-12-22: the live tuning runs, counted next to FakeMeko

After the tuning freeze and the reported results. No arm, prompt, rule, cutoff, search or published number
changes, no reported world is read or run, and neither Meko nor a model is called.

- **What.** `rta liveruns` reads the two live tuning runs of arm C (worlds 0 and 1, 16 December) and
  their FakeMeko runs, and writes [`docs/live-evidence.md`](../live-evidence.md) with
  [`docs/results/live-evidence.json`](../results/live-evidence.json): how often the action was the same,
  whether a difference comes from the model or from Meko, what repeated questions brought
  (yugabyte/meko#588), and one live decision step by step.
- **Why.** Our documents only said that these runs exist. A reader could not see what they show.
- **What it is not.** The tuning worlds were used to fit the cutoffs, so this is no result of the study. It
  does not replace step 6's agreement, which is on the worlds of the live replication and is planned for
  January 2027.
- **What differs from `rta agreement`.** That command refuses these pairs. The runs recorded the default
  cutoff, so the actions are read again at τ. Their FakeMeko runs are replays from stored answers, which
  `check_pair` now accepts when it is asked to. `rta agreement` never asks.
- **Two documents corrected.** `rta/memory/fake.py` and `docs/meko-gateway.md` said that results from
  FakeMeko must be calibrated against live Meko before they are reported. The reported runs were not. Both
  now say what is known.
- **What informed it.** The definitions were written after the traces had been looked at. The first counts,
  with looser definitions, came before the final ones. The strict count of new signals and the split by "holds
  every word of the question" were both chosen because of what the first counts showed. So this describes two
  runs, and the finding about "every word" needs a test of its own on live Meko. None has been made.
- **The frozen system stays as it is.** The finding suggests other wordings for the questions. None is
  changed.
