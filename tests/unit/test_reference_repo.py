"""Reference tables in SQLite (spec 006 T602: AC-604-1 through the repo, AC-605-1, AC-605-2; FR-604, FR-605).

The mock reference set is tests/fixtures/reference (synthetic), reached through fixture_config's
population.reference_dir. Expected values come from the fixture CSVs, never copied into the test.
"""

from __future__ import annotations

import shutil
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from fwa_test_support import FIXTURE_REFERENCE_DIR, read_rows, reference_db, with_reference_dir

ROOT = Path(__file__).resolve().parents[2]


def _db():
    from fwa_agent.db import Database

    return Database(":memory:")


def _csv_counts(directory: Path) -> dict[str, int]:
    from fwa_agent.schemas import REFERENCE_TABLES

    return {t: len(read_rows(directory / f"{t}.csv")) for t in REFERENCE_TABLES}


# ---------------------------------------------------------------------------- AC-604-1


def test_ac_604_1_seeded_fixture_rows_pass_checks(fixture_config):
    """AC-604-1 negative case: every synthetic fixture reference row passes the CHECK constraints."""
    from fwa_agent import reference_repo

    db = _db()
    reference_repo.seed_from_csv(db, fixture_config, ROOT)
    assert reference_repo.counts(db) == _csv_counts(FIXTURE_REFERENCE_DIR)


def test_ac_604_1_bad_member_row_rejected_after_seed(fixture_reference_db):
    """AC-604-1: on a seeded DB, a console-style insert of sex X is still rejected."""
    with pytest.raises(sqlite3.IntegrityError):
        fixture_reference_db.execute(
            "INSERT INTO members (member_id, birth_date, sex, date_of_death) VALUES (?, ?, ?, ?)",
            ("M-990010", "1980-01-01", "X", None))


def test_ac_604_1_import_bad_row_rolls_back(tmp_path, fixture_reference_db):
    """AC-604-1 / FR-605: import_csv with a row a CHECK rejects (sex X) raises and leaves every table as it was."""
    from fwa_agent import reference_repo

    shutil.copytree(FIXTURE_REFERENCE_DIR, tmp_path / "ref")
    with open(tmp_path / "ref" / "members.csv", "a", encoding="utf-8", newline="") as f:
        f.write("M-990011,1980-01-01,X,\n")
    before = reference_repo.counts(fixture_reference_db)
    with pytest.raises(sqlite3.IntegrityError):
        reference_repo.import_csv(fixture_reference_db, tmp_path / "ref")
    assert reference_repo.counts(fixture_reference_db) == before


# ---------------------------------------------------------------------------- AC-605-1


def test_ac_605_1_seed_then_load_matches_csv_rows(fixture_config):
    """AC-605-1: after seed_from_csv, load returns exactly the rows of the CSVs, typed (fixture tables)."""
    from fwa_agent import reference_repo

    db = _db()
    counts = reference_repo.seed_from_csv(db, fixture_config, ROOT)
    assert counts == _csv_counts(FIXTURE_REFERENCE_DIR)
    ref = reference_repo.load(db)
    members = read_rows(FIXTURE_REFERENCE_DIR / "members.csv")
    assert set(ref.members) == {r["member_id"] for r in members}
    for r in members:
        assert ref.members[r["member_id"]].birth_date == date.fromisoformat(r["birth_date"])
        assert ref.members[r["member_id"]].sex == r["sex"]
    pairs = read_rows(FIXTURE_REFERENCE_DIR / "unbundling_pairs.csv")
    assert ref.pairs == {(r["comprehensive_cpt"], r["component_cpt"]): r["modifier_allowed"] == "1" for r in pairs}
    assert ref.providers == {r["provider_id"]: r["specialty"]
                             for r in read_rows(FIXTURE_REFERENCE_DIR / "providers.csv")}


def test_ac_605_1_seed_equals_import(fixture_config, fixture_reference):
    """AC-605-1: seed_from_csv (via population.reference_dir) and import_csv (direct folder) load the same."""
    from fwa_agent import reference_repo

    db = _db()
    reference_repo.seed_from_csv(db, fixture_config, ROOT)
    assert reference_repo.load(db) == fixture_reference


def test_ac_605_1_repo_data_seeds_and_loads(config):
    """AC-605-1: the generated synthetic tables in data/reference seed cleanly and load with every row."""
    from fwa_agent import reference_repo

    directory = reference_repo.reference_dir(config, ROOT)
    if not (directory / "members.csv").exists():
        pytest.fail("data/reference CSVs are missing; run the generator first")
    db = _db()
    reference_repo.seed_from_csv(db, config, ROOT)
    ref = reference_repo.load(db)
    expected = _csv_counts(directory)
    assert reference_repo.counts(db) == expected
    assert (len(ref.members), len(ref.providers), len(ref.exclusions), len(ref.pairs), len(ref.procedures)) == (
        expected["members"], expected["providers"], expected["exclusions"], expected["unbundling_pairs"],
        expected["procedure_age_sex"])


