# FWA Detection POC

Fraud, Waste and Abuse (FWA) detection on **synthetic** professional claims, built with Spec-Driven Development (SDD) and three agents.

The product has no LLM or RAG features and needs no API keys. It uses rules, peer statistics and an anomaly model. AI is used at development time through the team's coding assistant. The system flags claims for an investigator and **never auto-denies**.

## The three agents

| Agent | When it runs | Built with | API key? |
|---|---|---|---|
| FWA Detection Agent | Every claim or batch upload | Python pipeline: rules + peer comparison + anomaly model + risk score | No |
| Code Review Agent | After every code change, before a PR | Subagent: `.claude/agents/code-reviewer.md` | No (uses your coding assistant) |
| Test Writer Agent | When a rule or feature is built from the spec | Subagent: `.claude/agents/test-writer.md` | No (uses your coding assistant) |

See [architecture.md](architecture.md) for how they relate.

## SDD flow

```
constitution -> /specify (spec.md) -> /plan (plan.md) -> /tasks (tasks.md) -> /implement -> /review (review.md) -> evals
```

| Path | What it is |
|---|---|
| `CLAUDE.md` | Project context for the coding assistant |
| `.specify/memory/constitution.md` | Non-negotiable project rules |
| `.specify/templates/` | Templates used by the SDD commands |
| `specs/001-fwa-detection-agent/` | Feature: the runtime FWA Detection Agent |
| `specs/002-dev-agents/` | Feature: the Code Review and Test Writer agents |
| `.claude/agents/` | Subagent definitions |
| `.claude/commands/` | `/specify`, `/plan`, `/tasks`, `/implement`, `/review` |
| `docs/` | Day 1 setup, AI usage rules, ADRs, AI error log |
| `src/fwa_agent/` | FWA Detection Agent code (pipeline skeleton on Day 1) |
| `tests/` | Tests and synthetic fixtures |

## Quick start (WSL + Rancher Desktop)

See [docs/day1/setup-wsl-rancher.md](docs/day1/setup-wsl-rancher.md), then:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m pytest
```

## Plan by day

| Day | Agent work |
|---|---|
| 1 | Three-agent design, `.claude/agents/` folder, constitution, draft specs (this commit) |
| 3 | Spec requirements for the FWA agent flow, output JSON and category mapping |
| 4 | Agent pipeline sequence diagram; ADR "rule-based agent, no LLM" |
| 5 | Use the Test Writer and Code Review agents while implementing rules; compare with human review |
| 6 | MCP server adds `run_fwa_agent(claim_id)` |
| 7 | Build pipeline steps 1 to 9 with the upload trigger |
| 8 | Measure the agents: FWA precision/recall, real bugs found by Code Review, coverage from Test Writer |
| 9 | Upload wired into the dashboard; CI blocks merges when tests or evals fail |
| 10 | Live demo of all three agents; assessment |
