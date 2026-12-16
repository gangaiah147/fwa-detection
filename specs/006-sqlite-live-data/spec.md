# Feature spec: live reference data and thresholds in SQLite, with a SQL console

| Field | Value |
|---|---|
| Feature ID | 006-sqlite-live-data |
| Status | DRAFT (2026-12-16). Needs review before merge. |
| Governed by | `.specify/memory/constitution.md` (Articles I, III, V, VI) |
| Depends on | 001 (pipeline, store, reference tables, config), 003 (deploy manifests) |
| Constitution | Article V amended to v1.1.0 (section 6), approved by the repo owner 2026-12-16 |

## 1. Summary
The agent reads five reference CSVs and `config/thresholds.json` once at startup, and keeps claims, results, the queue and decisions in SQLite. This feature puts the reference data (read from the CSVs only to seed the database) and the tunable thresholds in the same SQLite database, loads them on every pipeline run, and adds a SQL console as a sidecar container in the agent's pod. A person can change a reference row or a threshold in the console and see the effect on the next upload with no restart.

```
pod fwa-agent
  container api         (FastAPI, unchanged endpoints)  NodePort 30800
  container db-console  (sqlite-web + sqlite3 CLI)      NodePort 30801
  volume runtime (emptyDir) -> /app/data/runtime/fwa.db shared by both

startup:  open Database -> apply schema.sql -> seed reference tables from CSV (if empty)
          -> seed config_values from thresholds.json (if empty) -> seed claim history
upload:   reload reference + config from the DB -> steps 1 to 9 (unchanged)
```

The CSVs and `thresholds.json` stay in git as the seed and the reviewed default. The DB holds the live values.

## 2. User stories

| ID | As a... | I want... | So that... |
|---|---|---|---|
| US-601 | Demo presenter | to run SQL against the agent's data from a browser or a terminal | I can show what the agent stores and why it flagged a claim |
| US-602 | Analyst | to add or change a reference row (for example an exclusion) and see the next upload use it | I can test a scenario without a rebuild |
| US-603 | Analyst | to tune a threshold live, with every result recording which values it used | results stay explainable and reproducible |
| US-604 | Developer | one SQLite connection layer and the schema in one SQL file | the data code is easy to read and change |

## 3. Requirements: data layer

| ID | Requirement |
|---|---|
| FR-601 | `fwa_agent.db.Database` is the only code that opens SQLite. It holds one connection shared by threads behind a lock, sets `journal_mode=WAL` (file DBs), `busy_timeout` and `foreign_keys`, and applies `src/fwa_agent/sql/schema.sql` on open. Helpers: `transaction()`, `fetch_all`, `fetch_one`, `execute`, `execute_many`. |
| FR-602 | All DDL lives in `schema.sql` and is idempotent (`IF NOT EXISTS`). |
| FR-603 | `Store` takes a `Database` (or a path, for compatibility) and keeps its public methods. |
| FR-604 | Reference tables `members`, `providers`, `exclusions`, `unbundling_pairs`, `procedure_age_sex` have the columns in `schemas.REFERENCE_TABLES`, and CHECK constraints for ID formats, `sex`, ISO dates, numeric ages and `modifier_allowed` in (0, 1). |
| FR-605 | `reference_repo.seed_from_csv` loads the CSVs named in the config when the reference tables are empty, and does nothing otherwise. `reference_repo.load` returns the same `Reference` value the CSV loader returns for the same data. |
| FR-606 | `config_values(path, value_json)` holds one row per leaf of the tunable sections `intake`, `peer`, `anomaly`, `bands`, `risk_score`, `rules`, `category_map`, `category_precedence`. `version`, `runtime`, `population` and `_note` stay file-only. |
| FR-607 | `config_repo.seed_from_file` fills `config_values` from `thresholds.json` when it is empty. `config_repo.load` rebuilds the nested config from the file's file-only keys and the DB rows, and validates it with `validate_config`. |
| FR-608 | Config version: if the DB values equal the file's, `config_version` is the file's `version`. Otherwise it is `<version>+db.<N>`, where N is the id of a `config_versions` row holding a snapshot of that exact content. The same content always maps to the same N. |
| FR-609 | `claim_lines`, `results`, `decisions` and `config_versions` are append-only: triggers abort any UPDATE or DELETE. |

## 4. Requirements: pipeline

