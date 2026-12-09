# ADR-0001: Three-agent design

Status: Accepted (Day 1)

## Context
The POC must detect FWA on synthetic claims with no LLM in the product, while teaching an AI-assisted SDLC. We need AI help during development and a deterministic, explainable detector at runtime.

## Decision
Use three agents with separate roles:
1. **FWA Detection Agent** (runtime): a Python pipeline of rules, peer statistics, Isolation Forest and a risk score. No LLM, no API key.
2. **Code Review Agent** (dev time): a read-only subagent in the coding assistant that checks changes against spec and constitution.
3. **Test Writer Agent** (dev time): a subagent that writes tests from acceptance criteria and may write only under `tests/`.

## Consequences
- Runtime results are reproducible and explainable, which fits SIU review and audit.
- The dev-time agents speed up TDD and review but their output is advice. A person approves every PR.
- Day 8 measures each agent: precision and recall for the FWA agent, confirmed bugs for the Code Review Agent, coverage for the Test Writer Agent.
- An optional local model for summaries is deferred and needs security approval (Constitution Article IV).
