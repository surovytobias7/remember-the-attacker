---
name: git-workflow
description: Required workflow for every change in this repository. Use whenever you change files here, including code, docs, config and skills. Push logical commits to a draft pull request, then have Codex gpt-6.2-sol review the complete PR at high effort. Explain the PR to the user in simple Slovak. The user merges. Never merge yourself.
---

# Git workflow

Every change reaches `main` through a reviewed pull request that the user merges. Follow these steps in order. Run each shell command on its own and stop if it fails; this way the steps work in Bash, PowerShell 5.1 and cmd.

## 0. Prerequisites

- The independent review runs through T3 Code's `delegate_task` tool. If you are not running inside T3 Code, or that tool is missing, keep the PR in draft and tell the user when it is time for review. Do not substitute another reviewer.
- The GitHub CLI (`gh`) must be installed and logged in with push access to the repository. Check with `gh auth status`; if it fails, stop and tell the user.
- The remote is `origin` and the base branch is `main`. **The base for branching, review and the PR is always `origin/main`**, never local `main`, because local `main` may be stale or carry unpushed commits.

## 1. Branch

**Resuming existing work?** If a branch or an open PR for this task already exists, do not start over from `main` and do not create a second PR:

1. In a single-branch clone, if the task branch exists on the remote (check `git ls-remote --heads origin refs/heads/<branch>`) and is outside the configured fetch refspec, run `git remote set-branches --add origin <branch>`. Then run `git fetch origin`.
2. `git switch <branch>`
3. Check whether the branch is on GitHub: `git rev-parse --verify origin/<branch>`. If this command fails, the branch was never pushed; that is expected, not an error, so skip the comparison and go to step 4. Otherwise compare the two directly: `git rev-list --left-right --count HEAD...origin/<branch>` prints `<local-only> <remote-only>`. If only the remote has new commits, run `git merge --ff-only origin/<branch>`. If both sides have new commits, stop and ask the user.
4. Continue with section 2 (Build and commit).

Otherwise:

1. `git fetch origin`
2. `git switch -c <type>/<short-kebab-description> origin/main`

Branch types: `feat`, `fix`, `chore`, `docs`, `refactor`, `test`. Use one branch per logical change, and never commit directly to `main`.

## 2. Build and commit

- Keep the change focused on one purpose. Split unrelated work into separate branches and PRs.
- Run the project's checks if any exist (tests, linter, type checker) and fix failures before committing.
- Never commit secrets: `.env` files, API keys, Meko tokens (`mko_tkn_...`), credentials. Check `git status` and `git diff --staged` before each commit.
- Write commit messages as a short imperative subject (under 72 characters), a blank line, and a body explaining *why* when it isn't obvious. End each message with the attribution lines the session requires.

## 3. Push milestones to one draft PR

- Before pushing to an existing PR, check its draft status as described below. At each finished milestone, check the outgoing commits and files against the task scope, including secrets and personal data. Push the verified branch head with `git push origin <head-sha>:refs/heads/<branch>`. For a single-branch clone whose fetch refspec omits the task branch, add it with `git remote set-branches --add origin <branch>` and run `git fetch origin`. Set tracking with `git branch --set-upstream-to=origin/<branch>`. If the push is rejected, fetch and inspect the divergence. Never force-push.
- Find the open PR with `gh pr list --repo surovytobias7/remember-the-attacker --head <branch> --base main --state open --json number,url,isCrossRepository,isDraft`. Use the entry from this repository (`isCrossRepository: false`). If more work is needed on an existing ready PR, return it to draft with `gh pr ready <url> --undo` before pushing changes.
- If there is no matching PR, open one with `gh pr create --repo surovytobias7/remember-the-attacker --draft --base main --head <branch> --title "<title>" --body-file <file>`. Write the English description outside the repository. Link the PR in T3 with `link_pull_request`. Subsequent pushes update this PR. Keep the description and review status current with `gh pr edit <url> --body-file <file>`.
- Ordinary commits and milestone pushes need no delegated review. If the task ends at a checkpoint, report the draft URL and the work still pending.

