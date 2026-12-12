# Tasks: FWA Detection Agent

Feature 001. Each task cites requirement IDs in [spec.md](spec.md) and files in [plan.md](plan.md). `[P]` = can run in parallel with other `[P]` tasks in the same phase. Status: `[ ]` todo, `[~]` in progress or built and awaiting human approval, `[x]` done. `CL-xx` = depends on that clarification being Accepted.

For every implementation task:
1. **Test Writer Agent** writes failing tests for the listed ACs (`tests/` only).
2. Implement the smallest change that passes (`/implement T0xx`).
3. **Code Review Agent** reviews against spec and constitution; `/review` records findings in [review.md](review.md).
4. A person reviews the findings and approves the PR.
5. Mark the task done here.

## Phase 0: Day 1 foundations
- [x] T001 Create repo, folder structure and `.claude/agents/` (Constitution)
- [x] T002 Write `CLAUDE.md`, constitution and `architecture.md` (Constitution)
- [x] T003 Draft spec, plan, tasks and review for features 001 and 002
- [x] T004 Pipeline skeleton with the 9 step names and a smoke test (FR-001 to FR-009)
- [ ] T005 Every participant sets up WSL + Rancher Desktop and runs the smoke test (NFR-005)
- [ ] T006 Team writes `docs/day1/ai-usage-rules.md` sign-off

## Phase 1: Data (Day 2)
- [~] T010 Synthetic claim, provider and member schemas matching [data-model.md](data-model.md) 1.1 and 1.2 (FR-001)
- [~] T011 Generator with planted schemes for every rule (R1 to R8, P1), `fraud_label` and `scheme` written to the eval table only (NFR-006, QG-001)
- [~] T012 [P] Synthetic reference CSVs under `data/reference/` plus `data/reference/README.md` (FR-R2, FR-R5, FR-R8)
- [~] T013 [P] Small synthetic fixtures in `tests/fixtures/`: one claim file per rule (hit and near-miss), one invalid-lines file, one oversize-file generator (AC-001-2, AC-002-1 to AC-002-4)

## Phase 2: Spec and plan (Days 3 to 4)
- [~] T020 Resolve every clarification: reviewer marks CL-01 to CL-13 Accepted or Changed in spec section 11, then removes the `[PROPOSED]` tags
- [x] T021 Acceptance criteria per rule R1 to R8 and P1 (FR-R1 to FR-P1) (drafted 2026-12-10, pending review)
- [x] T022 JSON Schema for output contract ([contracts/agent-result.schema.json](contracts/agent-result.schema.json))
- [~] T022b Update `models.py` types to data-model.md section 3 and the smoke test field set; contract test validates `AgentResult.to_dict()` against the schema (section 6)
- [~] T023 ADR-0002 rule-based agent, no LLM (drafted, pending acceptance)
- [x] T024 Agent pipeline sequence diagram ([plan.md](plan.md) section 4)
- [~] T025 ADR-0003 configurable thresholds, score formula and rule-hit floor (drafted, pending acceptance)

## Phase 3: Foundations for rules (Day 5 morning)
- [~] T026 `config.py`: load and validate config; refuse to start on missing key, wrong type, rule in weights but not in `rules` or `category_map`, or `anomaly_weight >= bands.high` (AC-NFR-003-2, AC-CAT-4, AC-007-5)
- [~] T027 `rules/base.py` and registry: RULE_ID, REQUIREMENT_ID, VERSION, STEP; disabled rules skipped and absent from `rule_versions` (AC-003-4, AC-010-1, CL-04, CL-08)
- [~] T028 `reference.py` loaders for the five reference tables (FR-002, FR-R2, FR-R5, FR-R8)
- [~] T050b `store.py`, `audit.py` and `population.py`: SQLite tables with immutable `claim_lines`, append-only audit, `population_id` (AC-002-7, AC-009-1, AC-010-3, NFR-008; CL-03). Moved from Phase 6: R1 and R4 need the scoring population.

## Phase 4: Claim-level rules (Day 5, step 3)
Each rule task covers its own ACs plus AC-003-1, AC-003-2, AC-003-3 and AC-003-5 for that rule.
- [~] T030 [P] R1 duplicate exact and altered (AC-R1-1 to AC-R1-5)
- [~] T031 [P] R2 unbundling (AC-R2-1 to AC-R2-3)
- [~] T033 [P] R4 impossible day (AC-R4-1 to AC-R4-3)
- [~] T034 [P] R5 excluded provider (AC-R5-1 to AC-R5-3)
- [~] T035 [P] R6 service after death (AC-R6-1 to AC-R6-3)
- [~] T037 [P] R8 age/sex mismatch (AC-R8-1 to AC-R8-4)
- T032 (R3) and T036 (R7) are retired: both are peer rules now, built as T051a and T051b (CL-03).

