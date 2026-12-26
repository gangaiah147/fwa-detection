# Tasks: Coordinated delivery

Feature 004. Status: `[ ]` todo, `[~]` in progress, `[x]` done.

- [x] T401 Spec, plan, tasks and review log for 004
- [x] T402 Add the team's `github-code-review` skill under `.claude/skills/` (FR-411)
- [x] T403 `.claude/deliver.json` settings (FR-428)
- [~] T404 Tests for `tools/post_review.py` and the Review gate workflow from the ACs (Test Writer)
- [~] T405 `tools/post_review.py` (FR-421 to FR-428)
- [~] T406 `.github/workflows/review-gate.yml` (FR-431 to FR-433)
- [~] T407 Code Review Agent follows the skill, P0 to P3 severities, JSON block (FR-411 to FR-413, FR-415); update spec 002 FR-217
- [~] T408 Build Agent JSON block (FR-414)
- [~] T409 `.claude/commands/deliver.md` (FR-401 to FR-407)
- [~] T410 CLAUDE.md workflow and architecture.md coordination section
- [ ] T411 Make `Review gate` a required check and require code-owner review on `main` (with 003 T308). `.github/CODEOWNERS` covers the workflows and `.claude/deliver.json`
- [ ] T412 First real `/deliver` run on an open 001 task; record the outcome in `review.md`

## Traceability

| Requirement | Task |
|---|---|
| FR-401 to FR-407 | T409, T412 |
| FR-411 to FR-415 | T402, T407, T408 |
| FR-421 to FR-428 | T403, T404, T405 |
| FR-431 to FR-433 | T404, T406, T411 |
