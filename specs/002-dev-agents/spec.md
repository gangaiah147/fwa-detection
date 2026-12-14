# Feature spec: Development agents (Code Review Agent, Test Writer Agent)

| Field | Value |
|---|---|
| Feature ID | 002-dev-agents |
| Status | DRAFT (Day 1). Used from Day 5, measured on Day 8. |
| Governed by | `.specify/memory/constitution.md` (Article VIII in particular) |

## 1. Summary
Two subagents run inside the team's coding assistant. They need no API key beyond the assistant itself. The Test Writer Agent turns acceptance criteria into failing tests. The Code Review Agent checks each change against the spec and constitution and reports findings. Neither agent touches claim data at runtime, and a person reviews everything they produce.

## 2. User stories

| ID | As a... | I want... | So that... |
|---|---|---|---|
| US-201 | Developer | tests generated from the spec before I code | I know when a task is done |
| US-202 | Developer | an automated review before I open a PR | reviewers spend time on real issues |
| US-203 | Reviewer | agent findings grouped by severity with file and line | I can verify them quickly |
| US-204 | Trainer | metrics on agent findings and coverage | the team can judge where the agents help |

## 3. Requirements: Test Writer Agent

| ID | Requirement |
|---|---|
| FR-201 | The agent shall read the acceptance criteria for a given spec ID or task. |
| FR-202 | The agent shall write at least one test per acceptance criterion, named `test_<specID>_<case>`. |
| FR-203 | The agent shall include a positive case, a negative case and edge cases (boundary thresholds, missing fields, same-day multiple lines). |
| FR-204 | The agent shall use synthetic fixtures from `tests/fixtures/` only. |
| FR-205 | The agent shall write files only under `tests/`. |
| FR-206 | The agent shall run the tests and report pass, fail and coverage. |

- AC-201-1: When given a spec ID with N acceptance criteria, the agent shall produce at least N test functions.
- AC-205-1: When the agent finishes, `git diff --name-only` shall list no file outside `tests/`.
- AC-206-1: The agent's report shall include the pytest summary line and the coverage percentage.

## 4. Requirements: Code Review Agent

| ID | Requirement |
|---|---|
| FR-211 | The agent shall read the related spec ID and the constitution before reviewing. |
| FR-212 | The agent shall check every acceptance criterion for that spec ID. |
| FR-213 | The agent shall check: thresholds from config, every flag explained, no auto-deny, no real member data, audit log written, errors handled. |
| FR-214 | The agent shall check code quality: naming, duplication, complexity, type hints. |
| FR-215 | The agent shall check security: injection, secrets, unsafe file handling, MCP tools read-only. |
| FR-216 | The agent shall run tests and lint. |
| FR-217 | The agent shall report findings with the `github-code-review` skill's severities P0 to P3, each with file, line, the defect lines and a suggested fix, and end with the JSON block defined in spec 004 FR-413. (Changed 2026-12-14 by spec 004. Was: Blockers, Should fix, Nice to have.) |
| FR-218 | The agent shall not edit any file. |

- AC-217-1: Every finding shall include severity, `file:line` and a suggested fix.
- AC-218-1: When the agent finishes, `git status` shall show no change made by the agent.
- AC-213-1: When a change contains a numeric threshold literal in rule code, the agent shall report a finding of at least P1 citing Constitution Article V.

## 5. Measures (Day 8)

| ID | Measure |
|---|---|
| M-201 | Test Writer: line coverage reached on `src/fwa_agent/` |
| M-202 | Test Writer: share of acceptance criteria with at least one test |
| M-211 | Code Review: findings confirmed as real bugs by a human |
| M-212 | Code Review: false alarms |
| M-213 | Code Review vs human: overlap and misses on each side |

## 6. Out of scope
Agents that merge, push or approve PRs. (Proposed in spec 003, pending the Article VIII amendment: the GitOps Agent may push its own `deploy/` branch and open a PR. It still never merges or approves.) Agents with write access to `src/` (Test Writer) or to any file (Code Review).
