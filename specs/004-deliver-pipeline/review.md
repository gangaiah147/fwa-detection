# Review log: Coordinated delivery

## 1. Spec review checklist

| Check | Status | Notes |
|---|---|---|
| No agent's write scope changes | Pass | Coordinator acts for the developer; agents stay read-only or `tests/` only |
| Verdict rules testable | Pass | AC-422-1 to AC-422-3 |
| Every finding reaches the PR | Pass | AC-423-2 |
| No new secret | Pass | Uses the developer's `gh` login; Review gate token is read-only |
| Review gate can't be bypassed by the PR itself | Partial | Label name read from the base commit. A PR can still edit `review-gate.yml`; mitigated by CODEOWNERS plus required code-owner review (T411). |
| Review gate required on `main` | Open | T411 |

## 2. Verification log

| Date | Check | Result | Notes |
|---|---|---|---|
| 2026-12-14 | Build Agent at 60aa887 | Pass | 7 of 7 gates, 791 tests, coverage 96% |
| 2026-12-14 | `post_review.py` on PR #2, first run | Pass | 11 of 11 findings posted inline; verdict CLEAN (no P0/P1); PR marked ready |
| 2026-12-14 | Tests red first for the fixes | Pass | 55 failed for missing behavior before the change; 867 pass after |
| 2026-12-14 | Rerun at 16710f9: Build Agent, re-review, `post_review.py` | Pass | 7 of 7 gates; earlier 11 findings confirmed fixed; 5 new P3 posted inline; CLEAN; `Review gate` check passed on GitHub |

## 3. Agent findings

| Date | Agent | Finding | Severity | Resolution |
|---|---|---|---|---|
| 2026-12-14 | Code Review Agent | gh failure after validation crashes; gate can fail open (`tools/post_review.py:365`) | P2 | Exit 4; blocked path labels before posting (FR-426, AC-426-2) |
| 2026-12-14 | Code Review Agent | A PR can edit `review-gate.yml` to bypass the gate (`.github/workflows/review-gate.yml:22`) | P2 | Wording fixed; `.github/CODEOWNERS` added; enforcement needs branch protection (T411) |
| 2026-12-14 | Code Review Agent | `gh pr view --repo` without a branch fails, so PR reuse never works (`deliver.md:39`) | P2 | Lookup by branch, `--head` on create (test_fr_405_pr_lookup_by_branch) |
| 2026-12-14 | Code Review Agent | AC-401-1 has no test (`deliver.md:13`) | P2 | `tests/unit/test_deliver_command.py` (AC-401-1, AC-403-1, AC-406-1) |
| 2026-12-14 | Code Review Agent | `splitlines` shifts line numbers on form feed or U+2028 (`tools/post_review.py:193`) | P3 | `split("\n")` (AC-423-3) |
| 2026-12-14 | Code Review Agent | `_tolerate` swallows every gh error (`tools/post_review.py:320`) | P3 | Removed; state read first, every error raises (AC-425-1) |
| 2026-12-14 | Code Review Agent | `--repo` not checked; regex allows `..` (`tools/post_review.py:352`) | P3 | Must equal `canonical_repo`; dot segments rejected (AC-421-3) |
| 2026-12-14 | Code Review Agent | Empty gates list reads as clean (`tools/post_review.py:207`) | P3 | Rejected (AC-421-2) |
| 2026-12-14 | Code Review Agent | No exit-code branch for crashes; rerun conflicts with clean tree (`deliver.md:58`) | P3 | Exit 4 and other-exit branches; rerun defined |
| 2026-12-14 | Code Review Agent | Weak tests; jq branch never run (`tests/unit/test_post_review.py:548`) | P3 | Strengthened; jq shim so the config branch always runs |
| 2026-12-14 | Code Review Agent | tasks.md not updated (`specs/004-deliver-pipeline/tasks.md:8`) | P3 | T404 to T410 marked `[~]` |
| 2026-12-14 | Code Review Agent (rerun) | Trailing newline counts a phantom line (`tools/post_review.py:196`) | P3 | Open: person to decide |
| 2026-12-14 | Code Review Agent (rerun) | `pr_patches` still uses `splitlines` (`tools/post_review.py:321`) | P3 | Open: person to decide |
| 2026-12-14 | Code Review Agent (rerun) | `pr_state` failure before labelling leaves a newly blocked PR unlabelled (`tools/post_review.py:339`) | P3 | Open: person to decide |
| 2026-12-14 | Code Review Agent (rerun) | CODEOWNERS misses `tools/post_review.py` and `deliver.md` (`.github/CODEOWNERS:5`) | P3 | Open: person to decide |
| 2026-12-14 | Code Review Agent (rerun) | Missing `gh` exits 1, not 4; `KeyError` catch too broad (`tools/post_review.py:414`) | P3 | Open: person to decide |
