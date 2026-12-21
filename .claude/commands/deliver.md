---
description: Run one task end to end, tests first, then review and build, then a draft PR with the review posted as comments. Stops and blocks the PR on P0/P1 findings or a failed gate.
argument-hint: <NNN-feature> <task id> [--base <branch>]
---

Target: $ARGUMENTS. Spec: `specs/004-deliver-pipeline/spec.md`. Settings: `.claude/deliver.json` (call it CONFIG). Base branch: `--base` if given, else `main`.

You are the coordinator. You run the agents in order and do the git and GitHub steps for the developer, who asked for them by running this command. You never merge, approve, force-push or push to the base branch (FR-406). Agents keep their lanes: Test Writer writes only `tests/`, Code Review Agent and Build Agent are read-only.

Keep a short running status for the developer: one line per step, `OK` or `STOP` with the reason.

## 0. Preconditions (FR-401). Stop on any failure, before writing anything.
- `git status --porcelain` prints nothing.
- The current branch is not the base branch and not `main`. If it is, propose `git switch -c <feature>-<task>` and wait.
- The task exists in `specs/<feature>/tasks.md`, and each requirement ID it cites exists in `specs/<feature>/spec.md`.
- A git remote matches `canonical_repo` in CONFIG (`git remote -v`). Call it REMOTE.
- `gh auth status` succeeds.

## 1. Plan (FR-402)
Read the constitution, the task, its requirement IDs and acceptance criteria, and `plan.md`. Show a short plan: files to change, config keys used, tests expected. **Wait for the developer's OK.**

## 2. Tests first (Article VII)
**Rerun on the same branch:** if the task's tests already exist and the branch already has the task's commits, skip steps 2 and 3 unless the fixes changed behavior. In that case update the tests first with the test-writer, then go to step 3.

Use the **test-writer** agent for the task's acceptance criteria. Run the new tests and confirm they fail for the expected reason (missing behavior, not a syntax or import error in the test). If they already pass, say so and ask whether to continue.

## 3. Implement (FR-404)
Implement the smallest change that passes, reading every threshold from `config/thresholds.json`. Run `python -m pytest -q`. Make at most `max_implement_attempts` (CONFIG) attempts. If tests are still red after that, record `STOP: tests red after N attempts` and **continue to steps 4 to 7**, so the failure is reviewed, built, pushed as a draft and blocked. Don't loop further.

Commit the work: `git add` only the files you and the test-writer changed (list them), with message `<task id>: <summary> (<requirement IDs>)` and the attribution line your harness requires.

## 4. Code review (FR-411 to FR-413)
Use the **code-reviewer** agent on `<base>...HEAD`. It follows the `github-code-review` skill. Take the fenced `json` block at the end of its report and save it to `.deliver/<task id>/findings.json` (git-ignored). If the block is missing or invalid, ask the agent once to re-emit only the block. If it still fails, STOP and show the raw report.

## 5. Build (FR-414)
Use the **build-agent**. Save its fenced `json` block to `.deliver/<task id>/build.json` the same way.

## 6. Record and push (FR-405, FR-407)
1. Append every finding to `specs/<feature>/review.md` in the "Agent findings" table (date, `Code Review Agent`, `[Px] title` with `file:line`, severity, resolution left blank for a person). Add a row for the Build Agent's overall result. Commit: `<task id>: record agent review`.
2. Record that this HEAD was reviewed (spec 007, FR-726), so the push guard and the git pre-push hook allow the push, even of a blocked draft: `python tools/mark_reviewed.py --findings .deliver/<task id>/findings.json --allow-blocked`. Run it as its own command: the push guard checks a whole command before it runs, so a chained push would be blocked.
3. `git push -u REMOTE <branch>`, as a separate command.
4. If an open PR already exists for this branch (`gh pr view <branch> --repo <canonical_repo> --json number,isDraft,state`, with `state` = `OPEN`), reuse it. Otherwise open one as a **draft**: `gh pr create --repo <canonical_repo> --base <base> --head <branch> --draft --title "<task id>: <summary>" --body-file <temp file outside the repo>`. Body: the task and requirement IDs, what changed, the test summary, and "A person must review and merge this PR."

## 7. Post the PR review and set the verdict (FR-421 to FR-426)
Run:

```bash
python tools/post_review.py --repo <canonical_repo> --pr <number> \
  --findings .deliver/<task id>/findings.json --build .deliver/<task id>/build.json
```

- **Exit 0 (clean):** the review is posted, the `blocked` label removed, the PR marked ready, and reviewers in CONFIG requested.
- **Exit 3 (blocked):** the review is posted, the PR labelled `blocked` and kept as a draft. The `Review gate` check fails, and GitHub notifies the developer.
- **Exit 2 (bad input):** nothing was posted. Show the error. STOP.
- **Exit 4 (GitHub step failed):** the PR may be partly updated. When the verdict was blocked, the label and draft were applied first, so the PR fails closed. Show stderr and STOP. The developer checks the PR, then reruns.
- **Any other exit:** STOP, show stderr, and tell the developer the PR state may be partial.

## 8. Report to the developer
- Verdict: **CLEAN** or **BLOCKED**, and the PR link.
- Each step's status line from above.
- Findings count per severity. For each P0 and P1: title and `file:line`.
- Build gates that were not PASS.
- If blocked: "Fix the findings, commit the fixes, and run `/deliver <feature> <task id>` again on this branch. The rerun reuses the PR and clears `blocked` if it comes back clean. A person may also remove the label after deciding a finding is a false alarm."
- If clean: "A person reviews and merges. After merge, use the gitops-agent to deploy."
- Leave the task `[~]` in `tasks.md`. A person marks it `[x]` after the merge.
