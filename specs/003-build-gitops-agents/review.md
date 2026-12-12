# Review log: Delivery agents

## 1. Spec review checklist

| Check | Status | Notes |
|---|---|---|
| Each agent's scope limits are testable | Pass | AC-306-1, AC-322-1, AC-325-1 |
| Output format of each agent defined | Pass | AC-307-1, FR-324, AC-326-1 |
| No new secret or API key | Pass | FR-314, FR-334 |
| Audit log volume cannot be pruned by GitOps | Pass | FR-332 |
| Constitution amendment approved | Open | Spec section 7, T312 |
| Hook enforcement of GitOps limits | Open | T309. Until then, limits are instructions only. |

## 2. Verification log

| Date | Check | Result | Notes |
|---|---|---|---|
| 2026-12-12 | `ruff check .` | Pass | After T300 |
| 2026-12-12 | `pytest -q` | Pass | 638 passed before 003 tests; 701 passed after (63 in `test_delivery_config.py`) |
| 2026-12-12 | `kubectl kustomize deploy` | Pass | Renders GHCR image, `IfNotPresent` |
| 2026-12-12 | Build Agent, first run | Pass | 7 of 7 gates, coverage 96%, no container left, tree unchanged |
| | CI on the 003 PR | | |

## 3. Agent findings

| Date | Agent | Finding | Severity | Resolution |
|---|---|---|---|---|
| 2026-12-12 | Code Review | Rollback branch name collides with the original deploy branch | Blocker | FR-323 timestamped branch names |
| 2026-12-12 | Code Review | No tests for any 003 AC | Blocker | `tests/unit/test_delivery_config.py` for static ACs; runtime ACs manual (T311) |
| 2026-12-12 | Code Review | `packages: write` on PR runs; token persisted by checkout | Should fix | Separate push job, `persist-credentials: false` (AC-314-1) |
| 2026-12-12 | Code Review | Non-root gate passes when `id` fails | Should fix | Check `uid` non-empty |
| 2026-12-12 | Code Review | `cancel-in-progress` can cancel a main push | Should fix | PR only (FR-316) |
| 2026-12-12 | Code Review | Repo name mismatch between `origin` and the canonical repo | Should fix | Push job checks `newName`; quickstart names the canonical repo |
| 2026-12-12 | Code Review | Cascade delete of the Application would delete the audit PVC | Should fix | `Delete=false,Prune=false` annotations (AC-332-2) |
| 2026-12-12 | Code Review | Status reports the template image, not the running image | Should fix | Read `containerStatuses` (AC-326-1) |
| 2026-12-12 | Code Review | No clean-tree check; might stage other files; no return on failure | Should fix | FR-328 |
| 2026-12-12 | Code Review | Denylists have gaps (helm, argocd, gh api) | Should fix | Allowlists in both agents (FR-325, FR-306) |
| 2026-12-12 | Code Review | Article VIII change in effect before approval | Should fix | Marked pending in CLAUDE.md and 002; merge waits on T312 |
| 2026-12-12 | Build Agent | 8 definition issues: cache files vs "no files", MSYS path conversion, uid check, leftover container, branch, Python version, labels, eval gate | Should fix | All addressed in `build-agent.md` |
