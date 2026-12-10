# Feature spec: FWA Detection Agent

| Field | Value |
|---|---|
| Feature ID | 001-fwa-detection-agent |
| Status | DRAFT (Day 1, revised after cross-artifact analysis). Completed and approved on Day 3. |
| Governed by | `.specify/memory/constitution.md` |
| Owners | Team A (rules), Team B (peers, anomaly, score), Team C (intake, queue, API) |

Acceptance criteria use the form "When X, the system shall Y." IDs are stable: never renumber, only deprecate. Items marked `[NEEDS CLARIFICATION]` must be resolved before the spec is approved. All clarifications are listed in section 11.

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
| US-07 | Developer using the coding assistant | to run the agent on one claim through a read-only MCP tool | I can inspect a result without the dashboard | P3 |

## 3. Functional requirements: pipeline

| ID | Step | Requirement |
|---|---|---|
| FR-001 | 1 Intake | The system shall accept a CSV or JSON claim file through the API or dashboard upload. |
| FR-002 | 2 Validate | The system shall check schema and required fields and reject an invalid line with a reason, without stopping the rest of the batch. |
| FR-003 | 3 Rules | The system shall run every enabled rule (R1 to R8) and record every hit with its figures. [NEEDS CLARIFICATION: is P1_EXCESS_UNITS a rule under FR-003 or a peer signal under FR-004? It has a weight and a category but no requirement or task.] |
| FR-004 | 4 Peers | The system shall compute the provider's z-scores against same-specialty peers. |
| FR-005 | 5 Anomaly | The system shall score the provider with an Isolation Forest trained on provider features. |
| FR-006 | 6 Risk score | The system shall combine rule weights and the anomaly score into a 0 to 100 risk score using configured weights. |
| FR-007 | 7 Classify | The system shall assign a likely category and a decision band. |
| FR-008 | 8 Explain | The system shall write a template-based summary for every result. |
| FR-009 | 9 Queue + log | The system shall add HIGH and MEDIUM results to the investigator queue and write an audit entry for every result. |
| FR-010 | Versioning | The system shall tie every result to the version of each rule that ran and to the config version. |

### Acceptance criteria
- AC-001-1: When a valid file is uploaded, the system shall return one result per valid claim line. [NEEDS CLARIFICATION: is a result produced per claim line or per claim? The contract is keyed by `claim_id`, so a claim with several lines would produce duplicate keys. If per line, a line identifier must be added to the input and the output contract.]
- AC-002-1: When a line is missing a required field (claim_id, member_id, provider_id, dos, cpt, billed_amount), the system shall reject that line with reason `MISSING_FIELD:<name>` and continue with the others.
- AC-002-2: When billed_amount is negative or dos is in the future, the system shall reject the line with a reason. [NEEDS CLARIFICATION: "future" relative to the run date, the file date, or a configured reference date?]
- AC-003-1: When a rule fires, the result shall list the rule ID in `rules_fired` and its figures in `summary`.
- AC-003-2: When a rule fires, the result shall include a rule hit carrying the rule ID, the requirement ID that defines the rule, the rule version, the figures that triggered it, the config key of the threshold crossed and that threshold's value. (Constitution Article III.) [NEEDS CLARIFICATION: which requirement ID does a rule hit cite? Per-rule IDs do not exist until the Day 3 rule criteria (T021).]
- AC-003-3: When a rule's threshold is applied, its value shall be read from a key in `config/thresholds.json`. [NEEDS CLARIFICATION: the config keys for rule-level thresholds ("far above peers", impossible-day hours, NCCI pair table, exclusion list) are not yet defined. Define them with the per-rule criteria in T021.]
- AC-004-1: When a specialty has fewer than `peer.min_group_size` providers, the system shall skip z-scores and record `INSUFFICIENT_PEERS`.
- AC-006-1: The risk score shall be an integer from 0 to 100 inclusive for every result.
- AC-006-2: When no rule fires and the anomaly score is below `anomaly.min_signal`, the risk score shall be 0. [NEEDS CLARIFICATION: confirm floor behavior, and state what `anomaly.min_signal` is compared with (the raw anomaly score or a percentile). The two use different scales.]
- AC-007-1: When risk_score >= `bands.high`, decision shall be `HIGH_RISK_INVESTIGATE`.
- AC-007-2: When `bands.medium` <= risk_score < `bands.high`, decision shall be `MEDIUM_RISK_REVIEW`.
- AC-007-3: When risk_score < `bands.medium`, decision shall be `LOW_RISK_CLEAN`.
- AC-007-4: When at least one rule fires, the decision shall not be `LOW_RISK_CLEAN`. [NEEDS CLARIFICATION: with the current `risk_score.rule_weights`, several single-rule hits score below `bands.medium` and would be LOW, which conflicts with Constitution Article I ("LOW means no signal found"). Choose one: (a) adopt this criterion so any rule hit is at least MEDIUM, (b) require every rule weight to be at least `bands.medium`, or (c) amend Article I and AC-CAT-3 so a LOW result can carry rule hits.]
- AC-008-1: Every summary shall name each rule fired, the provider vs peer figure where one exists, the threshold crossed, and the amount at risk.
- AC-009-1: Every result, including LOW and rejected lines, shall produce an audit entry with timestamp, claim_id, result, rule versions and config_version.
- AC-009-2: The system shall never write a deny, hold or approve status anywhere.
- AC-010-1: When a result is produced, it shall record the version of every rule that ran and the `version` value of `config/thresholds.json`. [NEEDS CLARIFICATION: how is a rule version assigned and bumped (per rule, or one version for the whole rule set)?]
- AC-010-2: When the same input is run again with the same rule versions and config version, the system shall produce the same risk score, decision and category.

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

