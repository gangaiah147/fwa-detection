# Feature spec: FWA Detection Agent

| Field | Value |
|---|---|
| Feature ID | 001-fwa-detection-agent |
| Status | DRAFT (Day 1). Completed and approved on Day 3. |
| Governed by | `.specify/memory/constitution.md` |
| Owners | Team A (rules), Team B (peers, anomaly, score), Team C (intake, queue, API) |

Acceptance criteria use the form "When X, the system shall Y." IDs are stable: never renumber, only deprecate. Items marked `[NEEDS CLARIFICATION]` must be resolved before the spec is approved.

## 1. Summary
When a claim or batch is uploaded, the FWA Detection Agent validates it, runs rules R1 to R8, compares the provider with specialty peers, scores anomalies, combines everything into a 0 to 100 risk score, assigns a likely Fraud, Waste or Abuse category and a decision band, writes a template summary, and queues the result for an investigator with an audit entry. It never denies a claim and uses no LLM.

## 2. User stories

| ID | As a... | I want... | So that... | Priority |
|---|---|---|---|---|
| US-01 | Claims analyst | to upload a claim file and get a result for every line | suspicious claims reach investigators the same day | P1 |
| US-02 | SIU investigator | a ranked queue with risk score, likely category and reasons | I review the riskiest claims first | P1 |
| US-03 | SIU investigator | to see the provider's figures vs specialty peers | I can tell an outlier from a busy practice | P1 |
| US-04 | SIU investigator | to record Confirmed, Not fraud or Needs more info | decisions are auditable | P2 |
| US-05 | Manager | precision, recall and estimated savings | I can judge the POC | P2 |
| US-06 | Auditor | every result tied to a rule version and config version | any result can be reproduced | P2 |

## 3. Functional requirements: pipeline

| ID | Step | Requirement |
|---|---|---|
| FR-001 | 1 Intake | The system shall accept a CSV or JSON claim file through the API or dashboard upload. |
| FR-002 | 2 Validate | The system shall check schema and required fields and reject an invalid line with a reason, without stopping the rest of the batch. |
| FR-003 | 3 Rules | The system shall run every enabled rule (R1 to R8) and record every hit with its figures. |
| FR-004 | 4 Peers | The system shall compute the provider's z-scores against same-specialty peers. |
| FR-005 | 5 Anomaly | The system shall score the provider with an Isolation Forest trained on provider features. |
| FR-006 | 6 Risk score | The system shall combine rule weights and the anomaly score into a 0 to 100 risk score using configured weights. |
| FR-007 | 7 Classify | The system shall assign a likely category and a decision band. |
| FR-008 | 8 Explain | The system shall write a template-based summary for every result. |
| FR-009 | 9 Queue + log | The system shall add HIGH and MEDIUM results to the investigator queue and write an audit entry for every result. |

### Acceptance criteria
- AC-001-1: When a valid file is uploaded, the system shall return one result per valid claim line.
- AC-002-1: When a line is missing a required field (claim_id, member_id, provider_id, dos, cpt, billed_amount), the system shall reject that line with reason `MISSING_FIELD:<name>` and continue with the others.
- AC-002-2: When billed_amount is negative or dos is in the future, the system shall reject the line with a reason.
- AC-003-1: When a rule fires, the result shall list the rule ID in `rules_fired` and its figures in `summary`.
- AC-004-1: When a specialty has fewer than `peer.min_group_size` providers, the system shall skip z-scores and record `INSUFFICIENT_PEERS`.
- AC-006-1: The risk score shall be an integer from 0 to 100 inclusive for every result.
- AC-006-2: When no rule fires and the anomaly score is below `anomaly.min_signal`, the risk score shall be 0. [NEEDS CLARIFICATION: confirm floor behavior]
- AC-007-1: When risk_score >= `bands.high`, decision shall be `HIGH_RISK_INVESTIGATE`.
- AC-007-2: When `bands.medium` <= risk_score < `bands.high`, decision shall be `MEDIUM_RISK_REVIEW`.
- AC-007-3: When risk_score < `bands.medium`, decision shall be `LOW_RISK_CLEAN`.
- AC-008-1: Every summary shall name each rule fired, the provider vs peer figure where one exists, and the amount at risk.
- AC-009-1: Every result, including LOW and rejected lines, shall produce an audit entry with timestamp, claim_id, result, rule versions and config_version.
- AC-009-2: The system shall never write a deny, hold or approve status anywhere.

## 4. Rules