## 4. Review the completed PR

When the planned changes and checks are complete, request one independent review of the full PR diff. Fetch origin, read the current PR head and base branch with `gh pr view <url> --json headRefOid,baseRefName`, and record the fetched base SHA and pushed head SHA. Verify the base is main and the head matches the intended local commit.

- Use T3 Code's `delegate_task` with `target: {providerInstanceId: "codex", model: "gpt-6.2-sol", options: {reasoningEffort: "high"}}`, `role: "review"`, `mode: "wait"`. Call `orchestrator_capabilities` once per thread before the first delegation.
- Give the independent reviewer only the brief below. If the reviewer is unavailable, keep the PR in draft and tell the user. If a running review times out, follow the tool's `next` instruction. If it ends without a verdict, retry once for the same revision. If the retry ends without a verdict, report the blocker.

Reviewer brief (fill in the placeholders):

```
You are an independent code reviewer for the repository at <absolute repo path>.
Run `git fetch origin`, then review PR <url> on branch <branch> using its recorded base and head:
`git diff <base-sha>...<head-sha>` and `git log <base-sha>..<head-sha>`. Read the changed files in full where needed.
Do NOT edit, commit, push, or create files. This is a read-only review.

Report findings, most severe first, each with file:line, severity (blocker / should-fix / nit), the problem, and a concrete failure scenario. Check for:
- correctness bugs and unhandled edge cases
- committed secrets, API keys, tokens or personal data
- changes outside the stated purpose: <one-line purpose of the change>
- missing or broken tests for new behavior, and docs that no longer match the code
- anything that would fail on Windows or in a fresh clone
<If this is a re-review: "A previous review reported the findings below. Check whether each is fixed, and review the whole change again, including the new fix commits.">

End with a verdict line: APPROVE, or CHANGES REQUESTED.
```

## 5. Resolve feedback and hand off

- For CHANGES REQUESTED, keep the PR in draft. Address blockers and should-fix findings together, rerun applicable checks and push the fixes in logical commits. Request a fresh review of the full updated PR when the batch is complete. Include the previous findings. Nits are optional.
- If you disagree with a blocker or should-fix finding, or it remains open after two follow-up reviews, ask the user to decide. Document the finding, reason and decision in the PR. Permission to push is distinct from permission to mark a PR ready with outstanding findings.
- Before marking ready, verify the live PR head still matches the approved SHA and the base branch is still main. If the head changed, batch outstanding work before requesting another review. If the base advanced, verify the reviewed diff still matches the current PR diff and required checks still pass. Re-review a changed diff and resolve conflicts before handoff.
- Once the current revision has APPROVE (or the user explicitly accepts the outstanding findings for handoff), update the PR description. Check the live head and base immediately before and after `gh pr ready <url>`. If the pre-check fails, keep the PR in draft. If the ready operation has an uncertain outcome, the post-check fails, or the revision differs after marking ready, attempt `gh pr ready <url> --undo` and confirm the draft status with `gh pr view <url> --json isDraft`. Report any unconfirmed status explicitly. Verify the base and head again and apply the review rules above before handoff. Report the review verdict and actual check status. Only the user merges.

The PR body, in English:

- **What:** what changed, in 2–4 bullets
- **Features / functions:** each new function, command, file or behavior, in one line
- **Why:** the reasoning and the alternatives you rejected
- **How it was checked:** the checks you ran and their results
- **Independent review:** reviewer model and effort, each round's verdict, what was fixed, and any rejected findings with the reason
- End with the attribution line the session requires.

**Never merge the PR, approve it, or enable auto-merge.** The user merges.

## 6. Explain it to the user

Finish with a short explanation **in simple Slovak** for someone who is still learning:

- the PR link
- **Čo je nové:** what changed, in plain words
- **Ako to funguje:** the new features or functions and what each one does
- **Prečo takto:** why we built it this way
- **Kontrola:** what the independent review found and how it was handled
- whether the PR is still a draft or is ready for the user to merge, including any pending checks

Explain technical terms the first time they appear. Do not paste the whole diff.
