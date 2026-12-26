---
description: Review the unpushed commits with the Code Review Agent and record the result, so a push is allowed when clean (spec 007).
---

Target: $ARGUMENTS (optional base ref; default the branch's upstream, else `origin/main`). Spec: `specs/007-pre-push-review/spec.md`.

1. Find the range: `git rev-parse --abbrev-ref --symbolic-full-name @{upstream}`. If that fails, use the target, else `origin/main`. Show `git log --oneline <base>..HEAD`. If it is empty, say there is nothing to push and stop.
2. Use the **code-reviewer** agent on `<base>..HEAD`. It is read-only and follows the `github-code-review` skill. Save the fenced `json` block at the end of its report to `.deliver/push/findings.json` (git-ignored). If the block is missing or invalid, ask once for only the block; if it still fails, STOP.
3. Run `python tools/mark_reviewed.py --findings .deliver/push/findings.json`. It writes `.deliver/reviewed/<HEAD sha>.json` with `allow_push` true only when no finding is in `block_on`.
4. Report the verdict and each finding (severity, `file:line`, title). If clean, the push guard and the pre-push hook now allow `git push` of this HEAD. If blocked, list the P0/P1 findings to fix; don't push.

Never push, merge or change files here except the two files under `.deliver/`. A new commit needs a new review.
