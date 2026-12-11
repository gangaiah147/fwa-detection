# Feature spec: FWA Detection Agent

| Field | Value |
|---|---|
| Feature ID | 001-fwa-detection-agent |
| Status | READY FOR REVIEW (2026-12-10). Proposed resolutions for CL-01 to CL-13 await reviewer acceptance (section 11). |
| Governed by | `.specify/memory/constitution.md` |
| Config | `config/thresholds.json` version 0.2.0 |
| Owners | Team A (rules), Team B (peers, anomaly, score), Team C (intake, queue, API) |
| Related | [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/), [tasks.md](tasks.md) |

Acceptance criteria use the form "When X, the system shall Y." IDs are stable: never renumber, only deprecate. A criterion tagged `[PROPOSED CL-xx]` depends on a proposed resolution in section 11. If the reviewer rejects that resolution, the tagged criteria change with it. Nothing tagged `[PROPOSED]` may be implemented until its CL item is marked Accepted.

## 1. Summary
When a claim or batch is uploaded, the FWA Detection Agent validates it, runs rules, compares the provider with specialty peers, scores anomalies, combines everything into a 0 to 100 risk score, assigns a likely Fraud, Waste or Abuse category and a decision band, writes a template summary, and queues the result for an investigator with an audit entry. It never denies, holds, approves or adjusts a claim, and it uses no LLM.

## 2. User stories

| ID | As a... | I want... | So that... | Priority |
|---|---|---|---|---|
| US-01 | Claims analyst | to upload a claim file and get a result for every claim | suspicious claims reach investigators the same day | P1 |
| US-02 | SIU investigator | a ranked queue with risk score, likely category and reasons | I review the riskiest claims first | P1 |
| US-03 | SIU investigator | to see the provider's figures vs specialty peers | I can tell an outlier from a busy practice | P1 |
| US-04 | SIU investigator | to record Confirmed, Not fraud or Needs more info | decisions are auditable | P2 |
| US-05 | Manager | precision, recall and estimated savings | I can judge the POC | P2 |
| US-06 | Auditor | every result tied to a rule version, config version and scoring population | any result can be reproduced | P2 |
| US-07 | Developer using the coding assistant | to run the agent on one claim through a read-only MCP tool | I can inspect a result without the dashboard | P3 |

## 3. Functional requirements: pipeline

| ID | Step | Requirement |
|---|---|---|
| FR-001 | 1 Intake | The system shall accept a CSV or JSON claim file through the API or dashboard upload. |
| FR-002 | 2 Validate | The system shall check schema, required fields and reference data, and reject an invalid line with a reason, without stopping the rest of the batch. |
| FR-003 | 3 Rules | The system shall run every enabled claim-level rule (R1, R2, R4, R5, R6, R8) and record every hit with its figures. |
| FR-004 | 4 Peers | The system shall compute the provider's z-scores against same-specialty peers and run every enabled peer rule (R3, R7, P1). `[PROPOSED CL-03]` |
| FR-005 | 5 Anomaly | The system shall score the provider with an Isolation Forest trained on provider features of the scoring population. |
| FR-006 | 6 Risk score | The system shall combine rule weights and the anomaly score into a 0 to 100 risk score using configured weights. |
| FR-007 | 7 Classify | The system shall assign a likely category and a decision band. |
| FR-008 | 8 Explain | The system shall write a template-based summary for every result. |
| FR-009 | 9 Queue + log | The system shall add HIGH and MEDIUM results to the investigator queue and write an audit entry for every result. |
| FR-010 | Versioning | The system shall tie every result to the version of each rule that ran, the config version and the scoring population. |

**Result granularity** `[PROPOSED CL-01]`: the agent produces one result per claim (`claim_id`). A claim has one or more lines, each identified by `line_no`. Validation rejects individual lines. A claim is scored on its valid lines. Rule hits name the lines they apply to.

**Scoring population** `[PROPOSED CL-03]`: peer statistics, duplicate matching and the anomaly model use the scoring population, which is every line in the claims store (synthetic history plus earlier uploads) plus the valid lines of the current batch. Each result records a `population_id` that identifies that population exactly.

