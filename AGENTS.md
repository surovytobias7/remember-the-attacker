# Agent instructions

Use the [Worktrunk skill](.claude/skills/worktrunk/SKILL.md) for this repository. It replaces the global git-workflow instructions here. The bundled skill and references come from [Worktrunk v0.83.0](https://github.com/max-sixty/worktrunk/tree/v0.83.0/plugins/worktrunk/skills/worktrunk). On Windows, use `git-wt` for the upstream `wt` commands.

Use one worktree and branch per task. Fetch `origin` and start new work from `origin/main`. Reuse the worktree and PR when continuing a task. Before pushing to an existing ready PR, return it to draft and confirm its draft status. Run the applicable checks. Stage only completed changes with explicit paths or hunks, then inspect the entire staged diff. If it contains unrelated staged work, stop and preserve the index. Otherwise use `git commit` and push the task branch.

Open a draft PR against `main`. When the whole PR is ready, use T3 Code's `delegate_task` to request an independent review of its full diff from Codex gpt-6.2-sol at high effort. Record the base and head SHAs for the review. Group fixes for a follow-up review. Immediately before and after marking ready, verify the target is main, the head is the approved SHA, and the current PR diff matches the reviewed diff. Confirm GitHub reports draft immediately before the transition and ready immediately afterwards. If the check fails or the result is uncertain, restore draft status and confirm it on GitHub. Report any unconfirmed status. Request a fresh review when the head or diff changes. The user merges on GitHub. Agents use Worktrunk's PR workflow and clean up only verified merged worktrees with no pending work.

Write code, commits and PR descriptions in English. Explain each PR to the user in simple Slovak.
