# Tasks: CI AI review

Feature 005. Status: `[ ]` todo, `[~]` in progress, `[x]` done.

- [x] T501 Spec, plan and tasks for 005
- [x] T502 Tests for `tools/ci_review.py`, the `post_review.py` changes and the workflow, from the ACs (Test Writer), two rounds
- [x] T503 `ci_review` config in `.claude/deliver.json` (FR-511)
- [x] T504 `post_review.py`: optional build, reviewer name, `add_label` and `remove_label` (FR-507, FR-508)
- [x] T505 `tools/ci_review.py` (FR-501 to FR-514)
- [x] T506 `review-gate.yml`: `AI review` job and the gate after it (FR-521 to FR-527)
- [x] T507 CODEOWNERS, CLAUDE.md, architecture.md, quickstart
- [x] T508 A person sets the `GROQ_API_KEY` secret (done 2026-12-15). Vendor approval and spend limit waived by the owner for the POC
- [~] T509 First real run on a PR; record the outcome in `review.md` (PR #4, 2026-12-16: HTTP 413, over the free-tier 8,000 tokens per minute; sizes lowered, rerun pending)

## Traceability

| Requirement | Task |
|---|---|
| FR-501 to FR-511 | T502, T503, T504, T505 |
| FR-521 to FR-527 | T502, T506 |
| Section 5 (vendor, key) | T508 |
