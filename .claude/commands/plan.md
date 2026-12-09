---
description: Write the technical plan for a feature from its spec (SDD step 2).
argument-hint: <NNN-feature>
---

Feature: $ARGUMENTS

1. Read `.specify/memory/constitution.md`, `architecture.md` and `specs/$ARGUMENTS/spec.md`.
2. Stop and list them if the spec has any `[NEEDS CLARIFICATION]` items.
3. Create or update `specs/$ARGUMENTS/plan.md` from `.specify/templates/plan-template.md`: technical context, constitution check, project structure, data model and contracts, decisions, risks.
4. Add Mermaid diagrams where they help. Propose ADRs under `docs/adr/` for each significant decision.
5. Every design element must trace to a requirement ID.
