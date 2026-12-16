# Constitution: FWA Detection POC

Version 1.1.0 (2026-12-16; 1.0.0 on Day 1). These articles bind every spec, plan, task, line of code, test and agent in this repo. Amendments need approval from the trainer and one reviewer from each team, and bump the version.

## Article I: No auto-deny
The FWA Detection Agent flags claims for human review. It shall never deny, hold, approve or adjust a claim. A LOW risk result means "no signal found", not "approved". No endpoint, MCP tool or job may change a claim's payment status.

## Article II: A person makes the final call
The agent's category (Fraud, Waste or Abuse) is a likely category for triage only. Proving intent is the investigator's decision. Every investigator decision is logged.

## Article III: Every flag is explainable
Every flag carries the rule ID, the requirement ID, the figures that triggered it and the threshold it crossed. A result that cannot be explained in one sentence to an investigator shall not ship.

## Article IV: No LLM in the product
The FWA Detection Agent uses rules, statistics and ML only, and needs no API key. An optional local model (for example through Ollama) for summaries may be added only with security approval, behind a config flag that is off by default, and the POC must work fully without it.

## Article V: Configurable thresholds
No threshold, weight, peer cutoff or decision band is hard-coded. Defaults live in `config/thresholds.json`, versioned in Git, and seed the runtime database, where they may be tuned live. Every live value is validated before it is used; an invalid value is reported and never applied. Each distinct set of values gets its own config version (`<version>+db.<N>`), snapshotted in the database. Every result records the config version it was produced under.

## Article VI: Synthetic data only
Only generated synthetic data may be used. No PHI, no real NPIs, no real member identifiers, no client data, in code, tests, fixtures, prompts, screenshots or demos.

## Article VII: Spec first, tests first
Behavior changes start in `spec.md`. Every acceptance criterion has at least one test, written before the implementation. Every rule appears in the detection eval.

## Article VIII: Agents stay in their lane
- The Code Review Agent is read-only. It reports findings and never edits files.
- The Test Writer Agent writes only under `tests/`. It never changes source code.
- Agent findings are advice. A person reviews them before any merge.

## Article IX: Read-only, audited AI access to data
MCP tools exposed to the coding assistant are read-only. Every tool call is logged with timestamp, tool name and arguments.

## Article X: Human review of AI output
Every AI-generated diff is reviewed by a person. Notable AI errors are recorded in `docs/ai-log.md`.

## Amendment log

| Version | Date | Article | Change | Approved by |
|---|---|---|---|---|
| 1.1.0 | 2026-12-16 | V | Thresholds seed the runtime database and may be tuned live; values are validated before use; live values get their own config version (spec 006). | Repo owner (2026-12-16). Trainer and team reviewer sign-off to be recorded here. |
