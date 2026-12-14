---
name: merge-conflicts
description: How to keep parallel branches of this repository free of merge conflicts, and how to resolve one when it happens. Load before starting a task branch, before adding a protocol Changes entry, docs, settings or a command, before merging main into a branch, and when a PR reports a conflict with main.
---

# Avoiding and resolving merge conflicts

Many agents work on this repository at the same time, each on its own branch and PR. A conflict
costs a local merge, a CI run and, for an approved head, a delay before it can merge. Almost every
conflict so far had one cause: **two branches edited the same lines of a shared file**, usually by
appending to the end of the same list. The rules below remove those places.

## Before you write: where your change goes

| You add | Put it in | Never |
|---|---|---|
| A protocol Changes entry (any change the protocol requires to be listed) | A new file `docs/protocol-changes/<YYYY-MM-DD>-<branch-slug>.md` (see its README) | Append to the Changes section of `docs/evaluation-protocol.md` |
| An `rta` command | A new module in `rta/commands/` with `register(commands)` | Edit `rta/cli.py` or another command's module |
| Settings of a component | Its own `rta.config.RtaSettings` subclass in its own module; names start with `RTA_`, `MEKO_` or `AMP_` | Add fields to `rta.config.Settings`, or a list to `tests/conftest.py` |
| A component's documentation | Its own `docs/<component>.md` | New sections in `README.md` or in another component's page |
| A settings example | One block of your own at the end of `.env.example` (merged by union) | Change an existing line there, except in a PR of its own |
| A dependency | A small PR of its own, or merge `main` just before adding it | Edit `uv.lock` by hand |
| Logic used by a hot module (`rta/detect/run.py`, `rta/detect/pipeline.py`, `rta/eval/harness.py`, `rta/memory/gateway.py`) | A new module, called from the hot module through a short hook of a few lines | Long rewrites or reformatting inside the hot module |

More rules for shared files:

- **Status tables** (for example in `docs/tuning-freeze.md`): edit only the rows of the items your
  branch implements, one row per line, without re-wrapping or reordering other rows. If a row is
  not yours, leave it, and say in your Changes file which rows a later update should change.
- **Never reformat** text or code you did not otherwise change: no re-wrapping of paragraphs, no
  reordering of imports or lists beyond what `ruff` requires for the lines you touched.
- **Append nothing to the end of a shared file**, except your own block at the end of
  `.env.example`, which Git merges by union. The end of a file is where every branch writes. Add a
  new file instead, or insert at the place your topic belongs.

## While the branch is open

- On a branch without an approved head, fetch and merge `origin/main` at the start of each session
  and before each push (`git fetch origin && git merge origin/main`). Never rebase. Run
  `git config rerere.enabled true` once, so Git reuses resolutions it has seen.
- A branch with an approved head takes `main` only as AGENTS.md, "Avoiding merge conflicts", says:
  through `gh pr update-branch`, and by a local merge only when GitHub refuses because of a
  conflict (see "When a conflict happens" below).
- Keep PRs small and short-lived. Split a large feature into PRs that can merge on their own.
- If your work needs another open PR, build on it only locally (merge its head into your branch)
  and push only after it has merged into `main`, so your PR shows only your own work.

## When a conflict happens

1. If the PR is ready, return it to draft first and confirm GitHub reports draft.
2. For an approved head that does not contain the latest `main`, try
   `gh pr update-branch <n>` first (AGENTS.md, "Avoiding merge conflicts"). If GitHub refuses
   because of a conflict, continue here.
3. In the branch's worktree: `git fetch origin && git merge origin/main`.
4. Resolve every conflict by **keeping both sides**: both list entries, both rows, both functions.
   Where both sides changed the same lines, combine them inside the conflicting hunks so each
   side's behaviour is kept. For `uv.lock`, take main's version (`git checkout --theirs uv.lock`)
   and run `uv lock`.
5. Change nothing outside the conflicting hunks: no fixes, no new features, no rewording, and no
   adaptation to code `main` changed elsewhere (a renamed function, a new argument). Check with
   `git show --remerge-diff <merge-sha>`, which must show only the conflicting hunks.
6. Run the full checks: `uv run pytest -m "not live" -q`, `uv run ruff check .`,
   `uv run ruff format --check .`.
7. Push (`git push --no-follow-tags origin <sha>:refs/heads/<branch>`), wait for all CI checks to
   pass, and record in the PR body: `conflict-only merge of main <main-sha> as <merge-sha>`, with
   the parent checks of AGENTS.md (first parent the approved head, second parent on `main`).
8. **A conflict-only merge needs no new review round** (owner's rule of 14 Dec 2026; AGENTS.md,
   "Review rounds"). The merge must keep both sides and change nothing else, the full checks must
   pass locally and in CI, and the PR body records it. If resolving needs a real decision (the two
   sides contradict each other), a change outside the conflicting hunks, or a code change because a
   test fails after the merge, that change is a normal change and needs a fresh review round.
9. Then mark ready again with the usual before/after checks.

## Merging several PRs

The agent that merges PRs merges them one at a time, in dependency order, with
`gh pr merge <n> --merge --match-head-commit <approved-or-accepted-sha>`, and after each merge
checks the other open PRs (`gh pr view <n> --json mergeable,mergeStateStatus`). It tells the owners
of PRs that now conflict, or resolves the conflicts itself by the steps above when no running task
uses that branch's worktree.
