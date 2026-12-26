# Tasks: live reference data and thresholds in SQLite, with a SQL console

Feature 006. Status: `[ ]` todo, `[~]` in progress, `[x]` done.

- [x] T601 Spec, plan and tasks for 006
- [x] T602 Tests from the ACs (Test Writer)
- [x] T603 `db.py` and `sql/schema.sql`; `Store` on `Database` (FR-601 to FR-604, FR-609)
- [x] T604 `reference_repo.py` (FR-605)
- [x] T605 `config_repo.py` and the `+db.N` version (FR-606 to FR-608), contract schema pattern
- [x] T606 Pipeline: seed and reload from the DB (FR-611 to FR-614)
- [x] T606b `POST /reference/reload` and config 0.3.0 table-name keys (FR-615, FR-616)
- [x] T607 Console image and k8s sidecar (FR-621 to FR-623)
- [x] T608 Docs: constitution amendment draft, CLAUDE.md, architecture.md, quickstart, samples README
- [~] T611 `POST /thresholds/reload`, safe startup, reseed on version change, path check (FR-617 to FR-620; review findings 2, 3, 8, 11)
- [~] T612 Fix /deliver round findings: P1 conflicting config path and non-list category_map or category_precedence, P2 DATABASE_BUSY on upload, including the store writes (FR-620, FR-625; AC-620-1, AC-620-2, AC-625-1, AC-625-2)
- [x] T609 Article V amended to constitution v1.1.0, approved by the repo owner (2026-12-16)
- [x] T610 Deploy to Rancher and run the quickstart demo (2026-12-16, image fwa-agent:local-006b, uncommitted tree)

## Traceability

| Requirement | Task |
|---|---|
| FR-601 to FR-604, FR-609 | T602, T603 |
| FR-605 | T602, T604 |
| FR-606 to FR-608 | T602, T605 |
| FR-611 to FR-614 | T602, T606 |
| FR-615, FR-616 | T602, T606b |
| FR-621 to FR-623 | T602, T607 |
| Section 6 | T608, T609 |