## Phase 5: MCP (Day 6)
- [ ] T040 MCP server with `run_fwa_agent(claim_id, as_of_date)`: read-only store, call log, no step 9 ([contracts/mcp-tools.md](contracts/mcp-tools.md); AC-012-1 to AC-012-4; CL-10)

## Phase 6: Pipeline (Day 7)
- [~] T050 Step 1 intake and step 2 validate (FR-001, FR-002; AC-001-2, AC-001-3, AC-002-1 to AC-002-7, AC-NFR-007-1; CL-01, CL-02)
- [~] T051 Step 4 provider features and leave-one-out peer z-scores (FR-004; AC-004-1 to AC-004-3)
- [~] T051a [P] R3 E/M upcoding as a peer rule (AC-R3-1 to AC-R3-4)
- [~] T051b [P] R7 modifier overuse as a peer rule (AC-R7-1 to AC-R7-3)
- [~] T051c [P] P1 excess units or frequency as a peer rule (AC-P1-1 to AC-P1-3; CL-03)
- [~] T052 Step 5 Isolation Forest to percentile and outlier call (FR-005; AC-005-1, AC-005-2; CL-06)
- [~] T053 Step 6 risk score with breakdown and rule-hit floor (FR-006; AC-006-1 to AC-006-4; CL-06, CL-07)
- [~] T054 Step 7 classify with category mapping and precedence (FR-007; AC-007-1 to AC-007-5, AC-CAT-1 to AC-CAT-3; CL-09)
- [~] T055 Step 8 explain: per-rule `reason` templates, summary built from reasons (FR-008; AC-003-2, AC-008-1 to AC-008-3)
- [~] T056 Step 9 queue upsert and RESULT audit (FR-009; AC-009-1 to AC-009-5)
- [~] T057 `pipeline.run` end to end on fixtures; one result per claim; reproducible rerun (US-01; AC-001-1, AC-010-1, AC-010-2, AC-NFR-003-1, AC-NFR-004-1, AC-NFR-006-1)

## Phase 7: Evals (Day 8)
- [ ] T060 Eval report: precision, recall, FPR per rule and overall, estimated savings, config version (QG-001 to QG-004; CL-12, CL-13)
- [ ] T061 Threshold sweep table for z thresholds, bands and anomaly settings; confirm or change the QG targets
- [ ] T062 Performance test on the reference laptop (NFR-001, AC-NFR-001-1; CL-11)

## Phase 8: Delivery (Day 9)
- [~] T070 `/upload`, `/results`, `/queue` endpoints and dashboard upload (US-01, US-02; [contracts/openapi.yaml](contracts/openapi.yaml)) (API endpoints done; dashboard upload open)
- [~] T071 Investigator decision workflow `/decisions` (US-04; FR-011; AC-011-1 to AC-011-5)
- [ ] T072 Dockerfile; CI blocks merge when tests, lint or evals fail (NFR-005) (Dockerfile and deploy/k8s.yaml done; CI gate for tests, lint and image in `.github/workflows/ci.yml`, spec 003 T302; eval gate open, spec 003 T313)

## Dependencies

```
T010-T013 -> T022b -> T026-T028, T050b -> T030..T037 [P]
T050b -> T051 -> T051a, T051b, T051c [P] -> T052 -> T053 -> T054 -> T055 -> T056 -> T057
T057 -> T040, T060 -> T061, T062 -> T070 -> T071 -> T072
T020 must close each CL before the tasks tagged with it start.
```

## Requirement coverage

| Requirement | Tasks |
|---|---|
| FR-001, FR-002 | T050, T013 |
| FR-003, FR-R1 to FR-R8 | T027, T030 to T037, T051a, T051b |
| FR-004, FR-P1 | T051, T051c |
| FR-005 | T052 |
| FR-006 | T053 |
| FR-007, section 5 | T054, T026 |
| FR-008 | T055 |
| FR-009 | T056, T050b |
| FR-010 | T027, T050b, T057 |
| FR-011 | T071 |
| FR-012 | T040 |
| NFR-001 | T062 |
| NFR-002, NFR-008 | T050b, T056, T071 |
| NFR-003 | T026, T057 |
| NFR-004, NFR-006 | T057, T011 |
| NFR-005 | T072, T005 |
| NFR-007 | T050 |
| QG-001 to QG-004 | T060, T061 |
