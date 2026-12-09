---
description: Create or update a feature spec from a plain-language description (SDD step 1).
argument-hint: <feature description>
---

Feature description: $ARGUMENTS

1. Read `.specify/memory/constitution.md` and list existing feature folders under `specs/`.
2. If this extends an existing feature, update that `spec.md`. Otherwise create `specs/<next NNN>-<short-kebab-name>/spec.md` from `.specify/templates/spec-template.md`.
3. Write user stories, requirements and acceptance criteria in "When X, the system shall Y" form. Reference thresholds by config key, never by value.
4. Do not include implementation detail (that belongs in plan.md).
5. Mark every open question as `[NEEDS CLARIFICATION: ...]`. Do not guess.
6. Check the spec against every constitution article and list any conflict.
7. Summarize what you created or changed and list the open clarifications.
