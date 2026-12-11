# Agent instructions

Use the [Worktrunk skill](.claude/skills/worktrunk/SKILL.md) for this repository. It replaces the global git-workflow instructions here. The bundled skill and references come from [Worktrunk v0.83.0](https://github.com/max-sixty/worktrunk/tree/v0.83.0/plugins/worktrunk/skills/worktrunk). On Windows, use `git-wt` for the upstream `wt` commands.

Use one worktree and branch per task. Fetch `origin` and start new work from `origin/main`. Reuse the worktree and PR when continuing a task. Before pushing to an existing ready PR, return it to draft and confirm its draft status. Run the applicable checks. Stage only completed changes with explicit paths or hunks, then inspect the entire staged diff. If it includes unrelated work, local environment files, private data or credentials, stop and preserve the index. Otherwise use `git commit`. Before pushing, record the intended head SHA, verify the destination and inspect every outgoing commit through that SHA, including earlier unpublished changes. Stop if any outgoing commit contains unrelated work, local configuration files such as `.env`, private data or credentials, even when a later commit removes them. Publish with `git push --no-follow-tags origin <verified-sha>:refs/heads/<task-branch>`. Never force-push, including with a lease. Stop on divergence and preserve both histories.

Open a draft PR against `main`. When the whole PR is ready, request an independent review of its full diff. For every review, including follow-ups, use T3 Code's `delegate_task` to request it from a separate agent that did not author the changes. Prefer Codex gpt-6.2-sol at high effort. If its usage limit prevents it from completing the review, immediately delegate the review to Claude Opus at high effort in a fresh context without the authoring conversation. Use Codex again for the next review it can run. If Codex fails for a reason other than its usage limit, or the Claude fallback cannot complete the review, report the blocker and keep the PR in draft. Mark the PR ready only after an independent reviewer approves the current head and full diff. The approved head may also be a later accepted merge of `main`, as defined in [Avoiding merge conflicts](#avoiding-merge-conflicts). Record the base and head SHAs and the reviewer for each review. Group fixes for a follow-up review. Immediately before and after marking ready, verify the target is main, the head is the approved SHA, and the current PR diff matches the reviewed diff. When the head is an accepted merge of `main`, verify its recorded conditions instead of comparing the diffs. If main advanced, confirm mergeability and passing required checks on the current base before handoff. Report the actual check status. Confirm GitHub reports draft immediately before the transition and ready immediately afterwards. If the check fails or the result is uncertain, restore draft status and confirm it on GitHub. Report any unconfirmed status. Request a fresh review when the head or diff changes, except for accepted merges of `main`. The user merges on GitHub. Use Worktrunk for worktree operations and the selective Git commit procedure above for commits. Clean up only verified merged worktrees with no pending work.

Write code, commits and PR descriptions in English. Explain each PR to the user in simple Slovak.

## Avoiding merge conflicts

Branches run in parallel, so do not edit shared lists. Add your own file instead:

- A new `rta` command is a new module in `rta/commands/` with `register(commands)`. `rta/cli.py` finds it on its own; do not edit `rta/cli.py` or another command's module for it.
- A component with settings of its own subclasses `rta.config.RtaSettings` in its own module and loads them with `rta.config.load(ItsSettings)`. Every environment name starts with `RTA_`, `MEKO_` or `AMP_`, because the tests clear settings by these prefixes; `RTA_TEST_*` is reserved for the tests' own variables. Do not add a new component's fields to `rta.config.Settings` (it holds the Meko gateway's and the event store's), and do not add a list to `tests/conftest.py`.
- A component's documentation goes in its own `docs/<component>.md`. Do not add sections to `README.md`; it is rewritten once before submission.
- Settings examples go in one block of your own at the end of `.env.example`. `.gitattributes` merges this file by union, so two new blocks are both kept. Only append there; change an existing line in a PR of its own, since a union merge would keep both versions of it.
- Add a dependency in a small PR of its own, or merge `main` just before adding it. On a `uv.lock` conflict, take main's version (`git checkout --theirs uv.lock` while merging `main`), then run `uv lock` with the merged `pyproject.toml`.

Keep branches current, so conflicts stay small:

- Draft PRs: the agent that owns the branch merges `main` into it in the branch's worktree, at the start of each session on that branch and before each push. Run `git fetch origin`, then `git merge origin/main`. Never rebase. Run `git config rerere.enabled true` once, so Git reuses a resolution it has seen.
- Ready PRs: merge `main` only when GitHub reports a conflict or a required check fails on the current `main`, and follow the draft rules above. Review fixes and requested changes follow those rules too.
- When a PR merges into `main`, the agent that coordinates the PRs tells the owners of the other open PRs. As the one exception to the first point, it may merge `main` into a branch itself, in that branch's existing worktree, only when `git status` there is clean and, after `git fetch origin`, the local head equals `origin/<branch>`.
- Keep PRs small and short-lived. Split a large feature into PRs that can merge on their own.

A merge of `main` into an approved head is accepted, and needs no full review, only when all of these hold:

1. It has exactly two parents, and its first parent is the approved head: the reviewed SHA, or an earlier accepted merge.
2. Its second parent is on `main`: after `git fetch origin`, `git merge-base --is-ancestor <merge-sha>^2 origin/main` succeeds.
3. `git show --remerge-diff <merge-sha>` prints no diff, so the merge is exactly Git's automatic merge. If it prints a diff, the merge resolved a conflict, even one that rerere resolved: an independent reviewer must approve that resolution before the merge is accepted.
4. The required checks pass on it.

Record each accepted merge in the PR body with its SHA, the `main` SHA it merged and, after a conflict, the review of its resolution. A merge that fails a condition is a normal change and needs a fresh review of the full diff.
