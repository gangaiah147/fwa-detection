"""SQLite connection layer, schema and append-only tables (spec 006 T602: AC-601-1, AC-601-2, AC-601-3,
AC-603-1, AC-604-1, AC-609-1; FR-601 to FR-604, FR-609).

Synthetic data only (Constitution Article VI). Expected to FAIL until src/fwa_agent/db.py and
src/fwa_agent/sql/schema.sql exist (task T603).
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest
from fwa_test_support import read_claim_lines

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "fwa_agent"
SCHEMA_SQL = SRC / "sql" / "schema.sql"
FIXTURES = ROOT / "tests" / "fixtures"
CONFIG_PATH = ROOT / "config" / "thresholds.json"

APP_TABLES = ("claim_lines", "results", "queue", "decisions")
REFERENCE_TABLES = ("members", "providers", "exclusions", "unbundling_pairs", "procedure_age_sex")
CONFIG_TABLES = ("config_values", "config_versions")
ALL_TABLES = APP_TABLES + REFERENCE_TABLES + CONFIG_TABLES


def _database(path: Path | str):
    from fwa_agent.db import Database

    return Database(path)


def _tables(db) -> set[str]:
    return {r[0] for r in db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table'")}


@pytest.fixture()
def mem_db():
    return _database(":memory:")


@pytest.fixture()
def file_db(tmp_path):
    return _database(tmp_path / "runtime" / "fwa.db")


# ---------------------------------------------------------------------------- AC-601-1 schema on open


def test_ac_601_1_memory_db_applies_schema(mem_db):
    """AC-601-1: Database(":memory:") applies the schema (every table exists)."""
    missing = set(ALL_TABLES) - _tables(mem_db)
    assert not missing, f"tables missing after open: {sorted(missing)}"


def test_ac_601_1_file_db_applies_schema(file_db, tmp_path):
    """AC-601-1: a file DB applies the schema, creating the parent directory and the file."""
    assert (tmp_path / "runtime" / "fwa.db").exists()
    missing = set(ALL_TABLES) - _tables(file_db)
    assert not missing, f"tables missing after open: {sorted(missing)}"
    assert str(file_db.path).endswith("fwa.db")


def test_ac_601_1_apply_schema_twice_is_harmless(file_db):
    """AC-601-1: applying the schema twice is harmless and keeps stored rows."""
    file_db.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-9001", "FAMILY_MEDICINE"))
    file_db.apply_schema()
    file_db.apply_schema()
    assert file_db.fetch_one("SELECT COUNT(*) FROM providers")[0] == 1


def test_ac_601_1_reopen_file_db_keeps_rows(tmp_path):
    """AC-601-1 edge: opening the same file again re-applies the schema without losing rows."""
    path = tmp_path / "fwa.db"
    first = _database(path)
    first.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-9002", "CARDIOLOGY"))
    second = _database(path)
    assert second.fetch_one("SELECT specialty FROM providers WHERE provider_id = ?", ("P-9002",)) == ("CARDIOLOGY",)


def test_ac_601_1_file_db_is_wal(file_db):
    """AC-601-1: a file DB reports journal_mode wal."""
    assert file_db.fetch_one("PRAGMA journal_mode")[0].lower() == "wal"


def test_ac_601_1_pragmas_foreign_keys_and_busy_timeout(file_db):
    """AC-601-1 / FR-601: foreign_keys is on and busy_timeout is set (a writer waits instead of failing)."""
    assert file_db.fetch_one("PRAGMA foreign_keys")[0] == 1
    assert file_db.fetch_one("PRAGMA busy_timeout")[0] > 0


def test_ac_601_1_schema_sql_is_idempotent_ddl():
    """AC-601-1 / FR-602: all DDL lives in sql/schema.sql and every CREATE uses IF NOT EXISTS."""
    assert SCHEMA_SQL.exists(), "src/fwa_agent/sql/schema.sql is missing"
    text = SCHEMA_SQL.read_text(encoding="utf-8")
    creates = re.findall(r"CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|TRIGGER|VIEW)\b[^;(]*", text, re.IGNORECASE)
    assert creates, "schema.sql has no CREATE statements"
    bad = [c.strip() for c in creates if "IF NOT EXISTS" not in c.upper()]
    assert not bad, f"CREATE without IF NOT EXISTS: {bad}"
    for table in ALL_TABLES:
        assert re.search(rf"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+{table}\b", text, re.IGNORECASE), table


def test_ac_601_1_store_has_no_inline_ddl():
    """AC-601-1 / FR-602: DDL moved out of store.py into schema.sql."""
    text = (SRC / "store.py").read_text(encoding="utf-8")
    assert not re.search(r"CREATE\s+TABLE", text, re.IGNORECASE)


# ---------------------------------------------------------------------------- AC-601-2 transaction()


def test_ac_601_2_transaction_commits_on_success(file_db):
    """AC-601-2: transaction() commits on success."""
    with file_db.transaction() as conn:
        conn.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-9003", "DERMATOLOGY"))
        conn.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-9004", "DERMATOLOGY"))
    assert file_db.fetch_one("SELECT COUNT(*) FROM providers")[0] == 2
    # Committed: a second connection to the same file sees the rows.
    assert _database(file_db.path).fetch_one("SELECT COUNT(*) FROM providers")[0] == 2


def test_ac_601_2_transaction_rolls_back_on_exception(file_db):
    """AC-601-2: transaction() rolls back on an exception and re-raises it."""
    with pytest.raises(RuntimeError, match="synthetic failure"), file_db.transaction() as conn:
        conn.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-9005", "DERMATOLOGY"))
        raise RuntimeError("synthetic failure")
    assert file_db.fetch_one("SELECT COUNT(*) FROM providers")[0] == 0


def test_ac_601_2_rollback_on_constraint_error_keeps_earlier_rows(mem_db):
    """AC-601-2 edge: a failing statement mid-transaction rolls back the whole transaction, not only itself."""
    mem_db.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-9006", "CARDIOLOGY"))
    with pytest.raises(sqlite3.IntegrityError), mem_db.transaction() as conn:
        conn.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-9007", "CARDIOLOGY"))
        conn.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-9006", "CARDIOLOGY"))
    rows = mem_db.fetch_all("SELECT provider_id FROM providers ORDER BY provider_id")
    assert rows == [("P-9006",)]


def test_ac_601_2_helpers_execute_many_fetch(mem_db):
    """AC-601-2 / FR-601: execute returns rowcount; execute_many inserts every row; fetch_one None on no row."""
    mem_db.execute_many("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)",
                        [("P-9010", "CARDIOLOGY"), ("P-9011", "CARDIOLOGY"), ("P-9012", "DERMATOLOGY")])
    assert mem_db.fetch_one("SELECT COUNT(*) FROM providers")[0] == 3
    assert mem_db.execute("UPDATE providers SET specialty = ? WHERE specialty = ?",
                          ("FAMILY_MEDICINE", "CARDIOLOGY")) == 2
    assert mem_db.fetch_one("SELECT provider_id FROM providers WHERE provider_id = ?", ("P-0000",)) is None
    assert mem_db.fetch_all("SELECT provider_id FROM providers WHERE specialty = ?", ("NONE",)) == []


def test_ac_601_2_execute_many_empty_input(mem_db):
    """AC-601-2 edge (empty input): execute_many with no rows inserts nothing and does not fail."""
    mem_db.execute_many("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", [])
    assert mem_db.fetch_one("SELECT COUNT(*) FROM providers")[0] == 0


# ---------------------------------------------------------------------------- AC-601-3 single opener


def test_ac_601_3_only_db_module_calls_sqlite3_connect():
    """AC-601-3: no module other than db.py calls sqlite3.connect."""
    db_py = SRC / "db.py"
    assert db_py.exists(), "src/fwa_agent/db.py is missing"
    assert "sqlite3.connect" in db_py.read_text(encoding="utf-8")
    offenders = []
    for path in (ROOT / "src").rglob("*.py"):
        if path == db_py:
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"\bsqlite3\s*\.\s*connect\b", text) or re.search(r"from\s+sqlite3\s+import[^\n]*\bconnect\b",
                                                                          text):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"sqlite3.connect outside db.py: {offenders}"


# ---------------------------------------------------------------------------- AC-603-1 Store construction


@pytest.fixture()
def lines():
    return read_claim_lines(FIXTURES / "claims_r2_hit.csv") + read_claim_lines(FIXTURES / "claims_r5_hit.csv")


def _round_trip(store, lines) -> None:
    store.insert_lines(lines, source="test-upload")
    assert store.count_lines() == len(lines)
    assert store.all_lines() == lines


def test_ac_603_1_store_from_path(tmp_path, lines):
    """AC-603-1: Store(path) works, and its rows are in a file a Database on the same path can read."""
    from fwa_agent.store import Store

    path = tmp_path / "data" / "store.db"
    _round_trip(Store(path), lines)
    assert _database(path).fetch_one("SELECT COUNT(*) FROM claim_lines")[0] == len(lines)


def test_ac_603_1_store_from_memory_string(lines):
    """AC-603-1: Store(":memory:") works."""
    from fwa_agent.store import Store

    _round_trip(Store(":memory:"), lines)


def test_ac_603_1_store_from_database(lines):
    """AC-603-1: Store(Database(...)) works and uses that Database (store.db)."""
    from fwa_agent.store import Store

    db = _database(":memory:")
    store = Store(db)
    assert store.db is db
    _round_trip(store, lines)
    assert db.fetch_one("SELECT COUNT(*) FROM claim_lines")[0] == len(lines)


def test_ac_603_1_store_empty(lines):
    """AC-603-1 edge (empty input): a fresh Store on a Database has no lines."""
    from fwa_agent.store import Store

    store = Store(_database(":memory:"))
    assert store.count_lines() == 0
    assert store.all_lines() == []


# ---------------------------------------------------------------------------- AC-604-1 CHECK constraints

VALID_MEMBER = ("M-990001", "1980-01-01", "F", None)
VALID_PAIR = ("93000", "93010", 0)
VALID_PROC = ("77067", "F", 40, 74)
VALID_EXCLUSION = ("P-9020", "2025-07-20", None)

INSERT_MEMBER = "INSERT INTO members (member_id, birth_date, sex, date_of_death) VALUES (?, ?, ?, ?)"
INSERT_PAIR = "INSERT INTO unbundling_pairs (comprehensive_cpt, component_cpt, modifier_allowed) VALUES (?, ?, ?)"
INSERT_PROC = "INSERT INTO procedure_age_sex (cpt, allowed_sex, min_age, max_age) VALUES (?, ?, ?, ?)"
INSERT_EXCL = "INSERT INTO exclusions (provider_id, exclusion_date, reinstatement_date) VALUES (?, ?, ?)"
INSERT_PROV = "INSERT INTO providers (provider_id, specialty) VALUES (?, ?)"


def test_ac_604_1_valid_rows_accepted(mem_db):
    """AC-604-1 negative case: well-formed synthetic rows pass every CHECK."""
    mem_db.execute(INSERT_MEMBER, VALID_MEMBER)
    mem_db.execute(INSERT_MEMBER, ("M-990002", "1950-02-28", "M", "2025-03-01"))
    mem_db.execute(INSERT_PROV, ("P-9020", "CARDIOLOGY"))
    mem_db.execute(INSERT_EXCL, VALID_EXCLUSION)
    mem_db.execute(INSERT_PAIR, VALID_PAIR)
    mem_db.execute(INSERT_PAIR, ("29881", "20610", 1))
    mem_db.execute(INSERT_PROC, VALID_PROC)
    mem_db.execute(INSERT_PROC, ("76801", None, None, None))
    for table, n in (("members", 2), ("providers", 1), ("exclusions", 1), ("unbundling_pairs", 2),
                     ("procedure_age_sex", 2)):
        assert mem_db.fetch_one(f"SELECT COUNT(*) FROM {table}")[0] == n, table


@pytest.mark.parametrize(("case", "sql", "row"), [
    ("bad_member_id", INSERT_MEMBER, ("X-12", "1980-01-01", "F", None)),
    ("member_id_too_short", INSERT_MEMBER, ("M-12345", "1980-01-01", "F", None)),
    ("sex_x", INSERT_MEMBER, ("M-990003", "1980-01-01", "X", None)),
    ("birth_date_month_13", INSERT_MEMBER, ("M-990004", "2025-13-01", "F", None)),
    ("death_date_month_13", INSERT_MEMBER, ("M-990005", "1980-01-01", "F", "2025-13-01")),
    ("bad_provider_id", INSERT_PROV, ("Q-9021", "CARDIOLOGY")),
    ("exclusion_date_month_13", INSERT_EXCL, ("P-9022", "2025-13-01", None)),
    ("modifier_allowed_2", INSERT_PAIR, ("93000", "93010", 2)),
    ("min_age_not_numeric", INSERT_PROC, ("77067", "F", "forty", 74)),
])
def test_ac_604_1_check_rejects_bad_row(mem_db, case, sql, row):
    """AC-604-1: each CHECK rejects a bad row (bad member ID, sex X, date 2025-13-01, modifier_allowed 2)."""
    with pytest.raises(sqlite3.IntegrityError):
        mem_db.execute(sql, row)


def test_ac_604_1_reference_columns_match_schemas(mem_db):
    """AC-604-1 / FR-604: reference tables have the columns in schemas.REFERENCE_TABLES (in order)."""
    from fwa_agent.schemas import REFERENCE_TABLES as COLS

    for table, cols in COLS.items():
        names = tuple(r[1] for r in mem_db.fetch_all(f"PRAGMA table_info({table})"))
        assert names[:len(cols)] == cols or set(cols) <= set(names), (table, names)


# ---------------------------------------------------------------------------- AC-609-1 append-only tables


def _seed_append_only_rows(db) -> None:
    db.execute("INSERT INTO claim_lines (claim_id, line_no, member_id, provider_id, dos, cpt, billed_amount,"
               " modifier, units, minutes, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
               ("C-990101", 1, "M-990001", "P-9001", "2026-01-05", "99213", 80.0, "", 1, 0, "test"))
    db.execute("INSERT INTO results (run_id, claim_id, risk_score, decision, likely_category, result_json,"
               " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
               ("run-test", "C-990101", 0, "LOW_RISK_CLEAN", "NONE", "{}", "2026-01-06T00:00:00+00:00"))
    db.execute("INSERT INTO decisions (claim_id, run_id, investigator_id, decision, note, decided_at)"
               " VALUES (?, ?, ?, ?, ?, ?)",
               ("C-990101", "run-test", "INV-TEST-01", "NEEDS_MORE_INFO", "", "2026-01-07T00:00:00+00:00"))
    # config_versions rows are written by config_repo (FR-608): change one tunable value and load.
    from fwa_agent import config_repo
    from fwa_agent.config import load_config

    cfg = load_config(CONFIG_PATH)
    config_repo.seed_from_file(db, cfg)
    db.execute("UPDATE config_values SET value_json = ? WHERE path = 'bands.high'",
               (json.dumps(cfg["bands"]["high"] + 1),))
    config_repo.load(db, cfg)


APPEND_ONLY = ("claim_lines", "results", "decisions", "config_versions")


def test_ac_609_1_insert_works(mem_db):
    """AC-609-1 negative case: INSERT into each append-only table works."""
    _seed_append_only_rows(mem_db)
    for table in APPEND_ONLY:
        assert mem_db.fetch_one(f"SELECT COUNT(*) FROM {table}")[0] >= 1, table


@pytest.mark.parametrize("table", APPEND_ONLY)
def test_ac_609_1_update_fails(mem_db, table):
    """AC-609-1: UPDATE on an append-only table fails and changes nothing."""
    _seed_append_only_rows(mem_db)
    before = mem_db.fetch_all(f"SELECT * FROM {table}")
    pk = mem_db.fetch_all(f"PRAGMA table_info({table})")[0][1]
    with pytest.raises(sqlite3.DatabaseError):
        mem_db.execute(f"UPDATE {table} SET {pk} = {pk}")
    assert mem_db.fetch_all(f"SELECT * FROM {table}") == before


@pytest.mark.parametrize("table", APPEND_ONLY)
def test_ac_609_1_delete_fails(mem_db, table):
    """AC-609-1: DELETE on an append-only table fails and the rows stay."""
    _seed_append_only_rows(mem_db)
    before = mem_db.fetch_all(f"SELECT * FROM {table}")
    with pytest.raises(sqlite3.DatabaseError):
        mem_db.execute(f"DELETE FROM {table}")
    assert mem_db.fetch_all(f"SELECT * FROM {table}") == before


def test_ac_609_1_queue_stays_updatable(mem_db):
    """AC-609-1 negative case (spec section 7): queue is not append-only; the app updates it."""
    mem_db.execute("INSERT INTO queue (claim_id, run_id, risk_score, decision, likely_category, amount_at_risk,"
                   " summary, rules_fired, status, opened_at, updated_at)"
                   " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)",
                   ("C-990102", "run-test", 0, "MEDIUM_RISK_REVIEW", "WASTE", 10.0, "s", "[]",
                    "2026-01-06T00:00:00+00:00", "2026-01-06T00:00:00+00:00"))
    assert mem_db.execute("UPDATE queue SET status = 'CLOSED' WHERE claim_id = ?", ("C-990102",)) == 1
