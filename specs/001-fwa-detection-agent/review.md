# Review log: FWA Detection Agent

Feature 001. Records spec reviews and code reviews. Agent findings sit next to human findings so the team can compare them on Day 8.

## 1. Spec review checklist

Updated 2026-12-10 for the ready-for-review spec. Full checklist: [checklists/requirements.md](checklists/requirements.md).

| Check | Status | Notes |
|---|---|---|
| Every user story has at least one requirement | Pass | US-01 to US-07 map to FR and NFR items (tasks.md coverage table) |
| Every requirement has a testable acceptance criterion | Pass, pending review | Per-rule criteria FR-R1 to FR-P1 added (T021) |
| No implementation detail in spec (belongs in plan) | Pass | Storage, libraries and formulas beyond AC-006-3 are in plan.md and research.md |
| No `[NEEDS CLARIFICATION]` left | Open | All 13 converted to proposed resolutions; reviewer must accept or change each (spec section 11) |
| Thresholds referenced by config key, not value | Pass | All keys exist in config 0.2.0 |
| No auto-deny wording anywhere | Pass | AC-008-2 also bans "approved" wording on LOW |
| Output contract fully defined | Pass | contracts/agent-result.schema.json |
| Synthetic data only | Pass | |

## 1a. Reviewer decisions on clarifications

| CL | Decision (Accepted / Changed) | New answer if changed | Reviewer | Date |
|---|---|---|---|---|
| CL-01 | | | | |
| CL-02 | | | | |
| CL-03 | | | | |
| CL-04 | | | | |
| CL-05 | | | | |
| CL-06 | | | | |
| CL-07 | | | | |
| CL-08 | | | | |
| CL-09 | | | | |
| CL-10 | | | | |
| CL-11 | | | | |
| CL-12 | | | | |
| CL-13 | | | | |

## 2. AI critique of the spec (Day 3)

Prompt used: "Critique specs/001-fwa-detection-agent/spec.md for gaps, conflicts and untestable statements against the constitution. Return a table: ID, problem, suggested fix."

Run on 2026-12-10 with `/speckit-analyze 001-fwa-detection-agent` (same assistant that drafted the spec, so not an independent review). "Accepted?" records the assistant's fix; the human reviewer confirms or overrides.

| ID | Problem found by AI | Accepted? | Action |
|---|---|---|---|
| D1 (CRITICAL) | LOW result could carry 1 to 39 anomaly points, conflicting with Article I "LOW means no signal found"; AC-008-2 and AC-008-3 contradicted each other | Fixed, pending reviewer | AC-006-2 suppresses sub-review anomaly points when no rule fires; LOW always scores 0. ADR-0003 and research R-06, R-07 updated. |
| F1 (HIGH) | CLAUDE.md requires a reason on every flag; plan had removed `RuleHit.reason` | Fixed, pending reviewer | `reason` added to AC-003-2, schema, data model; summary built from reasons (AC-008-1). |
| C1 (HIGH) | Lines of one claim could have different providers or members, which the per-claim contract cannot represent | Fixed, pending reviewer | AC-002-6 rejects with `INCONSISTENT_CLAIM:<field>`. |
| C2 (HIGH) | Re-upload of a stored claim_id and line_no undefined; broke reruns (AC-010-2) and rescoring (AC-009-4) | Fixed, pending reviewer | AC-002-7: stored lines immutable; identical resubmission rescores, changed one rejected `CONFLICTING_RESUBMISSION`. R1 never compares a line with itself. |
| C3 (HIGH) | Relative percentile always gave the top provider MEDIUM; `contamination` had no effect | Fixed, pending reviewer | Points also need `is_outlier` from `predict` with `contamination` "auto" (absolute cutoff). Contract gains `anomaly.is_outlier`. |
| F2 (HIGH) | Claim rules R1 and R4 need the population built by T050b, scheduled two days later | Fixed, pending reviewer | T050b moved into Phase 3; dependency graph updated. |
| F3, F4, B1 to B3, C4, C5 (MEDIUM) | MCP task ordering, REJECTED_FILE population_id, P1 frequency and threshold-key ambiguity, P1 leave-one-out, queue items lack reasons | Open | Fix during CL review. B1 (rounding) fixed in AC-006-3. |
| F5 to F7, A1, E1, E2 (LOW) | Minor wording, naming, fixture and dependency gaps | Open | Fix during CL review. |

