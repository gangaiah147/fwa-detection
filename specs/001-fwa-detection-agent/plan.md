# Plan: FWA Detection Agent

| Field | Value |
|---|---|
| Feature | 001-fwa-detection-agent |
| Spec | [spec.md](spec.md) |
| Status | DRAFT (Day 1 outline). Completed on Day 4. |

## 1. Technical context

| Item | Choice |
|---|---|
| Language | Python 3.11+ |
| Data | pandas for batch features; standard library for rules where simple |
| ML | scikit-learn Isolation Forest |
| API | FastAPI (Day 9) |
| Dashboard | Streamlit or simple HTML (Day 9) |
| Tests | pytest, hypothesis (Day 8) |
| Runtime | Container on Rancher Desktop, developed in WSL |
| LLM | None (Constitution Article IV) |

## 2. Constitution check

| Article | How the plan complies |
|---|---|
| I No auto-deny | Output decisions are triage bands only; no status field exists to deny |
| III Explainable | Each rule returns figures; step 8 builds the summary from them |
| IV No LLM | Template summaries; no model calls |
| V Config | `config/thresholds.json` holds rules, weights and bands |
| VI Synthetic | Generator and fixtures only |
| VII Tests first | Test Writer Agent runs before each task |

## 3. Project structure

```
src/fwa_agent/
  pipeline.py      # orchestrates steps 1 to 9
  intake.py        # step 1
  validate.py      # step 2
  rules/           # step 3, one module per rule, registry in __init__.py
  peers.py         # step 4
  anomaly.py       # step 5
  scoring.py       # step 6
  classify.py      # step 7
  explain.py       # step 8
  queue.py         # step 9
  models.py        # ClaimLine, RuleHit, AgentResult dataclasses
config/thresholds.json
tests/
  fixtures/        # synthetic only
  unit/ integration/ evals/
```

## 4. Key design decisions (ADRs on Day 4)
- ADR-0001 Three-agent design (Day 1, written).
- ADR-0002 Rule-based agent, no LLM (Day 4).
- ADR-0003 Configurable thresholds and bands (Day 4).

## 5. Risk score (draft)
`risk_score = min(100, round(sum(rule_weight[r] for r in rules_fired) + anomaly_weight * anomaly_percentile))`
Weights and bands in config. To be justified in ADR-0003.

## 6. Open items for Day 4
- JSON Schema for the output contract.
- Agent pipeline sequence diagram (detail beyond `architecture.md` section 4).
- OpenAPI for `/upload`, `/results`, `/queue`, `/decisions`.
- MCP `run_fwa_agent(claim_id)` contract (Day 6).