| Rule ID | Name | Scheme it catches | Likely category |
|---|---|---|---|
| R1_DUPLICATE_EXACT | Exact duplicate | Same member, provider, DOS, CPT, modifier, units | WASTE |
| R1_DUPLICATE_ALTERED | Altered duplicate | Same member, provider, DOS, CPT with changed modifier, units or amount | FRAUD |
| R2_UNBUNDLING | Unbundling | Component and comprehensive codes billed separately (synthetic NCCI-style pair table) | ABUSE |
| R3_EM_UPCODING | E/M upcoding | Share of 99214/99215 far above peers | ABUSE |
| R4_IMPOSSIBLE_DAY | Impossible day | Timed services over 24 hours in one provider-day | FRAUD |
| R5_EXCLUDED_PROVIDER | Excluded provider | Provider on the synthetic exclusion list on or after exclusion date | FRAUD |
| R6_SERVICE_AFTER_DEATH | Service after death | DOS after member date of death | FRAUD |
| R7_MODIFIER_OVERUSE | Modifier 25/59 overuse | Modifier rate far above peers | ABUSE |
| R8_AGE_SEX_MISMATCH | Age/sex mismatch | Procedure that does not fit member sex or age | WASTE |
| P1_EXCESS_UNITS | Excess units or frequency | Units or visit frequency far above peers (peer signal) | WASTE |

Detailed acceptance criteria per rule are written on Day 3 (Base checkpoint: one rule per person).

## 5. Category mapping

| Category | Rules |
|---|---|
| FRAUD indicators | R1_DUPLICATE_ALTERED, R4_IMPOSSIBLE_DAY, R5_EXCLUDED_PROVIDER, R6_SERVICE_AFTER_DEATH |
| ABUSE indicators | R2_UNBUNDLING, R3_EM_UPCODING, R7_MODIFIER_OVERUSE |
| WASTE indicators | R1_DUPLICATE_EXACT, R8_AGE_SEX_MISMATCH, P1_EXCESS_UNITS |

- AC-CAT-1: When rules from more than one category fire, `likely_category` shall be chosen by precedence FRAUD > ABUSE > WASTE. [NEEDS CLARIFICATION: precedence vs highest summed weight]
- AC-CAT-2: When no rule fires but the anomaly score raises the result to MEDIUM or HIGH, `likely_category` shall be `UNCLASSIFIED_ANOMALY`.
- AC-CAT-3: When the decision is LOW_RISK_CLEAN, `likely_category` shall be `NONE`.
- The category supports triage only. Proving intent is the investigator's decision (Constitution Article II).

## 6. Output contract

Every result shall match this shape (JSON Schema in `plan.md` on Day 4):

```json
{
  "claim_id": "C-010423",
  "risk_score": 87,
  "decision": "HIGH_RISK_INVESTIGATE",
  "likely_category": "ABUSE",
  "rules_fired": ["R3_EM_UPCODING", "R7_MODIFIER_OVERUSE"],
  "summary": "Provider P-221 billed 99215 on 62% of E/M visits vs 18% peer average (z = 4.1). Modifier 25 rate 41% vs 9% peers.",
  "amount_at_risk": 412.50,
  "config_version": "0.1.0"
}
```

Example values are synthetic.

| Field | Type | Rule |
|---|---|---|
| claim_id | string | Required |
| risk_score | integer 0 to 100 | Required |
| decision | enum HIGH_RISK_INVESTIGATE, MEDIUM_RISK_REVIEW, LOW_RISK_CLEAN | Required |
| likely_category | enum FRAUD, WASTE, ABUSE, UNCLASSIFIED_ANOMALY, NONE | Required |
| rules_fired | array of rule IDs | Empty when none fired |
| summary | string | Required, template-based |
| amount_at_risk | number >= 0 | Billed amount of lines with hits |
| config_version | string | Required |

## 7. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-001 | When scoring a 10,000-line batch, the agent shall finish in under 60 seconds on a developer laptop. |
| NFR-002 | Every result and every investigator decision shall be audit-logged. |
| NFR-003 | Every threshold, weight and band shall come from `config/thresholds.json`. |
| NFR-004 | The agent shall run with no network access and no API key. |
| NFR-005 | The agent shall run in a container on Rancher Desktop. |

## 8. Quality gates (values set on Day 8)
- QG-001: Recall on planted schemes of at least 90%. [NEEDS CLARIFICATION: confirm target]
- QG-002: False-positive rate below TBD %.

## 9. Out of scope
LLM or RAG features. Real claims data. Any payment action. Auto-deny.
