# Agent instructions

Use the [Worktrunk skill](.claude/skills/worktrunk/SKILL.md) for this repository. It replaces the global git-workflow instructions here. The bundled skill and references come from [Worktrunk v0.83.0](https://github.com/max-sixty/worktrunk/tree/v0.83.0/plugins/worktrunk/skills/worktrunk). On Windows, use `git-wt` for the upstream `wt` commands.

Use one worktree and branch per task. Fetch `origin` and start new work from `origin/main`. Reuse the worktree and PR when continuing a task. Run the applicable checks. Stage only completed changes with explicit paths or hunks, inspect the staged diff, then use `git commit` and push the task branch.

Open a draft PR against `main`. When the whole PR is ready, use T3 Code's `delegate_task` to request an independent review of its full diff from Codex gpt-6.2-sol at high effort. Record the base and head SHAs for the review. Group fixes for a follow-up review. Before marking ready, verify the approved head and compare the reviewed diff with the current PR diff. If the head or diff changed, keep the PR in draft until Sol approves the updated PR. The user merges on GitHub. Agents use Worktrunk's PR workflow and clean up only verified merged worktrees with no pending work.

Write code, commits and PR descriptions in English. Explain each PR to the user in simple Slovak.
