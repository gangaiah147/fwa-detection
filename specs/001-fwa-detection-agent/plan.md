# Plan: FWA Detection Agent

| Field | Value |
|---|---|
| Feature | 001-fwa-detection-agent |
| Spec | [spec.md](spec.md) |
| Status | READY FOR REVIEW (2026-12-10). Depends on the CL-01 to CL-13 decisions in spec section 11. |
| Artifacts | [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md), [tasks.md](tasks.md) |

## 1. Technical context

| Item | Choice |
|---|---|
| Language | Python 3.11+, type hints everywhere |
| Data | pandas for population features and group-bys; standard library for per-line rule checks |
| ML | scikit-learn `IsolationForest` (`n_estimators`, `contamination`, `random_state` from config) |
| Storage | SQLite through standard library `sqlite3`, parameterized queries only; audit log as append-only JSON Lines (research R-13) |
| Validation | `jsonschema` for the output contract in tests; hand-written field checks in `validate.py` |
| API | FastAPI (Day 9), contract in [contracts/openapi.yaml](contracts/openapi.yaml) |
| MCP | `mcp` Python SDK, stdio transport (Day 6), contract in [contracts/mcp-tools.md](contracts/mcp-tools.md) |
| Dashboard | Streamlit or simple HTML (Day 9) |
| Tests | pytest, pytest-cov, hypothesis (property tests for the score and bands), jsonschema |
| Lint and security | ruff, bandit, pip-audit |
| Runtime | Container on Rancher Desktop, developed in WSL Ubuntu |
| LLM | None (Constitution Article IV) |

Dependency change: add `jsonschema>=4.21` to the `dev` extra in `pyproject.toml`.

## 2. Constitution check

| Article | How the plan complies |
|---|---|
| I No auto-deny | No payment-status field in any type or table (data-model.md). Decision enum is triage bands only. Rule-hit floor keeps LOW meaning "no signal found" (CL-07). |
| II Person decides | Only `/decisions` closes a queue entry. Anomaly alone capped below HIGH by config invariant checked at load. |
| III Explainable | Every `RuleHit` carries requirement ID, version, lines, figures, threshold key and value. `ScoreBreakdown` on every result. Step 8 builds the summary only from those fields. |
| IV No LLM | Templates in `explain.py`. No network calls; NFR-004 test runs with sockets blocked. |
| V Config | `config.py` loads and validates `config/thresholds.json`; rules receive their own `rules.<ID>` block. Code review blocks numeric literals in rule code. |
| VI Synthetic | Reference tables are invented; fixtures use fake prefixes. |
| VII Tests first | Every task in tasks.md starts with the Test Writer Agent. Eval covers every rule. |
| VIII Agents in lane | Unchanged; spec 002. |
| IX Read-only MCP | MCP server opens SQLite with `mode=ro`, never calls step 9, logs every call. |
| X Human review | Unchanged; PR process. |

## 3. Project structure

```
src/fwa_agent/
  config.py          # load + validate thresholds.json (AC-NFR-003-2, AC-CAT-4, anomaly_weight < bands.high, contamination "auto" or 0 < x <= 0.5)
  models.py          # ClaimLine, Rejection, RuleHit, PeerComparison, ScoreBreakdown, AgentResult, RunContext
  store.py           # SQLite access: claim_lines, results, queue, decisions (parameterized SQL only)
  audit.py           # append-only JSONL writer (NFR-008)
  population.py      # build scoring population + population_id (CL-03, AC-010-3)
  pipeline.py        # orchestrates steps 1 to 9; run(file, as_of_date), score_claim(claim_id) for MCP, CLI via `python -m`
  generate.py        # Day 2 synthetic data generator (T011); writes eval labels to a separate table
  intake.py          # step 1: parse CSV/JSON, size/line limits, drop fraud_label/scheme
  validate.py        # step 2: required fields, values, references, duplicate keys
  rules/
    __init__.py      # Rule protocol + registry (enabled rules from config, ordered)
    base.py          # Rule base class: RULE_ID, REQUIREMENT_ID, VERSION, STEP, evaluate()
    r1_duplicates.py # R1_DUPLICATE_EXACT and R1_DUPLICATE_ALTERED (two classes, one module, shared matcher)
    r2_unbundling.py
    r3_em_upcoding.py
    r4_impossible_day.py
    r5_excluded_provider.py
    r6_service_after_death.py
    r7_modifier_overuse.py
    r8_age_sex_mismatch.py
    p1_excess_units.py
  reference.py       # load members, providers, exclusions, pairs, procedure table
  features.py        # provider features (data-model.md section 4)
  peers.py           # step 4: leave-one-out z-scores, PeerComparison, then peer rules
  anomaly.py         # step 5: IsolationForest -> percentile
  scoring.py         # step 6: AC-006-3 formula + floor
  classify.py        # step 7: band + category precedence
  explain.py         # step 8: one template per rule + anomaly + no-signal template
  queue.py           # step 9: queue upsert rules (AC-009-3 to AC-009-5) + RESULT audit
  decisions.py       # FR-011
  api.py             # Day 9 FastAPI app
  mcp_server.py      # Day 6, run_fwa_agent only
data/reference/      # synthetic reference CSVs (committed)
tests/
  fixtures/          # synthetic claim files, mini reference tables
  unit/              # one file per module / rule
  integration/       # end-to-end pipeline on fixtures, MCP, API
  contract/          # result validates against agent-result.schema.json
  evals/             # Day 8 detection eval on generated data
```