| ID | Requirement |
|---|---|
| FR-611 | `AgentContext.from_paths` opens one `Database`, builds the store, seeds the reference tables and config, and loads both from the DB. |
| FR-612 | `run()` and `score_claim()` reload the reference data and config from the DB before scoring, so a change made in the console applies to the next upload with no restart. A context built directly (tests) keeps its static values. |
| FR-613 | If the DB config fails validation, the upload is rejected with reason `CONFIG_INVALID` and the key path, audit-logged as `REJECTED_FILE`. The API returns 400 through the existing handler. No endpoint is added. |
| FR-614 | Rules and explanations are unchanged. Every result still carries `config_version` (now possibly `+db.N`). |
| FR-615 | `POST /reference/reload?source=db\|files` (default `db`). `db` re-reads the reference tables and live config. `files` first replaces the five reference tables with the CSVs in `population.reference_dir`, in one transaction. It holds the run lock, returns `{source, imported, tables, config_version}`, and writes a `REFERENCE_RELOADED` audit entry with `status` `OK` or `REJECTED` (with `reason` and `detail`). A missing or bad CSV, or a row a CHECK rejects, returns 400 `REFERENCE_INVALID` and leaves the tables unchanged. An invalid config returns 400 `CONFIG_INVALID`. A locked database returns 503 `DATABASE_BUSY`. |
| FR-617 | `POST /thresholds/reload?source=db\|file` (default `db`), holding the run lock. `db` re-reads and validates `config_values`. `file` re-reads the config file the agent started with (`config/thresholds.json`), validates it, then replaces `config_values` with its tunable values and makes it the new base (`version`), discarding console edits. Success returns `{source, config_version, rows}`. Any problem returns 400 `CONFIG_INVALID` with a `detail` naming the problem: the JSON error with line and column, the key path and the rule broken (type, missing key, band order, table name), or a `config_values` path outside the tunable sections. On a failed `file` reload the database and the running config are unchanged. Every call writes a `THRESHOLDS_RELOADED` audit entry with `status` `OK` or `REJECTED` and the detail. |
| FR-618 | If the live config is invalid when the agent starts, the agent still starts, runs with the file config for `/health`, writes a `CONFIG_INVALID` audit entry, and rejects uploads with 400 `CONFIG_INVALID` (FR-613) until the values are fixed. |
| FR-619 | `config_values` is reseeded from the file when the file's `version` differs from the version that last seeded it (kept in table `meta`, key `config_seed_version`). A version bump in Git therefore replaces live edits. |
| FR-620 | A `config_values` path whose first part is not a tunable section, or that conflicts with another path (one is a leaf and the other nests under it, for example `bands.high` and `bands.high.x`), makes the config invalid (`CONFIG_INVALID`, naming the path). No `config_values` content may crash the agent. (`category_precedence` is itself a leaf, so a path may have no dot.) |
| FR-625 | When the database is locked past the busy timeout (for example the console holds a write), `POST /upload`, `POST /reference/reload` and `POST /thresholds/reload` return 503 `DATABASE_BUSY` and write their audit entry (`REJECTED_FILE` for uploads). Looking up an existing config snapshot takes no write lock. |
| FR-616 | The agent reads the reference CSVs in one place only: `reference_repo` (seed and import). Config 0.3.0 replaces `population.members` and `population.providers` with `population.reference_dir`, and the rule keys `pair_table`, `exclusion_list` and `procedure_table` name database tables (validated against `schemas.REFERENCE_TABLES`). |

## 5. Requirements: console sidecar

| ID | Requirement |
|---|---|
| FR-621 | Image `fwa-db-console` (`deploy/db-console/Dockerfile`): Python 3.11 slim, `sqlite3` CLI and a pinned `sqlite-web`, runs as uid 10001, serves `/app/data/runtime/fwa.db` on port 8080. |
| FR-622 | `deploy/k8s.yaml` adds container `db-console` to the `fwa-agent` pod, mounting the same `runtime` volume, non-root, no privilege escalation, all capabilities dropped, read-only root filesystem with its own `/tmp`. |
| FR-623 | Service `fwa-agent` adds port 8080 on NodePort 30801. Port 8000 and NodePort 30800 are unchanged. |
| FR-624 | Spec 003 AC-322-2 (the kustomize image name matches the agent container) now applies to the container named `api`. The console image is local only and is not rewritten by kustomize; under Argo CD with GHCR it would not be pullable (POC limit, section 7). |

## 6. Constitution amendment (applied, v1.1.0, 2026-12-16)
Article V text: "No threshold, weight, peer cutoff or decision band is hard-coded. Defaults live in `config/thresholds.json`, versioned in Git, and seed the runtime database, where they may be tuned live. Every live value is validated before it is used; an invalid value is reported and never applied. Each distinct set of values gets its own config version, snapshotted in the database. Every result records the config version it was produced under."

## 7. Risks and limits (POC)
- The console has no login and can write any table except the append-only ones. It is for local Rancher demos only, like the API NodePort.
- `queue` can't be protected by a trigger because the app updates it. A console edit to `queue` is not audit-logged.
- Reference edits are not versioned like config edits. A result does not record which reference rows were live.
- The `db-console` image is built locally and not pushed by CI, so the sidecar works on Rancher with a locally built image only. Under the GHCR and Argo CD path it would fail to pull until CI builds it too.
- The DB is on an emptyDir: a pod restart reseeds from git, which is also how to reset a demo.

## 8. Acceptance criteria