**As-of date** `[PROPOSED CL-02]`: each run takes an `as_of_date` (default: the run's calendar date, UTC). It is the reference date for "future" checks and is recorded on every result.

### Acceptance criteria

Intake and validation
- AC-001-1: When a valid file is uploaded, the system shall return exactly one result per distinct `claim_id` that has at least one valid line. `[PROPOSED CL-01]`
- AC-001-2: When the uploaded file is not parseable as CSV or JSON, or is larger than `intake.max_file_mb` megabytes, or has more than `intake.max_lines` lines, the system shall reject the whole file with a reason, score nothing and write one audit entry for the rejection.
- AC-001-3: When the file contains `fraud_label` or `scheme` columns, the system shall drop them at intake, before validation. (NFR-006)
- AC-002-1: When a line is missing a required field (claim_id, line_no, member_id, provider_id, dos, cpt, billed_amount), the system shall reject that line with reason `MISSING_FIELD:<name>` and continue with the others.
- AC-002-2: When billed_amount is negative, the system shall reject the line with reason `INVALID_VALUE:billed_amount`. When dos is later than the run's `as_of_date`, the system shall reject the line with reason `FUTURE_DOS`. `[PROPOSED CL-02]`
- AC-002-3: When member_id is not in the member reference file or provider_id is not in the provider reference file, the system shall reject the line with reason `UNKNOWN_REFERENCE:<field>`.
- AC-002-4: When two lines in one file share the same `claim_id` and `line_no`, the system shall reject the second and later ones with reason `DUPLICATE_LINE_KEY`. (This is a data error, not rule R1.)
- AC-002-5: When every line of a claim is rejected, the system shall produce no result for that claim and shall write an audit entry for each rejected line.
- AC-002-6: When a line's member_id or provider_id differs from that of the claim's lowest-numbered line that passed AC-002-1 to AC-002-4, the system shall reject the line with reason `INCONSISTENT_CLAIM:<field>`. A claim has one member and one provider.
- AC-002-7: Stored claim lines are immutable. When a line's `claim_id` and `line_no` already exist in the claims store with identical field values, the system shall not store it again and shall rescore the claim (the population does not change). When they exist with any different field value, the system shall reject the line with reason `CONFLICTING_RESUBMISSION`. A corrected claim is submitted under a new claim_id.

Rules (common to every rule in section 4)
- AC-003-1: When a rule fires, the result shall list the rule ID in `rules_fired` and its figures in `summary`.
- AC-003-2: When a rule fires, the result shall include a rule hit carrying the rule ID, the requirement ID that defines the rule (for example `FR-R3`), the rule version, the line numbers it applies to, the figures that triggered it, the config key of the threshold crossed, that threshold's value, and a one-sentence `reason` built from the rule's template that states the figures and the threshold. (Constitution Article III.) `[PROPOSED CL-04]`
- AC-003-3: When a rule's threshold is applied, its value shall be read from a key under `rules.<RULE_ID>` in `config/thresholds.json`. The keys are listed in section 4. `[PROPOSED CL-05]`
- AC-003-4: When a rule has `enabled: false` in config, the system shall not run it, and the result shall not list it in `rule_versions`.
- AC-003-5: When the same rule fires on several lines of one claim, the result shall list the rule once in `rules_fired` with one rule hit naming all those lines.

Peers
- AC-004-1: When a specialty has fewer than `peer.min_group_size` providers (excluding the provider being scored), the system shall skip z-scores and peer rules for that provider and record `INSUFFICIENT_PEERS` in `peer_comparison.status`.
- AC-004-2: When peer z-scores are computed, the result shall include, for each provider feature, the provider value, the peer mean, the peer standard deviation and the z-score. (US-03)
- AC-004-3: When the peer standard deviation of a feature is 0, the system shall record that feature's z-score as null with status `ZERO_VARIANCE`, and no peer rule shall fire on that feature.

Anomaly
- AC-005-1: When the anomaly model runs, the result shall include the provider's anomaly percentile, a number from 0 to 1 where 1 is the most anomalous provider in the scoring population, and `is_outlier`, whether the model classes the provider as an outlier under `anomaly.contamination`. `[PROPOSED CL-06]`
- AC-005-2: When the model is run twice on the same population with the same `anomaly.random_state`, the system shall produce the same anomaly percentile for every provider.

Risk score
- AC-006-1: The risk score shall be an integer from 0 to 100 inclusive for every result.
- AC-006-2: When no rule fires and the anomaly points (AC-006-3) are below `bands.medium`, the risk score shall be 0 and `score_breakdown.anomaly_suppressed` shall be true. A LOW result therefore always has risk score 0 and carries no signal (Article I). `[PROPOSED CL-06, CL-07]`
- AC-006-3: The risk score shall equal `min(100, rule_points + anomaly_points)` rounded half up to an integer, where `rule_points` is the sum of `risk_score.rule_weights` for the distinct rules fired and `anomaly_points` is `risk_score.anomaly_weight * (p - anomaly.min_signal) / (1 - anomaly.min_signal)` when the anomaly percentile p is at least `anomaly.min_signal` and `is_outlier` is true, else 0. When at least one rule fires, the score shall then be raised to `bands.medium` if it is lower. When no rule fires, AC-006-2 applies. `[PROPOSED CL-06, CL-07]`
- AC-006-4: The result shall include a `score_breakdown` with `rule_points`, `anomaly_points` (after any suppression), `floor_applied` (true when the AC-006-3 floor raised the score) and `anomaly_suppressed` (true when AC-006-2 set non-zero anomaly points to 0).

Classify
- AC-007-1: When risk_score >= `bands.high`, decision shall be `HIGH_RISK_INVESTIGATE`.
- AC-007-2: When `bands.medium` <= risk_score < `bands.high`, decision shall be `MEDIUM_RISK_REVIEW`.
- AC-007-3: When risk_score < `bands.medium`, decision shall be `LOW_RISK_CLEAN`.
- AC-007-4: When at least one rule fires, the decision shall not be `LOW_RISK_CLEAN`. `[PROPOSED CL-07]`
- AC-007-5: When no rule fires, the decision shall not be `HIGH_RISK_INVESTIGATE`. The anomaly score alone sends a claim to review, never to investigation. (Config invariant: `risk_score.anomaly_weight` < `bands.high`.) `[PROPOSED CL-06]`

Explain
- AC-008-1: Every summary shall consist of the `reason` of each rule hit, then the anomaly statement (AC-008-3) where one applies, then the amount at risk. Each reason names the rule, the provider vs peer figure where one exists, and the threshold crossed.
- AC-008-2: When no rule fires and the decision is LOW, the summary shall state that no signal was found, and shall not use the words "approved", "clean claim" or "valid claim". (Article I: LOW means no signal found.)
- AC-008-3: When the anomaly score contributes points, the summary shall state the anomaly percentile and the points it added.

Queue and log
- AC-009-1: Every result, including LOW results and rejected lines, shall produce an audit entry with timestamp, run_id, claim_id, result or rejection reason, rule versions, config_version, population_id and as_of_date.
- AC-009-2: The system shall never write a deny, hold, approve or adjust status anywhere.
- AC-009-3: When results are queued, the queue shall order them by risk_score descending, then amount_at_risk descending, then claim_id ascending. (US-02)
- AC-009-4: When a claim already has an open queue entry and is scored again, the system shall update that entry to the new result (even when the new result is LOW, in which case the entry stays open), keep the earlier result in the audit log, and not create a second open entry. Only an investigator decision closes an entry.
- AC-009-5: When a claim whose queue entry is closed is scored again as HIGH or MEDIUM, the system shall reopen the entry with the new result.

Versioning
- AC-010-1: When a result is produced, it shall record the version of every rule that ran (`rule_versions`, a map from rule ID to version) and the `version` value of `config/thresholds.json`. A rule's version is a semantic version declared with the rule's code and bumped whenever its logic changes. `[PROPOSED CL-08]`
- AC-010-2: When the same input is run again with the same rule versions, config version, population and as_of_date, the system shall produce the same risk score, decision, category, rule hits and summary.
- AC-010-3: The result shall record `population_id`, which shall change when and only when the set of lines in the scoring population changes.

## 4. Rules

| Rule ID | Requirement | Name | Scheme it catches | Step | Likely category |
|---|---|---|---|---|---|
| R1_DUPLICATE_EXACT | FR-R1 | Exact duplicate | Same line billed again with every match field equal | 3 | WASTE |
| R1_DUPLICATE_ALTERED | FR-R1 | Altered duplicate | Same member, provider, DOS, CPT with a changed modifier, units or amount | 3 | FRAUD |
| R2_UNBUNDLING | FR-R2 | Unbundling | Component and comprehensive codes billed separately (synthetic pair table) | 3 | ABUSE |
| R3_EM_UPCODING | FR-R3 | E/M upcoding | Share of high-level E/M codes far above peers | 4 | ABUSE |
| R4_IMPOSSIBLE_DAY | FR-R4 | Impossible day | Timed services over the configured minutes in one provider-day | 3 | FRAUD |
| R5_EXCLUDED_PROVIDER | FR-R5 | Excluded provider | Provider on the synthetic exclusion list on or after exclusion date | 3 | FRAUD |
| R6_SERVICE_AFTER_DEATH | FR-R6 | Service after death | DOS after member date of death | 3 | FRAUD |
| R7_MODIFIER_OVERUSE | FR-R7 | Modifier 25/59 overuse | Modifier rate far above peers | 4 | ABUSE |
| R8_AGE_SEX_MISMATCH | FR-R8 | Age/sex mismatch | Procedure that does not fit member sex or age | 3 | WASTE |
| P1_EXCESS_UNITS | FR-P1 | Excess units or frequency | Units or visit frequency far above peers | 4 | WASTE |

Every rule, P1 included, shall appear in the detection eval (Constitution Article VII). All reference tables are synthetic and live under `data/reference/` (see [data-model.md](data-model.md)). The exclusion list, pair table and procedure table are invented for training and do not reproduce any real list.

### FR-R1: Duplicates (R1_DUPLICATE_EXACT, R1_DUPLICATE_ALTERED)
The system shall flag a line that repeats a line already in the scoring population. The first occurrence (history first, then file order) is the original and is not flagged. A line is never compared with itself (same claim_id and line_no); an identical resubmission is handled by AC-002-7, not R1.

Config keys: `rules.R1_DUPLICATE_EXACT.match_fields`, `rules.R1_DUPLICATE_ALTERED.match_fields`, `rules.R1_DUPLICATE_ALTERED.changed_fields`.

- AC-R1-1: When a line has the same values as an earlier line in every field of `R1_DUPLICATE_EXACT.match_fields`, the system shall fire R1_DUPLICATE_EXACT on the later line, with figures naming the original claim_id and line_no.
- AC-R1-2: When a line matches an earlier line on every field of `R1_DUPLICATE_ALTERED.match_fields` and differs on at least one field of `changed_fields`, the system shall fire R1_DUPLICATE_ALTERED on the later line, with figures naming the original line and the fields that changed.
- AC-R1-3: When a line matches an earlier line exactly, the system shall fire only R1_DUPLICATE_EXACT on it, not R1_DUPLICATE_ALTERED.
- AC-R1-4: When two lines share member, provider and CPT but have different DOS, neither R1 rule shall fire.
- AC-R1-5: When the original line is in the claims store and the repeat is in the current batch, the system shall fire on the batch line.

### FR-R2: Unbundling (R2_UNBUNDLING)
Config keys: `rules.R2_UNBUNDLING.pair_table`, `rules.R2_UNBUNDLING.bypass_modifiers`.

- AC-R2-1: When the same member, provider and DOS have lines for both the comprehensive and the component code of a pair in the pair table, the system shall fire R2_UNBUNDLING on the component line, with figures naming both codes.
- AC-R2-2: When the component line carries a modifier in `bypass_modifiers` and the pair table marks the pair as modifier-allowed, R2 shall not fire. (Modifier overuse is caught by R7.)
- AC-R2-3: When the two codes are billed on different DOS or by different providers, R2 shall not fire.

### FR-R3: E/M upcoding (R3_EM_UPCODING)
Feature: the provider's high-level E/M share, which is lines with a code in `high_level_codes` divided by lines with a code in `em_codes`.

Config keys: `rules.R3_EM_UPCODING.em_codes`, `.high_level_codes`, `.z_threshold`, `.min_em_lines`.

- AC-R3-1: When the provider has at least `min_em_lines` E/M lines and the z-score of its high-level E/M share is at or above `z_threshold`, the system shall fire R3_EM_UPCODING on every line of the claim whose code is in `high_level_codes`, with figures provider_share, peer_mean_share and z.
- AC-R3-2: When the z-score is below `z_threshold`, R3 shall not fire.
- AC-R3-3: When the provider has fewer than `min_em_lines` E/M lines, R3 shall not fire, and the peer comparison shall record `LOW_VOLUME` for that feature.
- AC-R3-4: When the claim has no line with a code in `high_level_codes`, R3 shall not fire on that claim even if the provider is an outlier.

### FR-R4: Impossible day (R4_IMPOSSIBLE_DAY)
Config key: `rules.R4_IMPOSSIBLE_DAY.max_minutes_per_day`.

- AC-R4-1: When the sum of `minutes` across one provider's lines on one DOS (scoring population) exceeds `max_minutes_per_day`, the system shall fire R4_IMPOSSIBLE_DAY on every line of the claim on that provider-day, with figures total_minutes and line_count.
- AC-R4-2: When the sum equals `max_minutes_per_day` exactly, R4 shall not fire.
- AC-R4-3: Lines with no `minutes` value, or 0, shall count as 0 minutes.

### FR-R5: Excluded provider (R5_EXCLUDED_PROVIDER)
Config key: `rules.R5_EXCLUDED_PROVIDER.exclusion_list`.

- AC-R5-1: When the provider is on the exclusion list and the DOS is on or after the exclusion date, the system shall fire R5_EXCLUDED_PROVIDER, with figures exclusion_date and dos.
- AC-R5-2: When the DOS is before the exclusion date, R5 shall not fire.
- AC-R5-3: When the provider has a reinstatement date and the DOS is on or after it, R5 shall not fire.

### FR-R6: Service after death (R6_SERVICE_AFTER_DEATH)
Config key: `rules.R6_SERVICE_AFTER_DEATH.grace_days`.

- AC-R6-1: When the member has a date of death and the DOS is more than `grace_days` days after it, the system shall fire R6_SERVICE_AFTER_DEATH, with figures date_of_death, dos and days_after.
- AC-R6-2: When the DOS is on the date of death, or within `grace_days` after it, R6 shall not fire.
- AC-R6-3: When the member has no date of death, R6 shall not fire.

### FR-R7: Modifier 25/59 overuse (R7_MODIFIER_OVERUSE)
Feature: for each modifier in `modifiers`, the provider's rate, which is lines carrying that modifier divided by all of the provider's lines.

Config keys: `rules.R7_MODIFIER_OVERUSE.modifiers`, `.z_threshold`, `.min_lines`.

- AC-R7-1: When the provider has at least `min_lines` lines and the z-score of its rate for a modifier is at or above `z_threshold`, the system shall fire R7_MODIFIER_OVERUSE on every line of the claim that carries that modifier, with figures modifier, provider_rate, peer_mean_rate and z.
- AC-R7-2: When the z-score is below `z_threshold` for every modifier, R7 shall not fire.
- AC-R7-3: When both modifiers are over the threshold, the result shall carry one R7 rule hit whose figures list both modifiers.

### FR-R8: Age/sex mismatch (R8_AGE_SEX_MISMATCH)
Config key: `rules.R8_AGE_SEX_MISMATCH.procedure_table`.

- AC-R8-1: When the procedure table restricts the CPT to a sex and the member's sex differs, the system shall fire R8_AGE_SEX_MISMATCH, with figures cpt, allowed_sex and member_sex.
- AC-R8-2: When the procedure table gives an age range for the CPT and the member's age on the DOS is outside it, the system shall fire R8, with figures cpt, min_age, max_age and member_age.
- AC-R8-3: When the CPT is not in the procedure table, R8 shall not fire.
- AC-R8-4: Member age shall be computed in whole years on the DOS, not on the as_of_date.

### FR-P1: Excess units or frequency (P1_EXCESS_UNITS)
Config keys: `rules.P1_EXCESS_UNITS.units_z_threshold`, `.frequency_z_threshold`, `.frequency_window_days`, `.min_lines`.

- AC-P1-1: When a line's units have a z-score at or above `units_z_threshold` against same-specialty peer lines for the same CPT, and that peer group has at least `min_lines` lines, the system shall fire P1_EXCESS_UNITS on that line, with figures cpt, units, peer_mean_units and z.
- AC-P1-2: When the number of distinct DOS for the same member and provider within `frequency_window_days` before and including the line's DOS has a z-score at or above `frequency_z_threshold` against same-specialty peers, the system shall fire P1 on the claim's lines, with figures visits_in_window, peer_mean_visits and z.
- AC-P1-3: When neither z-score reaches its threshold, P1 shall not fire.

## 5. Category mapping

| Category | Rules |
|---|---|
| FRAUD indicators | R1_DUPLICATE_ALTERED, R4_IMPOSSIBLE_DAY, R5_EXCLUDED_PROVIDER, R6_SERVICE_AFTER_DEATH |
| ABUSE indicators | R2_UNBUNDLING, R3_EM_UPCODING, R7_MODIFIER_OVERUSE |
| WASTE indicators | R1_DUPLICATE_EXACT, R8_AGE_SEX_MISMATCH, P1_EXCESS_UNITS |

The rule-to-category mapping shall be read from `category_map` in config.

- AC-CAT-1: When rules from more than one category fire, `likely_category` shall be the first category in `category_precedence` that has a fired rule. `[PROPOSED CL-09]`
- AC-CAT-2: When no rule fires but the anomaly score raises the result to MEDIUM, `likely_category` shall be `UNCLASSIFIED_ANOMALY`.
- AC-CAT-3: When the decision is LOW_RISK_CLEAN, `likely_category` shall be `NONE`. (Consistent with AC-007-4.)
- AC-CAT-4: When config is loaded, every rule ID in `risk_score.rule_weights` shall appear in exactly one `category_map` list and under `rules`, or the system shall refuse to start with a reason.
- The category supports triage only. Proving intent is the investigator's decision (Constitution Article II).

## 6. Output contract

Every result shall validate against [contracts/agent-result.schema.json](contracts/agent-result.schema.json). Example (synthetic, reachable under config 0.2.0: R3 25 + R7 20 + anomaly percentile 0.992 gives 45 + 42 = 87):

```json
{
  "claim_id": "C-010423",
  "risk_score": 87,
  "decision": "HIGH_RISK_INVESTIGATE",
  "likely_category": "ABUSE",
  "rules_fired": ["R3_EM_UPCODING", "R7_MODIFIER_OVERUSE"],
  "rule_hits": [
    {
      "rule_id": "R3_EM_UPCODING",
      "requirement_id": "FR-R3",
      "rule_version": "1.0.0",
      "line_nos": [1],
      "figures": { "provider_share": 0.62, "peer_mean_share": 0.18, "z": 4.1 },
      "threshold_key": "rules.R3_EM_UPCODING.z_threshold",
      "threshold_value": 3.0,
      "reason": "R3_EM_UPCODING: provider P-221 billed 99214 or 99215 on 62% of E/M lines vs 18% peer average (z = 4.1, threshold 3.0).",
      "amount_at_risk": 287.50
    },
    {
      "rule_id": "R7_MODIFIER_OVERUSE",
      "requirement_id": "FR-R7",
      "rule_version": "1.0.0",
      "line_nos": [1, 2],
      "figures": { "modifier": "25", "provider_rate": 0.41, "peer_mean_rate": 0.09, "z": 3.6 },
      "threshold_key": "rules.R7_MODIFIER_OVERUSE.z_threshold",
      "threshold_value": 3.0,
      "reason": "R7_MODIFIER_OVERUSE: modifier 25 on 41% of lines vs 9% peer average (z = 3.6, threshold 3.0).",
      "amount_at_risk": 412.50
    }
  ],
  "peer_comparison": {
    "provider_id": "P-221",
    "specialty": "FAMILY_MEDICINE",
    "peer_group_size": 38,
    "status": "OK",
    "features": {
      "em_high_share": { "value": 0.62, "peer_mean": 0.18, "peer_std": 0.107, "z": 4.1, "status": "OK" }
    }
  },
  "anomaly": { "percentile": 0.992, "is_outlier": true },
  "score_breakdown": { "rule_points": 45, "anomaly_points": 42.0, "floor_applied": false, "anomaly_suppressed": false },
  "summary": "R3_EM_UPCODING: provider P-221 billed 99214 or 99215 on 62% of E/M lines vs 18% peer average (z = 4.1, threshold 3.0). R7_MODIFIER_OVERUSE: modifier 25 on 41% of lines vs 9% peer average (z = 3.6, threshold 3.0). Anomaly percentile 0.992 (model outlier) added 42 points. Amount at risk $412.50.",
  "amount_at_risk": 412.50,
  "rule_versions": { "R3_EM_UPCODING": "1.0.0", "R7_MODIFIER_OVERUSE": "1.0.0" },
  "config_version": "0.2.0",
  "population_id": "sha256:3f1c...",
  "as_of_date": "2026-12-10",
  "run_id": "RUN-20261210-0001",
  "rejected_lines": []
}
```

The example is abridged: `rule_versions` lists every enabled rule in a real result, and `peer_comparison.features` lists every provider feature. Example values must stay reachable under the current config; recheck them whenever weights or bands change.

| Field | Type | Rule |
|---|---|---|
| claim_id | string | Required |
| risk_score | integer 0 to 100 | Required |
| decision | enum HIGH_RISK_INVESTIGATE, MEDIUM_RISK_REVIEW, LOW_RISK_CLEAN | Required |
| likely_category | enum FRAUD, WASTE, ABUSE, UNCLASSIFIED_ANOMALY, NONE | Required |
| rules_fired | array of rule IDs, no repeats | Empty when none fired |
| rule_hits | array of rule hit objects (AC-003-2), each with a `reason` sentence | One entry per rule in `rules_fired` |
| peer_comparison | object (AC-004-1 to AC-004-3) | Required; `status` is OK or INSUFFICIENT_PEERS |
| anomaly | object with `percentile` 0 to 1 and `is_outlier` boolean | Required |
| score_breakdown | object (AC-006-4) | Required |
| summary | string | Required, template-based |
| amount_at_risk | number >= 0 | Sum of billed_amount over distinct lines with at least one hit; a line is counted once |
| rule_versions | map rule ID to version | Every enabled rule that ran |
| config_version | string | Required |
| population_id | string | Required (AC-010-3) |
| as_of_date | date | Required |
| run_id | string | Required |
| rejected_lines | array of `{line_no, reason}` | Lines of this claim rejected at step 2 |

There is no field for payment status, and none may be added (Article I).

## 7. Functional requirements: investigator and MCP access

| ID | Requirement |
|---|---|
| FR-011 | The system shall let an investigator record a decision of Confirmed, Not fraud or Needs more info on a queued result. |
| FR-012 | The system shall expose a read-only MCP tool `run_fwa_agent(claim_id)` that returns the result for one claim. |

### Acceptance criteria
- AC-011-1: When an investigator records a decision, the system shall write an audit entry with timestamp, investigator ID, claim_id, decision, optional note and the run_id of the result it refers to. (Constitution Article II.)
- AC-011-2: When a decision value other than `CONFIRMED`, `NOT_FRAUD` or `NEEDS_MORE_INFO` is submitted, the system shall reject it with a reason and record nothing.
- AC-011-3: When an investigator records a decision, the system shall not change the claim's payment status. (Constitution Article I.)
- AC-011-4: When a decision of `CONFIRMED` or `NOT_FRAUD` is recorded, the queue entry shall close. When `NEEDS_MORE_INFO` is recorded, it shall stay open.
- AC-011-5: When a decision is submitted for a claim with no queue entry, the system shall reject it with reason `NOT_IN_QUEUE`.
- AC-012-1: When `run_fwa_agent` is called, the system shall log the timestamp, tool name and arguments. (Constitution Article IX.)
- AC-012-2: When `run_fwa_agent` is called, the system shall compute and return the result only. It shall not add or update a queue entry, shall not write a result audit entry, and shall not change any claim's payment status. The call itself is logged per AC-012-1. `[PROPOSED CL-10]`
- AC-012-3: When `run_fwa_agent` is called with a claim_id that is not in the claims store, the tool shall return an error `CLAIM_NOT_FOUND` and no result.
- AC-012-4: When `run_fwa_agent` is called for a claim with the same population, config and as_of_date as a pipeline run, it shall return the same risk score, decision and category as that run. (AC-010-2)

## 8. Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-001 | When scoring a 10,000-line batch against a 100,000-line population, the agent shall finish in under 60 seconds on the reference laptop: 4 vCPU, 16 GB RAM, WSL2 Ubuntu 22.04. `[PROPOSED CL-11]` |
| NFR-002 | Every result and every investigator decision shall be audit-logged. |
| NFR-003 | Every threshold, weight and band shall come from `config/thresholds.json`. |
| NFR-004 | The agent shall run with no network access and no API key. |
| NFR-005 | The agent shall run in a container on Rancher Desktop. |
| NFR-006 | `fraud_label` and `scheme` shall never be used as a rule input or model feature. They exist only for evals. |
| NFR-007 | The uploaded file name and file content shall never be used to build a file system path, a SQL string or a shell command. |
| NFR-008 | The audit log shall be append-only: no code path shall update or delete an audit entry. |

### Acceptance criteria
- AC-NFR-001-1: When the performance test runs the NFR-001 batch on the reference laptop, it shall report wall time under 60 seconds.
- AC-NFR-003-1: When any value in `config/thresholds.json` is changed, the result shall change accordingly without a code change.
- AC-NFR-003-2: When a required config key is missing or has the wrong type, the system shall refuse to start and name the key.
- AC-NFR-004-1: When the agent runs with network access disabled and no API key set, it shall produce the same results as with network access.
- AC-NFR-006-1: When `fraud_label` and `scheme` are removed from the input, the system shall produce the same results.
- AC-NFR-007-1: When a file named `../../etc/passwd.csv` or containing SQL metacharacters in any field is uploaded, the system shall process or reject it by content only and create no file outside its data directory.

## 9. Quality gates (confirmed on Day 8)

Eval metrics are measured at claim level on the synthetic eval set. A claim counts as flagged when its decision is HIGH or MEDIUM. `fraud_label` is used here and nowhere else.

- QG-001: Recall on claims with a planted scheme shall be at least 90%, overall and for each rule's scheme. `[PROPOSED CL-12]`
- QG-002: False-positive rate on claims with no planted scheme shall be below 5%. `[PROPOSED CL-12]`
- QG-003: The eval report shall show estimated savings, defined as the sum of `amount_at_risk` on flagged claims whose `fraud_label` is true. `[PROPOSED CL-13]`
- QG-004: The eval report shall show precision, recall and false-positive rate per rule and overall, and the config version they were measured under.

## 10. Out of scope
- LLM or RAG features in the product. Real claims data. Any payment action. Auto-deny.
- Optional local-model summaries (for example through Ollama). Constitution Article IV allows this only with security approval, behind a config flag that is off by default. It would be a separate feature spec; this feature must work fully without it.
- Investigator user management and authentication beyond a recorded investigator ID (POC).
- Additional MCP tools beyond `run_fwa_agent` (separate feature).

## 11. Clarifications

Each item has a proposed resolution. The reviewer marks each one Accepted, or Changed with the new answer. Criteria tagged `[PROPOSED CL-xx]` follow the item's final answer. Rationale for each proposal is in [research.md](research.md).

| ID | Question | Proposed resolution | Status | Affects |
|---|---|---|---|---|
| CL-01 | Result per claim line or per claim | Per claim. Lines carry `line_no`; rule hits name lines; rejection is per line. Matches the investigator's unit of work and the `claim_id`-keyed contract. | Proposed | AC-001-1, contract, T050, T057 |
| CL-02 | Reference date for "future" DOS | A per-run `as_of_date`, default the run date (UTC), recorded on every result. Keeps reruns reproducible. | Proposed | AC-002-2, AC-010-2 |
| CL-03 | P1: rule or peer signal, and which task builds it | A peer rule run in step 4 with R3 and R7, since all three need peer statistics. Built in T051c. Peer stats and R1 use the scoring population (store + batch). | Proposed | FR-003, FR-004, tasks |
| CL-04 | Requirement ID cited by a rule hit | Per-rule requirement IDs FR-R1 to FR-R8 and FR-P1 (section 4). | Proposed | AC-003-2, rule tasks |
| CL-05 | Config keys for rule thresholds | `rules.<RULE_ID>.<param>`, listed per rule in section 4 and set in config 0.2.0. | Proposed | AC-003-3, config |
| CL-06 | Anomaly floor and scale of `anomaly.min_signal` | Compare `min_signal` with the anomaly percentile (0 to 1). Award points only when the model also classes the provider as an outlier (`contamination` "auto", an absolute cutoff), so the top-ranked provider is not flagged by rank alone. Rescale above `min_signal` so points grow from 0 to `anomaly_weight`. With no rule hit, points below `bands.medium` are set to 0, so LOW always scores 0 (Article I). Config 0.2.0: min_signal 0.95, anomaly_weight 50; anomaly alone can reach MEDIUM but never HIGH. | Proposed | AC-005-1, AC-006-2, AC-006-3, AC-007-5 |
| CL-07 | Can a rule hit end in LOW | No. Option (a): any rule hit raises the score to at least `bands.medium` (AC-006-3 floor, AC-007-4). Keeps Article I's "LOW means no signal found" without amending the constitution. | Proposed | AC-006-3, AC-007-4, AC-CAT-3 |
| CL-08 | Rule version scheme | Per rule, semantic version declared with the rule's code, bumped on logic change. Threshold changes are covered by config_version. | Proposed | AC-010-1, rule tasks |
| CL-09 | Category precedence vs summed weight | Precedence FRAUD > ABUSE > WASTE from `category_precedence`, so the most serious signal sets the triage path. | Proposed | AC-CAT-1, T054 |
| CL-10 | Does an MCP run queue and audit the result | No. Compute-only plus the tool-call log, to honor Article IX (read-only). | Proposed | AC-012-2, T040 |
| CL-11 | Reference laptop for NFR-001 | 4 vCPU, 16 GB RAM, WSL2 Ubuntu 22.04; population of 100,000 lines. | Proposed | NFR-001, Day 8 |
| CL-12 | Recall and false-positive targets | Recall >= 90% overall and per scheme; FPR < 5%. Confirm on Day 8 against the threshold sweep. | Proposed | QG-001, QG-002 |
| CL-13 | Definition of estimated savings | Sum of `amount_at_risk` on HIGH or MEDIUM claims whose `fraud_label` is true. | Proposed | QG-003, T060 |

## 12. Constitution check

| Article | Status | Notes |
|---|---|---|
| I No auto-deny | Pass (with CL-06, CL-07) | AC-009-2, AC-011-3, AC-012-2. No payment status field. A rule hit can no longer score LOW (AC-007-4), and a sub-review anomaly signal is suppressed (AC-006-2), so every LOW result has score 0 and no signal. AC-008-2 keeps LOW wording to "no signal found". |
| II Person decides | Pass | Category is triage only (section 5). Decisions logged (AC-011-1). Anomaly alone cannot reach HIGH (AC-007-5). |
| III Explainable | Pass (with CL-04, CL-05) | AC-003-2, AC-004-2, AC-006-4 and AC-008-1 give rule ID, requirement ID, figures, threshold key and value, and score breakdown. |
| IV No LLM | Pass | Template summaries, NFR-004. Local-model summaries are out of scope. |
| V Configurable | Pass (with CL-05) | Every threshold referenced by config key. AC-NFR-003-2 rejects a missing key. |
| VI Synthetic only | Pass | All example values and reference tables synthetic. |
| VII Spec and tests first | Pass | Every AC is testable. Every rule in the eval (section 4, QG-004). |
| VIII Agents in lane | Not applicable | Covered by spec 002. |
| IX Read-only MCP | Pass (with CL-10) | AC-012-1 logs calls; AC-012-2 makes the tool compute-only. |
| X Human review | Not applicable | Process rule, covered by the review workflow. |

## 13. Change log

| Date | Change |
|---|---|
| Day 1 | Initial draft. |
| 2026-12-09 | Revised after cross-artifact analysis: added AC-003-2, AC-003-3, AC-007-4, FR-010, FR-011, FR-012, NFR-006 and their criteria, `rule_hits` in the contract, QG-003, open clarifications and constitution check. Example risk score changed from 87 (not reachable under config 0.1.0) to 72. No existing ID renumbered. |
| 2026-12-10 | Ready for review. Proposed resolutions for CL-01 to CL-13. Added per-rule requirements FR-R1 to FR-R8 and FR-P1 with criteria (task T021). Added AC-001-2, AC-001-3, AC-002-3 to AC-002-5, AC-003-4, AC-003-5, AC-004-2, AC-004-3, AC-005-1, AC-005-2, AC-006-3, AC-006-4, AC-007-5, AC-008-2, AC-008-3, AC-009-3 to AC-009-5, AC-010-3, AC-CAT-4, AC-011-4, AC-011-5, AC-012-3, AC-012-4, NFR-007, NFR-008, QG-004. Moved R3 and R7 to step 4 with P1. Contract gains `peer_comparison`, `anomaly`, `score_breakdown`, `rule_versions`, `population_id`, `as_of_date`, `run_id`, `rejected_lines` and per-hit `line_nos` and `amount_at_risk`. Example restored to risk score 87, reachable under config 0.2.0. AC-002-2 split into two reasons. Decision values now upper-case codes. No existing ID renumbered. |
| 2026-12-10 | Fixes from `/speckit-analyze` (review.md section 2): AC-006-2 rewritten so LOW always scores 0 with no signal (D1, Article I); anomaly points require `is_outlier` and `contamination` set to "auto" (C3); rule hits carry a `reason` sentence and the summary is built from them (F1, CLAUDE.md hard rule); added AC-002-6 single member and provider per claim (C1) and AC-002-7 immutable stored lines and resubmission (C2); AC-006-3 rounding stated as half up. Contract gains `anomaly.is_outlier`, `score_breakdown.anomaly_suppressed`, `rule_hits[].reason`, reject reasons `INCONSISTENT_CLAIM:<field>` and `CONFLICTING_RESUBMISSION`. |