def test_ac_605_1_optional_fields_round_trip_as_none(fixture_reference):
    """AC-605-1 edge (missing fields): empty CSV cells (date_of_death, reinstatement_date, allowed_sex, ages)
    load back as None."""
    members = read_rows(FIXTURE_REFERENCE_DIR / "members.csv")
    alive = [r["member_id"] for r in members if not r["date_of_death"]]
    assert alive, "fixture needs at least one member with no date_of_death"
    for mid in alive:
        assert fixture_reference.members[mid].date_of_death is None
    for r in read_rows(FIXTURE_REFERENCE_DIR / "exclusions.csv"):
        got = fixture_reference.exclusions[r["provider_id"]].reinstatement_date
        assert got == (date.fromisoformat(r["reinstatement_date"]) if r["reinstatement_date"] else None)
    for r in read_rows(FIXTURE_REFERENCE_DIR / "procedure_age_sex.csv"):
        rule = fixture_reference.procedures[r["cpt"]]
        assert rule.allowed_sex == (r["allowed_sex"] or None)
        assert rule.min_age == (int(r["min_age"]) if r["min_age"] else None)
        assert rule.max_age == (int(r["max_age"]) if r["max_age"] else None)


def test_ac_605_1_hand_built_rows(fixture_reference):
    """AC-605-1: reference_db(rows_by_table) builds a tiny mock set; load returns it (missing cells -> None)."""
    from fwa_agent import reference_repo

    db = reference_db({
        "members": [{"member_id": "M-990020", "birth_date": "1970-05-05", "sex": "F", "date_of_death": ""}],
        "providers": [{"provider_id": "P-99920", "specialty": "CARDIOLOGY"}],
        "exclusions": [{"provider_id": "P-99920", "exclusion_date": "2026-02-01"}],
    })
    ref = reference_repo.load(db)
    assert ref.members["M-990020"].date_of_death is None
    assert ref.providers == {"P-99920": "CARDIOLOGY"}
    assert ref.exclusions["P-99920"].reinstatement_date is None
    assert ref.pairs == {} and ref.procedures == {}


def test_ac_605_1_empty_db_loads_empty_reference():
    """AC-605-1 edge (empty input): load on empty tables gives empty maps, not an error."""
    from fwa_agent import reference_repo

    db = _db()
    assert not reference_repo.is_seeded(db)
    ref = reference_repo.load(db)
    assert (ref.members, ref.providers, ref.exclusions, ref.pairs, ref.procedures) == ({}, {}, {}, {}, {})


def test_ac_605_1_console_edit_visible_on_load(fixture_reference_db):
    """AC-605-1 / US-602: a row inserted after seeding (as from the console) is returned by load."""
    from fwa_agent import reference_repo

    db = fixture_reference_db
    db.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-99901", "CARDIOLOGY"))
    db.execute("INSERT INTO exclusions (provider_id, exclusion_date, reinstatement_date) VALUES (?, ?, ?)",
               ("P-99901", "2026-01-15", None))
    ref = reference_repo.load(db)
    assert ref.providers["P-99901"] == "CARDIOLOGY"
    assert ref.exclusions["P-99901"].exclusion_date == date(2026, 1, 15)
    assert ref.exclusions["P-99901"].reinstatement_date is None


# ---------------------------------------------------------------------------- AC-605-2


def test_ac_605_2_second_seed_inserts_nothing(fixture_config):
    """AC-605-2: seed_from_csv on seeded tables inserts nothing (returns {}), counts unchanged."""
    from fwa_agent import reference_repo

    db = _db()
    assert reference_repo.seed_from_csv(db, fixture_config, ROOT)
    assert reference_repo.is_seeded(db)
    before = reference_repo.counts(db)
    assert reference_repo.seed_from_csv(db, fixture_config, ROOT) == {}
    assert reference_repo.counts(db) == before


def test_ac_605_2_reseed_keeps_live_edits(fixture_config):
    """AC-605-2: reseeding a seeded DB does not overwrite or duplicate rows edited after the first seed."""
    from fwa_agent import reference_repo

    db = _db()
    reference_repo.seed_from_csv(db, fixture_config, ROOT)
    db.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-99902", "DERMATOLOGY"))
    before = reference_repo.counts(db)
    assert reference_repo.seed_from_csv(db, fixture_config, ROOT) == {}
    assert reference_repo.load(db).providers["P-99902"] == "DERMATOLOGY"
    assert reference_repo.counts(db) == before


def test_ac_605_2_one_seeded_table_counts_as_seeded(config, tmp_path):
    """AC-605-2 edge: if any reference table has rows, seed_from_csv does nothing (it never half-seeds)."""
    from fwa_agent import reference_repo

    db = reference_db({"providers": [{"provider_id": "P-99903", "specialty": "CARDIOLOGY"}]})
    shutil.copytree(FIXTURE_REFERENCE_DIR, tmp_path / "ref")
    assert reference_repo.seed_from_csv(db, with_reference_dir(config, "ref"), tmp_path) == {}
    assert reference_repo.counts(db)["providers"] == 1


def test_ac_605_2_import_csv_replaces_all_tables(fixture_reference_db, tmp_path):
    """AC-605-2 / FR-615: import_csv replaces every table (unlike seed), dropping rows not in the files."""
    from fwa_agent import reference_repo

    db = fixture_reference_db
    db.execute("INSERT INTO providers (provider_id, specialty) VALUES (?, ?)", ("P-99904", "CARDIOLOGY"))
    counts = reference_repo.import_csv(db, FIXTURE_REFERENCE_DIR)
    assert counts == _csv_counts(FIXTURE_REFERENCE_DIR)
    assert reference_repo.counts(db) == counts
    assert "P-99904" not in reference_repo.load(db).providers
