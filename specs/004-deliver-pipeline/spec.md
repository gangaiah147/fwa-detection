# Feature spec: Coordinated delivery (`/deliver`)

| Field | Value |
|---|---|
| Feature ID | 004-deliver-pipeline |
| Status | DRAFT (2026-12-14). Needs review before merge. |
| Governed by | `.specify/memory/constitution.md` (Articles VII, VIII, X) |
| Depends on | 002 (Test Writer, Code Review Agent), 003 (Build Agent, CI) |

## 1. Summary
Today a person starts each agent by hand, and only CI stops anything automatically. This feature adds one command, `/deliver <feature> <task>`, that runs the agents in a fixed order for one task. It opens a **draft** PR every time, posts the review as inline PR comments, and stops the PR from passing checks when the review or the build finds a serious problem.

```
/deliver 001 T060
  1 plan shown, person says OK
  2 Test Writer writes failing tests          (Article VII: tests first)
  3 implement until tests pass (max attempts from config)
  4 Code Review Agent, using the github-code-review skill, reviews the commits
  5 Build Agent runs CI's gates locally
  6 commit, push, open DRAFT PR
  7 post the review as inline PR comments ("PR review")
  8 verdict
      clean   -> remove "blocked" label, mark PR ready, request reviewers
      blocked -> keep draft, add "blocked" label -> Review gate check fails -> GitHub notifies
```

