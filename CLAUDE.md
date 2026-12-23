# Project context: FWA Detection POC

Read `.specify/memory/constitution.md` before any change. The feature specs in `specs/<NNN-feature>/spec.md` are the source of truth. Architecture: `architecture.md`.

## Hard rules
- Synthetic data only. Never write PHI, real NPIs, real member data or client names into code, tests, fixtures, prompts or docs.
- The FWA Detection Agent flags claims for human review. Never add code that denies, holds, approves or adjusts a claim.
- No LLM or RAG in the product. No API keys. Rules, statistics and ML only.
- Every flag carries rule_id, spec ID, a reason with figures, amount_at_risk and config_version.
- No hard-coded thresholds, weights or decision bands. Defaults are in `config/thresholds.json`; at runtime they are read from the database table `config_values`, seeded from that file and validated before use (spec 006; constitution v1.1.0, Article V).
- Agent code reads reference data from the database only. The CSVs in `data/reference/` are read only by `reference_repo.py` to seed or re-import the tables.
- Never use `fraud_label` or `scheme` as a rule input or model feature. They exist only for evals.
- MCP tools are read-only and audit-logged.

## Agents
- **FWA Detection Agent**: Python pipeline in `src/fwa_agent/`, runs on claim upload. Spec: `specs/001-fwa-detection-agent/`.
- **Code Review Agent**: `.claude/agents/code-reviewer.md`. Read-only. Run after every change, before a PR.
- **Test Writer Agent**: `.claude/agents/test-writer.md`. Writes only under `tests/`. Run before implementing a task.
- **Build Agent**: `.claude/agents/build-agent.md`. Read-only. Runs CI's gates locally. Run after the code-reviewer, before a PR. Spec: `specs/003-build-gitops-agents/`. Article VIII amendment pending approval (003 T312).
- **GitOps Agent**: `.claude/agents/gitops-agent.md`. Opens a PR that changes only the image tag in `deploy/kustomization.yaml`. Never merges or changes the cluster; Argo CD deploys after a person merges. Article VIII amendment pending approval (003 T312).

## Workflow for every task
1. `/specify` or update the spec first if behavior changes.
2. Pick the next task in the feature's `tasks.md`. Confirm its requirement ID exists in `spec.md`.
3. Use the **test-writer** agent to write failing tests from the acceptance criteria.
4. Implement the smallest change that passes (`/implement`).
5. Use the **code-reviewer** agent, then `/review` to record findings in `review.md`.
   Then use the **build-agent** to confirm CI will pass.
6. A person reviews the agent findings and approves the PR.
7. Mark the task done in `tasks.md`.

Every same-repo PR also gets the **CI Review Agent** (spec 005): the `AI review` job in `.github/workflows/review-gate.yml` runs `tools/ci_review.py`, which sends the diff to the LLM set in `.claude/deliver.json` `ci_review` (Groq by default; key in the `GROQ_API_KEY` repo secret) and posts P0 to P3 findings. It owns the label `ai-blocked`. This is CI tooling only; the product still uses no LLM.

Steps 2 to 5, plus the draft PR and the PR review comments, run in one command: `/deliver <NNN-feature> <task id>` (spec 004). It blocks the PR (label `blocked`, failing `Review gate` check) on any finding in `block_on` or a failed build gate. Settings: `.claude/deliver.json`.

**Review before push** (spec 007): run `bash tools/install_hooks.sh` once per clone. The git `pre-push` hook runs `tools/ci_review.py --local` on unpushed commits (your own `GROQ_API_KEY` in your shell) and stops the push on P0/P1; `git push --no-verify` skips it once. In Claude Code, the `PreToolUse` hook `tools/guard_push.py` (`.claude/settings.json`) blocks `git push` until the code-reviewer has reviewed HEAD (`/review-push`, or `/deliver`), and always blocks pushes to `main` and `gh pr merge`. A command that mentions push must use plain syntax (FR-727): run `git push` on its own, and commit a message that mentions push with `git commit -F <file>`. GitHub Copilot review is optional and advisory (needs Copilot Pro); claude-mem is an optional memory plugin: [docs/dev/claude-mem.md](docs/dev/claude-mem.md).

## Code review standard
The **code-reviewer** agent follows the team skill `.claude/skills/github-code-review/SKILL.md` (severities P0 to P3), plus the constitution and spec checks in its definition.

## Database (spec 006)
All SQLite access goes through `fwa_agent.db.Database`; the schema is `src/fwa_agent/sql/schema.sql`. Repositories: `store.py` (claims, results, queue, decisions), `reference_repo.py`, `config_repo.py`. A `db-console` sidecar (sqlite-web, NodePort 30801) gives a SQL console on the same file.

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
