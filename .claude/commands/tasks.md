---
description: Break a feature plan into small, ordered, traceable tasks (SDD step 3).
argument-hint: <NNN-feature>
---

Feature: $ARGUMENTS

1. Read `specs/$ARGUMENTS/spec.md` and `plan.md`.
2. Create or update `specs/$ARGUMENTS/tasks.md` from `.specify/templates/tasks-template.md`.
3. Each task is under half a day, cites at least one requirement ID, and is ordered by dependency. Mark parallel-safe tasks `[P]`.
4. Check traceability both ways: every requirement has a task, every task cites a requirement. Report any gap.
