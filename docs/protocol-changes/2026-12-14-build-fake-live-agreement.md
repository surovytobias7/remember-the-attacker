# 2026-12-14: FakeMeko's agreement with live Meko is defined and computed

Tuning-freeze item R4 and gap G7 ([`docs/tuning-freeze.md`](../tuning-freeze.md)).

- **G7 closed.** Step 6 of "How many worlds run live" reported "retrieval hit@3 and decision
  agreement on the same worlds" without saying what a relevant hit is. Step 6 now defines both,
  before any live run of a reported or tuning world exists:
  - *Retrieval hit@3.* Per case update on the same event in both runs (the same read: its query
    and limit come from the world's events alone, and pattern ids from the order of the analyst
    feed), the relevant patterns are those code verification accepted on live Meko; a hit needs
    every one of them among the pattern ids of FakeMeko's first three pattern candidates. The share
    is taken over the live updates with at least one accepted pattern, undefined when there is
    none. A live update without a FakeMeko update on its event is a miss; FakeMeko-only updates
    and FakeMeko-only acceptances are counted but have no relevant item.
  - *Decision agreement.* The share of world events with the same action, each run at its own
    backend's τ for the arm, with the counts of every pair of actions.
- **Why this definition.** Of the candidates (live's accepted patterns all in FakeMeko's top 3; the
  overlap of accepted pattern ids; agreement on whether any pattern was accepted), it is the most
  conservative: one missing pattern makes a miss, a missing FakeMeko update makes a miss, and
  candidates FakeMeko ranks fourth or lower do not count. It is the most protocol-consistent:
  relevance is code verification ("What each arm sees": a recalled pattern counts only when
  verified, never by its search score), on the backend FakeMeko stands in for. Verification
  depends only on the pattern's and the case's steps, both kept in process, so a pattern accepted
  on live and present in FakeMeko's top 3 for the same event passes the same verification there; a
  hit therefore means FakeMeko's run accepted every pattern live Meko's did on that update. (Other
  candidates in FakeMeko's top 3 may still be rejected; they do not count.) The overlap measure
  gives partial credit, and the "any pattern" measure counts a different accepted pattern as
  agreement; both are more lenient. Patterns
  FakeMeko accepts and live does not are not in hit@3 (live has no relevant item there); they are
  counted next to it, and they show in decision agreement.
- **Descriptive only.** Neither number is a test or enters any claim, family or guard.
- **R4 implemented.** `rta agreement` (`rta/eval/agreement.py`, `rta/commands/agreement.py`,
  [`docs/agreement.md`](../agreement.md)) reads a FakeMeko run and a live run of the same arm and
  world and prints both numbers with their counts. It makes no Meko or model call. It refuses runs
  that do not match: run id, seed, agents, memory, poisoning, the code's generator version, each
  run's cutoff against its backend's τ (given, or read from the freeze record with `--frozen`, which compares arm C only: step 6's
  report is arm C's), the
  decisions digest, decisions that are not one per world event with the policy's action at τ, a
  trace that is not the decisions' own (one line per case update, in order, with its case, score,
  action and guard), a flagged action that is not `block` exactly when its case's guard allows one,
  a model run not under the code's pin or with a fallback or cached answer (the checks of
  `rta eval --frozen`), a live run that is not a completed live-path run (its
  stamped run id and `live.json`), a FakeMeko run that is a live-path run, an arm with no memory,
  and the poisoning arms (the live path refuses them).
- **Not yet.** The live path's `summary.json` (PR #56 as of today) does not record `memory`,
  `poisoning`, `cutoff`, `generator_version` or `decisions_sha256`; `rta agreement` refuses such a
  live run until the live path writes those fields (`rta.detect.run_meta.run_fields`), as
  `run_world` does.

No arm, detector, memory, scoring or fitting code changed. No arm result informed the change: the
definition was written from the protocol's text and the trace format, and the tests use two
FakeMeko runs of development world 100 (rules shape) as stand-ins, with perturbed copies in
temporary directories.