The Day 1 `RuleHit.reason` string stays, now beside structured fields: rules fill `figures`, threshold key and value, and step 8 fills `reason` from the rule's template. `tests/test_smoke.py::test_result_serializes_to_output_contract` must be updated in T022b because the field set grows.

## 4. Pipeline design

```mermaid
sequenceDiagram
  actor U as Analyst
  participant API as API / Dashboard
  participant P as pipeline.run
  participant IN as intake + validate
  participant ST as store
  participant POP as population
  participant R as claim rules (step 3)
  participant PE as peers + peer rules (step 4)
  participant AN as anomaly (step 5)
  participant SC as score + classify + explain (6 to 8)
  participant Q as queue (step 9)
  participant L as audit log

  U->>API: POST /upload (file, as_of_date)
  API->>P: run(bytes, as_of_date)
  P->>IN: parse, limits, drop eval columns
  alt file rejected
    IN-->>L: REJECTED_FILE
    IN-->>API: 400 / 413
  end
  IN-->>P: valid lines + rejections
  P->>L: REJECTED_LINE per rejection
  P->>ST: insert new valid lines (identical resubmissions skipped, AC-002-7)
  P->>POP: build(store lines) -> population, population_id
  P->>R: evaluate claim rules on batch claims
  P->>PE: provider features, z-scores, peer rules
  P->>AN: fit on provider features -> percentiles
  P->>SC: risk score, band, category, summary
  SC-->>P: AgentResult per claim
  P->>Q: upsert HIGH/MEDIUM, update open entries
  P->>L: RESULT per claim
  P-->>API: results + rejected lines
```

Determinism (AC-010-2): claims processed in sorted `claim_id` order; rules in registry order; IsolationForest `random_state` from config; percentiles computed with ties ranked by provider_id; floats rounded to 4 places in figures before templating.

MCP path (`score_claim`): open store read-only, build population from store only, run steps 2 to 8 for one claim, return. No step 9, no RESULT audit (CL-10).

## 5. Key formulas

- Leave-one-out z: `z = (x_p - mean(x_peers)) / std(x_peers)` with population std (ddof=0) over peers excluding p. Status `ZERO_VARIANCE` when std is 0.
- Anomaly percentile: rank of `-score_samples` among providers, `(rank - 1) / (n - 1)`, n >= 2; a single provider gets 0.
- Outlier call: `is_outlier = predict(x) == -1` with `contamination` from config (0.2.0: "auto", the fixed offset from the original Isolation Forest paper, so no provider is an outlier merely by ranking first). Anomaly points need both `is_outlier` and percentile >= `min_signal`.
- Suppression: with no rule hit, anomaly points below `bands.medium` are set to 0 and `anomaly_suppressed` recorded, so LOW always scores 0 (AC-006-2).
- Risk score: spec AC-006-3. Rounding: Python `round` (banker's) is not used; use `int(Decimal(x).quantize(0, ROUND_HALF_UP))` so 42.5 becomes 43.
- amount_at_risk: sum of `billed_amount` over the union of `line_nos` across hits.

## 6. Decisions (ADRs)

- [ADR-0001](../../docs/adr/0001-three-agent-design.md) Three-agent design (accepted).
- [ADR-0002](../../docs/adr/0002-rule-based-agent-no-llm.md) Rule-based agent, no LLM (proposed).
- [ADR-0003](../../docs/adr/0003-configurable-thresholds-and-score.md) Configurable thresholds, score formula and rule-hit floor (proposed).

## 7. Risks and open items

| Risk | Mitigation |
|---|---|
| Proposed CL answers rejected in review | Tagged criteria make the blast radius visible; tasks list which CL they depend on. |
| Peer rules fire on small specialties | `peer.min_group_size`, `min_em_lines`, `min_lines`; eval per rule on Day 8. |
| Isolation Forest unstable across populations | Percentile scale plus `min_signal` 0.95; anomaly alone capped below HIGH. |
| Population grows and slows runs (NFR-001) | Feature computation vectorized in pandas; perf test in T062. |
| Reference tables mistaken for real ones | `data/reference/README.md` states they are invented for training; codes and dates do not reproduce any real list. |
| Day 1 smoke test asserts the old field set | Updated in T022b. |