## 3. Code review findings

One row per finding. Source = Code Review Agent or Human.

| Date | PR / task | Source | Severity | File:line | Finding | Real bug? | Resolution |
|---|---|---|---|---|---|---|---|
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Blocker | src/fwa_agent/generate.py | R3/R7 planted outliers not tied to config z thresholds; clean providers crossed them (25 clean outliers over 30 seeds), so eval labels were wrong for peer rules | | Fixed: `_peer_problems` recomputes peer z (plan.md s5) and retries derived seeds; clean shares evenly spaced; 30/30 seeds pass first attempt at both sizes |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Blocker | pyproject.toml | `jsonschema` used by contract tests but not in dev extras | | Fixed: added `jsonschema>=4.18` |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | First visits of planted P1 frequency series labelled P1 but undetectable | | Fixed: series lines labelled only when frequency z >= threshold |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | R1 altered duplicates changing units also trip P1 (z 6 to 15) | | Fixed: alter billed amount or a modifier R7 does not watch |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | Settings check used settings, not the loaded reference | | Fixed: `_check_inputs` counts providers in the reference |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | R2 planting read `modifier_allowed` from a code constant | | Fixed: `_plantable_pairs` reads the CSV |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | Empty reference tables raised ZeroDivisionError / StopIteration | | Fixed: ValueError with a reason |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/models.py | `RuleHit.to_dict` could emit an empty reason (schema minLength 1, Article III) | | Fixed: raises ValueError |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | tests/unit/test_generate_claims.py | Peer-rule generator tests too loose (one seed, no clean-provider check) | | Fixed by Test Writer Agent: tests/unit/test_generate_peer_ground_truth.py, 5 seeds plus default settings |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | spec.md FR-004 | Peer z formula (leave-one-out, ddof) not stated in the spec, only in plan.md | | Open: decide with C4 in the CL review |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Nice to have | src/fwa_agent/generate.py | Unused `bypass`, missing return hint, CLI args ignored by `reference` | | Fixed |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Nice to have | src/fwa_agent/generate.py | Generator is dev tooling inside the runtime package; `_ClaimBuilder` is large; birth date drift; mutable AgentResult | | Open, deferred |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Nice to have | tests/* | 3 ruff SIM102 in tests; oversize file also exceeds max_lines | | Open, Test Writer Agent |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | Re-review: R5 lines could land after the member's death (27 lines over 200 seeds), overlapping R6 | | Fixed: R5 placement requires member alive; 60-seed test |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | Re-review: P1 frequency outlier could silently vanish on untested seeds | | Fixed: missing outlier is a peer problem, so the retry fires; 60-seed test |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | Re-review: line-level peers did not require peer.min_group_size providers (AC-004-1) | | Fixed in `_line_z` |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Should fix | src/fwa_agent/generate.py | Re-review: StopIteration / RuntimeError paths without a reason; retry loop untested | | Fixed: ValueError with reason or hint; retry determinism test added |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Nice to have | src/fwa_agent/generate.py | Re-review Day 8 flag: clean data is separable by construction (fixed line counts, evenly spaced shares, no repeat visits), so eval metrics measure correctness, not detection quality | | Open: add a noisy generator profile for Day 8 and report metrics per profile |
| 2026-12-10 | T010-T013, T022b | Code Review Agent | Nice to have | src/fwa_agent/generate.py | Re-review: redundant settings.providers_per_specialty check; no altered duplicate changes units | | Open, minor |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Blocker | spec.md:12 (process) | Slice implements behavior tagged [PROPOSED CL-01..13]; spec says nothing PROPOSED may be implemented until Accepted | | Open: human decision. Accept or change the CL items before the PR merges; re-run affected tests if an answer changes |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Blocker | src/fwa_agent/validate.py, pipeline.py | Rejection with unusable line_no (x, 0, -2) attached to a result as line_no 0, failing agent-result.schema.json | | Fixed: such rejections go to the run-level rejected_lines; tests test_ac_002_1_unusable_line_no_* |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Blocker | src/fwa_agent/pipeline.py | REJECTED_LINE audit entry lacked config_version, as_of_date, population_id, rule_versions (AC-009-1) | | Fixed: entries written after population_id; test_ac_009_1_rejected_line_audit_entry_fields |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Blocker | src/fwa_agent/intake.py | Deeply nested JSON (RecursionError) and oversize CSV header cell (csv.Error) escaped FileRejected: 500, no audit | | Fixed: both UNPARSEABLE; unit and API tests added |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/peers.py, rules/p1_excess_units.py | P1 z rounded to 4 dp before the threshold check | | Fixed: compare unrounded, round only in figures; boundary test added |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/rules/r7_modifier_overuse.py | When both modifiers cross, only the top one has figures (AC-R7-3) | | Open |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/explain.py | R3 reason hard-coded 99214/99215 | | Fixed: codes come from config via figures.high_level_codes |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/rules/p1_excess_units.py | figures.z means units z or frequency z depending on which fired | | Open: settle with B3 |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/api.py | async upload ran CPU-heavy pipeline on the event loop; whole body read before size check | | Fixed: sync handler in threadpool, bounded read, run lock |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/store.py | Reads unlocked on a shared connection; upsert_queue read-modify-write outside the lock (AC-009-5 race) | | Fixed: RLock on reads, upsert in one locked transaction. No deterministic test |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/api.py, pipeline.py | Future as_of_date let future-dated lines into the immutable store | | Fixed: 400 INVALID_REQUEST / ValueError; tests added. Record the bound in CL-02 |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/config.py | seed_history, runtime.database, runtime.audit_log not validated; R1 field lists not checked against columns | | Fixed: ConfigError names the key; tests added |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | deploy/k8s.yaml | Audit log on emptyDir lost on every restart (NFR-002, NFR-008) | | Fixed: audit log on a local-path PVC; SQLite store stays emptyDir (accepted for POC) |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/peers.py | comparison() recomputed per claim; no NFR-001 performance test | | Fixed: memoized. Performance test open (T062) |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/pipeline.py | set(claim_ids) rebuilt per rejected line | | Fixed |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Should fix | src/fwa_agent/peers.py | LOW_VOLUME also used when too few peers meet the volume minimum (AC-R3-3 means own volume) | | Open: decide with C4 |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | spec.md AC-010-1 / AC-004-1 | rule_versions lists peer rules even when skipped for INSUFFICIENT_PEERS | | Open: spec wording |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | src/fwa_agent/api.py | 422 handler global; path param pattern missing; investigator_id max length; /health not in openapi | | Fixed except openapi /health and /upload 422 entries (open) |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | src/fwa_agent/explain.py | Extra 'score raised' sentence vs AC-008-1 three parts; amount stated twice | | Open: spec wording |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | src/fwa_agent/scoring.py | anomaly points rounded before the suppression check | | Open |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | rules r1, r8, base.py | Figures describe only the first hit line; rules inherit VERSION 1.0.0 | | Open |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | src/fwa_agent/pipeline.py | Hard-coded eval column names | | Fixed: uses schemas.EVAL_ONLY_COLUMNS |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | Dockerfile | eval_labels.csv shipped in runtime image; deps unpinned | | Fixed: labels removed at build. Pinning open |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | deploy/k8s.yaml | Missing readOnlyRootFilesystem, capability drop, seccomp, probe timeouts; NodePort exposes unauthenticated API | | Fixed; NodePort noted as local POC only |
| 2026-12-10 | T026-T057, T070-T072 | Code Review Agent | Nice to have | validate.py, peers.py, queue.py, explain.py | Missing type hints on inner helper; two zero-variance tests; audit after DB write; bare KeyError on unknown rule | | Open, minor |

## 4. Day 8 comparison

| Metric | Value |
|---|---|
| Findings by Code Review Agent | |
| Of those, confirmed real bugs | |
| Findings by humans only | |
| Findings by both | |
| False alarms from the agent | |
