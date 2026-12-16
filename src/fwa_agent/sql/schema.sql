-- FWA Detection POC: the whole runtime database (spec 001 data-model.md section 2, spec 006).
-- Applied on every open by fwa_agent.db.Database. Every statement is idempotent.
-- Synthetic data only. There is no payment-status column anywhere (Constitution Article I).

------------------------------------------------------------------------------------------------
-- Claims, results, queue and decisions (spec 001)
------------------------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS claim_lines (
    ingested_seq  INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id      TEXT    NOT NULL,
    line_no       INTEGER NOT NULL,
    member_id     TEXT    NOT NULL,
    provider_id   TEXT    NOT NULL,
    dos           TEXT    NOT NULL,
    cpt           TEXT    NOT NULL,
    billed_amount REAL    NOT NULL,
    modifier      TEXT    NOT NULL,
    units         INTEGER NOT NULL,
    minutes       INTEGER NOT NULL,
    source        TEXT    NOT NULL,          -- HISTORY or the run_id that uploaded the line
    UNIQUE (claim_id, line_no)
);

CREATE TABLE IF NOT EXISTS results (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          TEXT    NOT NULL,
    claim_id        TEXT    NOT NULL,
    risk_score      INTEGER NOT NULL,
    decision        TEXT    NOT NULL,
    likely_category TEXT    NOT NULL,
    result_json     TEXT    NOT NULL,        -- the full AgentResult
    created_at      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS results_claim ON results (claim_id, id);

CREATE TABLE IF NOT EXISTS queue (
    claim_id        TEXT    PRIMARY KEY,
    run_id          TEXT    NOT NULL,
    risk_score      INTEGER NOT NULL,
    decision        TEXT    NOT NULL,
    likely_category TEXT    NOT NULL,
    amount_at_risk  REAL    NOT NULL,
    summary         TEXT    NOT NULL,
    rules_fired     TEXT    NOT NULL,        -- JSON list
    status          TEXT    NOT NULL CHECK (status IN ('OPEN', 'CLOSED')),
    opened_at       TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id        TEXT    NOT NULL,
    run_id          TEXT    NOT NULL,
    investigator_id TEXT    NOT NULL,
    decision        TEXT    NOT NULL,
    note            TEXT    NOT NULL,
    decided_at      TEXT    NOT NULL
);

------------------------------------------------------------------------------------------------
-- Reference tables (spec 006 FR-604). Seeded from data/reference/*.csv, then edited live.
-- The CHECKs reject a bad console edit at write time. Empty CSV cells are stored as NULL.
------------------------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS members (
    member_id     TEXT PRIMARY KEY CHECK (member_id GLOB 'M-[0-9][0-9][0-9][0-9][0-9][0-9]'),
    birth_date    TEXT NOT NULL    CHECK (date(birth_date) IS birth_date),
    sex           TEXT NOT NULL    CHECK (sex IN ('F', 'M', 'U')),
    date_of_death TEXT             CHECK (date_of_death IS NULL OR date(date_of_death) IS date_of_death)
);

CREATE TABLE IF NOT EXISTS providers (
    provider_id TEXT PRIMARY KEY CHECK (provider_id GLOB 'P-[0-9]*'
                                        AND length(provider_id) BETWEEN 5 AND 8
                                        AND substr(provider_id, 3) NOT GLOB '*[^0-9]*'),
    specialty   TEXT NOT NULL    CHECK (length(specialty) > 0)
);

CREATE TABLE IF NOT EXISTS exclusions (
    provider_id        TEXT PRIMARY KEY CHECK (provider_id GLOB 'P-[0-9]*'),
    exclusion_date     TEXT NOT NULL    CHECK (date(exclusion_date) IS exclusion_date),
    reinstatement_date TEXT             CHECK (reinstatement_date IS NULL
                                               OR date(reinstatement_date) IS reinstatement_date)
);

CREATE TABLE IF NOT EXISTS unbundling_pairs (
    comprehensive_cpt TEXT    NOT NULL CHECK (length(comprehensive_cpt) = 5),
    component_cpt     TEXT    NOT NULL CHECK (length(component_cpt) = 5),
    modifier_allowed  INTEGER NOT NULL CHECK (modifier_allowed IN (0, 1)),
    PRIMARY KEY (comprehensive_cpt, component_cpt)
);

CREATE TABLE IF NOT EXISTS procedure_age_sex (
    cpt         TEXT PRIMARY KEY CHECK (length(cpt) = 5),
    allowed_sex TEXT             CHECK (allowed_sex IS NULL OR allowed_sex IN ('F', 'M', 'U')),
    min_age     INTEGER          CHECK (min_age IS NULL OR (typeof(min_age) = 'integer' AND min_age >= 0)),
    max_age     INTEGER          CHECK (max_age IS NULL OR (typeof(max_age) = 'integer' AND max_age >= 0))
);

------------------------------------------------------------------------------------------------
-- Live thresholds (spec 006 FR-606 to FR-608). Seeded from config/thresholds.json.
-- One row per leaf, for example path 'bands.high', value_json '70'. Lists are JSON arrays.
------------------------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS config_values (
    path       TEXT PRIMARY KEY,
    value_json TEXT NOT NULL CHECK (json_valid(value_json))
);

-- Small key-value facts about the database itself, e.g. config_seed_version: the thresholds.json
-- version that last seeded config_values (spec 006 FR-619).
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- A snapshot of every distinct set of live values that differs from the file.
-- A result's config_version '<file version>+db.<id>' points at a row here.
CREATE TABLE IF NOT EXISTS config_versions (
    id          INTEGER PRIMARY KEY,
    content_sha TEXT NOT NULL UNIQUE,
    version     TEXT NOT NULL,
    config_json TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

------------------------------------------------------------------------------------------------
-- Append-only tables (spec 001 AC-002-7, spec 006 FR-609). The app only inserts into these.
------------------------------------------------------------------------------------------------

CREATE TRIGGER IF NOT EXISTS claim_lines_no_update BEFORE UPDATE ON claim_lines
BEGIN SELECT RAISE(ABORT, 'claim_lines is append-only'); END;
CREATE TRIGGER IF NOT EXISTS claim_lines_no_delete BEFORE DELETE ON claim_lines
BEGIN SELECT RAISE(ABORT, 'claim_lines is append-only'); END;

CREATE TRIGGER IF NOT EXISTS results_no_update BEFORE UPDATE ON results
BEGIN SELECT RAISE(ABORT, 'results is append-only'); END;
CREATE TRIGGER IF NOT EXISTS results_no_delete BEFORE DELETE ON results
BEGIN SELECT RAISE(ABORT, 'results is append-only'); END;

CREATE TRIGGER IF NOT EXISTS decisions_no_update BEFORE UPDATE ON decisions
BEGIN SELECT RAISE(ABORT, 'decisions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS decisions_no_delete BEFORE DELETE ON decisions
BEGIN SELECT RAISE(ABORT, 'decisions is append-only'); END;

CREATE TRIGGER IF NOT EXISTS config_versions_no_update BEFORE UPDATE ON config_versions
BEGIN SELECT RAISE(ABORT, 'config_versions is append-only'); END;
CREATE TRIGGER IF NOT EXISTS config_versions_no_delete BEFORE DELETE ON config_versions
BEGIN SELECT RAISE(ABORT, 'config_versions is append-only'); END;