Detailed acceptance criteria per rule are written on Day 3 (Base checkpoint: one rule per person). Every rule, P1 included, shall appear in the detection eval (Constitution Article VII).

## 5. Category mapping

| Category | Rules |
|---|---|
| FRAUD indicators | R1_DUPLICATE_ALTERED, R4_IMPOSSIBLE_DAY, R5_EXCLUDED_PROVIDER, R6_SERVICE_AFTER_DEATH |
| ABUSE indicators | R2_UNBUNDLING, R3_EM_UPCODING, R7_MODIFIER_OVERUSE |
| WASTE indicators | R1_DUPLICATE_EXACT, R8_AGE_SEX_MISMATCH, P1_EXCESS_UNITS |

The rule-to-category mapping shall be read from `category_map` in config.

- AC-CAT-1: When rules from more than one category fire, `likely_category` shall be chosen by the order in `category_precedence`. [NEEDS CLARIFICATION: precedence vs highest summed weight. Note that `config/thresholds.json` already sets `category_precedence` to FRAUD > ABUSE > WASTE; the config must follow the decision made here, not the other way round.]
- AC-CAT-2: When no rule fires but the anomaly score raises the result to MEDIUM or HIGH, `likely_category` shall be `UNCLASSIFIED_ANOMALY`.
- AC-CAT-3: When the decision is LOW_RISK_CLEAN, `likely_category` shall be `NONE`. (Depends on the AC-007-4 decision.)
- The category supports triage only. Proving intent is the investigator's decision (Constitution Article II).

## 6. Output contract

Every result shall match this shape (JSON Schema in `plan.md` on Day 4):

```json
{
  "claim_id": "C-010423",
  "risk_score": 72,
  "decision": "HIGH_RISK_INVESTIGATE",
  "likely_category": "ABUSE",
  "rules_fired": ["R3_EM_UPCODING", "R7_MODIFIER_OVERUSE"],
  "rule_hits": [
    {
      "rule_id": "R3_EM_UPCODING",
      "requirement_id": "<per-rule ID, see AC-003-2>",
      "rule_version": "<see AC-010-1>",
      "figures": { "provider_share_99215": 0.62, "peer_mean_share_99215": 0.18, "z": 4.1 },
      "threshold_key": "<config key, see AC-003-3>",
      "threshold_value": "<value read from config>"
    }
  ],
  "summary": "Provider P-221 billed 99215 on 62% of E/M visits vs 18% peer average (z = 4.1). Modifier 25 rate 41% vs 9% peers.",
  "amount_at_risk": 412.50,
  "config_version": "0.1.0"
}
```

Example values are synthetic and illustrative. The risk score in the example must be reachable under the current config; recheck it whenever weights or bands change.

| Field | Type | Rule |
|---|---|---|
| claim_id | string | Required |
| risk_score | integer 0 to 100 | Required |
| decision | enum HIGH_RISK_INVESTIGATE, MEDIUM_RISK_REVIEW, LOW_RISK_CLEAN | Required |
| likely_category | enum FRAUD, WASTE, ABUSE, UNCLASSIFIED_ANOMALY, NONE | Required |
| rules_fired | array of rule IDs | Empty when none fired |
| rule_hits | array of rule hit objects (AC-003-2) | Empty when none fired; one entry per rule in `rules_fired` |
| summary | string | Required, template-based |
| amount_at_risk | number >= 0 | Billed amount of lines with hits |
| config_version | string | Required |

## 7. Functional requirements: investigator and MCP access

| ID | Requirement |
|---|---|
| FR-011 | The system shall let an investigator record a decision of Confirmed, Not fraud or Needs more info on a queued result. |
| FR-012 | The system shall expose a read-only MCP tool `run_fwa_agent(claim_id)` that returns the result for one claim. |

