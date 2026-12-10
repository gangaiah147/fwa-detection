# Module interfaces: FWA Detection Agent pipeline

Feature 001. Python interfaces for plan.md section 3, fixed before implementation so the Test Writer Agent and the implementation target the same API. Behavior is defined by the spec ACs cited; this file only fixes names and shapes. Paths in config are relative to the repo root (`fwa_agent.pipeline.ROOT`).

## config.py (T026)
- `class ConfigError(ValueError)`; message names the offending key path, e.g. `"bands.medium"`.
- `load_config(path: Path = CONFIG_PATH) -> dict` loads and validates (AC-NFR-003-2, AC-CAT-4, AC-007-5). Refuses: missing or wrong-typed key used by any step; `bands.high <= bands.medium`; `risk_score.anomaly_weight >= bands.high`; a weighted rule missing from `rules` or not in exactly one `category_map` list; `category_precedence` not a permutation of `category_map` keys; `anomaly.contamination` not `"auto"` and not in (0, 0.5].
- `validate_config(cfg: dict) -> dict` same checks on an in-memory dict (returns it).
- `pipeline.load_config` stays importable and delegates here.

## reference.py (T028)
- `Reference` frozen dataclass: `members: dict[str, Member]`, `providers: dict[str, str]` (id to specialty), `exclusions: dict[str, Exclusion]`, `pairs: dict[tuple[str, str], bool]` ((comprehensive, component) to modifier_allowed), `procedures: dict[str, ProcedureRule]`.
- `Member(birth_date: date, sex: str, date_of_death: date | None)`, `Exclusion(exclusion_date: date, reinstatement_date: date | None)`, `ProcedureRule(allowed_sex: str | None, min_age: int | None, max_age: int | None)`.
- `load_reference(config: dict, root: Path = ROOT) -> Reference` reads `population.members`, `population.providers`, `rules.R5_EXCLUDED_PROVIDER.exclusion_list`, `rules.R2_UNBUNDLING.pair_table`, `rules.R8_AGE_SEX_MISMATCH.procedure_table`.
- `age_on(birth: date, on: date) -> int` whole years (AC-R8-4).

## intake.py (step 1, T050)
- `class FileRejected(ValueError)` with attribute `reason: str` (`FILE_TOO_LARGE`, `TOO_MANY_LINES`, `UNPARSEABLE`).
- `parse_upload(content: bytes, config: dict) -> list[dict[str, str]]`. Format by content only (JSON when the first non-space byte is `[` or `{`; JSON may be a list of objects or `{"claims": [...]}`), never by file name (NFR-007). Values returned as strings (`""` for missing/null). Drops `fraud_label` and `scheme` (AC-001-3). Raises `FileRejected` per AC-001-2.

