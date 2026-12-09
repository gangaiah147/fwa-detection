# Tasks: FWA Detection Agent

Feature 001. Each task links to a requirement in [spec.md](spec.md). `[P]` = can run in parallel with other `[P]` tasks in the same phase. Status: `[ ]` todo, `[~]` in progress, `[x]` done.

For every implementation task: Test Writer Agent first, then implement, then Code Review Agent, then human review.

## Phase 0: Day 1 foundations
- [x] T001 Create repo, folder structure and `.claude/agents/` (Constitution)
- [x] T002 Write `CLAUDE.md`, constitution and `architecture.md` (Constitution)
- [x] T003 Draft spec, plan, tasks and review for features 001 and 002
- [x] T004 Pipeline skeleton with the 9 step names and a smoke test (FR-001 to FR-009)
- [ ] T005 Every participant sets up WSL + Rancher Desktop and runs the smoke test (NFR-005)
- [ ] T006 Team writes `docs/day1/ai-usage-rules.md` sign-off

## Phase 1: Data (Day 2)
- [ ] T010 Synthetic claim, provider, member schemas
- [ ] T011 Generator with planted schemes and `fraud_label`
- [ ] T012 [P] Synthetic fixtures in `tests/fixtures/`

## Phase 2: Spec and plan (Days 3 to 4)
- [ ] T020 Resolve every `[NEEDS CLARIFICATION]` in spec.md
- [ ] T021 Acceptance criteria per rule R1 to R8 (one per person)
- [ ] T022 JSON Schema for output contract (Section 6)
- [ ] T023 ADR-0002 rule-based agent, no LLM
- [ ] T024 Agent pipeline sequence diagram

## Phase 3: Rules (Day 5)
- [ ] T030 [P] R1 duplicate exact and altered (FR-003)
- [ ] T031 [P] R2 unbundling
- [ ] T032 [P] R3 E/M upcoding
- [ ] T033 [P] R4 impossible day
- [ ] T034 [P] R5 excluded provider
- [ ] T035 [P] R6 service after death
- [ ] T036 [P] R7 modifier overuse
- [ ] T037 [P] R8 age/sex mismatch

## Phase 4: MCP (Day 6)
- [ ] T040 MCP server with read-only tools and `run_fwa_agent(claim_id)` (Article IX)

## Phase 5: Pipeline (Day 7)
- [ ] T050 Step 1 intake and step 2 validate (FR-001, FR-002)
- [ ] T051 Step 4 peers (FR-004)
- [ ] T052 Step 5 Isolation Forest (FR-005)
- [ ] T053 Step 6 risk score (FR-006)
- [ ] T054 Step 7 classify with category mapping (FR-007, AC-CAT-1 to 3)
- [ ] T055 Step 8 explain (FR-008)
- [ ] T056 Step 9 queue and audit (FR-009)
- [ ] T057 Upload trigger runs the full pipeline (US-01)

## Phase 6: Evals (Day 8)
- [ ] T060 Precision, recall, FPR per rule and overall (QG-001, QG-002)
- [ ] T061 Threshold sweep table

## Phase 7: Delivery (Day 9)
- [ ] T070 Upload wired into dashboard (US-01, US-02)
- [ ] T071 Investigator decision workflow (US-04)
- [ ] T072 Dockerfile; CI blocks merge when tests or evals fail (NFR-005)
