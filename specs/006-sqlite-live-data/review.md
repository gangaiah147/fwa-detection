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
