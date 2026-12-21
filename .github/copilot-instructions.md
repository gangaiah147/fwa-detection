# Copilot instructions: FWA Detection POC

This repo is a proof of concept for a fraud, waste and abuse (FWA) detection agent. The specs in `specs/<NNN-feature>/spec.md` and the constitution in `.specify/memory/constitution.md` are the source of truth. When you review or suggest code, check it against the rules below.

## Hard rules (a violation is at least P1)
- Synthetic data only. Never add PHI, real NPIs, real member data or client names to code, tests, fixtures or docs.
- The agent flags claims for human review. Never add code that denies, holds, approves or adjusts a claim.
- No LLM or RAG in the product (`src/`), and no API keys. Rules, statistics and ML only. (CI tooling under `tools/` may call an LLM.)
- Every flag carries `rule_id`, the requirement ID, a reason with figures, `amount_at_risk` and `config_version`.
- No hard-coded thresholds, weights or decision bands. Defaults are in `config/thresholds.json`; at runtime they are read from the `config_values` table and validated before use.
- Agent code reads reference data from the database only. The CSVs in `data/reference/` are read only by `reference_repo.py` to seed the tables.
- Never use `fraud_label` or `scheme` as a rule input or model feature. They exist only for evals.
- MCP tools are read-only and audit-logged.
- All SQLite access goes through `fwa_agent.db.Database`.

## Severities (same as the team's `github-code-review` skill)
- **P0, critical:** exploitable vulnerability or catastrophic data or service impact; stop immediately.
- **P1, high:** likely serious security, data integrity or major functional failure.
- **P2, medium:** a real bug or reliability or performance issue with bounded or conditional impact.
- **P3, low:** a minor but actionable defect with limited impact.

Start each review comment with its severity, for example `[P1] Threshold hard-coded in rule`, then say what is wrong, show the line, and give a fix.

## Coding standards
Python 3.11+, type hints everywhere, standard library first, pytest, ruff. One rule per class, one pipeline step per module, small functions. No `print` in MCP server code.

Copilot review is advisory in this repo. The blocking gates are the `/deliver` review (label `blocked`) and the CI AI review (label `ai-blocked`). A person approves and merges every PR.
