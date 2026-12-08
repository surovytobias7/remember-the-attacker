# Agent instructions

Use the [Worktrunk skill](.claude/skills/worktrunk/SKILL.md) for this repository. It replaces the global git-workflow instructions here. The bundled skill and references come from [Worktrunk v0.83.0](https://github.com/max-sixty/worktrunk/tree/v0.83.0/plugins/worktrunk/skills/worktrunk). On Windows, use `git-wt` for the upstream `wt` commands.

Use one worktree and branch per task. Fetch `origin` and start new work from `origin/main`. Reuse the worktree and PR when continuing a task. Stage only completed changes, run the applicable checks, and push logical commits to the task branch.

Open a draft PR against `main`. When the whole PR is ready, use T3 Code's `delegate_task` to request an independent review of its full diff from Codex gpt-6.2-sol at high effort. Group fixes for a follow-up review. Mark the reviewed PR ready after approval. The user merges on GitHub. Agents use Worktrunk's PR workflow and clean up only verified merged worktrees with no pending work.

Write code, commits and PR descriptions in English. Explain each PR to the user in simple Slovak.