No agent changes role. The Test Writer still writes only under `tests/`. The Code Review Agent and Build Agent stay read-only. The coordinator (the developer's Claude Code session running `/deliver`) commits, pushes, opens the PR and posts the comments, because the developer asked it to. No one but a person merges.

## 2. User stories

| ID | As a... | I want... | So that... |
|---|---|---|---|
| US-401 | Developer | one command that runs tests-first, review and build in order | I can't skip a step by accident |
| US-402 | Developer | the review posted on the PR next to the lines it's about | findings are fixed where they are |
| US-403 | Reviewer | a PR with serious findings to be unmergeable until fixed | blocked work can't slip in |
| US-404 | Developer | to be told when the flow stops, and why | I don't find out later |

## 3. Requirements: coordinator

| ID | Requirement |
|---|---|
| FR-401 | `/deliver` shall stop before any change if the working tree is not clean, the current branch is `main`, or the task's requirement IDs are not in the feature's `spec.md`. |
| FR-402 | `/deliver` shall show the plan and wait for the person's OK before writing tests or code. |
| FR-403 | `/deliver` shall run, in order: Test Writer, implementation, Code Review Agent, Build Agent. |
| FR-404 | `/deliver` shall stop the implementation loop after the number of attempts in `.claude/deliver.json` (`max_implement_attempts`), and continue to review and build so the failure is recorded. |
| FR-405 | `/deliver` shall commit with the task and requirement IDs in the message, push to the remote that matches the canonical repo, and open the PR as a draft. |
| FR-406 | `/deliver` shall never merge, approve, force-push or push to `main`. |
| FR-407 | `/deliver` shall append every finding to the feature's `review.md`, with Source = Code Review Agent. |

## 4. Requirements: review

| ID | Requirement |
|---|---|
| FR-411 | The Code Review Agent shall follow `.claude/skills/github-code-review/SKILL.md` and, in addition, the project checks in its definition (constitution, spec acceptance criteria). |
| FR-412 | The Code Review Agent shall rate each finding P0, P1, P2 or P3, as the skill defines. |
| FR-413 | The Code Review Agent shall end its report with a JSON block that lists every finding with `severity`, `title`, `file`, `line`, `what`, `defect_lines` and `fix`. |
| FR-414 | The Build Agent shall end its report with a JSON block with `overall`, `sha` and one entry per gate. |
| FR-415 | Both agents stay read-only. Neither posts to GitHub. |

## 5. Requirements: posting and verdict (`tools/post_review.py`)

| ID | Requirement |
|---|---|
| FR-421 | The tool shall reject a findings or build file that is not valid JSON, has an unknown severity or gate result, lacks a required field, or has an empty `gates` list, and name the field. It shall reject a `--repo` that is not `canonical_repo` in `.claude/deliver.json`. |
| FR-422 | The PR shall be **blocked** when any finding's severity is in `block_on` in `.claude/deliver.json`, or the build `overall` is not `PASS`, or any gate is not `PASS`. Otherwise it is **clean**. |
| FR-423 | The tool shall post one PR review with event `COMMENT`. Each finding whose file and line are in the PR diff becomes an inline comment on that line. Every other finding is listed in the review body. No finding is dropped. |
| FR-424 | The review body shall show the verdict, a table of build gates, the count of findings per severity, the `block_on` setting, and the line "A person must review and merge this PR. Agent findings are advice (Article VIII)." |
| FR-425 | The tool shall read the PR's draft state and labels first, and change only what differs. On **blocked**, it shall add the label `blocked` (creating it if needed) and put the PR in draft. On **clean**, it shall remove `blocked`, mark the PR ready for review and request the reviewers in `.claude/deliver.json` (`reviewers`). It shall not ignore any `gh` error. |
| FR-426 | The tool shall exit 0 when clean, 3 when blocked, 2 on bad input (nothing posted), and 4 when a GitHub step fails. When blocked, it shall apply the label and draft state **before** posting the review, so a failure leaves the PR blocked (fail closed). |
| FR-427 | The tool shall call `gh` with an argument list, never through a shell, and shall not print or log the GitHub token. |
| FR-428 | Thresholds and lists (`block_on`, `reviewers`, `max_implement_attempts`, `blocked_label`) shall come from `.claude/deliver.json`, not code. |

## 6. Requirements: Review gate check

| ID | Requirement |
|---|---|
| FR-431 | A GitHub Actions check named `Review gate` shall fail while the PR has the label `blocked`, and pass otherwise. |
| FR-432 | The check shall rerun when a label is added or removed, when the PR is marked ready or draft, and on new commits. |
| FR-433 | The check shall read labels from the event through an environment variable, not by placing them in the script. Its token shall be read-only. |

## 7. Notification

| Event | Who is notified, and how |
|---|---|
| Blocked | The developer, by GitHub's failed-workflow notification for the `Review gate` run they triggered (Settings > Notifications > Actions). The terminal also shows the verdict and the PR link. |
| Clean | The reviewers in `.claude/deliver.json`, by GitHub's review request. |

GitHub does not notify you of your own comments or labels. That's why the failing check is the notification for the developer.

## 8. Acceptance criteria

- AC-401-1: When the working tree has uncommitted changes, `/deliver` shall stop before writing any file. (Checked statically: the `git status --porcelain` precondition comes before the Test Writer step in `deliver.md`.)
- AC-403-1: `deliver.md` shall run test-writer, then implementation, then code-reviewer, then build-agent, in that order.
- AC-406-1: `deliver.md` shall forbid merge, approve, force-push and pushing to the base branch.
- AC-422-1: When the findings contain one finding whose severity is in `block_on`, the verdict shall be blocked.
- AC-422-2: When every finding's severity is outside `block_on` and every gate is `PASS`, the verdict shall be clean.
- AC-422-3: When there are no findings and one gate is `FAIL` or `SKIPPED`, the verdict shall be blocked.
- AC-423-1: When a finding's line is an added or context line on the new side of the PR diff, it shall be an inline comment. When it isn't, or the file isn't in the diff, or `line` is null, it shall appear in the review body.
- AC-423-2: The number of inline comments plus the number of findings listed in the body shall equal the number of findings.
- AC-424-1: The review body shall contain the verdict, every gate with its result, and the Article VIII line.
- AC-421-1: When a finding has severity `P5`, or lacks `file`, the tool shall exit 2, name the problem and post nothing.
- AC-421-2: When the build report has an empty `gates` list, the tool shall exit 2 and name `gates`.
- AC-421-3: When `--repo` differs from `canonical_repo`, or a segment is `.` or `..`, the tool shall exit 2 and post nothing.
- AC-423-3: When an added line contains a form feed or U+2028, the new-side line numbers after it shall not shift.
- AC-425-1: When the PR is already a draft, the blocked path shall not run `gh pr ready --undo`. When the label is absent, the clean path shall not run `--remove-label`. When the PR is ready, the clean path shall not run `gh pr ready`.
- AC-426-2: When any `gh` call fails, the tool shall exit 4 with a message naming the step. When blocked, the label and draft calls shall come before the review post.
- AC-426-1: When blocked, the tool shall exit 3, and when clean, exit 0.
- AC-427-1: Every `gh` call shall pass a list of arguments to `subprocess.run` with no `shell=True`.
- AC-431-1: The `Review gate` workflow shall fail when the labels include `blocked` and pass when they don't.
- AC-432-1: The workflow shall trigger on `pull_request` types `opened`, `reopened`, `synchronize`, `labeled`, `unlabeled`, `ready_for_review` and `converted_to_draft`.
- AC-433-1: The workflow's permissions shall be read-only, and the label list shall reach the script only through `env`.

## 9. Constitution check

| Article | Status | Note |
|---|---|---|
| VII Spec first, tests first | Pass | Test Writer runs before implementation (FR-403). |
| VIII Agents stay in their lane | Pass | No agent's write scope changes. The coordinator acts for the developer. |
| X Human review of AI output | Pass | Draft PR, then a person reviews and merges (FR-406, FR-424). |

## 10. Out of scope
Running `/deliver` in CI (it would need an API key). Teams or Slack messages. Auto-merge. Running the GitOps Agent (that stays a separate, later step after a person merges).

## 11. Change log

| Date | Change |
|---|---|
| 2026-12-14 | First draft. Review standard is the `github-code-review` skill with P0 to P3 severities; P0 and P1 block by default. |
| 2026-12-14 | After the first `/deliver`-style review of this feature (PR #2): exit 4 and fail-closed order (FR-426), state-based label and draft changes (FR-425), repo and empty-gates checks (FR-421). Added AC-421-2, AC-421-3, AC-423-3, AC-425-1, AC-426-2, AC-403-1, AC-406-1. |
