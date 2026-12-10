# ADR-0002: Rule-based agent, no LLM

Status: Proposed (2026-12-10). Accept with spec 001 review.

## Context
The FWA Detection Agent triages synthetic claims for SIU investigators. Its results must be reproducible for audit (US-06, AC-010-2), explainable in one sentence (Constitution Article III), and runnable with no network or API key (NFR-004). The original brief listed an optional local model through Ollama for freer-form summaries.

## Options
1. **Rules + peer statistics + Isolation Forest, template summaries (chosen).**
2. Same, plus an LLM (hosted) for summaries or classification.
3. Same, plus an optional local model through Ollama for summaries only.

## Decision
Option 1. Every signal comes from a named rule, a peer z-score or the anomaly percentile, and step 8 builds the summary from fixed templates filled with those figures. No model generates text or decisions.

Option 3 stays deferred. Article IV permits it only with security approval, behind a config flag that is off by default, as a separate feature spec. The POC must keep working without it.

## Consequences
- Same input, versions, population and as_of_date give the same output, byte for byte (AC-010-2).
- Summaries are less fluent but always cite the figures and thresholds that drove the result.
- No prompt-injection surface from claim content, no data leaves the machine, no key management.
- New detection logic needs a spec change and a rule, not a prompt change, which keeps reviews concrete.