## validate.py (step 2, T050)
- `ValidationResult(valid: list[ClaimLine], rejected: list[Rejection], already_stored: set[tuple[str, int]])`.
- `validate(rows: list[dict[str, str]], reference: Reference, as_of_date: date, stored: Callable[[str, int], ClaimLine | None]) -> ValidationResult`.
- Check order per line; the first failure is the reason: `MISSING_FIELD:<name>` (first missing of `schemas.CLAIM_LINE_REQUIRED`, empty string is missing), `INVALID_VALUE:<name>` (unparseable or out of range: line_no int >= 1, dos ISO date, billed_amount >= 0, units int >= 1, minutes int >= 0, ID/cpt/modifier patterns), `FUTURE_DOS`, `UNKNOWN_REFERENCE:member_id` then `provider_id`, `DUPLICATE_LINE_KEY` (second and later in the file), `INCONSISTENT_CLAIM:member_id` or `provider_id` (vs the claim's lowest-numbered line that passed the earlier checks), `CONFLICTING_RESUBMISSION` (stored with different values). An identical stored line is valid and listed in `already_stored` (AC-002-7).

## store.py, audit.py, population.py (T050b)
- `Store(path: Path | str)` SQLite (`":memory:"` allowed). `init_schema()`, `count_lines() -> int`, `seed_history(lines: list[ClaimLine]) -> int` (only when empty), `insert_lines(lines, source: str)`, `get_line(claim_id, line_no) -> ClaimLine | None`, `all_lines() -> list[ClaimLine]` in ingestion order, `save_result(result_dict)`, `latest_result(claim_id) -> dict | None`, `upsert_queue(result_dict)` (AC-009-4, AC-009-5), `queue(status="OPEN", limit=50) -> list[dict]` ordered per AC-009-3, `queue_entry(claim_id) -> dict | None`, `record_decision(...)`. Parameterized SQL only; `claim_lines` rows never updated or deleted.
- `AuditLog(path: Path | str)`: `append(event: dict) -> None` adds `ts` (UTC ISO). No update or delete method (NFR-008). `read_all() -> list[dict]`.
- `population_id(lines: Iterable[ClaimLine]) -> str` returns `"sha256:" + 64 hex` over a canonical sorted serialization (AC-010-3).

## peers.py (step 4, T051) and anomaly.py (step 5, T052)
- `PeerStats.build(population: list[ClaimLine], reference: Reference, config: dict) -> PeerStats`.
- `PeerStats.comparison(provider_id: str) -> PeerComparison` (AC-004-1 to AC-004-3). Features: `em_high_share`, `mod_rate_<m>` per R7 modifier, `mean_units`, `visits_per_member`, `mean_billed`. Leave-one-out by provider, population std, peers = same-specialty providers meeting the feature's volume minimum (`R3.min_em_lines` for em_high_share, `R7.min_lines` for mod rates, none for the rest); fewer than `peer.min_group_size` peers gives status `INSUFFICIENT_PEERS` and empty features.
- `PeerStats.provider_z(provider_id, feature) -> float | None`, `PeerStats.units_z(line) -> float | None`, `PeerStats.frequency_z(line) -> float | None` (definitions as in generate.py `_peer_problems`).
- `score_anomaly(population, reference, config) -> dict[str, AnomalyResult]` keyed by provider_id; deterministic for the same input and `anomaly.random_state` (AC-005-2).

## rules/ (steps 3 and 4, T027, T030 to T037, T051a to c)
- `rules.base.Rule`: class attributes `RULE_ID`, `REQUIREMENT_ID`, `VERSION`, `STEP` (3 or 4); `evaluate(claim: list[ClaimLine], env: RuleEnv) -> RuleHit | None` (one hit per rule per claim, AC-003-5), with `reason` left empty (filled in step 8).
- `RuleEnv(config, reference, population: list[ClaimLine], peers: PeerStats)`.
- `rules.registry() -> list[type[Rule]]` all ten in spec section 4 order; `rules.enabled_rules(config) -> list[Rule]` skips `enabled: false` (AC-003-4).

## scoring.py, classify.py, explain.py (steps 6 to 8, T053 to T055)
- `score(rules_fired: list[str], anomaly: AnomalyResult, config) -> tuple[int, ScoreBreakdown]` (AC-006-1 to AC-006-4).
- `classify(risk_score: int, rules_fired: list[str], config) -> tuple[Decision, Category]` (AC-007-x, AC-CAT-1 to 3).
- `reason_for(hit: RuleHit) -> str`; `summary(hits, anomaly, breakdown, amount_at_risk, decision) -> str` (AC-008-1 to 3).

## queue.py (step 9, T056)
- `record(result: AgentResult, store: Store, audit: AuditLog) -> None`: save result, upsert queue for HIGH and MEDIUM (and update an open entry for any decision), RESULT audit entry (AC-009-1).

## pipeline.py (T057)
- `AgentContext(config, reference, store, audit)`; `AgentContext.from_paths(config_path=CONFIG_PATH, db_path=..., audit_path=..., root=ROOT)` and `ensure_seeded(seed_csv: Path) -> int`.
- `RunOutput(run_id: str, results: list[AgentResult], rejected_lines: list[Rejection], population_id: str)`; `RunOutput.to_dict()` matches openapi `/upload` 200.
- `run(content: bytes, context: AgentContext, as_of_date: date | None = None) -> RunOutput`. Raises `FileRejected` (after writing a REJECTED_FILE audit entry).
- `score_claim(claim_id: str, context: AgentContext, as_of_date: date | None = None) -> AgentResult` (no step 9; for MCP later).

## api.py (T070, T071)
- `create_app(context: AgentContext | None = None) -> FastAPI`; module-level `app` builds its context from env `FWA_DB`, `FWA_AUDIT_LOG`, `FWA_SEED_HISTORY` (seeded on startup when the store is empty).
- `GET /health`, `POST /upload` (multipart `file`, optional form `as_of_date`), `GET /results/{claim_id}`, `GET /queue`, `POST /decisions` per [openapi.yaml](openapi.yaml). File rejection: 413 for `FILE_TOO_LARGE`, 400 otherwise, body `{"reason": ...}`.
