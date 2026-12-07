---
name: git-workflow
description: Required workflow for every change in this repository. Use whenever you change files here, including code, docs, config and skills. You work on a branch, commit, get an independent review from Codex gpt-6.2-sol at high effort, commit the fixes, open a pull request, and explain the PR to the user in simple Slovak. The user merges. Never merge yourself.
---

# Git workflow

Every change reaches `main` through a reviewed pull request that the user merges. Follow these steps in order.

## 1. Branch

- Start from an up-to-date `main`: `git switch main && git pull --ff-only`.
- Create one branch per logical change, named `<type>/<short-kebab-description>`. Allowed types: `feat`, `fix`, `chore`, `docs`, `refactor`, `test`.
- Never commit directly to `main`.

## 2. Build and commit

- Keep the change focused on one purpose. Split unrelated work into separate branches and PRs.
- Run the project's checks if any exist (tests, linter, type checker) and fix failures before committing.
- Never commit secrets: `.env` files, API keys, Meko tokens (`mko_tkn_...`), credentials. Check `git status` and `git diff --staged` before each commit.
- Write commit messages as a short imperative subject (under 72 characters), a blank line, and a body explaining *why* when it isn't obvious. End each message with the attribution lines the session requires.

## 3. Independent review (required)

After committing, have a reviewer with **no access to your conversation** check the branch.

- **Reviewer:** T3 `delegate_task` with `target: {providerInstanceId: "codex", model: "gpt-6.2-sol", options: {reasoningEffort: "high"}}`, `role: "review"`, `mode: "wait"`. Call `orchestrator_capabilities` once per thread before the first `delegate_task`.
- If that provider or model is unavailable, stop and tell the user. Do not switch to a different reviewer without their approval, and do not skip the review.
- The reviewer gets only the brief below: no summary of your reasoning, so its judgment stays independent.

Reviewer brief (fill in the placeholders):

```
You are an independent code reviewer for the repository at <absolute repo path>.
Review branch <branch> against main. Run `git diff main...<branch>` and `git log main..<branch>`, and read the changed files in full where needed.
Do NOT edit, commit, push, or create files. This is a read-only review.

Report findings, most severe first, each with file:line, severity (blocker / should-fix / nit), the problem, and a concrete failure scenario. Check for:
- correctness bugs and unhandled edge cases
- committed secrets, API keys, tokens or personal data
- changes outside the stated purpose: <one-line purpose of the change>
- missing or broken tests for new behavior, and docs that no longer match the code
- anything that would fail on Windows or in a fresh clone

End with a verdict line: APPROVE, or CHANGES REQUESTED.
```

## 4. Address the review

- Fix every blocker and should-fix finding, or record why you rejected it. A nit is optional.
- Commit the fixes as a separate commit (for example `Address review feedback`) so the user can see what the review changed.
- If the fixes were substantial, run the review again with a new `delegate_task` call and the same brief.

## 5. Push and open the PR

- `git push -u origin <branch>`.
- Open the PR with `gh pr create --base main --head <branch> --title "<title>" --body-file <file>`. Write the body to a temporary file **outside the repository** so it can't get committed.
- The PR body, in English:
  - **What:** what changed, in 2–4 bullets
  - **Features / functions:** each new function, command, file or behavior, in one line
  - **Why:** the reasoning and the alternatives you rejected
  - **How it was checked:** the checks you ran and their results
  - **Independent review:** reviewer model and effort, the verdict, and what was fixed or rejected and why
  - End with the attribution line the session requires.
- Link the PR to the T3 thread with `link_pull_request`.
- **Never merge the PR, approve it, or enable auto-merge.** The user merges.

## 6. Explain it to the user

Finish with a short explanation **in simple Slovak** for someone who is still learning:

- the PR link
- **Čo je nové:** what changed, in plain words
- **Ako to funguje:** the new features or functions and what each one does
- **Prečo takto:** why we built it this way
- **Kontrola:** what the independent review found and how it was handled
- that the PR is ready for them to merge, and what to check before merging, if anything

Explain technical terms the first time they appear. Do not paste the whole diff.
