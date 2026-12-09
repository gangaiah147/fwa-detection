# Plan: Development agents

| Field | Value |
|---|---|
| Feature | 002-dev-agents |
| Spec | [spec.md](spec.md) |
| Status | DRAFT (Day 1) |

## 1. Implementation

| Agent | Claude Code | Copilot equivalent |
|---|---|---|
| Code Review | `.claude/agents/code-reviewer.md` with tools Read, Grep, Glob, Bash | Custom agent or `.github/instructions/code-review.instructions.md` |
| Test Writer | `.claude/agents/test-writer.md` with tools Read, Write, Edit, Grep, Glob, Bash | Custom agent or `.github/instructions/test-writer.instructions.md` |

## 2. Guardrails
- Code Review Agent has no Write or Edit tool, so it cannot change files (FR-218).
- Test Writer Agent instructions limit writes to `tests/`. On Day 8 a hook can enforce this by rejecting writes outside `tests/` (FR-205).
- Both agents read the constitution first (FR-211).

## 3. How they are invoked
- Test Writer: "Use the test-writer agent for T032" before implementing.
- Code Review: "Use the code-reviewer agent on the current diff" before `/review` and before opening a PR.
- `/review` copies findings into the feature's `review.md` with Source = Code Review Agent.

## 4. Measurement (Day 8)
- Coverage via `pytest --cov=src/fwa_agent`.
- Findings tallied from `review.md` tables.
