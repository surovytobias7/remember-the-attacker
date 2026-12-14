# Agent instructions

Use the [Worktrunk skill](.claude/skills/worktrunk/SKILL.md) for this repository. It replaces the global git-workflow instructions here. The bundled skill and references come from [Worktrunk v0.83.0](https://github.com/max-sixty/worktrunk/tree/v0.83.0/plugins/worktrunk/skills/worktrunk). On Windows, use `git-wt` for the upstream `wt` commands. Use the [merge-conflicts skill](.claude/skills/merge-conflicts/SKILL.md) before starting a branch, before merging `main` and when a PR conflicts with `main`.

Use one worktree and branch per task. Fetch `origin` and start new work from `origin/main`. Reuse the worktree and PR when continuing a task. Before pushing to an existing ready PR, return it to draft and confirm its draft status. Run the applicable checks. Stage only completed changes with explicit paths or hunks, then inspect the entire staged diff. If it includes unrelated work, local environment files, private data or credentials, stop and preserve the index. Otherwise use `git commit`. Before pushing, record the intended head SHA, verify the destination and inspect every outgoing commit through that SHA, including earlier unpublished changes. Stop if any outgoing commit contains unrelated work, local configuration files such as `.env`, private data or credentials, even when a later commit removes them. Publish with `git push --no-follow-tags origin <verified-sha>:refs/heads/<task-branch>`. Never force-push, including with a lease. Stop on divergence and preserve both histories.

Open a draft PR against `main`. When the whole PR is ready, request an independent review of its full diff. For every review, including follow-ups, use T3 Code's `delegate_task` to request it from a separate agent that did not author the changes. Prefer Codex gpt-6.3-astra at medium effort. If its usage limit prevents it from completing the review, immediately delegate the review to Claude Sonnet 5.5 at medium effort in a fresh context without the authoring conversation. Use Codex again for the next review it can run. If Codex fails for a reason other than its usage limit, or the Claude fallback cannot complete the review, report the blocker and keep the PR in draft. Mark the PR ready only after an independent reviewer approves the current head and full diff. The approved head may also be a later accepted merge of `main`, as defined in [Avoiding merge conflicts](#avoiding-merge-conflicts). Record the base and head SHAs and the reviewer for each review. Group fixes for a follow-up review. Review rounds follow [Review rounds](#review-rounds). Immediately before and after marking ready, verify the target is main, the head is the approved SHA, and the current PR diff matches the reviewed diff. When the head is an accepted merge of `main`, verify its recorded conditions instead of comparing the diffs. If main advanced, confirm mergeability and passing CI checks on the current base before handoff. Report the actual check status. Confirm GitHub reports draft immediately before the transition and ready immediately afterwards. If the check fails or the result is uncertain, restore draft status and confirm it on GitHub. Report any unconfirmed status. Request a fresh review when the head or diff changes, except for accepted merges of `main`. The owner merges on GitHub, or lets the agent that coordinates the PRs merge a ready PR whose approved head passes all CI checks, with `gh pr merge <number> --merge`. Use Worktrunk for worktree operations and the selective Git commit procedure above for commits. Clean up only verified merged worktrees with no pending work.

Write code, commits and PR descriptions in English. Explain each PR to the user in simple Slovak.

## Review rounds

A PR's reviews are numbered in rounds: the first review is round 1, and each follow-up review is the next round. A round is one review that finishes and reports a verdict on a head. A review that fails to run, for example at a usage limit, is not a round, and the fallback review that replaces it keeps the same round number.

- Every review brief states the round number and these rules. It asks the reviewer to mark each finding as blocking or non-blocking, and to approve when no blocking finding remains. The reviewer's marking decides. A verdict with no blocking finding counts as an approval, whatever the reviewer calls it.
- A finding is blocking when it is a bug, a wrong result, a leak of labels or secrets, data loss, documentation that contradicts the code, or a rule or document that contradicts itself or another rule. Everything else is non-blocking.
- Fix every finding of the first round. From the second round on, fix only the blocking findings. Record the others under "Follow-ups" in the PR description and do not fix them in that PR.
- When a round reports a blocking finding, make the fixes this round requires (see above), push and request the next round. The owner's approval is not needed for any round. Keep the PR in draft until a round approves, and tell the owner the outcome of each round. If a blocking finding cannot be fixed, keep the PR in draft and report the blocker to the owner.
- After an approval, any change to the approved head other than an accepted merge of `main` needs a fresh review, whatever its cause: for example a further change the owner asked for, a local merge of `main` that changes more than its conflicts need, or a fix for a failing check. That review is the next round, under the same rules.

## Avoiding merge conflicts

Branches run in parallel, so do not edit shared lists. Add your own file instead:

- A new `rta` command is a new module in `rta/commands/` with `register(commands)`. `rta/cli.py` finds it on its own; do not edit `rta/cli.py` or another command's module for it.
- A component with settings of its own subclasses `rta.config.RtaSettings` in its own module and loads them with `rta.config.load(ItsSettings)`. Every environment name starts with `RTA_`, `MEKO_` or `AMP_`, because the tests clear settings by these prefixes; `RTA_TEST_*` is reserved for the tests' own variables. Do not add a new component's fields to `rta.config.Settings` (it holds the Meko gateway's and the event store's), and do not add a list to `tests/conftest.py`.
- A change the protocol requires to be listed goes in a file of its own in `docs/protocol-changes/` (see its README), never at the end of the Changes section of `docs/evaluation-protocol.md`.
- A component's documentation goes in its own `docs/<component>.md`. Do not add sections to `README.md`; it is rewritten once before submission.
- Settings examples go in one block of your own at the end of `.env.example`. `.gitattributes` merges this file by union, so two new blocks are both kept. Only append there; change an existing line in a PR of its own, since a union merge would keep both versions of it.
- Add a dependency in a small PR of its own, or merge `main` just before adding it. On a `uv.lock` conflict, take main's version (`git checkout --theirs uv.lock` while merging `main`), then run `uv lock` with the merged `pyproject.toml`.

Keep branches current, so conflicts stay small. The CI checks are the three jobs of `.github/workflows/ci.yml`: Lint and test on ubuntu-latest and on windows-latest, and Event store on PostgreSQL 16 (`gh pr checks`).

- A branch without an approved head: the agent that owns it merges `main` into it in its worktree at the start of each session and before each push. Run `git fetch origin`, then `git merge origin/main`. Never rebase. Run `git config rerere.enabled true` once, so Git reuses a resolution it has seen. The next full review covers these merges.
- A branch with an approved head (a draft waiting to be marked ready, or a ready PR) takes `main` only through GitHub, and only when its head does not contain the latest `main` yet: after `git fetch origin`, `git merge-base --is-ancestor origin/main <head>` fails. For a ready PR, first return it to draft and confirm its draft status, as for any push. Record the PR head, run `gh pr update-branch <number>`, and when it succeeds, record the new head. It merged only when it printed "PR branch updated". When it printed "already up-to-date", nothing was merged and the head must not have changed; if the head changed anyway, that change is not the agent's merge and needs a fresh review of the full PR diff. Then run `git fetch origin` and `git merge --ff-only origin/<branch>` in the worktree. If GitHub cannot merge because of a conflict, run `git fetch origin`, then merge `origin/main` locally and resolve it. That merge is a normal change and needs a fresh review of the full PR diff.
- When a PR merges into `main`, the agent that coordinates the PRs tells the owners of the other open PRs. It may update a branch itself under the same rules, including the draft step, and only when no running task or session uses that branch's worktree.
- Keep PRs small and short-lived. Split a large feature into PRs that can merge on their own.

A merge of `main` into an approved head is accepted, and needs no review, only when all of these hold:

1. It is the new head that the agent's own successful `gh pr update-branch` produced, recorded with the head before the command, and that command printed "PR branch updated", not "already up-to-date". A merge from anywhere else never qualifies, even if GitHub signed it: GitHub also signs conflicts resolved by hand in its web editor.
2. `gh api "repos/{owner}/{repo}/commits/<merge-sha>" --jq ".commit.committer.name, .commit.verification.verified"` prints `GitHub` and `true`.
3. It has exactly two parents. The first is the approved head: the reviewed SHA, or an earlier accepted merge. The second is on `main`: after `git fetch origin`, `git merge-base --is-ancestor <merge-sha>^2 origin/main` succeeds.
4. All CI checks pass on it.

A local merge of `main` into an approved head is also accepted, and needs no review (owner's rule of 14 Dec 2026), when all of these hold:

1. It resolves every conflict by keeping both sides, as the [merge-conflicts skill](.claude/skills/merge-conflicts/SKILL.md) describes, and changes nothing that its conflicts do not need.
2. It has exactly two parents: the approved head (the reviewed SHA, or an earlier accepted merge) and a commit on `main`.
3. The full test suite and ruff pass locally, and all CI checks pass on it.

If resolving a conflict needs a real decision, or a check fails after the merge and needs a change, that change needs a fresh review of the full PR diff.

Record each accepted merge in the PR body with its SHA and the `main` SHA it merged, and for a local one, that it was conflict-only. Any other change to an approved head needs a fresh review of the full PR diff.
