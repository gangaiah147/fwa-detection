# Project context: FWA Detection POC

Read `.specify/memory/constitution.md` before any change. The feature specs in `specs/<NNN-feature>/spec.md` are the source of truth. Architecture: `architecture.md`.

## Hard rules
- Synthetic data only. Never write PHI, real NPIs, real member data or client names into code, tests, fixtures, prompts or docs.
- The FWA Detection Agent flags claims for human review. Never add code that denies, holds, approves or adjusts a claim.
- No LLM or RAG in the product. No API keys. Rules, statistics and ML only.
- Every flag carries rule_id, spec ID, a reason with figures, amount_at_risk and config_version.
- No hard-coded thresholds, weights or decision bands. Read them from `config/thresholds.json`.
- Never use `fraud_label` or `scheme` as a rule input or model feature. They exist only for evals.
- MCP tools are read-only and audit-logged.

## Three agents
- **FWA Detection Agent**: Python pipeline in `src/fwa_agent/`, runs on claim upload. Spec: `specs/001-fwa-detection-agent/`.
- **Code Review Agent**: `.claude/agents/code-reviewer.md`. Read-only. Run after every change, before a PR.
- **Test Writer Agent**: `.claude/agents/test-writer.md`. Writes only under `tests/`. Run before implementing a task.

## Workflow for every task
1. `/specify` or update the spec first if behavior changes.
2. Pick the next task in the feature's `tasks.md`. Confirm its requirement ID exists in `spec.md`.
3. Use the **test-writer** agent to write failing tests from the acceptance criteria.
4. Implement the smallest change that passes (`/implement`).
5. Use the **code-reviewer** agent, then `/review` to record findings in `review.md`.
6. A person reviews the agent findings and approves the PR.
7. Mark the task done in `tasks.md`.

## Coding standards
Python 3.11+, type hints everywhere, standard library first, pytest for tests. One rule per class. One pipeline step per module. Small functions. No `print` in MCP server code (stdout is the protocol). Lint with `ruff`.

## Environment
Developers work in WSL (Ubuntu) with Rancher Desktop for containers. Use Linux paths and `bash` in docs and scripts.

## Glossary
- **Fraud**: intentional deception for payment. **Waste**: overuse or unnecessary services. **Abuse**: billing inconsistent with accepted practice.
- **Upcoding**: billing a higher-level code than the service supports (for example 99215 instead of 99213).
- **Unbundling**: billing component codes separately when one comprehensive code applies.
- **Modifier 25 / 59**: modifiers that allow separate payment; overuse is a common abuse signal.
- **Likely category**: the agent's triage guess (Fraud, Waste or Abuse). Proving intent is the investigator's decision.
- **DOS**: date of service. **SIU**: special investigations unit. **Peer group**: providers in the same specialty.
