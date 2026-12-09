---
description: Implement the next open task (or a named task) with the plan-first, test-first loop.
argument-hint: [<NNN-feature> <task id>]
---

Target: $ARGUMENTS (if empty, use the first `[ ]` task in the lowest-numbered feature with open tasks).

1. Read the constitution, the task, its requirement IDs in `spec.md`, and `plan.md`.
2. Show a short plan: files to change, config keys used, tests expected. Wait for my OK.
3. If tests for these criteria do not exist, use the **test-writer** agent to write them and confirm they fail.
4. Implement the smallest change that passes. Read every threshold from `config/thresholds.json`.
5. Run `python -m pytest -q` until green.
6. Use the **code-reviewer** agent on the diff. Fix Blockers. List Should fix items for me to decide.
7. Mark the task `[~]` until a person approves, then `[x]`.
