---
name: git-workflow
description: Required workflow for every change in this repository. Use whenever you change files here, including code, docs, config and skills. You work on a branch, commit, get an independent review from Codex gpt-6.2-sol at high effort, commit the fixes, open a pull request, and explain the PR to the user in simple Slovak. The user merges. Never merge yourself.
---

# Git workflow

Every change reaches `main` through a reviewed pull request that the user merges. Follow these steps in order. Run each shell command on its own and stop if it fails; this way the steps work in Bash, PowerShell 5.1 and cmd.

## 0. Prerequisites

- The independent review runs through T3 Code's `delegate_task` tool. If you are not running inside T3 Code, or that tool is missing, stop before step 3 and tell the user. Do not substitute another reviewer.
- The GitHub CLI (`gh`) must be installed and logged in with push access to the repository. Check with `gh auth status`; if it fails, stop and tell the user.
- The remote is `origin` and the base branch is `main`. **The base for branching, review and the PR is always `origin/main`**, never local `main`, because local `main` may be stale or carry unpushed commits.

## 1. Branch

**Resuming existing work?** If a branch or an open PR for this task already exists, do not start over from `main` and do not create a second PR:

1. `git fetch origin`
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

## 3. Independent review (required)

After committing, have a reviewer with **no access to your conversation** check the branch.

- **Reviewer:** `delegate_task` with `target: {providerInstanceId: "codex", model: "gpt-6.2-sol", options: {reasoningEffort: "high"}}`, `role: "review"`, `mode: "wait"`. Call `orchestrator_capabilities` once per thread before the first `delegate_task`.
- If that provider or model is unavailable, stop and tell the user. Do not switch to a different reviewer without their approval, and do not skip the review.
- **You need a finished verdict before continuing.** If the wait times out while the reviewer is still running, follow the tool's `next` instructions until the result arrives. If the review ends without a verdict (failed, cancelled, or no APPROVE / CHANGES REQUESTED line), do not publish. Retry once with a new `delegate_task` for the same commit hash; if that also fails, stop and tell the user. No verdict means no push and no PR.
- The reviewer gets only the brief below: no summary of your reasoning, so its judgment stays independent.
- Record the commit hash you sent for review (`git rev-parse HEAD`).

Reviewer brief (fill in the placeholders):

```
You are an independent code reviewer for the repository at <absolute repo path>.
Run `git fetch origin`, then review branch <branch> at commit <commit hash> against origin/main:
`git diff origin/main...<commit hash>` and `git log origin/main..<commit hash>`. Read the changed files in full where needed.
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

## 4. Address the review

- Fix every blocker and should-fix finding, or write down why you rejected it. A nit is optional.
- Commit the fixes as a separate commit (for example `Address review feedback`) so the user can see what the review changed.
- **If you committed anything after the reviewed commit, run the review again** with a new `delegate_task` call. Use the same brief with the new commit hash, plus the previous findings. Repeat until the publish gate below is cleared.
- If you disagree with a blocker or should-fix finding, or it is still open after two re-reviews, stop and ask the user before opening the PR. The user's decision is final. List every rejected finding, your reason and the user's decision in the PR.
- **Publish gate:** you may publish only the last reviewed commit, and only if either the reviewer returned APPROVE for it or the user explicitly authorized publishing it. No commits may follow it. That commit's hash is the `<cleared hash>` used in section 5.

## 5. Push and open or update the PR

1. Push exactly the cleared commit, by hash, so a newer unreviewed commit can't slip in: `git push origin <cleared hash>:refs/heads/<branch>`. Then set tracking with `git branch --set-upstream-to=origin/<branch>`.
2. Find this repository's own open PR for the branch: `gh pr list --repo surovytobias7/remember-the-attacker --head <branch> --base main --state open --json number,url,isCrossRepository`. Use only an entry with `"isCrossRepository": false`; a PR from a fork never counts.
3. If there is none, run `gh pr create --repo surovytobias7/remember-the-attacker --base main --head <branch> --title "<title>" --body-file <file>`. If there is one, update it with `gh pr edit <number> --repo surovytobias7/remember-the-attacker --body-file <file>`. Write the body file **outside the repository** so it can't get committed.
4. Link the PR to the T3 thread with `link_pull_request`.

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
- that the PR is ready for them to merge, and what to check before merging, if anything

Explain technical terms the first time they appear. Do not paste the whole diff.
