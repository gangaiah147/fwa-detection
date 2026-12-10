# Data model: FWA Detection Agent

Feature 001. All data is synthetic (Constitution Article VI). IDs use fake prefixes: `C-` claim, `M-` member, `P-` provider. Fake NPIs, where present, start with `0`.

## 1. Inputs

### 1.1 Claim line (upload)
Schema: [contracts/claim-line.schema.json](contracts/claim-line.schema.json).

| Field | Type | Required | Notes |
|---|---|---|---|
| claim_id | string `C-\d{6}` | Yes | |
| line_no | integer >= 1 | Yes | Unique within a claim (AC-002-4) |
| member_id | string `M-\d{6}` | Yes | Must exist in members (AC-002-3) |
| provider_id | string `P-\d{3,6}` | Yes | Must exist in providers (AC-002-3) |
| dos | date `YYYY-MM-DD` | Yes | Not after `as_of_date` (AC-002-2) |
| cpt | string, 5 characters | Yes | |
| billed_amount | number >= 0 | Yes | |
| modifier | string | No | Empty when none. One modifier per line in the POC. |
| units | integer >= 1 | No | Default 1 |
| minutes | integer >= 0 | No | Default 0. Used by R4 only. |
| fraud_label | boolean | No | Eval only. Dropped at intake (AC-001-3). |
| scheme | string | No | Eval only. Dropped at intake (AC-001-3). |

### 1.2 Reference files (synthetic, `data/reference/`, committed)

| File | Columns | Used by |
|---|---|---|
| members.csv | member_id, birth_date, sex (F, M, U), date_of_death (optional) | Validate, R6, R8 |
| providers.csv | provider_id, specialty | Validate, peers |
| exclusions.csv | provider_id, exclusion_date, reinstatement_date (optional) | R5 |
| unbundling_pairs.csv | comprehensive_cpt, component_cpt, modifier_allowed (0 or 1) | R2 |
| procedure_age_sex.csv | cpt, allowed_sex (F, M or blank), min_age (blank = none), max_age (blank = none) | R8 |

### 1.3 Seed history (`data/generated/claims_history.csv`, not committed)
Same columns as 1.1, produced by the Day 2 generator. Loaded once into the claims store. `fraud_label` and `scheme` are kept in a separate eval table, never in `claim_lines`.

## 2. Runtime store (SQLite, `runtime.database`)

| Table | Key | Columns | Written by |
|---|---|---|---|
| claim_lines | (claim_id, line_no) | Fields of 1.1 except fraud_label, scheme; plus `source` (HISTORY or run_id), `ingested_seq` | Intake (new valid lines only). Rows are immutable: never updated or deleted (AC-002-7). |
| results | run_id, claim_id | Full result JSON, risk_score, decision, likely_category | Step 9 |
| queue | claim_id (one open entry per claim) | run_id, risk_score, amount_at_risk, status (OPEN, CLOSED), opened_at, updated_at | Step 9, decisions |
| decisions | id | claim_id, run_id, investigator_id, decision, note, decided_at | Investigator API |
| eval_labels | (claim_id, line_no) | fraud_label, scheme | Generator only. Read by evals only. |

There is no payment-status column in any table (Article I).

## 3. Core types (`src/fwa_agent/models.py`)

| Type | Fields | Notes |
|---|---|---|
| ClaimLine | claim_id, line_no, member_id, provider_id, dos, cpt, billed_amount, modifier, units, minutes | Frozen dataclass. Adds `line_no` to the Day 1 type. |
| Rejection | claim_id, line_no, reason | Reason codes: `MISSING_FIELD:<name>`, `INVALID_VALUE:<name>`, `FUTURE_DOS`, `UNKNOWN_REFERENCE:<field>`, `DUPLICATE_LINE_KEY`, `INCONSISTENT_CLAIM:<field>`, `CONFLICTING_RESUBMISSION` |
| RuleHit | rule_id, requirement_id, rule_version, claim_id, line_nos, figures, threshold_key, threshold_value, reason, amount_at_risk | `reason` is one sentence filled in step 8 from the rule's template using `figures` and the threshold (CLAUDE.md hard rule, Article III) |
| FeatureComparison | value, peer_mean, peer_std, z, status (OK, ZERO_VARIANCE, LOW_VOLUME) | |
| PeerComparison | provider_id, specialty, peer_group_size, status (OK, INSUFFICIENT_PEERS), features: dict[str, FeatureComparison] | |
| AnomalyResult | percentile, is_outlier | `is_outlier` from `IsolationForest.predict` with `contamination` from config |
| ScoreBreakdown | rule_points, anomaly_points, floor_applied, anomaly_suppressed | |
| AgentResult | fields of the output contract | `to_dict()` must validate against [contracts/agent-result.schema.json](contracts/agent-result.schema.json) |
| RunContext | run_id, as_of_date, config, config_version, population_id | Passed through every step |
| InvestigatorDecision (enum) | CONFIRMED, NOT_FRAUD, NEEDS_MORE_INFO | |

## 4. Provider features (step 4 and step 5)

Computed per provider over the scoring population. Same features feed the peer z-scores and the Isolation Forest.

| Feature | Definition | Used by |
|---|---|---|
| em_high_share | lines with cpt in `R3.high_level_codes` / lines with cpt in `R3.em_codes` | R3, model |
| mod_rate_<m> | lines with modifier m / all lines, for each m in `R7.modifiers` | R7, model |
| mean_units | mean units per line | model |
| visits_per_member | distinct (member_id, dos) / distinct member_id | P1 frequency context, model |
| mean_billed | mean billed_amount per line | model |
| line_count | number of lines | volume checks (`min_em_lines`, `min_lines`) only; not a model feature |

P1 units uses a different peer group: same specialty and same CPT, at line level (AC-P1-1).

## 5. Audit entry (JSON Lines, `runtime.audit_log`)

| Field | Present on |
|---|---|
| ts (UTC ISO 8601), event (RESULT, REJECTED_LINE, REJECTED_FILE, DECISION) | all |
| run_id, config_version, population_id, as_of_date | RESULT, REJECTED_LINE, REJECTED_FILE |
| claim_id | RESULT, REJECTED_LINE, DECISION |
| line_no, reason | REJECTED_LINE |
| reason | REJECTED_FILE |
| risk_score, decision, likely_category, rules_fired, rule_versions | RESULT |
| investigator_id, decision, note, result_run_id | DECISION |

No member attribute other than member_id is written to the audit log.

## 6. MCP call log (JSON Lines, `runtime.mcp_log`)
`ts`, `tool`, `arguments`, `outcome` (OK or error code). Written by the MCP server on every call (AC-012-1).

## 7. State: queue entry

```mermaid
stateDiagram-v2
  [*] --> OPEN: step 9, decision HIGH or MEDIUM
  OPEN --> OPEN: rescored (AC-009-4) or NEEDS_MORE_INFO
  OPEN --> CLOSED: CONFIRMED or NOT_FRAUD
  CLOSED --> OPEN: rescored as HIGH or MEDIUM in a later run
```

A rescore of an open entry updates it to the new result even when the new result is LOW, and the entry stays OPEN: closing an entry is a person's decision (Article II, AC-009-4). A rescore of a claim with only a CLOSED entry reopens it only when the new result is HIGH or MEDIUM (AC-009-5).