| ID | Criterion |
|---|---|
| AC-601-1 | `Database(":memory:")` and a file DB apply the schema; applying it twice is harmless; a file DB reports `journal_mode` `wal`. |
| AC-601-2 | `transaction()` commits on success and rolls back on an exception. |
| AC-601-3 | No module other than `db.py` calls `sqlite3.connect`. |
| AC-603-1 | `Store(path)`, `Store(":memory:")` and `Store(Database(...))` all work, and the existing store tests pass. |
| AC-604-1 | Each CHECK rejects a bad row: bad member ID, sex `X`, date `2025-13-01`, `modifier_allowed` 2. |
| AC-605-1 | After `seed_from_csv`, `load` equals `load_reference` on the same CSVs. |
| AC-605-2 | `seed_from_csv` on seeded tables inserts nothing. |
| AC-606-1 | After `seed_from_file`, `config_repo.load` equals the file config (same `version`). |
| AC-606-2 | File-only keys are not in `config_values`. |
| AC-608-1 | Changing `bands.high` gives `config_version` `<version>+db.N` and a `config_versions` row with that content; changing it back gives the file version; changing it again to the first value gives the same N. |
| AC-608-2 | An invalid DB value (for example `bands.medium` above `bands.high`) makes `load` raise `ConfigError` naming the key. |
| AC-609-1 | UPDATE and DELETE on each append-only table fail; INSERT works. |
| AC-612-1 | A context from `from_paths`: inserting an exclusion row for a provider makes the next upload of that provider's claim fire R5, with no new context. |
| AC-612-2 | After a `bands.high` change, the next upload's results carry the `+db.N` version. |
| AC-615-1 | `source=db` returns row counts and the config version. `source=files` after a CSV change brings the change in. A bad CSV header returns 400 `REFERENCE_INVALID` with the tables unchanged. Each call writes `REFERENCE_RELOADED`. |
| AC-617-1 | `source=db` with valid rows returns 200 with the config version; after a console edit it returns the `+db.N` version. |
| AC-617-2 | `source=db` with an invalid value (wrong type, `bands.medium` above `bands.high`, a non-table `pair_table`, a path outside the tunable sections) returns 400 `CONFIG_INVALID` with the key path in `detail`. |
| AC-617-3 | `source=file` after editing the file (valid) returns 200; the DB rows equal the file's values and console edits are gone; the result version is the file's. |
| AC-617-4 | `source=file` with malformed JSON returns 400 `CONFIG_INVALID` whose detail has the line and column; with an invalid value it returns 400 naming the key; in both cases `config_values` and the running config are unchanged. |
| AC-617-5 | Every call writes `THRESHOLDS_RELOADED` with `status` `OK` or `REJECTED`. |
| AC-618-1 | `from_paths` on a DB with an invalid value succeeds, `/health` returns 200, an audit `CONFIG_INVALID` entry exists, and an upload returns 400 `CONFIG_INVALID`. |
| AC-619-1 | A seeded DB opened with a file of a different `version` is reseeded from the file; the same version keeps live edits. |
| AC-620-1 | A conflicting path pair (`bands.high` with `bands.high.x`) makes `config_repo.load` raise `ConfigError` naming the path; `/thresholds/reload` returns 400 `CONFIG_INVALID` with an audit entry; `from_paths` on that DB starts (AC-618-1) and an upload returns 400. |
| AC-620-2 | A `category_map` value that is not a list of strings (for example `"R1_DUPLICATE_EXACT"` or `5`), a `category_map` that is not an object, or a `category_precedence` that is not a list of strings (for example `["FRAUD", 1]`) makes `config_repo.load` raise `ConfigError` naming the path, and `/thresholds/reload` returns 400 `CONFIG_INVALID`. No `TypeError` or 500 is raised. |
| AC-625-1 | With another connection holding a write lock longer than the busy timeout, an upload after a live edit returns 503 `DATABASE_BUSY` and a `REJECTED_FILE` audit entry; the reload endpoints return 503. With unchanged live values, loading the config while the lock is held still reads the existing snapshot without waiting for the write lock. |
| AC-625-2 | With unchanged live values and another connection holding a write lock longer than the busy timeout, an upload with new claim lines returns 503 `DATABASE_BUSY` (not 500) and writes a `REJECTED_FILE` audit entry with reason `DATABASE_BUSY`, because storing the lines needs the write lock. |
| AC-616-1 | No module in `src/fwa_agent` other than `reference_repo.py` and `generate.py` opens a reference CSV. A config whose `pair_table` is not a reference table fails validation. |
| AC-613-1 | An invalid DB config makes `POST /upload` return 400 `CONFIG_INVALID`, and the audit log has a `REJECTED_FILE` entry with that reason. |
| AC-621-1 | `deploy/db-console/Dockerfile` installs `sqlite3` and a pinned `sqlite-web`, and runs as a non-root uid. |
| AC-622-1 | The `db-console` container mounts volume `runtime` at `/app/data/runtime`, runs as non-root, `allowPrivilegeEscalation: false`, drops all capabilities, has a read-only root filesystem. |
| AC-623-1 | The service exposes 8000/30800 and 8080/30801. |
| AC-624-1 | Spec 003 AC-322-2 is checked against the `api` container; the `db-console` image is not in the kustomization `images` list. |
