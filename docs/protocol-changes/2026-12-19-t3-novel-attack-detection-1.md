# 19 Dec 2026: local anomaly scoring and step-up reassessment (exploratory v2)

[Novel-attack detection](../v2-novel-detection.md) adds two opt-in, model-free policies beside
the frozen study. Both can only raise an allow or a step-up to a hold over A or `indicator_only`,
so neither downgrades A.

- **Local anomaly scorer:** scores sequences against the day-0 snapshot.
- **Step-up reassessment:** holds only on new evidence later in the same case.

Their parameters were chosen on rules-only B0 replays of development worlds 100–119 and tuning
worlds 0–1, scoring waves 1 and 2 only. They were committed (`82e4e77`) before one read-only
diagnostic on the saved reported decisions.

The primary selection rule selected nothing. A disclosed secondary rule, which allows 0.5%
added benign customers on development worlds, was added before any reported decision was read.
Review round 1 found two defects in the step-up reassessment. The fixes make it stricter and
change no parameter, and the diagnostic ran a second and final time with them (`519a6ad`). The
corrected diagnostic misses the 5% benign target (167 of 2,680; the first run gave 169) and the
30% wave-3 target (29 of 100). No v1 protocol, detector, prompt, cutoff, freeze record or run changed. No model or Meko
call was made.
Rules-only B0 results on the tuning and development worlds informed the parameters, as
described. No model arm result on those worlds informed them, because none exist.
