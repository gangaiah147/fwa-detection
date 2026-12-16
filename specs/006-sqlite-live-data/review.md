# Review log: live reference data and thresholds in SQLite

Feature 006. Each finding: source, severity (P0 to P3, github-code-review skill), status.

## Round 1: Code Review Agent, uncommitted tree on e00dd4a (2026-12-16)

Result: changes requested. 1327 tests pass, ruff clean. Deployed to Rancher as `fwa-agent:local-006a` before this review (owner's request: deploy once tests pass).

| # | Sev | Finding | File | Status |
|---|---|---|---|---|
| 1 | P1 | Live DB thresholds ship before the Article V amendment is approved | config_repo.py | Fixed: constitution v1.1.0 Article V amended, approved by the repo owner 2026-12-16 (T609) |
| 2 | P2 | API crash-loops at startup if the live DB config is invalid | pipeline.py `from_paths` | Fixed (FR-618) |
| 3 | P2 | A `thresholds.json` change is ignored once the DB is seeded (persistent DB only) | config_repo.py `seed_from_file` | Fixed (FR-619, meta.config_seed_version) |
| 4 | P2 | AC-616-1 first half (no other module opens a reference CSV) has no test | tests | Deferred by owner |
| 5 | P3 | Nested `transaction()` has no savepoint | db.py | Open |
| 6 | P3 | A failed COMMIT or ROLLBACK can wedge the shared connection | db.py | Open |
| 7 | P3 | `apply_schema` inside a transaction commits it | db.py | Open |
| 8 | P3 | `config_values` rows outside tunable sections replace file-only sections | config_repo.py | Fixed (FR-620) |
| 9 | P3 | `reload()` reads config and reference outside one snapshot, can half-apply | pipeline.py | Fixed: reload builds both, then swaps |
| 10 | P3 | Reference-table config keys accept any table, explanation can name the wrong one | config.py | Open |
| 11 | P3 | `/reference/reload` maps lock errors to REFERENCE_INVALID, no audit on failure | api.py | Fixed: 503 DATABASE_BUSY, failures audited |
| 12 | P3 | Reference and config reloaded twice per call | pipeline.py | Fixed |
| 13 | P3 | `reference_repo` builds its own SELECT instead of a `Database` helper | reference_repo.py | Open |
| 14 | P3 | Console may open the DB before the API creates it; WAL switch not checked | db-console/Dockerfile, db.py | Open |

After fixes (round 1): 1360 tests pass, ruff clean. Added `POST /thresholds/reload` (FR-617) at the owner's request. Redeployed as `fwa-agent:local-006b` and smoke-tested on Rancher. Findings 5, 6, 7, 10, 13, 14 (P3) still open.

## Agent findings (/deliver T611, 48341f6, base 005-ci-ai-review)

| Date | Source | Finding | Severity | Resolution |
|---|---|---|---|---|
| 2026-12-16 | Code Review Agent | [P1] A conflicting config_values path raises an uncaught TypeError, so the agent crash-loops at startup and both reloads return 500 with no audit entry (`src/fwa_agent/config_repo.py:59`) | P1 | |
| 2026-12-16 | Code Review Agent | [P2] An upload fails with 500 and no audit entry when the console holds the write lock, and every upload takes a write lock after any live edit (`src/fwa_agent/pipeline.py:229`) | P2 | |
| 2026-12-16 | Code Review Agent | [P3] Nested transaction() has no savepoint (`src/fwa_agent/db.py:58`) | P3 | |
| 2026-12-16 | Code Review Agent | [P3] A failed COMMIT or ROLLBACK can wedge the shared connection (`src/fwa_agent/db.py:75`) | P3 | |
| 2026-12-16 | Code Review Agent | [P3] apply_schema inside a transaction commits it (`src/fwa_agent/db.py:54`) | P3 | |
| 2026-12-16 | Code Review Agent | [P3] Reference-table config keys accept any reference table, so the explanation can name the wrong one (`src/fwa_agent/config.py:119`) | P3 | |
| 2026-12-16 | Code Review Agent | [P3] reference_repo builds its own SELECT instead of using a Database helper (`src/fwa_agent/reference_repo.py:81`) | P3 | |
| 2026-12-16 | Code Review Agent | [P3] The console may open the DB before the API creates it, and the WAL switch is not checked (`deploy/db-console/Dockerfile:17`) | P3 | |
| 2026-12-16 | Build Agent | Overall PASS: lint, 1360 tests (97% coverage), image, eval labels absent, non-root, health, kustomize | PASS | |

## Agent findings (/deliver T612, 3c41ddd, base 005-ci-ai-review)

Confirmed fixed in 3c41ddd: the earlier T612 round's P1 (non-list `category_map` or mixed `category_precedence` raised TypeError, `src/fwa_agent/config.py:107`) and P2 (upload under a console write lock gave 500 with no audit, `src/fwa_agent/pipeline.py:241`).

| Date | Source | Finding | Severity | Resolution |
|---|---|---|---|---|
| 2026-12-16 | Code Review Agent | [P2] validate_config can still raise TypeError: match_fields is iterated before the missing-weight check (`src/fwa_agent/config.py:119`) | P2 | |
| 2026-12-16 | Code Review Agent | [P2] Out-of-range anomaly values pass validation and crash every upload after the lines are stored (`src/fwa_agent/config.py:33`) | P2 | |
| 2026-12-16 | Code Review Agent | [P3] Every sqlite3.OperationalError during an upload is reported as DATABASE_BUSY 503 (`src/fwa_agent/pipeline.py:241`) | P3 | |
| 2026-12-16 | Code Review Agent | [P3] DATABASE_BUSY in the middle of a run leaves results that have no audit entry (`src/fwa_agent/pipeline.py:278`) | P3 | |
| 2026-12-16 | Build Agent | Overall PASS: lint, 1409 tests (97% coverage), image, eval labels absent, non-root, health, kustomize | PASS | |