### Acceptance criteria
- AC-011-1: When an investigator records a decision, the system shall write an audit entry with timestamp, investigator ID, claim_id, decision and the result it refers to. (Constitution Article II.)
- AC-011-2: When a decision value other than Confirmed, Not fraud or Needs more info is submitted, the system shall reject it with a reason and record nothing.
- AC-011-3: When an investigator records a decision, the system shall not change the claim's payment status. (Constitution Article I.)
- AC-012-1: When `run_fwa_agent` is called, the system shall log the timestamp, tool name and arguments. (Constitution Article IX.)
- AC-012-2: When `run_fwa_agent` is called, the system shall not change any claim's payment status. [NEEDS CLARIFICATION: Article IX says MCP tools are read-only, but FR-009 has every pipeline run add to the queue and write an audit entry. Should an MCP run compute the result only, or also queue it and write a result audit entry?]

## 8. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-001 | When scoring a 10,000-line batch, the agent shall finish in under 60 seconds on a developer laptop. [NEEDS CLARIFICATION: reference laptop spec for the test.] |
| NFR-002 | Every result and every investigator decision shall be audit-logged. |
| NFR-003 | Every threshold, weight and band shall come from `config/thresholds.json`. |
| NFR-004 | The agent shall run with no network access and no API key. |
| NFR-005 | The agent shall run in a container on Rancher Desktop. |
| NFR-006 | `fraud_label` and `scheme` shall never be used as a rule input or model feature. They exist only for evals. |

### Acceptance criteria
- AC-NFR-003-1: When any value in `config/thresholds.json` is changed, the result shall change accordingly without a code change.
- AC-NFR-004-1: When the agent runs with network access disabled and no API key set, it shall produce the same results as with network access.
- AC-NFR-006-1: When `fraud_label` and `scheme` are removed from the input, the system shall produce the same results.

## 9. Quality gates (values set on Day 8)
- QG-001: Recall on planted schemes of at least 90%. [NEEDS CLARIFICATION: confirm target]
- QG-002: False-positive rate below TBD %. [NEEDS CLARIFICATION: set target on Day 8]
- QG-003: The eval report shall show estimated savings. [NEEDS CLARIFICATION: define estimated savings for US-05, for example the sum of `amount_at_risk` on results with `fraud_label` true that reached the queue.]

## 10. Out of scope
LLM or RAG features. Real claims data. Any payment action. Auto-deny.

## 11. Open clarifications

| ID | Question | Blocks |
|---|---|---|
| CL-01 | Result per claim line or per claim (AC-001-1) | Output contract, T050, T057 |
| CL-02 | Reference date for "future" DOS (AC-002-2) | T050 |
| CL-03 | P1_EXCESS_UNITS: rule or peer signal, and which task builds it (FR-003) | Phase 3 tasks, evals |
| CL-04 | Requirement ID cited by a rule hit (AC-003-2) | T021, T030 to T037 |
| CL-05 | Config keys for rule-level thresholds (AC-003-3) | T021, config |
| CL-06 | Anomaly floor and the scale of `anomaly.min_signal` (AC-006-2) | T052, T053 |
| CL-07 | Can a rule hit end in LOW (AC-007-4, AC-CAT-3, Article I) | T053, T054, config weights |
| CL-08 | Rule version scheme (AC-010-1) | T021, T056 |
| CL-09 | Category precedence vs summed weight (AC-CAT-1) | T054 |
| CL-10 | Does an MCP run queue and audit the result (AC-012-2) | T040 |
| CL-11 | Reference laptop for NFR-001 | Day 8 evals |
| CL-12 | Recall and false-positive targets (QG-001, QG-002) | Day 8 evals |
| CL-13 | Definition of estimated savings (QG-003) | T060 |

## 12. Constitution check

| Article | Status | Notes |
|---|---|---|
| I No auto-deny | Conflict open | AC-009-2 and AC-011-3 comply. A rule hit that scores LOW conflicts with "LOW means no signal found" until CL-07 is resolved. |
| II Person decides | Pass | Category is triage only (section 5). Decisions logged (AC-011-1). |
| III Explainable | Pass, pending CL-04 and CL-05 | AC-003-2 and AC-008-1 require rule ID, requirement ID, figures and threshold crossed. |
| IV No LLM | Pass | Template summaries, NFR-004, out of scope. |
| V Configurable | Pass, pending CL-05 | Thresholds referenced by config key only. Rule-level keys still to be defined. |
| VI Synthetic only | Pass | All example values synthetic. |
| VII Spec and tests first | Pass | Every AC is testable once clarified. P1 added to the eval requirement. |
| VIII Agents in lane | Not applicable | Covered by spec 002. |
| IX Read-only MCP | Conflict open | AC-012-1 logs calls. Whether an MCP run may write queue entries is CL-10. |
| X Human review | Not applicable | Process rule, covered by the review workflow. |

## 13. Change log

| Date | Change |
|---|---|
| Day 1 | Initial draft. |
| 2026-12-09 | Revised after cross-artifact analysis: added AC-003-2, AC-003-3, AC-007-4, FR-010, FR-011, FR-012, NFR-006 and their criteria, `rule_hits` in the contract, QG-003, open clarifications and constitution check. Example risk score changed from 87 (not reachable under config 0.1.0) to 72. No existing ID renumbered. |
